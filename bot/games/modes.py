"""The modes of a game that are practically games of their own (5v5 and 6v6, the Rift and ARAM), and which one a part of a patch note,
a question or an answer is about. A note is cut into its modes before anybody reads it, so a change is never told for the wrong one."""
import re
from dataclasses import dataclass, field

NOTE_ENDS = re.compile(r"관련 글")                 # under it: what other notes are about


@dataclass(frozen=True)
class Modes:
    base: str                                     # what the parts that name no mode are about
    kinds: tuple[tuple[str, str], ...]            # (label, how headings and people call it), the longer name first
    base_said: str = r"(?!)"                      # how people call the base
    inside: dict[str, str] = field(default_factory=dict)   # mode -> headings that only divide its own part
    apart: tuple[str, ...] = ()                   # the modes the base holds for alike: told side by side when a question names none


_OW_ROLES = r"(?:돌격|공격|지원)(?: 영웅)?"
GAMES = {
    "overwatch": Modes("5대5·6대6 공통", (("5대5", r"(?<!\d)5\s?(?:대|ㄷ|vs?|:)\s?5(?!\d)|오대오"), ("6대6", r"(?<!\d)6\s?(?:대|ㄷ|vs?|:)\s?6(?!\d)|육대육"), ("스타디움", r"스타디움")),
                       inside={m: _OW_ROLES for m in ("5대5", "6대6", "스타디움")}, apart=("5대5", "6대6")),
    "lol": Modes("소환사의 협곡", (("클래식", r"클래식"), ("아수라장", r"(?:(?:무작위 총력전|칼바람)\s?:?\s?)?아수라장"), ("칼바람", r"무작위 총력전|칼바람(?: 나락)?"),
                             ("아레나", r"아레나"), ("우르프", r"U\.?R\.?F\.?|우르프"), ("돌격전", r"돌격전"), ("초토화 봇", r"초토화 봇")), r"(?:소환사의\s?)?협곡|솔랭|자랭|랭크"),
    "valorant": Modes("일반 게임", (("특수 모드", r"모드 업데이트|건틀릿|스파이크 돌격|데스매치|신속 플레이|에스컬레이션|복제"), ("콘솔", r"콘솔")), r"경쟁전|일반전",
                      inside={"콘솔": r"(?!전체 플랫폼|PC ).*"}),
    "eternal_return": Modes("루미아 섬", (("코발트", r"코발트(?: 프로토콜)?"), ("럼블 아웃", r"럼블 ?아웃|럼블"), ("론울프", r"론 ?울프")), r"루미아(?: 섬)?|랭크|일반"),
}


LOL_QUEUES = {                                    # mode -> Riot's queue numbers and what a card calls them
    "소환사의 협곡": {420: "솔로랭크", 440: "자유랭크", 400: "일반", 430: "일반", 480: "신속 대전", 490: "빠른 대전", 700: "격전"},
    "칼바람": {450: "칼바람", 720: "칼바람 격전"},
    "칼바람 아수라장": dict.fromkeys((2400, 2401, 2403, 2405, 2410, 2450), "아수라장"),
    "아레나": dict.fromkeys((1700, 1710, 1750), "아레나"),
    "클래식": dict.fromkeys(range(4300, 4322), "클래식"),
    "우르프": dict.fromkeys((900, 1900), "우르프"),
    "돌격전": dict.fromkeys(range(2300, 2306), "돌격전"),
}


def named(game: str, text: str) -> list[str]:
    """The modes a text names, each once."""
    g, found = GAMES.get(game), []
    for label, called in (*g.kinds, (g.base, g.base_said)) if g else ():
        rest = re.sub(called, " ", text, flags=re.I)
        if rest != text:
            found.append(label)
            text = rest                           # "칼바람 아수라장" is not 칼바람 as well
    return found


def unnamed(game: str, text: str) -> str:
    """The text without the names of its modes: the 5 of "5대5" is no figure."""
    for _, called in GAMES[game].kinds if game in GAMES else ():
        text = re.sub(called, " ", text, flags=re.I)
    return text


def base_of(game: str) -> str:
    return GAMES[game].base if game in GAMES else ""


def apart(game: str) -> tuple[str, ...]:
    return GAMES[game].apart if game in GAMES else ()


_TOLD_FOR = re.compile(r"\[.+ 에서 .+ / (.+)\]")            # the head over what a note says about somebody in one mode


def in_facts(game: str, facts: list[str]) -> dict[str, str]:
    """The facts about a hero by the mode they hold for: what stands under no head of a mode is the base's."""
    mode, out = base_of(game), {}
    for line in "\n".join(facts).split("\n"):
        if line.startswith("[") and line.endswith("]"):
            head = _TOLD_FOR.fullmatch(line)
            mode = head.group(1) if head else base_of(game)
        out[mode] = f"{out.get(mode, '')}\n{line}"
    return out


def sections(game: str, lines: list[str]) -> list[tuple[str, list[str]]]:
    """A note by mode, each with all of its lines, in the order they first come up. Headings are the lines in **...**."""
    g = GAMES.get(game)
    if g is None:
        return [("", lines)]
    mode, out = g.base, {}
    for line in lines:
        head = re.fullmatch(r"\*\*\s*(.+?)\s*\*\*", line)
        if head:
            title = head.group(1)
            if NOTE_ENDS.fullmatch(title):
                break
            found = [m for m in named(game, title) if m != g.base]
            if found:
                mode = found[0] if len(found) == 1 else g.base
            elif not re.fullmatch(g.inside.get(mode, r"(?!)"), title):
                mode = g.base
        out.setdefault(mode, []).append(line)
    return [(m, part) for m, part in out.items() if any(not l.startswith("**") for l in part)]
