"""When the bot speaks without being called: a duck, an "엄", a GIF or a one-off line, a couple of times every few hours,
never at night. Like a real friend dropping into the channel."""
import random
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))  # Korea has no daylight saving, so a fixed offset is exact
INTERVAL_S = (90 * 60, 200 * 60)    # 1~2 posts per 3~4 hours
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


def choose_kind(rng: random.Random, settings: dict, has_gifs: bool) -> str:
    """duck / eom / gif / line, minus whatever the /설정 switches or the data rule out."""
    kinds = dict(KIND_WEIGHTS)
    if not settings.get("emoji_enabled", True):
        del kinds["duck"]
    if not (settings.get("gif_enabled") and has_gifs):
        del kinds["gif"]
    return rng.choices(list(kinds), weights=list(kinds.values()))[0]
