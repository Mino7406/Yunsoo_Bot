"""The Eternal Return minor gallery on DCinside (id=bser): coupon codes often show up there a few minutes before
they reach anyone else. Anything found here is unconfirmed (anybody can post, and a code can be fake), so it is
announced as a tip, never as official. The gallery's pinned "쿠폰 모음집" notice is re-read too, since its admins edit it."""
import html
import io
import re
from collections.abc import Callable
from dataclasses import dataclass
from html.parser import HTMLParser

import certifi
import pycurl

from bot.er.news import NewsError

BASE = "https://gall.dcinside.com"
GALLERY = "bser"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; YunsooBot/1.0)",
           "Accept-Language": "ko-KR,ko;q=0.9", "Referer": f"{BASE}/mgallery/board/lists/?id={GALLERY}"}
TIMEOUT_S = 15
_TITLE_HINT = re.compile(r"쿠폰|쿠번|쿠뽕|코드")
_ROW = re.compile(r'(<tr class="ub-content[^>]*>)(.*?)</tr>', re.S)
_COUNT = re.compile(r'class="gall_count">\s*([\d,]+)')
_RECS = re.compile(r'class="gall_recommend">\s*(-?[\d,]+)')
_REPLIES = re.compile(r'class="reply_num"[^>]*>\s*\[?(\d+)')
_WHEN = re.compile(r'class="gall_date"[^>]*title="([^"]*)"')


def _num(m) -> int:
    return int(m.group(1).replace(",", "")) if m else 0


_ATTR_NO = re.compile(r'data-no="(\d+)"')
_ATTR_TYPE = re.compile(r'data-type="([^"]*)"')
_TITLE = re.compile(r'<td class="gall_tit[^>]*>\s*<a [^>]*>(.*?)</a>', re.S)
_URL = re.compile(r"https?://\S+")
# "쿠폰 코드 : ABC123", "쿠번 ABC123", "코드는 ABC123" (the code has to sit right after the word)
_NEAR = re.compile(r"(?:쿠폰\s*코드|쿠폰\s*번호|쿠번|쿠폰|(?<!디스)코드|번호)\s*(?:는|은|:|：|-|=|)\s*[`'\"“‘(\[]?\s*([A-Za-z0-9][A-Za-z0-9\-]{5,39})(?![A-Za-z0-9\-])")
# a bare code on its own line followed by what it gives ("newplayerboost" / "구성품 - 5000 A-COIN")
_BARE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9\-]{5,39})$")
_GIVES = re.compile(r"^(?:구성품|보상|리워드|지급)\s*[:：\-]\s*(.+)$")
_UNTIL = re.compile(r"^(?:기한|기간|유효\s*기간)\s*[:：\-]\s*(.+)$")
_STOP = {"http", "https", "youtube", "discord", "twitter", "dcinside", "naver"}


@dataclass(frozen=True)
class GalleryRow:
    no: int
    title: str
    kind: str  # "icon_notice" / "icon_pic" / "icon_txt" ...
    views: int = 0
    recs: int = 0
    replies: int = 0
    when: str = ""  # "2026-11-09 16:35:39"

    @property
    def is_notice(self) -> bool:
        return self.kind == "icon_notice"


def _http_get(path: str) -> str:
    """Cloudflare in front of DCinside answers urllib (HTTP/1.1 only) with a 403 check page since the end of 2026, and httpx with
    HTTP/2 too. libcurl, which speaks HTTP/2, is let through."""
    body = io.BytesIO()
    c = pycurl.Curl()
    try:
        c.setopt(c.URL, BASE + path)
        c.setopt(c.HTTPHEADER, [f"{k}: {v}" for k, v in HEADERS.items()])
        c.setopt(c.HTTP_VERSION, c.CURL_HTTP_VERSION_2TLS)
        c.setopt(c.ACCEPT_ENCODING, "gzip")  # ~48 KB on the wire instead of ~236 KB, every 45 seconds
        c.setopt(c.FOLLOWLOCATION, True)
        c.setopt(c.MAXREDIRS, 5)
        c.setopt(c.CAINFO, certifi.where())
        c.setopt(c.TIMEOUT, TIMEOUT_S)
        c.setopt(c.NOSIGNAL, True)  # it runs in worker threads
        c.setopt(c.WRITEDATA, body)
        c.perform()
        status = c.getinfo(c.RESPONSE_CODE)
    except pycurl.error as e:
        raise NewsError(f"dcinside: {e.args[-1]}") from e
    finally:
        c.close()
    if status != 200:
        raise NewsError(f"dcinside: HTTP {status}")
    return body.getvalue().decode("utf-8", "replace")


def parse_rows(page: str) -> list[GalleryRow]:
    rows = []
    for m in _ROW.finditer(page):
        no, kind, t = _ATTR_NO.search(m.group(1)), _ATTR_TYPE.search(m.group(1)), _TITLE.search(m.group(2))
        if not no or not t:
            continue
        title = html.unescape(re.sub(r"<[^>]+>", "", t.group(1))).strip()
        body = m.group(2)
        views, recs = _COUNT.search(body), _RECS.search(body)
        replies, when = _REPLIES.search(body), _WHEN.search(body)
        rows.append(GalleryRow(int(no.group(1)), title, kind.group(1) if kind else "",
                               _num(views), _num(recs), _num(replies), when.group(1) if when else ""))
    return rows


class _PostText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.done = False
        self.skip = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        if self.depth == 0:
            if tag == "div" and "write_div" in (dict(attrs).get("class") or "").split():
                self.depth = 1
            return
        if tag in ("script", "style", "noscript"):
            self.skip += 1
        elif tag == "div":
            self.depth += 1
            self.parts.append("\n")
        elif tag in ("p", "br", "li", "tr"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.done or self.depth == 0:
            return
        if tag in ("script", "style", "noscript"):
            self.skip = max(0, self.skip - 1)
        elif tag == "div":
            self.depth -= 1
            if self.depth == 0:
                self.done = True
        elif tag in ("p", "li", "tr"):
            self.parts.append("\n")

    def handle_data(self, data):
        if self.depth and not self.skip and not self.done:
            self.parts.append(data.replace(" ", " ").replace("​", ""))


MAX_BODY_CHARS = 40_000  # a coupon code is near the top; parsing a whole 300 KB page is slow on a small CPU


def post_text(page: str) -> str:
    start = page.find('class="write_div"')
    if start < 0:
        start = page.find("write_div")
    if start < 0:
        return ""
    p = _PostText()
    p.feed(page[max(0, start - 80):start + MAX_BODY_CHARS])
    lines = [re.sub(r"[ \t]+", " ", l).strip() for l in "".join(p.parts).split("\n")]
    return "\n".join(l for l in lines if l)


def extract_codes(text: str) -> list[tuple[str, str | None, str | None]]:
    """(code, reward, expiry) for every coupon code in a gallery post. Strict: a token only counts right after a
    coupon word, or as a bare line followed by a reward line."""
    text = _URL.sub(" ", text)
    lines = text.split("\n")
    out: list[tuple[str, str | None, str | None]] = []
    seen: set[str] = set()

    def add(code: str, i: int):
        if code.lower() in _STOP or not re.search(r"[A-Za-z]", code) or code.upper() in seen:
            return
        seen.add(code.upper())
        reward = expiry = None
        for l in lines[i:i + 4]:
            reward = reward or (m.group(1) if (m := _GIVES.match(l)) else None)
            expiry = expiry or (m.group(1) if (m := _UNTIL.match(l)) else None)
            if l.startswith(("쿠폰 리워드", "쿠폰리워드")):
                reward = reward or l.split(":", 1)[-1].split("：", 1)[-1].strip()
            if "유효 기간" in l and expiry is None:
                expiry = l.split(":", 1)[-1].split("：", 1)[-1].strip()
        out.append((code, reward, expiry))

    for i, line in enumerate(lines):
        bare = _BARE.match(line)
        if bare and i + 1 < len(lines) and (_GIVES.match(lines[i + 1]) or _UNTIL.match(lines[i + 1])):
            add(bare.group(1), i + 1)
            continue
        for m in _NEAR.finditer(line):
            add(m.group(1), i)
    return out[:6]


class DcGallery:
    def __init__(self, get: Callable[[str], str] | None = None, gallery_id: str = GALLERY):
        self._get = get or _http_get
        self._id = gallery_id

    def rows(self, recommended: bool = False, page: int = 1) -> list[GalleryRow]:
        """One list page: the newest posts, or the 개념글 (posts that got enough recommendations)."""
        extra = "&exception_mode=recommend" if recommended else ""
        rows = parse_rows(self._get(f"/mgallery/board/lists/?id={self._id}&page={page}{extra}"))
        if not rows:
            raise NewsError("dcinside: no rows (blocked or layout changed)")
        return rows

    def text(self, no: int) -> str:
        return post_text(self._get(f"/mgallery/board/view/?id={self._id}&no={no}"))


def is_coupon_title(title: str) -> bool:
    return bool(_TITLE_HINT.search(title))
