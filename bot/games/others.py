"""Overwatch (official Korean patch-note pages), Warframe (warframestat.us data + live world state + the forum's update
feed) and MapleStory (the official update list). Same shape as the Riot games: heroes(), facts(), patches(), patch_text()."""
import html as htmllib
import json
import re
from datetime import date, datetime, timedelta, timezone

from bot.er.news import KST
from bot.games.common import Cache, PatchEntry, html_lines, http_text, kst_text, until_text

HOUR = 3600
DAY = 24 * HOUR

# ---------------------------------------------------------------------------------------------------------------- Overwatch
OW_BASE = "https://overwatch.blizzard.com"
_OW_HEADING = re.compile(r"오버워치 패치 노트\s*-\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
_OW_NAME = re.compile(r'PatchNotesHeroUpdate-name[^>]*>\s*([^<]+?)\s*<')
_OW_KNOWN = ("D.Va", "도미나", "라인하르트", "레킹볼", "로드호그", "마우가", "시그마", "오리사", "윈스턴", "자리야", "정커퀸", "해저드", "둠피스트",
             "애쉬", "바스티온", "캐서디", "에코", "겐지", "파라", "정크랫", "메이", "한조", "리퍼", "솔저: 76", "솜브라", "소전", "시메트라",
             "토르비욘", "트레이서", "위도우메이커", "벤처", "프레야", "아나", "바티스트", "브리기테", "일리아리", "키리코", "라이프위버",
             "루시우", "메르시", "모이라", "주노", "젠야타", "엠레", "시에라")
OW_ALIASES = {"디바": "D.Va", "솔져": "솔저: 76", "솔저": "솔저: 76", "솔저76": "솔저: 76", "정크퀸": "정커퀸", "위도우": "위도우메이커", "위도": "위도우메이커"}


class Overwatch:
    key = "overwatch"
    label = "옵치"
    subject = "오버워치 영웅"
    aliases = OW_ALIASES

    def __init__(self, get=http_text, today=lambda: datetime.now(KST).date()):
        self._get = get
        self._today = today
        self._cache = Cache()

    def _month_urls(self) -> list[str]:
        t = self._today()
        prev = (t.replace(day=1) - timedelta(days=1))
        return [f"{OW_BASE}/ko-kr/news/patch-notes/live/{d.year}/{d.month:02d}/" for d in (t, prev)]

    def _pages(self) -> list[tuple[str, str]]:
        def load():
            out = []
            for url in self._month_urls():
                try:
                    out.append((url, self._get(url)))
                except Exception:
                    continue
            return out
        return self._cache.get("pages", 600, load)

    def heroes(self) -> list[str]:
        names = set(_OW_KNOWN)
        for _, page in self._pages():
            names |= {htmllib.unescape(n) for n in _OW_NAME.findall(page)}
        return sorted(names)

    def _sections(self) -> dict[str, tuple[PatchEntry, list[str]]]:
        """Each dated patch (a month page holds several) with its own lines."""
        def load():
            out: dict[str, tuple[PatchEntry, list[str]]] = {}
            for url, page in self._pages():
                cur_key = None
                for line in html_lines(page):
                    m = _OW_HEADING.search(line)
                    if m:
                        day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                        cur_key = f"ow-{day.isoformat()}"
                        out.setdefault(cur_key, (PatchEntry(cur_key, f"오버워치 패치 노트 - {day.year}년 {day.month}월 {day.day}일", url, day), []))
                    elif cur_key:
                        out[cur_key][1].append(line)
            return out
        return self._cache.get("sections", 600, load)

    def patches(self) -> list[PatchEntry]:
        return sorted((e for e, _ in self._sections().values()), key=lambda e: e.day or date.min, reverse=True)

    def patch_text(self, entry: PatchEntry) -> list[str]:
        return self._sections().get(entry.key, (entry, []))[1]

    def facts(self, name: str) -> str:
        return f"[{name}]\n(공식 영웅 정보 자료는 없고, 아래 패치노트 변경 내용만 근거다)"


# ---------------------------------------------------------------------------------------------------------------- Warframe
WF_API = "https://api.warframestat.us"
WF_FEED = "https://forums.warframe.com/forum/3-pc-update-notes.xml"
_ITEM = re.compile(r"<item>(.*?)</item>", re.S)


def _tag(block: str, tag: str) -> str:
    m = re.search(rf"<{tag}[^>]*>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</{tag}>", block, re.S)
    return htmllib.unescape(m.group(1)).strip() if m else ""


class Warframe:
    key = "warframe"
    label = "워프"
    subject = "워프레임"
    aliases: dict[str, str] = {}

    def __init__(self, get=http_text):
        self._get = get
        self._cache = Cache()

    def _frames(self) -> dict[str, dict]:
        def load():
            out = {}
            for f in json.loads(self._get(f"{WF_API}/warframes?language=ko")):
                name = re.sub(r"^<[^>]+>\s*", "", f.get("name", "")).strip()
                if name:
                    out[name] = {"health": f.get("health"), "shield": f.get("shield"), "armor": f.get("armor"), "power": f.get("power"),
                                 "sprint": f.get("sprintSpeed"), "desc": (f.get("description") or "")[:80],
                                 "abilities": [(a.get("name", ""), (a.get("description") or "")[:60]) for a in f.get("abilities", [])]}
            return out
        return self._cache.get("frames", DAY, load)

    def _weapons_raw(self) -> list[dict]:
        """The weapons list from warframestat.us (several MB): downloaded once a day and shared."""
        return self._cache.get("weapons_raw", DAY, lambda: json.loads(self._get(f"{WF_API}/weapons?language=ko")))

    def _weapons(self) -> dict[str, dict]:
        def load():
            out = {}
            for w in self._weapons_raw():
                name = (w.get("name") or "").strip()
                if name and name not in out:
                    out[name] = {k: w.get(k) for k in ("type", "category", "totalDamage", "criticalChance", "criticalMultiplier", "procChance",
                                                       "fireRate", "magazineSize", "reloadTime", "masteryReq", "multishot")}
            return out
        return self._cache.get("weapons", DAY, load)

    def _weapon_index(self) -> dict[str, tuple[str, str]]:
        def load():
            out = {}
            for w in self._weapons_raw():
                if w.get("uniqueName") and w.get("name"):
                    out[w["uniqueName"]] = (w["name"].strip(), w.get("imageName") or "")
            return out
        return self._cache.get("weapon_names", DAY, load)

    def weapon_name(self, unique: str) -> str | None:
        """The Korean name of a weapon from its internal path ("/Lotus/Weapons/..."), for a player's profile."""
        hit = self._weapon_index().get(unique)
        return hit[0] if hit else None

    def weapon_image_url(self, unique: str) -> str | None:
        hit = self._weapon_index().get(unique)
        return f"https://cdn.warframestat.us/img/{hit[1]}" if hit and hit[1] else None

    def heroes(self) -> list[str]:
        names = set(_OW_KNOWN)
        for _, page in self._pages():
            names |= {htmllib.unescape(n) for n in _OW_NAME.findall(page)}
        return sorted(names)

    def _sections(self) -> dict[str, tuple[PatchEntry, list[str]]]:
        """Each dated patch (a month page holds several) with its own lines."""
        def load():
            out: dict[str, tuple[PatchEntry, list[str]]] = {}
            for url, page in self._pages():
                cur_key = None
                for line in html_lines(page):
                    m = _OW_HEADING.search(line)
                    if m:
                        day = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                        cur_key = f"ow-{day.isoformat()}"
                        out.setdefault(cur_key, (PatchEntry(cur_key, f"오버워치 패치 노트 - {day.year}년 {day.month}월 {day.day}일", url, day), []))
                    elif cur_key:
                        out[cur_key][1].append(line)
            return out
        return self._cache.get("sections", 600, load)

    def patches(self) -> list[PatchEntry]:
        return sorted((e for e, _ in self._sections().values()), key=lambda e: e.day or date.min, reverse=True)

    def patch_text(self, entry: PatchEntry) -> list[str]:
        return self._sections().get(entry.key, (entry, []))[1]

    def facts(self, name: str) -> str:
        return f"[{name}]\n(공식 영웅 정보 자료는 없고, 아래 패치노트 변경 내용만 근거다)"


# ---------------------------------------------------------------------------------------------------------------- Warframe
WF_API = "https://api.warframestat.us"
WF_FEED = "https://forums.warframe.com/forum/3-pc-update-notes.xml"
_ITEM = re.compile(r"<item>(.*?)</item>", re.S)


def _tag(block: str, tag: str) -> str:
    m = re.search(rf"<{tag}[^>]*>\s*(?:<!\[CDATA\[)?(.*?)(?:\]\]>)?\s*</{tag}>", block, re.S)
    return htmllib.unescape(m.group(1)).strip() if m else ""


class Warframe:
    key = "warframe"
    label = "워프"
    subject = "워프레임"
    aliases: dict[str, str] = {}

    def __init__(self, get=http_text):
        self._get = get
        self._cache = Cache()

    def _frames(self) -> dict[str, dict]:
        def load():
            out = {}
            for f in json.loads(self._get(f"{WF_API}/warframes?language=ko")):
                name = re.sub(r"^<[^>]+>\s*", "", f.get("name", "")).strip()
                if name:
                    out[name] = {"health": f.get("health"), "shield": f.get("shield"), "armor": f.get("armor"), "power": f.get("power"),
                                 "sprint": f.get("sprintSpeed"), "desc": (f.get("description") or "")[:80],
                                 "abilities": [(a.get("name", ""), (a.get("description") or "")[:60]) for a in f.get("abilities", [])]}
            return out
        return self._cache.get("frames", DAY, load)

    def _weapons(self) -> dict[str, dict]:
        def load():
            out = {}
            for w in self._weapons_raw():
                name = (w.get("name") or "").strip()
                if name and name not in out:
                    out[name] = {k: w.get(k) for k in ("type", "category", "totalDamage", "criticalChance", "criticalMultiplier", "procChance",
                                                       "fireRate", "magazineSize", "reloadTime", "masteryReq", "multishot")}
            return out
        return self._cache.get("weapons", DAY, load)

    def weapon_name(self, unique: str) -> str | None:
        """The Korean name of a weapon from its internal path ("/Lotus/Weapons/..."), for a player's profile."""
        def load():
            out = {}
            for w in self._weapons_raw():
                if w.get("uniqueName") and w.get("name"):
                    out[w["uniqueName"]] = w["name"].strip()
            return out
        return self._cache.get("weapon_names", DAY, load).get(unique)

    def heroes(self) -> list[str]:
        return [*self._frames(), *self._weapons()]

    def _feed(self) -> list[tuple[PatchEntry, list[str]]]:
        def load():
            out = []
            for block in _ITEM.findall(self._get(WF_FEED))[:15]:
                title, link = _tag(block, "title"), _tag(block, "link")
                if not title or not link:
                    continue
                day = None
                try:
                    day = datetime.strptime(_tag(block, "pubDate"), "%a, %d %b %Y %H:%M:%S %z").astimezone(KST).date()
                except ValueError:
                    pass
                out.append((PatchEntry(link, title, link, day), html_lines(_tag(block, "description"))[:600]))
            return out
        return self._cache.get("feed", 900, load)

    def patches(self) -> list[PatchEntry]:
        return [e for e, _ in self._feed()]

    def patch_text(self, entry: PatchEntry) -> list[str]:
        return next((lines for e, lines in self._feed() if e.key == entry.key), [])

    def facts(self, name: str) -> str:
        f = self._frames().get(name)
        if f:
            lines = [f"[{name}] 워프레임", f"체력 {f['health']}, 보호막 {f['shield']}, 방어력 {f['armor']}, 에너지 {f['power']}, 달리기 속도 {f['sprint']}"]
            lines.append("스킬: " + ", ".join(f"{n}({d})" for n, d in f["abilities"] if n))
            return "\n".join(lines)
        w = self._weapons().get(name)
        if w:
            crit = f"치명타 확률 {float(w['criticalChance']) * 100:.0f}%, 치명타 배율 x{w['criticalMultiplier']}" if w.get("criticalChance") is not None else ""
            stat = f", 상태이상 확률 {float(w['procChance']) * 100:.0f}%" if w.get("procChance") else ""
            return (f"[{name}] 무기 ({w['category']} {w['type']}), 마스터리 {w['masteryReq']}\n총 피해 {w['totalDamage']}, {crit}{stat}, "
                    f"연사 {w['fireRate']}, 탄창 {w['magazineSize']}, 재장전 {w['reloadTime']}초")
        return f"[{name}]"

    # --- the live game ("바로 언제 와", "균열 뭐 있음") -------------------------------------------------------------------------------
    def world(self, topics: list[str], now: datetime | None = None) -> str:
        data = json.loads(self._get(f"{WF_API}/pc?language=ko"))
        out: list[str] = []
        for topic in topics:
            out.extend(_WORLD[topic](data, now or datetime.now(timezone.utc)))
        return "\n".join(out)


def _baro(d, now):
    v = d.get("voidTrader") or {}
    if not v:
        return ["바로 키티어: 정보 없음"]
    start, end = v.get("activation"), v.get("expiry")
    here = start and datetime.fromisoformat(start.replace("Z", "+00:00")) <= now <= datetime.fromisoformat(end.replace("Z", "+00:00"))
    if not here:
        return [f"바로 키티어: 지금 없음. 다음 도착 {kst_text(start)}({until_text(start, now)}), 장소 {v.get('location')}"]
    items = ", ".join(f"{i.get('item')}({i.get('ducats')}두캇 {i.get('credits')}크레딧)" for i in (v.get("inventory") or [])[:12])
    return [f"바로 키티어: 지금 {v.get('location')}에 있음, {kst_text(end)}까지({until_text(end, now)} 떠남)", f"판매: {items}"]


def _fissures(d, now):
    fis = [f for f in d.get("fissures", []) if not f.get("expired")]
    fis.sort(key=lambda f: (f.get("isStorm", False), f.get("isHard", False), f.get("tierNum", 9)))
    rows = [f"{f.get('tier')} {f.get('missionType')} {f.get('node')}" + (" 스틸패스" if f.get("isHard") else "") + (" 폭풍" if f.get("isStorm") else "")
            + f" ({until_text(f.get('expiry'), now)} 종료)" for f in fis[:10]]
    return ["보이드 균열(상위 10개):", *rows] if rows else ["보이드 균열: 정보 없음"]


def _sortie(d, now):
    s = d.get("sortie") or {}
    if not s:
        return ["소티: 정보 없음"]
    return [f"소티: 보스 {s.get('boss')} ({s.get('faction')}), " + " / ".join(f"{v.get('missionType')}({v.get('modifier')})" for v in s.get("variants", [])) +
            f", {until_text(s.get('expiry'), now)} 종료"]


def _cycles(d, now):
    out = []
    for key, label in (("cetusCycle", "시터스(평원)"), ("vallisCycle", "오브 밸리스"), ("cambionCycle", "캠비온 표류"), ("zarimanCycle", "자리만")):
        c = d.get(key)
        if c:
            out.append(f"{label}: 지금 {c.get('state')}, 바뀌기까지 {c.get('timeLeft') or until_text(c.get('expiry'), now)}")
    return out or ["지역 시간대: 정보 없음"]


def _nightwave(d, now):
    n = d.get("nightwave") or {}
    ch = [f"{c.get('title')}({c.get('reputation')}점{', 정예' if c.get('isElite') else ''})" for c in n.get("activeChallenges", [])[:8]]
    return [f"나이트웨이브 시즌 {n.get('season')}: " + ", ".join(ch)] if ch else ["나이트웨이브: 정보 없음"]


def _invasions(d, now):
    rows = [f"{i.get('node')} {i.get('attacker', {}).get('faction') if isinstance(i.get('attacker'), dict) else ''} vs {i.get('defender', {}).get('faction') if isinstance(i.get('defender'), dict) else ''}: "
            f"{', '.join(filter(None, [i.get('attackerReward', {}).get('asString') if isinstance(i.get('attackerReward'), dict) else None, i.get('defenderReward', {}).get('asString') if isinstance(i.get('defenderReward'), dict) else None]))}"
            for i in d.get("invasions", []) if not i.get("completed")][:8]
    return ["침공:", *rows] if rows else ["침공: 정보 없음"]


def _steelpath(d, now):
    s = d.get("steelPath") or {}
    cur = s.get("currentReward") or {}
    return [f"스틸패스 이번 보상: {cur.get('name')} ({cur.get('cost')}에센스), 다음 보상까지 {until_text(s.get('expiry'), now)}"] if cur else ["스틸패스: 정보 없음"]


def _arbitration(d, now):
    a = d.get("arbitration") or {}
    return [f"중재: {a.get('node')} {a.get('type')} ({a.get('enemy')}), {until_text(a.get('expiry'), now)} 종료"] if a and not a.get("expired") else ["중재: 정보 없음"]


_WORLD = {"baro": _baro, "fissures": _fissures, "sortie": _sortie, "cycles": _cycles, "nightwave": _nightwave, "invasions": _invasions,
          "steelpath": _steelpath, "arbitration": _arbitration}
WORLD_TOPICS = (
    ("baro", re.compile(r"바로|키티어|보이드\s?상인")),
    ("fissures", re.compile(r"균열|렐릭\s?(?:돌|파밍)|fissure")),
    ("sortie", re.compile(r"소티|출격|sortie")),
    ("cycles", re.compile(r"시터스|밤낮|낮밤|에이도론|오브\s?밸리스|캠비온|지리만|평원\s?(?:시간|낮|밤)")),
    ("nightwave", re.compile(r"나이트\s?웨이브|nightwave")),
    ("invasions", re.compile(r"침공")),
    ("steelpath", re.compile(r"스틸\s?패스\s?(?:보상|리워드|이번)|스틸패스\s?뭐")),
    ("arbitration", re.compile(r"중재|아비트레이션")),
)


# --------------------------------------------------------------------------------------------------------------- MapleStory
MAPLE_BASE = "https://maplestory.nexon.com"
_MAPLE_ITEM = re.compile(r'<a href="(/news/update/(\d+))"[^>]*>\s*<span>(.*?)</span>', re.S)
_MAPLE_DATE = re.compile(r"(\d{4})\.(\d{2})\.(\d{2})")


class MapleStory:
    key = "maple"
    label = "메이플"
    subject = "메이플스토리"
    aliases: dict[str, str] = {}

    def __init__(self, get=http_text):
        self._get = get
        self._cache = Cache()

    def heroes(self) -> list[str]:
        return []  # no keyless data on jobs: patch notes and the game questions (web search) are what it offers

    def patches(self) -> list[PatchEntry]:
        def load():
            page = self._get(f"{MAPLE_BASE}/News/Update")
            out = []
            for m in _MAPLE_ITEM.finditer(page):
                title = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", "", m.group(3)))).strip()
                title = re.sub(r"^(?:수정\d*|NEW)\s+", "", title)
                d = _MAPLE_DATE.search(page[m.end():m.end() + 900])
                day = date(int(d.group(1)), int(d.group(2)), int(d.group(3))) if d else None
                url = MAPLE_BASE + m.group(1)
                out.append(PatchEntry(url, title, url, day))
            return sorted(out, key=lambda e: e.day or date.min, reverse=True)
        return self._cache.get("patches", 600, load)

    def patch_text(self, entry: PatchEntry) -> list[str]:
        return []

    def facts(self, name: str) -> str:
        return f"[{name}]"
