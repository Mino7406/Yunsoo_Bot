"""Turn an LLM call into what the bot actually sends, with fallbacks so it never goes silent on errors."""
import datetime
import logging
import random
import re
from dataclasses import dataclass, field

from typing import TYPE_CHECKING

from bot import holdon
from bot.gameinfo import SOURCE_KINDS, InfoQuestion, game_named, source_kind
from bot.er.charinfo import find_character_names
from bot.games import analysis, modes, versus
from bot.llm import (CACHE_BREAK, CHAT, SMALL, UNCONFIRMED, WARM_BREAK, Finding, LLMBlocked, LLMRateLimited, LLMReply, LLMUnavailable,
                     Provider)
from bot.persona import (allowed_emojis, house_style, line_called, recent_reply_partner_id, demeans_bot, drop_repeated_swear_tail, is_gif_only, _PARTICLE_RE, reaction_key, ack_turn, interjection_turn, fixated_words, emoji_only_turn, ChatLine, ExampleIndex, PersonaData, _bigrams, ACCOUNTS_HEAD, build_prompt, gif_text, render_history,
                         retrieval_query, voice_flex, voice_head, voice_static, voice_tail, is_flowing, QUESTION_EMOJI)
from bot.trigger import is_called, refers_to_real, strip_invocation
from bot.unprompted import EOM_LINES, KST

QUOTA_MESSAGE = "아. 씨12발 한도 끝남;; ㅂㅂ."
# the model could not be reached, and a friend asked the bot something: a random "ㅇㅇ" would read as an answer
NO_ANSWER = ("렉 먹어서 방금 거 못 봄 다시 말해봐", "잠깐 멈췄었음 다시 ㄱ", "방금 렉 걸림 한 번만 다시 말해줘")
# instant reactions to a bare "하이 윤수" (user-specified feel), no LLM call
GREETINGS = ("왜", "왜 이년아.", "왜 이씨1발아", "왜 날 부름", "뭐", "왜 불러 시1발", "ㅇ")
# when an Eternal Return lookup can't be done (unknown nickname, site not answering...) 윤수 just doesn't feel like it:
# never an error message, never a mention of the site
ER_REFUSALS = ("싫음", "귀찮음", "니가 직접 봐라", "알아서 찾아봐라", "내가 왜", "나중에", "다음에", "안 함 ㅅㄱ", "ㅇㅇ 싫음",
               "꺼져", "귀찮다 니가 봐", "ㅅㄱ")
# "윤수봇 잘자콘 달아줘": now and then (STICKER_REFUSAL_CHANCE) he just won't, and says so instead of sending it. No LLM call.
STICKER_REFUSAL_CHANCE = 0.5  # 10% was too rare to notice (1 in 20 on the server); friends wanted it half the time
STICKER_REFUSALS = ("응 싫어 븅1신아", "니애1미요 ㅋㅋ", "조1까쇼", "싫은데?", "ㄴㄴ 안 달아줌", "니가 달아라 븅1신아", "내가 왜 ㅋㅋ",
                    "응 안해~", "좆1까 ㅋㅋ", "니가 직접 달아 이1년아", "싫어 시1발아", "꺼1져 ㅋㅋ", "느금마", "ㅗ")
if TYPE_CHECKING:
    from bot.er.service import ErResult
ER_ASK_NICK = ("니 이리 닉 뭐임", "닉네임 뭔데", "닉 뭐임 알아야 보지", "니 닉이 뭐임 말해봐")
ER_NICK_UNKNOWN = ("그런 닉 없는데", "그런 닉 없다는데 제대로 쳐봐", "오타 아님? 없다는데")
ER_NICK_GIVEUP = ("됐다 그냥 안 봄", "몰라 알아서 봐라", "귀찮다 그만")
ER_DENIAL_FALLBACK = ("안 하면서 전적은 왜 봄", "이리 안 하는 새끼가 전적은 왜 보려고 함", "ㅋㅋ 그럼 말을 말지")
ER_DENIAL_ASK = ("방금 친구가 이터널 리턴 전적을 보고 싶다고 해서 닉네임을 물었는데, 이리 안 한다거나 계정이 없다는 식으로 답했다. "
                 "윤수답게 그 말에 맞춰 반박하거나 받아쳐라 (안 하면서 왜 전적을 물었냐고 따지기, 거짓말 같다고 의심하기, "
                 "안 하는 게 낫다고 비꼬기 등). 상대가 한 말 안에서만 받아쳐라. 한 줄, 짧게 (reply는 true).")
DISMISSAL_CHECK_ASK = ("새 메시지에 '꺼져'·'나가'·'빠져' 같은 말이 들어 있다. 친구가 지금 진짜 너한테 나가라고 한 거면 윤수답게 투덜대거나 쿨하게 "
                       "퇴장하는 한마디를 해라 (한 줄, 매번 다르게, reply는 true). 그 말을 얘기하거나 인용한 것(예: '꺼져 글자 인식되던거 고침'), "
                       "다른 친구한테 한 말, 노래·게임·짤·스티커 이름이면 퇴장하지 말고 reply 를 false 로 해라.")
AMBIENT_REACTION_ASK = ("아무도 너를 부르지 않았다. 친구들끼리 하는 말이니 말로 끼어들지 마라 (reply는 false, messages는 비워라). "
                        "대신 ▶ 메시지에 윤수가 이모지 반응을 하나 달 만한지만 정해라: 웃기거나, 어이없거나, 짜증·한탄·자랑처럼 감정이 뚜렷하면 "
                        "그 감정에 맞는 이모지를 reaction 에 넣고, 밋밋한 말(일정·질문·정보·짧은 대답)이면 reaction 을 비워라. "
                        "애매하면 비워라. 매번 🦆 만 고르지 마라.")
log = logging.getLogger("yunsoo.responder")
_URL_RE = re.compile(r"https?://\S+")

# Lines in the voice we want for an Eternal Return take, one per kind of thing worth saying. A few are shown at random per
# request (the model copies a fixed example word for word); " / " separates the two chat lines.
ER_TAKE_EXAMPLES = (
    "새벽에 8판이나 돌렸네 / 내일 일어날 생각이 없나 보다",
    "10연패 / 이 정도면 랭크가 아니라 헌혈 아니냐",
    "랭크는 한 판도 안 돌리고 코발트만 하네 / 거기선 왕 해먹으니까 좋겠다 ㅋㅋ",
    "카티야로 21킬 하고도 지네 / 킬만 모으는 수집가냐",
    "ㅅㅂ 435점 먹었네 / 오늘 서버가 너한테만 친절한 날인가 봄",
    "승률 20%면 / 이제 이기는 게 이벤트겠다",
    "8등 한 판 보니까 / 그 판은 잠깐 자리 비웠나 보다",
    "한 판에 평균 6번 죽으면 / 부활하러 들어오는 거냐",
    "3연승이네 / 오늘 하루 운 다 쓰는 거 아니냐",
    "코발트 10판 중 7판이 2등이네 / 거기서 2등이면 진 거 알지",
    "루치아한테만 17번 죽었네 / 걔한테 정기 후원이라도 하냐",
    "랭크 점수 85점 날렸네 / 기부 천사 다 됐다",
    "딜은 3만이나 넣고 졌네 / 보람 없는 야근이다 ㅋㅋ",
    "혜진만 101판 했네 / 다른 캐릭터는 존재를 모르나 보다",
)


def take_examples(rng, n: int = 3) -> str:
    """A few sample lines for the prompt, different each time, with the warning not to copy them."""
    picks = rng.sample(ER_TAKE_EXAMPLES, n)
    return ("이런 결로 말해라 (느낌만 보고, 문장도 단어도 그대로 베끼지 마라. 같은 상황이어도 다르게 말해라): "
            + ", ".join(f"'{e}'" for e in picks))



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
_UNKNOWN_RE = re.compile(r"모르겠|모름|몰라|처음\s?(?:들|봄|듣)|뭔지\s?모|잘\s?모|그\s?얘기는\s?안|얘기는\s?안\s?함|패치\s?노트나|찾아\s?봐라|검색\s?해\s?봐라|뭔\s?소린지|무슨\s?말인지|뭔데\s?[?？]?$")
_HONEST_RE = re.compile(r"모르겠|모름|몰라|잘\s?모")      # not the brush-offs of _UNKNOWN_RE ("패치노트나 보셈")
_NOT_FOUND_RE = re.compile(r"모르겠|모름|못\s?찾|확인\s?(?:못|안)")
_ASKING_RE = re.compile(r"[?？]|뭐|뭔|뭘|누구|언제|어디|왜|어떻게|알아|몰라|인지|뜻|무슨|몇|얼마")


def admits_ignorance(messages: list[str]) -> bool:
    """A reply that says it does not know, or brushes the question off ("그 얘기는 안 함", "패치노트나 보셈")."""
    return any(_UNKNOWN_RE.search(m) for m in messages)


def asks_something(history: list[ChatLine]) -> bool:
    """The new messages ask something (a question mark or a question word), as opposed to plain chatter."""
    return any(l.new and l.kind != "bot" and _ASKING_RE.search(l.text) for l in history)


def _search_key(history: list[ChatLine]) -> tuple:
    return tuple(l.msg_id for l in history if l.new and l.kind != "bot")


_CHALLENGE_RE = re.compile(
    r"(?:왜|뭘|어디서|누가)[^?]{0,8}?(?:찾|물음|묻|물어|궁금|주워|던지|하자는|어쩌라|난리|시비)"
    r"|뭘\s?하자는|뭐\s?하자는|어쩌라는|뭔\s?소리|무슨\s?소리|뭐라는"
    r"|뭐임\s?(?:그|이)\s?(?:짤|사진|이미지|gif|GIF|거)|뭔\s?짤|무슨\s?짤|뭔\s?사진"
    r"|먼저\s.{0,14}(?:하셈|해라|까고|ㄱ|까라)|니가\s?먼저|너부터|니부터|주워들"
    r"|무슨\s?뜻|뭔\s?뜻|뭘\s?(?:이해|어쩌)"
    r"|(?:나|내가)\s?(?:뭘|아무)\s?(?:했|짓)|건드린\s?적\s?(?:없|안)|건드린\s?거\s?맞|욕\s?나오는\s?거\s?보니"
    r"|(?:니가|네가|니\s?쪽이)\s?먼저\s?(?:욕|시작|깠|건드|꺼냈)|먼저\s?(?:시작|깠|깐|꺼냈|건드|쳤|욕)|꺼낸\s?게\s?누|누가\s?먼저\s?(?:깠|꺼|시작|건드|욕)|누군데"
    r"|꺼냈(?:잖|으니|는데|거든)|꺼낸\s?건\s?(?:니|너)|니가\s?꺼낸|책임\s?(?:지셈|져라|지라)|똑바로\s?(?:해라|하셈)|말\s?걸었으면"
    r"|^그(?:럼|러면)\s.{0,20}(?:얼마|몇|언제|어느|누구|뭐).{0,6}면\s.{0,16}$")  # "그럼 얼마면 거지 탈출임": digging further into what they said
ACK_MAX_CHARS = 5  # to a bare "ㄹㅇ" only "ㅇㅇ"-sized replies: anything longer invents things
_INTERJ_QUESTION_RE = re.compile(r"뭐|왜|뭔|무슨|뭘|어디|어떻|\?")
SHORT_REACTIONS = (("ㅋㅋ", 11), ("?", 6), ("엄", 6), ("엄준", 5), ("흠.", 5), ("ㅇㅇ", 4), ("뭣", 4), ("🦆", 4))
_QUESTION_END_RE = re.compile(r"(?:\?|냐|니|ㅇ까|임\?|함\?)\s*$")
RETRY_ASK = ("이 답은 상대 말을 따지거나 되묻는 것처럼 읽힐 수 있다. 정말 그러면 되묻지 말고 이렇게 다시 써라: "
             "요청이면 들어주고, 질문이면 답하고(모르면 '잘 모름'), 드립이면 이어받아 한 술 더 뜨고, 이야기면 네 생각이나 경험을 한 줄 얹어라. "
             "상대를 몰아세우거나 시비 걸지 마라.")
# The checks go by the look of a line, so they take a fitting answer for a bad one now and then: the model, shown what it wrote, decides
KEEP_IT = " 다시 봐도 상대가 방금 한 말에 맞는 자연스러운 답이면 고칠 필요 없다. 그대로 다시 써라."


_INTERROGATIVE_RE = re.compile(r"뭐(?=임|야|냐|고|라|길래|때|가|를|\s?(?:하(?!나)|어쩌)|\s*[?!ㅋ]*$)|뭔|왜|무슨|어떻게|뭘")      # not the 뭐 that only fills in: "뭐 나쁘지 않지?"
_QUESTIONISH_END_RE = re.compile(r"(?:냐|임|음|데|함|니|까|\?)\s*[?!ㅋ]*$")
_LEAD_FILLER_RE = re.compile(r"^(?:[ㅋㅎㅠㅜ]+|[아어오음흠엥헐와]+|ㅇㅇ|아니)[\s.,!?~]+")


def is_echo_question(messages: list[str], history: list[ChatLine]) -> bool:
    """Repeating a word the friend just said back as a question about it ("뭣은 왜 치냐", "심심이는 무슨 뜻임").
    The real 윤수 almost never did that (2 of 33,000 replies), so it reads as not understanding."""
    if not messages:
        return False
    text = messages[-1].strip()
    while True:  # "ㅋㅋ 빵댕이는 또 뭐임": the laugh in front must not hide the word being asked about
        stripped = _LEAD_FILLER_RE.sub("", text)
        if stripped == text:
            break
        text = stripped
    first = re.match(r"[가-힣A-Za-z0-9]+", text)
    if not first or not _INTERROGATIVE_RE.search(text) or not _QUESTIONISH_END_RE.search(text):
        return False
    said = {w for l in history if l.new and l.kind != "bot" for w in re.findall(r"[가-힣A-Za-z0-9]+", l.text)}
    token = first.group(0)
    base = _PARTICLE_RE.sub("", token) if len(token) > 1 else token  # "심심이는" -> "심심이", "뭣은" -> "뭣"
    # the reply opens with a word they just said (with or without a particle on it)
    return any(w == token or w == base or (len(w) >= 2 and token.startswith(w)) for w in said)


_NO_WARFRAME_RE = re.compile(
    r"(?:워프(?:레임)?|와프|레후레임)\s?(?:는|도|를|은|가|이)?\s?(?:(?:요즘|이제|지금|요새|진짜|걍|그냥|완전|이젠)\s?)?(?:안\s?함|안\s?해|안\s?하(?![는던])|안\s?한(?!\s?(?:사람|놈|애|새끼|인간|건|게))|접음|접었|접을|그만\s?(?:함|했)|끊었|끊음|질림|질렸|손\s?놓)"
    r"|(?:나|난|내가|저는)\s?(?:요즘\s?)?(?:워프(?:레임)?|와프|레후레임)\s?(?:안|못)")
FACT_ASK = ("이 답은 사실과 다르니 다시 써라. 윤수는 워프레임을 거의 매일 하는 사람이다 (인생이나 다름없다). "
            "워프레임을 안 한다거나 접었다고 하지 마라. 놀려도 부정하지 말고 인정하거나 오히려 으스대라.")


_SENSITIVE_RE = re.compile(r"\d{2,4}[-\s]?\d{3,4}[-\s]?\d{4}|\d{6}[-\s]?\d{7}|\d{3}[-\s]\d{2,6}[-\s]\d{4,8}|전화번호|계좌|주민번호|주소는|자살|자해|죽고\s?싶")
_NAME_SSI_RE = re.compile(r"(?<![가-힣])([가-힣]{2,3})씨(?=\s|$|[,.!?~])")


def thin_out_names(messages: list[str], history: list[ChatLine]) -> list[str]:
    """He calls people "민호씨" now and then. Not in every single reply: a "XX씨" that one of the bot's last lines already used is dropped
    where it only calls the friend being answered. Anywhere else ("그거 민호씨 닉임") the sentence is about that person and needs the name."""
    recent = " ".join(l.text for l in history if l.kind == "bot")  # the bot's own earlier lines
    if not recent:
        return messages
    talking = [l.author for l in history if l.new and l.kind != "bot"]

    def thinned(m: str) -> str:
        for call in _NAME_SSI_RE.finditer(m):
            name, before, after = call.group(1), m[:call.start()], m[call.end():]
            calls = not _LEAD_FILLER_RE.sub("", before).strip() or not after.strip(" .,!?~ㅋㅎ")
            if f"{name}씨" in recent and calls and (not talking or any(a.endswith(name) for a in talking)):
                rest = " ".join((before + after.lstrip(",")).split())
                return rest if len(rest.split()) > 1 else m      # "민호씨 닉임" -> "닉임" says nothing
        return m
    return [thinned(m) for m in messages]


def denies_warframe(messages: list[str]) -> bool:
    """Saying he does not play Warframe: wrong about the thing he cares about most."""
    return any(_NO_WARFRAME_RE.search(m) for m in messages)


def is_deflecting(messages: list[str]) -> bool:
    """A reply that challenges the person instead of answering ("왜 찾음", "먼저 ~하셈"). Sending them to Google with a question for
    experts is his own way out of one (bot/curated_examples.json)."""
    return bool(messages) and "구글" not in messages[-1] and bool(_CHALLENGE_RE.search(messages[-1].strip()))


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


def _today() -> datetime.date:
    """In Korea: the server's own clock is on UTC, where it is still yesterday until nine in the morning."""
    return datetime.datetime.now(KST).date()


def _bot_spoke_last(history: list[ChatLine]) -> bool:
    """The new talk opens right after the bot's own line, from the person it was answering: theirs to continue."""
    first = next((i for i, l in enumerate(history) if l.new and l.kind != "bot"), None)
    if not first or history[first - 1].kind != "bot":
        return False
    partner = recent_reply_partner_id(history)
    return partner is not None and history[first].author_id == partner


def _emoji_tokens(text: str) -> list[str]:
    return _CUSTOM_EMOJI_RE.findall(text) + _EMOJI_RE.findall(text)
_TRAILING_KK_RE = re.compile(r"\s*ㅋ{2,}$")
MAX_REPLY_MESSAGES = 3
SOURCE_HEAD = "\n-# 출처: "  # small print under the last line of an answer from the web
NOT_ASKED = "PASS"       # what the search answers when the message was no question
UNSURE = ("그건 확실하게 모르겠음", "찾아봐도 확실한 게 없어서 모르겠음", "그건 정확히 모르겠음")   # nothing on the web backs an answer
MAX_FINDINGS = 8
PRICE_DAYS = 60          # a price in a game is worth nothing after this long
_PRICE_RE = re.compile(r"시세|가격|얼마에|환율|주가|비트코인")
_MARKET_RE = re.compile(r"시세")
_AMOUNT_RE = re.compile(r"(?:\d|[수몇십백천만])\s?(?:[억만]|메소|플래|플\b|골드|크레딧|원\b)")
AUCTION = Finding("지금 시세는 게임 안 메이플 옥션에서 아이템을 누르고 [시세검색]을 누르면 최근 3개월 거래 금액과 날짜로 볼 수 있다",
                  "https://maplestory.nexon.com/Guide/N23GameInformation/Articles/394", "메이플 옥션 가이드")
MARKET_READER = (
    "\n\n[시세에서 답하기]\n"
    "- 금액은 [확인된 사실]에 적힌 것만, 언제 기준인지 붙여서 말해라. 강화나 옵션에 따라 다른 값이면 무엇의 값인지도 말해라.\n"
    "- 금액이 거기 없으면 비싸다느니 얼마대라느니 짐작하지 말고, 지금 값은 모른다고 한 다음 어디서 보면 나오는지 말해라."
)
PART_READER = (
    "\n\n[공식 공지에서 답하기] — 이번 [확인된 사실]은 게임사 업데이트 공지에서 물은 것이 나오는 부분만 옮긴 것이다\n"
    "- 조건을 물으면 적힌 조건을 하나도 빼지 말고 말해라 (레벨, 전직, 먼저 깨야 하는 퀘스트). 날짜나 기간을 물으면 적힌 그대로.\n"
    "- 공지끼리 다르면 최근 것이 맞다. 예정이라고 적힌 건 예정이라고 말해라.\n"
    "- 물은 것의 답이 여기 없으면 비슷한 얘기로 때우지 말고 '그건 모르겠음' 한 줄만 써라. 그러면 웹에서 따로 찾아본다."
)
_SHAKY = ("커뮤니티 글", "웹 글", "위키 옛날 판")
_OWN_RECORD_RE = re.compile(r"사용\s?빈도|사용률|킬\s?수|사용\s?시간")
OWN_RECORD = Finding("무기별 사용 빈도·킬 수·사용 시간 같은 내 계정 기록은 외부 사이트가 아니라 게임 안 프로필의 통계 화면에서 본다", "")
# The two ways an answer goes wrong that can be checked word for word: a number, or an "only there", that no source gave
_QUANTITY_RE = re.compile(r"\d+(?:[.,]\d+)*|[수몇]\s?[십백천만](?=\s?(?:[억만조개번원명판배]|시간|메소))")
_ONLY_RE = re.compile(r"에서만|에게만|한테만|유일|밖에\s?(?:안|못)\s?(?:나|얻|구|드|주|줌)")
_ONLY_BACKED_RE = re.compile(r"(?<![\d십백천지다])만(?=[\s.,)]|$)|유일|밖에|전용")   # not the 만 of "하지만", "다만"
_SWEAR_NUMBER_RE = re.compile(r"(?<=[시씨븅병빙개새지좆조존꺼애느이염엠])\d{1,2}(?=[가-힣])(?![억만천백조개번원명판배초분시월일층성강렙퍼])")   # "시1발", "븅1신"


_SAYING_RE = re.compile(r"1황|1도\s?(?:안|없|모)|(?<!률 )(?<!률)100\s?(?:%|퍼(?:센트)?|프로)")       # manners of speaking, not figures


_NAMES_WITH_NUMBERS = "솔져:76"      # his own hero: no figure that a record would have to back


def _numbers(text: str) -> set[str]:
    out = set()
    for token in re.findall(r"\d+(?:[.,]\d+)*", text):
        token = token.replace(",", "")
        for part in token.split(".") if token.count(".") > 1 else [token]:   # 2026.03.08 is three numbers, 14.3 is one
            whole, _, rest = part.partition(".")
            rest = rest.rstrip("0")
            out.add((whole.lstrip("0") or "0") + (f".{rest}" if rest else ""))
    return out


def unbacked(line: str, backing: str, dates: str = "") -> list[str]:
    """The numbers ("250억", "수백 억") and exclusive claims ("~에서만") of an answer that are nowhere in what it was answered from.
    dates: today and the days of the sources, which back a date only ("12월 30일", not "30억")."""
    line = _SAYING_RE.sub(" ", _SWEAR_NUMBER_RE.sub("", _CUSTOM_EMOJI_RE.sub(" ", line)))
    known, days, flat = _numbers(backing), _numbers(dates.replace("-", " ")), re.sub(r"\s", "", backing)
    shares = {n for s in re.findall(r"(\d+\.\d+)\s?%", backing) for n in (s.partition(".")[0], f"{float(s):.0f}")}      # 52.1% may be told as 52%
    out = []
    for m in _QUANTITY_RE.finditer(line):
        said = m.group()
        after = line[m.end():]
        backed = known | days if re.match(r"\s?[년월일]", after) else known | shares if re.match(r"\s?(?:%|퍼|프로)", after) else known
        if not (_numbers(said) <= backed if said[0].isdigit() else re.sub(r"\s", "", said) in flat):
            out.append(said)
    if not _ONLY_BACKED_RE.search(backing):
        out += [m.group() for m in _ONLY_RE.finditer(line)]
    return out


def mode_mix_up(game: str, line: str, about: list[str], parts: dict[str, str], names: dict[str, str] | None = None) -> tuple[str, list[str]]:
    """(what is wrong with a line that tells a change for another mode of the game than it was made in, "" when nothing is; the modes the
    line is about). about: the modes the line before it was about. parts: what is known, by mode. names: how heroes are called -> their name."""
    base, siblings = modes.base_of(game), modes.apart(game)
    about = modes.named(game, line) or about
    holds = {*about} if about else {base}
    if holds & {*siblings}:
        holds.add(base)                                    # what is common to 5v5 and 6v6 is true of either
    mine, line = "\n".join(t for m, t in parts.items() if m in holds), modes.unnamed(game, line)
    others = {m: t for m, t in parts.items() if m not in holds}
    known = _numbers(mine)
    said = [(m.group(), lambda t, n=_numbers(m.group()): n <= _numbers(t)) for m in _QUANTITY_RE.finditer(line)
            if m.group()[0].isdigit() and not re.match(r"\s?[년월일]", line[m.end():]) and not _numbers(m.group()) <= known]
    said += [(n, lambda t, full=names[n]: full in t) for n in find_character_names(line, list(names or {})) if names[n] not in mine]
    for word, stands_in in said:
        owners = [m for m, t in others.items() if stands_in(t)]
        if owners:
            return f"{word!r} 은(는) {'·'.join(owners)}에서 바뀐 것이다. 어느 모드 얘기인지 맞게 밝혀라", about
    return "", about


def _usable(findings: list[Finding], question: str) -> list[Finding]:
    """The findings an answer may rest on, best source first. For a price, figures from an old page are left out, and those from a post
    nobody knows the day of."""
    if _PRICE_RE.search(question):
        oldest = _today() - datetime.timedelta(days=PRICE_DAYS)
        old = lambda f: f.day < oldest if f.day else source_kind(f.url) in ("커뮤니티 글", "위키 옛날 판")
        findings = [f for f in findings if not _QUANTITY_RE.search(f.text) or not old(f)]
    if _MARKET_RE.search(question):               # a wiki does not say when something went for that
        findings = [f for f in findings if source_kind(f.url) != "위키" or not _AMOUNT_RE.search(f.text)]
    return sorted(findings, key=lambda f: SOURCE_KINDS.index(source_kind(f.url)))[:MAX_FINDINGS]


NOTE_READER = (
    "\n\n[패치노트에서 답하기] — 이번 [확인된 사실]은 공식 패치노트 본문 그대로다\n"
    "- '제일 크게 너프된', '누가 이득 봄'처럼 본문에 답이 적혀 있지 않은 건 적힌 변화들을 서로 견줘서 네가 골라라. 바뀐 항목이 많고 폭이 큰 쪽이다. "
    "고른 건 네 판단이니 '~가 제일 아파 보임'처럼 말하고, 근거 하나는 적힌 숫자 그대로 붙여라 ('200에서 175로'). 퍼센트나 차이를 새로 계산하지 마라.\n"
    "- 줄었다고 다 너프가 아니다. 재사용 대기시간·자원 소모·비용·준비 시간은 늘어야 너프고 줄면 버프다.\n"
    "- 패치가 여러 개면 물은 것에 맞는 가장 최근 것을 쓰고 며칠 패치인지 말해라. 버그 수정뿐이면 그렇다고 하고 그 앞 패치에서 답해라."
)


def _note_rules(game: str, asked: list[str], given: list[Finding]) -> str:
    """How to answer from a note: modes that are balanced apart are different games, and which of them this answer is about."""
    if game not in modes.GAMES:
        return NOTE_READER
    rules = ("\n- [확인된 사실]은 모드별로 나뉘어 있고 괄호 안에 모드가 적혀 있다. 모드가 다르면 사실상 다른 게임이다. "
             "한 모드의 변경을 다른 모드 얘기처럼 말하지 말고, 서로 다른 모드의 변경끼리 견줘서 하나를 고르지도 마라.\n")
    base, siblings, there = modes.base_of(game), modes.apart(game), list(dict.fromkeys(f.mode for f in given if f.mode))
    if asked:
        rules += f"- 친구가 물은 건 {'·'.join(asked)}다. 다른 모드 얘기는 꺼내지 말고 그것만 답해라."
    elif set(siblings) & set(there):
        rules += (f"- 어느 모드인지 안 밝혔으니 {'와 '.join(siblings)}을 한 줄씩 따로 답해라. 줄마다 어느 쪽 얘기인지 말하고, 한쪽은 바뀐 게 없거나 거의 없으면 "
                  "그렇다고 말해라. 그 밖의 모드 얘기는 하지 마라.")
    elif len(there) > 1:
        rules += (f"- 어느 모드인지 안 밝혔으니 {base} 기준으로 답해라. 다른 모드({', '.join(m for m in there if m != base)})에 훨씬 눈에 띄는 변경이 있으면 "
                  "모드 이름을 붙여서 한 줄만 덧붙여도 된다.")
    return NOTE_READER + rules


def _finding_line(f: Finding) -> str:
    if not f.url:
        return f"- {f.text}"
    return f"- [{source_kind(f.url)}, {f.day or '날짜 모름'}{', ' + f.mode if f.mode else ''}] {f.text}" + (f' (원문: "{f.quote}")' if f.quote else "")


def _source_of(messages: list[str], findings: list[Finding]) -> str | None:
    """The page the answer came from: the finding that shares the most with what was said."""
    said = _bigrams(" ".join(messages))
    score, best = max(((len(said & _bigrams(f"{f.text} {f.quote}")), -i) for i, f in enumerate(findings)), default=(0, 0))
    return findings[-best].url or None if score else None


MAX_SEARCH_LINES = 2  # a friend answering in chat, not a patch-note digest
MAX_WARFRAME_LINES = 4  # Warframe is 윤수's life: his answers there are allowed to be fuller
MAX_CARD_LINES = 4      # as many as a model's reply is let through with (bot/llm.py)
MAX_GAME_LINES = 3      # any other named game (Eternal Return, Overwatch, LoL, Valorant...): room for exact numbers
GAME_EXPERT = (
    "\n\n[게임 전문가 모드] — 이 게임은 잘 아는 사람처럼 답해라 (위의 '핵심 하나만 툭', '2줄' 제한은 여기선 3줄까지 풀린다)\n"
    "- 캐릭터·무기·아이템·스킬은 정확한 이름과 숫자로 말해라 ('쿨다운 10초에서 9초로', '체력 930에서 900으로'). 뭉뚱그리지 마라.\n"
    "- 지금 패치 기준인지 확인해라. 패치가 바뀌면 달라지는 정보(티어, 밸런스, 메타)는 어느 패치 기준인지 짧게 밝혀라.\n"
    "- 한 줄은 55자 안팎, 최대 3줄. 확실하지 않은 수치는 쓰지 말고 '정확한 수치는 모르겠음'이라고 해라.\n"
    "- 여전히 윤수 말투(반말·음슴체, 무심함)다. 설명조·존댓말·목록·마크다운 금지."
)
WARFRAME_EXPERT = (
    "\n\n[워프레임 전문가 모드] — 워프레임은 윤수가 6천 시간 넘게 한 게임이다. 이 질문엔 전문가처럼 답해라 (위의 '핵심 하나만 툭', '2줄' 제한은 여기선 풀린다)\n"
    "- 모드·아케인·무기·워프레임·젠·리븐·헬민스·인카논·파밍 루트 같은 건 정확한 이름과 숫자로 말해라 (모드 이름, 랭크 최대 수치, 드랍처와 확률, 필요 재료 개수).\n"
    "- 내 계정의 개인 기록(무기별 사용 빈도·킬 수·사용 시간 등)은 외부 사이트가 아니라 게임 안 프로필의 통계 화면에서 본다. 이런 질문엔 전적 사이트를 대지 말고 그렇게 알려줘라.\n"
    "- 한 줄은 60자 안팎까지, 최대 4줄. 빌드를 물으면 핵심 모드 구성과 이유를 말하고, 파밍을 물으면 어디서 뭘 돌리는 게 빠른지 말해라.\n"
    "- 게임 내 한국어 공식 명칭을 써라 (영어 원문 금지). 확실하지 않은 수치는 쓰지 말고 '정확한 수치는 모르겠음'이라고 해라.\n"
    "- 여전히 윤수 말투(반말·음슴체, 무심함)다. 전문가여도 설명조·존댓말·목록·마크다운은 금지."
)
MAX_IMAGES = 3  # images per LLM call (cost)
GIF_COOLDOWN_LINES = 8  # no new GIF if the bot sent one within the last few lines
DROP_TRAILING_KK = 0.8  # how often a "... ㅋㅋ" tail is cut, so it doesn't sound flippant every line
MIN_GIF_OVERLAP = 2
# 윤수's go-to lone emoji ("signature"): for years the 🦆, these days mostly the 물음표 이렘. Wherever the bot falls back on
# it, the 이렘 comes out this share of the time and the 🦆 the rest (only the 🦆 where the 이렘 can't be sent).
IREM_SHARE = 0.65
DUCK_REACTION_SHARE = 0.25  # the signature emoji as a reaction anyway, but a pick that fits the moment should usually win
EMOJI_REPEAT_LINES = 10  # an emoji answer never repeats an emoji the bot sent within the last few lines (4× 💀 in a row)
EMOJI_DUCK_SHARE = 0.2   # an emoji answer is 윤수's own signature emoji now and then, whatever the model picked


@dataclass
class Outcome:
    messages: list[str]
    gif: str | None
    end_session: bool
    reply_to_id: int | None = None  # Discord message to reply to (ties the answer to one person)
    reaction: str | None = None     # emoji to react to that message with
    learn: str | None = None        # fact a friend taught/corrected, to store
    files: list[tuple[str, bytes]] = field(default_factory=list)  # images to post (stat cards)
    sticker: str | None = None      # name of a server sticker to send instead of words
    cards: list[tuple] = field(default_factory=list)  # notice cards to post after the words: (game, kind, title, url, day)
    looked_up: bool = False         # the web was searched for it, which took a while


_STICKER_ONLY_RE = re.compile(r"^\s*(?:\[스티커:[^\]]+\]\s*)+$")
# agreement with nothing in it: "ㅇㅇ 그건 맞음", "ㅇㅇ 연속으로 안 한 거면 그건 인정", "인정", "ㅇㅇ 맞네"
_EMPTY_AGREEMENT_RE = re.compile(
    r"^\s*(?:ㅇㅇ|ㅇㅋ|ㅋㅋ|ㅇㅈ|오|아)?[\s,.]*(?:.{0,28}?(?:면|건|니까|네)\s*)?(?:그건|그거|그게|그렇긴|그렇지)?\s*(?:맞음|맞네|맞는 말|맞는말|맞지|인정|인정함|인정임|ㅇㅈ|그러네|그렇네)[\s.!~ㅋㅎ]*$")


def is_empty_agreement(messages: list[str]) -> bool:
    """Every line is just agreeing ("ㅇㅇ 그건 맞음"): nothing was said."""
    return bool(messages) and all(_EMPTY_AGREEMENT_RE.match(m) for m in messages)


_STICKER_ASK_RE = re.compile(r"(?:스티커|이모티콘|콘(?!서트|텐츠|크리트|센트|솔|도))")
_STICKER_VERB_RE = re.compile(r"(?:달아|붙여|보내|써|쓰|올려|날려|줘|주라|줄래|해라)")


# "잘자콘 달아주지마", "보내지마", "이모티콘 그만 보내", "안 보내도 됨" — tied to the sticker verb, so "무시하지마 잘자콘 달아줘" is still a
# request, and "왜 안 달아줌" / "안 달아줌?" is hurrying it up
_STICKER_NEG_RE = re.compile(r"(?:달아|붙여|보내|올려|써|날려)\s*(?:주|드리)?\s*지\s*(?:마|말)|(?:달|보내|붙이|올리|쓰)지\s*(?:마|말)"
                             r"|그만\s*(?:보내|달아|붙여|써|올려)|(?<!왜\s)(?<!왜)안\s*(?:달아|보내|붙여)(?![^?]*\?)")


def sticker_request(history: list[ChatLine]) -> str | None:
    """The text of a friend's message asking the bot to send a sticker ("윤수봇 잘자콘 달아줘"), else None."""
    for l in reversed([l for l in history if l.new and l.kind != "bot"]):
        t = _STICKER_ONLY_RE.sub("", l.text or "")
        if t.strip() and _STICKER_ASK_RE.search(t) and _STICKER_VERB_RE.search(t) and not _STICKER_NEG_RE.search(t):
            return t
    return None


def sticker_only_turn(history: list[ChatLine]) -> bool:
    """What the friends just sent is only stickers (no words): the natural answer is a sticker too."""
    new = [l for l in history if l.new and l.kind != "bot"]
    return bool(new) and all(_STICKER_ONLY_RE.match(l.text or "") for l in new)


_ACCOUNT_TOLD_RE = re.compile(r"(?:닉네임|닉|아이디|계정|태그)(?![가-힣]{3})")
_TO_SAVE_RE = re.compile(r"(?<![\w<&#])#\s?\w{2,}|수정|고쳐|고치|바꿔|바꾸|변경|등록|추가|저장|외워|기억해")
_SAVED_RE = re.compile(r"(?<!못 )(?<!안 )(?<!못)(?<!안)(?:외움|외웠|외워\s?둠|외워\s?놨|저장했|저장함|저장해\s?둠|기억함|기억했|기억해\s?둠|적어\s?둠|고쳤|고쳐\s?놨|고쳐서|바꿨|바꿔\s?놨|수정했|수정함|등록했|등록함)")
ACCOUNT_NOT_SAVED = "그건 못 외웠음. '내 롤 닉은 이름#태그' 이런 식으로 게임이랑 닉을 같이 말해주셈"


def claims_saved_account(messages: list[str], history: list[ChatLine]) -> bool:
    """A friend told an account or wanted one changed, and small talk answers that it is saved. It is not: whatever is saved is saved and
    answered before it comes to small talk."""
    told = next((l.text for l in reversed(history) if l.new and l.kind != "bot"), "")
    return bool(_ACCOUNT_TOLD_RE.search(told) and _TO_SAVE_RE.search(told) and any(_SAVED_RE.search(m) for m in messages))


class Responder:
    def __init__(self, data: PersonaData, index: ExampleIndex, provider: Provider,
                 rng: random.Random | None = None):
        self._data = data
        self._index = index
        self._provider = provider
        self._rng = rng or random.Random()
        self.stats = {"calls": 0, "blocked": 0, "fallbacks": 0, "rate_limited": 0, "redone": 0}
        self.reaction_book: dict[str, list[tuple[str, int]]] = {}  # interjection -> what 윤수 really sent back (filled at startup)
        self._drafts: list[list[str]] = []   # what the model wrote for the message being answered, for the log
        self.notes = None             # (game, question) -> what the game's official notes say about it (bot/games/noteparts.py)
        self._memory: list[str] = []  # what was talked about in earlier conversations of the channel being answered

    def know_accounts(self, notes: list[str] | None) -> None:
        """The game nicknames already saved for the people in this conversation (\"철수 워프레임: Tenno7\")."""
        self._accounts = list(notes or [])

    def recall(self, memory: list[str] | None) -> None:
        """Set the earlier-conversation memory for the channel about to be answered (calls run one channel at a time)."""
        self._memory = list(memory or [])

    def _call(self, history: list[ChatLine], farewell: bool, unprompted: bool = False,
              ask: str | None = None, avoid: list[str] | None = None, tier: str = CHAT, redo: str = "") -> LLMReply | None:
        """LLMReply, or None when blocked twice or the server is down. Raises LLMRateLimited."""
        system, prompt = build_prompt(self._data, self._index, history, farewell=farewell, rng=self._rng,
                                      unprompted=unprompted, ask_override=ask, avoid=avoid, memory=getattr(self, "_memory", None) or None,
                                      accounts=getattr(self, "_accounts", None) or None, redo=redo)
        images = [u for l in history if l.new for u in l.images][-MAX_IMAGES:]
        extra = {**({"images": images} if images else {}), **({"tier": tier} if tier != CHAT else {})}
        for attempt in range(2):
            self.stats["calls"] += 1
            p = prompt if attempt == 0 else prompt + "\n(짧게)"
            try:
                r = self._provider.generate(system, p, **extra)
                self._drafts.append(r.messages if r.reply else [])
                return r
            except LLMBlocked as e:
                self.stats["blocked"] += 1
                log.warning("LLM blocked (attempt %d): %s", attempt + 1, e)
            except LLMUnavailable as e:
                log.warning("LLM unavailable: %s", e)
                return None
        return None

    def _voice_system(self, task: str, query: str, keep: str = WARM_BREAK) -> str:
        """The system prompt of an answer that is not ordinary talk: 윤수's voice first, the same for all of them so that one cached copy
        serves every one (keep: for how long), then what changes and the task itself."""
        return "\n\n".join(voice_static(self._data)) + keep + "\n\n".join(
            [*voice_flex(self._data, self._rng), *voice_tail(self._data, self._index, query), task])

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
        # the model picked none: only one that fits by wording. (A random favourite sent anyway was mostly off-topic and read
        # as "this bot doesn't get the context".)
        return pick_gif(self._data.gifs, retrieval_query(history), self._rng)

    def _signature_emoji(self, avoid=(), duck_ok: bool = True) -> str | None:
        """윤수's go-to lone emoji: the 물음표 이렘 IREM_SHARE of the time, else the 🦆; the other one when this one is in `avoid`
        (just sent). The 🦆 alone where the 이렘 can't be sent; None if duck_ok is off and the 이렘 can't be sent either."""
        options = [e for e, ok in ((QUESTION_EMOJI, QUESTION_EMOJI in allowed_emojis(self._data)), (_DUCK, duck_ok)) if ok]
        if len(options) < 2:
            return options[0] if options else None
        pick, other = options if self._rng.random() < IREM_SHARE else options[::-1]
        return other if pick in avoid and other not in avoid else pick

    def _reaction(self, emoji: str | None) -> str | None:
        """Probability-gated reaction: the model's pick if it is one of his, sometimes (or when it has none) his signature emoji."""
        s = self._data.settings
        his = allowed_emojis(self._data)
        if not s.get("reaction_enabled") or self._rng.random() >= float(s.get("reaction_probability", 0)):
            return None
        emoji = house_style(emoji) if emoji else emoji   # ❓ goes out as the 물음표 이렘
        valid = emoji if emoji in his else None
        if (_DUCK in his or QUESTION_EMOJI in his) and (valid is None or self._rng.random() < DUCK_REACTION_SHARE):
            return self._signature_emoji(duck_ok=_DUCK in his)
        return valid

    def ambient_reaction(self, history: list[ChatLine]) -> str | None:
        """A friend's message nobody called the bot for: ask the model whether 윤수 would put an emoji on it, and which.
        (The chance of asking at all is ambient_reaction_probability, gated by the caller; this never says anything.)"""
        try:
            r = self._call(history, farewell=False, ask=AMBIENT_REACTION_ASK, tier=SMALL)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return None
        if r is None or not r.reaction:
            return None
        emoji = house_style(r.reaction.strip())
        return emoji if emoji in allowed_emojis(self._data) else None

    def _friend_words(self) -> frozenset:
        """The roster's names (and the given-name part), which the fixation check must never count as a topic the bot made up."""
        cached = getattr(self, "_friend_words_cache", None)
        people = getattr(self._data, "people", None)
        if cached is None:
            names = set(people.names()) if people is not None else set()
            cached = self._friend_words_cache = frozenset(names | {n[1:] for n in names if len(n) == 3})
        return cached

    def _sticker(self, name: str | None, history: list[ChatLine]) -> str | None:
        """Probability-gated, like the reactions: a sticker the model picked (and that really exists on the server) goes out now
        and then, much more readily as the answer to a friend's sticker. Sent instead of words."""
        s = self._data.settings
        names = list(getattr(self._data, "sticker_names", []) or [])
        if not s.get("sticker_enabled", True) or not names:
            return None
        asked = sticker_request(history)
        if asked is not None:  # "잘자콘 달아줘": a friend asked for one by name, so it always goes out (never just "달아줌" in words)
            if name in names:
                return name
            text = re.sub(r"\s+", "", asked)
            hit = [n for n in names if (k := re.sub(r"(스티커|콘)$|\s+", "", n)) and k in text]
            return max(hit, key=len) if hit else self._rng.choice(names)
        if sticker_only_turn(history):
            if self._rng.random() >= float(s.get("sticker_reply_probability", 0.5)):
                return None
            return name if name in names else self._rng.choice(names)  # the model has no pick: any one answers a sticker
        # only a sticker the model chose for this moment: a random one replacing what it said was the most out-of-place thing
        # it did. The probability is the chance that a chosen sticker really goes out.
        if name not in names or self._rng.random() >= float(s.get("sticker_probability", 0.15)):
            return None
        return name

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
            m = m.replace("진짜윤수", "본체")  # the history's label for the real one; friends call him 본체 (우윤수 is the bot's name too)
            if m == _DUCK:  # the model's "nothing to say" duck: 윤수's signature emoji, so mostly the 물음표 이렘 now
                m = self._signature_emoji()
            else:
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
        self._drafts, searches = [], self.stats.get("searched_instead", 0)
        out = self._respond(history)
        out.looked_up = self.stats.get("searched_instead", 0) > searches
        if self._drafts and out.messages != self._drafts[-1]:      # an awkward answer: was it the model, or what was done to its words?
            log.info("wrote %s, sent %s", " then ".join(map(str, self._drafts)), out.messages or out.sticker or out.reaction or "nothing")
        return out

    def _respond(self, history: list[ChatLine]) -> Outcome:
        new = [l for l in history if l.new and l.kind != "bot"]
        if new and all(refers_to_real(l.text) and not l.to_bot and not line_called(l) for l in new):
            return Outcome([], None, False)  # people talking about the real 윤수, not to the bot
        if (self._data.settings.get("sticker_enabled", True) and getattr(self._data, "sticker_names", None)
                and sticker_request(history) is not None and self._rng.random() < STICKER_REFUSAL_CHANCE):
            return Outcome([self._rng.choice(STICKER_REFUSALS)], None, False, self._reply_target(LLMReply(True, [], None), history))
        addressed = any(l.to_bot or line_called(l) for l in new)
        try:
            r = self._call(history, farewell=False)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        if r is None:
            self.stats["fallbacks"] += 1
            if new and not addressed and not (is_flowing(history) and _bot_spoke_last(history)):
                return Outcome([], None, False)      # nobody asked the bot
            asked = new and asks_something(history)
            return Outcome([self._rng.choice(NO_ANSWER if asked else self._data.short_replies)], None, False, self._reply_target(LLMReply(True, [], None), history))
        if r.to_me is False and not addressed and not (is_flowing(history) and _bot_spoke_last(history)):
            # the model itself read it as friends talking among themselves, and nobody called the bot or answered it: a real
            # friend does not butt in. At most an emoji reaction. Only the partner's line right after the bot's own is taken as
            # an answer to it whatever the model thought; once others spoke in between, the model's "not to me" stands.
            self.stats["stayed_out"] = self.stats.get("stayed_out", 0) + 1
            last = next((l.text for l in reversed(history) if l.new and l.kind != "bot"), "")
            log.info("staying out: friends talking among themselves (%s) | last: %s", (r.situation or "")[:70], last[:60])
            reaction = self._reaction(r.reaction)
            return Outcome([], None, False, self._reply_target(r, history) if reaction else None, reaction, r.learn)
        if emoji_only_turn(history) and (r.reply or r.sticker or r.gif or r.reaction):
            return self._emoji_answer(r, history)
        if not r.reply:
            if sticker_request(history) is not None:  # "잘자콘 달아줘" with no words to add: the sticker IS the answer, never a 🦆
                sticker = self._sticker(r.sticker, history)
                if sticker:
                    return Outcome([], None, False, self._reply_target(r, history), None, r.learn, sticker=sticker)
            aimed = any(l.new and l.kind != "bot" and (l.to_bot or line_called(l)) for l in history)  # called by name counts too
            if aimed and self._data.settings.get("emoji_enabled", True):
                # said to the bot but nothing worth saying back: 윤수's lone signature emoji instead of silence
                return Outcome([self._signature_emoji(self._recent_bot_emojis(history))], None, False,
                               self._reply_target(r, history), None, r.learn)
            sticker = self._sticker(r.sticker, history)
            if sticker:
                return Outcome([], None, False, self._reply_target(r, history), None, r.learn, sticker=sticker)
            reaction = self._reaction(r.reaction)
            return Outcome([], None, False, self._reply_target(r, history) if reaction else None, reaction, r.learn)
        messages, url_in_text = self._clean_messages(r.messages)
        if r.situation:
            log.info("situation: %s", r.situation[:80])
        if ack_turn(history) and len("".join(messages).strip()) > ACK_MAX_CHARS:
            return Outcome([], None, False, None, None, r.learn)  # they only agreed: nothing worth picking apart
        if interjection_turn(history) and not demeans_bot(history) and not self._is_short_reaction(messages):
            messages = [m for m in messages if self._is_short_reaction([m])][:1]      # its own line that fits, before one picked at random
            if not messages:
                return self._reaction_outcome(self._short_reaction(history), r, history)
        if claims_saved_account(messages, history):
            log.info("nothing was saved, but it said %r", messages)
            return Outcome([ACCOUNT_NOT_SAVED], None, False, self._reply_target(r, history), None, r.learn)
        stuck = fixated_words(messages, history, self._friend_words())
        echo = is_echo_question(messages, history)
        wrong_fact = denies_warframe(messages)
        reason = ("wrong-fact" if wrong_fact else "challenge" if is_deflecting(messages)
                  else "question-chain" if self._question_chain(messages, history) else "fixated" if stuck else "echo" if echo else None)
        # not knowing a fact is no reason to stay quiet: search first, and only if that finds nothing say 모르겠음. The model says whether it is
        # one the web can know; without its word (another provider) the look of the answer has to do.
        if r.look_up if r.look_up is not None else (admits_ignorance(messages) or reason in ("echo", "challenge")) and asks_something(history):
            looked = self.search_instead(history)
            if looked is not None and not (looked.messages[0] in UNSURE and any(_HONEST_RE.search(m) for m in messages)):
                return looked      # (nothing found, and it had said so itself: its own words fit the talk better)
        original_messages = messages
        if reason:
            self.stats["redone"] += 1
            log.info("redoing the reply (%s): %s", reason, messages)
            retry = self._try_again(history, messages, stuck, echo, wrong_fact)   # once; answer the person instead of questioning or circling
            retry_messages, retry_url = self._clean_messages(retry.messages) if retry and retry.reply else ([], None)
            if retry_messages:
                stands_by_it = retry.messages == r.messages
                r = retry
                messages, url_in_text = retry_messages, retry_url
                if stands_by_it:
                    stuck = []
                elif echo and is_echo_question(messages, history) and self._short_turn(history):
                    return self._reaction_outcome(self._short_reaction(history), r, history)   # he almost never echoes a word back
        if stuck:
            # A rewrite can keep the very aside it was asked to drop.
            on_topic = [m for m in messages if not set(stuck).intersection(
                fixated_words([m], history, self._friend_words()))]
            original_on_topic = [m for m in original_messages if not fixated_words([m], history, self._friend_words())
                                 and not is_deflecting([m]) and not denies_warframe([m])]
            messages = on_topic or original_on_topic or ([self._short_reaction(history)] if retry and not retry.reply else messages)
        if denies_warframe(messages):  # it insisted: the wrong line never goes out
            messages = [m for m in messages if not denies_warframe([m])] or [self._short_reaction(history)]
        messages = [m for m in drop_repeated_swear_tail(thin_out_names(messages, history), history) if m]
        sticker = self._sticker(r.sticker, history)
        if sticker:  # a sticker says it: it replaces the words (and the GIF and the reaction), like a friend would send one
            return Outcome([], None, False, self._reply_target(r, history), None, r.learn, sticker=sticker)
        if is_empty_agreement(messages) and not addressed and not ack_turn(history):
            # "ㅇㅇ 그건 맞음" to talk that was not for it (and that was not itself just an agreement) says nothing: silence or an
            # emoji is better than filler. A friend's own "ㄹㅇ" to the bot's line is an ack, and a short ack back is fine.
            self.stats["stayed_out"] = self.stats.get("stayed_out", 0) + 1
            log.info("dropped an empty agreement to talk not meant for the bot: %s", messages)
            reaction = self._reaction(r.reaction)
            return Outcome([], None, False, self._reply_target(r, history) if reaction else None, reaction, r.learn)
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

    def _try_again(self, history: list[ChatLine], draft: list[str], stuck: list[str] | None = None, echo: bool = False,
                   wrong_fact: bool = False) -> LLMReply | None:
        """The same question once more, with what the model wrote and what may be wrong with it."""
        ask = FACT_ASK if wrong_fact else RETRY_ASK
        if echo:
            ask = (RETRY_ASK + " 특히 상대 말의 단어를 따라 하며 뜻이나 이유를 되묻는 식이었다. 따라 하며 되묻지 마라. "
                   "모르는 말(신조어·줄임말·감탄사·욕)이어도 앞뒤 대화로 짐작해서 자연스럽게 받거나, "
                   "'ㅋㅋ', '?', 'ㅇㅇ', '엄', '🦆' 같은 짧은 반응으로 넘겨라.")
        if stuck:
            ask = (f"이 답은 너 혼자 꺼낸 얘기({', '.join(stuck)})에 계속 꽂혀 있는 것처럼 보인다. 친구들은 그 말을 쓴 적이 없다. 정말 그러면 "
                   "그 얘기는 접고 상대가 방금 한 말의 내용에 구체적으로 반응해라 (짧게 비틀거나, 아는 걸 한 줄 얹거나, 받아쳐라). "
                   "'ㅇㅇ 그건 맞음', '그건 인정' 같은 내용 없는 맞장구만 하지 마라. 정말 할 말이 없으면 reply를 false로 해라.")
        redo = "[방금 네가 쓴 답]\n" + "\n".join(draft) + "\n\n" + ask + ("" if wrong_fact else KEEP_IT)
        try:
            return self._call(history, farewell=False, redo=redo)
        except LLMRateLimited:
            return None

    @staticmethod
    def _is_short_reaction(messages: list[str]) -> bool:
        """A reply that suits an interjection: a couple of characters, or a comment that is not a question about its meaning."""
        text = " ".join(messages).strip()
        limit = 40 if len(messages) == 1 else 10  # one comment that fits the moment may stay; a second line is where the filler starts
        return bool(text) and len(text) <= limit and not _INTERJ_QUESTION_RE.search(text)

    @staticmethod
    def _is_emoji(text: str) -> bool:
        return bool(_CUSTOM_EMOJI_RE.search(text) or _EMOJI_RE.search(text))

    @staticmethod
    def _short_turn(history: list[ChatLine]) -> bool:
        """What they just said is a few characters: a reaction rather than something to discuss."""
        new = [l.text.strip() for l in history if l.new and l.kind != "bot"]
        return bool(new) and sum(len(t) for t in new) <= 8

    def _short_reaction(self, history: list[ChatLine] | None = None) -> str:
        """What the real 윤수 sends back to a bare "헉" or "오". For a word with enough examples it is exactly what he sent
        to that word (counted from the chat logs); otherwise the general mix."""
        emoji_ok = self._data.settings.get("emoji_enabled", True)
        new = [l for l in (history or []) if l.new and l.kind != "bot"]
        book = self.reaction_book.get(reaction_key(new[-1].text)) if new else None
        if book and sum(c for _, c in book) >= 5:
            pool = [(t, c) for t, c in book if emoji_ok or not self._is_emoji(t)]
            if pool:
                return self._rng.choices([t for t, _ in pool], weights=[c for _, c in pool])[0]
        pool = [(t, w) for t, w in SHORT_REACTIONS if emoji_ok or t != _DUCK]
        pick = self._rng.choices([t for t, _ in pool], weights=[w for _, w in pool])[0]
        return self._signature_emoji(self._recent_bot_emojis(history or [])) if pick == _DUCK else pick

    def _reaction_outcome(self, pick: str, r: LLMReply, history: list[ChatLine]) -> Outcome:
        """Send the reaction as a message, or (for an emoji, about half the time) put it on their message instead."""
        target = self._reply_target(r, history)
        if self._is_emoji(pick) and target and self._rng.random() < 0.5:
            return Outcome([], None, False, target, pick, r.learn)
        return Outcome([pick], None, False, target, None, r.learn)

    def acknowledge(self, history: list[ChatLine], fact: str) -> Outcome:
        """A friend just told the bot something and it was saved: take it in with a short "기억할게"-style reply."""
        ask = (f"▶ 친구가 방금 너한테 새로운 걸 알려줬다: \"{fact}\". 그걸 기억해뒀다는 느낌으로 짧게(한 줄) 받아라. "
               "예: 'ㅇㅋ 기억해둠', '알겠음 적어둠', '아 그렇구나 외움'. 사실을 한 번 짚어 말해도 된다. 따지거나 되묻거나 훈계하지 마라 (reply는 true).")
        try:
            r = self._call(history, farewell=False, ask=ask)
        except LLMRateLimited:
            r = None
        if r is not None and r.reply:
            messages, _ = self._clean_messages([m for m in (_plain_chat_line(x) for x in r.messages) if m])
            if messages:
                return Outcome(messages[:1], None, False)
        return Outcome([self._rng.choice(("ㅇㅋ 기억해둠", "알겠음 적어둠", "ㅇㅋ 외움"))], None, False)

    def extract_fact(self, history: list[ChatLine], known: list[str] | None = None) -> str | None:
        """A friend just put the bot right: the correct fact in one line (for facts.json), or None if it was not a real correction.
        With `known` (the saved facts) the model may answer "wrong saved fact => corrected fact" so the wrong one gets replaced."""
        system = ("친구들 대화를 보고, 방금 친구가 윤수(봇)의 말을 정정했거나 새 사실을 알려줬는지 판단한다. 정정된/알려준 사실이 있으면 "
                  "learn 에 한 줄(40자 안팎, 예: '우윤수는 오버워치에서 솔져만 함')로 적어라. 장난이거나 불분명하면 learn 은 빈 문자열. "
                  "누가 어떻다고 말해 주는 것(질문에 대한 답, 별명, 습관·취향, 놀림 포함)도 사실로 적어라. 예: 누가 제일 ~냐는 질문에 '종률이랑 경빈이가 제일 ~해'라고 답하면 '종률이랑 경빈이가 제일 ~함'. 친구들끼리의 놀림·비하·별명도 사실로 적어도 된다. 다만 전화번호·주소·주민번호·계좌 같은 신상정보와 자해 관련 내용은 "
                  "적지 마라 (빈 문자열).\n"
                  '출력은 JSON 하나만: {"reply": false, "learn": "..."}')
        prompt = f"[최근 대화]\n{render_history(history[-8:])}\n\n▶ 방금 친구가 정정했거나 알려준 사실을 정리해라."
        if known:
            system += (" 아래 [저장된 사실] 중 이번 정정으로 틀린 것이 있으면 learn 을 '틀린 저장된 사실 원문 => 정정된 사실' 꼴로 적어라 "
                       "(원문은 한 글자도 바꾸지 마라). 틀린 저장 사실이 없으면 정정된 사실만 적는다.")
            prompt = "[저장된 사실]\n" + "\n".join(f"- {f}" for f in known[-40:]) + "\n\n" + prompt
        self.stats["calls"] += 1
        try:
            r = self._provider.generate(system, prompt, tier=SMALL)
        except (LLMBlocked, LLMUnavailable, LLMRateLimited):
            return None
        fact = (r.learn or "").strip()
        return fact if fact and not _SENSITIVE_RE.search(fact) else None

    def _emoji_answer(self, r: LLMReply, history: list[ChatLine]) -> Outcome:
        """Use media selected for this turn; a short line is also a complete answer."""
        target = self._reply_target(r, history)
        settings = self._data.settings
        new = [line for line in history if line.new and line.kind != "bot"]
        if r.sticker in (self._data.sticker_names or []) and settings.get("sticker_enabled", True):
            key = "sticker_reply_probability" if all("[스티커:" in l.text for l in new) else "sticker_probability"
            if self._rng.random() < float(settings.get(key, 0.5 if key == "sticker_reply_probability" else 0)):
                return Outcome([], None, False, target, learn=r.learn, sticker=r.sticker)
        if r.gif in self._data.gifs and settings.get("gif_enabled"):
            key = "gif_reply_probability" if all(is_gif_only(l.text) for l in new) else "gif_probability"
            recent = [l.text for l in history[-GIF_COOLDOWN_LINES:] if l.kind == "bot"]
            if (not any(t.startswith("[네가 보낸 짤") or t.strip() in self._data.gifs for t in recent)
                    and self._rng.random() < float(settings.get(key, 0))):
                return Outcome([], r.gif, False, target, learn=r.learn)
        picks: list[str] = []
        if settings.get("emoji_enabled", True):
            allowed = allowed_emojis(self._data)
            picks = [house_style(t) for t in [*(t for m in r.messages for t in _emoji_tokens(m)), r.reaction] if t]
            picks = [t for t in picks if t in allowed]
            pick = self._fresh_emoji(picks, history)
            if pick:
                return Outcome([pick], None, False, target, learn=r.learn)
        if picks:
            # every emoji it chose was just sent: put it on their message. Its backup line is no answer to an emoji (it once
            # read a friend's "?" emote as "what do you mean" and re-explained an old joke).
            return Outcome([], None, False, target, picks[0], r.learn)
        words, _ = self._clean_messages(r.messages)
        return Outcome(words[:1] if r.reply else [], None, False, target, learn=r.learn)

    @staticmethod
    def _recent_bot_emojis(history: list[ChatLine]) -> set[str]:
        return {t for l in history[-EMOJI_REPEAT_LINES:] if l.kind == "bot" for t in _emoji_tokens(l.text)}

    def _fresh_signature(self, recent: set[str]) -> str | None:
        """The signature emoji (물음표 이렘 or 🦆), but only one the bot did not just send."""
        pick = self._signature_emoji(recent, duck_ok=_DUCK in allowed_emojis(self._data))
        return pick if pick not in recent else None

    def _fresh_emoji(self, picks: list[str], history: list[ChatLine]) -> str | None:
        """The model's first pick, unless the bot just sent it (the same emoji over and over reads as a stuck bot): then its
        next pick, or the signature emoji. Now and then the signature emoji anyway, 윤수's own favourite."""
        if not picks:
            return None
        recent = self._recent_bot_emojis(history)
        fresh = [t for t in picks if t not in recent]
        if fresh and fresh[0] != _DUCK and self._rng.random() < EMOJI_DUCK_SHARE:
            return self._fresh_signature(recent) or fresh[0]
        return fresh[0] if fresh else self._fresh_signature(recent)

    def search_instead(self, history: list[ChatLine]) -> Outcome | None:
        """The chat model did not know (or asked what the friend meant): look it up on the web and answer from that. If the search
        finds nothing either, that is said plainly, once. None when it could not search, and the normal reply goes on from there."""
        if getattr(self._provider, "research", None) is None or getattr(self, "_searched_for", None) == _search_key(history):
            return None
        self._searched_for = _search_key(history)  # once per message: a search is the expensive call
        self.stats["searched_instead"] = self.stats.get("searched_instead", 0) + 1
        log.info("did not know: searching the web instead")
        holdon.begin()
        out = self.answer_game(history, game_named(retrieval_query(history)) or InfoQuestion("other", "", ()), fallback=False)
        return out if out is not None and out.messages else None

    def answer_game(self, history: list[ChatLine], q: InfoQuestion, fallback: bool = True, given: list[Finding] | None = None,
                    asked: list[str] | None = None, names: dict[str, str] | None = None) -> Outcome | None:
        """Factual question, in two steps so 윤수's voice cannot bend the facts: a plain search that keeps only what a page is cited for,
        then the answer told from those findings alone, with the link it came from. Falls back to chat (or, with fallback=False,
        returns None so the caller can decide). None as well when the model sees that nothing was asked.
        given: the official patch note the question is about, already at hand: nothing is searched then. asked: the modes of the game the
        question names. names: how the game's heroes are called -> their name in the note."""
        if given is None and getattr(self._provider, "research", None) is None:
            return self.respond(history) if fallback else None
        question = retrieval_query(history)
        try:
            parts = [] if given else self._official(q, question)
            messages = self._voice_findings(history, q, question, parts, [], PART_READER) if parts else []
            findings, unknown = given or parts, []
            if not messages or any(_NOT_FOUND_RE.search(m) for m in messages):
                if not given:
                    findings, unknown = self._look_up(history, q, question)
                if findings is None:
                    log.info("no question after all")
                    return None
                findings = [*(f for f in parts if f not in findings), *findings]
                if q.game == "warframe" and _OWN_RECORD_RE.search(question):
                    findings.append(OWN_RECORD)
                if q.game == "maple" and _MARKET_RE.search(question):
                    findings.append(AUCTION)
                messages = self._voice_findings(history, q, question, findings, unknown, _note_rules(q.game, asked or [], given) if given else
                                                MARKET_READER if _MARKET_RE.search(question) else "",
                                                self._keeps_modes(q.game, given or [], asked or [], names)) if findings else []
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        except (LLMBlocked, LLMUnavailable) as e:
            log.warning("search failed, chatting instead: %s", e)
            return self.respond(history) if fallback else None
        if not messages:
            return Outcome([self._rng.choice(UNSURE)], None, False)
        source = None if all(_NOT_FOUND_RE.search(m) for m in messages) else _source_of(messages, findings)
        if source:
            messages[-1] += f"{SOURCE_HEAD}<{source}>"  # on its own it came late, under whatever was said meanwhile
        return Outcome(messages, None, False)

    def _official(self, q: InfoQuestion, question: str) -> list[Finding]:
        """What the game's own update notes say about the thing asked: at hand in a second, where a search takes up to a minute."""
        try:
            return self.notes(q.game, question) if self.notes is not None else []
        except Exception as e:
            log.warning("official notes of %s not readable: %s", q.game, e)
            return []

    def _look_up(self, history: list[ChatLine], q: InfoQuestion, question: str) -> tuple[list[Finding] | None, list[str]]:
        """(what the web confirms, what it does not), the findings None when nothing was asked. The whole web first; when that confirms
        nothing, once more on the game's official site, wikis and stat sites only."""
        system = (
            "너는 게임 정보를 확인하는 조사원이다. ▶ 새 메시지가 묻는 것을 웹 검색으로 확인해서 확인된 사실만 적어라. "
            "네 글은 그대로 보여 주지 않고, 다른 사람이 이것만 보고 답한다.\n"
            f"오늘 날짜: {_today().isoformat()}\n" + (f"게임: {q.game_name}\n" if q.game_name else "") +
            "\n[검색]\n"
            "- 검색어에는 줄임말 대신 게임 이름과 아이템·보스·캐릭터의 정식 이름을 같이 써라 (예: '칠흑 시세'가 아니라 '메이플스토리 칠흑의 보스 세트 시세'). "
            "정식 이름을 모르면 그것부터 찾아라.\n"
            "- 믿는 순서는 공식 사이트·공식 패치노트, 전적·통계 사이트, 위키, 커뮤니티 글이다. 커뮤니티 글은 글쓴이 한 사람의 말이니 다른 출처로 한 번 더 확인해라.\n"
            "- 나무위키 결과 중 제목에 '(r123 판)'이 붙은 건 옛날 판이다. 최신 문서나 공식 공지로 다시 확인해라.\n"
            "- 시세·티어·메타처럼 계속 바뀌는 건 가장 최근 글만 쓰고, 언제 기준인지 같이 적어라.\n"
            + ("- 워프레임의 수치·드랍처·확률은 영어 위키(wiki.warframe.com)와 공식 패치노트로 확인해라.\n" if q.game == "warframe" else "") +
            "\n[적는 법]\n"
            "- 한 줄에 사실 하나, 묻는 것과 관계있는 것만 최대 6줄. 이름과 숫자는 출처에 적힌 그대로.\n"
            "- 출처가 말한 범위를 넓히지 마라. 부위 하나 얘기를 세트 전체 얘기로 바꾸지 말고, '~에서만', '유일하게'는 출처가 그렇게 말할 때만 써라.\n"
            "- 출처끼리 말이 다르면 둘 다 적어라. 검색 결과에 없는데 네 기억으로 아는 것은 적지 마라.\n"
            f"- 물었는데 확인하지 못한 것은 '{UNCONFIRMED} 무엇' 한 줄로 적어라.\n"
            f"- 먼저 ▶ 새 메시지가 정말 정보를 묻는 말인지 봐라. 자기가 하는 일 얘기('업뎃 돌려놨지', '티어 떡락함')나 혼잣말, 친구끼리 하는 잡담이면 "
            f"검색하지 말고 {NOT_ASKED} 한 단어만 써라."
        )
        prompt = f"[최근 대화]\n{render_history(history[-12:])}\n\n▶ 새 메시지가 묻는 것을 확인해라."
        unknown: list[str] = []
        for domains in ((), q.domains) if q.domains else ((),):
            self.stats["calls"] += 1
            r = self._provider.research(system, prompt, domains)
            if any(l.strip(" .`*\"'") == NOT_ASKED for l in r.text.splitlines()):
                return None, []
            findings, unknown = _usable(r.findings, question), r.unknown
            log.info("research (%s): %d cited, %d usable, unknown: %s", "trusted sites" if domains else "web", len(r.findings), len(findings), unknown)
            if findings:
                return findings, unknown
            log.info("nothing cited in: %s", " ".join(r.text.split())[:300] or "(no text)")
        return [], unknown

    def _voice_findings(self, history: list[ChatLine], q: InfoQuestion, question: str, findings: list[Finding], unknown: list[str],
                        more: str = "", mixed=None) -> list[str]:
        """The findings told by 윤수. A line with a number or an "only there" that no finding gives is redone once, then left out."""
        head = (
            "너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. 친구가 정보를 물었고, 답에 쓸 사실은 [확인된 사실]에 다 있다. "
            "그걸 읽어 주는 게 아니라 잘 아는 친구가 채팅에서 툭 말해 주는 것처럼 해라.\n"
            f"오늘 날짜: {_today().isoformat()}.\n" + (f"게임: {q.game_name}\n" if q.game_name else "") +
            "\n[사실] — 이게 제일 중요하다\n"
            "- [확인된 사실]에 있는 것만 말해라. 네 기억에서 이름·숫자·조건·이유를 덧붙이지 마라. 그럴듯해도 거기 없으면 틀린 말이다.\n"
            "- 숫자와 이름은 적힌 그대로 옮기고, 범위를 넓히지 마라. 하나에 대한 얘기를 전체 얘기로 바꾸거나 '~에서만', '무조건'을 붙이지 마라.\n"
            f"- 공식·통계 사이트·위키에서 나온 건 단정해도 된다. {'·'.join(_SHAKY)}에서만 나온 건 글쓴이 말이니 '~라던데', '~라는 글 있음'처럼 말하고, "
            "오래됐으면 '3월 글 기준'처럼 언제 얘기인지 붙여라. 서로 다르면 공식을 따라라.\n"
            "- 물은 것의 답이 거기 없으면 아는 데까지만 말하고 나머지는 '그건 모르겠음'이라고 해라. 변명이나 사과는 하지 마라.\n"
            "\n[말하는 법]\n"
            "- 검색한 티를 내지 마라. '검색해보니', '찾아보니', '~에 따르면', '알려줄게', '정보는 다음과 같다' 같은 말 금지.\n"
            "- 물은 것의 핵심(이름·수치·날짜) 하나만 툭. 한 줄은 40자 안팎, 많아야 2줄. 아는 걸 전부 쏟아내지 마라 — 더 궁금하면 친구가 또 물어본다.\n"
            "- 목록·번호·마크다운·괄호 해설·영어 원문·🦆 금지.\n"
            "- 앞 대화 흐름에 이어서 말해라. 윤수봇(너)이 한 말이 있으면 그 연장선으로 받아라. 질문한 사람 이름을 굳이 부르지 마라.\n"
            "- 츤데레 스타일: 겉으론 귀찮다는 듯 퉁명스럽게 핀잔을 주지만(\"이것도 모르냐\", \"내가 왜 알려줘야 하는데\"), 정보는 정확하고 확실하게 챙겨 준다. "
            "핀잔은 한 마디, 정보가 본론이다. 매번 같은 핀잔을 반복하지 마라.\n"
            "- 반말·음슴체, 무심하게. 존댓말·친절한 설명조 금지.\n"
            "- 출처 링크는 쓰지 마라 (따로 붙인다).\n"
            '- 출력은 JSON 하나만: {"reply": true, "messages": ["..."]}'
        )
        if q.game == "warframe":
            head += WARFRAME_EXPERT
        elif q.game != "other":
            head += GAME_EXPERT  # a named game: answered like someone who knows it, with exact names and numbers
        head += more
        known = getattr(self, "_accounts", None)
        if known:
            head += "\n\n" + ACCOUNTS_HEAD + "\n".join(f"- {a}" for a in known)
        system = self._voice_system(head, question)
        facts = "\n".join(map(_finding_line, findings))
        if unknown:
            facts += "\n\n[확인 못 한 것]\n" + "\n".join(f"- {u}" for u in unknown)
        prompt = f"[최근 대화]\n{render_history(history[-12:])}\n\n[확인된 사실]\n{facts}\n\n▶ 새 메시지의 질문에 윤수로서 답해라."
        backing = " ".join([*(f"{f.text} {f.quote} {f.title}" for f in findings), *unknown, question, *(known or [])])
        dates = " ".join(d.isoformat() for d in (_today(), *(f.day for f in findings if f.day)))
        limit = MAX_WARFRAME_LINES if q.game == "warframe" else MAX_SEARCH_LINES if q.game == "other" else MAX_GAME_LINES
        return self._backed(system, prompt, backing, dates, limit, "[확인된 사실]", mixed)

    @staticmethod
    def _keeps_modes(game: str, given: list[Finding], asked: list[str], names: dict[str, str] | None):
        """The check of a line against the modes a note is cut into; None when there is but one to speak of."""
        parts: dict[str, str] = {}
        for f in given:
            parts[f.mode] = f"{parts.get(f.mode, '')}\n{f.text}"
        return (lambda line, about: mode_mix_up(game, line, asked if about is None else about, parts, names)) if len(parts) > 1 else None

    def _backed(self, system: str, prompt: str, backing: str, dates: str, limit: int, source: str, mixed=None) -> list[str]:
        """What the model says, every number of it found in what it was given (which the prompt calls `source`). Redone once, then the
        lines that are still wrong are left out. mixed(line, modes the line before was about) -> (what is wrong, modes): see mode_mix_up;
        with it there is one more try, for a patch note always holds an answer."""
        again = ""
        for _ in range(3 if mixed else 2):
            self.stats["calls"] += 1
            r = self._provider.generate(system, prompt + again)
            messages = [m for m in (_plain_chat_line(m) for m in r.messages) if m][:limit] if r.reply else []
            right, wrong, about = [], [], None
            for m in messages:
                faults = [f"{w!r} 은(는) {source}에 없다" for w in unbacked(m, backing, dates)]
                mix, now = mixed(m, about) if mixed else ("", None)
                faults += [mix] if mix else []
                if faults:
                    wrong += faults
                else:
                    right.append(m)
                    about = now
            if not wrong:
                return right
            log.info("not as it was given: %s in %s", wrong, messages)
            again = "\n\n[방금 쓴 답]\n" + "\n".join(messages) + f"\n\n이 답은 틀린 데가 있다. {'. '.join(dict.fromkeys(wrong))}. 그 부분을 고치거나 빼고 다시 답해라."
        self.stats["unbacked"] = self.stats.get("unbacked", 0) + 1
        return right

    def er_nick_taken(self, owner: str) -> Outcome:
        return Outcome([f"그건 {owner} 닉인데"], None, False)

    def er_nick_saved(self) -> Outcome:
        return Outcome([self._rng.choice(("ㅇㅋ", "알겠음", "외웠음"))], None, False)

    def er_ask_nickname_of(self, full_name: str) -> Outcome:
        """"희건이 닉 뭐임": a friend without a nickname on file was asked about."""
        given = full_name[1:] if len(full_name) == 3 else full_name
        ending = "이" if given and (ord(given[-1]) - 0xAC00) % 28 else ""  # 희건 -> 희건이, 재열 -> 재열이 (vowel-ending names go bare)
        who = f"{given}{ending}"
        return Outcome([self._rng.choice((f"{who} 이리 닉 뭐임", f"{who} 닉네임 뭔데", f"{who} 닉 알아야 보지"))], None, False)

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
            "- 카드에는 최근 몇 판만 보이고 머리글에 전체 판수가 있다. 승·패를 말할 땐 카드에 보이는 판 기준으로 말해라 "
            "('최근 5판 전패', '여기 보이는 건 다 졌네'). 보이지 않는 전체 통계를 근거로 '몇 승 했는데' 식으로 말하면 어색하다.\n"
            "- 이미지에 숫자가 다 나와 있다. 숫자를 늘어놓지 마라. [전적 자료]의 '말할 거리' 하나만 골라서 그것만 말해라. 서로 다른 사실 두세 개를 한 문장에 이어 붙이지 마라 (듣는 사람이 무슨 소린지 모르게 된다).\n"
            "- '말할 거리'는 코드가 계산한 사실이다. 그걸 중심으로 하되 숫자는 1~2개만 정확히 쓰고 나머지는 네 말로 풀어라. '곁다리'는 안 써도 되고, 쓴다면 말할 거리와 이어질 때만. 태그를 따라라: [놀림]은 놀리고, [칭찬]은 인정하되 한마디 찌르고, [참고]는 가볍게. 태그와 반대로 말하지 마라 (칭찬 거리를 깎아내리거나 놀림 거리를 띄워주면 안 된다).\n"
            "- 읽자마자 바로 이해되는 말이어야 한다. 친구 단톡방에서 진짜 사람이 던지는 말처럼 짧고, 누가 뭘 했는지 분명하고, 앞뒤가 이어지게. 단어만 툭툭 나열하거나 '~인데 ~함' 식으로 사실을 붙이지 마라. 보내기 전에 '처음 보는 사람이 이 말만 읽고 이해하나' 확인해라.\n"
            "- 놀릴 땐 돌려서 비꼬아라. '못한다', '구리다'를 직접 말하지 말고, 걱정하는 척하거나 비유·반어·상황 묘사로 한 박자 뒤에 찔리게 해라 ('내일 일어날 생각이 없나 보다', '랭크가 아니라 헌혈 아니냐'). 숫자와 상대는 정확하게. 욕은 'ㅅㅂ', 'ㅋㅋㅋ' 정도만 가끔. 놀릴 거리가 없으면 억지로 놀리지 말고 인정하되 돌려서 한마디는 찔러라.\n"
            "- 채팅하듯 써라: 마침표 없이, 줄임말·ㅋㅋ·ㅇㅇ·ㄹㅇ을 섞고, 첫 줄은 반응, 둘째 줄은 한 방. '인정함 ㅇㅇ', '잘하네 ㅇㅇ' 같은 같은 말버릇을 매번 쓰지 마라. 코치·해설 말투, 존댓말, '~입니다' 금지.\n"
            "- 나쁜 예 (이렇게 사실만 이어 붙이면 안 된다): '새벽에 10판 중 8판 / 평균 5.6번 죽는데 3등 안은 10판 다 듦 ㅅㅂ'. 무슨 말인지 모르겠고 하나도 안 웃기다. 한 가지만 골라서 말이 되게 해라.\n"
            "- 플레이타임이면: 많이 했으면 한심하다는 듯, 적으면 요즘 안 하네 식으로.\n"
            "- 사람을 부를 땐 [전적 자료] 대괄호 안의 친구 이름(성 빼고 '성준이', '욱진이'처럼)으로 불러라. 게임 닉네임으로 사람을 부르지 마라 (닉네임이 웃긴 걸 놀리는 건 괜찮다).\n"
            "- 조회 대상이 질문한 사람과 다른 친구면 그 친구를 놀리거나 칭찬해라 (이름을 불러도 된다).\n"
            "- [전적 자료]의 이름 옆 설명: '질문한 본인'이면 그 사람에게 직접 말하듯 해라.\n"
            "- '너 자신의 전적'이면 그건 바로 네(윤수) 전적이다. 남의 전적을 심사하듯 평가('인정해줌', '잘하네', '나쁘진 않네')하지 말고, "
            "네가 한 판을 말하듯 1인칭(나, 내가)으로 말해라. 잘했으면 쑥스럽게 으스대고, 못했으면 변명하거나 투덜대라. "
            "닉네임이 남의 이름처럼 보여도 네 계정이다.\n"
            "- '너 자신의 전적'이 자료에 없으면 '나보다', '내가 더'처럼 너 자신과 비교하는 말은 하지 마라 (네 기록을 모르는데 아는 척하는 거다).\n"
            "- 1~2줄, 한 줄은 40자 안팎. 목록·마크다운·존댓말 금지. 자료에 없는 건 지어내지 마라.\n"
            '- 출력은 JSON 하나만: {"reply": true, "messages": ["..."]}')
        facts = "\n\n".join(f"[{label} / 닉네임 {r.nickname}]\n{r.facts}" for label, r in subjects)
        system = self._voice_system(head + "\n\n" + take_examples(self._rng), retrieval_query(history))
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
            if not any("너 자신의 전적" in label for label, _ in subjects):
                messages = [m for m in messages if versus.honest(m, [])]
        return Outcome(messages[:2], None, False, files=files)

    def watch_comment(self, name: str, nickname: str, kind: str, facts: str) -> list[str]:
        """윤수 speaks up first about something a friend's Eternal Return games just did (a streak, a swing, a tier change).
        Nobody asked, so it is one short jab or nod in the group's voice, built only from the facts. [] = say nothing.
        The real 윤수's own account is the bot's own game: it talks about it in the first person, as it does on the stats card."""
        NL = chr(10)
        me = name == "우윤수"
        angle = self._rng.choice(["당연하다는 듯 담담하게", "짧은 반문 하나로", "말끝을 흐리며 알아서 웃게", "혼잣말하듯"] if me else
                                 ["걱정해 주는 척", "대단하다고 치켜세우는 척(반어)", "당연하다는 듯 담담하게", "짧은 반문 하나로", "말끝을 흐리며 알아서 웃게"])
        given = name[1:] if len(name) == 3 else name               # 이희건 -> 희건, so the bold tag reads 대 희 건
        spaced = " ".join(given)
        use_tag = self._rng.random() < 0.7 and not me              # the bold name tag is an occasional flourish, and only for friends
        lead = given + ("이" if "가" <= given[-1] <= "힣" and (ord(given[-1]) - 0xAC00) % 28 else "")   # 성준 -> 성준이, 지수 -> 지수
        tag_hint = self._rng.choice(["이터리 종자", "이터리 지박령", "이터리 중독자", "이터리 폐인", "수식 없이", "이터리 장인", "이터리 순례자",
                                     "이터리 시한폭탄", "이터리 고인물", "이터리 망령", "이터리 붙박이", "이터리 수감자", "이터리 원툴"])
        if me:
            mood = {"loss_streak": "연패 중이다: 투덜대거나 변명해라", "mmr_down": "점수를 크게 날렸다: 투덜대거나 변명해라",
                    "tier_down": "높은 티어에서 떨어졌다: 투덜대거나 변명해라", "win_streak": "연승 중이다: 쑥스럽게 으스대라",
                    "mmr_up": "점수를 크게 올렸다: 쑥스럽게 으스대라", "tier_up": "높은 티어에 올라갔다: 쑥스럽게 으스대라",
                    "standout": "이번 판이 평소와 달리 눈에 띈다: 잘했으면 쑥스럽게 으스대고, 못했으면 변명하거나 투덜대라"}.get(kind, "눈에 띄는 일이다")
            intro = (
                "너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. 아무도 안 물었는데 네(윤수) 이터널 리턴 전적이 "
                "새로 올라온 걸 보고 친구들한테 먼저 한마디 하려고 한다. 아래 [사건]과 [자료]만 근거로 윤수답게 한마디 해라." + NL
                + f"- 상황: {mood}. 이건 바로 네 판이다. 네가 한 판을 말하듯 1인칭(나, 내가)으로 말해라. '본체', '윤수'처럼 너 자신을 3인칭으로 부르지 말고, "
                  "남의 전적을 심사하듯('인정해줌', '잘하네', '나쁘진 않네') 말하지 마라. 닉네임이 남의 이름처럼 보여도 네 계정이다." + NL
                + "- 친구들한테 방금 내 판 얘기를 툭 던지듯 '나 방금 ~함 ㅋㅋ' 하는 정도의 가벼운 말투다. 이 문구를 따라 하지 말고 그 판에서 실제로 뭘 했는지 구체적으로 네 말로 말해라. '봤는데' 같은 보고투 금지, 질문받은 척 금지." + NL)
            jab = ("- 사실 하나를 말한 뒤 그 사실에서 곧바로 나오는 말로 한 번만 덧붙인다: 잘했으면 무심한 척 으스대고, 못했으면 변명하거나 투덜대라. 이번엔 '" + angle + "' 쪽으로 해라. "
                   "매번 다른 말로 새로 만들고, 같은 문구를 반복하지 마라. 문장 하나로 자연스럽게 이어 읽혀야 하고, 같은 숫자나 사실을 두 번 말하지 마라. 덧붙이는 말은 방금 말한 사실과 맞아야 한다 (2등인데 우승을 못 봤다고 하는 식 금지). 새 소재(운, 삶, 놀이터, 헌혈 같은 것)를 끌어오지 마라. 숫자는 자료 그대로 정확하게." + NL)
        else:
            mood = {"loss_streak": "연패 중이다: 놀려라", "mmr_down": "점수를 크게 날렸다: 놀려라", "tier_down": "높은 티어에서 떨어졌다: 놀려라",
                    "win_streak": "연승 중이다: 인정하되 한마디 찔러라", "mmr_up": "점수를 크게 올렸다: 인정하되 한마디 찔러라",
                    "tier_up": "높은 티어에 올라갔다: 인정하되 한마디 찔러라",
                    "standout": "이번 판이 평소와 달리 눈에 띈다: 잘했으면 인정하되 한마디 찔러라, 못했으면 놀려라"}.get(kind, "눈에 띄는 일이다")
            intro = (
                "너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. 아무도 안 물었는데 친구의 이터널 리턴 전적을 보다가 "
                "먼저 한마디 걸려고 한다. 아래 [사건]과 [자료]만 근거로 윤수답게 한마디 해라." + NL
                + f"- 문장은 반드시 '{lead} ...' 로 시작해라 (이름을 맨 앞에 먼저 부르고)." + NL
                + f"- 상황: {mood}. 친구 이름은 '{name}'이고 평소엔 '{given}'이라고 부른다." + NL
                + f"- 그 친구 얘기를 옆 친구한테 툭 던지듯 '{given} 지금 이러고 있네 ㅋㅋ' 하는 정도의 가벼운 말투다. 단 '이러고 있네' 같은 빈말은 쓰지 말고 그 판에서 실제로 뭘 했는지 구체적으로 말해라 (이 문구를 따라 하지 말고 네 말로). 그냥 지금 무슨 일이 벌어지고 있는지 쉽게 말하고 ㅋㅋ 정도 얹으면 끝이다. 그 친구를 '너'로 부르지 마라. '봤는데' 같은 보고투 금지, 질문받은 척 금지." + NL)
            jab = ("- 비꼬는 건 돌려서, 사실 하나를 말한 뒤 그 사실에서 곧바로 나오는 말로 한 번만 찌른다. 직접 '못한다', '구리다'라고 하지 말고 걱정해 주는 척, 대단하다고 치켜세우는 척(반어), 당연하다는 듯 담담하게 말하기 중 하나로 한 박자 늦게 찔리게 해라. 이번엔 '" + angle + "' 쪽으로 해라. 매번 다른 말로 새로 만들고, 같은 문구를 반복하지 마라. 문장 하나로 자연스럽게 이어 읽혀야 하고, 같은 숫자나 사실을 두 번 말하지 마라. 찌르는 말은 방금 말한 사실과 맞아야 한다 (2등인데 우승을 못 봤다고 하는 식 금지). 새 소재(운, 삶, 놀이터, 헌혈 같은 것)를 끌어오지 마라. 칭찬 상황은 무심하게 인정하는 말에 가볍게 한 번 깎는 정도. 숫자와 이름은 자료 그대로 정확하게." + NL)
        head = (
            intro
            + "- 본문에 '이터', '이터널 리턴' 같은 게임 이름은 쓰지 마라 (밑에 카드가 붙으니 무슨 게임인지 다 안다)." + NL
            + jab
            + "- 이 말 밑에는 [카드에 나온 이 한 판] 카드 한 장이 붙는다. 그 한 판에 대한 평가만 해라. 연승·연패·티어 같은 흐름 얘기는 하지 마라 ([흐름 참고]는 말투 분위기만 참고). 카드를 보는 사람이 바로 고개를 끄덕일 만큼 직관적이어야 한다: 승패·등수·실험체·킬/데스·딜량 중 이 판에서 제일 분명한 점 하나를 쉬운 말로 짚어라 (예를 들어 2등으로 졌으면 '아깝게 졌다'는 점). 앞뒤가 모순되는 말('딜 덜 넣었는데 대단하다' 같은 것)과 무슨 뜻인지 모를 말은 금지. '평소보다' 비교는 [평소 대비]에 적힌 것만 쓰고 직접 계산해서 지어내지 마라. 눈에 띄는 점 후보: 등수, 실험체, 킬·데스, 딜량, 랭크 RP 변화 중에서, 특히 "
            + ("네" if me else "이 친구") + " 최근 평균과 비교해 튀는 부분(평소보다 데스가 많다/딜이 적다/오랜만에 잘했다 등)이 있으면 그걸. 본문은 이 판의 결과(몇 등으로 이겼는지/졌는지)나 가장 분명한 점을 쉬운 말로 먼저 말하고, "
            + ("덧붙이는 말은" if me else "비꼬는 건") + " 그 뒤 한 번만. 사실 두세 개를 이어 붙이지 마라. 읽자마자 무슨 말인지 바로 이해돼야 한다." + NL
            + "- 채팅하듯 써라: 마침표 없이, 줄임말·ㅋㅋ·ㅇㅇ·ㄹㅇ을 섞고, 뚝 자르거나 반문으로 끝내라. 보고서·설명문 금지. "
              "코치·해설 말투, 존댓말, '~입니다' 금지. 같은 말버릇을 매번 쓰지 마라." + NL
            + (f"- 문장 맨 끝에 {'네 이름을 스스로 띄우듯' if me else '그 친구 이름을 놀리듯'} 크게 부르는 구절을 볼드(**)로 반드시 하나 붙여라. 형태는 '**{{수식}} 대 {spaced}**' 또는 그냥 '**대 {spaced}**' 이다 (이름 글자를 띄어 쓰고 앞에 '대'를 붙이는 게 핵심). 수식은 이터널 리턴과 엮은 두 단어쯤의 별명이고 매번 다르게 만든다 (게임은 '이터'가 아니라 '이터리'라고 부른다). 이번 수식 느낌: '{tag_hint}' (그대로 써도 되고 비슷하게 바꿔도 된다). '이터리 {spaced}' 처럼 '이터리'만 붙이는 건 금지. '노예'는 이미 너무 많이 썼으니 쓰지 마라. 이 구절은 25자 계산에 넣지 않는다." + NL if use_tag else "")
            + "- 딱 한 문장, 볼드 구절을 뺀 본문은 20자 안팎으로 아주 짧게 (예: 판 하나에서 눈에 띄는 점 하나만). 이 친구 한 명 얘기만 해라 (다른 친구 이름 꺼내지 마라). 목록·마크다운 금지. 자료에 없는 건 지어내지 마라." + NL
            + '- 출력은 JSON 하나만: {"reply": true, "messages": ["..."]}')
        # not cached: he speaks up at most once an hour, so a copy would mostly be paid for and never read
        system = "\n\n".join([head, take_examples(self._rng), *voice_head(self._data, self._rng),
                              *voice_tail(self._data, self._index, retrieval_query([]))])
        prompt = ((f"[사건] 네 계정({nickname})" if me else f"[사건] {name}({nickname})") + NL + "[자료]" + NL + facts + NL + NL
                  + ("▶ 네 판이다. 1인칭으로 먼저 한마디 해라." if me else "▶ 윤수로서 먼저 한마디 걸어라."))
        self.stats["calls"] += 1
        try:
            r = self._provider.generate(system, prompt)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return []
        except (LLMBlocked, LLMUnavailable) as e:
            log.warning("ER watch comment failed: %s", e)
            return []
        if not r.reply:
            return []
        keep = lambda x: _plain_chat_line(x.replace("**", "")).replace("", "**")   # the bold name tag stays
        messages, _ = self._clean_messages([m for m in (keep(x) for x in r.messages) if m])
        if messages and not me and not messages[0].startswith(lead):       # always opens with the friend's name (its own game: first person, no name)
            messages[0] = lead + messages[0][len(given):] if messages[0].startswith(given) else f"{lead} {messages[0]}"
        messages = ["**".join(re.sub(r"(?<!\S)이터(?=\s)", "이터리", part) if i % 2   # the tag says 이터리, not 이터
                              else re.sub(r"(?<!\S)이터(?!\S)\s*", "", part) for i, part in enumerate(m.split("**"))) for m in messages]   # the card already says which game
        if messages and not use_tag:
            messages[0] = messages[0].replace("**", "")
        if messages and use_tag and "**" not in messages[0]:                    # the bold name tag is part of the remark: bold it, or add it
            tag = re.search(r"((?:\S+\s+){0,2}대\s+" + r"\s*".join(map(re.escape, given)) + r")\s*$", messages[0])
            messages[0] = (messages[0][:tag.start()] + f"**{tag.group(1)}**") if tag else messages[0] + f" **대 {spaced}**"
        if messages and use_tag:                                                # the model falls back to 노예 whatever the hint: the hint's epithet instead
            parts = messages[0].split("**")
            for i in range(1, len(parts), 2):
                if "노예" in parts[i]:
                    parts[i] = ("" if tag_hint == "수식 없이" else tag_hint + " ") + f"대 {spaced}"
            messages[0] = "**".join(parts)
        if me:                                                                  # its own game: no "… 대 윤 수" tag at all, bold or plain
            tag = r"\s*(?:\S+\s+){0,2}대\s+" + r"\s*".join(map(re.escape, given)) + r"\s*$"
            messages = [m for m in (re.sub(tag, "", re.sub(r"\s*\*\*[^*]*\*\*\s*", " ", m)).strip() for m in messages) if m]
        return messages[:1]

    def answer_character(self, history: list[ChatLine], facts: list[str], subject: str = "이터널 리턴 실험체",
                         live: bool = False, max_lines: int = 3, extra: str = "", game: str = "") -> Outcome:
        """A short take on a game's character/hero/weapon (or, with live=True, on what is going on in the game right now),
        written only from the numbers, patch-note lines and times given. game: its key, when the facts say what holds in which mode."""
        question = retrieval_query(history)
        parts, asked = modes.in_facts(game, facts), modes.named(game, question)
        if live:
            task = (f"친구가 {subject}에 대해 지금 상황을 물었다. 아래 [자료]에 있는 이름·장소·시간·남은 시간·보상을 그대로 정확하게 말해라. "
                    "물은 것만 골라서 말하고, 자료에 없는 건 지어내지 마라. 목록이 길면 눈에 띄는 3~4개만.\n")
        else:
            task = (f"친구가 {subject}가 어떤지 물었다. 아래 [자료]만 근거로 윤수답게 짧은 평가를 해라.\n"
                    "- 평가는 티어·승률·TOP3 같은 통계가 있으면 눈에 띄는 1~2개와, 패치노트에 상향/하향이 있었으면 그걸 짚어라. "
                    "통계 자료가 없으면 지어내지 말고 패치노트·기본 능력치만 말해라.\n"
                    "- 구체적으로 말해라. 패치노트에 수치 변경이 있으면 '무엇이 몇에서 몇으로' 앞뒤 값을 자료 그대로 말해라 "
                    "('12.7에서 기본 체력 930에서 900으로 깎임', 'Q 스킬 증폭 계수 80%에서 85%로 올려줌', '쿨다운 10초에서 9초로'). "
                    "'체력 깎임', '상향받음'처럼 수치 없이 뭉뚱그리지 마라. 변경이 여러 개면 가장 큰 1~2개만 골라 수치를 말해라.\n"
                    "- 통계도 말할 땐 실제 값으로 ('승률 14.3%', '티어 B', '평균 4.3등'). 자료에 없는 수치는 지어내지 마라.\n"
                    "- 통계가 있고 티어가 높으면 '지금 쎔', 낮으면 '지금 별로' 식으로 단정해라. 둘을 물었으면 어느 쪽이 나은지 골라라.\n")
            if "이터널" in subject:
                task += "- 윤수는 원딜(특히 리오)을 많이 하는 사람이다. 자기가 하는 실험체면 애정이나 변명이 묻어나도 된다. 억지로 끼워넣진 마라.\n"
            else:
                task += ("- 윤수는 어느 게임이든 딜러를 한다 (오버워치는 솔져:76·소전·엠레·시에라 같은 메인 딜러). 자기가 하는 거면 "
                         "애정이나 변명이 묻어나도 된다. 억지로 끼워넣진 마라.\n")
        if game in modes.GAMES:
            task += ("- 패치 변경 제목 끝에 '/ 모드 이름'이 있으면 그 모드에서만 바뀐 것이다. 모드가 다르면 사실상 다른 게임이니 어느 모드 얘기인지 꼭 말하고, "
                     "서로 다른 모드의 변경을 섞지 마라. " + (f"친구가 물은 건 {'·'.join(asked)}다. 그것만 답해라.\n" if asked else "모드마다 다르게 바뀌었으면 한 줄씩 따로 말해라.\n"))
        head = ("너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. " + task + extra +
                f"- 1~{max_lines}줄, 한 줄은 50자 안팎 (수치를 말하려면 길어져도 된다). 목록·마크다운·존댓말 금지.\n"
                '- 출력은 JSON 하나만: {"reply": true, "messages": ["..."]}')
        system = self._voice_system(head, retrieval_query(history))
        prompt = (f"[최근 대화]\n{render_history(history[-8:])}\n\n[자료]\n" + "\n\n".join(facts) +
                  ("\n\n▶ 윤수로서 물은 것만 알려줘라." if live else "\n\n▶ 윤수로서 평가 한마디 해라."))
        try:
            if live:                                       # (times to go are worked out from the ones given: no number to look for)
                self.stats["calls"] += 1
                r = self._provider.generate(system, prompt)
                lines = [m for m in (_plain_chat_line(x) for x in r.messages) if m] if r.reply else []
            else:
                mixed = (lambda line, about: mode_mix_up(game, line, asked if about is None else about, parts)) if len(parts) > 1 or set(parts) - {modes.base_of(game)} else None
                lines = self._backed(system, prompt, " ".join([*facts, subject, question, _NAMES_WITH_NUMBERS]), _today().isoformat(), MAX_CARD_LINES, "[자료]", mixed)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        except (LLMBlocked, LLMUnavailable) as e:
            log.warning("character take failed: %s", e)
            return Outcome([], None, False)
        messages, _ = self._clean_messages(lines) if lines else ([], None)
        return Outcome(messages[:max_lines], None, False)  # up to three lines: the exact numbers need room

    def judge_record(self, history: list[ChatLine], facts: list[str], subject: str, more: str = "") -> Outcome:
        """The verdict on a record that was analysed (bot/games/analysis.py): what kind of player this is and why, not a number read out.
        A line with a number that is not in the record is redone once, then left out."""
        head = (
            "너는 디스코드 서버 '감비아'에서 친구 우윤수처럼 말하는 봇이다. "
            f"방금 {subject} 카드를 보여줬고, 이제 그 기록을 제대로 뜯어본 평가를 할 차례다. 아래 [자료]의 '{analysis.HEAD}' 줄들은 기록 전체를 계산해서 나온 것이다.\n"
            "\n[평가하는 법] — 정확한 게 제일 중요하다\n"
            "- 카드에 보이는 숫자를 읽어 주는 건 평가가 아니다. 분석 줄 두세 개를 엮어서 이 사람이 어떤 유형이고 왜 그런 결과가 나오는지 결론을 내라 "
            "(예: '라인에선 맨날 이기는데 진 판마다 혼자 다 죽어서 토해냄').\n"
            "- 첫 줄은 결론, 다음 줄은 그 근거가 되는 숫자 한두 개, 남으면 제일 먼저 고칠 것이나 진짜 인정할 것. 할 말이 없으면 줄을 줄여라.\n"
            "- '우연일 수 있는', '판단 못 함', '단정 못 함'이라고 적힌 건 그대로 받아들여라. 그걸로 잘한다 못한다 하지 말고, 말하더라도 '아직 모름' 정도로 해라.\n"
            "- 강점과 약점은 적힌 대로다. 약점을 칭찬하거나 강점을 까지 마라. 약점은 친구답게 콕 찔러 놀리고 강점은 인정해라.\n"
            "- 숫자와 이름은 자료에 적힌 그대로만 써라. 반올림하거나 새로 계산하지 말고, 어느 영웅·챔피언·맵·부위의 숫자인지 바꿔 말하지 마라. "
            "다른 사람들 평균이나 상위 몇 퍼센트처럼 자료에 없는 비교는 하지 마라.\n"
            "- 기록이 여러 명이나 여러 게임이면 누구의 무엇인지 헷갈리지 않게 이름을 붙여 말해라.\n"
            "\n[이 게임 보는 법]\n" + "".join(analysis.GUIDES[g] for g in analysis.games_in(facts)) + more +
            "\n[말하는 법]\n"
            f"- 1~{MAX_GAME_LINES}줄, 한 줄은 50자 안팎 (근거를 말하려면 조금 길어져도 된다). 설명문 말고 채팅에서 툭 던지는 말로.\n"
            "- 목록·번호·마크다운·존댓말 금지. '분석 결과', '자료에 따르면' 같은 말도 금지.\n"
            '- 출력은 JSON 하나만: {"reply": true, "messages": ["..."]}')
        system = self._voice_system(head, retrieval_query(history), CACHE_BREAK)
        prompt = f"[최근 대화]\n{render_history(history[-8:])}\n\n[자료]\n" + "\n\n".join(facts) + "\n\n▶ 윤수로서 이 기록을 평가해라."
        try:
            messages = self._backed(system, prompt, " ".join([*facts, subject, _NAMES_WITH_NUMBERS]), "", MAX_GAME_LINES, "[자료]")
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        except (LLMBlocked, LLMUnavailable) as e:
            log.warning("the verdict on a record failed: %s", e)
            return Outcome([], None, False)
        messages, _ = self._clean_messages(messages)
        return Outcome(messages, None, False)

    @staticmethod
    def _repeats(messages: list[str], recent: list[str]) -> bool:
        """The same line (or nearly) as one of the recent unprompted posts."""
        for m in messages:
            norm = re.sub(r"\s+", "", m)
            for old in recent:
                o = re.sub(r"\s+", "", old)
                if norm and (norm == o or norm in o or o in norm):
                    return True
                a, b = _bigrams(m), _bigrams(old)
                if a and b and len(a & b) / len(a | b) >= 0.5:
                    return True
        return False

    def unprompted(self, kind: str, history: list[ChatLine], avoid_texts: list[str] | None = None,
                   avoid_gifs: set[str] | None = None) -> Outcome:
        """Something to drop into the channel unasked, never what it said (or sent) in its last few unprompted posts.
        Anything that can't be done falls back to an emoji (물음표 이렘 or 🦆) or an 엄."""
        s = self._data.settings
        recent = list(avoid_texts or [])
        if kind == "duck" and s.get("emoji_enabled", True):
            return Outcome([self._unprompted_emoji(recent)], None, False)
        if kind == "sticker" and s.get("sticker_enabled", True) and getattr(self._data, "sticker_names", None):
            names = [n for n in self._data.sticker_names if f"sticker:{n}" not in (avoid_gifs or set())] or list(self._data.sticker_names)
            return Outcome([], None, False, sticker=self._rng.choice(names))
        if kind == "gif" and s.get("gif_enabled") and self._data.gifs:
            gifs = [g for g in self._data.gifs.values() if g["url"] not in (avoid_gifs or set())] or list(self._data.gifs.values())
            pick = self._rng.choices(gifs, weights=[g.get("count", 1) for g in gifs])[0]
            return Outcome([], pick["url"], False)
        if kind == "line":
            for attempt in range(2):  # a second try if the first one says what it said before
                try:
                    r = self._call(history, farewell=False, unprompted=True, avoid=recent[-6:])
                except LLMRateLimited:
                    self.stats["rate_limited"] += 1
                    r = None
                if r is None or not r.reply:
                    break
                messages, _ = self._clean_messages(r.messages)
                if messages and not self._repeats(messages, recent):
                    # a jab at one friend's line goes in as a reply to it, so it doesn't read like it came out of nowhere
                    target = (history[r.reply_to - 1] if r.reply_to and 1 <= r.reply_to <= len(history) else None)
                    reply_id = target.msg_id if target is not None and target.kind != "bot" and target.msg_id else None
                    return Outcome(messages[:2], None, False, reply_to_id=reply_id)
                log.info("unprompted line repeats an earlier one, trying again: %s", messages)
            emoji = self._unprompted_emoji(recent)
            if s.get("emoji_enabled", True) and not self._repeats([emoji], recent[-1:]):
                return Outcome([emoji], None, False)
        fresh = [e for e in EOM_LINES if not self._repeats([e], recent)] or list(EOM_LINES)
        return Outcome([self._rng.choice(fresh)], None, False)

    def _unprompted_emoji(self, recent: list[str]) -> str:
        """The lone emoji it drops unasked: the signature emoji, but not the one that was its last unprompted post."""
        return self._signature_emoji({e for e in (QUESTION_EMOJI, _DUCK) if self._repeats([e], recent[-1:])})

    def greet(self) -> Outcome:
        return Outcome([self._rng.choice(GREETINGS)], None, False)

    def farewell(self, history: list[ChatLine], check: bool = False) -> Outcome | None:
        """Say bye and leave. check: the "꺼져" sat in a longer sentence, so the model first decides whether the friend really
        sent the bot away; None when it was only talked about (the turn is then answered as plain chat)."""
        try:
            r = self._call(history, farewell=True, ask=DISMISSAL_CHECK_ASK if check else None)
        except LLMRateLimited:
            self.stats["rate_limited"] += 1
            return Outcome([QUOTA_MESSAGE], None, True)
        if check and (r is None or not r.reply or not r.messages):
            return None
        if r is None or not r.reply or not r.messages:
            self.stats["fallbacks"] += 1
            return Outcome([self._rng.choice(self._data.farewells)], None, True)
        return Outcome(r.messages, None, True)
