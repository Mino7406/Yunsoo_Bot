"""A friend's name the way it is said in a chat, with whatever hangs behind it: a particle, a title or both ("가람이", "가람씨", "가람이형꺼",
"가람님은"). Every feature that looks for a name asks here, so all of them understand the same ways of saying one. Also whether a word
reads as the name of somebody the bot has not heard of yet, who is then asked about and remembered."""
import hashlib
import re

_TITLE = r"(?:씨|님|형님|형아|형|누나|누님|언니|오빠|군|양|쌤|선생님|선배님|선배|쨩|짱|쿤)"
_OWN = r"(?:꺼|거|것|건|껀|걸|껄)"
_PARTICLE = r"(?:이랑|이|가|은|는|도|을|를|의|랑|하고|한테|에게|께|만|보다)"
HANGING = rf"이?(?:\s*{_TITLE})?(?:이|의|네)?\s*{_OWN}?{_PARTICLE}?"          # all of it, except the 아/야 of calling somebody
_TAIL = re.compile(rf"{HANGING}(?:아|야)?")
_APART = re.compile(rf"(\S+)\s+({_TITLE}(?:이|의|네)?{_OWN}?(?:{_PARTICLE}|아|야)?|{_OWN}{_PARTICLE}?)(?=[\s?!.~]|$)")

SURNAMES = frozenset("김이박최정강조윤장임한오서신권황안송류유전홍고문양손배백허남심노하곽성차주우구민진지엄채원천방공현함변염여추도석선설마길연위표명기반왕금옥육인맹제모탁국어은편용")
# What stands beside a game's name in a request and is nobody: when, which, how, what kind, the parts of a game, the words of the request.
# A word that begins like this, whatever follows ("이번주", "재밌는", "보여줘"):
_STEMS = (r"오늘|어제|그제|그저께|내일|모레|이번|지난|저번|다음|요즘|요새|최근|방금|아까|지금|예전|옛날|원래|평소|맨날|매일|주말|평일|아침|점심|저녁|새벽|주간|월간|연간|일일|하루|"
          r"이거|그거|저거|이것|그것|저것|이런|그런|저런|어떤|무슨|아무|누구|누가|어디|언제|어떻|어떰|어때|얼마|모든|모두|전부|전체|다들|각자|서로|다른|"
          r"우리|너희|니들|저희|자기|본인|상대|글로벌|북미|일본|중국|유럽|해외|국내|"
          r"새로|신작|신캐|신챔|신스킨|인기|추천|할인|세일|무료|유료|공짜|재밌|재미|좋은|좋아|괜찮|나쁜|비싼|가장|제일|최저|평균|바뀐|바꾼|"
          r"패치|이벤트|쿠폰|점검|업뎃|업데이트|소식|뉴스|영상|방송|대회|시즌|순위|랭킹|티어|스킨|챔피언|챔프|캐릭|실험체|요원|영웅|무기|장비|아이템|보스|레이드|빌드|"
          r"공략|조합|상점|가격|메타|정글|미드|원딜|서폿|서포터|탱커|딜러|힐러|솔로|듀오|파티|게임|전적|기록|계정|닉네임|아이디|프로필|부계|본계|부캐|본캐|서브|메인|모바일|피씨|"
          r"랭크|랭겜|솔랭|자랭|일반|노말|칼바람|아레나|경쟁|빠대|빠른|신속|스파이크|데스매치|유니온|무릉|헥사|전투력|스타포스|레벨|직업|스킬|설정|민감도|감도|조준점|하이퍼|"
          r"이터널|이터리|메이플|발로|옵치|오버워치|배틀|스팀|워프|와프|라이엇|서버|"
          r"그리고|그럼|그러|근데|그런데|혹시|일단|제발|빨리|얼른|다시|한번|그냥|진짜|아니|아직|계속|자꾸|설마|역시|제대로|자세|간단|"
          r"보여|알려|조회|검색|확인|찾아|띄워|뽑아|까봐|봐봐|봐줘|해줘|해봐|가능|방법|어케|왜|뭐")
# These begin names too ("이제훈", "공지영"): nobody alone, before a particle or the like, and as the start of a longer word.
_NAMELIKE = r"이제|이미|정보|신상|신규|신화|공지|최신|최고|최대|유명|현재|한국"
_AFTER_NAMELIKE = rf"(?:[은는이가을를도의만로판치점템캐형적인한지러론랑자창좀]\S*|\S(?!{HANGING}$)\S+)?"
# Too short to say anything about what follows ("야" but not "야옹이"): only alone or before a particle.
_SHORT = r"야|아|또|좀|더|롤|닉|이리|이터|팀|길드|클랜|걔|쟤|얘|애들|(?:내|제|나|저|니|네|너)(?:들)?"
_NOBODY = re.compile(
    rf"(?:{_STEMS})\S*|(?:{_NAMELIKE}){_AFTER_NAMELIKE}|(?:{_SHORT})(?:이랑|랑|하고|이|가|은|는|도|을|를|의|네|꺼|거)?"
    r"|(?:그|저|이|내|제|니|네|우리)?(?:친구|사람|형님?|누나|누님|언니|오빠|동생|아저씨|아줌마|선배|쌤|선생님|놈|새끼)(?:들)?(?:이|가|은|는|도|을|를|의|네|꺼|거)?"
    r"|\S*(?:사람|친구|아무개)\S*")
# an ending no name has: "잘하는", "재밌던", "이걸로"
_NO_NAME_END = re.compile(r"(?:하는|되는|있는|없는|같은|[좋많높낮작짧넓싫]은|던|으로|에서|까지|부터|라고|해서|하고|처럼|하게|했|음|함|됨|냐|까|요|죠|(?<!바)다)$")
_TITLED = re.compile(rf"(\S{{2,8}}?)이?\s*{_TITLE}(?:이|의|네)?{_OWN}?{_PARTICLE}?")          # "길동씨", "길동이 형꺼"
_NAME = re.compile(r"[가-힣A-Za-z0-9_]{2,16}")


# The one who is speaking, as they may put it: what is theirs ("내", "내꺼", "내 거", "제 꺼"), them along with somebody ("나랑", "내꺼랑") and
# just them ("나", "나도", "난", "내가"). Not "저거" (that one) or "나와" (come out).
SELF_OWN = (r"(?:(?:(?:내|나의|저의|본인|나)\s?(?:꺼|거|것|껀|껄)|(?:내|나의|저의|본인)\s?(?:건|걸)|(?:제|저)\s?(?:꺼|껀|껄)|제\s?것|제\s(?:거|건|걸))"
            r"(?:으로|로|이|은|는|을|를|도|만|부터)?|내|제|나의|저의)")
SELF_WITH = rf"(?:{SELF_OWN}|나|저|본인)(?:이랑|랑|하고)"
SELF_BARE = r"(?:(?:나|저|본인)(?:는|은|도|만|부터)?|난|내가|제가)"
SELF_TO = r"(?:(?:나|저|본인)(?:한테|에게)(?:도|만)?|내게|제게)"          # "나한테 가람이 롤 보여줘": to whom, not whose
_SELF_SAID = [(re.compile(rf"(?<!\S){said}(?=[\s,.!~?;]|$)"), plain) for said, plain in ((SELF_WITH, "나랑"), (SELF_OWN, "내"), (SELF_BARE, "나"))]


def plain_self(text: str) -> str:
    """The one who is speaking said in one way only: "내" (theirs), "나랑" (with somebody) or "나"."""
    for said, plain in _SELF_SAID:
        text = said.sub(plain, text)
    return text


def forms(word: str) -> list[str]:
    """The word as it was said, then every shorter one it may be with what hangs behind a name taken off, the longest first."""
    return [word, *(word[:i] for i in range(len(word) - 1, 1, -1) if _TAIL.fullmatch(word[i:]))]


def find(word: str, known) -> str | None:
    """The entry of `known` that this word names ("가람이형꺼" -> "가람"), if any. Latin names are known in small letters too."""
    said = forms(word)
    return next((f for f in said if f in known), None) or next((f.casefold() for f in said if f.casefold() in known), None)


def join_titles(text: str, known) -> str:
    """"가람 씨 롤 닉은 …" -> "가람씨 롤 닉은 …", "가람이 것도" -> "가람이것도": what is written apart from a friend's name belongs to the name."""
    return _APART.sub(lambda m: m.group(1) + m.group(2) if find(m.group(1), known) else m.group(0), text)


def is_title(word: str) -> bool:
    """Only a title ("형", "씨꺼"): it belongs to the name in front of it."""
    return bool(re.fullmatch(rf"{_TITLE}(?:이|의|네)?{_OWN}?{_PARTICLE}?", word))


def has_title(word: str) -> bool:
    """"길동씨", "길동이 형꺼": only a person is called that."""
    return bool(_TITLED.fullmatch(word))


def sayable(name: str) -> bool:
    """Can this stand for a person in a message? Not a day, a game or another ordinary word: every talk about that would be about them."""
    return bool(_NAME.fullmatch(name)) and not name.isdigit() and not _NOBODY.fullmatch(name)


def newcomer(word: str, known, strict: bool = True, called_only: bool = False) -> str | None:
    """The name in this word if it reads as somebody's and nobody known is called that. strict: only what can hardly be anything but a
    person (a surname and two syllables, a title behind it, or the 이 of "길동이"); else any short word that is no ordinary one.
    called_only: a title or that 이 has to be there, which no nickname in a game has behind it."""
    word = word.strip(" .,!?~'\"“”‘’")
    if not re.fullmatch(r"[가-힣A-Za-z0-9_]+(?:\s+[가-힣]+)?", word) or find(word, known) or _NOBODY.fullmatch(word):
        return None
    titled = _TITLED.fullmatch(word)
    if titled:
        return titled.group(1) if sayable(titled.group(1)) else None
    called = re.fullmatch(rf"([가-힣]{{2}})이(?:네)?{_OWN}?{_PARTICLE}?", word)
    if called and (ord(called.group(1)[-1]) - 0xAC00) % 28:                  # 이 follows a name that ends in a consonant
        return called.group(1) if sayable(called.group(1)) else None
    if called_only:
        return None
    full = re.fullmatch(rf"([가-힣]{{3}})(?:이?{_OWN}?{_PARTICLE}?)", word)
    if full and full.group(1)[0] in SURNAMES and not _NO_NAME_END.search(word):
        return full.group(1)
    if strict or _NO_NAME_END.search(word):
        return None
    bare = re.sub(rf"(?:의|{_OWN})$", "", word)
    return bare if re.fullmatch(r"[가-힣]{2,4}|[A-Za-z0-9_]{2,16}", bare) and sayable(bare) else None


def guest_id(name: str) -> int:
    """The number a person goes by who is known by name only: always the same for the same name, and below zero, so it is no Discord id."""
    return -1 - int.from_bytes(hashlib.blake2b(re.sub(r"\s+", "", name).casefold().encode(), digest_size=6).digest(), "big")
