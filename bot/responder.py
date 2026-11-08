"""Turn an LLM call into what the bot actually sends, with fallbacks so it never goes silent on errors."""
import logging
import random
import re
from dataclasses import dataclass

from bot.llm import LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, Provider
from bot.persona import ChatLine, ExampleIndex, PersonaData, build_prompt
from bot.trigger import is_invocation, strip_invocation

QUOTA_MESSAGE = "아. 씨12발 한도 끝남;; ㅂㅂ."
# instant reactions to a bare "하이 윤수" (user-specified feel), no LLM call
GREETINGS = ("왜", "왜 이년아.", "왜 이씨1발아", "왜 날 부름", "뭐", "왜 불러 시1발", "ㅇ")
log = logging.getLogger("yunsoo.responder")
_URL_RE = re.compile(r"https?://\S+")


def is_bare_invocation(texts: list[str]) -> bool:
    """True when the batch is just one '하이 윤수' with nothing else said."""
    return len(texts) == 1 and is_invocation(texts[0]) and not strip_invocation(texts[0]).strip(" ~!.,?")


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
        system, prompt = build_prompt(self._data, self._index, history, farewell=farewell, rng=self._rng)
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
        # links the model writes inside messages get the same catalog check as the gif field
        gif_url = r.gif
        messages = []
        for m in r.messages:
            for url in _URL_RE.findall(m):
                if gif_url is None and url in self._data.gifs:
                    gif_url = url
            text = _URL_RE.sub("", m).strip()
            if text:
                messages.append(text)
        return Outcome(messages, self._gif(gif_url), False)

    def greet(self) -> Outcome:
        return Outcome([self._rng.choice(GREETINGS)], None, False)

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
