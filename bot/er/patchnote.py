"""Eternal Return patch notes on request: "이리 패치노트 보여줘" gives the link to the newest, "이리 10월 15일 패치노트"
the one closest to that date (a patch version like "12.5 패치노트" works too). Only the title and the official link are sent."""
import json
import re
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from bot.er.intent import _GAME_RE
from bot.er.news import KST, NewsError, OfficialNews, Post

MAX_PAGES = 12          # 15 posts a page: a few years back, never an endless crawl
LIST_TTL_S = 600

_PATCH_RE = re.compile(r"패치\s?노트|패치\s?내용|패치\s?내역|업데이트\s?(?:내용|내역|노트)|업뎃\s?(?:내용|내역|노트)")
_OTHER_GAME_RE = re.compile(r"워프레임|와프레임|레후레임|워프(?![가-힣])|와프(?![가-힣])|오버워치|옵치|롤(?![가-힣])|발로란트|리그\s?오브")
_HOTFIX_RE = re.compile(r"핫\s?픽스")
_FULL_DATE = re.compile(r"(20\d{2})\s*[.\-/년]\s*(\d{1,2})\s*[.\-/월]\s*(\d{1,2})")
_KOR_DATE = re.compile(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일?")
_SLASH_DATE = re.compile(r"(?<![\d.])(\d{1,2})\s*/\s*(\d{1,2})(?![\d/])")
_DOT = re.compile(r"(?<![\d.])(\d{1,2})\.(\d{1,2})(?![\d.]|\s*[월일])")  # "12.7" (a version) or "10.29" (a date): decided later
_MONTH_ONLY = re.compile(r"(?<!\d)(\d{1,2})\s*월(?!\s*\d)")
_REL = (
    (re.compile(r"그제|그저께"), -2), (re.compile(r"어제|어젯"), -1), (re.compile(r"오늘"), 0),
    (re.compile(r"지난\s?주|저번\s?주"), -7), (re.compile(r"지난\s?달|저번\s?달"), -30),
)
_PREVIOUS = re.compile(r"지난\s?(?:패치|거|번)|저번\s?(?:패치|거|번)|이전\s?(?:패치|거)|전\s?패치|직전")
_TITLE_DATE = re.compile(r"(20\d{2})\.(\d{2})\.(\d{2})")
_VERSION = re.compile(r"(\d{1,2})\.(\d{1,2})([a-z]?)")


@dataclass(frozen=True)
class PatchRequest:
    day: date | None = None             # a date was named (or implied: 어제)
    month: int | None = None            # only a month was named
    dot: tuple[int, int] | None = None  # "12.7": a patch version or a month.day, whichever the list says
    previous: bool = False              # "지난 패치"
    hotfix: bool = False                # hotfix notes wanted too


def detect_patch_request(text: str, context_game: bool = False, today: date | None = None, other_game: bool = False) -> PatchRequest | None:
    """A patch-note request for Eternal Return. Needs "패치노트" and the game (or a game chat without another game named).
    `other_game`: the message names another game the bot knows (Zenless Zone Zero, MapleStory ...)."""
    if not _PATCH_RE.search(text):
        return None
    named = bool(_GAME_RE.search(text) or re.search(r"(?:이리|이터)(?=패치)", text))  # "이리패치노트": typed without spaces
    if (other_game or _OTHER_GAME_RE.search(text)) and not named:
        return None
    if not (named or context_game):
        return None
    return parse_patch_request(text, today or datetime.now(KST).date())


def parse_patch_request(text: str, today: date) -> PatchRequest:
    """Which patch note a message asks for (a date, a month, a version like 12.7, "지난 패치"), once it is known to be
    a patch-note request for some game."""
    day = month = dot = None
    if m := _FULL_DATE.search(text):
        day = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    elif m := _KOR_DATE.search(text):
        day = _nearest_year(int(m.group(1)), int(m.group(2)), today)
    elif m := _SLASH_DATE.search(text):
        day = _nearest_year(int(m.group(1)), int(m.group(2)), today)
    elif m := _DOT.search(text):
        dot = (int(m.group(1)), int(m.group(2)))
    elif m := _MONTH_ONLY.search(text):
        month = int(m.group(1)) if 1 <= int(m.group(1)) <= 12 else None
    if day is None and dot is None and month is None:
        for rx, offset in _REL:
            if rx.search(text):
                day = today + timedelta(days=offset)
                break
    return PatchRequest(day=day, month=month, dot=dot, previous=bool(_PREVIOUS.search(text)), hotfix=bool(_HOTFIX_RE.search(text)))


def parse_day(text: str, today: date) -> date | None:
    """A calendar day named in a message: 2026.10.15 / 10월 15일 / 10/15 / 어제 / 그제 / 지난주."""
    if m := _FULL_DATE.search(text):
        return _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    if m := _KOR_DATE.search(text) or _SLASH_DATE.search(text):
        return _nearest_year(int(m.group(1)), int(m.group(2)), today)
    for rx, offset in _REL:
        if rx.search(text):
            return today + timedelta(days=offset)
    return None


def _safe_date(y: int, m: int, d: int) -> date | None:
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _nearest_year(m: int, d: int, today: date) -> date | None:
    """"10월 15일" with no year: this year, unless that is still ahead (notes appear a few days early, then it is last year's)."""
    cand = _safe_date(today.year, m, d)
    if cand is None:
        return None
    return cand if cand <= today + timedelta(days=7) else _safe_date(today.year - 1, m, d)


def patch_day(post: Post) -> date:
    """The day a patch went live: the date in its title ("2026.10.29 - 12.7 패치노트"), else the day it was posted."""
    m = _TITLE_DATE.search(post.title)
    if m:
        d = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            return d
    return post.day


@dataclass(frozen=True)
class PatchResult:
    post: Post
    day: date
    exact: bool         # False: nothing on the asked date, this is the closest one
    messages: list[str]
    parts: tuple[Post, ...] = ()   # every part of a multi-part patch note (Part.1, Part.2 ...), in order; empty = just `post`


class PatchNotes:
    def __init__(self, news: OfficialNews, clock=time.time):
        self._news = news
        self._clock = clock
        self._pages: dict[int, tuple[float, list[Post]]] = {}

    def _page(self, n: int) -> list[Post]:
        hit = self._pages.get(n)
        if hit and self._clock() - hit[0] < LIST_TTL_S:
            return hit[1]
        posts = self._news.posts("patchnote", n)
        self._pages[n] = (self._clock(), posts)
        return posts

    def _candidates(self, req: PatchRequest, want_back_to: date | None) -> list[Post]:
        """Posts newest first; walks back page by page only as far as the question needs."""
        out: list[Post] = []
        for n in range(1, MAX_PAGES + 1):
            page = self._page(n)
            if not page:
                break
            out += [p for p in page if req.hotfix or "패치노트" in p.title]
            if want_back_to is None or (out and patch_day(out[-1]) <= want_back_to):
                break
        out.sort(key=patch_day, reverse=True)
        return out

    def lookup(self, req: PatchRequest, today: date | None = None) -> PatchResult:
        today = today or datetime.now(KST).date()
        target = req.day
        exact = True
        if req.dot is not None:  # "12.7": a patch version if the list has one, else October 29th
            wanted = f"{req.dot[0]}.{req.dot[1]}"
            posts = self._candidates(req, None)
            by_version = [p for p in posts if _version_of(p) == wanted]
            if not by_version:
                posts = self._candidates(req, date(today.year - 2, 1, 1))
                by_version = [p for p in posts if _version_of(p) == wanted]
            if by_version:
                return self._result(by_version[0], True, posts)
            target = _nearest_year(req.dot[0], req.dot[1], today)
        if target is None and req.month is not None:
            posts = self._candidates(req, date(today.year - 1, req.month, 1))
            in_month = [p for p in posts if patch_day(p).month == req.month]
            if not in_month:
                raise NewsError(f"no patch note in month {req.month}")
            return self._result(in_month[0], True, posts)
        if target is None:
            posts = self._candidates(replace(req, hotfix=True), None)  # "the newest" includes a hotfix posted after the last patch
            if not posts:
                raise NewsError("no patch notes listed")
            pick = posts[1] if req.previous and len(posts) > 1 else posts[0]
            return self._result(pick, True, posts)
        posts = self._candidates(req, target - timedelta(days=45))
        if not posts:
            raise NewsError("no patch notes listed")
        best = min(posts, key=lambda p: (abs((patch_day(p) - target).days), -patch_day(p).toordinal()))
        exact = patch_day(best) == target
        return self._result(best, exact, posts)

    def newest(self) -> list[Post]:
        """The first page of patch notes and hotfixes, newest first."""
        return self._candidates(PatchRequest(hotfix=True), None)

    def text(self, post_id: int) -> str:
        return self._news.text(post_id)

    def recent(self, n: int = 2) -> list[tuple[Post, str]]:
        """The text of the newest `n` regular patch notes (cached by the news client), newest first."""
        out = []
        for post in self._candidates(PatchRequest(), None)[:n]:
            try:
                out.append((post, self._news.text(post.id)))
            except NewsError:
                continue
        return out

    def _result(self, post: Post, exact: bool, pool: list[Post] | None = None) -> PatchResult:
        parts = _parts_of(post, pool or [])
        return PatchResult(post, patch_day(post), exact, [f"**{p.title}**\n{p.url}" for p in parts], tuple(parts))  # just the links: Discord shows the previews


_PART_RE = re.compile(r"^(?P<head>.*?)\s*Part\.?\s*(?P<n>\d+)", re.I)


def _parts_of(post: Post, pool: list[Post]) -> list[Post]:
    """A big patch is posted as "13.0 패치노트 Part.1 - 메인", "Part.2 ...", "Part.3 ...": the whole set, in order. A normal note is just itself."""
    m = _PART_RE.match(post.title)
    if not m:
        return [post]
    head, day = m.group("head"), patch_day(post)
    group = {post.id: (int(m.group("n")), post)}
    for p in pool:
        pm = _PART_RE.match(p.title)
        if pm and pm.group("head") == head and patch_day(p) == day:
            group[p.id] = (int(pm.group("n")), p)
    return [p for _, p in sorted(group.values(), key=lambda t: t[0])]


def _version_of(post: Post) -> str | None:
    """"12.7" for "2026.10.29 - 12.7 패치노트"; hotfixes ("12.5a 핫픽스") carry the letter ("12.5a")."""
    title = _TITLE_DATE.sub("", post.title)
    m = _VERSION.search(title)
    return f"{m.group(1)}.{m.group(2)}{m.group(3)}" if m else None


class PatchWatcher:
    """Spots a patch note (or hotfix note) the moment the official board lists it. The very first round only remembers
    what is already there, so a fresh install or a restart never repeats old posts."""

    def __init__(self, news: OfficialNews, state_path):
        self._news = news
        self._path = Path(state_path)
        try:
            s = json.loads(self._path.read_text(encoding="utf-8"))
            self._seen, self._seeded = dict.fromkeys(s.get("seen", [])), bool(s.get("seeded"))
        except (OSError, ValueError):
            self._seen, self._seeded = {}, False

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            self._path.write_text(json.dumps({"seeded": self._seeded, "seen": list(self._seen)[-300:]}), encoding="utf-8")
        except OSError:
            pass

    def check(self) -> list[Post]:
        """Posts not announced yet, oldest first (call confirm() for each after it is posted)."""
        posts = self._news.posts("patchnote", 1)
        if not self._seeded:
            self._seen.update(dict.fromkeys(p.id for p in posts))
            self._seeded = True
            self._save()
            return []
        return sorted((p for p in posts if p.id not in self._seen), key=lambda p: p.created)

    def confirm(self, post: Post) -> None:
        self._seen[post.id] = None
        self._save()
