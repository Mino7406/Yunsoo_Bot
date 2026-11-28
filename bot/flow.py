"""Learning from how conversations actually go, with no 👍 needed.

After the bot answers, watch the next couple of minutes. If friends keep talking with it (at least one reply or
mention aimed at the bot, plus enough follow-ups), that answer worked: it becomes a "flowed" example. If someone
answers with confusion ("뭔소리"), it was a bad answer. Being told to go away, or friends only talking among
themselves, teaches nothing."""
import re
from dataclasses import dataclass, field

from bot.trigger import is_dismissal

_CONFUSED_RE = re.compile(r"뭔\s?소리|뭐라는|뭐라고\s?하는|무슨\s?소리|무슨\s?말|이해가?\s?안|뭔\s?말")
_LAUGH_RE = re.compile(r"ㅋ|ㅎ")


@dataclass
class Follow:
    msg_id: int
    author_id: int
    direct: bool
    text: str
    at: float


@dataclass
class Exchange:
    channel_id: int
    first_msg_id: int  # the bot's first message of this answer (context is read from just before it)
    texts: list[str]
    started: float
    follows: list[Follow] = field(default_factory=list)


class FlowTracker:
    def __init__(self, window_s: float = 150.0, min_followups: int = 2):
        self._window = window_s
        self._min = min_followups
        self._open: dict[int, Exchange] = {}
        self._done: list[tuple[str, Exchange]] = []

    def bot_replied(self, channel_id: int, first_msg_id: int, texts: list[str], now: float) -> None:
        """The bot just answered. A previous answer in this channel is settled now (the chat moved on past it)."""
        self._settle(channel_id)
        texts = [t for t in texts if t and t.strip()]
        if texts:
            self._open[channel_id] = Exchange(channel_id, first_msg_id, texts, now)

    def human_message(self, channel_id: int, msg_id: int, author_id: int, direct: bool, text: str, now: float) -> None:
        ex = self._open.get(channel_id)
        if ex is not None and now - ex.started <= self._window:
            ex.follows.append(Follow(msg_id, author_id, direct, text or "", now))

    def harvest(self, now: float) -> list[tuple[str, Exchange]]:
        """Exchanges that turned out well ("flowed") or badly ("confused"), each reported once."""
        for channel_id, ex in list(self._open.items()):
            if now - ex.started > self._window:
                self._settle(channel_id)
        done, self._done = self._done, []
        return done

    def _settle(self, channel_id: int) -> None:
        ex = self._open.pop(channel_id, None)
        if ex is None:
            return
        verdict = self._verdict(ex)
        if verdict is not None:
            self._done.append((verdict, ex))

    def _verdict(self, ex: Exchange) -> str | None:
        talk = [f for f in ex.follows if f.text.strip()]
        if any(is_dismissal(f.text, f.direct) for f in talk):
            return None
        if any(f.direct and _CONFUSED_RE.search(f.text) and not _LAUGH_RE.search(f.text) for f in talk):
            return "confused"
        for author in {f.author_id for f in talk if f.direct}:
            if sum(f.author_id == author for f in talk) >= self._min:
                return "flowed"
        return None
