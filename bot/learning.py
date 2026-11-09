"""Keep learning while the bot runs.

- Every new message from the real 윤수 becomes a reply example (source "live").
- A bot reply that friends react to with a "like" emoji becomes an example too (source "liked").
- A bot reply that gets 👎 is remembered as "don't say this" (disliked.json).
- A bot reply after which the conversation kept going (bot/flow.py) becomes an example too (source "flowed").
"""
import json
import threading
from pathlib import Path
from typing import Literal

from bot.persona import ExampleIndex
from persona.sources import TENOR_RE

LIKE_EMOJI = frozenset({"👍", "🦆", "😂", "🤣", "💯", "👏"})
DISLIKE_EMOJI = frozenset({"👎"})
MAX_DISLIKED = 50
_MARKER_PREFIXES = ("[사진/파일]", "[GIF]", "[스티커:", "[임베드]", "[첨부:")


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


class FactStore:
    """Things friends taught or corrected ("시렌은 이터널 리턴 실험체야") — shown in every prompt so it doesn't repeat the mistake."""

    def __init__(self, path: Path, max_facts: int = 100):
        self._path = path
        self._max = max_facts
        self._lock = threading.Lock()
        self.facts: list[str] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []

    def add(self, fact: str) -> bool:
        fact = " ".join(fact.split())[:120]
        if not fact or fact in self.facts:
            return False
        with self._lock:
            self.facts = (self.facts + [fact])[-self._max:]
            self._path.write_text(json.dumps(self.facts, ensure_ascii=False), encoding="utf-8")
        return True
