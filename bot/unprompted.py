"""When the bot speaks without being called: a duck, an "엄", a GIF or a one-off line, about once every 3~4 hours,
never at night, and never the same thing twice in a row. Like a real friend dropping into the channel."""
import json
import random
from datetime import datetime, timedelta, timezone
from pathlib import Path

KST = timezone(timedelta(hours=9))  # Korea has no daylight saving, so a fixed offset is exact
INTERVAL_S = (150 * 60, 270 * 60)   # 2.5~4.5 hours between posts: 3.5 hours on average
RECENT_KEPT = 12                    # how many of its own unprompted posts it remembers (to not repeat them)
# A channel nobody is talking in is left alone: the bot speaks up unprompted only when real chat has built up since it last said
# anything there and is still going. One post into a silent channel is the most it ever makes; then it waits for people.
MIN_HUMAN_SINCE = 5                 # people's messages since the bot's own last message in that channel
ACTIVE_WITHIN_S = 2 * 3600          # and the newest of them is no older than this
RETRY_S = (20 * 60, 40 * 60)        # when the moment is wrong (silent channel), look again in 20~40 minutes, not hours later


def chat_is_alive(humans_since_bot: int, newest_human_age_s: float | None) -> bool:
    """Has enough chat built up since the bot last spoke, and is it still going?"""
    return humans_since_bot >= MIN_HUMAN_SINCE and newest_human_age_s is not None and newest_human_age_s <= ACTIVE_WITHIN_S
FIRST_DELAY_S = (30 * 60, 120 * 60)  # after a restart, don't pop up right away
QUIET_HOURS = (1, 9)                # 01:00~09:00 KST: nobody gets pinged
# "duck" is a lone emoji: mostly the 물음표 이렘 now, the 🦆 now and then (Responder._unprompted_emoji)
KIND_WEIGHTS = {"duck": 0.32, "eom": 0.24, "gif": 0.20, "line": 0.20, "sticker": 0.04}  # a random sticker out of nowhere drew "뭐가 조은데": rare now
# each kind's share can be changed in /설정 (자발적 발언 비율); KIND_WEIGHTS are the defaults. Shares are relative: they need
# not add up to 100%, and a kind that can't be used right now (GIF off, no stickers) hands its share to the others.
KIND_SETTINGS = {"duck": "unprompted_emoji_share", "sticker": "unprompted_sticker_share", "gif": "unprompted_gif_share",
                 "line": "unprompted_line_share", "eom": "unprompted_eom_share"}
EOM_LINES = ("엄", "엄준", "엄준식", "랄준", "식준", "엄준엄")


def kind_weights(settings: dict) -> dict[str, float]:
    """Each kind's share as /설정 has it (the default where it was never changed)."""
    return {k: max(0.0, float(settings.get(KIND_SETTINGS[k], w))) for k, w in KIND_WEIGHTS.items()}


class UnpromptedSchedule:
    def __init__(self, rng: random.Random, now: float, interval=INTERVAL_S, first_delay=FIRST_DELAY_S,
                 quiet=QUIET_HOURS, last_post_at: float = 0.0):
        self._rng = rng
        self._interval = interval
        self._quiet = quiet
        # after a restart the gap since its last post still counts (a day of deploys must not mean a day of extra posts)
        self.next_at = self._fit(max(now + rng.uniform(*first_delay), last_post_at + interval[0]))

    def retry(self, now: float) -> None:
        """Not the moment (nobody is talking): look again soon rather than waiting out a whole interval."""
        self.next_at = self._fit(now + self._rng.uniform(*RETRY_S))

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


def choose_kind(rng: random.Random, settings: dict, has_gifs: bool, avoid_kind: str | None = None,
                has_stickers: bool = False) -> str | None:
    """duck / eom / gif / line / sticker by their /설정 shares, minus whatever the switches or the data rule out, and not the
    same kind as last time (unless nothing else is left). None when every kind still possible was set to 0%."""
    kinds = kind_weights(settings)
    if not settings.get("emoji_enabled", True):
        del kinds["duck"]
    if not (settings.get("gif_enabled") and has_gifs):
        del kinds["gif"]
    if not (settings.get("sticker_enabled", True) and has_stickers):
        del kinds["sticker"]
    kinds = {k: w for k, w in kinds.items() if w > 0}
    if avoid_kind in kinds and len(kinds) > 1:
        del kinds[avoid_kind]
    return rng.choices(list(kinds), weights=list(kinds.values()))[0] if kinds else None


class RecentUnprompted:
    """What the bot dropped into the channel on its own lately (kept across restarts), so it does not say it again."""

    def __init__(self, path):
        self._path = Path(path)
        try:
            self._items: list[dict] = list(json.loads(self._path.read_text(encoding="utf-8")).get("items", []))
        except (OSError, ValueError):
            self._items = []

    def add(self, kind: str, messages: list[str], gif: str | None, at: float = 0.0) -> None:
        self._items = (self._items + [{"kind": kind, "text": " ".join(messages), "gif": gif or "", "at": at}])[-RECENT_KEPT:]
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"items": self._items}, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass

    def last_at(self) -> float:
        """When it last posted unprompted (0 if never), kept across restarts."""
        return float(self._items[-1].get("at") or 0) if self._items else 0.0

    def last_kind(self) -> str | None:
        return self._items[-1]["kind"] if self._items else None

    def texts(self) -> list[str]:
        return [i["text"] for i in self._items if i.get("text")]

    def gifs(self) -> set[str]:
        return {i["gif"] for i in self._items if i.get("gif")}
