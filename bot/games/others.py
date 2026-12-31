"""Overwatch (the patch-note board on Nexon's Korean site), Warframe (warframestat.us data + live world state + the forum's update
feed) and MapleStory (the official update list). Same shape as the Riot games: heroes(), facts(), patches(), patch_text()."""
import html as htmllib
import json
import re
from datetime import date, datetime, timezone

from bot.er.news import KST
from bot.er.patchnote import patch_day
from bot.games.common import Cache, PatchEntry, html_lines, http_text, kst_text, until_text

HOUR = 3600
DAY = 24 * HOUR

# ---------------------------------------------------------------------------------------------------------------- Overwatch
# Overwatch patch notes go up on Nexon's (the Korean publisher's) board before Blizzard's own site, so that board is read.
# Same source and parsing as Arcade_BOT's handlers/관리/패치노트.js: keep the two in step.
OW_BASE = "https://overwatch.nexon.com"
OW_LIST = f"{OW_BASE}/news/patchnotes"
# a bot that says it is a bot, not a browser disguise (Blizzard's site once gave 'Mozilla/5.0' a 403)
OW_HEADERS = {"User-Agent": "YunsooBot/1.0 (Discord bot; patch note watcher)"}
_OW_TITLE = re.compile(r"패치 노트\s*[-–—]\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
_OW_HEADING = re.compile(r"오버워치 패치 노트\s*[-–—]\s*(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일")
_OW_NUXT = re.compile(r'id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)
_OW_POSTED = re.compile(r"\d+\s*(?:초|분|시간|일)\s*전|방금\s*전|\d{4}[.\-]\s*\d{1,2}[.\-]\s*\d{1,2}\.?")
_OW_NAME = re.compile(r'class="PatchNotesHeroUpdate-name[^"]*"[^>]*>\s*([^<]+?)\s*<')
_OW_BOTH = re.compile(r"<li>\s*<em>(.*?)</em>\s*</li>", re.S)
_OW_KNOWN = ("D.Va", "도미나", "라인하르트", "레킹볼", "로드호그", "마우가", "시그마", "오리사", "윈스턴", "자리야", "정커퀸", "해저드", "둠피스트",
             "애쉬", "바스티온", "캐서디", "에코", "겐지", "파라", "정크랫", "메이", "한조", "리퍼", "솔저: 76", "솜브라", "소전", "시메트라",
             "토르비욘", "트레이서", "위도우메이커", "벤처", "프레야", "아나", "바티스트", "브리기테", "일리아리", "키리코", "라이프위버",
             "루시우", "메르시", "모이라", "주노", "젠야타", "엠레", "시에라", "라마트라", "D.Mon", "독트린", "안란", "벤데타", "시온", "허드슨", "우양", "미즈키",
             "제트팩 캣")
OW_ALIASES = {"디바": "D.Va", "솔져": "솔저: 76", "솔저": "솔저: 76", "솔저76": "솔저: 76", "정크퀸": "정커퀸", "위도우": "위도우메이커", "위도": "위도우메이커"}


def parse_overwatch_patches(page: str, base: str = OW_BASE) -> list[PatchEntry]:
    """The "패치 노트 – YYYY년 M월 D일" posts on Nexon's board page. The page embeds its posts in __NUXT_DATA__: one flat
    JSON array where each field of a post object is the position of its value in that array, not the value itself.
    The key is the date (ow-YYYY-MM-DD), as when Blizzard's site was read, so a patch already announced is not again. An appendix
    ("... 12월 9일 - 부록") has the date of the note it belongs to and a key of its own: it once took that note's place."""
    m = _OW_NUXT.search(page)
    if not m:
        return []
    try:
        arr = json.loads(m.group(1))
    except ValueError:
        return []
    if not isinstance(arr, list):
        return []
    at = lambda i: arr[i] if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(arr) else None
    found: dict[str, PatchEntry] = {}
    for x in arr:
        if not isinstance(x, dict) or "newsNo" not in x or "title" not in x:
            continue
        no, title = at(x["newsNo"]), at(x["title"])
        if not isinstance(no, int) or isinstance(no, bool) or not isinstance(title, str):
            continue
        t = _OW_TITLE.search(title)
        if not t:
            continue
        day = date(int(t.group(1)), int(t.group(2)), int(t.group(3)))
        more = title[t.end():].strip(" -–—")
        key = f"ow-{day.isoformat()}" + (f"-{more}" if more else "")
        found.setdefault(key, PatchEntry(key, title.strip(), f"{base}/news/patchnotes/{no}", day, bool(more)))
    return list(found.values())


class Overwatch:
    key = "overwatch"
    label = "옵치"
    subject = "오버워치 영웅"
    aliases = OW_ALIASES

    def __init__(self, get=lambda url: http_text(url, OW_HEADERS), today=lambda: datetime.now(KST).date()):
        self._get = get
        self._today = today
        self._cache = Cache()

    def patches(self) -> list[PatchEntry]:
        return sorted(self._cache.get("patches", 600, lambda: parse_overwatch_patches(self._get(OW_LIST))),
                      key=lambda e: (e.day or date.min, not e.extra), reverse=True)

    def _page(self, entry: PatchEntry) -> str:
        return self._cache.get(f"page:{entry.url}", 6 * HOUR, lambda: self._get(entry.url))

    def heroes(self) -> list[str]:
        names = set(_OW_KNOWN)
        try:
            for entry in self.patches()[:2]:
                names |= {htmllib.unescape(n) for n in _OW_NAME.findall(self._page(entry))}
        except Exception:
            pass
        return sorted(names)

    def patch_text(self, entry: PatchEntry) -> list[str]:
        """The body of one patch post: from under its heading (the posted-when line dropped) to the share buttons. What a 5v5 part has in
        italics holds for 6v6 as well, which it says once at the top: here every such line says so itself."""
        page = self._page(entry)
        if "기울임꼴" in page:
            page = _OW_BOTH.sub(r"<li>\1 (5대5·6대6 공통)</li>", page)
        lines = html_lines(page, ("h4",))
        start = next((i for i, l in enumerate(lines) if _OW_HEADING.search(l) and "|" not in l), None)
        if start is None:
            return []
        body = lines[start + 1:]
        if body and _OW_POSTED.fullmatch(body[0]):
            body = body[1:]
        end = next((i for i, l in enumerate(body) if l.startswith("URL 공유하기")), len(body))
        return body[:end]

    def facts(self, name: str) -> str:
        return f"[{name}]\n(공식 영웅 정보 자료는 없고, 아래 패치노트 변경 내용만 근거다)"


# ----------------------------------------------------------------------------------------------------------- Eternal Return
class EternalReturn:
    """Eternal Return's patch notes in the shape of the other games', to answer what a patch changed."""
    key = "eternal_return"

    def __init__(self, notes):
        self._notes = notes

    def patches(self) -> list[PatchEntry]:
        return [PatchEntry(str(p.id), p.title, p.url, patch_day(p)) for p in self._notes.newest()]

    def patch_text(self, entry: PatchEntry) -> list[str]:
        return self._notes.text(int(entry.key)).splitlines()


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


def _maple_note(page: str) -> list[str]:
    """The text of an update note under its headings, marked **so**: they are the numbered list the note opens with. What players
    wrote under the note is no part of it."""
    start = page.find(">", page.find("new_board_con")) + 1
    depth, end = 1, len(page)
    for m in re.finditer(r"<(/?)div\b[^>]*>", page[start:]):
        depth += -1 if m.group(1) else 1
        if not depth:
            end = start + m.start()
            break
    lines = html_lines(page[start:end])
    titles = []
    while len(titles) < len(lines) and (m := re.match(r"\d+\.\s*(.+)", lines[len(titles)])):
        titles.append(m.group(1).strip())
    if "new_board_con" not in page or not titles:
        raise NewsError("update note without its contents")
    body = lines[len(titles):]
    twice = {a for a, b in zip(body, body[1:]) if a == b}           # how the page writes a heading, nearly always
    out: list[str] = []
    for i, line in enumerate(body):
        if line in titles and (line not in twice or body[i + 1:i + 2] == [line]):
            out.append(f"**{line}**")
        elif out and not (out[-1] == f"**{line}**"):
            out.append(line)
    return out


class MapleStory:
    key = "maple"
    wordy = True            # its notes explain (who gets in, until when) rather than list numbers, and are far too long to be read whole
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
        return self._cache.get(entry.url, 3600, lambda: _maple_note(self._get(entry.url)))

    def facts(self, name: str) -> str:
        return f"[{name}]"
