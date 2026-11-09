"""'하이 윤수' style invocation detection."""
import re

NICKNAMES: tuple[str, ...] = ("엄윤수", "우윤수", "윤수봇", "윤수")

_INVOKE_RE = re.compile(r"^\s*하이[\s~!.,]*(?:" + "|".join(NICKNAMES) + ")")


def is_invocation(text: str) -> bool:
    return bool(_INVOKE_RE.match(text))


def strip_invocation(text: str) -> str:
    """'하이 엄윤수 점심 뭐먹냐' / '윤수야 점심 뭐먹냐' / '야 윤수봇 뭐함' -> the part after the calling."""
    if is_invocation(text):
        return _INVOKE_RE.sub("", text, count=1).lstrip(" ~!.,야아")
    m = _CALL_START_RE.match(text)
    if m:
        return text[m.end():].lstrip(" ~!.,")
    return text


# "이제 꺼져" family: someone sends the bot away -> it says bye and leaves the conversation
_DISMISS_RE = re.compile(r"꺼1?져(?!\s*있)|꺼지셈|ㄲㅈ|이제\s*가라|저리\s*가")


def is_dismissal(text: str) -> bool:
    return bool(_DISMISS_RE.search(text))


_NAME_RE = re.compile("|".join(NICKNAMES))


def mentions_bot(text: str) -> bool:
    """Any of the bot's names in the message ("윤수 안뇽") — during a conversation that means it's talking to the bot."""
    return bool(_NAME_RE.search(text or ""))


# --- being called without "하이": the way a person notices "아, 날 부르는구나" -------------------------------------
_ALL = "|".join(NICKNAMES)
_FILLER = r"(?:야|아|저기|혹시|ㅇㅇ|안녕|안뇽|ㅎㅇ|헬로|굿모닝|굿밤|하이)"
# name (+ 야/아) + calling punctuation, then a word boundary ("윤수정" is another name, not a call)
_CALL_START_RE = re.compile(rf"^\s*(?P<filler>(?:{_FILLER}[\s~!.,]*)*)(?P<name>{_ALL})(?P<voc>[야아]?)(?P<punct>[~!?.,]*)(?=\s|$)")
_CALL_END_RE = re.compile(rf"\S\s+(?P<name>{_ALL})(?P<voc>[야아]?)[~!?.,]*\s*$")
# attached particles / titles mean the name is being talked ABOUT ("윤수가", "윤수한테", "윤수봇이")
_ABOUT_RE = re.compile(rf"(?:{_ALL})(?:가|이|는|은|도|를|을|랑|이랑|의|한테|에게|네|님|씨|형|누나|처럼|보다|만|까지|부터|라고|라는)")
_ASKING_RE = re.compile(r"뭐|왜|어디|언제|누구|어케|어떻게|있냐|없냐|자냐|하냐|했냐|이냐|냐\??$|니\??$|\?|봐봐|봐라|와봐|알려|말해|해봐|ㄱ$|ㄱㄱ|하셈|보셈|좀")
_PAST_RE = re.compile(r"어제|아까|저번|그때|예전|옛날|전에|했었|하더라|더라|했는데|하던")
_DIRECT_MAX_REST = 14  # "윤수 뭐함" is to the bot; a long sentence after the name is usually about him
_BOT_NAME_RE = re.compile(r"윤수봇(?![가-힣])(?!(?:가|이|는|은|도|를|을|랑|이랑|의|한테|에게|네|님|씨|형|누나))")


def is_called(text: str, real_active: bool = False) -> bool:
    """Is this message calling the bot? "하이 윤수" always; "윤수봇 ..." always; and, like a person would notice,
    "윤수야", "야 윤수", "안녕 윤수", "윤수 자냐?", "...있냐 윤수?". Not when the name is just talked about
    ("윤수가 어제...", "윤수한테 물어봐"). real_active: the real 윤수 just spoke here, so a bare "윤수야" is
    probably meant for him — then only 하이-calls and 윤수봇 count."""
    text = text or ""
    if is_invocation(text) or _BOT_NAME_RE.search(text) and not _ABOUT_RE.search(text.replace("윤수봇", "")):
        return True
    if real_active:
        return False
    m = _CALL_START_RE.match(text)
    if m:
        rest = text[m.end():].strip()
        if m.group("filler") or m.group("voc") or m.group("punct") or not rest:
            return True
        return bool(_ASKING_RE.search(rest)) and len(rest) <= _DIRECT_MAX_REST and not _PAST_RE.search(rest)
    return bool(_CALL_END_RE.search(text))
