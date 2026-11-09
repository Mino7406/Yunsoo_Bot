"""Learn a little from how friends talk to each other, even when the bot isn't part of it.

Short exchanges between at least two friends are kept (a modest, capped amount) and shown in the prompt as reference
for the vibe, topics and running jokes. They are NOT 윤수's lines, so they never go into the 윤수 example index."""
import json
import threading
from collections import deque
from pathlib import Path

from bot.learning import _clean

MAX_LINE_CHARS = 120


class FriendChatTracker:
    def __init__(self, window_s: float = 180.0, min_lines: int = 3, min_authors: int = 2, cooldown_s: float = 120.0,
                 max_lines: int = 6):
        self._window, self._min_lines, self._min_authors = window_s, min_lines, min_authors
        self._cooldown, self._max = cooldown_s, max_lines
        self._buf: dict[int, deque] = {}
        self._last_saved: dict[int, float] = {}

    def observe(self, channel_id: int, author_id: int, name: str, text: str, now: float,
                is_bot: bool = False, direct: bool = False) -> list[dict] | None:
        """Feed every message. Returns a snippet (list of {author, text}) when a friends-only exchange just formed."""
        buf = self._buf.setdefault(channel_id, deque(maxlen=self._max))
        if is_bot or direct:  # the bot spoke, or someone spoke to it: that is not friend-to-friend talk
            buf.clear()
            return None
        text = (text or "").strip()[:MAX_LINE_CHARS]
        if not text:
            return None
        buf.append((now, author_id, name, text))
        while buf and now - buf[0][0] > self._window:
            buf.popleft()
        if len(buf) < self._min_lines or len({a for _, a, _, _ in buf}) < self._min_authors:
            return None
        if now - self._last_saved.get(channel_id, float("-inf")) < self._cooldown:
            return None
        snippet = [{"author": n, "text": x} for _, _, n, x in buf]
        self._last_saved[channel_id] = now
        buf.clear()
        return snippet


class FriendChatStore:
    def __init__(self, path: Path, blocklist: list[str], cap: int = 300):
        self._path = path
        self._blocklist = [w.lower() for w in blocklist]
        self._cap = cap
        self._lock = threading.Lock()
        self.snippets: list[list[dict]] = []
        if path.exists():
            rows = [json.loads(l) for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
            self.snippets = rows[-cap:]
            if len(rows) > 2 * cap:  # keep the file from growing forever
                path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in self.snippets), encoding="utf-8")

    def add(self, snippet: list[dict]) -> bool:
        lines = []
        for row in snippet:
            text, _ = _clean(row["text"])
            if text:
                lines.append({"author": row["author"], "text": text})
        if len(lines) < 2:
            return False
        if any(w in " ".join(l["text"] for l in lines).lower() for w in self._blocklist):
            return False
        with self._lock:
            with self._path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(lines, ensure_ascii=False) + "\n")
            self.snippets = (self.snippets + [lines])[-self._cap:]
        return True
