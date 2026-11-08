"""Spot game-info questions (워프레임, 이터널리턴, 오버워치, or anything with '검색') that deserve a web search."""
import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Game:
    name: str               # how the prompt refers to it
    keywords: tuple[str, ...]
    domains: tuple[str, ...]  # trusted sites searched first (subdomains included)


GAMES: dict[str, Game] = {
    "warframe": Game("워프레임 (Warframe)", ("워프레임", "와프레임", "와프", "워프", "warframe"),
                     ("namu.wiki", "gall.dcinside.com", "wiki.warframe.com", "www.warframe.com")),
    "eternal_return": Game("이터널 리턴 (Eternal Return)", ("이터널리턴", "이터널 리턴", "이리", "이터", "eternal return"),
                           ("namu.wiki", "gall.dcinside.com", "dak.gg", "playeternalreturn.com")),
    "overwatch": Game("오버워치 2 (Overwatch 2)", ("오버워치", "옵치", "overwatch"),
                      ("namu.wiki", "gall.dcinside.com", "overwatch.blizzard.com")),
}

# words that make it a request for information rather than chat ("옵치 하자" is not, "옵치 메타 알려줘" is)
_INFO_RE = re.compile(
    r"뭐임|뭐냐|뭐야|뭐 바뀜|뭐바뀜|뭐 나옴|언제|누구|어떻게|몇|어디|얼마|알려|정보|공략|티어|메타|패치|업뎃|업데이트|"
    r"신규|출시|시즌|빌드|추천|확률|드랍|드롭|파밍|위치|조합|스펙|이름")
_SEARCH_RE = re.compile(r"검색|찾아봐|찾아 봐|찾아줘")


@dataclass(frozen=True)
class InfoQuestion:
    game: str                 # key in GAMES, or "other"
    game_name: str
    domains: tuple[str, ...]


def _mentions(text: str, keyword: str) -> bool:
    if re.fullmatch(r"[a-z ]+", keyword):
        return keyword in text.lower()
    # short Korean nicknames ("이리", "이터", "워프", "와프", "옵치") must start a word
    return re.search(r"(?:^|\s)" + re.escape(keyword), text) is not None


def detect_info_question(text: str) -> InfoQuestion | None:
    text = text.strip()
    if not text:
        return None
    for key, game in GAMES.items():
        if any(_mentions(text, k) for k in game.keywords) and _INFO_RE.search(text):
            return InfoQuestion(key, game.name, game.domains)
    if _SEARCH_RE.search(text):
        return InfoQuestion("other", "", ())
    return None
