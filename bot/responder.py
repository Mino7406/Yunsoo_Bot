"""Turn an LLM call into what the bot actually sends, with fallbacks so it never goes silent on errors."""
import logging
import random
from dataclasses import dataclass

from bot.llm import LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, Provider
from bot.persona import ChatLine, ExampleIndex, PersonaData, build_prompt

QUOTA_MESSAGE = "아. 씨12발 한도 끝남;; ㅂㅂ."
log = logging.getLogger("yunsoo.responder")


@dataclass
class Outcome:
    messages: list[str]
    gif: str | None
    end_session: bool


class Responder:
    def __init__(self, data: PersonaData, index: ExampleIndex, provider: Provider,
                 rng: random.Random | None = None):
        self._data = data
        self._index = index
        self._provider = provider
        self._rng = rng or random.Random()
        self.stats = {"calls": 0, "blocked": 0, "fallbacks": 0, "rate_limited": 0}

    def _call(self, history: list[ChatLine], farewell: bool) -> LLMReply | None:
        """LLMReply, or None when blocked twice or the server is down. Raises LLMRateLimited."""
        system, prompt = build_prompt(self._data, self._index, history, farewell=farewell)
        for attempt in range(2):
            self.stats["calls"] += 1
            try:
                return self._provider.generate(system, prompt if attempt == 0 else prompt + "\n(짧게)")
            except LLMBlocked as e:
                self.stats["blocked"] += 1
                log.warning("LLM blocked (attempt %d): %s", attempt + 1, e)
            except LLMUnavailable as e:
                log.warning("LLM unavailable: %s", e)
                return None
        return None

    def _gif(self, url: str | None) -> str | None:
        s = self._data.settings
        if not url or not s.get("gif_enabled") or url not in self._data.gifs:
            return None
        return url if self._rng.random() < float(s.get("gif_probability", 0)) else None

    def respond(self, history: list[ChatLine]) -> Outcome:
        try:
            r = self._call(history, farewell=False)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        if r is None:
            self.stats["fallbacks"] += 1
            return Outcome([self._rng.choice(self._data.short_replies)], None, False)
        if not r.reply:
            return Outcome([], None, False)
        return Outcome(r.messages, self._gif(r.gif), False)

    def farewell(self, history: list[ChatLine]) -> Outcome:
        try:
            r = self._call(history, farewell=True)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        if r is None or not r.reply or not r.messages:
            self.stats["fallbacks"] += 1
            return Outcome([self._rng.choice(self._data.farewells)], None, True)
        return Outcome(r.messages, None, True)
