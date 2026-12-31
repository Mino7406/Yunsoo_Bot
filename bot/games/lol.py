"""A League of Legends player from Riot's own API (needs RIOT_API_KEY): both ranks, the last 20 games and what they add up to,
drawn as one card. Finished games never change, so a player's games are kept on disk and only new ones are asked for: the key's
limit (about 100 calls in two minutes) is shared with whatever else uses it. Every failure is a ProfileError."""
import hashlib
import json
import threading
import time
import urllib.parse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

from bot.er.news import NewsError
from bot.games import analysis, cards
from bot.games.cardkit import (BODY, BOTTOM, HOLE, INK, MUTED, RX, SIDE, WIDTH, WIN, X, Canvas, ago, pct, rate_color, result_color, tint_of)
from bot.games.common import Cache, http_status, http_text
from bot.games.modes import LOL_QUEUES
from bot.games.wfprofile import ProfileError

ASIA, KR = "https://asia.api.riotgames.com", "https://kr.api.riotgames.com"
DDRAGON = "https://ddragon.leagueoflegends.com"
EMBLEM = "https://raw.communitydragon.org/latest/plugins/rcp-fe-lol-static-assets/global/default/images/ranked-emblem/emblem-{}.png"
GAMES, SHOWN, KEPT = 20, 5, 100              # games in the numbers, in the list, on disk for each player
MIN_SECONDS = 180                            # shorter is a remake
CALLS_S, CALLS_WINDOW, WINDOW_S = 15, 90, 120   # below Riot's 20 in a second and 100 in two minutes
MAX_WAIT_S = 10
STORE = Path("cache/games/lol")

TIERS = {"IRON": "아이언", "BRONZE": "브론즈", "SILVER": "실버", "GOLD": "골드", "PLATINUM": "플래티넘", "EMERALD": "에메랄드",
         "DIAMOND": "다이아몬드", "MASTER": "마스터", "GRANDMASTER": "그랜드마스터", "CHALLENGER": "챌린저"}
APEX = {"MASTER", "GRANDMASTER", "CHALLENGER"}                      # these have no divisions
DIVISIONS = {"I": 1, "II": 2, "III": 3, "IV": 4}
TABS = {"all": ("전체", ()), "solo": ("솔랭", (420,)), "flex": ("자랭", (440,)), "normal": ("일반", (400, 430, 480, 490)), "aram": ("칼바람", (450,)),
        "arena": ("아레나", (1700, 1710, 1750))}                                  # key -> (what the card calls it, Riot's queue numbers; none = every queue)
QUEUES = {q: label for queues in LOL_QUEUES.values() for q, label in queues.items()}
LANES = {"TOP": ("탑", "top"), "JUNGLE": ("정글", "jungle"), "MIDDLE": ("미드", "mid"), "BOTTOM": ("원딜", "adc"), "UTILITY": ("서폿", "support")}
MULTI = {2: "더블킬", 3: "트리플킬", 4: "쿼드라킬", 5: "펜타킬"}
MULTI_TINT = "#e5484d"
FOOTER = "Riot Games가 보증하지 않음 · 데이터: Riot API"
FACE = (0.5, 0.36)                           # where the face is in a champion's tile picture

_cache = Cache()
_calls: deque[float] = deque()
_calls_lock = threading.Lock()


@dataclass
class Rank:
    tier: str
    division: str
    lp: int
    wins: int
    losses: int

    @property
    def text(self) -> str:
        name = TIERS.get(self.tier, self.tier)
        return name if self.tier in APEX else f"{name} {DIVISIONS.get(self.division, self.division)}"


@dataclass
class Player:
    name: str
    tag: str
    level: int = 0
    icon: int = 0
    solo: Rank | None = None
    flex: Rank | None = None
    games: list[dict] = field(default_factory=list)     # compact() records, newest first


# --- asking Riot --------------------------------------------------------------------------------------------------------
def _wait_turn(clock=time.monotonic, sleep=time.sleep) -> None:
    """Hold a call back until it fits under the key's limits."""
    while True:
        with _calls_lock:
            now = clock()
            while _calls and now - _calls[0] >= WINDOW_S:
                _calls.popleft()
            recent = [t for t in _calls if now - t < 1]
            if len(_calls) >= CALLS_WINDOW:
                wait = WINDOW_S - (now - _calls[0])
            elif len(recent) >= CALLS_S:
                wait = 1 - (now - recent[0])
            else:
                _calls.append(now)
                return
        if wait > MAX_WAIT_S:
            raise ProfileError("rate", "own limit")
        sleep(wait + 0.01)


def _error(e: NewsError) -> ProfileError:
    status = http_status(e)
    kind = {404: "not_found", 400: "not_found", 401: "denied", 403: "denied", 429: "rate"}.get(status, "unavailable")
    return ProfileError(kind, f"riot {status}")


def _ask(url: str, key: str, get, sleep=time.sleep):
    for attempt in (0, 1):
        _wait_turn()
        try:
            return json.loads(get(url, {"X-Riot-Token": key}))
        except ValueError as e:
            raise ProfileError("unavailable", "riot sent no json") from e
        except NewsError as e:
            if attempt or http_status(e) != 429:
                raise _error(e) from e
            headers = getattr(e.__cause__, "headers", None)
            wait = headers.get("Retry-After") if headers else None
            sleep(min(MAX_WAIT_S, int(wait) if str(wait).isdigit() else 1))


def compact(raw: dict, puuid: str) -> dict | None:
    """What the card needs of one match for one player; None for a remake or a match they are not in."""
    info = raw.get("info") or {}
    people = info.get("participants") or []
    p = next((x for x in people if x.get("puuid") == puuid), None)
    if p is None or not (info.get("gameDuration") or 0) >= MIN_SECONDS or p.get("gameEndedInEarlySurrender"):
        return None
    team = [x for x in people if x.get("teamId") == p.get("teamId")]
    foe = next((x for x in people if x not in team and p.get("teamPosition") and x.get("teamPosition") == p["teamPosition"]), None)

    def cs(x):
        return (x.get("totalMinionsKilled") or 0) + (x.get("neutralMinionsKilled") or 0)

    def of_team(key):
        return sum(x.get(key) or 0 for x in team)
    styles = (p.get("perks") or {}).get("styles") or []
    picks = styles[0].get("selections") if styles else None
    return {"ts": (info.get("gameEndTimestamp") or info.get("gameCreation") or 0) / 1000, "seconds": info["gameDuration"], "queue": info.get("queueId") or 0,
            "win": bool(p.get("win")), "champ": p.get("championName") or "", "k": p.get("kills") or 0, "d": p.get("deaths") or 0, "a": p.get("assists") or 0,
            "cs": cs(p),
            "items": [p.get(f"item{i}") or 0 for i in range(7)], "spells": [p.get("summoner1Id") or 0, p.get("summoner2Id") or 0],
            "rune": picks[0].get("perk") or 0 if picks else 0, "style": (styles[1].get("style") or 0) if len(styles) > 1 else 0,
            "lane": p.get("teamPosition") or "",
            "multi": next((n for n, k in ((5, "pentaKills"), (4, "quadraKills"), (3, "tripleKills"), (2, "doubleKills")) if p.get(k)), 0),
            "team_kills": of_team("kills"), "team_deaths": of_team("deaths"),
            "dmg": p.get("totalDamageDealtToChampions") or 0, "team_dmg": of_team("totalDamageDealtToChampions"),
            "gold": p.get("goldEarned") or 0, "team_gold": of_team("goldEarned"), "vision": p.get("visionScore") or 0,
            **{"foe_" + k: v if foe else None for k, v in (("cs", foe and cs(foe)), ("gold", foe and foe.get("goldEarned") or 0), ("vision", foe and foe.get("visionScore") or 0))}}


def _store_file(puuid: str) -> Path:
    return STORE / (hashlib.sha1(puuid.encode()).hexdigest()[:20] + ".json")


def _ids(puuid: str, key: str, get, queues: tuple[int, ...]) -> list[str]:
    """The last GAMES match ids of these queues (all of them when none is given), newest first: a later match has a larger number."""
    url = f"{ASIA}/lol/match/v5/matches/by-puuid/{puuid}/ids?start=0&count={GAMES}"
    if len(queues) < 2:
        return _ask(url + "".join(f"&queue={q}" for q in queues), key, get)
    with ThreadPoolExecutor(max_workers=len(queues)) as pool:
        lists = list(pool.map(lambda q: _ask(f"{url}&queue={q}", key, get), queues))
    return sorted((i for ids in lists for i in ids), key=lambda i: int(i.rpartition("_")[2]), reverse=True)[:GAMES]


def _games(puuid: str, key: str, get, queues: tuple[int, ...] = ()) -> list[dict]:
    """The last GAMES games, newest first; the ones seen before come from disk. If Riot stops answering half way, the newest that
    did come are used (the card says how many it counted)."""
    ids = _ids(puuid, key, get, queues)
    file = _store_file(puuid)
    try:
        known = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        known = {}
    missing = [i for i in ids if i not in known or known[i] and "dmg" not in known[i]]      # (kept before the analysis needed more of a match)
    failed: ProfileError | None = None

    def load(match_id):
        nonlocal failed
        if failed:                                                       # no use in asking on
            return match_id, failed
        try:
            return match_id, compact(_ask(f"{ASIA}/lol/match/v5/matches/{match_id}", key, get), puuid)
        except ProfileError as e:
            if e.kind != "not_found":
                failed = e
            return match_id, e
    if missing:
        with ThreadPoolExecutor(max_workers=4) as pool:                  # a match is 100 KB or more: not all at once on a small VPS
            got = dict(pool.map(load, missing))
        known.update({i: g for i, g in got.items() if not isinstance(g, ProfileError)})
        order = [*ids, *(i for i in known if i not in ids)]
        known = {i: known[i] for i in order if i in known}
        known = dict(list(known.items())[:KEPT])
        try:
            STORE.mkdir(parents=True, exist_ok=True)
            file.write_text(json.dumps(known), encoding="utf-8")
        except OSError:
            pass
    out = []
    for i in ids:
        if i not in known:
            if failed:
                break                                                    # keep the games in a row, without a hole in the middle
            continue
        if known[i]:
            out.append(known[i])
    if failed and not out:
        raise failed
    return out


def fetch(name: str, tag: str, key: str, get=http_text, tab: str = "all") -> Player:
    """tab: which games to count (TABS). Who they are is asked once for all tabs."""
    who = f"{name}#{tag}".lower()

    def profile():
        q = urllib.parse.quote
        account = _ask(f"{ASIA}/riot/account/v1/accounts/by-riot-id/{q(name, safe='')}/{q(tag, safe='')}", key, get)
        with ThreadPoolExecutor(max_workers=2) as pool:
            summoner = pool.submit(_ask, f"{KR}/lol/summoner/v4/summoners/by-puuid/{account['puuid']}", key, get)
            entries = pool.submit(_ask, f"{KR}/lol/league/v4/entries/by-puuid/{account['puuid']}", key, get)
            return account, summoner.result(), entries.result()

    def load():
        account, summoner, entries = _cache.get(f"who:{who}", 120, profile)
        games = _games(account["puuid"], key, get, TABS[tab][1])
        ranks = {e.get("queueType"): Rank(e.get("tier") or "", e.get("rank") or "", e.get("leaguePoints") or 0, e.get("wins") or 0, e.get("losses") or 0)
                 for e in entries}
        return Player(account.get("gameName") or name, account.get("tagLine") or tag, summoner.get("summonerLevel") or 0, summoner.get("profileIconId") or 0,
                      ranks.get("RANKED_SOLO_5x5"), ranks.get("RANKED_FLEX_SR"), games)
    return _cache.get(f"lol:{tab}:{who}", 120, load)


# --- names and pictures ---------------------------------------------------------------------------------------------------
def _static(get=http_text) -> dict:
    """Champion names and the picture paths of spells and runes, in the newest data version."""
    def load():
        version = json.loads(get(f"{DDRAGON}/api/versions.json"))[0]
        champs, spells, runes = (json.loads(get(f"{DDRAGON}/cdn/{version}/data/ko_KR/{f}.json")) for f in ("champion", "summoner", "runesReforged"))
        return {"version": version, "champs": {c["id"]: c["name"] for c in champs["data"].values()},
                "spells": {int(s["key"]): s["image"]["full"] for s in spells["data"].values()},
                "runes": {r["id"]: r["icon"] for tree in runes for slot in tree["slots"] for r in slot["runes"]} | {tree["id"]: tree["icon"] for tree in runes}}
    return _cache.get("static", 6 * 3600, load)


def _pictures(p: Player, s: dict, get=http_text) -> tuple[dict, dict]:
    """(champion id -> Korean name, picture name -> bytes)."""
    try:
        table = _static(get)
    except Exception:
        table = {"version": "", "champs": {}, "spells": {}, "runes": {}}
    base = f"{DDRAGON}/cdn/{table['version']}/img"
    urls: dict = {f"art{c}": f"{DDRAGON}/cdn/img/champion/tiles/{c}_0.jpg" for c in {*(c for c, *_ in s["champs"]), *(g["champ"] for g in p.games[:SHOWN])} if c}
    urls |= {f"emblem{r.tier}": EMBLEM.format(r.tier.lower()) for r in (p.solo, p.flex) if r}
    if table["version"]:
        urls["profile"] = f"{base}/profileicon/{p.icon}.png"
        for g in p.games[:SHOWN]:
            urls |= {f"item{i}": f"{base}/item/{i}.png" for i in g["items"] if i}
            urls |= {f"spell{i}": f"{base}/spell/{table['spells'][i]}" for i in g["spells"] if i in table["spells"]}
            urls |= {f"rune{i}": f"{DDRAGON}/cdn/img/{table['runes'][i]}" for i in (g["rune"], g["style"]) if i in table["runes"]}
    return table["champs"], cards.fetch_named(urls)


# --- what the games add up to ------------------------------------------------------------------------------------------------
def rating(k: float, d: float, a: float) -> str:
    return f"{(k + a) / d:.2f}" if d else "Perfect"


def summarize(games: list[dict]) -> dict:
    """Totals of these games, the three champions played most (champion, games, wins, rating) and two lanes (lane, games, wins)."""
    def total(group):
        return (sum(g["k"] for g in group), sum(g["d"] for g in group), sum(g["a"] for g in group))
    champs: dict[str, list[dict]] = {}
    lanes: dict[str, list[dict]] = {}
    for g in games:
        champs.setdefault(g["champ"], []).append(g)
        if g["lane"] in LANES:
            lanes.setdefault(g["lane"], []).append(g)
    n, wins, sums = len(games), sum(g["win"] for g in games), total(games)
    return {"n": n, "wins": wins, "losses": n - wins, "rating": rating(*sums), "avg": tuple(v / (n or 1) for v in sums),
            "champs": sorted(((c, len(gs), sum(g["win"] for g in gs), rating(*total(gs))) for c, gs in champs.items()), key=lambda x: (-x[1], -x[2]))[:3],
            "lanes": sorted(((lane, len(gs), sum(g["win"] for g in gs)) for lane, gs in lanes.items()), key=lambda x: -x[1])[:2]}


# --- the card -----------------------------------------------------------------------------------------------------------------
def _rank_box(c: Canvas, x: float, label: str, rank: Rank | None, emblem: bytes | None) -> None:
    w, tx = 330, x + 112
    emblem = emblem if rank else cards.asset("lol_unranked")
    c.panel((x, X, x + w, X + 120), tint_of(emblem) or "#8fb4ff", 0.45 if rank else 0.14)
    if not c.icon(emblem, x + 58, X + 60, 100):
        c.circle(x + 58, X + 60, 38, HOLE)
    c.muted((tx, 40), label)
    c.text((tx, 71), rank.text if rank else "언랭크", 28, True, INK if rank else MUTED, max_w=w - 126)
    if not rank:
        return
    c.text((x + w - 14, 40), f"{rank.lp:,} LP", 24, True, cards.ACCENTS["lol"], "rm")
    n = rank.wins + rank.losses
    c.muted((tx, 101), f"{rank.wins:,}승 {rank.losses:,}패", max_w=146)
    if n:
        c.text((x + w - 14, 101), pct(rank.wins / n), 22, anchor="rm")
        c.bar(tx, 119, w - 126, rank.wins / n, WIN, 6)


def card(p: Player, get=http_text, now: float | None = None, tab: str = "all") -> bytes:
    s, now = summarize(p.games), now or time.time()
    names, pics = _pictures(p, s, get)
    accent = cards.ACCENTS["lol"]
    cards.add_facts([f"{p.name}#{p.tag} / 리그 오브 레전드 / 레벨 {p.level}",
                     *(f"{label}: {r.text} {r.lp} LP, {r.wins}승 {r.losses}패" if r else f"{label}: 언랭크" for label, r in (("솔로랭크", p.solo), ("자유랭크", p.flex))),
                     f"최근 {s['n']}판: {s['wins']}승 {s['losses']}패, 평점 {s['rating']}" if s["n"] else "최근 경기 없음",
                     *(f"많이 한 챔피언 {names.get(ch, ch)}: {n}판 {w}승, 평점 {r}" for ch, n, w, r in s["champs"]),
                     analysis.lol(p, names, {lane: name for lane, (name, _) in LANES.items()})])
    c = Canvas()
    top = s["champs"][0][0] if s["champs"] else ""
    c.header(p.name, line=f"#{p.tag}", detail=f"레벨 {p.level:,}" if p.level else "", emblem=pics.get("profile"), circle=True, art=pics.get(f"art{top}"), art_w=230,
             accent=accent, w=412, size=260, focus=FACE)
    _rank_box(c, 436, "솔로랭크", p.solo, pics.get(f"emblem{p.solo.tier}") if p.solo else None)
    _rank_box(c, 774, "자유랭크", p.flex, pics.get(f"emblem{p.flex.tier}") if p.flex else None)
    if not s["n"]:
        return c.png(c.footer(FOOTER, c.empty("기록 없음", "최근 경기 기록이 없음" if tab == "all" else f"최근에 {TABS[tab][0]} 한 기록이 없음") - X))
    c.record(f"{TABS[tab][0]} 최근 {s['n']}판", s["wins"], s["losses"], f"평점 {s['rating']}", " / ".join(f"{v:.1f}" for v in s["avg"]),
             ["win" if g["win"] else "loss" for g in p.games], accent=accent)
    c.most([(pics.get(f"art{ch}"), names.get(ch, ch), n, f"평점 {r}", w / n, {"size": 96, "focus": FACE}) for ch, n, w, r in s["champs"]])
    if s["lanes"]:
        c.panel((X, BODY + 410, X + SIDE, BOTTOM))
        for i, (lane, n, w) in enumerate(s["lanes"]):
            cy = BODY + 441 + i * 58
            c.icon(cards.asset(f"lol_{LANES[lane][1]}"), X + 42, cy, 40)
            c.text((X + 80, cy), LANES[lane][0], 24, True)
            c.muted((X + 142, cy), f"{n}판")
            c.text((X + SIDE - 14, cy), pct(w / n), 26, True, rate_color(w / n), "rm")
    else:                                                                  # ARAM and Arena have no lanes
        c.facts([(label, f"{v:.1f}") for label, v in zip(("평균 킬", "데스", "어시"), s["avg"])])

    def row(g, y, h):
        cy, (tint, color), art = y + h / 2, result_color("win" if g["win"] else "loss"), pics.get(f"art{g['champ']}")
        if not c.game_row(y, h, tint, art, size=150, focus=FACE):
            c.face(None, RX + 62, cy, 72)
        if g["multi"] in MULTI:
            c.rect((RX + 14, y + h - 34, RX + 110, y + h - 7), MULTI_TINT, 5)
            c.text((RX + 62, y + h - 20), MULTI[g["multi"]], 22, True, anchor="mm", max_w=88)
        c.text((RX + 132, cy - 29), "승리" if g["win"] else "패배", 28, True, color)
        c.text((RX + 132, cy + 3), f"{QUEUES.get(g['queue'], '일반 게임')} {int(g['seconds'] / 60 + 0.5)}분", 22, max_w=142)
        c.muted((RX + 132, cy + 32), ago(now - g["ts"]), max_w=142)
        for i in (0, 1):
            c.tile(pics.get(f"spell{g['spells'][i]}"), RX + 296, cy - 19 + i * 38, 34, inner=34)
        c.tile(pics.get(f"rune{g['rune']}"), RX + 335, cy - 19, 34, "#0a0c11", 34, True)
        c.tile(pics.get(f"rune{g['style']}"), RX + 335, cy + 19, 34, "#0a0c11", 24, True)
        r = rating(g["k"], g["d"], g["a"])
        c.stack(RX + 431, cy, f"{g['k']} / {g['d']} / {g['a']}", r if r == "Perfect" else f"평점 {r}", 30, max_w=144)
        for i, item in enumerate(g["items"]):
            c.tile(pics.get(f"item{item}"), RX + 529 + i * 36.5, cy - 20, 34, inner=34, circle=i == 6)
        c.muted((RX + 512, cy + 26), f"CS {g['cs']} ({g['cs'] / max(1, g['seconds'] / 60):.1f})", max_w=126)
        part = (g["k"] + g["a"]) / g["team_kills"] if g["team_kills"] else 0
        c.text((WIDTH - X - 14, cy + 26), f"킬관여 {pct(part)}", 22, anchor="rm", max_w=130)
    c.games(p.games, SHOWN, row)
    return c.png(c.footer(FOOTER))
