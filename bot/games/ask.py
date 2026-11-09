"""What a message asks about LoL, Valorant, Overwatch, Warframe or MapleStory: a patch note, a take on a hero/champion/weapon,
or (Warframe) what is going on in the game right now. The answer is made in main.py from the adapters' data."""
import re
from dataclasses import dataclass
from datetime import date, datetime

from bot.er.charinfo import _ASKING, _PLAYER_STATS, find_character_names
from bot.er.news import KST
from bot.er.patchnote import _PATCH_RE, PatchRequest, parse_patch_request
from bot.gameinfo import GAMES, _mentions
from bot.games.others import WORLD_TOPICS

_WORLD_ASK = re.compile(r"뭐|뭔|언제|어디|지금|알려|보여|있[음나어냐]|몇|어때|떴|열려|와\b|옴\b|오냐|가냐|가야|해야|돌[까아려]|종류|뭐야|뭐임")
# names that are ordinary words in the game's own language: they need the game named
_AMBIGUOUS = {"메이", "에코", "파라", "아나", "한조", "리퍼", "겐지", "벤처", "주노", "시에라", "엠레", "도미나", "해저드", "프레야", "맥스"}


@dataclass
class GameRequest:
    kind: str                      # "patch" / "hero" / "world"
    adapter: object
    patch: PatchRequest | None = None
    names: list[str] | None = None
    topics: list[str] | None = None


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
