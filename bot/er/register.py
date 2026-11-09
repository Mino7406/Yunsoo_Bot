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
_ENDING_RE = re.compile(r"(?:이야|이에요|예요|입니다|이다|이고|임|야)$")   # after "내 닉은": plain grammar
_SAFE_ENDING_RE = re.compile(r"(?:이야|이에요|예요|입니다|이다|이고)$")      # without it only the unmistakable ones (a name may end in 임/야)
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


def is_denial(text: str) -> bool:
    """"나 사실 이리 안함", "계정 없는데": there is no nickname to give."""
    return bool(_DENIAL_RE.search(text or ""))


@dataclass
class Pending:
    view: str
    asked_at: float
    attempts: int = 0


class NicknameRegistrar:
    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time, ttl_s: float = 180.0):
        self._path = path
        self._clock = clock
        self._ttl = ttl_s
        self._pending: dict[tuple[int, int], Pending] = {}

    def ask(self, channel_id: int, author_id: int, view: str) -> None:
        self._pending[(channel_id, author_id)] = Pending(view, self._clock())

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
        player = ErPlayer(discord_id, name, [nickname])
        players.add(player)
        if self._path is not None:
            rows = json.loads(self._path.read_text(encoding="utf-8")) if self._path.exists() else []
            rows = [r for r in rows if int(r.get("discord_id", 0)) != discord_id]
            rows.append({"discord_id": discord_id, "name": name, "nicknames": [nickname]})
            tmp = self._path.with_suffix(".tmp")
            tmp.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self._path)
        return player
