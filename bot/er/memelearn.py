"""Memes and slang the bot picks up by itself from the DCinside galleries. Once a day the expressions that keep showing up in
post titles are collected, one short LLM call decides which of them are memes/slang and what they mean and how 윤수 takes them,
and the result is kept (and used like the built-in glossary in bot/memes.py) so a friend's "수아 가슴 말랑말랑" is not a mystery."""
import json
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from bot.er.community import GalleryRow
from bot.er.trends import _CRUDE, _STOP
from bot.memes import MEMES, Meme

MAX_CANDIDATES = 40
MAX_NEW_PER_RUN = 10
MAX_KEPT = 150
RUN_EVERY_S = 22 * 3600
RETRY_EMPTY_S = 3600
FORGET_AFTER_S = 45 * 24 * 3600   # a meme not seen in the galleries for this long is dropped


# a "how to take it" that asks the friend what it means is the very thing the bot must not do
_ASKS_BACK = re.compile(r"뭔데|뭐임|뭐야|뭔가요|궁금|[?？]\s*$|뭔지\s?물")
# words that are never a meme: profanity, gallery tags ("싱갤"), and the grammar of ordinary sentences
_PLAIN = re.compile(r"갤$|갤러리|씨발|시발|병신|지랄|존나|좆|ㅅㅂ|(?:하는데|는데|니까|으면|해서|하게|하다|있음|없음|같음|인데|에서|이다|인가|거나|라고|때문|보다|처럼|했는데|한데|하면|했음|된다|한다)$")
_COMMON = {"근황", "개추", "스킨", "그렇게", "얼마나", "대체", "알아보자", "안녕하세요", "추천좀", "닉네임", "모바일", "내가", "나도", "이거", "이건", "근데", "하는데",
           "질문", "후기", "공유", "정보", "사진", "영상", "이벤트", "업데이트", "패치", "소식", "뉴스", "오늘", "내일", "어제", "요즘", "진짜", "그냥", "너무", "사람",
           "때문", "어떻게", "이유", "생각", "문제", "방법", "결과", "경기", "대회", "시즌", "랭크", "티어", "챌린지", "콜라보"}


@dataclass(frozen=True)
class Candidate:
    phrase: str
    count: int
    samples: list[str]


def candidates(titles_by_gallery: dict[str, list[GalleryRow]], names: set[str], known: list[str]) -> list[Candidate]:
    """Words and word pairs that keep showing up in titles (in at least two different posts), minus what is already known:
    ordinary stop words, character names, and the built-in glossary."""
    seen_posts: dict[str, set[tuple[str, int]]] = defaultdict(set)
    samples: dict[str, list[str]] = defaultdict(list)
    for gallery, rows in titles_by_gallery.items():
        for r in rows:
            if r.is_notice or _CRUDE.search(r.title):
                continue
            title = re.sub(r"^\s*\[[^\]]{1,8}\]\s*", "", r.title)  # "[싱갤] ..." is the gallery's tag, not part of what was said
            words = [re.sub(r"[^가-힣A-Za-z0-9]", "", w) for w in title.split()]
            words = [w for w in words if len(w) >= 2 and not _PLAIN.search(w)]
            # the words exactly as written (a meme ending in "랑" or "이" must not lose it to particle stripping), and word pairs
            grams = set(words) | {f"{a} {b}" for a, b in zip(words, words[1:])}
            for g in grams:
                seen_posts[g].add((gallery, r.no))
                if len(samples[g]) < 2:
                    samples[g].append(title[:40])
    out = []
    for g, posts in seen_posts.items():
        parts = g.split()
        if len(posts) < 2 or g in names or any(p in _STOP or p in _COMMON or p in names for p in parts) or g.isdigit():
            continue
        if any(m.pattern.search(g) for m in MEMES) or any(k in g for k in known):
            continue
        out.append(Candidate(g, len(posts), samples[g]))
    out.sort(key=lambda c: (-c.count, -len(c.phrase)))
    return out[:MAX_CANDIDATES]


SYSTEM = (
    "너는 한국 인터넷 커뮤니티의 은어·밈·유행어 해설자다. 아래 [후보]는 디시인사이드 갤러리 글 제목에서 자주 나온 표현이다. "
    "이 중에서 '밈·은어·유행어·커뮤니티 속어·유저들만 아는 드립'이라고 확신하는 것만 골라라.\n"
    "- 후보의 대부분은 평범한 단어나 문장 조각이다. 기준은 '처음 보는 사람은 뜻을 모를 만한 유행어·신조어·속어·드립'이다. "
    "회사·게임·팀·선수·방송인·캐릭터·아이템·지명 이름, 게임 공략·전술 용어, 갤러리 말머리, 평범한 단어나 문장 조각은 모두 밈이 아니니 빼라. "
    "확실하지 않으면 빼라. 밈이 하나도 없으면 []만 출력해라 (없는 게 정상인 날이 많다).\n"
    "- 특정 집단 혐오, 인물 비하, 노골적인 성적 표현은 빼라. 선정적인 드립이라도 게임 캐릭터를 두고 하는 가벼운 농담이면 뜻만 중립적으로 적어라.\n"
    "- 각 항목: phrase(후보에 쓰인 그대로), meaning(뜻 한 줄, 50자 안팎, 어느 게임/커뮤니티 말인지 포함), "
    "reply(친구가 이 말을 했을 때 윤수가 받는 법 한 줄: 짧게 맞장구치거나 받아치기, 노골적인 묘사는 하지 않기. "
    "무뚝뚝한 반말 지시문으로 써라 (예: \\\"'ㅇㅇ 알지'로 짧게 받는다\\\"). 질문으로 끝내거나 '뭔데/궁금/뭐임'으로 되묻는 말은 금지).\n"
    f"- 최대 {MAX_NEW_PER_RUN}개. JSON 배열만 출력하고 다른 말은 쓰지 마라: "
    '[{"phrase": "...", "meaning": "...", "reply": "..."}]')


def prompt_for(cands: list[Candidate]) -> str:
    return "[후보]\n" + "\n".join(f"- {c.phrase} (글 {c.count}개) 예: " + " / ".join(c.samples) for c in cands)


def parse_memes(raw: str, cands: list[Candidate]) -> list[dict]:
    """The memes in the model's answer, only ones that really were candidates and have a meaning."""
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(raw[start:end + 1])
    except ValueError:
        return []
    allowed = {c.phrase for c in cands}
    out = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        phrase, meaning, reply = (str(it.get(k, "")).strip() for k in ("phrase", "meaning", "reply"))
        if (phrase in allowed and 2 <= len(phrase) <= 30 and meaning and reply and not _CRUDE.search(phrase + meaning)
                and not _ASKS_BACK.search(reply)):
            out.append({"phrase": phrase, "meaning": meaning[:120], "reply": reply[:120]})
    return out[:MAX_NEW_PER_RUN]


class LearnedMemes:
    def __init__(self, path, clock=time.time):
        self._path = Path(path)
        self._clock = clock
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self.memes: list[dict] = list(data.get("memes", []))
            self.last_run: float = float(data.get("last_run", 0))
        except (OSError, ValueError):
            self.memes, self.last_run = [], 0.0

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"last_run": self.last_run, "memes": self.memes}, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def due(self) -> bool:
        """Once a day; and while nothing has been learned yet, once an hour (a first try that got no answer is not a result)."""
        age = self._clock() - self.last_run
        return age >= RUN_EVERY_S or (not self.memes and age >= RETRY_EMPTY_S)

    def merge(self, found: list[dict], seen_phrases: set[str]) -> int:
        """Add new memes, refresh the ones seen again, forget the stale. Returns how many were new."""
        now = self._clock()
        by_phrase = {m["phrase"]: m for m in self.memes}
        new = 0
        for f in found:
            if f["phrase"] in by_phrase:
                by_phrase[f["phrase"]]["seen"] = now
            else:
                # auto-approved on purpose (owner's call): a small model guesses meanings from titles and some are wrong;
                # set "approved": false in learned_memes.json to switch one off
                by_phrase[f["phrase"]] = {**f, "learned": now, "seen": now, "approved": True}
                new += 1
        for p in seen_phrases & set(by_phrase):
            by_phrase[p]["seen"] = now
        kept = [m for m in by_phrase.values() if now - m.get("seen", now) < FORGET_AFTER_S]
        self.memes = sorted(kept, key=lambda m: -m.get("seen", 0))[:MAX_KEPT]
        self.last_run = now
        self._save()
        return new

    def as_memes(self) -> list[Meme]:
        """Only the approved ones are used in the prompt (new ones are approved automatically; set "approved": false to disable one)."""
        out = []
        for m in self.memes:
            if not m.get("approved"):
                continue
            pattern = r"\s?".join(re.escape(p) for p in m["phrase"].split())
            out.append(Meme(m["phrase"], re.compile(pattern, re.I), m["meaning"], m["reply"]))
        return out
