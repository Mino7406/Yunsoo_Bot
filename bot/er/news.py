"""The official Eternal Return news board (playeternalreturn.com): the public list API plus the article pages.
Keyless. Every failure is a NewsError, so callers can shrug and try again later."""
import gzip
import json
import re
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

BASE = "https://playeternalreturn.com"
HEADERS = {"User-Agent": "Mozilla/5.0", "Cookie": "locale=ko_KR", "Accept-Language": "ko-KR,ko;q=0.9",
           "Accept-Encoding": "gzip"}  # gzip: the polling runs all day on a small VPS, so keep every transfer small
TIMEOUT_S = 15
KST = timezone(timedelta(hours=9))
LOCALE = "ko_KR"
MAX_CACHED_ARTICLES = 12


class NewsError(Exception):
    pass


@dataclass(frozen=True)
class Post:
    id: int
    title: str
    summary: str
    created: datetime  # aware, UTC
    category: str      # "patchnote" / "event" / "news" ...
    url: str

    @property
    def day(self):
        """The calendar day (KST) it was posted."""
        return self.created.astimezone(KST).date()


def read_body(response) -> str:
    raw = response.read()
    if response.headers.get("Content-Encoding", "").lower() == "gzip":
        raw = gzip.decompress(raw)
    return raw.decode("utf-8", "replace")


def _http_get(path: str) -> str:
    req = urllib.request.Request(BASE + path, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
            return read_body(r)
    except (urllib.error.URLError, TimeoutError, OSError, EOFError) as e:
        raise NewsError(str(e)) from e


def parse_posts(payload: dict, category: str) -> list[Post]:
    out = []
    for a in payload.get("articles", []):
        ko = (a.get("i18ns") or {}).get(LOCALE)
        if not ko or ko.get("is_hidden"):
            continue
        try:
            created = datetime.fromisoformat(a["created_at"].replace("Z", "+00:00"))
            out.append(Post(int(a["id"]), (ko.get("title") or "").strip(), (ko.get("summary") or "").strip(), created,
                            category, a.get("url") or f"{BASE}/posts/news/{a['id']}"))
        except (KeyError, ValueError, TypeError):
            continue
    return out


_BLOCK = {"p", "div", "li", "tr", "br", "ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote"}
_HEADINGS = {"h1", "h2", "h3", "h4", "h5", "h6"}


class _ArticleText(HTMLParser):
    """Just the article body, as plain lines. Headings come out as **bold** so Discord shows them as titles."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth = 0
        self.done = False
        self.parts: list[str] = []
        self._heading = 0
        self.images: list[str] = []
        self._hbuf: list[str] = []  # a heading is collected whole, so an empty or nested one never leaves stray **

    def handle_starttag(self, tag, attrs):
        if self.done:
            return
        if self.depth == 0:
            if tag == "div" and "er-article-detail__content" in (dict(attrs).get("class") or ""):
                self.depth = 1
            return
        if tag == "div":
            self.depth += 1
        if tag == "img":
            src = (dict(attrs).get("src") or "").strip()
            if src and not src.startswith("data:"):
                self.images.append(urljoin(BASE + "/", src))
        if tag in _HEADINGS:
            if self._heading:
                self._hbuf.append(" ")
            self._heading += 1
        elif self._heading:
            self._hbuf.append(" " if tag in _BLOCK else "")
        elif tag in _BLOCK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.done or self.depth == 0:
            return
        if tag == "div":
            self.depth -= 1
            if self.depth == 0:
                self.done = True
                return
        if tag in _HEADINGS:
            self._heading = max(0, self._heading - 1)
            if self._heading == 0:
                title = re.sub(r"\s+", " ", "".join(self._hbuf)).strip()
                self._hbuf = []
                if title:
                    self.parts.append("\n**" + title + "**\n")
        elif self._heading:
            self._hbuf.append(" " if tag in _BLOCK else "")
        elif tag in _BLOCK:
            self.parts.append("\n")

    def handle_data(self, data):
        if self.depth > 0 and not self.done:
            (self._hbuf if self._heading else self.parts).append(re.sub(r"[\s ​]+", " ", data))


def parse_article(page: str) -> tuple[str, list[str]]:
    """(body text, image URLs in the body) of an article page."""
    p = _ArticleText()
    p.feed(page)
    lines = [re.sub(r"[ ]{2,}", " ", l).strip() for l in "".join(p.parts).split("\n")]
    text = "\n".join(l for l in lines if l)
    cut = text.find("최근 게시글")  # the "recent posts" widget follows some bodies
    return (text[:cut] if cut > 0 else text).strip(), p.images


def article_text(page: str) -> str:
    return parse_article(page)[0]


class OfficialNews:
    def __init__(self, get: Callable[[str], str] | None = None, clock: Callable[[], float] = time.time,
                 article_ttl_s: float = 6 * 3600):
        self._get = get or _http_get
        self._clock = clock
        self._ttl = article_ttl_s
        self._articles: dict[int, tuple[float, str, list[str]]] = {}

    def posts(self, category: str, page: int = 1) -> list[Post]:
        raw = self._get(f"/api/v1/posts/news?category={category}&page={page}&hl=ko-KR")
        try:
            return parse_posts(json.loads(raw), category)
        except ValueError as e:
            raise NewsError(f"bad list payload: {e}") from e

    def total_pages(self, category: str) -> int:
        raw = self._get(f"/api/v1/posts/news?category={category}&page=1&hl=ko-KR")
        try:
            return int(json.loads(raw).get("total_page") or 1)
        except (ValueError, TypeError) as e:
            raise NewsError(f"bad list payload: {e}") from e

    def article(self, post_id: int, fresh: bool = False) -> tuple[str, list[str]]:
        hit = self._articles.get(post_id)
        if hit and not fresh and self._clock() - hit[0] < self._ttl:
            return hit[1], hit[2]
        text, images = parse_article(self._get(f"/posts/news/{post_id}?hl=ko-KR"))
        if not text:
            raise NewsError(f"empty article {post_id}")
        self._articles[post_id] = (self._clock(), text, images)
        while len(self._articles) > MAX_CACHED_ARTICLES:  # memory is tight: keep only the newest few
            del self._articles[next(iter(self._articles))]
        return text, images

    def text(self, post_id: int, fresh: bool = False) -> str:
        return self.article(post_id, fresh)[0]
