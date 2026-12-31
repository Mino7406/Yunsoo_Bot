"""Pieces shared by the per-game helpers (LoL, Valorant, Overwatch, Warframe): cached downloads, page text, patch-note
choosing, and the watcher that announces a new patch note. Everything is keyless and every failure is a NewsError."""
import gzip
import json
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

from bot.er.charinfo import by_mode  # noqa: F401 (what the other games read their notes with)
from bot.er.news import KST, NewsError
from bot.er.patchnote import PatchRequest
from bot.games import modes
from bot.llm import Finding

TIMEOUT_S = 20
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36",
           "Accept-Language": "ko-KR,ko;q=0.9", "Accept-Encoding": "gzip"}
MAX_CACHED = 24        # downloads kept per client: the VPS has little memory


def http_text(url: str, headers: dict[str, str] | None = None, timeout: float = TIMEOUT_S) -> str:
    req = urllib.request.Request(url, headers={**HEADERS, **(headers or {})})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            if r.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
            return raw.decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError, EOFError) as e:
        raise NewsError(f"{url}: {e}") from e


MAX_IMAGE_BYTES = 2_000_000


def http_bytes(url: str) -> bytes:
    """An image (or any file) as bytes; NewsError on any failure. Capped, so one odd URL cannot fill the VPS memory."""
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            raw = r.read(MAX_IMAGE_BYTES + 1)
            if r.headers.get("Content-Encoding", "").lower() == "gzip":
                raw = gzip.decompress(raw)
    except (urllib.error.URLError, TimeoutError, OSError, EOFError) as e:
        raise NewsError(f"{url}: {e}") from e
    if len(raw) > MAX_IMAGE_BYTES:
        raise NewsError(f"{url}: image too large")
    return raw


def http_status(e: BaseException) -> int:
    """The HTTP status behind a NewsError of http_text (0 when the server never answered)."""
    cause = e.__cause__
    if isinstance(cause, urllib.error.HTTPError):
        return cause.code
    m = re.search(r"(?:HTTP Error|HTTP) (\d{3})", str(e))
    return int(m.group(1)) if m else 0


def http_error_text(e: BaseException) -> str:
    """What the server wrote with the refusal behind a NewsError of http_text ("" when there is nothing to read). It can be read once."""
    if not isinstance(e.__cause__, urllib.error.HTTPError):
        return ""
    try:
        raw = e.__cause__.read()
        return (gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw).decode("utf-8", "replace")
    except Exception:
        return ""


class Cache:
    """A small time-limited cache of loaded values (page text, parsed lists), oldest dropped first."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self._clock = clock
        self._data: dict[str, tuple[float, object]] = {}
        self._lock = threading.Lock()

    def get(self, key: str, ttl: float, load: Callable[[], object]):
        hit = self._data.get(key)
        if hit and self._clock() - hit[0] < ttl:
            return hit[1]
        value = load()
        with self._lock:                      # several pages are read at once
            self._data[key] = (self._clock(), value)
            while len(self._data) > MAX_CACHED:
                del self._data[next(iter(self._data))]
        return value


_BLOCK = {"p", "div", "li", "tr", "br", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "blockquote"}


class _Lines(HTMLParser):
    def __init__(self, heads: tuple[str, ...] = ()):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
        self.heads = heads
        self.head: list[str] | None = None        # the heading being read

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip += 1
        elif self.head is not None:
            self.head.append(" ")
        elif tag in self.heads:
            self.head = []
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "svg"):
            self.skip = max(0, self.skip - 1)
        elif self.head is not None:
            if tag in self.heads:
                title, self.head = " ".join("".join(self.head).split()), None
                self.parts.append(f"\n**{title}**\n" if title else "\n")
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            (self.parts if self.head is None else self.head).append(re.sub(r"[\s ​]+", " ", data))


def html_lines(page: str, heads: tuple[str, ...] = ()) -> list[str]:
    """The visible text of a page, one line per block. heads: the tags whose text is a heading, marked **so** (as Eternal Return's are)."""
    p = _Lines(heads)
    p.feed(page)
    return [l.strip() for l in "".join(p.parts).split("\n") if l.strip()]


@dataclass(frozen=True)
class PatchEntry:
    key: str            # stable id (a URL or a date): what "already announced" is remembered by
    title: str
    url: str
    day: date | None    # the day it was published (KST)
    extra: bool = False # what the note of the same day left out: read with it, never announced


def riot_patch_entries(page: str, base: str, title_hint: str = "패치 노트") -> list[PatchEntry]:
    """Patch-note posts from a Riot news page (LoL, Valorant): the page embeds its post list as JSON."""
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        raise NewsError("news page has no data block")
    try:
        data = json.loads(m.group(1))
    except ValueError as e:
        raise NewsError(f"bad data block: {e}") from e
    found: dict[str, PatchEntry] = {}

    def walk(x):
        if isinstance(x, dict):
            title = x.get("title")
            action = x.get("action") if isinstance(x.get("action"), dict) else None
            url = ((action or {}).get("payload") or {}).get("url") if action else None
            if isinstance(title, str) and title_hint in title and isinstance(url, str):
                stamp = (x.get("analytics") or {}).get("publishDate") if isinstance(x.get("analytics"), dict) else None
                day = None
                try:
                    day = datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(KST).date() if stamp else None
                except ValueError:
                    pass
                full = url if url.startswith("http") else base + url
                found.setdefault(full, PatchEntry(full, title.strip(), full, day))
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    walk(data)
    return sorted(found.values(), key=lambda e: e.day or date.min, reverse=True)


def pick_patch(entries: list[PatchEntry], req: PatchRequest, today: date) -> tuple[PatchEntry, bool]:
    """The patch note a request asks for: (entry, exact). Newest by default; a version (12.7) matches a number in the
    title, a date takes the nearest one, a month the newest in that month, "지난 패치" the one before the newest."""
    if not entries:
        raise NewsError("no patch notes listed")
    if req.dot is not None:
        a, b = req.dot
        for e in entries:
            m = re.search(r"(\d{1,2})[.\-](\d{1,2})", e.title + " " + e.url)
            if m and (int(m.group(1)), int(m.group(2))) == (a, b):
                return e, True
    target = req.day
    if target is None and req.dot is not None:  # not a version after all: October 29th
        target = date(today.year, req.dot[0], req.dot[1]) if 1 <= req.dot[0] <= 12 and 1 <= req.dot[1] <= 31 else None
    if target is None and req.month is not None:
        in_month = [e for e in entries if e.day and e.day.month == req.month]
        if in_month:
            return in_month[0], True
        raise NewsError(f"no patch note in month {req.month}")
    if target is not None:
        dated = [e for e in entries if e.day]
        if dated:
            best = min(dated, key=lambda e: (abs((e.day - target).days), -e.day.toordinal()))
            return best, best.day == target
    if req.previous and len(entries) > 1:
        return next((e for e in entries if e.day != entries[0].day), entries[1]), True      # not the newest one's own second part
    return entries[0], True


MIN_NOTE_CHARS = 2_000     # "the newest patch" that is but a few bug fixes: what was asked about is as likely in the one before
MAX_NOTE_CHARS = 40_000
OUTLINE_CHARS = 120
LOOK_BACK, LOOK_BACK_MODE = 3, 6                           # days of notes read for "the newest", and for the newest that changed one mode
MODE_LEFT_ALONE = "(이 패치노트에는 이 모드만 따로 바꾼 내용이 없다)"


def outline(lines: list[str]) -> list[str]:
    """A note too long to be read whole: every heading (**so**) and how the part under it begins."""
    out, room = [], 0
    for line in lines:
        if line.startswith("**"):
            room = OUTLINE_CHARS
        elif room <= 0:
            continue
        else:
            room -= len(line)
        out.append(line)
    return out


def note_findings(adapter, req: PatchRequest, today: date, asked: list[str] = ()) -> list[Finding]:
    """The official note a question is about, whole, as what an answer may rest on, each mode of the game by itself; [] when there is
    none to read (pictures only, or nothing of the day asked for). asked: the modes the question names, the only ones wanted then. When
    the note leaves such a mode alone it says so, and "the newest" is followed by the last one that did change it."""
    entries = adapter.patches()
    entry, exact = pick_patch(entries, req, today)
    if not exact:
        return []
    newest = req == PatchRequest(hotfix=req.hotfix)
    base = modes.base_of(adapter.key)
    wanted = {*asked, base} if {*asked} & {base, *modes.apart(adapter.key)} else {*asked}      # what holds for 5v5 and 6v6 alike answers for either
    out: list[Finding] = []
    days: list[date | None] = []

    def add(e: PatchEntry, mode: str, body: str) -> None:
        text = f"{e.title}\n{body}"
        out.append(Finding(text if len(text) <= MAX_NOTE_CHARS else text[:MAX_NOTE_CHARS] + "\n(뒤는 너무 길어서 잘림)", e.url, e.title, "", e.day, mode))

    def enough() -> bool:
        if any(f.mode in asked and f.mode != base and MODE_LEFT_ALONE not in f.text for f in out):
            return True
        return (not asked or base in wanted) and sum(len(f.text) for f in out) >= MIN_NOTE_CHARS
    for e in entries[entries.index(entry):]:
        part = e.day is not None and e.day == entry.day           # "13.0 패치노트 Part.2" is the same patch
        if not part and (not newest or enough() or len(set(days)) >= (LOOK_BACK_MODE if asked else LOOK_BACK)):
            break
        days.append(e.day)
        note = outline(adapter.patch_text(e)) if getattr(adapter, "wordy", False) else adapter.patch_text(e)
        parts = [(mode, body) for mode, lines in modes.sections(adapter.key, note) if (body := "\n".join(lines).strip())]
        for mode, body in parts:
            if not asked or mode in wanted:
                add(e, mode, body)
        if e is entry and parts and wanted.isdisjoint(mode for mode, _ in parts):
            for mode in asked:
                add(e, mode, MODE_LEFT_ALONE)
    return out


MAX_NEW_AGE_DAYS = 30


class FeedWatcher:
    """Spots a new patch note the moment a game's list shows it. The first round only remembers what is there."""

    def __init__(self, entries: Callable[[], list[PatchEntry]], state_path):
        self._entries = entries
        self._path = Path(state_path)
        try:
            s = json.loads(self._path.read_text(encoding="utf-8"))
            self._seen, self._seeded = dict.fromkeys(s.get("seen", [])), bool(s.get("seeded"))
        except (OSError, ValueError):
            self._seen, self._seeded = {}, False

    def _save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            # newest remembered last: trimming by name order used to drop old posts (2019 notes) and announce them again
            self._path.write_text(json.dumps({"seeded": self._seeded, "seen": list(self._seen)[-300:]}), encoding="utf-8")
        except OSError:
            pass

    def check(self) -> list[PatchEntry]:
        entries = self._entries()
        if not self._seeded:
            self._seen.update(dict.fromkeys(e.key for e in entries))
            self._seeded = True
            self._save()
            return []
        today = datetime.now(KST).date()
        # a post dated long ago is never "new" (an old note whose key fell out of the memory must not be announced again)
        fresh = (e for e in entries if e.key not in self._seen and not getattr(e, "extra", False) and (e.day is None or (today - e.day).days <= MAX_NEW_AGE_DAYS))
        return sorted(fresh, key=lambda e: e.day or date.min)

    def confirm(self, entry: PatchEntry) -> None:
        self._seen[entry.key] = None
        self._save()


def kst_text(iso: str | None) -> str:
    """"2026-11-13T14:00:00.000Z" -> "11월 13일 23:00" (KST)."""
    if not iso:
        return "?"
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone(KST)
    except ValueError:
        return "?"
    return f"{t.month}월 {t.day}일 {t.hour:02d}:{t.minute:02d}"


def until_text(iso: str | None, now: datetime | None = None) -> str:
    """How long until an ISO time: "4일 8시간 후", "35분 후" (or "지남")."""
    if not iso:
        return "?"
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return "?"
    secs = int((t - (now or datetime.now(t.tzinfo))).total_seconds())
    if secs <= 0:
        return "지남"
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"{d}일 {h}시간 후"
    if h:
        return f"{h}시간 {m}분 후"
    return f"{m}분 후"
