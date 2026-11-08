"""Keep learning while the bot runs.

- Every new message from the real 윤수 becomes a reply example (source "live").
- A bot reply that friends react to with a "like" emoji becomes an example too (source "liked").
- A bot reply that gets 👎 is remembered as "don't say this" (disliked.json).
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
_MARKER_PREFIXES = ("[사진/파일]", "[스티커:", "[임베드]", "[첨부:")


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

    def add(self, context: list[dict], text: str, source: str = "live") -> bool:
        """Store one example. Returns False when there is nothing learnable or it hits the blocklist."""
        reply, gifs = _clean(text)
        if not reply and not gifs:
            return False
        joined = " ".join([c["text"] for c in context] + [reply]).lower()
        if any(w in joined for w in self._blocklist):
            return False
        row = {"context": context, "reply": [reply] if reply else [], "gifs": gifs, "source": source}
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
