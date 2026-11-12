"""Official notice boards that the bot watches for maintenance (점검), event and patch/update posts.

Zenless Zone Zero and Wuthering Waves are also game adapters (their update notices are the patch notes the chat can ask for and
the patch watcher announces), so their feeds here carry maintenance and events; MapleStory and Eternal Return likewise
(their patch notes are watched elsewhere). Every feed is keyless; a failure is a NewsError.
A feed gives `notices()`; main.py keeps one FeedWatcher per (game, kind), so the first round only remembers what is listed."""
import json
import re
from dataclasses import dataclass
from datetime import date, datetime

from bot.er.news import KST, NewsError, OfficialNews
from bot.games.common import Cache, PatchEntry, http_text

PATCH, MAINTENANCE, EVENT = "patch", "maintenance", "event"
HEADLINES = {PATCH: "새 패치노트 올라옴", MAINTENANCE: "점검 공지 올라옴", EVENT: "새 이벤트 올라옴"}
ICONS = {PATCH: "📢", MAINTENANCE: "🛠️", EVENT: "🎁"}


@dataclass(frozen=True)
class Notice:
    key: str            # stable id (the url): what "already announced" is remembered by
    title: str
    url: str
    day: date | None
    kind: str           # PATCH / MAINTENANCE / EVENT


def classify(title: str, event_board: bool = False) -> str | None:
    """What a notice title is about; None = something the bot does not announce (rules, probability tables ...)."""
    if "점검" in title:
        return MAINTENANCE
    if "패치" in title or "업데이트" in title:
        return PATCH
    if event_board or "이벤트" in title:
        return EVENT
    return None


def announcement(game_name: str, n: Notice) -> str:
    return f"{ICONS[n.kind]} **{game_name} {HEADLINES[n.kind]}**\n**{n.title}**\n{n.url}"


def _day(text: str | None) -> date | None:
    try:
        return datetime.strptime((text or "")[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


class _GameFeed:
    """A feed that is also a game adapter with no hero data: patches() are its update notices, so "젠존제 패치노트 보여줘" works."""
    aliases: dict[str, str] = {}
    kinds = (MAINTENANCE,)  # events are not announced

    def __init__(self, get=http_text):
        self._get = get
        self._cache = Cache()

    def notices(self) -> list[Notice]:
        return self._cache.get("notices", 60, self._load)

    def patches(self) -> list[PatchEntry]:
        return [n for n in self.notices() if n.kind == PATCH]

    def heroes(self) -> list[str]:
        return []

    def patch_text(self, entry) -> list[str]:
        return []  # the official pages are drawn by scripts: title and link only

    def facts(self, name: str) -> str:
        return f"[{name}]"


# ------------------------------------------------------------------------------------------------- Zenless Zone Zero
ZZZ_API = "https://sg-public-api-static.hoyoverse.com/content_v2_user/app/3e9196a4b9274bd7/getContentList"
ZZZ_NEWS = "https://zenless.hoyoverse.com/ko-kr/news"
ZZZ_EVENT_CHANNEL = "297"


class ZenlessFeed(_GameFeed):
    key = "zzz"
    name = "젠레스 존 제로"
    label = "젠존제"
    subject = "젠레스 존 제로"

    def _load(self) -> list[Notice]:
        try:
            data = json.loads(self._get(f"{ZZZ_API}?iPage=1&iPageSize=30&sLangKey=ko-kr&iChanId=288"))
            rows = data["data"]["list"]
        except (ValueError, KeyError, TypeError) as e:
            raise NewsError(f"zzz list unreadable: {e}") from e
        now = datetime.now(KST).replace(tzinfo=None)
        out: dict[str, Notice] = {}
        for r in rows:
            title = (r.get("sTitle") or "").strip()
            info = r.get("iInfoId")
            if not title or not info:
                continue
            start = r.get("dtStartTime") or ""
            try:
                if datetime.strptime(start, "%Y-%m-%d %H:%M:%S") > now:
                    continue  # scheduled, not public yet
            except ValueError:
                pass
            kind = classify(title, event_board=ZZZ_EVENT_CHANNEL in (r.get("sChanId") or []))
            if kind is None:
                continue
            url = f"{ZZZ_NEWS}/{info}"
            out.setdefault(url, Notice(url, title, url, _day(start), kind))
        return sorted(out.values(), key=lambda n: n.day or date.min, reverse=True)


# ------------------------------------------------------------------------------------------------- Wuthering Waves
WW_JSON = "https://hw-media-cdn-mingchao.kurogame.com/akiwebsite/website2.0/json/G152/kr/MainMenu.json"
WW_NEWS = "https://wutheringwaves.kurogames.com/kr/main/news/detail"  # the site calls Korean "kr"; "ko" lands on a black page
WW_KEY = "https://wutheringwaves.kurogames.com/ko/main/news/detail"  # what "already announced" was remembered by: kept so old notices do not look new
WW_EVENT_TYPE = "64"


class WutheringFeed(_GameFeed):
    key = "wuwa"
    name = "명조"
    label = "명조"
    subject = "명조"

    def _load(self) -> list[Notice]:
        try:
            articles = json.loads(self._get(WW_JSON))["article"]
        except (ValueError, KeyError, TypeError) as e:
            raise NewsError(f"wuwa list unreadable: {e}") from e
        out: dict[str, Notice] = {}
        for a in articles:
            title = (a.get("articleTitle") or "").strip()
            aid = a.get("articleId")
            if not title or not aid:
                continue
            kind = classify(title, event_board=str(a.get("articleType")) == WW_EVENT_TYPE)
            if kind is None:
                continue
            url = f"{WW_NEWS}/{aid}"
            key = f"{WW_KEY}/{aid}"
            out.setdefault(key, Notice(key, title, url, _day(a.get("startTime")), kind))  # each article is listed twice
        return sorted(out.values(), key=lambda n: n.day or date.min, reverse=True)[:60]


# ------------------------------------------------------------------------------------------------- MapleStory
MAPLE = "https://maplestory.nexon.com"
_MAPLE_ROW = re.compile(r'<a href="(/News/Notice/[A-Za-z]+/(\d+))"[^>]*>\s*<em>.*?</em>\s*<span>(.*?)</span>', re.S)
_MAPLE_EVENT = re.compile(r'<dt><a href="(/News/Event/(\d+))">(.*?)</a></dt>', re.S)
_MAPLE_DATE = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})")


def _plain(s: str) -> str:
    import html
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s))).strip()


class MapleFeed:
    key = "maple"
    name = "메이플스토리"
    kinds = (MAINTENANCE,)  # events are not announced

    def __init__(self, get=http_text):
        self._get = get

    def notices(self) -> list[Notice]:
        out: list[Notice] = []
        page = self._get(f"{MAPLE}/News/Notice/Inspection")
        for m in _MAPLE_ROW.finditer(page):
            d = _MAPLE_DATE.search(page[m.end():m.end() + 900])
            day = date(int(d.group(1)), int(d.group(2)), int(d.group(3))) if d else None
            url = MAPLE + m.group(1)
            out.append(Notice(url, _plain(m.group(3)), url, day, MAINTENANCE))  # the whole 점검 tab is maintenance
        page = self._get(f"{MAPLE}/News/Event")
        for m in _MAPLE_EVENT.finditer(page):
            url = MAPLE + m.group(1)
            out.append(Notice(url, _plain(m.group(3)), url, None, EVENT))
        return out


# ------------------------------------------------------------------------------------------------- Eternal Return
class EternalReturnFeed:
    """Maintenance and events from the official news and event boards (patch notes and coupons have their own watchers)."""
    key = "er"
    name = "이터널 리턴"
    kinds = (MAINTENANCE,)  # events are not announced

    def __init__(self, news: OfficialNews):
        self._news = news

    def notices(self) -> list[Notice]:
        out: list[Notice] = []
        for category in ("news", "event"):
            for p in self._news.posts(category, 1):
                kind = classify(p.title, event_board=category == "event")
                if kind in (MAINTENANCE, EVENT) and "쿠폰" not in p.title:  # coupons have their own watcher
                    out.append(Notice(p.url, p.title, p.url, p.day, kind))
        return out
