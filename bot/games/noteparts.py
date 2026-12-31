"""The parts of a game's official update notes that are about what a question names. MapleStory's say who gets into a new region and when
a boss comes, months before a wiki does; but one of them is as long as a book, so only the parts asked about are read out."""
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from bot.gameinfo import GAMES
from bot.games.common import PatchEntry
from bot.llm import Finding

log = logging.getLogger("yunsoo.noteparts")

LOOK = 10                    # notes looked through: some four months of them
MAX_PARTS = 4
HEAD_CHARS, PART_CHARS = 2_000, 4_500
RARE = 0.12                  # a word that more of the parts than this have in them says nothing about which one is meant
# what no update note tells: what a thing goes for today, and what players think of it
_ELSEWHERE_RE = re.compile(r"시세|가격|얼마에|티어|메타|공략|추천|빌드|세팅|셋팅|국룰|효율|어떰|어때|어떤가|좋[은음아냐]|[쎈쎔센셈]\s?(?:거|건|가)|제일|젤|가장|순위")
# words of asking, and words that are all over a note: neither is the thing that is asked about
_ASKING_RE = re.compile(
    r"(?:들어가|나오|나옴|나왔|나와|얻|깨[려는야]|잡[으는아]|가[려는야]|하[려는야]|해야|해[서도]|되[는려]|돼|걸[리려림]|열[리려]|필요|알려|말해|설명|정리|있|없|됨|됐|함|했|맞|"
    r"쓰[는면]|바뀌|바뀐|바뀜|추가|삭제|변경|달라|드랍|드롭|너프|버프|상향|하향|패치|업뎃|업데이트|이번|최신|최근|지금|요즘|새로|신규|"
    r"뭐|뭔|뭘|무슨|어느|어떤|어떻|어디|언제|어케|누구|누가|얼마|몇|왜|윤수|근데|그럼|그거|이거|저거|혹시|진짜|"
    r"이벤트|퀘스트|보스|스킬|캐릭터|레벨|아이템|지역|몬스터|보상|메소|조건|입장|방법|게임|내용|정보|공지|시간|기간|직업|"
    r"\d+(?:렙|레벨|월|일|주|시)?$)")
_PARTICLE_RE = re.compile(r"(?:이랑|에서|으로|까지|부터|하고|인데|이냐|이임|은|는|이|가|을|를|에|의|로|도|랑|만|임|냐)$")
_HEAD_RE = re.compile(r"\*\*(.+)\*\*")


def _flat(text: str) -> str:
    return re.sub(r"[^0-9a-z가-힣]", "", text.lower())       # "울티마폴리스" is 울티마 폴리스


def cut(lines: list[str]) -> list[tuple[str, list[str]]]:
    """A note by its headings (the lines in **...**)."""
    out: list[tuple[str, list[str]]] = []
    for line in lines:
        head = _HEAD_RE.fullmatch(line)
        if head:
            out.append((head.group(1), []))
        elif out:
            out[-1][1].append(line)
    return out


def _named(game: str, question: str) -> list[list[str]]:
    """The words that may name something, each with the ways it may be written in the note, the likeliest first."""
    for k in sorted(GAMES[game].keywords if game in GAMES else (), key=len, reverse=True):
        question = re.sub(rf"(?<![가-힣A-Za-z]){re.escape(k)}(?:은|는|이|가|에서|에|의|도)?(?![가-힣A-Za-z])", " ", question, flags=re.I)
    words = [w for w in re.findall(r"[0-9A-Za-z가-힣]+", question) if not _ASKING_RE.match(w)]
    return [[f for f in dict.fromkeys((_flat(w), _flat(_PARTICLE_RE.sub("", w)))) if len(f) > 1] for w in words]


def _excerpt(lines: list[str], words: list[str], whole: bool) -> str:
    """What a part says around the words, and how it begins (more of that when the part itself is about them: whole)."""
    begin, size = set(), 0
    for i, line in enumerate(lines):
        size += len(line)
        if size > HEAD_CHARS or not whole and i > 2:
            break
        begin.add(i)
    near = {j for i, line in enumerate(lines) if any(w in _flat(line) for w in words) for j in range(max(0, i - 3), min(len(lines), i + 13))}
    out, last, size = [], -1, 0
    for i in sorted(begin | near):
        size += len(lines[i])
        if size > PART_CHARS:
            break
        out += ["(중간 생략)"] * (i != last + 1) + [lines[i]]
        last = i
    return "\n".join(out)


def note_parts(adapter, question: str) -> list[Finding]:
    """What the recent notes say about the thing the question names, the closest part first; [] when they do not speak of it."""
    named = [] if _ELSEWHERE_RE.search(question) else _named(adapter.key, question)
    if not any(named):
        return []
    entries: list[PatchEntry] = adapter.patches()[:LOOK]

    def read(e: PatchEntry) -> list[tuple[str, list[str]]]:
        try:
            return cut(adapter.patch_text(e))
        except Exception as x:
            log.warning("note %s not readable: %s", e.url, x)
            return []
    with ThreadPoolExecutor(4) as pool:
        parts = [(e, head, lines, _flat(head), _flat(" ".join(lines))) for e, cuts in zip(entries, pool.map(read, entries)) for head, lines in cuts]
    words: dict[str, tuple[float, float]] = {}               # word -> what it counts in a heading and in the text under one
    for forms in named:
        w = next((f for f in forms if any(f in head for _, _, _, head, _ in parts)), None) or next((f for f in forms if any(f in p[4] for p in parts)), None)
        if w is not None:
            often = sum(w in head or w in body for _, _, _, head, body in parts)
            weight = 1 / often ** 0.5
            words[w] = (3 * weight, weight if often <= max(3, RARE * len(parts)) else 0)
    scored = [(sum(h if w in head else b if w in body else 0 for w, (h, b) in words.items()), p) for p in parts for _, _, _, head, body in (p,)]
    best = max((s for s, _ in scored), default=0)
    if not best:
        return []
    top = sorted((x for x in scored if x[0] > 0.6 * best), key=lambda x: -x[0])[:MAX_PARTS]       # (of two alike the newer one stays first)
    log.info("notes on %s: %s", list(words), [f"{e.day} {title}" for _, (e, title, *_) in top])
    return [Finding(f"{e.title}\n**{title}**\n{_excerpt(lines, list(words), any(w in head for w in words))}", e.url, e.title, "", e.day)
            for _, (e, title, lines, head, _) in top]


def notes_of(adapters):
    """(game, question) -> the parts, for the games whose notes tell more than numbers."""
    by_key = {a.key: a for a in adapters if getattr(a, "wordy", False)}
    return lambda game, question: note_parts(by_key[game], question) if game in by_key else []
