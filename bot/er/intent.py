"""Does this message really ask for Eternal Return stats, which view, and about whom?
Strict on purpose: the game name AND a stats word must both be there. Anything vaguer is just chat."""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from bot.names import SELF_BARE, SELF_OWN, SELF_WITH, find as find_name
from bot.trigger import is_called, mentions_bot, strip_invocation

BOT_NAME_PART = "윤수"  # "윤수" alone is the bot's own name, never an alias for the real 윤수

# "전적" the stats word, not the one inside "사전적 정의" ("dictionary-like") or "전적으로" ("entirely")
JEONJEOK = "(?<!사)전적(?!으로)"
_STATS_GLUE = f"{JEONJEOK}|티어|랭크|랭겜|플탐|승률|모스트|듀오|시즌"  # "이리전적" typed without a space
_GAME_RE = re.compile(rf"이터널\s?리턴|이터리|터널턴|이터(?![가-힣])|이리(?![가-힣])|이터(?=(?:{_STATS_GLUE}))|이리(?=(?:{_STATS_GLUE}))")
_VIEWS: tuple[tuple[str, re.Pattern], ...] = (  # first match wins
    ("playtime", re.compile(r"플탐|플레이\s?타임|얼마나\s?(?:했|함|한|하|쳤|해|박)|몇\s?시간|시간\s?(?:얼마|몇)")),
    ("duo", re.compile(r"듀오|같이\s?(?:한|하|많이)|함께|누구\s?(?:랑|하고|와)|파티")),
    ("characters", re.compile(r"모스트|실험체|캐릭(?:터)?\s?(?:뭐|뭘|많이|주로|잘)|뭐\s?(?:많이|주로)\s?(?:함|하|해|씀|쓰)")),
    ("cobalt", re.compile(rf"(?=.*{JEONJEOK}).*코발트", re.S)),            # only with the word 전적: "이리 일반 ㄱㄱ" is no request
    ("normal", re.compile(rf"(?=.*{JEONJEOK}).*(?:일반|노말|노멀)", re.S)),
    ("season", re.compile(r"티어|랭크|랭겜|승률|MMR|mmr|RP|평균\s?순위|시즌|등급")),
    ("recent", re.compile(rf"{JEONJEOK}|최근|방금|성적|KDA|kda|딜량|판\s?(?:어때|결과|어땠)")),
)
# without the game name (a follow-up in a game chat) only the unmistakable stats words count
_STRONG_STATS_RE = re.compile(rf"{JEONJEOK}|티어|랭크|랭겜|플탐|플레이\s?타임|모스트|듀오|승률")
_DAYS: tuple[tuple[str, re.Pattern], ...] = (
    ("2days", re.compile(r"그제|그저께")),
    ("yesterday", re.compile(r"어제|어젯")),
    ("today", re.compile(r"오늘")),
)
_SELF_RE = re.compile(rf"(?<![가-힣])(?:{SELF_WITH}|{SELF_OWN}|나|본인)(?![가-힣])")
_SELF_BARE_RE = re.compile(rf"(?<![가-힣]){SELF_BARE}(?![가-힣])")          # "나도 이리 전적 보여줘", but "내가 가람이 이리 …" is about 가람
# "you" is the bot, and the bot is 우윤수: "윤수 너 이리 전적 어때" asks about HIS stats
_YOU_RE = re.compile(r"(?<![가-힣])(?:너|니|네|넌|너의)(?![가-힣])|니가|네가|너가")
_CORRECTION_RE = re.compile(r"말고|아니고|아니라")  # "내 전적말고 성준이 전적": only what follows counts


@dataclass(frozen=True)
class ErPlayer:
    discord_id: int
    name: str
    nicknames: list[str]
    aliases: tuple[str, ...] = ()

    def words(self) -> list[str]:
        given = self.name[1:] if len(self.name) == 3 else ""
        words = [self.name, *self.nicknames, *self.aliases]
        if given and given != BOT_NAME_PART:
            words.append(given)
        return [w for w in words if len(w) >= 2]


@dataclass
class ErRequest:
    view: str
    targets: list[ErPlayer] = field(default_factory=list)
    day: str | None = None  # "today" / "yesterday" / "2days": the games of that day only
    unresolved: bool = False  # asked about someone we have no Eternal Return nickname for
    needs_speaker_nick: bool = False  # ...and that someone is the asker themself (so we can simply ask them)
    ask_about: tuple[str, int] | None = None  # ...a friend we know by name but not by nickname: (full name, Discord id), ask for it


class ErPlayers:
    def __init__(self, players: list[ErPlayer], other_names: set[str], persona_id: int | None = None,
                 people_ids: dict[str, int] | None = None, full_names: dict[int, str] | None = None):
        self._people_ids = people_ids or {}
        self._full_names = full_names or {}
        self._called: dict[int, list[str]] = {}      # what else each player is called, learned from the other games
        self._players = players
        self._persona_id = persona_id
        self._by_discord = {p.discord_id: p for p in players}
        self._other_names = other_names

    @classmethod
    def from_rows(cls, rows: list[dict], people_names: list[str], persona_id: int | None = None,
                  people_ids: dict[str, int] | None = None) -> "ErPlayers":
        players = [ErPlayer(int(r["discord_id"]), r["name"], list(r.get("nicknames", [])), tuple(r.get("aliases", [])))
                   for r in rows if r.get("nicknames")]
        mapped = {p.name for p in players}
        others: set[str] = set()
        for n in people_names:
            if n in mapped:
                continue
            others.add(n)
            if len(n) == 3 and n[1:] != BOT_NAME_PART:
                others.add(n[1:])
        full = {people_ids[n]: n for n in people_names if people_ids and n in people_ids}
        return cls(players, others, persona_id, people_ids, full)

    @classmethod
    def load(cls, path: Path, people_names: list[str], persona_id: int | None = None,
             people_ids: dict[str, int] | None = None) -> "ErPlayers":
        rows = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
        return cls.from_rows(rows, people_names, persona_id, people_ids)

    def know(self, people_ids: dict[str, int], full_names: dict[int, str]) -> None:
        """Everyone the bot knows by now, by every name they go by: also those who are only on file for another game."""
        self._people_ids, self._full_names = people_ids, full_names
        self._called = {}
        for word, discord_id in people_ids.items():
            self._called.setdefault(discord_id, []).append(word)
        self._other_names = {word for word, discord_id in people_ids.items() if discord_id not in self._by_discord}

    def players(self) -> list[ErPlayer]:
        """Everyone with an Eternal Return nickname on file (the watcher's list)."""
        return list(self._players)

    def people_ids(self) -> dict[str, int]:
        """Every friend's name, with or without a nickname on file -> Discord id."""
        return self._people_ids

    def for_discord(self, discord_id: int) -> ErPlayer | None:
        return self._by_discord.get(discord_id)

    def add(self, player: ErPlayer) -> None:
        """Learn a (new) player while running; a person already on file is replaced."""
        self._players = [p for p in self._players if p.discord_id != player.discord_id] + [player]
        self._by_discord[player.discord_id] = player
        self._other_names -= {player.name, player.name[1:]}

    def remove(self, discord_id: int) -> None:
        self._players = [p for p in self._players if p.discord_id != discord_id]
        self._by_discord.pop(discord_id, None)

    def persona(self) -> ErPlayer | None:
        """The real person the bot imitates (it speaks as him, so "you" means his stats)."""
        return self._by_discord.get(self._persona_id) if self._persona_id is not None else None

    def unmapped_person_in(self, text: str) -> tuple[str, int] | None:
        """A friend named in the text who has no Eternal Return nickname on file yet: (full name, Discord id)."""
        for token, discord_id in self._people_ids.items():
            if len(token) >= 2 and token in text and discord_id not in self._by_discord:
                return self._full_names.get(discord_id, token), discord_id
        return None

    def id_for_name(self, token: str) -> tuple[str, int] | None:
        """Who a name in a message means ("이희건", "희건이", "성준이가"): (full name, Discord id), or None if nobody by that name."""
        name = find_name((token or "").strip(), self._people_ids)
        if not name:
            return None
        return self._full_names.get(self._people_ids[name], name), self._people_ids[name]

    def owner_of(self, nickname: str) -> ErPlayer | None:
        """Who an Eternal Return nickname already belongs to (None if nobody has it on file)."""
        return next((p for p in self._players if nickname in p.nicknames), None)

    def nickname_mentioned(self, text: str) -> bool:
        """A player's Eternal Return nickname is itself proof that the talk is about the game."""
        return any(n in text for p in self._players for n in p.nicknames if len(n) >= 2)

    def mentioned(self, text: str) -> list[ErPlayer]:
        return [p for p in self._players if any(w in text for w in (*p.words(), *self._called.get(p.discord_id, ())))]

    def mentions_unmapped_person(self, text: str) -> bool:
        return any(n in text for n in self._other_names)


MAX_TARGETS = 2


def detect_er_request(text: str, speaker_id: int, players: ErPlayers, context_game: bool = False,
                      context_targets: list[ErPlayer] | None = None) -> ErRequest | None:
    called = is_called(text or "") or bool(re.match(rf"^[? ]*(?:엄윤수|우윤수|윤수봇|윤수)\s*(?:{JEONJEOK}|이터널리턴|플탐)", text or ""))  # "윤수씨 플탐도 알아봐줘" / "윤수 이리 전적 보여줘": about the one spoken to
    text = strip_invocation(text or "")
    named_game = bool(_GAME_RE.search(text)) or players.nickname_mentioned(text)
    if not named_game and not (context_game and _STRONG_STATS_RE.search(text)):
        return None
    view = next((name for name, rx in _VIEWS if rx.search(text)), None)
    if view is None:
        return None
    day = next((name for name, rx in _DAYS if rx.search(text)), None)
    corr = _CORRECTION_RE.search(text)
    focus = text[corr.end():] if corr else text  # after "말고" only the corrected request counts
    named = players.mentioned(focus)
    asks_you = bool(_YOU_RE.search(focus))
    wants_self = bool(_SELF_RE.search(focus) or not named and _SELF_BARE_RE.search(focus))
    if not named and players.mentions_unmapped_person(focus):
        return ErRequest(view, [], day=day, unresolved=True, ask_about=players.unmapped_person_in(focus))
    targets = list(named)
    if not named and not asks_you and not wants_self:
        if called:
            asks_you = True                        # the stats of whoever is being spoken to
        elif context_targets:
            targets = list(context_targets)        # a follow-up about whoever the chat was just on
    if asks_you:
        persona = players.persona()
        if persona is None and not targets:
            return ErRequest(view, [], day=day, unresolved=True)
        if persona is not None and persona not in targets:
            targets.append(persona)
    if wants_self or not targets:
        me = players.for_discord(speaker_id)
        if me is None and not targets:
            return ErRequest(view, [], day=day, unresolved=True, needs_speaker_nick=True)
        if me is not None and me not in targets:
            targets.insert(0, me)
    return ErRequest(view, targets[:MAX_TARGETS], day=day)
