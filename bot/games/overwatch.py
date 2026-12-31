"""An Overwatch player as one card, in four views: everything together, ranked (the newest season), quick play, and season by season.
Two sources, no key: Nexon's own site (Korean Battle.net accounts, whose games are recorded only there since 2026-08-12) and OverFast,
which reads Blizzard's public profiles (Steam and foreign accounts). Neither is a promised API, so anything unreadable counts as
"unavailable" and the other source still gets its chance. Only people with a public profile can be found."""
import json
import logging
import re
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime

from bot.er.news import KST, NewsError
from bot.games import analysis, cards
from bot.games.cardkit import ACCENT, BODY, BOTTOM, GAP, INK, MUTED, RX, SIDE, WIDTH, X, Canvas, pct, rate_color, tint_of
from bot.games.common import Cache, http_status, http_text
from bot.games.wfprofile import ProfileError

log = logging.getLogger(__name__)
NEXON, OVERFAST = "https://overwatch-api.nexon.com", "https://overfast-api.tekrop.fr"
HEADERS = {"User-Agent": "YunsooBot/1.0 (Discord bot)", "Accept": "application/json"}    # Nexon turns away a script that calls itself a browser
NEXON_SINCE = datetime(2026, 8, 12, tzinfo=KST).timestamp()                              # a Blizzard record older than this may have moved to Nexon
FOOTER = "넥슨·Blizzard가 보증하지 않음 · 데이터: 넥슨 오버워치 홈페이지, OverFast"
TIERS = {"bronze": "브론즈", "silver": "실버", "gold": "골드", "platinum": "플래티넘", "emerald": "에메랄드", "diamond": "다이아몬드", "master": "마스터",
         "grandmaster": "그랜드마스터", "champion": "챔피언"}
ROLES = {"tank": "돌격", "damage": "공격", "support": "지원", "open": "자유"}
KEYS = ("games", "wins", "draws", "seconds", "elims", "deaths", "assists", "damage", "healing")
SHOWN, SHOWN_QUICK, SEASONS = 5, 7, 8           # heroes on a page, heroes on the quick play page, seasons on theirs
TABS = {"all": "전체", "comp": "경쟁전", "quick": "빠른 대전", "season": "시즌별 경쟁전"}
FACE = (0.5, 0.42)                             # where the face is in a hero's portrait
_cache = Cache()


@dataclass
class Player:
    name: str
    tag: str
    source: str
    avatar: str = ""
    namecard: str = ""
    endorsement: int = 0
    updated: float | None = None
    ranks: dict[str, tuple[str, int]] = field(default_factory=dict)       # role -> (tier, division)
    quick: dict | None = None                                             # totals (KEYS), None without games
    comp: dict | None = None
    comp_season: int | None = None                                        # the season, when `comp` covers just one
    heroes: list[tuple[str, dict]] = field(default_factory=list)          # (Korean name or English key, totals), longest first
    quick_heroes: list[tuple[str, dict]] = field(default_factory=list)
    seasons: list[tuple[int | None, dict, list[tuple[str, dict]]]] = field(default_factory=list)   # ranked, newest first: (season, totals, heroes). Blizzard has the last one only
    rank_season: int | None = None                                        # the season the tiers are of
    comp_heroes: list[tuple[str, dict]] = field(default_factory=list)
    queues: dict[int | None, dict[str, tuple[dict, list[tuple[str, dict]]]]] = field(default_factory=dict)   # season (None: all of them) -> role or open queue
    stale: bool = False                                                   # Nexon could not be asked, so this may be an old record

    @property
    def total(self) -> dict:
        return _add(self.quick or _zero(), self.comp or _zero())


def _zero() -> dict:
    return dict.fromkeys(KEYS, 0)


def _add(a: dict, b: dict) -> dict:
    return {k: a[k] + b[k] for k in KEYS}


def _merge(heroes: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    out: dict[str, dict] = {}
    for name, t in heroes:
        out[name] = _add(out.get(name) or _zero(), t)
    return sorted(((n, t) for n, t in out.items() if t["seconds"] > 0), key=lambda x: -x[1]["seconds"])


def split_tag(account: str) -> tuple[str, str]:
    m = re.fullmatch(r"\s*([^\s#:]{2,12})\s*#\s*(\d{3,8})\s*", account)
    if not m:
        raise ProfileError("bad_account", account)
    return m.group(1), m.group(2)


def _tier(text: str) -> str:
    key = str(text).lower()
    return "champion" if key == "ultimate" else key


# --- Nexon ----------------------------------------------------------------------------------------------------------------
_NEXON_ROLES = {"돌격": "tank", "공격": "damage", "지원": "support", "역할 없음": "open"}
_NEXON_ALL = "모든 영웅"
_POOL = "MouseKeyboard"                         # Nexon's own page counts keyboard-and-mouse games only
_NEXON_STATS = {"치른 게임": "games", "승리한 게임": "wins", "무승부 게임": "draws", "플레이 시간": "seconds", "처치": "elims", "죽음": "deaths", "지원": "assists",
                "영웅에게 준 피해": "damage", "치유": "healing"}


def _nexon_totals(stats: list) -> dict:
    out, seen = _zero(), set()
    for s in stats or []:
        key = _NEXON_STATS.get(s.get("stat"))
        if not key or key in seen:              # the same name comes again with another meaning: the first one counts
            continue
        seen.add(key)
        text = str(s.get("amount") or "0").replace(",", "")
        if key == "seconds":
            sec = 0
            for part in text.split(":"):
                sec = sec * 60 + int(part)
            out[key] = sec
        else:
            out[key] = int(float(text))
    return out


def _nexon_mode(groups: list[dict]) -> tuple[dict | None, list[tuple[str, dict]]]:
    if not groups:
        return None, []
    total, heroes = _zero(), []
    for t in (t for g in groups for t in g.get("statsByType") or []):
        if t.get("statType") == _NEXON_ALL:
            total = _add(total, _nexon_totals(t.get("stats")))
        elif t.get("statType") not in (*_NEXON_ROLES, None):
            heroes.append((t["statType"], _nexon_totals(t.get("stats"))))
    return total, heroes


_SEASON = re.compile(r"Stats - OW2 Ranked - Season (\d+)(?: |$)")         # may go on with RoleQueue or OpenQueue


def _queues(groups: list[dict]) -> dict[str, tuple[dict, list[tuple[str, dict]]]]:
    """Ranked games by how the team is made up, where every one of them says so: role queue and open queue have rules and sizes of their own."""
    by: dict[str, list[dict]] = {}
    for g in groups:
        m = re.search(r"(Role|Open) ?Queue", g.get("rulesetGroup") or "")
        by.setdefault({"Role": "역할 고정", "Open": "자유 역할"}[m.group(1)] if m else "", []).append(g)
    if "" in by:
        return {}
    split = {name: _nexon_mode(gs) for name, gs in by.items()}
    return {name: (total, _merge(heroes)) for name, (total, heroes) in split.items() if total["games"]}


def parse_nexon(d: dict) -> Player:
    if d.get("visibility") != "PublicVisibility":
        raise ProfileError("hidden")
    name, _, tag = d["battleTag"].partition("#")
    groups = [g for g in d.get("heroStatsByGameMode") or [] if g.get("inputPool") == _POOL]
    quick, quick_heroes = _nexon_mode([g for g in groups if g.get("gameMode") == "UnrankedStatGameMode"])
    ranked = [g for g in groups if g.get("gameMode") == "RankedStatGameMode" or
              re.match(r"Stats - (?:(?:OW2 )?Ranked - Season \d|Competitive Open Queue )", g.get("rulesetGroup") or "")]
    comp, comp_heroes = _nexon_mode(ranked)
    by_season: dict[int, list[dict]] = {}
    for g in groups:
        m = _SEASON.match(g.get("rulesetGroup") or "")
        if m:
            by_season.setdefault(int(m.group(1)), []).append(g)
    seasons = []
    for n in sorted(by_season, reverse=True):
        total, heroes = _nexon_mode(by_season[n])
        seasons.append((n, total, _merge(heroes)))
    ranks, rank_season = {}, None
    for r in (r for s in d.get("rankedProgression") or [] for r in s.get("seasonData") or []):
        role, tier = _NEXON_ROLES.get(r.get("role")), r.get("levelTier")
        m = re.search(r"Season (\d+)", str(r.get("rulesetQueue"))) if r.get("inputPool") == _POOL else None
        rank_season = max(rank_season or 0, int(m.group(1))) if m else rank_season
        if role and r.get("inputPool") == _POOL and tier and tier != "UnknownTier":
            ranks[role] = (_tier(re.sub(r"Tier$", "", tier)), r.get("rankSubTier") or 0)
    pub = d.get("alwaysPublicData") or {}
    try:
        updated = datetime.fromisoformat(str(d.get("lastUpdatedDate")).replace(" ", "T")).replace(tzinfo=KST).timestamp()
    except ValueError:
        updated = None
    return Player(name, tag, "nexon", pub.get("avatarPortraitUrl") or "", pub.get("nameplateUrl") or "", (pub.get("endorsementInfo") or {}).get("endorsementLevel") or 0,
                  updated, ranks, quick, comp, None, _merge(quick_heroes + comp_heroes), _merge(quick_heroes), seasons, rank_season,
                  _merge(comp_heroes), {s: split for s, gs in [(None, ranked), *by_season.items()] if (split := _queues(gs))})


# --- Blizzard, through OverFast --------------------------------------------------------------------------------------------
def _blizzard_mode(mode: dict | None) -> tuple[dict | None, list[tuple[str, dict]]]:
    career = (mode or {}).get("career_stats") or {}
    if not career.get("all-heroes"):
        return None, []
    # a hero's wins are too low in career_stats at times; the comparison table has them right
    won = {x["hero"]: x["value"] for x in ((mode.get("heroes_comparisons") or {}).get("games_won") or {}).get("values") or []}

    def totals(categories, wins=None) -> dict:
        v = {s["key"]: s["value"] for c in categories or [] for s in c.get("stats") or []}

        def n(key):
            return v[key] if isinstance(v.get(key), (int, float)) else 0
        wins = n("games_won") if wins is None else wins
        return {"games": n("games_played"), "wins": wins, "draws": max(0, n("games_played") - wins - n("games_lost")) if "games_lost" in v else 0,
                "seconds": n("time_played"), "elims": n("eliminations"), "deaths": n("deaths"), "assists": n("assists"),
                "damage": n("hero_damage_done"), "healing": n("healing_done")}
    return totals(career["all-heroes"]), [(h, totals(c, won.get(h))) for h, c in career.items() if h != "all-heroes" and c]


def parse_blizzard(body: dict, tag: str) -> Player:
    summary, stats = body.get("summary") or {}, body.get("stats") or {}
    platform = "pc" if stats.get("pc") else "console" if stats.get("console") else None
    if not platform:                                                       # a private profile has a name and no numbers
        raise ProfileError("hidden")
    ranked = (summary.get("competitive") or {}).get(platform) or {}
    quick, quick_heroes = _blizzard_mode(stats[platform].get("quickplay"))
    comp, comp_heroes = _blizzard_mode(stats[platform].get("competitive"))  # this season only
    ranks = {role: (_tier(ranked[role]["division"]), ranked[role].get("tier") or 0) for role in ROLES if ranked.get(role)}
    season = ranked.get("season")
    return Player(summary["username"], tag, "blizzard", summary.get("avatar") or "", summary.get("namecard") or "", (summary.get("endorsement") or {}).get("level") or 0,
                  summary.get("last_updated_at"), ranks, quick, comp, season if comp else None, _merge(quick_heroes + comp_heroes), _merge(quick_heroes),
                  [(season, comp, _merge(comp_heroes))] if comp else [], season, _merge(comp_heroes))


# --- asking ------------------------------------------------------------------------------------------------------------------
def _ask(url: str, get) -> dict | None:
    """The reply, None for "no such person"."""
    try:
        return json.loads(get(url, HEADERS))
    except ValueError as e:
        raise ProfileError("unavailable", "no json") from e
    except NewsError as e:
        status = http_status(e)
        if status == 404:
            return None
        raise ProfileError("rate" if status == 429 else "unavailable", f"overwatch {status}") from e


def _read(parse, *args) -> Player:
    try:
        return parse(*args)
    except ProfileError:
        raise
    except Exception as e:
        log.exception("an overwatch reply could not be read (did its shape change?)")
        raise ProfileError("unavailable", "unreadable") from e


def _nexon(name: str, tag: str, get) -> Player | None:
    def data(path):
        body = _ask(NEXON + path, get) or {}
        if body.get("status") != "success":                                # failures come as HTTP 200 with a status inside
            raise ProfileError("unavailable", "nexon said no")
        return body.get("data")
    want = f"{name}#{tag}"
    hit = next((x for x in data(f"/Profile/search?q={urllib.parse.quote(want, safe='')}") or [] if str(x.get("battleTag")).lower() == want.lower()), None)
    return _read(parse_nexon, data(f"/Profile/{hit['bnetAccountId']}")) if hit else None


def _blizzard(name: str, tag: str, get) -> Player | None:
    body = _ask(f"{OVERFAST}/players/{urllib.parse.quote(f'{name}-{tag}', safe='')}", get)
    return _read(parse_blizzard, body, tag) if body else None


def fetch(account: str, get=http_text) -> Player:
    """Nexon first, then Blizzard. If Nexon could not be asked, "no such person" is never said on Blizzard's word alone."""
    name, tag = split_tag(account)

    def load():
        failed = None
        try:
            p = _nexon(name, tag, get)
        except ProfileError as e:
            if e.kind == "hidden":
                raise
            p, failed = None, e
        if p:
            return p
        try:
            p = _blizzard(name, tag, get)
        except ProfileError as e:
            raise failed or e
        if not p:
            raise failed or ProfileError("hidden")
        p.stale = bool(failed) or bool(p.updated and p.updated < NEXON_SINCE)
        return p
    return _cache.get(f"ow:{name}#{tag}".lower(), 300, load)


def _heroes(get) -> dict[str, dict]:
    """Every hero by Korean name and by English key; {} if the list can't be had (then: no portraits)."""
    try:
        return _cache.get("heroes", 6 * 3600, lambda: {k: h for h in json.loads(get(f"{OVERFAST}/heroes?locale=ko-kr", HEADERS)) for k in (h["name"], h["key"])})
    except Exception:
        return {}


# --- the card ------------------------------------------------------------------------------------------------------------------
def season_name(n: int) -> str:
    """The sources count seasons on and on; the game starts over every year since 2026 (six seasons a year)."""
    return f"{2026 + (n - 21) // 6} 시즌 {(n - 21) % 6 + 1}" if n > 20 else f"시즌 {n}"


def clock(seconds: float, whole_from: int = 100) -> str:
    """"657시간", "9시간 24분". From `whole_from` hours on the minutes are left out."""
    h, m = divmod(round(seconds / 60), 60)
    return f"{h:,}시간" if h >= whole_from else f"{h}시간" + (f" {m}분" if m else "") if h else f"{m}분"


def _day(at: float, now: float) -> str:
    d, today = datetime.fromtimestamp(at, KST), datetime.fromtimestamp(now, KST)
    return (f"{d.year}년 " if d.year != today.year else "") + f"{d.month}월 {d.day}일"


def _losses(t: dict) -> int:
    return max(0, t["games"] - t["wins"] - t["draws"])


def _kda(t: dict) -> str:
    return f"{(t['elims'] + t['assists']) / max(1, t['deaths']):.2f}"


def _per10(t: dict, key: str) -> float:
    return t[key] * 600 / t["seconds"] if t["seconds"] else 0


def _rate(t: dict) -> float | None:
    return t["wins"] / t["games"] if t["games"] else None


def tier_text(rank: tuple[str, int]) -> str:
    return f"{TIERS.get(rank[0], rank[0])} {rank[1] or ''}".strip()


def _mode_box(c: Canvas, title: str, t: dict | None, y: float, h: float, note: str = "") -> None:
    accent, x0, x1 = cards.ACCENTS["overwatch"], X + 20, X + SIDE - 20
    c.panel((X, y, X + SIDE, y + h), accent, 0.16)
    if not t or not t["games"]:
        c.muted((x0, y + 28), title)
        c.muted((X + SIDE / 2, y + h / 2 + 12), "기록이 없음", anchor="mm")
        return
    games = f"{t['games']:,}판"
    c.muted((x0, y + 28), title, max_w=x1 - x0 - c.width(games, 22) - 10)
    c.muted((x1, y + 28), games, anchor="rm")
    c.text((x0, y + 70), pct(_rate(t)), 36, True, rate_color(_rate(t)))
    c.text((x1, y + 72), f"{t['wins']:,}승 {_losses(t):,}패", 24, True, anchor="rm", max_w=176)
    c.split_bar(x0, y + 98, x1 - x0, t["wins"], _losses(t), 12, t["draws"])
    c.muted((x0, y + h - 28), note or f"KDA {_kda(t)}")
    c.muted((x1, y + h - 28), clock(t["seconds"]), anchor="rm")


def _rank_box(c: Canvas, role: str, rank: tuple[str, int] | None, x: float, y: float, w: float, h: float, note: str = "") -> None:
    icon, narrow = cards.asset(f"ow_{rank[0]}" if rank else f"ow_role_{role}"), w < 280
    size, ix, tx = min(82 if narrow else 92, h - 6), x + (46 if narrow else 58), x + (94 if narrow else 114)
    c.panel((x, y, x + w, y + h), tint_of(icon) if rank else None, 0.42)
    c.icon(icon, ix, y + h / 2, size if rank else size * 0.58)
    c.muted((tx, y + h / 2 - 17), ROLES[role] + note, max_w=x + w - tx - 10)
    c.text((tx, y + h / 2 + 16), tier_text(rank) if rank else "배치 전", 27, True, INK if rank else MUTED, max_w=x + w - tx - 10)


def _per10_values(t: dict) -> list[tuple[str, str]]:
    return [("처치", f"{_per10(t, 'elims'):.1f}"), ("죽음", f"{_per10(t, 'deaths'):.1f}"), ("도움", f"{_per10(t, 'assists'):.1f}"),
            ("피해", f"{_per10(t, 'damage'):,.0f}"), ("치유", f"{_per10(t, 'healing'):,.0f}")]


def _averages(c: Canvas, t: dict) -> None:
    c.panel((RX, BODY, WIDTH - X, BODY + 92), cards.ACCENTS["overwatch"], 0.2)
    c.text((RX + 24, BODY + 46), "10분 평균", 26, True)
    for i, (name, value) in enumerate(_per10_values(t)):
        c.stack(RX + 244 + i * 118, BODY + 46, value, name, 30, max_w=108)


def _hero_list(c: Canvas, heroes: list[tuple[str, dict]], count: int, top: float, pics: dict, name_of) -> None:
    columns = [("승률", 356, lambda v: pct(_rate(v))), ("KDA", 446, _kda), ("10분 처치", 538, lambda v: f"{_per10(v, 'elims'):.1f}"),
               ("피해", 632, lambda v: f"{_per10(v, 'damage'):,.0f}"), ("치유", 722, lambda v: f"{_per10(v, 'healing'):,.0f}")]
    c.muted((RX + 6, top + 13), "오래 한 영웅")
    for label, x, _ in columns:
        c.muted((RX + x, top + 13), label, anchor="mm")

    def row(item, y, h):
        (hero, v), cy, art = item, y + h / 2, pics.get(item[0])
        if not c.game_row(y, h, tint_of(art) or ACCENT, art, edge=False, strength=0.5, size=128, focus=FACE):
            c.face(None, RX + 58, cy, 54)
        c.text((RX + 132, cy - 14), name_of(hero), 26, True, max_w=176)
        c.muted((RX + 132, cy + 17), f"{v['games']:,}판 · {clock(v['seconds'], 10)}", max_w=176)
        for label, x, value in columns:
            c.text((RX + x, cy), value(v), 28, True, rate_color(_rate(v)) if label == "승률" else INK, "mm", 86)
    c.games(heroes, count, row, top + 30)


def _all_page(c: Canvas, p: Player, y: float, pics: dict, name_of) -> None:
    """Left: quick play and ranked. Right: the tiers (or, for someone without one, the averages) and the heroes played longest."""
    h = (BOTTOM - y - GAP) / 2
    _mode_box(c, "빠른 대전", p.quick, y, h)
    _mode_box(c, "경쟁전", p.comp, y + h + GAP, h, season_name(p.comp_season) if p.comp_season else "")
    if p.ranks:                                                              # three boxes: a tier in open queue takes the place of a role without one
        shown = sorted(ROLES, key=lambda r: r not in p.ranks)[:3]
        w = (WIDTH - X - RX - 2 * GAP) / 3
        for i, role in enumerate(r for r in ROLES if r in shown):
            _rank_box(c, role, p.ranks.get(role), RX + i * (w + GAP), BODY, w, 92)
    else:
        _averages(c, p.total)
    _hero_list(c, p.heroes, SHOWN, BODY + 92 + GAP, pics, name_of)


def _comp_page(c: Canvas, p: Player, y: float, season: int | None, t: dict, heroes: list, pics: dict, name_of) -> None:
    """Left: the tier of every role. Right: the averages of the season and its heroes."""
    roles = [r for r in ROLES if r != "open" or "open" in p.ranks]
    other = f" · {season_name(p.rank_season)}" if p.rank_season and season and p.rank_season != season else ""   # no ranked games yet in the new season
    pitch = (BOTTOM + GAP - y) / len(roles)
    for i, role in enumerate(roles):
        _rank_box(c, role, p.ranks.get(role), X, y + i * pitch, SIDE, pitch - GAP, other)
    _averages(c, t)
    _hero_list(c, heroes, SHOWN, BODY + 92 + GAP, pics, name_of)


def _quick_page(c: Canvas, p: Player, y: float, pics: dict, name_of) -> None:
    c.panel((X, y, X + SIDE, BOTTOM), cards.ACCENTS["overwatch"], 0.16)
    c.text((X + 20, y + 36), "10분 평균", 26, True)
    values, top = _per10_values(p.quick), y + 64
    for i, (name, value) in enumerate(values):
        cy = top + (i + 0.5) * (BOTTOM - 12 - top) / len(values)
        c.muted((X + 20, cy), name, 24)
        c.text((X + SIDE - 20, cy), value, 32, True, anchor="rm", max_w=170)
    _hero_list(c, p.quick_heroes, SHOWN_QUICK, BODY, pics, name_of)


def _season_page(c: Canvas, p: Player, pics: dict) -> float:
    """One row a season: as long a bar as games were played, the three heroes played longest before it. Returns where the rows end."""
    accent, right = cards.ACCENTS["overwatch"], WIDTH - X
    columns = [("판수", 816, 24, lambda t: f"{t['games']:,}판"), ("승률", 896, 28, lambda t: pct(_rate(t))), ("KDA", 972, 26, _kda),
               ("플레이", 1052, 24, lambda t: f"{t['seconds'] / 3600:,.0f}시간" if t["seconds"] >= 3600 else clock(t["seconds"]))]
    for label, x in [*((label, x) for label, x, _, _ in columns), ("많이 한 영웅", X + 246), ("승패", X + 456)]:
        c.muted((x, BODY + 14), label, anchor="mm")
    top, shown = BODY + 32, p.seasons[:SEASONS]
    pitch, most = (BOTTOM + GAP - top) / SEASONS, max(t["games"] for _, t, _ in shown) or 1
    for i, (season, t, heroes) in enumerate(shown):
        y, faces = top + i * pitch, [pics.get(h) for h, _ in heroes[:3]]
        cy, tint = y + (pitch - GAP) / 2, (tint_of(faces[0]) if faces else None) or accent
        c.panel((X, y, right, y + pitch - GAP), tint, 0.42, edge=tint)
        c.text((X + 22, cy), season_name(season) if season else "이번 시즌", 26, True, max_w=142)
        for j, face in enumerate(faces):
            c.face(face, X + 200 + j * 46, cy, 44)
        c.split_bar(X + 326, cy - 8, 260 * max(0.12, t["games"] / most), t["wins"], _losses(t), 16, t["draws"])
        c.muted((X + 750, cy), f"{t['wins']:,}승 {_losses(t):,}패", anchor="rm", max_w=146)
        for label, x, size, value in columns:
            c.text((x, cy), value(t), size, True, rate_color(_rate(t)) if label == "승률" else INK, "mm", 84)
    return top + len(shown) * pitch - GAP


def card(p: Player, get=http_text, now: float | None = None, tab: str = "all") -> bytes:
    now, accent, table = now or time.time(), cards.ACCENTS["overwatch"], _heroes(get)
    season, t, heroes = None, _zero(), []
    if tab == "all":
        title, t, heroes, none = "전체 기록", p.total, p.heroes[:SHOWN], "아직 기록이 없음"
    elif tab == "quick":
        title, t, heroes, none = "모두 합친 기록", p.quick or t, p.quick_heroes[:SHOWN_QUICK], "빠른 대전 기록이 없음"
    else:
        none = "경쟁전 기록이 없음"
        if p.seasons:
            season, t, heroes = p.seasons[0]
        title, heroes = season_name(season) if season else "경쟁전", heroes[:SHOWN]
    used = [h for h, _ in heroes]
    if tab == "season":
        used = [h for _, _, hs in p.seasons[:SEASONS] for h, _ in hs[:3]]
    favorite = max(used, key=used.count) if used else ""                    # (the first of them, on a page where each comes once)
    pics = cards.fetch_named({"avatar": p.avatar, "namecard": p.namecard, **{h: table.get(h, {}).get("portrait") for h in dict.fromkeys(used)}})

    def name_of(hero):
        return table.get(hero, {}).get("name") or hero

    cards.add_facts([f"{p.name} / 오버워치 2 / 추천 레벨 {p.endorsement}", *(f"{ROLES[r]} 티어: {tier_text(v)}" for r, v in p.ranks.items()),
                     f"{TABS[tab]} {t['games']:,}판, 승률 {pct(_rate(t))}, KDA {_kda(t)}, 플레이 {clock(t['seconds'])}" if t["games"] else "기록 없음",
                     *(f"오래 한 영웅 {name_of(h)}: {clock(v['seconds'])}, 승률 {pct(_rate(v))}, KDA {_kda(v)}" for h, v in heroes),
                     analysis.overwatch(p, tab, name_of, lambda h: table.get(h, {}).get("role"), tier_text, season_name)])
    ranks_only = tab == "comp" and not t["games"] and bool(p.ranks)
    c = Canvas(WIDTH if t["games"] else 980 if ranks_only else 900)
    c.header(p.name, f"#{p.tag}", detail=" · ".join([TABS[tab], *([f"{_day(p.updated, now)} 갱신"] if p.updated else [])]), emblem=pics.get("avatar"), circle=True,
             card=pics.get("namecard"), art=pics.get(favorite), art_w=270, accent=accent, size=230, focus=FACE,
             badge=cards.asset(f"ow_endorsement_{p.endorsement}"), note="최신 기록이 아닐 수 있음" if p.stale else "")
    if ranks_only:
        roles = [r for r in ROLES if r != "open" or "open" in p.ranks]
        w = (c.w - 2 * X - (len(roles) - 1) * GAP) / len(roles)
        for i, role in enumerate(roles):
            _rank_box(c, role, p.ranks.get(role), X + i * (w + GAP), BODY, w, 100)
        c.panel((X, BODY + 108, c.w - X, BODY + 208), accent, 0.14)
        c.text((c.w / 2, BODY + 158), "경쟁전 기록이 없음", 30, True, INK, "mm")
        return c.png(c.footer(FOOTER, BODY + 208))
    if not t["games"]:
        return c.png(c.footer(FOOTER, c.empty("기록 없음", none) - X))
    if tab == "season":
        return c.png(c.footer(FOOTER, _season_page(c, p, pics)))
    y = c.record(title, t["wins"], _losses(t), f"KDA {_kda(t)}", f"{t['games']:,}판", games=t["games"], note=f"플레이 {clock(t['seconds'])}", accent=accent)
    if tab == "all":
        _all_page(c, p, y, pics, name_of)
    elif tab == "comp":
        _comp_page(c, p, y, season, t, heroes, pics, name_of)
    else:
        _quick_page(c, p, y, pics, name_of)
    return c.png(c.footer(FOOTER))
