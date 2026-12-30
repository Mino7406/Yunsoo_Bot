"""Whose Steam profile is whose, so that "가람 스팀 보여줘" is enough and nobody has to hand over a link. A name is looked for among
the names and nicknames people were registered under, then among the Steam nicknames of everyone on the registered people's friends
lists. Registering takes one message, for one person or for many: "스팀 등록", then on each line the names and a profile link (or
just the Steam nickname of someone on a friends list). Kept in persona_data (not in git): these are real people's accounts."""
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from bot.games import steam
from bot.games.common import http_text
from bot.games.wfprofile import ProfileError
from bot.names import forms

log = logging.getLogger(__name__)
MAX_LISTS = 15                                   # friends lists looked through for a nickname
_LINK = re.compile(r"(?:https?://)?(?:www\.)?steamcommunity\.com/(?:id|profiles)/([^/\s?#]+)\S*", re.I)
_STEAM = r"(?:스팀|[Ss]team)"
_REGISTER = re.compile(r"등록|추가|저장|기억|외워")
_INFO = r"(?:플레이\s?타임|플탐|게임\s?시간|플레이\s?시간|보유\s?게임|라이브러리|게임|시간|프로필|전적|정보|기록|계정|카드|아이디|링크|주소)"
_VERB = r"(?:보여|알려|조회|검색|찾아|확인|띄워|뽑아|출력|까봐|봐봐|봐줘|보자|궁금|ㄱㄱ|ㄱ$)"
_ASK = re.compile(rf"^\s*(?P<before>.*?)\s*{_STEAM}(?:의|은|는|이|가|을|를|도|좀)?\s*(?P<after>.*?)\s*(?:좀\s*)?{_VERB}(?P<rest>.*)$")
_NOT_ASKING = re.compile(r"수\s?있|가능|할까|될까|되나|되냐|돼\?|하지\s?마|말고|왜")
_SELF = re.compile(r"(?:내|제|나|저|나의|저의|본인)(?:\s*(?:꺼|거|것))?")
_MINE = re.compile(r"^(?:내|제|나|저)(?:[꺼거것껀건]\S{0,3}|의|는|은)?$")
# words that stand around a name in a registration, and are none
_FILLER = re.compile(rf"^(?:{_STEAM}\S*|등록\S*|추가\S*|저장\S*|기억\S*|외워\S*|친구들?(?:꺼|거|것|의)?|{_INFO}(?:은|는|이|가)?|해줘|해주셈|해|줘|좀|이거|이건|여기|그리고|또|윤수봇\S*)$")


def profile_in(typed: str) -> str | None:
    """The profile in a link, or the 17 digits Steam numbers people with. (A custom address of digits only is none: it is kept without
    the link and would be taken for a number.)"""
    m = _LINK.search(typed)
    ref = m.group(1) if m else typed.strip()
    return ref if m and not ref.isdigit() or re.fullmatch(r"7656\d{13}", ref) else None


def _key(name: str) -> str:
    return re.sub(r"\s+", "", name).casefold()


@dataclass(frozen=True)
class Entry:
    names: tuple[str, ...]                       # as written, the first one is what the person is called
    ref: str                                     # the id in the link, or a Steam nickname still to be looked up
    is_link: bool


def parse_ask(text: str) -> str | None:
    """Whose Steam record is asked for: the name, "내" for the speaker's own ("스팀 보여줘" too), None when the text does not ask."""
    if _LINK.search(text) or _NOT_ASKING.search(text) or _REGISTER.search(text):
        return None
    m = _ASK.match(text)
    if not m or len(m.group("rest")) > 12:
        return None
    before = re.sub(r"^(?:야|저기|윤수봇아?|윤수야)\s+", "", m.group("before")).strip(" ,.!~")
    after = re.sub(rf"\s*{_INFO}(?:을|를|이|가|은|는|도)?(?=\s|$)", " ", " " + m.group("after")).strip(" ,.!~")
    if before and after:                         # "가람 스팀 신작 보여줘" asks for something else
        return None
    who = before or after
    return "내" if not who or _SELF.fullmatch(who) else who


def parse_register(text: str) -> list[Entry]:
    """What a message registers. Each line (or each stretch up to a link) holds the names and then the link or the nickname."""
    links = _LINK.search(text)
    if not links and not (re.search(_STEAM, text) and _REGISTER.search(text)):
        return []
    if links and not _REGISTER.search(text) and re.search(_VERB, _LINK.sub(" ", text)):
        return []                                # a link to look at
    out = []

    def names_in(piece: str) -> list[str]:
        listed = re.search(r"\(([^()]+)\)", piece)                    # "이건 내껀데 (지우, 찌우) <link>": the names are in the brackets
        mine = [w for w in piece[:listed.start()].split() if _MINE.match(w)] if listed else []
        words = [w.strip("[]\"'“”‘’!.~") for w in re.split(r"[\s,/·:=()]+", listed.group(1) if listed else piece)]
        return ["내"] * bool(mine) + ["내" if _MINE.match(w) else w for w in words if w and not _FILLER.match(w)]
    for part in text.splitlines():
        start = 0
        for m in _LINK.finditer(part):
            names = names_in(part[start:m.start()])
            start = m.end()
            tail = re.match(r"\s*\([^()]*\)", part[start:])             # "<link> (지우, 찌우)"
            if tail:
                names, start = names + names_in(tail.group(0)), start + tail.end()
            out.append(Entry(tuple(dict.fromkeys(names)), m.group(1), True))
        if start == 0:
            m = re.match(r"\s*(?P<names>[^=:]+?)\s*[=:]\s*(?P<nick>\S.*?)\s*$", part)
            names = names_in(m.group("names")) if m else []
            if names and not _FILLER.match(m.group("nick")):
                out.append(Entry(tuple(dict.fromkeys(names)), m.group("nick"), False))
    return out


class SteamBook:
    def __init__(self, path: Path | None):
        """path None: nothing is kept on disk."""
        self._path = path
        self._data: dict[str, list[str]] = {}                          # profile -> names, the first one is what the person is called
        try:
            if path:
                self._data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass

    def register(self, names, ref: str) -> bool:
        """These names mean this profile from now on (a name belongs to one profile only). False if nothing changed."""
        names = [n for n in names if n]
        before = json.dumps(self._data, ensure_ascii=False)
        taken = {_key(n) for n in names}
        for other in [r for r in self._data if r != ref]:
            self._data[other] = [n for n in self._data[other] if _key(n) not in taken]
        kept = self._data.setdefault(ref, [])
        kept += [n for n in names if _key(n) not in {_key(k) for k in kept}]
        if json.dumps(self._data, ensure_ascii=False) == before:
            return False
        self._save()
        return True

    def _save(self) -> None:
        try:
            if self._path:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                self._path.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
        except OSError:
            log.warning("could not save %s", self._path)

    def names_of(self, ref: str) -> list[str]:
        return list(self._data.get(ref, []))

    def forget(self, ref: str) -> None:
        if self._data.pop(ref, None) is not None:
            self._save()

    def rename(self, old: str, new: str) -> None:
        """The person called this is called something else from now on."""
        if any(old in names for names in self._data.values()):
            self._data = {ref: list(dict.fromkeys(new if n == old else n for n in names)) for ref, names in self._data.items()}
            self._save()

    def people(self) -> list[list[str]]:
        """What everybody in here is called: their names, the first one is the main one."""
        return [list(names) for names in self._data.values() if names]

    def named(self, name: str) -> tuple[str, str] | None:
        """(profile, what the person is called) for a registered name."""
        for form in forms(name):
            for ref, names in self._data.items():
                if _key(form) in {_key(n) for n in names}:
                    return ref, names[0]
        return None

    def by_nickname(self, name: str, key: str, refs=(), get=http_text) -> tuple[str, str] | None:
        """(profile, nickname) of the one person with this Steam nickname among the registered people and their friends."""
        refs = list(dict.fromkeys([*self._data, *refs]))[:MAX_LISTS]
        if not key or not refs:
            return None

        def people(ref):
            try:
                return steam.circle(ref, key, get)
            except ProfileError as e:            # a friends list can be private: the others still count
                log.info("steam friends of %s: %s", ref, e.kind)
                return {}
        with ThreadPoolExecutor(max_workers=min(5, len(refs))) as pool:
            known = {sid: nick for found in pool.map(people, refs) for sid, nick in found.items()}
        for form in forms(name):
            same = [(sid, nick) for sid, nick in known.items() if _key(nick) == _key(form)]
            if len(same) == 1:
                return same[0]
        return None
