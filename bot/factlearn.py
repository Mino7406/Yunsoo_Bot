"""Facts the bot picks up from the chat by itself, without anyone saying "기억해". Every so often the recent conversation is read
once by the LLM, which lists durable things the friends said about themselves or each other (school, games, habits, who is better
at what). A small model invents things, so nothing is taken on its word: every fact must come with a quote that really is in one
of the friends' messages (the bot's own lines never count), be about a person in the roster, and only what someone said
about THEMSELVES is saved right away; the rest waits in facts_pending.json for a person to approve."""
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path

from bot.factfilter import usable_fact

MAX_FACT_CHARS = 70
MAX_PENDING = 60
MIN_NEW_MESSAGES = 6           # a quiet channel is not worth a model call
MAX_LINES = 200                # the most one channel is fetched for (the first pass reads all of it, later passes only what is new)
CONTEXT_LINES = 15             # lines before the first new one, so a half-finished exchange makes sense
RUN_EVERY_S = 10 * 60          # near-continuous: a short batch of new chat is read every ten minutes
# a first-person word: without one, even a friend's own sentence may be about somebody else ("종률이 롤 함"), so it waits for approval
_SELF = re.compile(r"(?<![가-힣])(?:내가|나는|난|저는|제가|내|제|나|저|나도|나의|우리)(?![가-힣])")
_CRUDE = re.compile(r"후방|19금|야짤|ㅇㅎ|섹[스시]|좆|자지|보지|씹[년놈]|ㅅㅅ|딸[딸감]|노모|성인\s?(?:물|짤)|강간|자살|죽여|죽이")
_REAL = "우윤수(본체)"


@dataclass(frozen=True)
class Line:
    author_id: int
    name: str       # real name from the roster (or the Discord name)
    text: str
    human: bool     # False for the bot's own lines


SYSTEM = (
    "너는 디스코드 서버 '감비아' 친구들의 대화에서 '오래 가는 사실'만 뽑는 정리 담당이다. 사실의 예: 학교·직업·사는 곳, 하는 게임과 주력, "
    "누가 누구보다 잘함/못함, 습관·취향·싫어하는 것, 별명, 친구 사이 관계. 일시적인 상황(지금 밥 먹음, 오늘 피곤함)은 뺀다.\n"
    "- 대화에서 누가 직접 말한 것만 쓴다. 추측·짐작·일반 상식은 절대 쓰지 마라. 확실하지 않으면 빼라. 없으면 []만 출력해라.\n"
    "- 각 항목마다 quote에 그 사실을 말한 메시지의 문장을 **대화 원문 그대로** 복사해라 (한 글자도 바꾸지 마라). 원문에 없는 quote는 버려진다.\n"
    "- subject는 사실의 주인공 이름 ([사람들] 목록에 있는 이름 그대로). 진짜 우윤수 본인 얘기는 \"우윤수(본체)\"라고 써라. 윤수봇(봇)에 대한 말은 쓰지 마라.\n"
    "- fact는 '이름은/는 ...임' 꼴의 짧은 한 문장 (70자 이내, 반말·음슴체). 선정적·혐오·욕설만 있는 것은 빼라.\n"
    "- 최대 8개. JSON 배열만 출력하고 다른 말은 쓰지 마라: "
    '[{"subject": "...", "fact": "...", "quote": "..."}]')


def transcript(lines: list[Line]) -> str:
    return "\n".join(f"[{l.name}{'' if l.human else '(봇)'}] {l.text}" for l in lines)[-12000:]


def prompt_for(lines: list[Line], roster: list[str], known: list[str]) -> str:
    return ("[사람들] " + ", ".join(roster) + "\n[이미 아는 사실 (다시 쓰지 마라)]\n" + "\n".join(f"- {f}" for f in known[-40:]) +
            "\n\n[대화]\n" + transcript(lines))


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", s).lower()


@dataclass(frozen=True)
class Learned:
    subject: str
    fact: str
    quote: str
    by: str           # who said it
    about_self: bool  # they said it about themselves: saved at once


def parse(raw: str, lines: list[Line], roster: list[str], known: list[str], blocklist=()) -> list[Learned]:
    """The facts in the model's answer that hold up: a real quote from a friend, a person from the roster, a clean sentence."""
    start, end = raw.find("["), raw.rfind("]")
    if start < 0 or end <= start:
        return []
    try:
        items = json.loads(raw[start:end + 1])
    except ValueError:
        return []
    people = set(roster) | {_REAL}
    human = [l for l in lines if l.human]
    have = {_norm(f) for f in known}
    out: list[Learned] = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        subject, fact, quote = (str(it.get(k, "")).strip() for k in ("subject", "fact", "quote"))
        fact = " ".join(fact.split())
        if subject not in people or not fact or len(fact) > MAX_FACT_CHARS or len(_norm(quote)) < 4:
            continue
        if not usable_fact(fact) or _CRUDE.search(fact) or any(w in fact.lower() for w in blocklist) or _norm(fact) in have:
            continue
        said = next((l for l in human if _norm(quote) in _norm(l.text)), None)  # the quote must really be in a friend's message
        if said is None or subject not in fact or any(o.fact == fact for o in out):
            continue
        mine = said.name == subject or (subject == _REAL and said.name in (_REAL, "우윤수"))
        out.append(Learned(subject, fact, quote[:100], said.name, mine and bool(_SELF.search(quote))))
    return out[:8]


class Pending:
    """Facts waiting for a person to say yes (facts_pending.json): what was said, by whom, and the proof."""

    def __init__(self, path):
        self._path = Path(path)
        try:
            self.items: list[dict] = list(json.loads(self._path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            self.items = []

    def add(self, l: Learned) -> bool:
        if any(i["fact"] == l.fact for i in self.items):
            return False
        self.items = (self.items + [{"fact": l.fact, "by": l.by, "quote": l.quote, "at": int(time.time())}])[-MAX_PENDING:]
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self.items, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass
        return True


    def drain(self) -> list[dict]:
        """Hand over everything that was waiting and empty the file (facts are now approved automatically)."""
        items, self.items = self.items, []
        if items:
            try:
                self._path.write_text("[]", encoding="utf-8")
            except OSError:
                pass
        return items


class State:
    """Where the last pass stopped in each channel, so a quiet channel costs nothing and no message is read twice."""

    def __init__(self, path):
        self._path = Path(path)
        try:
            d = json.loads(self._path.read_text(encoding="utf-8"))
            self.last_ids: dict[str, int] = {k: int(v) for k, v in d.get("last_ids", {}).items()}
            self.last_run: float = float(d.get("last_run", 0))
        except (OSError, ValueError):
            self.last_ids, self.last_run = {}, 0.0

    def due(self, now: float) -> bool:
        return now - self.last_run >= RUN_EVERY_S

    def save(self, now: float) -> None:
        self.last_run = now
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"last_run": now, "last_ids": self.last_ids}), encoding="utf-8")
        except OSError:
            pass
