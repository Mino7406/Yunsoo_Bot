"""Is a message nothing but "show me that record": "가람이 오버워치 보여줘", "롤 솔랭 띄워줘", "메이플 전적 지우꺼 좀 보여줘"? At most one game, at
most one person, a word of asking and nothing else. Then it is plain what is wanted, with the word 전적 or without it, and neither the
patterns nor the model have to guess. One word more ("롤 패치 보여줘") and it is left to the other answers."""
import re
import time
from dataclasses import dataclass, replace

from bot.er.intent import JEONJEOK
from bot.games.accounts import _BARE_CHAT, _BARE_ENDING, _NICK_STOP, _NO_IDEA, _NOT_IDS, _RIOT_ID, _SELF, _is_request_word, game_in
from bot.names import HANGING, SELF_BARE, SELF_OWN, SELF_TO, SELF_WITH, find as find_name, join_titles, newcomer, plain_self
from bot.trigger import is_invocation, strip_invocation

_GAMES = (("warframe_mobile", r"모바일\s?(?:워프레임|워프|와프)|(?:워프레임|워프|와프)\s?모바일"),
          ("warframe_pc", r"(?:[Pp][Cc]|피씨)\s?(?:워프레임|워프|와프)|(?:워프레임|워프|와프)\s?(?:[Pp][Cc]|피씨)"),
          ("warframe", r"워프레임|레후레임|워프|와프"), ("lol", r"리그\s?오브\s?레전드|롤"), ("valorant", r"발로란트|발로"),
          ("overwatch", r"오버워치|옵치"), ("maple", r"메이플스토리|메이플"), ("steam", r"스팀|[Ss]team"),
          ("er", r"이터널\s?리턴|이터리|터널턴|이터|이리"))
# the modes a record has a page of its own for (the tabs under it); what else is said of Eternal Return is read in er/intent.py
_TABS = {"lol": (("solo", r"솔랭|솔로\s?랭크?|솔큐"), ("flex", r"자랭|자유\s?랭크?"), ("aram", r"칼바람|칼바|무작위\s?총력전"), ("arena", r"아레나"), ("normal", r"일반(?:\s?게임|겜)?|노말|노멀")),
         "valorant": (("comp", r"경쟁전?|랭크"), ("tdm", r"팀\s?데스\s?매치|팀\s?데매|팀뎃"), ("dm", r"데스\s?매치|데매"), ("spike", r"스파이크(?:\s?돌격)?"),
                      ("swift", r"신속(?:\s?플레이)?"), ("unrated", r"일반전?")),
         "overwatch": (("comp", r"경쟁전?|랭크"), ("quick", r"빠른\s?대전|빠대"), ("season", r"시즌(?:별)?")),
         "er": (("cobalt", r"코발트"), ("normal", r"일반(?:\s?게임|겜)?|노말|노멀"),
                ("", r"모스트|실험체|듀오|플탐|플레이\s?타임|시즌|승률|최근|오늘|어제|그제|그저께|평균\s?순위"))}
_STAT = rf"(?:{JEONJEOK}|기록|프로필|정보|스탯|통계|성적|티어|랭크|점수|레벨|캐릭터|캐릭|닉네임|닉|계정|아이디)"
_VERB = r"(?:보여|띄워|뽑아|꺼내|가져와|까봐|알려|찾아|검색|조회|확인|봐줘|봐봐)\S*"
_SHOWS = re.compile(r"(?:보여|띄워|뽑아|꺼내|가져와|까봐)")                  # "윤수야 롤 보여줘" is a record, "윤수야 롤 알려줘" may be anything
_NICK_VERB = r"뭐(?:임|야|냐|지|였|더라)\S*|뭔데\S*"                        # "가람이 롤 닉 뭐임"
_AFTER = r"(?:이랑|랑|하고|을|를|이|가|은|는|의|도|만|꺼|거|좀)?"
_FILLER = re.compile(r"좀|한번|빨리|얼른|지금|그냥|다시|또|제발|혹시|야|아|저기|근데|그럼|그리고|이제|이번엔|우리|윤수봇\S?|[ㅋㅎㅠㅜㅇ]+|ㄱ+")
_WISH = re.compile(r"(?:줘|주라|주셈|주세요|주삼|내놔|보자|볼래|볼까|보고|싶|궁금|부탁|불러|까줘|까자|해(?=줘|주)|고고|플리즈|plz)\S{0,3}", re.I)   # with 전적: "내 롤 전적 볼래"
_NOT_ASKING = re.compile(r"수\s?있|가능|할까|될까|되나|말고|왜|하지\s?마|지\s?말|않|못|안\s|https?:|\n|"
                         r"(?:보여|알려|띄워|뽑아|찾아)\s?(?:줄(?!래)|줬|준|주는|줌)")                       # "내가 롤 보여줄게"
MINE = re.compile(rf"{_SELF}|{SELF_WITH}|{SELF_OWN}|{SELF_BARE}")
REAL = re.compile(rf"(?:니|네|너|너의|본체)(?:꺼|거|것|껀|건|의)?(?:도|는|은|만|를|을)?|(?:진짜|본체|우)?\s?윤수{HANGING}")
_REAL_NAMED = rf"(?<![가-힣])(?:진짜|본체|우)?\s?윤수{HANGING}"               # "윤수씨 롤": him. In "윤수야", "윤수봇", "엄윤수" the bot is spoken to
_ABOUT_REAL = re.compile(rf"(?:{_REAL_NAMED}|(?<![가-힣])(?:(?:니|네|너)(?:의|꺼|거|것|껀|건)?|[니네]가\s?쓰는))\s*"
                         r"(?:워프레임|워프|와프|레후레임|롤|발로란트|발로|옵치|오버워치|메이플|배틀\s?태그|라이엇|스팀|이터널\s?리턴|이터리|터널턴|이리)")
_REAL_RECORD = re.compile(rf"^\s*{_REAL_NAMED}\s*{JEONJEOK}")                 # "윤수씨 전적 보여줘"
_ACCOUNTS = re.compile(r"(?<![가-힣])(?:게임\s?)?(?:계정|닉네임|닉|아이디)(?:들)?(?:이|은|을|를|도|좀)?\s*(?:(?:다|전부|모두|싹|좀)\s*)*(?:보여|알려|뭐|뭔|가르쳐|조회|확인|찾아|말해)")
MAX_CHARS = 45
# "가람이 것도 보여줘" right after a record: that game again, in the same mode. The words these go by when they are put in:
_SAID = {"lol": "롤", "valorant": "발로", "overwatch": "옵치", "maple": "메이플", "steam": "스팀", "er": "이리", "warframe": "워프"}
_SAID_TAB = {("lol", "solo"): "솔랭", ("lol", "flex"): "자랭", ("lol", "normal"): "일반", ("lol", "aram"): "칼바람", ("lol", "arena"): "아레나",
             ("valorant", "comp"): "경쟁", ("valorant", "unrated"): "일반", ("valorant", "swift"): "신속", ("valorant", "spike"): "스파이크",
             ("valorant", "tdm"): "팀데스매치", ("valorant", "dm"): "데스매치", ("overwatch", "comp"): "경쟁", ("overwatch", "quick"): "빠대",
             ("overwatch", "season"): "시즌", ("er", "rank"): "랭크", ("er", "season"): "시즌", ("er", "normal"): "일반", ("er", "cobalt"): "코발트",
             ("er", "chars"): "모스트", ("er", "duo"): "듀오", ("er", "time"): "플탐"}
# what else somebody may name of the one card a game has ("가람이도 장비 보여줘"); in Eternal Return the time played has a page
_PLAYED = r"플탐|(?:플레이|게임)\s?(?:타임|시간)"
_ON_CARD = {"maple": r"장비|템|아이템|스펙|전투력|유니온|무릉(?:도장)?|스타포스|헥사|어빌리티|능력치|심볼|세트|인기도|랭킹",
            "steam": rf"{_PLAYED}|(?:(?:보유|최근)\s?)?게임(?:\s?목록)?|라이브러리", "lol": r"모스트|챔피언|챔프|숙련도|승률", "valorant": rf"모스트|요원|승률|{_PLAYED}",
            "overwatch": rf"모스트|영웅|승률|{_PLAYED}", "warframe": rf"마스터리|{_PLAYED}", "er": _PLAYED}
FOLLOW_S, FOLLOW_SHORT_S = 600, 120           # how long after the record; the short one for "가람이는?", which asks for nothing in words
_OWNED = r"(?:꺼|거|것|껀|건|껄|걸)(?:도|는|은|만|를|을|로)?"
_THEIRS = re.compile(rf"{_OWNED}\s*(?:좀|ㄱ+)?[\s?!.~]*$")
_ALSO = re.compile(r"(?:은|는|도)\s*[\s?!.~]*$")


@dataclass(frozen=True)
class Ask:
    game: str           # "" when only records were asked for ("길동이 전적 보여줘")
    who: str            # the person or the nickname as it was said, "" when nobody was named
    tab: str            # the mode named with it, "" for all of them
    worded: bool        # 전적 or the like was said
    shows: bool         # "보여줘" and the like, not "알려줘"
    spelled: str        # the message as every part of the bot understands it: with the word 전적 and the asking in it, "내꺼" as "내"


def said(line: str) -> str:
    """What a message says to the bot, without the calling. "윤수 것도 보여줘", "윤수씨 것도", "윤수 프로필도 보여줘" do not call it: they
    name him."""
    text = strip_invocation(line)
    his = re.match(rf"{_OWNED}(?=[\s?!.~]|$)", text) or re.match(r"\s*우?윤수(?:씨|님)?\s", line) and re.match(rf"{_STAT}{_AFTER}(?=[\s?!.~]|$)", text)
    return f"윤수씨 {text}" if text != line and his else text


_ORDINALS = ("첫", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열")
_PICKED = (r"^(?:(?:음+|아+|ㅇㅇ|그럼|그냥|난|나는?)[\s,]+)?(?:{})\s*(?:캐릭터|캐릭|꺼|거|것|걸|껄)?(?:으로|로|을|를|요|이요|이|임|도)?"
           rf"(?:\s*(?:좀|한번|{_STAT}(?:을|를|도)?|{_VERB}|ㄱ+|고고|부탁\S*|해줘|주셈|줘|볼래|보자|골라\S*|[ㅋㅎㅇ]+))*[\s.!~?]*$")


def picked(text: str, names) -> int | None:
    """Which of the numbered names a message picks ("2", "2번꺼 ㄱㄱ", "두번째", "불꽃머리로"): its place from 0, -1 for a number that is not on
    the list, None when the message says anything else."""
    text = text.strip()
    for at in sorted(range(len(names)), key=lambda i: -len(names[i])):
        if re.search(_PICKED.replace("{}", re.escape(names[at]), 1), text, re.I):
            return at
    m = re.search(_PICKED.replace("{}", rf"(?P<n>\d{{1,2}})\s*(?:번째|번|\.)?|(?P<nth>{'|'.join(_ORDINALS)})\s?번째", 1), text)
    if m is None:
        return None
    at = int(m.group("n")) - 1 if m.group("n") else _ORDINALS.index(m.group("nth"))
    return at if 0 <= at < len(names) else -1


_ANY_GAME = "|".join(rx for _, rx in _GAMES)
_NO_NAME = re.compile(rf"이[거건것]\S*|그[거건것]\S*|저[거건것]\S*|다른\s?[거것]|나[도는]?|너도?|대박|땡큐|ㄳ|안녕\S*|배고파|좋아|와우?|오+|헐|굿+|최고|미친|쩔어|"
                      rf"목록|리스트|메뉴|설정|도움말|날씨|패치\S*|쿠폰\S*|공지\S*|뉴스|이벤트|사진|그림|이미지|영상|움?짤|"
                      rf"이따가?|지금|내일|바로|빨리|얼른|점심|저녁|\d+(?:시|분|번|명|개|일|월|판)\S*|{_STAT}|{_ANY_GAME}")


def typed(text: str, roster: dict[str, int]) -> tuple[list[str], bool]:
    """The character somebody writes who does not find it on the list ("토끼굴탐험대", "토끼굴탐험대로 ㄱㄱ"): (how the name may be spelled,
    whether it cannot be meant as anything else). ([], False) when it is no single name."""
    m = re.search(_PICKED.replace("{}", r"(?P<n>[가-힣A-Za-z0-9]{2,12})", 1), text.strip(), re.I)
    if m is None:
        return [], False
    name, rest = m.group("n"), text.strip()[m.end("n"):]
    asks = bool(re.search(rf"\s(?:{_STAT}|{_VERB}|ㄱ+|고고|해줘|부탁|주셈|줘)", rest))
    bare = re.sub(r"(?:으로|로|을|를|이?요|이?야|임|도)$", "", name)
    out = [n for n in dict.fromkeys((name, bare)) if len(n) >= 2]
    if not asks and ("?" in text or re.search(r"\s[^\sㅋㅎㅇ]", rest)):                    # "2시에 보자"
        return [], False
    if any(_NO_NAME.fullmatch(n) or MINE.fullmatch(n) or find_name(n, roster) or _is_request_word(n) or n in _BARE_CHAT | _NOT_IDS | _NICK_STOP for n in out):
        return [], False
    if not asks and (_BARE_ENDING.search(name) or _NO_IDEA.search(name)):              # "이쁘다" is talk, "사냥보다좋다" may be somebody
        return (out, False) if len(name) >= 5 else ([], False)
    return out, True


def for_accounts(text: str) -> bool:
    """Are the accounts themselves asked for, without saying of which game ("가람이랑 지우 계정 알려줘", "내 닉 뭐임")?"""
    return bool(_ACCOUNTS.search(text)) and "#" not in text and not re.search(_ANY_GAME, text) and game_in(text) is None and not _NOT_ASKING.search(text)


def about_real(text: str) -> bool:
    """Is it the real 우윤수's record that is asked for ("니 롤 전적", "윤수씨 옵치", "우윤수 전적")? The 윤수 of "하이 윤수" is the bot."""
    text = strip_invocation(text) if is_invocation(text) else text
    return bool(_ABOUT_REAL.search(text) or _REAL_RECORD.match(text))


def whose(word: str, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str], real: tuple[int, str] | None = None) -> tuple[int, str] | None:
    """The person a word of a request stands for: the one speaking ("내꺼"), somebody known, or the real 윤수 ("니", "윤수씨")."""
    if MINE.fullmatch(word):
        return speaker
    name = find_name(word, roster)
    if name:
        return roster[name], names.get(roster[name], name)
    return real if real and REAL.fullmatch(word) else None


def people(ask: Ask, speaker: tuple[int, str], roster: dict[str, int], names: dict[int, str],
           real: tuple[int, str] | None = None) -> tuple[list[tuple[int, str]], list[str]]:
    """(the people it is about, the words in it that stand for nobody known): ([], []) when it names nobody."""
    known, strangers = [], []
    for word in [] if "#" in ask.who else ask.who.split():
        person = whose(word, speaker, roster, names, real)
        if person is None:
            strangers.append(word)
        elif person not in known:
            known.append(person)
    return known, strangers


def _game_word(game: str, rx: str) -> re.Pattern:
    """The word for the game where it stands by itself, or with the words of a request glued to it ("롤전적보여줘")."""
    tabs = "|".join(t for _, t in _TABS.get(game, ())) or r"(?!)"
    return re.compile(rf"(?<![가-힣A-Za-z0-9#])(?:{rx})(?=$|[^가-힣A-Za-z0-9]|{_AFTER}(?:$|\s)|좀|{_STAT}|{_VERB}|{tabs})")


_WORDS = [(game, _game_word(game, rx)) for game, rx in _GAMES]
_GLUED = re.compile(rf"(?<!\S)([가-힣A-Za-z0-9_]+?)((?:{_ANY_GAME})\S*)")


def parse(text: str, known=()) -> Ask | None:
    """What a message asks for, None if it says anything besides that. known: names the bot knows, to read "가람 씨" and "가람롤" right."""
    text = join_titles(text.strip(), known)
    if len(text) > MAX_CHARS or _NOT_ASKING.search(text):
        return None
    text = _GLUED.sub(lambda m: f"{m.group(1)} {m.group(2)}" if MINE.fullmatch(m.group(1)) or REAL.fullmatch(m.group(1)) or find_name(m.group(1), known)
                      else m.group(0), text)
    text = plain_self(re.sub(rf"(?<!\S){SELF_TO}(?!\S)", " ", text)).strip()
    records = bool(re.search(JEONJEOK, text))
    game, at, end = "", 0, 0
    for key, rx in _WORDS:
        m = rx.search(text)
        if m and not (game and at <= m.start() < end):              # "모바일 워프" is not also "워프"
            if game or rx.search(text, m.end()):
                return None                                         # two games, or one named twice: more than a plain request
            game, at, end = key, m.start(), m.end()
    if game:
        after = re.match(rf"{_AFTER}(?=\s|$)", text[end:]).group(0) if re.match(rf"{_AFTER}(?=\s|$)", text[end:]) else ""
        pieces = [text[:at], text[end + len(after):]]
        spelled = f"{text[:end]}{after} 전적 {text[end + len(after):].lstrip()}".strip()
    else:
        pieces, spelled = [text], text
    tabs = _TABS.get(game, ())
    parts = rf"(?:{'|'.join(rx for _, rx in tabs)}|{_STAT})" if tabs else _STAT
    known_words = re.compile(rf"(?P<parts>(?:{parts}{_AFTER})*)(?P<verb>{_VERB}|{_NICK_VERB})?")
    said, verb, left = "", "", []
    for piece in pieces:
        rest = []
        piece = re.sub(rf"(?<!\S)(?:{'|'.join(rx for _, rx in tabs)})(?!\S)", lambda m: re.sub(r"\s", "", m.group(0)), piece) if tabs else piece
        for word in re.split(r"[\s,.!~?;]+", piece):
            m = known_words.fullmatch(word)
            if not word or _FILLER.fullmatch(word) or records and _WISH.fullmatch(word):
                continue
            if m is None:
                rest.append(word)
                continue
            said, verb = f"{said} {m.group('parts')}", verb or m.group("verb") or ""
        left.append(rest)
    if all(left) and len(left) > 1:
        return None                                                 # words on both sides of the game
    who = " ".join(sum(left, []))
    worded = bool(re.search(_STAT, said))
    if len(who.split()) == 2 and re.search(r"(?<!\S)나(?!\S)", who) and not re.search(r"(?:랑|하고)(?=\s)", who):
        who = " ".join(w for w in who.split() if w != "나")          # "나 가람이 롤 보여줘": to me, not mine too
        text, spelled = (re.sub(r"(?<!\S)나(?!\S)\s*", "", t) for t in (text, spelled))
    if not verb and game and re.search(JEONJEOK, said) and not re.search(r"[ㅋㅎㅠㅜ]", text) and (
            "#" in who or all(MINE.fullmatch(w) or REAL.fullmatch(w) or find_name(w, known) for w in who.split())):
        verb = "보여줘"                                              # "내 롤 전적", "가람이 옵치 전적 ㄱㄱ": nothing else can be meant
        text = f"{text} {verb}"
    if not verb or (re.fullmatch(_NICK_VERB, verb) and not worded) or not (game or re.search(JEONJEOK, said)):
        return None
    if "#" in who:
        if not re.fullmatch(_RIOT_ID, who):
            return None
    elif len(who.split()) > 2:
        return None
    tab = next((t for t, rx in tabs if re.search(rx, said)), "")
    return Ask(game, who, tab, worded, bool(_SHOWS.match(verb)), text if worded else spelled)


def follow_up(text: str, known, last: tuple[str, str, float] | None) -> Ask | None:
    """"가람이 것도 보여줘", "가람이도 전적 보여줘", "가람이는?", "내꺼도 ㄱㄱ" after a record: the same game (and mode, unless another is named) of somebody else.
    last: (the game, the mode, when) of that record. None when the message says anything else, or names nobody."""
    age = time.time() - last[2] if last else FOLLOW_S
    if age >= FOLLOW_S or last[0] not in _SAID or len(text) > 30 or for_accounts(text) or re.search(_ANY_GAME, text) or game_in(text) or _NOT_ASKING.search(text):
        return None
    if re.search(JEONJEOK, text) and not re.search(rf"{JEONJEOK}도|\S도\s", text) or re.search(r"\S(?:한테|에게|께)(?!\S)", re.sub(SELF_TO, "", text)):
        return None                                                 # "가람이 전적 보여줘" opens the menu
    game, tab, _ = last
    text = re.sub(rf"(?<![가-힣])(?:{_ON_CARD[game]})(?={_AFTER}(?:[\s?!.~]|$)|{_VERB})", "플탐" if game == "er" else "정보", text)
    named = bool(re.search(_STAT, text))
    text = re.sub(rf"(\S)\s+({_OWNED})(?=[\s?!.~]|$)", r"\1\2", re.sub(rf"{JEONJEOK}도?", "", text).strip())
    other = re.search("|".join(rx for _, rx in _TABS[game]), text) if game in _TABS else None
    mode = other.group(0) if other else _SAID_TAB.get((game, tab), "")
    ask = parse(f"{_SAID[game]} {'' if other else mode} 전적 {text}", known)
    if ask is None or not ask.who or "#" in ask.who:
        return None
    words = []
    for w in ask.who.split():
        if REAL.fullmatch(w) and not find_name(w, known):
            w = "윤수씨"
        elif not MINE.fullmatch(w):
            owner = re.sub(rf"(?<=\S\S){_OWNED}$", "", w)
            if not find_name(w, known):
                name = newcomer(owner, known, strict=owner == w, called_only=owner == w and not named)
                if name is None:
                    return None                                     # "장비도 보여줘"
                if newcomer(owner.removesuffix("도"), known) == name:
                    owner = owner.removesuffix("도")                # "길동이도": the 도 is no part of who it is
            w = owner
        words.append(w)
    if not re.search(_VERB, text) and not any(_WISH.fullmatch(w) for w in text.split()):
        him = all(MINE.fullmatch(w) or REAL.fullmatch(w) for w in words)
        if age >= FOLLOW_SHORT_S or not (_THEIRS.search(text) or text.rstrip().endswith("ㄱ") or _ALSO.search(text) and ("?" in text or named or not him)):
            return None                                             # "나도" alone agrees with what was said
    who = " ".join(words)
    return replace(ask, who=who, spelled=re.sub(r"\s+", " ", f"{who} {_SAID[game]} {mode} 전적 보여줘"))
