"""Spot game-info questions (워프레임, 이터널리턴, 오버워치, or anything with '검색') that deserve a web search."""
import re
import urllib.parse
from dataclasses import dataclass


@dataclass(frozen=True)
class Game:
    name: str               # how the prompt refers to it
    keywords: tuple[str, ...]
    domains: tuple[str, ...]  # official sites, wikis and stat sites, searched when the open web confirms nothing (subdomains included)


GAMES: dict[str, Game] = {
    "warframe": Game("워프레임 (Warframe)", ("워프레임", "와프레임", "레후레임", "와프", "워프", "warframe",
                                         # in-game terms, so "바불 토리드 세팅 알려줘" counts as Warframe
                                         "바불", "토리드", "아케인", "리븐", "인카논", "헬민스", "레일잭", "듀비리",
                                         "스틸패스", "프라임 파츠", "에이도론", "아르콘", "엑실러스", "갈바나이즈"),
                     ("namu.wiki", "wiki.warframe.com", "www.warframe.com")),
    "eternal_return": Game("이터널 리턴 (Eternal Return)", ("이터널리턴", "이터널 리턴", "이리", "이터", "eternal return",
                                                         "실험체", "루미아", "코발트", "레니", "샬럿", "마커스",
                                                         "블레어", "카티아", "츠바메", "시렌", "리오"),
                           ("namu.wiki", "dak.gg", "playeternalreturn.com")),
    "overwatch": Game("오버워치 2 (Overwatch 2)", ("오버워치", "옵치", "overwatch", "메르시", "경쟁전", "겐지",
                                                 "트레이서", "라인하르트", "키리코", "솔져", "소전", "엠레", "시에라"),
                      ("namu.wiki", "op.gg", "overwatch.blizzard.com")),
    "lol": Game("리그 오브 레전드 (League of Legends)", ("롤", "리그오브레전드", "리그 오브 레전드", "칼바람", "소환사의 협곡",
                                                       "롤체", "롤토체스", "lol", "league of legends"),
                ("namu.wiki", "op.gg", "www.leagueoflegends.com", "lol.fandom.com")),
    "maple": Game("메이플스토리 (MapleStory)", ("메이플스토리", "메이플", "maplestory", "엠플", "메이플m"),
                  ("namu.wiki", "maplestory.nexon.com")),
    "valorant": Game("발로란트 (VALORANT)", ("발로란트", "발로", "valorant", "스파이크 설치"),
                     ("namu.wiki", "op.gg", "playvalorant.com", "valorant.fandom.com", "blitz.gg")),
    "zzz": Game("젠레스 존 제로 (Zenless Zone Zero)", ("젠레스 존 제로", "젠레스존제로", "젠레스", "젠존제", "젠존", "zenless"),
                ("namu.wiki", "zenless.hoyoverse.com")),
    "wuwa": Game("명조 (Wuthering Waves)", ("명조", "워더링 웨이브", "워더링웨이브", "wuthering waves", "wuwa"),
                 ("namu.wiki", "wutheringwaves.kurogames.com")),
    "pokemon_champions": Game("포켓몬 챔피언스 (Pokémon Champions)", ("포켓몬 챔피언스", "포켓몬챔피언스", "포챔", "포켓몬", "pokemon champions"),
                              ("namu.wiki", "op.gg", "pokemon.com")),
}
# What a page is worth as a source, best first. A post on a board is one person's word; an old revision of a wiki page was replaced.
SOURCE_KINDS = ("공식", "통계 사이트", "위키", "커뮤니티 글", "웹 글", "위키 옛날 판")
_SITES = (("위키", ("namu.wiki", "wiki.warframe.com", "fandom.com", "wikipedia.org")),
          ("통계 사이트", ("op.gg", "dak.gg", "blitz.gg")),
          ("커뮤니티 글", ("dcinside.com", "inven.co.kr", "arca.live", "fmkorea.com", "ruliweb.com", "reddit.com", "forums.warframe.com")),
          ("공식", ("nexon.com", "warframe.com", "playeternalreturn.com", "blizzard.com", "leagueoflegends.com", "riotgames.com",
                  "playvalorant.com", "hoyoverse.com", "kurogames.com", "pokemon.com")))


def source_kind(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    kind = next((k for k, sites in _SITES if any(host == s or host.endswith("." + s) for s in sites)), "웹 글")
    if kind == "공식" and "/community" in parts.path.lower():
        return "커뮤니티 글"   # the board on the official site
    if host.endswith("namu.wiki") and "uuid=" in parts.query:
        return "위키 옛날 판"
    return kind


# short nicknames that are also the start of ordinary words ("롤케이크", "발로차다"): only the word itself or with a particle
_STRICT_SHORT = {"롤", "발로", "명조"}  # "명조체" is a typeface

# words that make it a request for information rather than chat ("옵치 하자" is not, "옵치 메타 알려줘" is)
_INFO_RE = re.compile(
    r"뭐임|뭐냐|뭐야|뭐 바뀜|뭐바뀜|뭐 나옴|언제|누구|어떻게|몇|어디|얼마|알려|정보|공략|티어|메타|패치|업뎃|업데이트|"
    r"신규|출시|시즌|빌드|추천|확률|드랍|드롭|파밍|위치|조합|스펙|이름|샘플|파티|짜\s?줘|짜\s?봐|구성|"
    r"얘기해|애기해|말해|설명|알아봐|모딩|모드|아케인|국룰|세팅|셋팅|정리|"
    r"빈도|사용률|통계|시세|볼\s?수\s?(?:있|없)|확인\s?(?:할|가능|되)|"
    r"뭔지|뭐지|뭔뜻|무슨\s?뜻|뜻이|뜻\s?알|무슨\s?소리|알아\s?[?？]|알아$|알아\s?ㅋ|아냐|아나\?|알고\s?있|아는\s?사람|들어봤")
# how to get somewhere or something: only with the name of the game in it ("밥 먹으려면 뭐 해야됨")
_HOW_RE = re.compile(r"려면|[뭐뭘]\s?해야|조건|입장|어케|(?:하|가|얻|깨|잡|여)는\s?(?:방?법|길)")
# Those words alone are talk about one's own game as often ("롤 티어 떡락함", "메이플 업뎃 받는 중"). It also has to be asked, in so many words
_ASKED_RE = re.compile(
    r"[?？]|뭐|뭔|뭘|무슨|어느|어떤|어떻|어떰|어때|어케|언제|누구|누가|몇|어디|얼마|알려|말해|얘기해|애기해|설명|알아봐|추천|짜\s?줘|짜\s?봐|"
    r"정리\s?(?:좀|해\s?(?:줘|봐|주))|보여|찾아|볼\s?수\s?(?:있|없)|확인\s?(?:할|가능|되)|뜻이|뜻\s?알|알아\s?ㅋ|알아$|아냐|아나\?|알고\s?있|아는\s?사람|들어봤|있[나냐]|요약|줘|주라|줄래|좀\s*$")
# or be nothing but the name of the thing ("롤 티어표", "워프 토리드 빌드", "토리드 세팅좀")
_THING_RE = re.compile(
    r"(?:패치|업뎃|업데이트|티어|메타|공략|빌드|세팅|셋팅|모딩|조합|스펙|국룰|확률|드랍|드롭|파밍|위치|정보|통계|사용률|빈도|시세|샘플|구성|조건)"
    r"\s?(?:표|노트|내용|리스트|순위|테이블|루트|법|률|곳)?\s*(?:좀|ㄱ+)?[\s.~!ㅋㅎ]*$")
# the update somebody is running on their own computer is no news about the game
_CHORE_RE = re.compile(
    r"(?:업뎃|업데이트|패치|다운|설치)\s*(?:(?:을|를|은|는|도|좀|다|이제|언제|아직도?|벌써|미리)\s*)*"
    r"(?:돌려|돌리|돌렸|돌아가|받|걸어|걸리|켜|깔|하는\s?중|하고|하러|했|다\s?(?:함|했|됐|됨|끝)|왜\s?(?:이렇게|이리|이래|안)|해놨|해놧|해놓|해둬|해뒀|해야|안\s?(?:했|함|해))|(?:받|돌리|까|깔)는\s?중|다운\s?중")
_ABOUT_IT_RE = re.compile(r"뭐|뭔|뭘|무슨|내용|바뀌|바뀐|바뀜|알려|추가")
_SEARCH_RE = re.compile(r"검색\s*(?:좀|ㄱ|하셈|부탁|해\s?(?:줘|주|봐|서|라)|해?\s*[?？!.~ㅋㅎ]*$)|찾아봐|찾아 봐|찾아줘")
# a game this table does not list, but asked about like one ("신작 게임 티어표 알려줘"): searched on the open web
_GAMEY_RE = re.compile(r"(?<!사)전적(?!으로)|티어\s?표|티어\s?리스트|승률|픽률|밴률|공략|패치\s?노트|뉴메타|메타\s?(?:뭐|어때|알려)")
# things that change every day (weather, news, prices, scores): a model's memory is no good for them, so they are searched
_FRESH_RE = re.compile(
    r"(?:오늘|지금|현재|최신|요즘|이번\s?주|내일|어제)\s*(?:[가-힣A-Za-z0-9]{0,8}\s*)?(?:날씨|기온|뉴스|주가|환율|시세|비트코인|미세먼지|경기\s?결과|경기\s?일정|속보)"
    r"|(?:날씨|기온|환율|주가|시세|미세먼지)\s*(?:어때|어떰|몇|알려|뭐임|좀)")


@dataclass(frozen=True)
class InfoQuestion:
    game: str                 # key in GAMES, or "other"
    game_name: str
    domains: tuple[str, ...]


def _mentions(text: str, keyword: str) -> bool:
    if re.fullmatch(r"[a-z ]+", keyword):
        return keyword in text.lower()
    if keyword == "발로" and re.search(r"발로\s?(?:차|찼|밟|걷어|때리|뻥|굴|밀)", text):
        return False  # "발로 차다": with the foot
    if keyword in _STRICT_SHORT:
        return re.search(r"(?:^|\s)" + re.escape(keyword) + r"(?![가-힣])|(?:^|\s)" + re.escape(keyword) + r"(?=[이은는을를도에의과와랑])", text) is not None
    # short Korean nicknames ("이리", "이터", "워프", "와프", "옵치") must start a word
    return re.search(r"(?:^|\s)" + re.escape(keyword), text) is not None


def asks(text: str) -> bool:
    """Is something about a game asked here, and not told ("롤 티어 떡락함") or about one's own update ("업뎃 돌려놨지")?"""
    if _CHORE_RE.search(text) and not _ABOUT_IT_RE.search(text):
        return False
    return bool(_ASKED_RE.search(text) or _THING_RE.search(text))


def game_named(text: str) -> InfoQuestion | None:
    """The game a text names, as what a question about it is looked up with."""
    return next((InfoQuestion(key, g.name, g.domains) for key, g in GAMES.items() if any(_mentions(text, k) for k in g.keywords)), None)


def detect_info_question(text: str, context: list[str] | None = None) -> InfoQuestion | None:
    """`context`: the lines said just before. A question that names no game ("보유 무기 중 사용 빈도도 볼 수 있음?") is about
    the game the chat was just on."""
    text = text.strip()
    if not text:
        return None
    info = bool(_INFO_RE.search(text)) and asks(text)
    how = bool(_HOW_RE.search(text)) and asks(text)
    for key, game in GAMES.items():
        if (info or how) and any(_mentions(text, k) for k in game.keywords):
            return InfoQuestion(key, game.name, game.domains)
    if context and info and _ASKED_RE.search(text):
        for prev in reversed(context):
            for key, game in GAMES.items():
                if any(_mentions(prev, k) for k in game.keywords):
                    return InfoQuestion(key, game.name, game.domains)
    fresh = _FRESH_RE.search(text)
    if _SEARCH_RE.search(text) or fresh and (_ASKED_RE.search(text) or not text[fresh.end():].strip(" ~.!좀ㄱ")) or info and _GAMEY_RE.search(text):
        return InfoQuestion("other", "", ())
    return None
