"""Turn an LLM call into what the bot actually sends, with fallbacks so it never goes silent on errors."""
import datetime
import logging
import random
import re
from dataclasses import dataclass

from bot.gameinfo import InfoQuestion
from bot.llm import LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, Provider
from bot.persona import ChatLine, ExampleIndex, PersonaData, _bigrams, build_prompt, gif_text, retrieval_query
from bot.trigger import is_invocation, strip_invocation

QUOTA_MESSAGE = "아. 씨12발 한도 끝남;; ㅂㅂ."
# instant reactions to a bare "하이 윤수" (user-specified feel), no LLM call
GREETINGS = ("왜", "왜 이년아.", "왜 이씨1발아", "왜 날 부름", "뭐", "왜 불러 시1발", "ㅇ")
log = logging.getLogger("yunsoo.responder")
_URL_RE = re.compile(r"https?://\S+")


def is_bare_invocation(texts: list[str]) -> bool:
    """True when the batch is just one '하이 윤수' with nothing else said."""
    return len(texts) == 1 and is_invocation(texts[0]) and not strip_invocation(texts[0]).strip(" ~!.,?")


def pick_gif(gifs: dict[str, dict], query: str, rng: random.Random) -> str | None:
    """Best context match among 윤수's GIFs (slug, when-to-use hint, what was said when he sent it).
    Needs real overlap (MIN_GIF_OVERLAP bigrams): one shared bigram is a coincidence, not a fit. Else None."""
    q = _bigrams(query)
    scored = [(len(q & _bigrams(gif_text(g))), url) for url, g in gifs.items()]
    best = max(scored)[0] if scored else 0
    if best < MIN_GIF_OVERLAP:
        return None
    return rng.choice([url for score, url in scored if score == best])


_DUCK = "🦆"
_CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")
_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\uFE0F\u200D]")
_TRAILING_KK_RE = re.compile(r"\s*ㅋ{2,}$")
MAX_REPLY_MESSAGES = 3
MAX_IMAGES = 3  # images per LLM call (cost)
GIF_COOLDOWN_LINES = 8  # no new GIF if the bot sent one within the last few lines
DROP_TRAILING_KK = 0.8  # how often a "... ㅋㅋ" tail is cut, so it doesn't sound flippant every line
MIN_GIF_OVERLAP = 2
DUCK_REACTION_SHARE = 0.25  # 🦆 is 윤수's top emoji, but a pick that fits the moment should usually win


@dataclass
class Outcome:
    messages: list[str]
    gif: str | None
    end_session: bool
    reply_to_id: int | None = None  # Discord message to reply to (ties the answer to one person)
    reaction: str | None = None     # emoji to react to that message with
    learn: str | None = None        # fact a friend taught/corrected, to store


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
        images = [u for l in history if l.new for u in l.images][-MAX_IMAGES:]
        for attempt in range(2):
            self.stats["calls"] += 1
            p = prompt if attempt == 0 else prompt + "\n(짧게)"
            try:
                if images:
                    return self._provider.generate(system, p, images=images)
                return self._provider.generate(system, p)
            except LLMBlocked as e:
                self.stats["blocked"] += 1
                log.warning("LLM blocked (attempt %d): %s", attempt + 1, e)
            except LLMUnavailable as e:
                log.warning("LLM unavailable: %s", e)
                return None
        return None

    def _gif(self, url: str | None, history: list[ChatLine]) -> str | None:
        """gif_probability is the chance a reply carries a GIF: the model's pick if valid, else a context match."""
        s = self._data.settings
        if not s.get("gif_enabled") or not self._data.gifs:
            return None
        recent_bot = [l.text for l in history[-GIF_COOLDOWN_LINES:] if l.kind == "bot"]
        if any(t.startswith("[네가 보낸 짤") or t.strip() in self._data.gifs for t in recent_bot):
            return None  # just sent one: no GIF spam, never the same GIF twice in a row
        if self._rng.random() >= float(s.get("gif_probability", 0)):
            return None
        if url and url in self._data.gifs:
            return url
        return pick_gif(self._data.gifs, retrieval_query(history), self._rng)

    def _reaction(self, emoji: str | None) -> str | None:
        """Probability-gated reaction; mostly 🦆 (his top emoji), otherwise the model's pick if it is one of his."""
        s = self._data.settings
        his = {e["emoji"] for e in self._data.emojis}
        if not s.get("reaction_enabled") or self._rng.random() >= float(s.get("reaction_probability", 0)):
            return None
        valid = emoji if emoji in his else None
        if _DUCK in his and (valid is None or self._rng.random() < DUCK_REACTION_SHARE):
            return _DUCK
        return valid

    def _clean_messages(self, raw: list[str]) -> tuple[list[str], str | None]:
        """Drop links (returned for the GIF check), keep 🦆 only as its own message, honour the emoji switch,
        cut some trailing ㅋㅋ, at most two messages."""
        emoji_on = self._data.settings.get("emoji_enabled", True)
        found_url = None
        out: list[str] = []
        for m in raw:
            for url in _URL_RE.findall(m):
                found_url = found_url or url
            m = _URL_RE.sub("", m).strip()
            if m != _DUCK:
                m = " ".join(m.replace(_DUCK, " ").split())
            if not emoji_on:
                m = " ".join(_EMOJI_RE.sub(" ", _CUSTOM_EMOJI_RE.sub(" ", m)).split())
            if _TRAILING_KK_RE.search(m) and _TRAILING_KK_RE.sub("", m) and self._rng.random() < DROP_TRAILING_KK:
                m = _TRAILING_KK_RE.sub("", m)
            if m:
                out.append(m)
        return out[:MAX_REPLY_MESSAGES], found_url

    @staticmethod
    def _reply_target(r: LLMReply, history: list[ChatLine]) -> int | None:
        if r.reply_to and 1 <= r.reply_to <= len(history) and history[r.reply_to - 1].msg_id:
            return history[r.reply_to - 1].msg_id
        new = [l for l in history if l.new and l.kind != "bot" and l.msg_id]
        aimed = [l for l in new if l.to_bot]
        pick = (aimed or new)[-1:] if new else []
        return pick[0].msg_id if pick else None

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
            aimed = any(l.new and l.to_bot for l in history)
            if aimed and self._data.settings.get("emoji_enabled", True):
                # said to the bot but nothing worth saying back: 윤수's lone 🦆 instead of silence
                return Outcome([_DUCK], None, False, self._reply_target(r, history), None, r.learn)
            reaction = self._reaction(r.reaction)
            return Outcome([], None, False, self._reply_target(r, history) if reaction else None, reaction, r.learn)
        messages, url_in_text = self._clean_messages(r.messages)
        gif_url = r.gif if r.gif in self._data.gifs else (url_in_text if url_in_text in self._data.gifs else r.gif)
        return Outcome(messages, self._gif(gif_url, history), False,
                       self._reply_target(r, history), self._reaction(r.reaction), r.learn)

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
            "- 나무위키와 디시인사이드 해당 게임 갤러리 같은 한국 커뮤니티를 먼저 보고, 필요하면 공식 사이트로 확인해라.\n"
            "- 검색어는 한국어로 짧게 (예: 워프레임 토리드 빌드, 이터널리턴 1티어 실험체). site: 같은 연산자는 쓰지 마라.\n"
            "- 글 날짜를 꼭 봐라. 오늘 기준 1년 넘은 패치노트·빌드는 최신인 척 쓰지 마라. 최신 걸 못 찾으면 모른다고 해라.\n"
            "- 1~2줄로만. 영어 원문 인용, 장황한 설명, 출처 외 링크 금지.\n"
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
