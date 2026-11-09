"""Turn an LLM call into what the bot actually sends, with fallbacks so it never goes silent on errors."""
import datetime
import logging
import random
import re
from dataclasses import dataclass, field

from typing import TYPE_CHECKING

from bot.gameinfo import InfoQuestion
from bot.llm import LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable, Provider
from bot.persona import (ack_turn, interjection_turn, fixated_words, emoji_only_turn, ChatLine, ExampleIndex, PersonaData, _bigrams, build_prompt, gif_text, render_history,
                         retrieval_query, voice_head, voice_tail)
from bot.trigger import is_called, refers_to_real, strip_invocation
from bot.unprompted import EOM_LINES

QUOTA_MESSAGE = "아. 씨12발 한도 끝남;; ㅂㅂ."
# instant reactions to a bare "하이 윤수" (user-specified feel), no LLM call
GREETINGS = ("왜", "왜 이년아.", "왜 이씨1발아", "왜 날 부름", "뭐", "왜 불러 시1발", "ㅇ")
# when an Eternal Return lookup can't be done (unknown nickname, site not answering...) 윤수 just doesn't feel like it:
# never an error message, never a mention of the site
ER_REFUSALS = ("싫음", "귀찮음", "니가 직접 봐라", "알아서 찾아봐라", "내가 왜", "나중에", "다음에", "안 함 ㅅㄱ", "ㅇㅇ 싫음",
               "꺼져", "귀찮다 니가 봐", "ㅅㄱ")
if TYPE_CHECKING:
    from bot.er.service import ErResult
ER_ASK_NICK = ("니 이리 닉 뭐임", "닉네임 뭔데", "닉 뭐임 알아야 보지", "니 닉이 뭐임 말해봐")
ER_NICK_UNKNOWN = ("그런 닉 없는데", "그런 닉 없다는데 제대로 쳐봐", "오타 아님? 없다는데")
ER_NICK_GIVEUP = ("됐다 그냥 안 봄", "몰라 알아서 봐라", "귀찮다 그만")
ER_DENIAL_FALLBACK = ("안 하면서 전적은 왜 봄", "이리 안 하는 새끼가 전적은 왜 보려고 함", "ㅋㅋ 그럼 말을 말지")
ER_DENIAL_ASK = ("방금 친구가 이터널 리턴 전적을 보고 싶다고 해서 닉네임을 물었는데, 이리 안 한다거나 계정이 없다는 식으로 답했다. "
                 "윤수답게 그 말에 맞춰 반박하거나 받아쳐라 (안 하면서 왜 전적을 물었냐고 따지기, 거짓말 같다고 의심하기, "
                 "안 하는 게 낫다고 비꼬기 등). 상대가 한 말 안에서만 받아쳐라. 한 줄, 짧게 (reply는 true).")
log = logging.getLogger("yunsoo.responder")
_URL_RE = re.compile(r"https?://\S+")


def is_bare_invocation(texts: list[str]) -> bool:
    """True when the batch is just one '하이 윤수' with nothing else said."""
    return len(texts) == 1 and is_called(texts[0]) and not strip_invocation(texts[0]).strip(" ~!.,?")


def pick_gif(gifs: dict[str, dict], query: str, rng: random.Random) -> str | None:
    """Best context match among 윤수's GIFs (slug, when-to-use hint, what was said when he sent it).
    Needs real overlap (MIN_GIF_OVERLAP bigrams): one shared bigram is a coincidence, not a fit. Else None."""
    q = _bigrams(query)
    scored = [(len(q & _bigrams(gif_text(g))), url) for url, g in gifs.items()]
    best = max(scored)[0] if scored else 0
    if best < MIN_GIF_OVERLAP:
        return None
    return rng.choice([url for score, url in scored if score == best])


_ENGLISH_QUOTE_RE = re.compile(r"(?:[A-Za-z'’-]+[ ]+){3,}[A-Za-z'’-]+[.,!?]*")  # 5+ English words in a row = a quoted patch note
_ASKING_WHY_RE = re.compile(
    r"[\s,]*(?:근데|그런데|아니)?\s*(?:왜|뭘|뭐)\s*(?:그렇게\s*)?(?:물음|물어봄|물어보냐|물어봐|물어|묻냐|묻는데|궁금해함|궁금함|궁금해|궁금하냐)[?!~ㅋ\s]*$")
# replies that pick a fight or turn the question around instead of answering ("어제자는 왜 찾음", "먼저 까고 얘기하셈")
_CHALLENGE_RE = re.compile(
    r"(?:왜|뭘|어디서|누가)[^?]{0,8}?(?:찾|물음|묻|물어|궁금|주워|던지|하자는|어쩌라|난리|시비)"
    r"|뭘\s?하자는|뭐\s?하자는|어쩌라는|뭔\s?소리|무슨\s?소리|뭐라는"
    r"|뭐임\s?(?:그|이)\s?(?:짤|사진|이미지|gif|GIF|거)|뭔\s?짤|무슨\s?짤|뭔\s?사진"
    r"|먼저\s.{0,14}(?:하셈|해라|까고|ㄱ|까라)|니가\s?먼저|너부터|니부터|주워들"
    r"|무슨\s?뜻|뭔\s?뜻|뭘\s?(?:이해|어쩌)"
    r"|꺼냈(?:잖|으니|는데|거든)|꺼낸\s?건\s?(?:니|너)|니가\s?꺼낸|책임\s?(?:지셈|져라|지라)|똑바로\s?(?:해라|하셈)|말\s?걸었으면"
    r"|^그(?:럼|러면)\s.{0,24}(?:면|이면|라면)\s.{0,16}$")  # "그럼 얼마면 거지 탈출임": digging further into what they said
ACK_MAX_CHARS = 5  # to a bare "ㄹㅇ" only "ㅇㅇ"-sized replies: anything longer invents things
_INTERJ_QUESTION_RE = re.compile(r"뭐|왜|뭔|어떻|\?")
SHORT_REACTIONS = (("ㅋㅋ", 11), ("?", 6), ("엄", 6), ("엄준", 5), ("흠.", 5), ("ㅇㅇ", 4), ("뭣", 4), ("🦆", 4))
_QUESTION_END_RE = re.compile(r"(?:\?|냐|니|ㅇ까|임\?|함\?)\s*$")
RETRY_ASK = ("▶ 새 메시지에 윤수로서 답해라. 단, 방금 쓰려던 답은 상대 말을 따지거나 되묻는 식이라 어색했다. 되묻지 말고 이렇게 해라: "
             "요청이면 들어주고, 질문이면 답하고(모르면 '잘 모름'), 드립이면 이어받아 한 술 더 뜨고, 이야기면 네 생각이나 경험을 한 줄 얹어라. "
             "상대를 몰아세우거나 시비 걸지 마라.")


def is_deflecting(messages: list[str]) -> bool:
    """A reply that challenges the person instead of answering ("왜 찾음", "먼저 ~하셈")."""
    return bool(messages) and bool(_CHALLENGE_RE.search(messages[-1].strip()))


_BULLET_RE = re.compile(r"^\s*(?:[-*•>]|\d+[.)])\s+")
_LOOKUP_TALK_RE = re.compile(r"^(?:검색\s?해\s?보니|찾아\s?보니|확인\s?해\s?보니|검색\s?결과)[,:]?\s*")


def _plain_chat_line(text: str) -> str:
    """A search answer line as a chat message: no links, markdown, list markers or 'I looked it up' preamble."""
    text = _ENGLISH_QUOTE_RE.sub(" ", _URL_RE.sub("", text)).replace("**", "").replace("__", "").replace("`", "")
    text = _BULLET_RE.sub("", text.strip())
    return " ".join(_LOOKUP_TALK_RE.sub("", text).replace(_DUCK, " ").split())


_DUCK = "🦆"
_CUSTOM_EMOJI_RE = re.compile(r"<a?:\w+:\d+>")
_EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B50\u2B55\uFE0F\u200D]")
_TRAILING_KK_RE = re.compile(r"\s*ㅋ{2,}$")
MAX_REPLY_MESSAGES = 3
MAX_SEARCH_LINES = 2  # a friend answering in chat, not a patch-note digest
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
    files: list[tuple[str, bytes]] = field(default_factory=list)  # images to post (stat cards)


class Responder:
    def __init__(self, data: PersonaData, index: ExampleIndex, provider: Provider,
                 rng: random.Random | None = None):
        self._data = data
        self._index = index
        self._provider = provider
        self._rng = rng or random.Random()
        self.stats = {"calls": 0, "blocked": 0, "fallbacks": 0, "rate_limited": 0}

    def _call(self, history: list[ChatLine], farewell: bool, unprompted: bool = False,
              ask: str | None = None) -> LLMReply | None:
        """LLMReply, or None when blocked twice or the server is down. Raises LLMRateLimited."""
        system, prompt = build_prompt(self._data, self._index, history, farewell=farewell, rng=self._rng,
                                      unprompted=unprompted, ask_override=ask)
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
        dropped_formula = None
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
            cut = _ASKING_WHY_RE.sub("", m).strip()
            if cut != m:  # "딜 넣는 맛이 있지 근데 뭘 물음": keep the answer, lose the why-are-you-asking
                if cut:
                    m = cut
                else:
                    dropped_formula = m
                    continue
            if m:
                out.append(m)
        if not out and dropped_formula:
            out.append(dropped_formula)  # never leave it with nothing to say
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
        new = [l for l in history if l.new and l.kind != "bot"]
        if new and all(refers_to_real(l.text) and not l.to_bot and not is_called(l.text) for l in new):
            return Outcome([], None, False)  # people talking about the real 윤수, not to the bot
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
        if self._data.settings.get("emoji_enabled", True) and emoji_only_turn(history):
            return self._emoji_answer(r, history)
        messages, url_in_text = self._clean_messages(r.messages)
        if ack_turn(history) and len("".join(messages).strip()) > ACK_MAX_CHARS:
            return Outcome([], None, False, None, None, r.learn)  # they only agreed: nothing worth picking apart
        if interjection_turn(history) and not self._is_short_reaction(messages):
            return Outcome([self._short_reaction()], None, False, self._reply_target(r, history), None, r.learn)
        stuck = fixated_words(messages, history)
        if is_deflecting(messages) or self._question_chain(messages, history) or stuck:
            retry = self._try_again(history, stuck)   # once; answer the person instead of questioning or circling
            if retry is not None and retry.reply:
                r = retry
                messages, url_in_text = self._clean_messages(r.messages)
        gif_url = r.gif if r.gif in self._data.gifs else (url_in_text if url_in_text in self._data.gifs else r.gif)
        return Outcome(messages, self._gif(gif_url, history), False,
                       self._reply_target(r, history), self._reaction(r.reaction), r.learn)

    @staticmethod
    def _question_chain(messages: list[str], history: list[ChatLine]) -> bool:
        """The bot asked a question and, after the friend's answer, is asking another: a real person moves on."""
        if not messages or not _QUESTION_END_RE.search(messages[-1].strip()):
            return False
        last_bot = next((l for l in reversed(history) if l.kind == "bot"), None)
        return last_bot is not None and bool(_QUESTION_END_RE.search(last_bot.text.strip()))

    def _try_again(self, history: list[ChatLine], stuck: list[str] | None = None) -> LLMReply | None:
        ask = RETRY_ASK
        if stuck:
            ask = (f"▶ 새 메시지에 윤수로서 답해라. 단, 너 혼자 꺼낸 얘기({', '.join(stuck)})에 계속 꽂혀 있다. 친구들은 그 얘기를 한 적이 없다. "
                   "그 얘기는 완전히 접고, 상대가 방금 한 말에만 반응해라.")
        try:
            return self._call(history, farewell=False, ask=ask)
        except LLMRateLimited:
            return None

    @staticmethod
    def _is_short_reaction(messages: list[str]) -> bool:
        """A reply that suits an interjection: a couple of characters, or a comment that is not a question about its meaning."""
        text = " ".join(messages).strip()
        return bool(text) and len(text) <= 14 and not _INTERJ_QUESTION_RE.search(text)

    def _short_reaction(self) -> str:
        """What the real 윤수 sends back to a bare "헉" or "오", weighted by how often he did (counted from the chat logs)."""
        pool = [(t, w) for t, w in SHORT_REACTIONS if self._data.settings.get("emoji_enabled", True) or t != _DUCK]
        return self._rng.choices([t for t, _ in pool], weights=[w for _, w in pool])[0]

    def _emoji_answer(self, r: LLMReply, history: list[ChatLine]) -> Outcome:
        """A friend sent just an emoji or sticker: answer with one of 윤수's emojis, never with a comment about the picture."""
        his = [e["emoji"] for e in self._data.emojis]
        tokens = [t for m in r.messages for t in _CUSTOM_EMOJI_RE.findall(m) + _EMOJI_RE.findall(m)]
        pick = next((t for t in tokens + [r.reaction or ""] if t in his), None)
        if pick is None and his:
            pick = self._rng.choices(his, weights=[e["count"] for e in self._data.emojis])[0]
        if pick is None:
            return Outcome([], None, False, None, None, r.learn)
        return Outcome([pick], None, False, self._reply_target(r, history), None, r.learn)

    def answer_game(self, history: list[ChatLine], q: InfoQuestion) -> Outcome:
        """Factual game question: web search, answered 윤수-style with a source link. Falls back to chat."""
        search = getattr(self._provider, "search_answer", None)
        if search is None:
            return self.respond(history)
        today = datetime.date.today().isoformat()
        game = f"게임: {q.game_name}\n" if q.game_name else ""
        head = (
            "너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. 친구가 게임 정보를 물었다. "
            "웹 검색으로 사실을 확인하되, 답은 검색 결과를 읽어 주는 게 아니라 게임 잘 아는 친구가 채팅에서 툭 말해 주는 것처럼 해라.\n"
            f"오늘 날짜: {today}. 최신 정보를 찾아라.\n" + game +
            "\n[검색]\n"
            "- 나무위키와 디시인사이드 해당 게임 갤러리 같은 한국 커뮤니티를 먼저 보고, 필요하면 공식 사이트로 확인해라.\n"
            "- 검색어는 한국어로 짧게 (예: 워프레임 토리드 빌드, 이터널리턴 1티어 실험체). site: 같은 연산자는 쓰지 마라.\n"
            "- 글 날짜를 꼭 봐라. 오늘 기준 1년 넘은 패치노트·빌드는 최신인 척 쓰지 마라. 최신 걸 못 찾으면 모른다고 해라.\n"
            "- 정보는 정확하게. 검색으로 확인 못 한 건 지어내지 마라.\n"
            "\n[말하는 법] — 이게 제일 중요하다\n"
            "- 검색 전후의 중간 멘트 없이 최종 답만 써라.\n"
            "- 검색한 티를 내지 마라. '검색해보니', '찾아보니', '~에 따르면', '알려줄게', '정보는 다음과 같다' 같은 말 금지. 원래 알던 것처럼 말해라.\n"
            "- 물은 것의 핵심(이름·수치·날짜) 하나만 툭. 한 줄은 40자 안팎, 많아야 2줄. 아는 걸 전부 쏟아내지 마라 — 더 궁금하면 친구가 또 물어본다.\n"
            "- 목록·번호·마크다운·괄호 해설·영어 원문·🦆 금지.\n"
            "- 앞 대화 흐름에 이어서 말해라. 윤수봇(너)이 한 말이 있으면 그 연장선으로 받아라. 질문한 사람 이름을 굳이 부르지 마라.\n"
            "- 정보만 읽지 말고, 윤수식으로 짧게 한마디 얹어도 된다 (핀잔, 딴지, 고지식한 정정). 단, 정보보다 길면 안 된다.\n"
            "- 확인 못 했으면 '그건 모르겠음'처럼 윤수답게 짧게 인정해라. 변명이나 사과는 하지 마라.\n"
            "- 반말·음슴체, 무심하게. 존댓말·친절한 설명조 금지.\n"
            "- 출처 링크는 쓰지 마라 (따로 붙인다)."
        )
        parts = [head, *voice_head(self._data, self._rng), *voice_tail(self._data, self._index, retrieval_query(history))]
        system = "\n\n".join(parts)
        prompt = f"[최근 대화]\n{render_history(history[-12:])}\n\n▶ 새 메시지의 게임 질문에 윤수로서 답해라."
        self.stats["calls"] += 1
        try:
            ans = search(system, prompt, q.domains)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        except (LLMBlocked, LLMUnavailable) as e:
            log.warning("search failed, chatting instead: %s", e)
            return self.respond(history)
        msgs = [m for m in (_plain_chat_line(m) for m in ans.messages) if m][:MAX_SEARCH_LINES]
        if ans.source:
            msgs.append(f"출처: <{ans.source}>")
        return Outcome(msgs, None, False)

    def er_ask_nickname(self) -> Outcome:
        return Outcome([self._rng.choice(ER_ASK_NICK)], None, False)

    def er_nick_unknown(self) -> Outcome:
        return Outcome([self._rng.choice(ER_NICK_UNKNOWN)], None, False)

    def er_nick_giveup(self) -> Outcome:
        return Outcome([self._rng.choice(ER_NICK_GIVEUP)], None, False)

    def er_denial(self, history: list[ChatLine]) -> Outcome:
        """They said they don't play ("나 사실 이리 안함"): 윤수 pushes back instead of dropping it."""
        try:
            r = self._call(history, farewell=False, ask=ER_DENIAL_ASK)
        except LLMRateLimited:
            r = None
        if r is not None and r.reply:
            messages, _ = self._clean_messages([m for m in (_plain_chat_line(x) for x in r.messages) if m])
            if messages:
                return Outcome(messages[:2], None, False)
        return Outcome([self._rng.choice(ER_DENIAL_FALLBACK)], None, False)

    def er_refusal(self) -> Outcome:
        return Outcome([self._rng.choice(ER_REFUSALS)], None, False)

    def answer_er(self, history: list[ChatLine], subjects: list[tuple[str, "ErResult"]]) -> Outcome:
        """Eternal Return stat cards are posted as images; this adds 윤수's take on them (tease the bad, grudgingly
        credit the good). The cards go out even when the commentary can't be written."""
        files = [f for _, r in subjects for f in r.files]
        head = (
            "너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. 친구가 이터널 리턴 전적을 보여달라고 해서 "
            "전적 이미지는 이미 올렸다. 아래 [전적 자료]를 보고 윤수답게 한마디 평가해라.\n"
            "- 이미지에 숫자가 다 나와 있다. 숫자를 줄줄 읊지 말고 눈에 띄는 것 1~2개만 콕 집어서 말해라.\n"
            "- 못했으면 놀려라 (승률·순위가 낮다, 데스가 많다, KDA·딜량이 낮다). 윤수식 딴지와 욕을 섞되 친구 사이 장난 수준으로.\n"
            "- 잘했으면 칭찬하되 윤수답게 무심하게 인정해라 (\"ㅅㅂ 잘하네\", \"인정\"). 오버해서 띄워주지 마라.\n"
            "- 플레이타임이면: 많이 했으면 한심하다는 듯, 적으면 요즘 안 하네 식으로.\n"
            "- 조회 대상이 질문한 사람과 다른 친구면 그 친구를 놀리거나 칭찬해라 (이름을 불러도 된다).\n"
            "- [전적 자료]의 이름 옆 설명: '질문한 본인'이면 그 사람에게 직접 말하듯 해라.\n"
            "- '너 자신의 전적'이면 그건 바로 네(윤수) 전적이다. 남의 전적을 심사하듯 평가('인정해줌', '잘하네', '나쁘진 않네')하지 말고, "
            "네가 한 판을 말하듯 1인칭(나, 내가)으로 말해라. 잘했으면 쑥스럽게 으스대고, 못했으면 변명하거나 투덜대라. "
            "닉네임이 남의 이름처럼 보여도 네 계정이다.\n"
            "- 1~2줄, 한 줄은 40자 안팎. 목록·마크다운·존댓말 금지. 자료에 없는 건 지어내지 마라.\n"
            '- 출력은 JSON 하나만: {"reply": true, "messages": ["..."]}')
        facts = "\n\n".join(f"[{label} / 닉네임 {r.nickname}]\n{r.facts}" for label, r in subjects)
        system = "\n\n".join([head, *voice_head(self._data, self._rng),
                              *voice_tail(self._data, self._index, retrieval_query(history))])
        prompt = f"[최근 대화]\n{render_history(history[-8:])}\n\n[전적 자료]\n{facts}\n\n▶ 윤수로서 평가 한마디 해라."
        self.stats["calls"] += 1
        try:
            r = self._provider.generate(system, prompt)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True, files=files)
        except (LLMBlocked, LLMUnavailable) as e:
            log.warning("ER commentary failed, cards only: %s", e)
            return Outcome([], None, False, files=files)
        messages = []
        if r.reply:
            messages, _ = self._clean_messages([m for m in (_plain_chat_line(x) for x in r.messages) if m])
        return Outcome(messages[:2], None, False, files=files)

    def unprompted(self, kind: str, history: list[ChatLine]) -> Outcome:
        """Something to drop into the channel unasked. Anything that can't be done falls back to a duck or an 엄."""
        s = self._data.settings
        if kind == "duck" and s.get("emoji_enabled", True):
            return Outcome([_DUCK], None, False)
        if kind == "gif" and s.get("gif_enabled") and self._data.gifs:
            gifs = list(self._data.gifs.values())
            pick = self._rng.choices(gifs, weights=[g.get("count", 1) for g in gifs])[0]
            return Outcome([], pick["url"], False)
        if kind == "line":
            try:
                r = self._call(history, farewell=False, unprompted=True)
            except LLMRateLimited:
                self.stats["rate_limited"] += 1
                r = None
            if r is not None and r.reply:
                messages, _ = self._clean_messages(r.messages)
                if messages:
                    return Outcome(messages[:2], None, False)
            if s.get("emoji_enabled", True):
                return Outcome([_DUCK], None, False)
        return Outcome([self._rng.choice(EOM_LINES)], None, False)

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
