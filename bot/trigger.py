"""'하이 윤수' style invocation detection."""
import re

NICKNAMES: tuple[str, ...] = ("엄윤수", "우윤수", "윤수봇", "윤수")

_INVOKE_RE = re.compile(r"^[ \t]*하이[\s~!.,]*(?:" + "|".join(NICKNAMES) + ")", re.M)   # on any line: a question, a line break, then "하이 엄윤수, 부탁" is a call too


def is_invocation(text: str) -> bool:
    return bool(_INVOKE_RE.search(text))


def strip_invocation(text: str) -> str:
    """'하이 엄윤수 점심 뭐먹냐' / '윤수야 점심 뭐먹냐' / '야 윤수봇 뭐함' -> the part after the calling."""
    if is_invocation(text):
        out = _INVOKE_RE.sub("", text, count=1)
        return re.sub(r"(?m)^[ \t~!.,]+", "", out).lstrip(" ~!.,야아")   # (also the ", " left at the start of a line the call stood on)
    m = _CALL_START_RE.match(text)
    if m:
        return text[m.end():].lstrip(" ~!.,")
    return text


# "이제 꺼져" family: someone sends the bot away -> it says bye and leaves the conversation
_DISMISS_RE = re.compile(r"꺼1?져(?!\s*있)|꺼지셈|ㄲㅈ|이제\s*가라|저리\s*가")


# more polite or roundabout ways ("윤수씨 잠깐 나가있어", "좀 빠져", "비켜"). Between friends these words are everyday talk,
# so they only count when the message is addressed to the bot (its name used as a call, or a reply to it).
_DISMISS_BROAD_RE = re.compile(
    r"나가\s?(?:있어|있으|있자|있을래|라|줘|주세요|봐|요)|나가\s?있|빠져(?!\s?있)|빠지(?:라|셈|렴|세요|줘)|"
    r"(?:^|[\s,.~!])나가[\s~!.ㅋㅎ]*$|"  # a bare "이제 됐으니깐 나가"
    r"입\s?닥|닥쳐|그만\s?(?:해|하셈|하라|하자)|비켜|사라져|좀\s?나가|(?:저리|좀|잠깐)\s?가\s?있")


# "루미아 섬에서 꺼져라 콘 달아줘": a sticker/GIF named after a phrase and ASKED for. The "꺼져라" in it is a name, not an order to leave.
_ASK_MEDIA_RE = re.compile(r"(?:스티커|이모티콘|콘|짤|gif)\s*(?:좀\s*)?(?:하나\s*)?(?:달아|붙여|보내|써|쓰|올려|날려|줘|주라|줄래|해라|해줘|ㄱ)", re.I)


_MEDIA_TAG_RE = re.compile(r"\[(?:스티커|이미지)[^\]]*\]")
_ATTACHED_RE = re.compile(r"\[(?:(?:스티커|이미지)[^\]]*|사진/파일|GIF|임베드)\]")


def typed(text: str) -> str:
    """Only what the friend wrote. A sticker or picture is put into the message as a line that describes it ("[이미지: 고양이가 놀라고 있음]"),
    for the model to see; those are not their words, and no request may be read out of them."""
    own, tags = _ATTACHED_RE.subn("", text or "")
    return re.sub(r" {2,}", " ", own).strip() if tags else own


def is_dismissal(text: str, addressed: bool = False) -> bool:
    """Being sent away. "꺼져" and friends always count; the wider wording only when it is said to the bot. Only what the
    friend typed: a meme sticker or picture with "꺼져라" printed on it ("[스티커:루미아섬에서 꺼져라]") is a joke to answer."""
    text = _MEDIA_TAG_RE.sub(" ", text or "")
    if _ASK_MEDIA_RE.search(text):
        return False
    if _DISMISS_RE.search(text):
        return True
    return bool(_DISMISS_BROAD_RE.search(text)) and (addressed or is_called(text))


# what may stand around the order itself: the bot's name, "이제/좀/빨리", a swear, laughs, punctuation
_DISMISS_FILLER_RE = re.compile(r"윤수봇|[엄우]?윤수(?:씨|야|아)?|이제|그냥|걍|좀|잠깐|제발|빨리|당장|얼른|진짜|너|넌|니|야|아|라|요|"
                                r"[시씨]1?발|ㅅㅂ|ㅋ+|ㅎ+|ㅡ+|[\s.,!?~;]+")


def dismissal_is_clear(text: str) -> bool:
    """Nothing but the order to leave ("꺼져", "윤수봇 이제 꺼져 ㅋㅋ", "ㄲㅈ"). When the words sit in a longer sentence ("스티커에
    꺼져 글자 인식되던거 고쳤음") they may only be talked about: the model decides then."""
    rest = _MEDIA_TAG_RE.sub(" ", text or "")
    for rx in (_DISMISS_RE, _DISMISS_BROAD_RE):
        rest = rx.sub(" ", rest)
    return len(_DISMISS_FILLER_RE.sub("", rest)) <= 1


_REAL_REF_RE = re.compile(r"(?:진짜|찐|본체|원본)\s?(?:우\s?|엄\s?)?윤수|윤수\s?본체")
def refers_to_real(text: str) -> bool:
    """"진짜 윤수씨", "본체 윤수": the real person, not the bot."""
    return bool(_REAL_REF_RE.search(text or ""))


def mentions_bot(text: str) -> bool:
    """The bot's name used to speak to it ("윤수 안뇽", "윤수씨 경빈이잖아"). A name that is only talked about ("윤수가 어제",
    "윤수한테 물어봐", "진짜 윤수씨 말로") is not a call."""
    return is_called(text)



# --- being called without "하이": the way a person notices "아, 날 부르는구나" -------------------------------------
_ALL = "|".join(NICKNAMES)
_FILLER = r"(?:야|아|저기|혹시|ㅇㅇ|안녕|안뇽|ㅎㅇ|헬로|굿모닝|굿밤|하이)"
# name (+ 야/아) + calling punctuation, then a word boundary ("윤수정" is another name, not a call)
_CALL_START_RE = re.compile(rf"^\s*(?P<filler>(?:{_FILLER}[\s~!.,]*)*)(?P<name>{_ALL})(?P<voc>(?:씨|님|형|누나)?[야아]?)(?P<punct>[~!?.,]*)(?=\s|$)")
_CALL_END_RE = re.compile(rf"\S\s+(?P<name>{_ALL})(?P<voc>(?:씨|님|형|누나)?[야아]?)(?P<punct>[~!?.,]*)\s*$")
# attached particles / titles mean the name is being talked ABOUT ("윤수가", "윤수한테", "윤수봇이")
_ABOUT_RE = re.compile(rf"(?:{_ALL})(?:가|이|는|은|도|를|을|랑|이랑|의|한테|에게|네|님|씨|형|누나|처럼|보다|만|까지|부터|라고|라는)")
_ASKING_RE = re.compile(r"뭐|왜|어디|언제|누구|어케|어떻게|있냐|없냐|자냐|하냐|했냐|이냐|냐\??$|니\??$|\?|봐봐|봐라|와봐|알려|말해|해봐|ㄱ$|ㄱㄱ|하셈|보셈|좀|그만|빠져|비켜|나가|조용히|닥쳐|사라져|생각|어때|어떠|얼마|몇")
_PAST_RE = re.compile(r"어제|아까|저번|그때|예전|옛날|전에|했었|하더라|더라|했는데|하던")
_DIRECT_MAX_REST = 14  # "윤수 뭐함" is to the bot; a long sentence after the name is usually about him



# "윤수씨는 진짜윤수 어떻게 생각해": a name with a title and a topic particle, then a question = "and you, 윤수씨?" (said to the bot)
_ABSENCE_RE = re.compile(r"안\s?왔|왔냐|어디\s?갔|없냐|있냐|자냐|안\s?옴|언제\s?와")  # asking whether someone is around: about him, not to him
_TOPIC_CALL_RE = re.compile(
    rf"^\s*(?:{_FILLER}[\s~!.,]*)*(?P<name>{_ALL})(?:씨|님|형|누나)(?:는|은|도)\s+(?P<rest>.+)$")


_BOT_NAME_RE = re.compile(r"^\s*(?:(?:야|아|근데|아니|그럼|저기|혹시|ㅋ+|ㅎ+)[\s,~!.]*)*윤수봇(?![가-힣])")  # it opens the message
_BOT_ABOUT_RE = re.compile(r"윤수봇(?:가|이|는|은|도|를|을|랑|이랑|의|한테|에게|네|처럼|보다|만|까지|부터|라고|라는)")
# "윤수봇 지금 꺼놨음", "윤수봇 요즘 말 많아짐", "그럼 윤수봇 끄자": friends remarking on the bot to each other
_BOT_REMARK_RE = re.compile(r"(?:네|듯|같다|같음|같네|짐|됨|놨음|놨네|졌음|졌네|졌다|끄자|꺼버리자|저럼)[\s.!~;ㅋㅎ]*$")
_SECOND_PERSON_RE = re.compile(r"(?<![가-힣])(?:너가|니가|네가|너는|너도|넌|너|니|님|당신)(?![가-힣])")


def is_called(text: str, real_active: bool = False) -> bool:
    """Is this message calling the bot? "하이 윤수" always; "윤수봇 ..." always; and, like a person would notice,
    "윤수야", "야 윤수", "안녕 윤수", "윤수 자냐?", "...있냐 윤수?". Not when the name is just talked about
    ("윤수가 어제...", "윤수한테 물어봐"). real_active: the real 윤수 just spoke here, so a bare "윤수야" is
    probably meant for him — then only 하이-calls and 윤수봇 count."""
    text = text or ""
    if is_invocation(text):
        return True
    named = _BOT_NAME_RE.search(text)
    if named and not _BOT_ABOUT_RE.search(text):
        rest = text[named.end():]
        if _SECOND_PERSON_RE.search(rest) or not _BOT_REMARK_RE.search(rest):
            return True   # "윤수봇 너가 최고야", "근데 윤수봇 이거 앎": its own name, not talked about ("윤수봇이 그러는데")
    if real_active and not re.search(r"윤수봇|엄윤수", text):
        return False      # "엄윤수" is the friends' name for the bot ("하이 엄윤수"), so it still counts
    topic = _TOPIC_CALL_RE.match(text)
    if (topic and _ASKING_RE.search(topic.group("rest")) and not _PAST_RE.search(topic.group("rest"))
            and not _ABSENCE_RE.search(topic.group("rest"))):
        return True
    m = _CALL_START_RE.match(text)
    if m:
        rest = text[m.end():].strip()
        if m.group("filler") or m.group("voc") or m.group("punct") or not rest:
            return True
        if re.fullmatch(r"(?:안녕|안뇽|ㅎㅇ)[!.~]*", rest):
            return True
        if m.group("name") == "윤수봇" and re.search(r"(?:줘|주라|줄래|주세요|해라|대답|꺼져|안녕|ㅎㅇ|뭐해|[?])(?:[.!?~ ]*)$", rest):
            return True
        return bool(_ASKING_RE.search(rest)) and len(rest) <= _DIRECT_MAX_REST and not _PAST_RE.search(rest)
    m = _CALL_END_RE.search(text)
    if not m:
        return False
    # a name at the very end is a call only when it is said like one: "윤수야", "윤수?", or after a question/request
    # ("있냐 윤수"). After an exclamation ("젠장 우윤수") it is just a phrase, not someone calling.
    return bool(m.group("voc") or m.group("punct") or _ASKING_RE.search(text[:m.start("name")]))
