"""A quick read on an Eternal Return character when a friend asks "리오 요즘 어때": dak.gg's tier and win/top-3 numbers
for the current patch, plus what the latest official patch notes changed for that character."""
import re
from dataclasses import dataclass

from bot.er.client import DakClient, ErError
from bot.er.intent import _GAME_RE, _SELF_RE, _YOU_RE
from bot.er.news import NewsError
from bot.er.patchnote import PatchNotes
from bot.games import modes

_ASKING = re.compile(r"어때|어떰|어떠|평가|쎄|쎔|센가|세냐|약함|약해|약하|강함|강해|좋냐|좋음|좋아|괜찮|쓸만|할만|티어|메타|성능|승률|픽률"
                     r"|상향|하향|버프|너프|사기|떡상|떡락|뭐가\s?나음|해볼|써볼|어떻게\s?생각|요즘"
                     r"|더\s?(?:셈|쎔|세|쎄|강|좋|약)|비교|누가\s?더|뭐가\s?더")
# ordinary words or names too: these need the game in the picture, the rest of the roster is unmistakable
_AMBIGUOUS = {"마이", "하트", "현우", "아야", "니키", "로지", "루크", "쇼우", "레온", "수아", "하루", "나딘"}
_PLAYER_STATS = re.compile(r"전적|플탐|플레이\s?타임|듀오|모스트|랭크|랭겜|시즌|MMR|mmr")
_CHARACTER_WORD = re.compile(r"실험체|캐릭")
_JOSA = "이가은는을를의도만에로랑와과야"
_TIER_WORDS = {"S": "최상위(S)", "A": "상위(A)", "B": "중위(B)", "C": "하위(C)", "D": "최하위(D)"}
MAX_NAMES = 2          # "리오랑 레니 뭐가 더 셈": at most two are compared
MAX_PATCH_LINES = 8    # lines of a patch note kept per character and patch


@dataclass(frozen=True)
class CharFacts:
    name: str
    text: str  # what the commentary is written from


def find_character_names(text: str, names: list[str]) -> list[str]:
    """Character names in a message, in the order said. A name counts on its own or followed by a particle ("리오가"),
    never inside a longer word."""
    found: list[tuple[int, str]] = []
    for name in sorted(set(names), key=len, reverse=True):
        for m in re.finditer(rf"(?<![가-힣A-Za-z]){re.escape(name)}(?![가-힣A-Za-z])|(?<![가-힣A-Za-z]){re.escape(name)}(?=[{_JOSA}])", text):
            if not any(s <= m.start() < s + len(n) for s, n in found):  # "리 다이린" must not also yield "다이린"
                found.append((m.start(), name))
    return [n for _, n in sorted(found)]


def detect_character_request(text: str, names: list[str], context_game: bool = False) -> list[str] | None:
    """The characters a message asks about ("리오 요즘 어때", "레니랑 리오 뭐가 더 셈"), or None. Needs a character
    name, a question word, and the game in the picture (named, a game chat, or the word 실험체)."""
    if not _ASKING.search(text) or _PLAYER_STATS.search(text):
        return None
    if (_SELF_RE.search(text) or _YOU_RE.search(text)) and re.search(r"티어|승률", text):
        return None  # "내 티어", "니 승률": that is a player's stats
    found = find_character_names(text, names)
    if not (_GAME_RE.search(text) or _CHARACTER_WORD.search(text) or context_game):
        found = [n for n in found if n not in _AMBIGUOUS]  # "리오 요즘 어때" is clear enough on its own, "마이 어때" is not
    return found[:MAX_NAMES] or None


def _block(lines: list[str], name: str, all_names: set[str]) -> list[str]:
    """The lines under a character's name line, up to the next character or heading."""
    for i, line in enumerate(lines):
        if line.strip("* ") == name:
            block = []
            for nxt in lines[i + 1:i + 1 + MAX_PATCH_LINES + 6]:
                if nxt.startswith("**") or nxt.strip("* ") in all_names:
                    break
                block.append(nxt)
            if block:
                return block[:MAX_PATCH_LINES]
    return []


def _mentions(lines: list[str], name: str) -> list[str]:
    said = re.compile(rf"(?<![가-힣A-Za-z]){re.escape(name)}")
    return [l for l in lines if said.search(l) and len(l) <= 160][:3]


def by_mode(game: str, lines: list[str], name: str, all_names: set[str]) -> list[tuple[str, list[str]]]:
    """What a patch note says about a character in each mode of the game: the block under its name line, else, when no mode has one,
    a few lines that mention it."""
    parts = modes.sections(game, lines)
    found = [(mode, _block(part, name, all_names)) for mode, part in parts]
    if not any(block for _, block in found):
        found = [(mode, _mentions(part, name)) for mode, part in parts]
    return [(mode, block) for mode, block in found if block]


def patch_lines(text: str, name: str, all_names: set[str]) -> list[str]:
    """The same for a text that is about one mode only."""
    return [line for _, block in by_mode("", text.split("\n"), name, all_names) for line in block]


class CharInfo:
    def __init__(self, client: DakClient, notes: PatchNotes | None = None):
        self._client = client
        self._notes = notes

    def names(self) -> list[str]:
        try:
            return [n for n, _ in self._client.characters().values() if n]
        except ErError:
            return []

    def facts(self, name: str) -> CharFacts:
        """Numbers and patch notes for one character. Raises ErError if dak.gg can't be reached."""
        by_name = {n: cid for cid, (n, _) in self._client.characters().items()}
        cid = by_name.get(name)
        snap = self._client.character_stats().get("characterStatSnapshot") or {}
        rows = snap.get("characterStats") or []
        total_games = sum(r.get("count", 0) for r in rows) or 1
        scored = []
        for r in rows:
            ws = r.get("weaponStats") or []
            n = sum(w.get("count", 0) for w in ws) or 1
            scored.append((sum(w.get("tierScore", 0) * w.get("count", 0) for w in ws) / n, r))
        scored.sort(key=lambda x: -x[0])
        row = next((r for _, r in scored if r.get("key") == cid), None)
        lines = [f"[{name}]"]
        if row is None:
            lines.append("dak.gg 통계에 이 실험체가 없다 (표본 부족)")
        else:
            ws = row.get("weaponStats") or []
            games = sum(w.get("count", 0) for w in ws) or 1
            win = sum(w.get("win", 0) for w in ws)
            top3 = sum(w.get("top3", 0) for w in ws)
            place = sum(w.get("place", 0) for w in ws)
            main = max(ws, key=lambda w: w.get("count", 0)) if ws else {}
            rank = 1 + next(i for i, (_, r) in enumerate(scored) if r is row)
            tier = main.get("tier", "?")
            patch = snap.get("patch")
            ver = f"{patch // 1000}.{patch % 1000 // 10}" if isinstance(patch, int) else "현재"
            lines.append(f"{ver} 패치, 랭크 다이아 이상 최근 3일 기준 (표본 {games:,}판)")
            lines.append(f"티어 {_TIER_WORDS.get(tier, tier)}, 실험체 {len(scored)}명 중 성능 {rank}위, 승률 {win / games * 100:.1f}%, "
                         f"TOP3 {top3 / games * 100:.1f}%, 평균 순위 {place / games:.1f}위, 픽률 {games / total_games * 100:.1f}%")
        if self._notes is not None:
            try:
                all_names = set(self.names())
                for post, text in self._notes.recent(2):
                    for mode, got in by_mode("eternal_return", text.split("\n"), name, all_names):
                        lines.append(f"[{post.title} 에서 {name} / {mode}]")
                        lines.extend(got)
            except NewsError:
                pass
        return CharFacts(name, "\n".join(lines))
