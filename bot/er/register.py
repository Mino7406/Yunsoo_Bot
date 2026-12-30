"""A friend with no Eternal Return nickname on file asks for their stats: 윤수 asks what it is, checks the answer on dak.gg and
remembers it. The answer may also be a deflection ("나 사실 이리 안함"), which gets a comeback instead."""
import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from bot.er.intent import ErPlayer, ErPlayers

MAX_ANSWER_CHARS = 30
MAX_ANSWER_WORDS = 4
_QUOTES = "\"'“”‘’「」『』`"
_PREFIX_RE = re.compile(r"^(?:내\s*)?(?:닉(?:네임)?|아이디)\s*(?:은|는|이|가|:|=)?\s*")
_ENDING_RE = re.compile(r"(?:이야|이에요|예요|입니다|이다|이고|인데|이며|임|야)$")   # after "내 닉은": plain grammar
_SAFE_ENDING_RE = re.compile(r"(?:이야|이에요|예요|입니다|이다|이고|인데|이며)$")      # without it only the unmistakable ones (a name may end in 임/야)
_DENIAL_RE = re.compile(
    r"안\s?(?:함|해|하는|했|한다|할|깔)|없는데|없음|없어|없다|모름|몰라|해\s?본\s?적\s?없|한\s?적\s?없|계정\s?(?:도\s?)?없|사실.{0,8}(?:안|아님)")


def parse_nickname_answer(text: str) -> list[str]:
    """Nickname guesses from a short answer, most likely first. A whole sentence is not a nickname: []."""
    text = (text or "").strip()
    if not text or "\n" in text or len(text) > MAX_ANSWER_CHARS or len(text.split()) > MAX_ANSWER_WORDS:
        return []
    text = text.strip(_QUOTES + " ")
    prefixed = _PREFIX_RE.match(text)
    if prefixed:
        text = text[prefixed.end():].strip(_QUOTES + " ")
    if not text:
        return []
    if prefixed:  # "내 닉은 좝살떡임": the ending is grammar
        stripped = _ENDING_RE.sub("", text)
        return [stripped if len(stripped) >= 2 else text]
    stripped = _SAFE_ENDING_RE.sub("", text)
    return [text] + ([stripped] if stripped != text and len(stripped) >= 2 else [])


_TEACH_RE = re.compile(
    r"(?P<who>[가-힣]{2,4}|내|제)\s*(?:의\s*)?(?P<game>(?:이터널\s?리턴|이터널턴|이터리|터널턴|이리|이터)\s*)?"
    r"(?:이름|닉(?:네임)?)\s*(?:은|는|이|:|=)?\s*(?P<nick>[\"'“”]?[^\s\"'“”]{2,24})")
_NOT_A_NICKNAME = frozenset({"뭐임", "뭐야", "뭔데", "뭐", "몰라", "없음", "없어", "모름", "뭐더라"})


@dataclass
class Teaching:
    who: str          # as written: "이희건", "성준이", "내"
    nickname: str
    about_self: bool


def parse_nickname_teaching(text: str, context_game: bool = False) -> Teaching | None:
    """"이희건 이터널턴 이름은 由比ヶ浜結衣 이야 기억해두고 얘 전적좀 보여줘": a friend telling the bot someone's Eternal Return nickname.
    Needs the game named (or a game chat going on): "내 이름은 철수야" is just talk."""
    m = _TEACH_RE.search(text or "")
    if not m or not (m.group("game") or context_game):
        return None
    nick = m.group("nick").strip("\"'“”")
    stripped = _ENDING_RE.sub("", nick)
    nick = stripped if len(stripped) >= 2 else nick
    if nick in _NOT_A_NICKNAME or len(nick) < 2:
        return None
    who = m.group("who")
    return Teaching(who, nick, who in ("내", "제"))


def is_denial(text: str) -> bool:
    """"나 사실 이리 안함", "계정 없는데": there is no nickname to give."""
    return bool(_DENIAL_RE.search(text or ""))


@dataclass
class Pending:
    view: str
    asked_at: float
    attempts: int = 0
    about: tuple[str, int] | None = None  # the nickname asked for is a friend's (full name, id), not the asker's own


class NicknameRegistrar:
    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time, ttl_s: float = 180.0):
        self._path = path
        self._clock = clock
        self._ttl = ttl_s
        self._pending: dict[tuple[int, int], Pending] = {}

    def ask(self, channel_id: int, author_id: int, view: str, about: tuple[str, int] | None = None) -> None:
        self._pending[(channel_id, author_id)] = Pending(view, self._clock(), about=about)

    def pending(self, channel_id: int, author_id: int) -> Pending | None:
        p = self._pending.get((channel_id, author_id))
        if p is not None and self._clock() - p.asked_at > self._ttl:
            del self._pending[(channel_id, author_id)]
            return None
        return p

    def drop(self, channel_id: int, author_id: int) -> None:
        self._pending.pop((channel_id, author_id), None)

    def failed_attempt(self, channel_id: int, author_id: int) -> int:
        p = self._pending.get((channel_id, author_id))
        if p is None:
            return 0
        p.attempts += 1
        return p.attempts

    def register(self, players: ErPlayers, discord_id: int, name: str, nickname: str) -> ErPlayer:
        """Remember who this is, in memory and in er_players.json (a second registration replaces the first)."""
        old = players.for_discord(discord_id)
        aliases = old.aliases if old else ()  # what people call them stays; only the nickname is replaced
        player = ErPlayer(discord_id, name, [nickname], aliases)
        self.save(players, player)
        return player

    def save(self, players: ErPlayers, player: ErPlayer) -> None:
        players.add(player)
        self._write(player.discord_id, {"discord_id": player.discord_id, "name": player.name, "nicknames": list(player.nicknames),
                                        **({"aliases": list(player.aliases)} if player.aliases else {})})

    def forget(self, players: ErPlayers, discord_id: int) -> None:
        """No Eternal Return nickname any more."""
        players.remove(discord_id)
        self._write(discord_id, None)

    def _write(self, discord_id: int, row: dict | None) -> None:
        """Put this row in place of the one the person had (None: take that one out)."""
        if self._path is None:
            return
        rows = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else []
        rows = [r for r in rows if int(r.get("discord_id", 0)) != discord_id] + ([row] if row else [])
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self._path)
