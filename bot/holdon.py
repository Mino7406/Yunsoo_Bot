"""A record takes a few seconds to look up, and a silent bot looks stuck. So it says "ㅈㅁ" the way a friend would, shows that it is typing, and
takes the word back once the answer is there. Only what really looks something up calls begin(); a quick answer never gets a word."""
import asyncio
import contextlib
import logging
import random
import time
from contextvars import ContextVar

log = logging.getLogger("yunsoo.holdon")
AFTER_S = 1.5                    # since the message was taken up: an answer that is quicker needs no word
AGAIN_S = 7.0                    # still nothing: the word changes, so that it is seen to be alive
WORDS = ("ㅇㅋ", "ㅈㅁ", "ㄱㄷ", "ㄱㄷㄱㄷ", "잠만", "잠깐만", "기다려봐", "ㅇㅋ ㅈㅁ", "ㅇㅋ 기다려봐")
STILL = ("좀만 더 ㄱㄷ", "아직 찾는 중 ㅈㅁ", "오래 걸리네 ㄱㄷ", "아직임 잠만")
_current: ContextVar["Waiting | None"] = ContextVar("waiting", default=None)


class Waiting:
    """One message being answered in one channel."""

    def __init__(self, channel, rng: random.Random):
        self._channel, self._rng = channel, rng
        self._since = time.monotonic()
        self._loop = asyncio.get_running_loop()
        self.word_id: int | None = None
        self._answered = asyncio.Event()
        self._task: asyncio.Task | None = None

    def begin(self) -> None:
        self._loop.call_soon_threadsafe(self._start)      # the answer is written in a thread of its own, and may only find out there that it has to search

    def _start(self) -> None:
        if self._task is None and not self._answered.is_set():
            self._task = asyncio.create_task(self._run())

    async def over(self) -> None:
        self._answered.set()
        if self._task is not None:
            await self._task

    async def _answered_within(self, seconds: float) -> bool:
        try:
            await asyncio.wait_for(self._answered.wait(), seconds)
            return True
        except TimeoutError:
            return False

    async def _run(self) -> None:
        try:
            async with self._channel.typing():
                if await self._answered_within(max(0.0, self._since + AFTER_S - time.monotonic())):
                    return
                word = await self._channel.send(self._rng.choice(WORDS))
                self.word_id = word.id
                try:
                    for still in self._rng.sample(STILL, len(STILL)):
                        if await self._answered_within(AGAIN_S):
                            break
                        await word.edit(content=still)
                    await self._answered.wait()
                finally:
                    await word.delete()
        except Exception:
            log.warning("could not say that it takes a moment", exc_info=True)      # the answer comes all the same


@contextlib.asynccontextmanager
async def waiting(channel, rng: random.Random):
    """Around the answer to a message. The word is gone at the end, whatever happened."""
    now = Waiting(channel, rng)
    token = _current.set(now)
    try:
        yield now
    finally:
        _current.reset(token)
        await now.over()


def begin() -> None:
    """Something is being looked up from here on. Outside of a message (a button has its own "찾는 중") this does nothing."""
    now = _current.get()
    if now is not None:
        now.begin()


def word_id() -> int | None:
    """The message with the word in it, which is nothing the bot has said to anybody: it is about to be gone."""
    now = _current.get()
    return now.word_id if now is not None else None


async def over() -> None:
    """The answer is there."""
    now = _current.get()
    if now is not None:
        await now.over()
