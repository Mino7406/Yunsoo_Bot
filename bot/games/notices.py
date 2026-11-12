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


# ------------------------------------------------------------------------------------------------- Dungeon & Fighter
DNF = "https://df.nexon.com"
_DNF_ROW = re.compile(r'<li class="title"[^>]*data-no="(\d+)"[^>]*>\s*(?:<a[^>]*>)?\s*(.*?)\s*(?:</a>)?\s*<div class="iconset">.*?<li class="date">([^<]+)</li>', re.S)


def _list_day(text: str, fmt: str) -> date | None:
    """A board's date cell: a full date, or just a time of day for a post made today."""
    text = text.strip()
    if re.fullmatch(r"\d{1,2}:\d{2}", text):
        return datetime.now(KST).date()
    try:
        return datetime.strptime(text, fmt).date()
    except ValueError:
        return None


class DnfFeed:
    """Dungeon & Fighter: the update board is the patch notes, 점검 posts of the notice board are maintenance."""
    key = "dnf"
    name = "던전앤파이터"
    kinds = (PATCH, MAINTENANCE)

    def __init__(self, get=http_text):
        self._get = get

    def _rows(self, board: str) -> list[tuple[str, str, date | None]]:
        page = re.sub(r"<script.*?</script>", "", self._get(f"{DNF}/community/news/{board}/list"), flags=re.S)
        return [(no, _plain(title), _list_day(day, "%Y.%m.%d")) for no, title, day in _DNF_ROW.findall(page)]

    def notices(self) -> list[Notice]:
        out: list[Notice] = []
        for no, title, day in self._rows("update"):
            url = f"{DNF}/community/news/update/{no}"
            out.append(Notice(url, title, url, day, PATCH))
        for no, title, day in self._rows("notice"):
            if "점검" in title:
                url = f"{DNF}/community/news/notice/{no}"
                out.append(Notice(url, title, url, day, MAINTENANCE))
        if not out:
            raise NewsError("dnf boards unreadable")
        return out


# ------------------------------------------------------------------------------------------------- Umamusume (Korea)
UMA_CAFE = "https://m.cafe.daum.net/umamusume-kor"
UMA_BOARD = "Z4os"  # 공지사항
# the pinned posts at the top come from the cafe's other boards (업데이트 etc.), so any board id is accepted
_UMA_ROW = re.compile(r'href="/umamusume-kor/(\w+/\d+)\?"[^>]*>(?:(?!</a>).)*?<span class="txt_detail">(.*?)</span>(?:(?!</a>).)*?<span class="created_at">([^<]+)</span>', re.S)


class UmamusumeFeed:
    """Umamusume Pretty Derby (Korea): the official Daum cafe's notice board. 업데이트 안내 = patch, 점검 = maintenance."""
    key = "uma"
    name = "우마무스메"
    kinds = (PATCH, MAINTENANCE)

    def __init__(self, get=http_text):
        self._get = get

    def notices(self) -> list[Notice]:
        page = self._get(f"{UMA_CAFE}/{UMA_BOARD}")
        out: list[Notice] = []
        for path, title, day in _UMA_ROW.findall(page):
            title = _plain(title)
            kind = MAINTENANCE if "점검" in title else PATCH if "업데이트" in title else None
            if kind is None:
                continue
            url = f"{UMA_CAFE}/{path}"
            if url not in {n.url for n in out}:
                out.append(Notice(url, title, url, _list_day(day, "%y.%m.%d"), kind))
        if not out and "umamusume-kor" not in page:
            raise NewsError("uma board unreadable")
        return out


# ------------------------------------------------------------------------------------------------- Steam announcements
STEAM_NEWS = "https://store.steampowered.com/events/ajaxgetadjacentpartnerevents/?appid={app}&count_before=0&count_after=30&l=koreana"  # the store's own list: its ids open the Korean-interface page
STEAM_NEWS_OLD = "https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/?appid={app}&count=30&maxlength=1&feeds=steam_community_announcements"
_STEAM_MAINTENANCE = re.compile(r"maintenance|downtime|점검", re.I)
_STEAM_PATCH = re.compile(r"update|patch|hotfix|업데이트|패치", re.I)


class SteamFeed:
    """A game whose official notices are its Steam community announcements (keyless API): maintenance and update/patch posts.
    The titles are the publisher's own (often English); previews, events and videos are not announced."""
    kinds = (PATCH, MAINTENANCE)

    def __init__(self, key: str, name: str, appid: int, get=http_text, classic: bool = False):
        # classic: the first version of this feed (the keyless news API and its plain /view/ links), kept for Monster Hunter Wilds
        self.key, self.name, self.appid, self._get, self._classic = key, name, appid, get, classic

    def notices(self) -> list[Notice]:
        try:
            if self._classic:
                items = json.loads(self._get(STEAM_NEWS_OLD.format(app=self.appid)))["appnews"]["newsitems"]
            else:
                items = json.loads(self._get(STEAM_NEWS.format(app=self.appid)))["events"]
        except (ValueError, KeyError, TypeError) as e:
            raise NewsError(f"{self.key} steam news unreadable: {e}") from e
        out: list[Notice] = []
        for it in items:
            title = (it.get("title" if self._classic else "event_name") or "").strip()
            kind = MAINTENANCE if _STEAM_MAINTENANCE.search(title) else PATCH if _STEAM_PATCH.search(title) else None
            if kind is None or not it.get("gid"):
                continue
            url = f"https://store.steampowered.com/news/app/{self.appid}/view/{it['gid']}" + ("" if self._classic else "?l=koreana")
            try:
                day = datetime.fromtimestamp(int(it["date" if self._classic else "rtime32_start_time"]), KST).date()
            except (KeyError, TypeError, ValueError):
                day = None
            out.append(Notice(url, title, url, day, kind))
        return out


# ------------------------------------------------------------------------------------------------- Arknights: Endfield
ENDFIELD_NEWS = "https://endfield.gryphline.com/ko-kr/news"
# the news page carries its list as escaped JSON inside the page: {"cid":"7012","tab":"notices","sticky":..,"title":"..","author":"..","displayTime":1793786400,...}
_ENDFIELD_ROW = re.compile(r'\\"cid\\":\\"(\d+)\\",\\"tab\\":\\"(\w+)\\",\\"sticky\\":\w+,\\"title\\":\\"(.*?)\\",\\"author\\":\\"[^"]*?\\",\\"displayTime\\":(\d+)')


class EndfieldFeed:
    """Arknights: Endfield (Korean official site): the notices tab. 업데이트 = patch, 점검 = maintenance; headhunting, sales and events are not announced."""
    key = "endfield"
    name = "명일방주: 엔드필드"
    kinds = (PATCH, MAINTENANCE)

    def __init__(self, get=http_text):
        self._get = get

    def notices(self) -> list[Notice]:
        page = self._get(ENDFIELD_NEWS)
        rows = _ENDFIELD_ROW.findall(page)
        if not rows:
            raise NewsError("endfield news list unreadable")
        out: list[Notice] = []
        for cid, tab, title, shown in rows:
            if tab != "notices":
                continue
            try:
                title = json.loads(f'"{title}"')
            except ValueError:
                pass
            kind = MAINTENANCE if "점검" in title else PATCH if "업데이트" in title or "패치" in title else None
            if kind is None:
                continue
            url = f"{ENDFIELD_NEWS}/{cid}"
            out.append(Notice(url, title, url, datetime.fromtimestamp(int(shown), KST).date(), kind))
        return out


# ------------------------------------------------------------------------------------------------- Monster Hunter Wilds (Korean update information)
MHW_UPDATES = "https://info.monsterhunter.com/wilds/update/ko-kr/"
_MHW_ROW = re.compile(r'<li class="latest_update_list [^"]*"><a href="\./(Ver\.[\d.]+)\.html">.*?<dd>(\d{4})년 (\d{1,2})월 (\d{1,2})일[^<]*</dd>.*?<dt>【주요 업데이트 내용】</dt><dd>(.*?)</dd></dl>', re.S)


class MonsterHunterWildsFeed:
    """Monster Hunter Wilds: Capcom's Korean "타이틀 업데이트 일람" (one entry per version). Every entry is a patch note."""
    key = "mhwilds"
    name = "몬스터 헌터 와일즈"
    kinds = (PATCH,)

    def __init__(self, get=http_text):
        self._get = get

    def notices(self) -> list[Notice]:
        page = self._get(MHW_UPDATES)
        out: list[Notice] = []
        for ver, y, m, d, what in _MHW_ROW.findall(page):
            summary = " · ".join(x for x in (_plain(t) for t in re.findall(r"<li>(.*?)</li>", what, re.S)) if x)
            title = f"{ver} 업데이트" + (f" ({summary})" if summary else "")
            url = f"{MHW_UPDATES}{ver}.html"
            out.append(Notice(url, title, url, date(int(y), int(m), int(d)), PATCH))
        if not out:
            raise NewsError("mhwilds update list unreadable")
        return out


# ------------------------------------------------------------------------------------------------- Cyphers
CYPHERS = "https://cyphers.nexon.com"
_CYPHERS_ROW = re.compile(r'<a href="/article/(?:notice|update)/topic/(\d+)" title="([^"]*)">.*?<dd class="date">\s*(\d{4}-\d{2}-\d{2})', re.S)


class CyphersFeed:
    """Cyphers: the update board is the patch notes, 점검 posts of the notice board are maintenance (reward-payout posts are not)."""
    key = "cyphers"
    name = "사이퍼즈"
    kinds = (PATCH, MAINTENANCE)

    def __init__(self, get=http_text):
        self._get = get

    def _rows(self, board: str) -> list[tuple[str, str, date | None]]:
        page = re.sub(r"<script.*?</script>", "", self._get(f"{CYPHERS}/article/{board}"), flags=re.S)
        return [(no, _plain(title), _day(day)) for no, title, day in _CYPHERS_ROW.findall(page)]

    def notices(self) -> list[Notice]:
        out: list[Notice] = []
        for no, title, day in self._rows("update"):
            url = f"{CYPHERS}/article/update/topic/{no}"
            out.append(Notice(url, title, url, day, PATCH))
        for no, title, day in self._rows("notice"):
            if "점검" in title and "보상" not in title:
                url = f"{CYPHERS}/article/notice/topic/{no}"
                out.append(Notice(url, title, url, day, MAINTENANCE))
        if not out:
            raise NewsError("cyphers boards unreadable")
        return out
