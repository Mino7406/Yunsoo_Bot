"""Learning from how conversations actually go, with no 👍 needed.

After the bot answers, watch the next couple of minutes. If friends keep talking with it (at least one reply or
mention aimed at the bot, plus enough follow-ups), that answer worked: it becomes a "flowed" example. If someone
answers with confusion ("뭔소리", or a bare "?" from the person it answered), it was a bad answer. Being told to go
away, friends only talking among themselves, or someone else calling the bot about something new teaches nothing."""
import re
from dataclasses import dataclass, field

from bot.persona import demeaning
from bot.trigger import is_dismissal

_CONFUSED_RE = re.compile(r"뭔\s?소리|뭐라는|뭐라고\s?하는|무슨\s?소리|무슨\s?말|이해가?\s?안|뭔\s?말")
_LAUGH_RE = re.compile(r"ㅋ|ㅎ")
_EMPHASIS_SWEAR_RE = re.compile(r"^\s*(?:아\s*)?(?:ㅅㅂ|시발|씨발|시1발)(?=\s|$)")  # "ㅅㅂ 진짜임?": surprise, not an insult
def _insult(text: str) -> bool:
    """A friend running the bot down: an insult with no laugh, not counting a swear said in surprise at the start."""
    return not _LAUGH_RE.search(text) and demeaning(_EMPHASIS_SWEAR_RE.sub("", text))


_BARE_QUESTION_RE = re.compile(r"\s*(?:엥|에|뭐|응)?\s*[?？]+\s*")  # "?", "??", "엥?": did not get what the bot said


@dataclass
class Follow:
    msg_id: int
    author_id: int
    direct: bool
    text: str
    at: float
    reply_to_bot: bool = False  # a Discord reply to the bot's message itself (not just its name)


@dataclass
class Exchange:
    channel_id: int
    first_msg_id: int  # the bot's first message of this answer (context is read from just before it)
    texts: list[str]
    started: float
    to_author: int | None = None  # the person the bot was answering (None = unknown)
    fight: bool = False           # the turn it answered was an insult at the bot
    follows: list[Follow] = field(default_factory=list)


class FlowTracker:
    def __init__(self, window_s: float = 150.0, min_followups: int = 2):
        self._window = window_s
        self._min = min_followups
        self._open: dict[int, Exchange] = {}
        self._done: list[tuple[str, Exchange]] = []

    def bot_replied(self, channel_id: int, first_msg_id: int, texts: list[str], now: float, to_author: int | None = None,
                    fight: bool = False) -> None:
        """The bot just answered (`to_author`: whom). A previous answer in this channel is settled now (the chat moved on past it)."""
        self._settle(channel_id)
        texts = [t for t in texts if t and t.strip()]
        if texts:
            self._open[channel_id] = Exchange(channel_id, first_msg_id, texts, now, to_author, fight=fight)

    def human_message(self, channel_id: int, msg_id: int, author_id: int, direct: bool, text: str, now: float,
                      reply_to_bot: bool = False) -> None:
        ex = self._open.get(channel_id)
        if ex is not None and now - ex.started <= self._window:
            ex.follows.append(Follow(msg_id, author_id, direct, text or "", now, reply_to_bot))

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
        answered = lambda f: f.direct or f.author_id == ex.to_author   # said to the bot, or by the person it was answering
        if any(answered(f) and _CONFUSED_RE.search(f.text) and not _LAUGH_RE.search(f.text) for f in talk):
            return "confused"
        firsts = {}
        for f in talk:
            firsts.setdefault(f.author_id, f)
        if any(answered(f) and _BARE_QUESTION_RE.fullmatch(f.text) for f in firsts.values()):
            return "confused"
        # trading insults keeps people talking too, but that is a fight, not an answer that worked: learning it made the bot
        # copy its own retorts and grow sharper every day. A swear the bot was asked for that landed is not one.
        if ex.fight or any(answered(f) and _insult(f.text) for f in talk):
            return None
        # whose talking on shows the answer worked: the person it answered, or anyone replying to the bot's line itself. Someone
        # else calling the bot about something new is their own conversation, not a sign this answer landed.
        engaged = {f.author_id for f in talk if f.direct and (ex.to_author is None or f.author_id == ex.to_author or f.reply_to_bot)}
        for author in engaged:
            if sum(f.author_id == author for f in talk) >= self._min:
                return "flowed"
        return None
