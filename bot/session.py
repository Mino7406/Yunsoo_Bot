"""Per-channel conversation mode: invocation, debounced batches, random idle timeout."""
import random
import time
from collections.abc import Callable


class ChannelSession:
    def __init__(self, clock: Callable[[], float] = time.monotonic,
                 rng: random.Random | None = None,
                 debounce_s: float = 2.0,
                 timeout_range: tuple[float, float] = (300.0, 600.0)):
        self._clock = clock
        self._rng = rng or random.Random()
        self._debounce = debounce_s
        self._timeout_range = timeout_range
        self.active = False
        self._pending: list[int] = []
        self._last_msg = 0.0
        self._deadline = 0.0
        self._immediate = False  # the call that opens a session is answered without waiting
        self.start_id: int | None = None  # message that opened the current session

    def on_human_message(self, msg_id: int, invoked: bool) -> None:
        if not self.active and not invoked:
            return
        now = self._clock()
        self._immediate = not self.active and invoked
        if self._immediate:
            self.start_id = msg_id
        self.active = True
        self._pending.append(msg_id)
        self._last_msg = now
        self._deadline = now + self._rng.uniform(*self._timeout_range)

    def take_batch(self) -> list[int] | None:
        if not self.active or not self._pending:
            return None
        if not self._immediate and self._clock() - self._last_msg < self._debounce:
            return None
        self._immediate = False
        batch, self._pending = self._pending, []
        return batch

    def is_expired(self) -> bool:
        return self.active and self._clock() >= self._deadline

    def end(self) -> None:
        self.active = False
        self._pending = []
        self._immediate = False
