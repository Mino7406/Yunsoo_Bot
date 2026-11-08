"""Turn an LLM call into what the bot actually sends, with fallbacks so it never goes silent on errors."""
import datetime
import logging
import random
import re
from dataclasses import dataclass

from bot.gameinfo import InfoQuestion
from bot.llm import LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, Provider
from bot.persona import ChatLine, ExampleIndex, PersonaData, _bigrams, build_prompt, retrieval_query
from bot.trigger import is_invocation, strip_invocation

QUOTA_MESSAGE = "아. 씨12발 한도 끝남;; ㅂㅂ."
# instant reactions to a bare "하이 윤수" (user-specified feel), no LLM call
GREETINGS = ("왜", "왜 이년아.", "왜 이씨1발아", "왜 날 부름", "뭐", "왜 불러 시1발", "ㅇ")
log = logging.getLogger("yunsoo.responder")
_URL_RE = re.compile(r"https?://\S+")


def is_bare_invocation(texts: list[str]) -> bool:
    """True when the batch is just one '하이 윤수' with nothing else said."""
    return len(texts) == 1 and is_invocation(texts[0]) and not strip_invocation(texts[0]).strip(" ~!.,?")


def pick_gif(gifs: dict[str, dict], query: str, rng: random.Random) -> str:
    """Best context match among 윤수's GIFs (slug + what was said when he sent it); no match -> weighted by his use."""
    q = _bigrams(query)
    scored = [(len(q & _bigrams(g["slug"] + " " + " ".join(g.get("contexts", [])))), url) for url, g in gifs.items()]
    best = max(scored)[0] if scored else 0
    if best > 0:
        return rng.choice([url for score, url in scored if score == best])
    urls = list(gifs)
    return rng.choices(urls, weights=[gifs[u].get("count", 1) for u in urls])[0]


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

    def _gif(self, url: str | None, history: list[ChatLine]) -> str | None:
        """A catalog GIF the model picked is always sent; otherwise one of 윤수's GIFs is added at gif_probability."""
        s = self._data.settings
        if not s.get("gif_enabled") or not self._data.gifs:
            return None
        if url and url in self._data.gifs:
            return url
        if self._rng.random() < float(s.get("gif_probability", 0)):
            return pick_gif(self._data.gifs, retrieval_query(history), self._rng)
        return None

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
        return Outcome(messages, self._gif(gif_url, history), False)

    def answer_game(self, history: list[ChatLine], q: InfoQuestion) -> Outcome:
        """Factual game question: web search, answered 윤수-style with a source link. Falls back to chat."""
        search = getattr(self._provider, "search_answer", None)
        if search is None:
            return self.respond(history)
        today = datetime.date.today().isoformat()
        game = f"게임: {q.game_name}\n" if q.game_name else ""
        system = (
            "너는 친구 우윤수처럼 말하는 디스코드 봇이다. 친구가 게임 정보를 물었다. 웹 검색으로 사실을 확인하고 답해라.\n"
            f"오늘 날짜: {today}. 최신 정보를 찾아라.\n" + game +
            "- 검색어는 영어 키워드로 짧게 (예: Warframe latest update). site: 같은 연산자는 쓰지 마라.\n"
            "- 정보는 정확하게. 검색으로 확인 못 한 건 지어내지 말고 모른다고 해라.\n"
            "- 말투는 윤수처럼 반말·음슴체로 무심하게, 1~3줄로 짧게. 존댓말·친절한 설명조·목록·마크다운 금지.\n"
            "- 출처 링크는 쓰지 마라 (따로 붙인다)."
        )
        convo = "\n".join(f"{'▶ ' if l.new else ''}{l.author}: {l.text}" for l in history[-8:])
        prompt = f"[최근 대화]\n{convo}\n\n▶ 질문에 답해라."
        self.stats["calls"] += 1
        try:
            ans = search(system, prompt, q.domains)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        except (LLMBlocked, LLMUnavailable) as e:
            log.warning("search failed, chatting instead: %s", e)
            return self.respond(history)
        msgs = [_URL_RE.sub("", m).replace("**", "").strip() for m in ans.messages]
        msgs = [m for m in msgs if m]
        if ans.source:
            msgs.append(f"출처: <{ans.source}>")
        return Outcome(msgs, None, False)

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
