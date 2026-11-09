"""When the bot speaks without being called: a duck, an "엄", a GIF or a one-off line, about once every 3~4 hours,
never at night, and never the same thing twice in a row. Like a real friend dropping into the channel."""
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))  # Korea has no daylight saving, so a fixed offset is exact
INTERVAL_S = (150 * 60, 270 * 60)   # 2.5~4.5 hours between posts: 3.5 hours on average
RECENT_KEPT = 12                    # how many of its own unprompted posts it remembers (to not repeat them)
FIRST_DELAY_S = (30 * 60, 120 * 60)  # after a restart, don't pop up right away
QUIET_HOURS = (1, 9)                # 01:00~09:00 KST: nobody gets pinged
KIND_WEIGHTS = {"duck": 0.35, "eom": 0.25, "gif": 0.20, "line": 0.20}
EOM_LINES = ("엄", "엄준", "엄준식", "랄준", "식준", "엄준엄")


class UnpromptedSchedule:
    def __init__(self, rng: random.Random, now: float, interval=INTERVAL_S, first_delay=FIRST_DELAY_S,
                 quiet=QUIET_HOURS):
        self._rng = rng
        self._interval = interval
        self._quiet = quiet
        self.next_at = self._fit(now + rng.uniform(*first_delay))

    def _in_quiet(self, ts: float) -> bool:
        return self._quiet[0] <= datetime.fromtimestamp(ts, KST).hour < self._quiet[1]

    def _fit(self, ts: float) -> float:
        """Push a time that lands in the quiet hours to the morning, a little after waking time."""
        if not self._in_quiet(ts):
            return ts
        wake = datetime.fromtimestamp(ts, KST).replace(hour=self._quiet[1], minute=0, second=0, microsecond=0)
        return wake.timestamp() + self._rng.uniform(0, 3600)

    def due(self, now: float) -> bool:
        return now >= self.next_at and not self._in_quiet(now)

    def done(self, now: float) -> None:
        self.next_at = self._fit(now + self._rng.uniform(*self._interval))


def choose_kind(rng: random.Random, settings: dict, has_gifs: bool, avoid_kind: str | None = None) -> str:
    """duck / eom / gif / line, minus whatever the /설정 switches or the data rule out, and not the same kind as last time."""
    kinds = dict(KIND_WEIGHTS)
    if not settings.get("emoji_enabled", True):
        del kinds["duck"]
    if not (settings.get("gif_enabled") and has_gifs):
        del kinds["gif"]
    if avoid_kind in kinds and len(kinds) > 1:
        del kinds[avoid_kind]
    return rng.choices(list(kinds), weights=list(kinds.values()))[0]


class RecentUnprompted:
    """What the bot dropped into the channel on its own lately (kept across restarts), so it does not say it again."""

    def __init__(self, path):
        self._path = Path(path)
        try:
            self._items: list[dict] = list(json.loads(self._path.read_text(encoding="utf-8")).get("items", []))
        except (OSError, ValueError):
            self._items = []

    def add(self, kind: str, messages: list[str], gif: str | None) -> None:
        self._items = (self._items + [{"kind": kind, "text": " ".join(messages), "gif": gif or ""}])[-RECENT_KEPT:]
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"items": self._items}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def last_kind(self) -> str | None:
        return self._items[-1]["kind"] if self._items else None

    def texts(self) -> list[str]:
        return [i["text"] for i in self._items if i.get("text")]

    def gifs(self) -> set[str]:
        return {i["gif"] for i in self._items if i.get("gif")}
