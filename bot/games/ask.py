"""What a message asks about LoL, Valorant, Overwatch, Warframe or MapleStory: a patch note, a take on a hero/champion/weapon,
or (Warframe) what is going on in the game right now. The answer is made in main.py from the adapters' data."""
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime

from bot.er.charinfo import _ASKING, _PLAYER_STATS, find_character_names
from bot.er.news import KST
from bot.er.patchnote import _PATCH_RE, PatchRequest, parse_patch_request
from bot.gameinfo import GAMES, _mentions, asks
from bot.games import modes
from bot.games.others import WORLD_TOPICS

_WORLD_ASK = re.compile(r"뭐|뭔|언제|어디|지금|알려|보여|있[음나어냐]|몇|어때|떴|열려|와\b|옴\b|오냐|가냐|가야|해야|돌[까아려]|종류|뭐야|뭐임")
# names that are ordinary words in the game's own language: they need the game named
_AMBIGUOUS = {"메이", "에코", "파라", "아나", "한조", "리퍼", "겐지", "벤처", "주노", "시에라", "엠레", "도미나", "해저드", "프레야", "맥스"}


@dataclass
class GameRequest:
    kind: str                      # "patch" / "changes" / "hero" / "world"
    adapter: object
    patch: PatchRequest | None = None
    names: list[str] | None = None
    topics: list[str] | None = None
    asked: list[str] = field(default_factory=list)     # "changes": the modes of the game the question names (bot/games/modes.py)


def game_in(text: str, adapters) -> object | None:
    """The adapter of the game a message names (its own keywords, from the GAMES table), else None."""
    for a in adapters:
        game = GAMES.get(a.key)
        if game and any(_mentions(text, k) for k in game.keywords):
            return a
    return None


def context_adapter(lines: list[str], adapters) -> object | None:
    """The game the chat was just about: the most recent of the given lines that names one."""
    for text in reversed(lines):
        found = game_in(text, adapters)
        if found is not None:
            return found
    return None


_BALANCE = r"너프|버프|상향|하향"
_CHANGED_RE = re.compile(rf"(?:패치|업뎃|업데이트).*(?:{_BALANCE}|조정|변경|변화|바뀌|바뀐|바뀜|바꼈|바꼇|바꼐|달라[진졌]|추가|삭제|리메이크|리워크)"
                         rf"|(?:이번|최근|최신).*(?:{_BALANCE})")
_AHEAD_RE = re.compile(r"다음|담\s?패치|예정|언제|[될할]까|하려나|되려나|나중|앞으로|해야")    # in no patch note yet


def detect_changes(text: str, adapters, context=None, today: date | None = None) -> GameRequest | None:
    """"최신 패치에서 누가 너프됨?": what a patch changed, which its note says. (Asking for the note itself is a "patch" request.)"""
    if not _CHANGED_RE.search(text) or _AHEAD_RE.search(text) or not asks(text):
        return None
    adapter = game_in(text, adapters)
    if adapter is None and not any(_mentions(text, k) for g in GAMES.values() for k in g.keywords):
        adapter = context
    if adapter is None:
        return None
    return GameRequest("changes", adapter, patch=parse_patch_request(text, today or datetime.now(KST).date()), asked=modes.named(adapter.key, text))


_ONLY_A_MODE_RE = re.compile(r"(?:(?:그럼|그러면|그리고|근데|아니|글고)\s*)?(?:[은는도]|에선|에서는?|기준(?:으로)?[은는]?|으로[는]?)?\s*"
                             r"(?:누구|누가|뭐|뭔데|어떰|어때|어떤데|어떰|어떻게\s?됨|알려줘|너프됨|버프됨)?\s*(?:임|야|인데|바뀜|너프됨|버프됨)?\s*\?*")


def mode_follow_up(text: str, before: list[str], adapters, context=None, today: date | None = None) -> GameRequest | None:
    """"그럼 5대5는?" after "최신 패치에서 누가 너프됨?": the same question about another mode."""
    for earlier in reversed(before[-4:]):
        req = detect_changes(earlier, adapters, context, today)
        if req is not None:
            asked = modes.named(req.adapter.key, text)
            rest = " ".join(modes.unnamed(req.adapter.key, text).split())
            return replace(req, asked=asked) if asked and _ONLY_A_MODE_RE.fullmatch(rest) else None
    return None


def detect_game_request(text: str, adapters, context=None, today: date | None = None) -> GameRequest | None:
    """None unless the message clearly asks for one of the three things for a game it names (or the chat is about)."""
    today = today or datetime.now(KST).date()
    named = game_in(text, adapters)
    adapter = named or context
    if adapter is None:
        return None
    if _PATCH_RE.search(text):
        return GameRequest("patch", adapter, patch=parse_patch_request(text, today))
    if adapter.key == "warframe":
        topics = [key for key, rx in WORLD_TOPICS if rx.search(text)]
        if topics and _WORLD_ASK.search(text):
            return GameRequest("world", adapter, topics=topics)
    if not _ASKING.search(text) or _PLAYER_STATS.search(text):
        return None
    heroes = list(adapter.heroes())
    aliases = getattr(adapter, "aliases", {}) or {}
    found = find_character_names(text, heroes + list(aliases))
    if named is None:  # only the chat's game is known: a name that is also an ordinary word is not enough
        found = [n for n in found if n not in _AMBIGUOUS]
    names = []
    for n in found:
        canonical = aliases.get(n, n)
        if canonical not in names:
            names.append(canonical)
    return GameRequest("hero", adapter, names=names[:2]) if names else None
