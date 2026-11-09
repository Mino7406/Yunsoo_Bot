"""Per-channel conversation mode: invocation, debounced batches, random idle timeout."""
import random
import time
from collections.abc import Callable


class ChannelSession:
    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 rng: random.Random | None = None,
                 debounce_s: float = 2.0,
                 max_wait_s: float = 8.0,
                 reply_gap_s: float = 3.5,
                 timeout_range: tuple[float, float] = (300.0, 600.0)):
        self._clock = clock
        self._rng = rng or random.Random()
        self._debounce = debounce_s
        self._max_wait = max_wait_s  # answer a non-stop stream anyway after this long
        self._reply_gap = reply_gap_s  # breathing room after the bot speaks, so it doesn't answer every line
        self._last_reply = float("-inf")
        self._first_pending = 0.0
        self._timeout_range = timeout_range
        self.active = False
        self._pending: list[int] = []
        self._last_msg = 0.0
        self._deadline = 0.0
        self._quiet_end = False  # opened by the bot's own unprompted post and nobody has answered yet
        self._direct = False  # someone spoke to the bot itself: answer without the usual gap
        self._immediate = False  # the call that opens a session is answered without waiting
        self.start_id: int | None = None  # message that opened the current session

    def on_human_message(self, msg_id: int, invoked: bool, direct: bool = False) -> None:
        """direct: the message answers or names the bot, so it is not chatter to sit out — no breathing gap."""
        if not self.active and not invoked:
            return
        now = self._clock()
        if direct:
            self._direct = True
        self._quiet_end = False  # a person said something: this is a real conversation now
        self._immediate = not self.active and invoked
        if self._immediate:
            self.start_id = msg_id
        self.active = True
        if not self._pending:
            self._first_pending = now
        self._pending.append(msg_id)
        self._last_msg = now
        self._deadline = now + self._rng.uniform(*self._timeout_range)

    def take_batch(self) -> list[int] | None:
        if not self.active or not self._pending:
            return None
        now = self._clock()
        if not (self._immediate or self._direct) and now - self._last_reply < self._reply_gap:
            return None
        quiet = now - self._last_msg >= self._debounce
        waited_long = now - self._first_pending >= self._max_wait
        if not (self._immediate or quiet or waited_long):
            return None
        self._immediate = False
        self._direct = False
        batch, self._pending = self._pending, []
        return batch

    def take_pending(self) -> list[int]:
        """Messages that came in while a reply was being written, so the reply can take them into account."""
        pending, self._pending = self._pending, []
        return pending

    def requeue(self, ids: list[int]) -> None:
        """Put taken messages back to be answered on a later tick."""
        if ids:
            self._first_pending = self._first_pending if self._pending else self._clock()
            self._pending = list(ids) + self._pending

    def open_unprompted(self, timeout_range: tuple[float, float] = (180.0, 300.0)) -> None:
        """The bot just said something unasked. Stay open briefly so a reply gets a real answer; if nobody bites,
        the session closes silently (ends_quietly) instead of saying goodbye to nobody."""
        self.active = True
        self.start_id = None
        self._pending = []
        self._immediate = False
        self._direct = False
        self._quiet_end = True
        self._deadline = self._clock() + self._rng.uniform(*timeout_range)

    def ends_quietly(self) -> bool:
        return self._quiet_end

    def is_expired(self) -> bool:
        return self.active and self._clock() >= self._deadline

    def end(self) -> None:
        self.active = False
        self._pending = []
        self._immediate = False
        self._direct = False
        self._quiet_end = False

    def mark_replied(self) -> None:
        self._last_reply = self._clock()

    def resume(self, start_id: int | None, pending: list[int]) -> None:
        """Pick a conversation back up after a restart: messages that came in while the bot was down get answered."""
        now = self._clock()
        self.active = True
        self.start_id = start_id
        self._pending = list(pending)
        self._first_pending = now
        self._last_msg = now
        self._immediate = False
        self._deadline = now + self._rng.uniform(*self._timeout_range)
