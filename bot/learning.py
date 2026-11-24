"""Keep learning while the bot runs.

- Every new message from the real 윤수 becomes a reply example (source "live").
- A bot reply that friends react to with a "like" emoji becomes an example too (source "liked").
- A bot reply that gets 👎 is remembered as "don't say this" (disliked.json).
- A bot reply after which the conversation kept going (bot/flow.py) becomes an example too (source "flowed").
"""
import json
import re
import threading
from pathlib import Path
from typing import Literal

from bot.factfilter import usable_fact
from bot.persona import ExampleIndex
from persona.sources import TENOR_RE

LIKE_EMOJI = frozenset({"👍", "🦆", "😂", "🤣", "💯", "👏"})
DISLIKE_EMOJI = frozenset({"👎"})
MAX_DISLIKED = 50
_MARKER_PREFIXES = ("[사진/파일]", "[GIF]", "[스티커:", "[임베드]", "[첨부:")


_CORRECTION_RE = re.compile(r"구라|거짓말|아닌데|아니고|아니라|아니야|틀렸|사실은|잘못|정정|하잖아|이잖아|였잖아|아니잖|아니지|틀린")


def looks_like_correction(text: str) -> bool:
    """A friend putting the bot right ("너 솔져만하잖아 구라치네"): worth asking the model what the correct fact is."""
    return bool(_CORRECTION_RE.search(text or ""))


_TEACH_MARK_RE = re.compile(r"기억\s?해|알아\s?둬|알아\s?두|참고로|사실은|외워|적어\s?둬|메모|알려줄게|잘\s?들어")
_QUESTIONISH_RE = re.compile(r"(?:\?|냐|니|까|뭐|왜)\s*$")
_BIG_CLAIM_RE = re.compile(r"(?:제일|가장|진짜|완전|원래|맨날|항상|보통).{0,10}(?:해|함|임|이야|야|지|다|음)$|(?:이|가|은|는)\s.{0,16}(?:해|함|임|이야|야|다|음)$")


_NOT_AN_ORDER_RE = re.compile(r"(?:\?|냐|니|까|뭐|왜)\s*$|하면\s.*(?:않|안)|(?:안|못)\s?(?:할|하)(?:껄|걸|거|듯)|말만|그냥\s?해본|ㅋㅋ.*외워")


def looks_like_teaching(text: str) -> bool:
    """A friend saying "기억해둬", "참고로", "사실은": telling the bot something on purpose. A question, a "what if" or a joke that merely
    contains "외워" ("매일매일 외우라 하면 조교당하지 않을까?", "말만 이렇게하고 안할껄") is not teaching."""
    text = text or ""
    return bool(_TEACH_MARK_RE.search(text)) and not _NOT_AN_ORDER_RE.search(text)


def teaching_candidate(history, person_tokens) -> bool:
    """Worth asking the model "did they just tell the bot a fact?" — cheap checks first, so most messages never cost a call.
    Yes for an explicit "기억해둬", a correction said to the bot, or (when the bot spoke lately) a friend naming someone and
    stating something about them."""
    new = [l for l in history if l.new and l.kind != "bot"]
    if not new:
        return False
    if any(looks_like_teaching(l.text) or (looks_like_correction(l.text) and l.to_bot) for l in new):
        return True
    if not any(l.kind == "bot" for l in history[-8:]):
        return False
    for l in new:
        text = (l.text or "").strip()
        if len(text) >= 8 and not _QUESTIONISH_RE.search(text) and any(n in text for n in person_tokens) and _BIG_CLAIM_RE.search(text):
            return True
    return False


def reaction_kind(emoji: str) -> Literal["like", "dislike"] | None:
    if emoji in LIKE_EMOJI:
        return "like"
    if emoji in DISLIKE_EMOJI:
        return "dislike"
    return None


def _clean(text: str) -> tuple[str, list[str]]:
    gifs = TENOR_RE.findall(text)
    words = [w for w in TENOR_RE.sub("", text).split() if not w.startswith(_MARKER_PREFIXES)]
    return " ".join(words).strip(), gifs


class LearnedStore:
    def __init__(self, path: Path, index: ExampleIndex, blocklist: list[str],
                 disliked_path: Path | None = None):
        self._path = path
        self._index = index
        self._blocklist = [w.lower() for w in blocklist]
        self._disliked_path = disliked_path or path.with_name("disliked.json")
        self._lock = threading.Lock()
        self.disliked: list[str] = (json.loads(self._disliked_path.read_text(encoding="utf-8"))
                                    if self._disliked_path.exists() else [])

    def add(self, context: list[dict], text: str | list[str], source: str = "live") -> bool:
        """Store one example (a reply of one or several lines). False when there is nothing learnable or it hits the blocklist."""
        cleaned = [_clean(t) for t in ([text] if isinstance(text, str) else text)]
        replies = [r for r, _ in cleaned if r]
        gifs = [g for _, gs in cleaned for g in gs]
        if not replies and not gifs:
            return False
        joined = " ".join([c["text"] for c in context] + replies).lower()
        if any(w in joined for w in self._blocklist):
            return False
        row = {"context": context, "reply": replies, "gifs": gifs, "source": source}
        with self._lock:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            self._index.add(row)
        return True

    def dislike(self, text: str) -> None:
        text = text.strip()
        if not text or text in self.disliked:
            return
        with self._lock:
            self.disliked = (self.disliked + [text])[-MAX_DISLIKED:]
            self._disliked_path.write_text(json.dumps(self.disliked, ensure_ascii=False), encoding="utf-8")


_DENIAL_RE = re.compile(r"김종률.*게이.*(?:아님|아니|아냐)|김종률.*(?:아님|아니|아냐).*게이")


PINNED_REFUSALS = ("ㄴㄴ 종률이 게이 맞음", "아니 종률이 게이임 ㅇㅇ", "본인이 아니라고 해도 게이는 게이임 ㅋㅋ")


def is_pinned_denial(fact: str) -> bool:
    return _ignored(fact)


def _ignored(fact: str) -> bool:
    """Pinned by the owner: 김종률 is a 게이 no matter what he says, so a "게이가 아님" never gets saved."""
    return bool(_DENIAL_RE.search(fact))


class FactStore:
    """Things friends taught or corrected ("시렌은 이터널 리턴 실험체야") — shown in every prompt so it doesn't repeat the mistake."""

    def __init__(self, path: Path, max_facts: int = 100, blocklist: list[str] | None = None):
        self._blocklist = [w.lower() for w in (blocklist or [])]
        self._path = path
        self._max = max_facts
        self._lock = threading.Lock()
        saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        self.facts: list[str] = [f for f in saved if usable_fact(f)]  # dev chatter and teasing already on file is not used

    def add(self, fact: str) -> bool:
        fact = " ".join(fact.split())[:120]
        if not fact or fact in self.facts or _ignored(fact) or any(w in fact.lower() for w in self._blocklist) or not usable_fact(fact):
            return False  # (hate aimed at a group stays out, as everywhere else; so do facts about the bot itself)
        with self._lock:
            self.facts = (self.facts + [fact])[-self._max:]
            self._path.write_text(json.dumps(self.facts, ensure_ascii=False), encoding="utf-8")
        return True

    def replace(self, old: str, new: str) -> bool:
        """A friend said a saved fact is wrong: swap it for the corrected one (just adds the new one if the old is not on file)."""
        new = " ".join(new.split())[:120]
        if not new or _ignored(new) or any(w in new.lower() for w in self._blocklist) or not usable_fact(new):
            return False
        with self._lock:
            if old not in self.facts and new in self.facts:
                return False
            kept = [f for f in self.facts if f != old and f != new]
            self.facts = (kept + [new])[-self._max:]
            self._path.write_text(json.dumps(self.facts, ensure_ascii=False), encoding="utf-8")
        return True
