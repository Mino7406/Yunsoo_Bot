"""Who plays under which game account. A friend says "내 배틀태그 Foo#1234" (or "종률이 메이플 닉은 바보"), the bot ties the
account to that friend's Discord ID and real name, and from then on "종률이 메이플 보여줘" shows it: the account, a link to the
profile, and the live numbers where a keyless source exists (MapleStory's official ranking)."""
import html
import json
import re
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from bot.er.intent import _GAME_RE as _ER_RE
from bot.games.common import Cache, http_text
from bot.names import find as find_name, is_title

WARFRAME_KEYS = ("warframe", "warframe_pc", "warframe_mobile")  # no platform said / PC / mobile: separate accounts since cross-save ended

# game key -> (words that name its account, label)
_TERMS: tuple[tuple[str, str, str], ...] = (
    ("overwatch", r"배틀\s?태그|배넷|배틀넷|(?:옵치|오버워치)\s?(?:닉네임|닉|계정|아이디|이름|네임|id)", "옵치"),
    ("steam", r"스팀\s?(?:닉네임|닉|계정|아이디|이름|네임|id|프로필|주소|링크)", "스팀"),
    ("riot", r"라이엇\s?(?:계정|아이디|닉네임|닉|id)|라이엇id", "라이엇"),
    ("lol", r"롤\s?(?:닉네임|닉|계정|아이디|이름|네임|id)|소환사\s?(?:명|이름|닉)|리그\s?오브\s?레전드\s?(?:닉네임|닉|계정|아이디|이름|네임|id)", "롤"),
    ("valorant", r"발로(?:란트)?\s?(?:닉네임|닉|계정|아이디|이름|네임|id)", "발로란트"),
    ("maple", r"메이플(?:스토리)?\s?(?:닉네임|닉|계정|아이디|이름|네임|본캐|부캐|캐릭터|캐릭)|메이플\s?(?=[가-힣A-Za-z0-9_]{2,12}\s?(?:이야|임|이다|야|이에요)\b)", "메이플"),
    ("warframe_mobile", r"(?:모바일\s?(?:워프레임|워프|와프)|(?:워프레임|워프|와프)\s?모바일)\s?(?:닉네임|닉|계정|아이디|이름|네임|id)", "워프 모바일"),
    ("warframe_pc", r"(?:(?:[Pp][Cc]|피씨)\s?(?:워프레임|워프|와프)|(?:워프레임|워프|와프)\s?(?:[Pp][Cc]|피씨))\s?(?:닉네임|닉|계정|아이디|이름|네임|id)", "워프 PC"),
    ("warframe", r"(?:워프레임|워프|와프)\s?(?:닉네임|닉|계정|아이디|이름|네임|id)", "워프레임"),
)
_GAME_WORDS = {"overwatch": r"옵치|오버워치|배틀\s?태그|배넷", "lol": r"롤(?![가-힣])|리그\s?오브(?:\s?레전드)?|소환사", "valorant": r"발로(?:란트)?(?![가-힣])",
               "riot": r"라이엇", "maple": r"메이플", "steam": r"스팀|[Ss]team",
               "warframe_mobile": r"모바일\s?(?:워프레임|워프|와프)|(?:워프레임|워프|와프)\s?모바일",
               "warframe_pc": r"(?:[Pp][Cc]|피씨)\s?(?:워프레임|워프|와프)|(?:워프레임|워프|와프)\s?(?:[Pp][Cc]|피씨)",
               "warframe": r"워프레임|워프(?![가-힣])|와프(?![가-힣])"}
LABELS = {k: lab for k, _, lab in _TERMS}
_SELF = r"(?:내(?:꺼|거|것|껀|건|껄|걸)?|제(?:꺼|것|껀|껄)?|나|저|저의|나의|본인(?:꺼|거|것)?|내가\s?쓰는|제가\s?쓰는)"
_SELF_NAMED = re.compile(rf"(?:^|\s){_SELF}(?:이랑|랑|하고|도)?(?![가-힣])")   # "내꺼랑 가람이꺼 롤 전적 보여줘": the one speaking is one of them
_ID_CHARS = r"[A-Za-z0-9가-힣_#.\-]{2,30}"
_TAG = r"(?:[A-Za-z0-9]{2,6}|[가-힣]{2,5})"
_RIOT_ID = rf"[A-Za-z0-9가-힣_.\-][A-Za-z0-9가-힣_.\- ]{{0,22}}#{_TAG}"  # Riot IDs may hold spaces: "Hide on bush#KR1"
_ID_ANY = rf"(?:{_RIOT_ID}|{_ID_CHARS})"
_TAG_WORD = r"(?:해시|배틀)?\s?태그"
_NOT_IDS = {"뭐", "뭐임", "뭐였지", "뭐야", "뭔데", "뭐냐", "알려줘", "보여줘", "어때", "이거", "이건", "그거", "저거", "몰라", "없음", "비밀", "없어", "있음",
            "어떻게", "어떤", "무슨", "뭘", "누구", "누가", "왜", "언제", "어디서", "어느",
            "링크", "주소", "프로필", "링크야", "주소야", "프로필링크", "아이디", "계정", "닉", "닉네임"}   # the word for an account is no account name   # question words: "메이플 닉네임이 어떻게 ○○임" asks, it does not teach
_BARE_CHAT = {"잠시만", "잠깐", "잠만", "기다려", "기다려봐", "아니", "아니야", "응", "네", "넵", "ㅇㅋ", "ㅇㅇ", "ㄴㄴ", "노노", "그래", "맞아", "맞음", "고마워", "감사", "진정", "멈춰", "그만", "안함", "안해", "아예", "굿", "ㄳ", "근데", "그럼", "일단", "글쎄", "모름", "몰라요", "왜요", "뭐요", "없어요", "비밀임"}
_BARE_ENDING = re.compile(r"(?:음|함|임|다|요|지|네|냐|까|해|줘|어|야|죠|니|나|군|듯|걸|데|서|면|고)$")
_NICK_STOP = {"내", "니", "네", "너", "너의", "나", "제", "저", "윤수", "윤수봇", "엄윤수", "진짜", "본체", "요즘", "최근", "오늘", "혹시", "그럼", "일단", "이거", "그거", "다른", "내가", "니가", "네가",
              "캐릭터", "캐릭", "본캐", "부캐", "이미지", "전적", "정보", "레벨", "전투력", "스펙", "랭킹", "랭크", "프로필", "이름", "닉네임", "거기", "여기", "걔", "그분", "누구", "뭐"}
_SHOW = re.compile(r"보여|알려|뭐[였야임냐지]|뭔데|링크|어디|출력|공유|궁금|찾아|검색|확인|가르쳐|줘|좀|해봐|봐봐|조회|뽑아|띄워|보자")
_WHAT = re.compile(r"계정|닉|아이디|이름|네임|배틀\s?태그|전적|정보|프로필|캐릭|랭크|티어|레벨|id|전투력|유니온|무릉|능력치|스탯|스펙|장비|헥사|스타포스|어빌리티|플레이\s?타임|플탐|라이브러리|보유\s?게임|게임\s?시간|플레이\s?시간")
_ROSTER_NOISE = {"이", "가", "은", "는", "의", "도", "만", "랑", "이랑", "한테", "네", "내", "제"}


# talk about something that already happened or about the bot's doing, not a request: "조회할 때 링크로 입력했다는 게 실화야?"
_TALK_ABOUT = re.compile(r"(?:조회|확인|검색|입력|저장|외웠)\s?(?:할\s?때|했[다는던어음냐]|하다가|한\s?거|했다는)|했다는|실화|방금\s.{0,20}(?:했|됐|입력|조회)")


_WANTS_RECORD = re.compile(r"보여|전적|검색|조회")


def game_in(text: str) -> str | None:
    for key, rx in _GAME_WORDS.items():
        if re.search(rx, text):
            return key
    return None


@dataclass(frozen=True)
class Teaching:
    person_id: int | None   # who the account belongs to (None = a name that is not in the roster)
    person_name: str
    game: str
    account: str


@dataclass(frozen=True)
class Query:
    people: list[tuple[int, str]]   # (discord id, real name)
    game: str | None
    nick: str | None = None         # "오교곳 메이플 전적": a public MapleStory name said outright, looked up without saving


# what a request is made of, never an account: "내 메이플 캐릭터 조회해줘" (조회해줘), "내 메이플 캐릭터 정보 알려줘" (정보)
_REQUEST_WORD = re.compile(r"^(?:조회|검색|확인|보여|알려|찾아|출력|뽑아|띄워|가르쳐|궁금)\S{0,4}$|(?:해줘|해봐|봐줘|봐봐|해주세요|해줄래)$")
_STAT_WORD = re.compile(r"(?:전적|정보|캐릭터?|프로필|랭킹|랭크|레벨|스펙|능력치|스탯|장비|템|아이템|세트|심볼|인기도|전투력|유니온|무릉(?:도장)?|헥사|스타포스|어빌리티|"
                        r"본캐|부캐|닉네임|닉|계정|아이디|이름|네임|링크|주소)(?:이|가|은|는|을|를|좀)?")


def _is_request_word(acc: str) -> bool:
    return bool(_REQUEST_WORD.search(acc) or _STAT_WORD.fullmatch(acc))


def _clean_account(raw: str) -> str | None:
    strip = " .,~!?'\"“”‘’()[]"
    acc = raw.strip(strip)
    latin = re.fullmatch(r"([A-Za-z0-9_#.\-]{2,})(이에요|이야|이다|예요|인데|이고|이며|임|야|이)", acc)
    if latin:  # "Tenno7이야" / "Tenno7야": a Latin name with a Korean ending glued on, the whole ending goes
        acc = latin.group(1)
    elif not re.search(r"[A-Za-z0-9#]$", acc):  # "바보멍청이야" = 바보멍청이 + 야 (the reply shows what was saved, so it can be corrected)
        for ending in ("이에요", "예요", "이다", "인데", "이고", "이며", "임", "야"):
            if acc.endswith(ending) and len(acc) - len(ending) >= 2:
                acc = acc[:-len(ending)]
                break
    acc = re.sub(r"\s*#\s*", "#", acc.strip(strip))                                        # "Foo #KR2" is Foo#KR2
    if re.match(rf"(?:{_TAG_WORD})?#|{_TAG_WORD}$", acc):
        return None                                                                      # a tag without a name in front, see retagged()
    if len(acc) < 2 or acc in _NOT_IDS or acc in ("이", "그", "저") or _is_request_word(acc):
        return None
    return acc


_ANSWER = re.compile(
    r"^(?:내\s*)?(?:(?:모바일|[Pp][Cc]|피씨)\s*)?(?:(?:워프레임|워프|와프|롤|메이플스토리|메이플|발로란트|발로|옵치|오버워치|배틀\s?태그|라이엇)\s*)?"
    r"(?:모바일|[Pp][Cc]|피씨)?\s*(?P<word>닉네임|닉|아이디|계정|id)?\s*(?:은|는|이|가|:|=)?\s*(?P<id>[A-Za-z0-9가-힣_#.\-]{2,30})\s*(?:이에요|예요|이야|이다|임|야)?\s*[.~!?ㅋㅎ]*$", re.I)


def platform_key(game: str, text: str) -> str:
    """"모바일 닉은 Foo" / "pc 닉 Foo" while a Warframe nick is being asked: which of the separate Warframe accounts it is."""
    if game == "warframe":
        if re.search(r"모바일", text):
            return "warframe_mobile"
        if re.search(r"(?<![A-Za-z])[Pp][Cc](?![A-Za-z])|피씨", text):
            return "warframe_pc"
    return game


def parse_pending_answer(text: str, bare_ok: bool = False) -> str | None:
    """The nickname in the reply to "워프레임 닉 뭐임": just the name ("Tenno7"), or a sentence around it ("닉네임은 Tenno7 야",
    "내 워프레임 닉은 불꽃머리임"). A bare Korean word ("잠시만", "알겠음") is chat, not a name: Korean-only names need the wording,
    unless the bot just asked (bare_ok) and the reply is one short word that does not read as chat ("오교곳")."""
    m = _ANSWER.match(text.strip())
    if not m:
        return None
    if bare_ok and not m.group("word"):
        word = m.group("id")
        if (re.fullmatch(r"[가-힣]{2,12}", word) and word == text.strip().strip(".~!?ㅋㅎ ") and word not in _BARE_CHAT
                and word not in _NOT_IDS and not _BARE_ENDING.search(word)):
            return word
    acc = _clean_account(m.group("id"))
    if acc is None:
        return None
    if not m.group("word") and not re.search(r"[A-Za-z0-9#]", acc) and not re.search(r"(?:내|닉|계정|아이디)", text):
        return None
    return acc


_STARTS = re.compile(r"^(?:아+|어+|음+|응|넵?|예|그거|그건|이거|이건|걔는?|얘는?|쟤는?|근데|ㅇㅇ+|ㅇㅋ|ㅋ+)[\s,~.!]+")
_ACCOUNT_IS = re.compile(r"^.*?(?:닉네임|닉|아이디|계정|이름|배틀\s?태그|배넷|본캐|캐릭터|캐릭)\s*(?:은|는|이|가|:|=)?\s+(?=\S)")
_GAME_FIRST = re.compile(r"^(?:롤|발로(?:란트)?|옵치|오버워치|메이플(?:스토리)?|스팀|워프(?:레임)?|와프|라이엇)\s*(?:은|는|:|=)?\s+")
_ENDS = re.compile(r"\s*(?:이에요|예요|입니다|이야|이다|임|야|요)?[\s.~!?ㅋㅎㅇ]*$")
WAITING = re.compile(r"잠시만|잠깐|잠만|기다려\S*|ㄱㄷ|찾아\s?볼게|물어\s?볼게|확인해\s?볼게")                       # the answer is still to come
_NO_IDEA = re.compile(r"몰라|모름|모르|없[어음는다]|안\s?[함해하했]|됐어|됐음|나중에|비밀")


def read_answer(game: str, text: str, bare_ok: bool = False) -> list[str]:
    """What the words after "롤 닉 뭐임" may name, the likeliest first ([] = no account in there). Riot IDs and Steam nicknames may hold
    spaces, so talk around the name is cut off first and the last word alone comes second."""
    said = " ".join(text.split())
    if game == "steam":
        link = _STEAM_URL.search(said) or re.search(r"(?<!\d)(\d{17})(?!\d)", said)
        if link:
            return [link.group(1)]
    inner = said
    while _STARTS.match(inner):
        inner = _STARTS.sub("", inner)
    worded = bool(_ACCOUNT_IS.match(inner))
    while _ACCOUNT_IS.match(inner):                                      # "캐릭터 이름은 ○○"
        inner = _ACCOUNT_IS.sub("", inner)
    inner = _GAME_FIRST.sub("", inner)
    if "#" in inner:
        name, _, rest = inner.partition("#")
        tag = re.match(r"[A-Za-z0-9]{2,6}|[가-힣]{2,7}", rest.strip())
        name = name.strip(" \"'“”‘’([")
        if not name or not tag or len(name) > 24:
            return []
        tags = [tag.group(0)]
        if re.search(r"[가-힣]", tags[0]):                               # "#우승임": the tag may be 우승
            tags = [t for t in (re.sub(r"(?:이에요|예요|입니다|이야|이다|임|야)$", "", tags[0]), tags[0]) if 2 <= len(t) <= 5]
        return list(dict.fromkeys(f"{n}#{t}" for n in (name, name.split()[-1]) for t in tags))
    if _NO_IDEA.search(said):
        return []
    whole = _ENDS.sub("", inner).strip(" \"'“”‘’")
    if game == "steam" and (bare_ok or worded) and len(whole.split()) in (2, 3) and len(whole) <= 32:
        return [whole]                                                   # "바다 문어": good only if the friends lists have it
    one = parse_pending_answer(said, bare_ok=bare_ok)
    if one is None and worded and len(whole.split()) == 1:               # "캐릭터 이름은 불꽃머리야"
        one = _clean_account(whole)
    if one is None and bare_ok and re.fullmatch(r"[가-힣]{3,12}", whole) and whole not in _BARE_CHAT and not _BARE_ENDING.search(whole):
        one = _clean_account(whole)                                      # "불꽃머리야"
    return [one] if one else []


def _word_ends(text: str, end: int) -> bool:
    """Is the word that ends at `end` really finished there (a space, a symbol, a Latin name or just a particle after it)?"""
    nxt = text[end:end + 2]
    if not nxt or not ("가" <= nxt[0] <= "힣"):
        return True
    return nxt[0] in "은는이가" and (len(nxt) == 1 or not ("가" <= nxt[1] <= "힣"))


def _has_batchim(ch: str) -> bool:
    """Does this Hangul syllable end in a consonant? (It decides between "~이야" and "~야".)"""
    return "가" <= ch <= "힣" and (ord(ch) - 0xAC00) % 28 != 0


def _game_for(term_key: str, account: str) -> str:
    """"배틀태그"/"라이엇 아이디": the account's shape tells more ("Foo#1234" is a battletag, "Foo#KR1" a Riot ID)."""
    if term_key == "overwatch" and "#" in account and not re.search(r"#\d{3,6}$", account):
        return "riot"
    return term_key


def _find_person(who: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str]) -> tuple[int | None, str] | None:
    who = who.strip()
    if re.fullmatch(_SELF, who):
        return speaker
    name = find_name(who, roster)
    return (roster[name], names.get(roster[name], name)) if name else None


_CONNECTORS = {"이고", "그리고", "고", "이랑", "랑", "하고", "인데", "이며", "며", "또", "또는", "근데", "그리고는", "이구", "구"}


def _named_accounts(text: str) -> list[tuple[int, str | None, str, str]]:
    """Every "<owner> <game> 닉은 <account>" in the text as (position, owner as written, game, account), in the order of the game terms.
    An owner that is only a connecting word ("…이고 옵치 닉은 B#123") is the one the sentence began with (None)."""
    out = []
    for key, terms, _ in _TERMS:
        for m in re.finditer(rf"(?:(?P<who>\S+?)\s*)?(?P<term>{terms})\s*(?:은|는|이|가|:|=|-|→)?\s*(?P<id>{_ID_ANY})", text):
            if not _word_ends(text, m.end("term")):
                continue  # "닉네임은 ○○": the pattern fell back to the shorter word 닉 and took "네임은" for the name
            acc = _clean_account(m.group("id"))
            if acc and not re.search(r"뭐|어디|알려|보여", m.group("id")):
                who = None if m.group("who") in _CONNECTORS else m.group("who")
                before = re.search(r"(\S+)\s+$", text[:m.start("who")]) if who and is_title(who) else None
                out.append((m.start("term"), f"{before.group(1)} {who}" if before else who, _game_for(key, acc), acc))
    return out


def owners_in(text: str) -> list[str]:
    """Whose accounts a message tells, as written: "홍길동 롤 닉은 Foo#KR1" -> 홍길동."""
    return [] if _ER_RE.search(text) else [who for _, who, _, _ in _named_accounts(text) if who]


def _term_matches(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str]) -> list[tuple[int, Teaching]]:
    """What a message tells to remember, as (position, account); the speaker's own when no owner is named."""
    owned = [(at, _find_person(who, speaker, roster, names) if who else speaker, game, acc) for at, who, game, acc in _named_accounts(text)]
    return [(at, Teaching(who[0], who[1], game, acc)) for at, who, game, acc in owned if who]


_STEAM_URL = re.compile(r"https?://steamcommunity\.com/(?:id|profiles)/([^/\s?#]+)\S*", re.I)
_STEAM_INFO = r"(?:플레이\s?타임|플탐|게임|시간|라이브러리|프로필|전적|정보|기록)"


def _steam_ref_in(text: str) -> str | None:
    """A Steam profile named in the request itself: "https://steamcommunity.com/id/gaben 플레이타임 보여줘", "스팀 gaben 게임 알려줘"."""
    m = _STEAM_URL.search(text)
    if m and _ASKS_TO_SHOW.search(_STEAM_URL.sub(" ", text)):
        return m.group(1)
    m = re.search(rf"(?:스팀|[Ss]team)\s*(?:아이디\s*|id\s*)?(?P<n>[A-Za-z0-9_\-]{{2,32}})\s*(?:의\s*)?(?:{_STEAM_INFO}\s*)+(?P<rest>.*)", text)
    if m and _ASKS_TO_SHOW.search(m.group("rest")) and m.group("n").lower() not in ("id", "api"):
        return m.group("n")
    return None


_NAME_APART = re.compile(rf"(?:^|\s)(?P<who>\S+?)?\s*(?P<term>닉네임|닉|캐릭터|캐릭|본캐|부캐)\s*(?:은|는|이|가|:|=)\s*(?P<id>{_ID_CHARS})")


def _name_apart(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], game: str | None) -> Teaching | None:
    """The game is said in one place and the name in another: "내 메이플 캐릭터 조회해줘 닉네임은 반마겸상안함 이야", or (the chat just
    being about that game) "내 캐릭터는 반마겸상안함이야". Only the speaker's own or a friend's by name."""
    if game is None:
        return None
    for m in _NAME_APART.finditer(text):
        raw = m.group("who")
        if raw and (raw in _CONNECTORS or raw in _BARE_CHAT or _REQUEST_WORD.search(raw)):
            raw = None   # "조회해줘 닉네임은 ○○": the word before it is the end of the request, not an owner
        who = _find_person(raw, speaker, roster, names) if raw else speaker
        raw_id = m.group("id")
        if raw_id.endswith("이야") and len(raw_id) >= 5 and _has_batchim(raw_id[-3]):
            raw_id = raw_id[:-2]   # "반마겸상안함이야": after a final consonant it is 이야, not a name that ends in 이
        acc = _clean_account(raw_id)
        if who and acc and not re.search(r"뭐|어디|알려|보여", m.group("id")):
            return Teaching(who[0], who[1], game, acc)
    return None


def detect_teachings(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], chat_game: str | None = None) -> list[Teaching]:
    """Everything a message teaches ("내 롤 닉은 A#KR1 이고 옵치는 B#1234"): each account once, in the order said. Falls back to the
    single-account forms (id first, "로 함") when the plain wording found none."""
    link = _STEAM_URL.search(text)
    if link and re.search(rf"{_SELF}\s*(?:스팀|[Ss]team)", text) and re.search(r"링크|주소|프로필|아이디|계정|id", text, re.I):
        return [Teaching(speaker[0], speaker[1], "steam", link.group(1))]   # "이게 내 스팀 프로필 링크야: <link>": the id in the link is the account
    if link and _ASKS_TO_SHOW.search(_STEAM_URL.sub(" ", text)):
        return []   # a link handed over to look at ("희건이 스팀 링크 … 보여줘"), not an account to remember
    text = _STEAM_URL.sub(lambda m: m.group(1), text)   # "스팀 주소는 https://steamcommunity.com/id/gaben" = the id
    if _ER_RE.search(text):
        return []
    seen, result = set(), []
    for _, t in sorted(_term_matches(text, speaker, roster, names), key=lambda x: x[0]):
        if (t.person_id, t.game, t.account) not in seen:
            seen.add((t.person_id, t.game, t.account))
            result.append(t)
    if result:
        return result
    one = detect_teaching(text, speaker, roster, names) or _name_apart(text, speaker, roster, names, game_in(text) or chat_game)
    return [one] if one else []


def detect_teaching(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str]) -> Teaching | None:
    """"내 배틀태그는 Foo#1234", "종률이 메이플 닉 바보임", "Foo#1234 이거 내 배틀태그야" -> what to remember. Strict: the
    account word, an id-shaped token, and a person it clearly belongs to."""
    if _ER_RE.search(text):
        return None  # Eternal Return nicknames have their own flow
    found = _term_matches(text, speaker, roster, names)
    if found:
        return found[0][1]
    # "Foo#1234 이거 내 배틀태그야" (the id first)
    m = re.search(rf"(?P<id>{_ID_ANY})\s*(?P<mk>이거|이건|이게)?\s*(?:바로\s*)?(?P<who>\S+?)\s*(?P<term>{'|'.join(t for _, t, _ in _TERMS)})", text)
    if m and ("#" in m.group("id") or m.group("mk")) and m.group("id") not in _NOT_IDS:
        who = _find_person(m.group("who"), speaker, roster, names)
        key = next((k for k, t, _ in _TERMS if re.fullmatch(t, m.group("term"))), None) or game_in(m.group("term"))
        if who and key:
            return Teaching(who[0], who[1], _game_for(key, m.group("id")), m.group("id"))
    games = r"발로(?:란트)?|롤|옵치|오버워치|메이플(?:스토리)?|워프(?:레임)?|와프|리그\s?오브(?:\s?레전드)?|배틀\s?태그|라이엇"  # a particle may follow ("발로는")
    m = re.search(rf"(?:(?P<who>\S+?)\s+)?(?P<game>{games})\s*(?:은|는|이|가)?\s*(?P<id>{_ID_ANY})\s*(?:으로|로)\s*(?:하고\s?있|함|해|쓰고\s?있|쓰|씀|플레이|뛰)", text)
    if m:  # "나 발로 Foo#KR1로 함": the account is named by the game word and "로 함"
        who = _find_person(m.group("who"), speaker, roster, names) if m.group("who") else speaker
        key = game_in(m.group("game"))
        acc = _clean_account(m.group("id"))
        if who and key and acc:
            return Teaching(who[0], who[1], _game_for(key, acc), acc)
    return None


# -------------------------------------------------------------------------------------------------------- a tag by itself
_FIX = r"수정|변경|고쳐|고치|고쳤|바꿔|바꾸|바꿈|바꿨|바뀜|바뀌|붙여|붙이|추가"
_ACCOUNT_WORD = rf"닉네임|닉|계정|아이디|이름|네임|id|{_TAG_WORD}"
_LONE_TAG = re.compile(rf"(?:(?<![\w<#&@])#\s?(?P<any>[A-Za-z0-9]{{3,6}}(?![A-Za-z0-9])|[가-힣]{{2,8}})|{_TAG_WORD}\s*(?:은|는|이|가|을|를|:|=)?\s*(?P<latin>[A-Za-z0-9]{{3,6}})(?![A-Za-z0-9]))")
_TAG_ENDING = r"이라니까|라니까|이라고|라고|이에요|예요|입니다|이야|이다|인데|이고|임|야|으로|로|를|을"
_OLD_TAG = re.compile(r"#?\s?[A-Za-z0-9]{3,6}\s*(?:이|가)?\s*(?:아니고|아니라|말고)\s*")             # "#KR1 말고 #KR2"
_TAG_TALK = re.compile(rf"(?:{_SELF}|{_ACCOUNT_WORD}|롤|리그\s?오브\s?레전드|라이엇|발로란트|발로|옵치|오버워치|배넷|{_FIX}|뒤|끝)+"
                       r"(?:은|는|이|가|을|를|의|에|도|만|줘|주셈|음|어|:|=)?|이거|그거|이걸로|그걸로|그냥|다시|이제|지금|좀|아니|근데|그럼|야|아|혹시|진짜", re.I)
_TAGGED = {"lol": ("lol", "riot"), "valorant": ("valorant", "riot"), "riot": ("riot", "lol", "valorant"), "overwatch": ("overwatch",)}   # where the nickname may be on file


def retagged(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], on_file, chat_game: str | None = None) -> Teaching | None:
    """"내 롤 태그는 #KR2임", "롤 아이디 해시태그 #KR2 야 수정해줘": only the tag is said, and it goes behind the nickname on file
    (`on_file(pid)`: game -> account). chat_game: the game it is about when the message names none. The account is only the tag ("#KR2")
    while there is no nickname to put it behind. None: no tag is told, or a whole account is."""
    text = _OLD_TAG.sub(" ", text)
    found = list(_LONE_TAG.finditer(text))
    if len(found) != 1 or _ER_RE.search(text):
        return None
    m = found[0]
    before, rest, tag = text[:m.start()], text[m.end():], m.group("any") or m.group("latin")
    if re.match(r"[가-힣]", tag):                                                         # "#우승임": the ending is no part of it
        bare = re.sub(rf"(?:{_TAG_ENDING})$", "", tag)
        rest, tag = tag[len(bare):] + rest, bare
    if not 2 <= len(tag) <= 6 or re.search(r"[?？]|맞음|맞나|맞아|아님|아니|아냐|뭐|누구|왜|어떻게|어떡|언제|얼마", rest):
        return None
    ending, tail = re.match(rf"\s?({_TAG_ENDING})?(?![가-힣])(.*)$|()(.*)$", rest, re.S).group(1, 2)
    fix, tail = re.search(_FIX, text), (tail if tail is not None else rest).strip(" .,!~ㅋㅎㅠㅜ")
    if tail and not fix and not (ending and _WANTS_RECORD.search(tail)):
        return None                                                                      # "롤 #KR2 애들 개못함"
    spaced = re.sub(rf"(롤|발로)(?={_ACCOUNT_WORD})", r"\1 ", re.sub(_TAG_WORD, "태그", text))
    named = game_in(spaced) or ("overwatch" if re.search(r"배틀\s?태그", text) else None)
    game = named or chat_game
    if game not in _TAGGED or game == "overwatch" and not re.fullmatch(r"\d{3,6}", tag):
        return None
    if named and not (fix or re.search(_ACCOUNT_WORD, text) or ending and _SELF_NAMED.search(text)):
        return None
    people = _people_in(text, speaker, roster, names) or [speaker]
    who = speaker if speaker in people else people[0]
    accounts = on_file(who[0])
    key = next((k for k in _TAGGED[game] if k in accounts), None)
    name = accounts[key].partition("#")[0].strip() if key else ""
    said = "".join(w for w in before.split() if not _TAG_TALK.fullmatch(w) and not find_name(w, roster))
    if said and said.casefold() != re.sub(r"\s", "", name).casefold():
        return None                                                                      # "별토끼 #KR9": somebody's whole account
    if not name and not named:
        return None
    return Teaching(who[0], who[1], key or game, f"{name}#{tag}")


# A request names what to show and asks for it: "<name> 메이플 전적 보여줘", "메이플 <name> 장비 해줘", "<name> 전투력 조회해줘".
_ASKS_TO_SHOW = re.compile(r"보여|알려|줘|해봐|봐봐|봐라|조회|검색|찾아|확인\s?(?:해|좀|ㄱ)|출력|뽑아|띄워|궁금|보자|ㄱㄱ")
_NICK = r"[가-힣A-Za-z0-9_]{2,12}"
_MAPLE_ONLY = r"전투력|유니온|무릉(?:도장)?|헥사|HEXA|스타포스|어빌리티|하이퍼\s?스탯"          # words that only mean MapleStory
_MAPLE_STATS = rf"(?:전적|정보|캐릭터?|프로필|랭킹|랭크|레벨|스펙|능력치|스탯|장비|템|아이템|세트|심볼|인기도|{_MAPLE_ONLY})"
_NICK_STOP |= {"새로운", "최신", "이번", "지난", "현재", "이런", "저런", "그런", "좋은", "다음", "모든", "전체", "다시", "한번", "아무", "아무거나", "누군가", "그냥",
               "해줘", "보여줘", "알려줘", "조회해줘", "검색해줘", "해봐", "봐줘"}
_PARTICLE = r"(?:이|가|의|은|는|도|를|을|에|나|랑|이랑|한테)$"


def _maple_nick_in(text: str, roster: dict[str, int]) -> str | None:
    """A MapleStory name that is not a friend, said beside the game word (or beside a maple-only word like 전투력) in a request:
    "오교굣 메이플 전적 보여줘", "메이플 오교굣 장비 해줘", "오교굣 전투력 조회해줘". Talk about maple ("캐릭터의 레벨 조회할 수 있어?") is no request."""
    quoted = re.search(r"메이플(?:스토리)?\s*(?:캐릭터\s*|닉(?:네임)?\s*)?[\"“'‘「](?P<n>[^\"”'’」\s]{2,12})[\"”'’」]", text)
    if quoted and re.search(_MAPLE_STATS, text) and quoted.group("n") not in _NICK_STOP:
        return quoted.group("n")   # a name in quotes right after the game word is a name, whatever the question around it
    game_word = r"메이플(?:스토리)?"
    info = rf"(?:{_MAPLE_STATS}\s*)*"
    for rx in (rf"(?P<n>{_NICK})\s*(?:의\s*)?{game_word}\s*(?:닉(?:네임)?\s*)?{info}(?P<rest>.*)",         # <name> 메이플 [전적] 보여줘
               rf"{game_word}\s*(?:닉(?:네임)?\s*)?(?P<n>{_NICK})\s*(?:의\s*)?{info}(?P<rest>.*)",            # 메이플 <name> [전적] 보여줘
               rf"(?P<n>{_NICK})\s*(?:의\s*)?(?={_MAPLE_ONLY})(?P<info>{_MAPLE_STATS})\s*{info}(?P<rest>.*)"):  # <name> 전투력 보여줘
        for m in re.finditer(rx, text):
            n = m.group("n")
            if not _ASKS_TO_SHOW.search(m.group("rest")) or re.search(r"수\s?있|가능|할까|될까|되나|되냐|돼\?", m.group("rest")):
                continue   # no request after it, or only "can you ..?": chat about maple
            bare = re.sub(_PARTICLE, "", n)
            if (n in _NICK_STOP or bare in _NICK_STOP or n in _CONNECTORS or find_name(n, roster) or n in _NOT_IDS or n in _BARE_CHAT
                    or re.fullmatch(_MAPLE_STATS, bare) or re.fullmatch(r"닉(?:네임)?|메이플(?:스토리)?|캐릭터?", n)):
                continue
            return n
    return None


def detect_query(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], allow_nick: bool = True) -> Query | None:
    """"종률이 메이플 보여줘", "내 롤 계정 뭐였지": whose account(s), and which game (None = every game on file)."""
    if _ER_RE.search(text) or _TALK_ABOUT.search(text):
        return None   # (or only talk about what the bot did: "스팀 조회할 때 링크로 입력했다는 게 실화야?")
    steam = _steam_ref_in(text) if allow_nick else None
    if steam:
        return Query([], "steam", steam)
    nick = _maple_nick_in(text, roster) if allow_nick and re.search(rf"메이플|{_MAPLE_ONLY}", text) else None
    if nick:
        return Query([], "maple", nick)
    if not _SHOW.search(text) or not _WHAT.search(text):
        return None
    game = game_in(text) or ("maple" if re.search(_MAPLE_ONLY, text) else None)
    people = _people_in(text, speaker, roster, names)
    if not people and game is not None:
        people = [speaker]  # no one named: the person asking ("메이플 전적 보여줘" = their own)
    if not people or (game is None and not re.search(r"계정|닉|아이디|배틀\s?태그|id", text)):
        return None
    return Query(people[:3], game)


_DENY = r"(?:아니(?!\s?[?？]$)|아냐|아님|틀렸|잘못)"
_BARE_DENIAL = re.compile(r"^(?:윤수봇\s*)?(?:아니|아냐|아님|그거\s?아니|그게\s?아니|그거\s?아냐|잘못|틀렸|틀림|아니라고|아니야|아니거든)[\s가-힣.!~ㅋㅎ]{0,12}$")
_NOT_PLAYING = re.compile(rf"(?P<game>{'|'.join(_GAME_WORDS.values())})\s*(?:은|는|을|를|이|가|도)?\s*(?:아예\s?|전혀\s?|진짜\s?)?(?:안\s?(?:함|해|한다|하는|해요|하는데|함ㅋ+)|못\s?함)")


def detect_denials(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str],
                   known, last_taught: tuple | None = None) -> list[tuple[int, str, str | None, str | None]]:
    """What a friend says is wrong about what the bot remembers: "내 닉네임이 정보가 아니라 …" (the saved name, then a "no"),
    "최재열은 메이플을 아예 안함" (does not play it), or a bare "아니야" right after the bot learned something. `known(pid)` gives a
    person's accounts as (game, account). Returns (person id, person name, game, account), game None = nothing specific (never happens here)."""
    out: list[tuple[int, str, str | None, str | None]] = []
    people = _people_in(text, speaker, roster, names) or [speaker]
    for pid, pname in people:
        for game, acc in known(pid):
            if re.search(re.escape(acc) + rf"[이가은는을를로라고]{{0,3}}\s*(?:내\s*)?(?:닉네임|닉|캐릭터|캐릭|계정|아이디|본캐|부캐)?[이가은는]?\s*{_DENY}", text):
                out.append((pid, pname, game, acc))
    m = _NOT_PLAYING.search(text)
    if m and not re.search(r"\?|뭐|왜", text[m.end():m.end() + 3]):
        key = game_in(m.group("game"))
        for pid, pname in people:
            for game, acc in known(pid):
                if key and (game == key or (key == "warframe" and game in WARFRAME_KEYS) or (key == "riot" and game in ("lol", "valorant"))):
                    out.append((pid, pname, game, acc))
    if not out and last_taught and _BARE_DENIAL.match(text.strip()):
        pid, game, acc = last_taught[:3]
        if (game, acc) in known(pid):
            out.append((pid, names.get(pid, speaker[1]), game, acc))
    return list(dict.fromkeys(out))


class GameAccounts:
    """One account for each game, but any number of MapleStory characters: the first one told stands with the other games ("accounts"), the
    rest of them beside it ("maples"). Those that were taken out stay out, however often Nexon names them ("not_maples")."""

    def __init__(self, path):
        self._path = Path(path)
        try:
            self._data: dict[str, dict] = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._data = {}

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            pass

    def learn(self, t: Teaching) -> bool:
        """Remember it: another MapleStory character joins the ones there are, any other account takes the place of the old one. False if
        nothing changed (already known) or the person is not in the roster."""
        if t.person_id is None:
            return False
        entry = self._data.setdefault(str(t.person_id), {"name": t.person_name, "accounts": {}})
        entry["name"] = t.person_name
        if t.game == "maple":
            self._refuse(entry, [], [t.account])
        if entry["accounts"].get(t.game) == t.account:
            return False
        if t.game == "maple" and self.characters(t.person_id):
            if t.account.casefold() in map(str.casefold, self.characters(t.person_id)):
                return False
            entry.setdefault("maples", []).append(t.account)
        else:
            entry["accounts"][t.game] = t.account
        self._save()
        return True

    def learn_id(self, person_id: int, person_name: str, key: str, code: str) -> bool:
        """Remember a Warframe account code (key = warframe / warframe_pc / warframe_mobile). False if it was already known."""
        entry = self._data.setdefault(str(person_id), {"name": person_name, "accounts": {}})
        entry["name"] = person_name
        ids = entry.setdefault("ids", {})
        code = code.lower()
        if ids.get(key) == code:
            return False
        ids[key] = code
        self._save()
        return True

    def people(self) -> list[tuple[int, str]]:
        """Everyone with something on file: (id, name)."""
        return [(int(pid), entry["name"]) for pid, entry in self._data.items() if entry.get("name") and (entry.get("accounts") or entry.get("ids"))]

    def ids(self, person_id: int) -> dict[str, str]:
        return dict(self._data.get(str(person_id), {}).get("ids", {}))

    def accounts(self, person_id: int) -> dict[str, str]:
        """game -> account, the main character for MapleStory."""
        return dict(self._data.get(str(person_id), {}).get("accounts", {}))

    def characters(self, person_id: int) -> list[str]:
        """Every MapleStory character, the main one first."""
        entry = self._data.get(str(person_id), {})
        main = entry.get("accounts", {}).get("maple")
        return [main, *entry.get("maples", [])] if main else []

    @staticmethod
    def _refuse(entry: dict, gone: list[str], back: list[str]) -> None:
        """Which characters are not to be found again: these as well, and those no longer."""
        back = {name.casefold() for name in back}
        out = [name for name in dict.fromkeys([*entry.pop("not_maples", []), *gone]) if name.casefold() not in back]
        if out:
            entry["not_maples"] = out

    def add_characters(self, person_id: int, names: list[str]) -> bool:
        """Characters somebody turned out to have besides the ones on file. False if that is nothing new."""
        entry, have = self._data.get(str(person_id), {}), self.characters(person_id)
        known = {name.casefold() for name in [*have, *entry.get("not_maples", [])]}
        new = [name for name in {n.casefold(): n for n in reversed(names)}.values() if name.casefold() not in known][::-1]
        if not have or not new:
            return False
        entry.setdefault("maples", []).extend(new)
        self._save()
        return True

    def every(self, person_id: int) -> list[tuple[str, str]]:
        """Everything on file as (game, account), with every character."""
        return [(game, account) for game, one in self.accounts(person_id).items() for account in (self.characters(person_id) if game == "maple" else [one])]

    def put(self, person_id: int, person_name: str, accounts: dict[str, str], ids: dict[str, str], characters: list[str] = ()) -> None:
        """Exactly these accounts, Warframe account codes and MapleStory characters from now on. Nothing left: the person is taken out."""
        before, old = self.characters(person_id), self._data.pop(str(person_id), {})
        accounts = {**{g: a for g, a in accounts.items() if g != "maple"}, **({"maple": characters[0]} if characters else {})}
        if accounts or ids:
            self._data[str(person_id)] = {"name": person_name, "accounts": accounts, **({"ids": dict(ids)} if ids else {}),
                                          **({"maples": list(characters[1:])} if characters[1:] else {}),
                                          **({"not_maples": old["not_maples"]} if old.get("not_maples") else {})}
            if characters:
                self._refuse(self._data[str(person_id)], before, characters)
        self._save()

    def rename(self, person_id: int, new_id: int, name: str) -> None:
        """The person goes by this name from now on, and by this id (another one only for somebody known by name)."""
        entry = self._data.pop(str(person_id), None)
        if entry is not None:
            self._data[str(new_id)] = {**entry, "name": name}
            self._save()

    def forget(self, person_id: int, game: str | None = None, account: str | None = None) -> list[tuple[str, str]]:
        """Drop what was remembered wrongly: one game's account (all games when `game` is None), only if it is `account` when given.
        Returns what was dropped as (game, account)."""
        entry = self._data.get(str(person_id))
        if not entry:
            return []
        gone = [(g, a) for g, a in self.every(person_id) if (game is None or g == game) and (account is None or a == account)]
        characters = [name for name in self.characters(person_id) if ("maple", name) not in gone]
        for g, _ in gone:
            entry["accounts"].pop(g, None)
        entry.pop("maples", None)
        if characters:                                  # the next one is the main one now
            entry["accounts"]["maple"] = characters[0]
            if characters[1:]:
                entry["maples"] = characters[1:]
            self._refuse(entry, [a for g, a in gone if g == "maple"], characters)
        if gone:
            self._save()
        return gone


# ------------------------------------------------------------------------------------------------------------ showing them
def profile_url(game: str, account: str) -> str | None:
    q = urllib.parse.quote
    if game == "overwatch":
        return f"https://op.gg/ko/overwatch/search?name={q(account)}"
    if game in ("lol", "riot"):
        name, _, tag = account.partition("#")
        return f"https://www.op.gg/summoners/kr/{q(name)}-{q(tag or 'KR1')}"
    if game == "valorant":
        return f"https://tracker.gg/valorant/profile/riot/{q(account)}/overview"
    if game == "maple":
        return f"https://maplestory.nexon.com/N23Ranking/World/Total?c={q(account)}"
    if game == "steam":
        return f"https://steamcommunity.com/{'profiles' if account.isdigit() else 'id'}/{q(account)}"
    return None


_cache = Cache()


def maple_data(nick: str, get=http_text) -> dict | None:
    """Level, job and world rank of a MapleStory character from the official ranking search, if that name is on the ranking."""
    page = _cache.get("maple:" + nick, 600, lambda: get(f"https://maplestory.nexon.com/N23Ranking/World/Total?c={urllib.parse.quote(nick)}"))
    for row in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S):
        avatar = re.search(r'<img[^>]+src="(https://avatar\.maplestory\.nexon\.com[^"]+)"', row)
        row = re.sub(r'<img[^>]+alt="(\d+)등"[^>]*>', r" \1 ", row)           # the first three places are pictures
        text = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", row))).strip()
        m = re.match(r"(\d[\d,]*)\s+(?:-?[\d,]+|-)\s+(\S+)\s+(.+?)\s+Lv\.\s?(\d+)", text)  # "2938 -44 아델 아델 Lv.298 ..." = rank, change ("-": none), name, job, level
        if m and m.group(2) == nick:
            return {"name": nick, "rank": m.group(1), "job": m.group(3), "level": m.group(4), "avatar": avatar.group(1) if avatar else None}
    return None


def maple_summary(nick: str, get=http_text) -> str | None:
    d = maple_data(nick, get)
    return f"레벨 {d['level']}, 직업 {d['job']}, 월드 랭킹 {d['rank']}위" if d else None


def describe(name: str, game: str, account: str, get=http_text) -> str:
    """The lines shown for one account."""
    label = LABELS.get(game, game)
    head = f"{name} {label}: {account}"
    extra = None
    if game == "maple":
        try:
            extra = maple_summary(account, get)
        except Exception:
            extra = None
    if extra:
        head += f" ({extra})"
    url = profile_url(game, account)
    if game == "riot":
        both = [profile_url("lol", account), profile_url("valorant", account)]
        return head + "\n" + "\n".join(f"<{u}>" for u in both if u)
    return head + (f"\n<{url}>" if url else "")


# ------------------------------------------------------------------------------------------- Warframe account code + own numbers
_WF_WORD = re.compile(r"워프레임|워프(?![가-힣])|와프(?![가-힣])|레후레임")
_ID_HEX = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{24}(?![0-9A-Fa-f])")
_WF_STAT = re.compile(r"전적|프로필|통계|무기|장비|사용\s?빈도|사용률|많이\s?(?:쓴|쓰|씀)|자주\s?(?:쓴|쓰|씀)|마스터리|(?<![A-Za-z])[Mm][Rr](?![A-Za-z])|랭크|플레이\s?시간|접속\s?시간|클리어|미션|킬\s?수|몇\s?시간")
_WF_WEAPONS = re.compile(r"무기|사용\s?빈도|사용률|많이\s?(?:쓴|쓰|씀)|자주\s?(?:쓴|쓰|씀)|장비|주력")
_WF_GENERAL = re.compile(r"올리는|올려|올릴|방법|어떻게|추천|파밍|공략|빌드|세팅|모드|드랍|언제|패치|이벤트|뭐가\s?좋|뭐\s?써야|리셋")


@dataclass(frozen=True)
class WfCode:
    person_id: int
    person_name: str
    key: str      # warframe / warframe_pc / warframe_mobile
    code: str


@dataclass(frozen=True)
class WfRequest:
    people: list[tuple[int, str]]
    key: str      # which account: warframe (any platform on file), warframe_pc, warframe_mobile
    kind: str     # "weapons" or "summary"


def _people_in(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str]) -> list[tuple[int, str]]:
    """Everyone a message names, in the order said; the one speaking comes first."""
    people: list[tuple[int, str]] = []
    for token in re.findall(r"[가-힣A-Za-z0-9_]{2,}", text):
        name = find_name(token, roster)
        person = (roster[name], names.get(roster[name], name)) if name else None
        if person and person not in people:
            people.append(person)
    if _SELF_NAMED.search(text) and speaker not in people:
        people.insert(0, speaker)
    return people


def detect_wf_code(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], pending_key: str | None = None) -> WfCode | None:
    """"내 워프 코드는 5f3a…(24자리)", "내 모바일 워프 id …", "종률이 워프 코드 …": a Warframe account code and whose it is.
    `pending_key`: the bot just asked for it, so a bare code is the answer."""
    m = _ID_HEX.search(text)
    if not m or (pending_key is None and not _WF_WORD.search(text)):
        return None
    key = platform_key("warframe", text)
    if pending_key and key == "warframe":
        key = pending_key
    people = _people_in(text.replace(m.group(0), " "), speaker, roster, names)
    who = people[0] if people else speaker
    return WfCode(who[0], who[1], key, m.group(0).lower())


def detect_wf_stats(text: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], chat_is_warframe: bool = False) -> WfRequest | None:
    """"내 워프 전적 보여줘", "종률이 워프 무기 사용 빈도", "내 모바일 워프 마스터리 몇임": a request for someone's own Warframe
    numbers. General game questions ("마스터리 올리는 법") are not: they name no person and ask how."""
    if _ER_RE.search(text) or not (_WF_WORD.search(text) or chat_is_warframe) or not _WF_STAT.search(text) or _WF_GENERAL.search(text):
        return None
    if _TALK_ABOUT.search(text) or (not _WF_WORD.search(text) and game_in(text)):
        return None   # talk about the past, or a message about another game: the chat being on Warframe does not make it a Warframe ask
    if not _SHOW.search(text) and not re.search(r"[?？]|뭐|몇|얼마|높|많", text):
        return None
    people = _people_in(text, speaker, roster, names)
    if not people:
        # no one named: the one asking. Only the chat is about Warframe, so it takes a clear ask for their own numbers
        if not _WF_WORD.search(text) and not re.search(r"보유|전적|프로필|마스터리|플레이\s?시간|클리어|사용\s?빈도|사용률|많이\s?(?:쓴|쓰|씀)", text):
            return None
        people = [speaker]
    return WfRequest(people[:3], platform_key("warframe", text), "weapons" if _WF_WEAPONS.search(text) else "summary")
