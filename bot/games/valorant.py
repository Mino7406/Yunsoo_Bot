"""A VALORANT player from the HenrikDev API (needs HENRIK_API_KEY): the rank, the player card they wear, the last 20 games (of any
mode, or of one) and what they add up to, drawn as one card. Names and pictures come from valorant-api.com. Every failure is a ProfileError."""
import json
import re
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime

from bot.er.news import NewsError
from bot.games import analysis, cards
from bot.games.cardkit import RX, WIDTH, X, Canvas, ago, head_of, pct, result_color
from bot.games.common import Cache, http_status, http_text
from bot.games.wfprofile import ProfileError

API, TABLES = "https://api.henrikdev.xyz/valorant", "https://valorant-api.com/v1"
REGIONS = ("kr", "ap")
GAMES, SHOWN, ASKED = 20, 5, 100              # games in the numbers, in the list, asked for (a mode's 20 are picked out of these)
FOOTER = "Riot Games가 보증하지 않음 · 데이터: HenrikDev API"
TIERS = {"iron": "아이언", "bronze": "브론즈", "silver": "실버", "gold": "골드", "platinum": "플래티넘", "diamond": "다이아몬드", "ascendant": "초월자",
         "immortal": "불멸", "radiant": "레디언트", "unrated": "언랭크", "unranked": "언랭크"}
# HenrikDev's mode name -> (Korean name, is it played in rounds?). Without rounds the score is the kill count, so ACS and ADR mean nothing.
MODES = {"Competitive": ("경쟁전", True), "Unrated": ("일반전", True), "Swiftplay": ("신속 플레이", True), "Spike Rush": ("스파이크 돌격", True),
         "Premier": ("프리미어", True), "Custom Game": ("사용자 지정", True), "All Random One Site": ("랜덤 원 사이트", True), "Deathmatch": ("데스매치", False),
         "Team Deathmatch": ("팀 데스매치", False), "Escalation": ("에스컬레이션", False), "Replication": ("복제", False), "Snowball Fight": ("눈싸움", False)}
TABS = {"all": "전체", "comp": "경쟁전", "unrated": "일반전", "swift": "신속 플레이", "spike": "스파이크 돌격", "tdm": "팀 데스매치", "dm": "데스매치"}
RESULTS = {"win": "승리", "loss": "패배", "draw": "무승부"}
_cache = Cache()


@dataclass
class Player:
    name: str = ""
    tier: str = ""
    rr: int | None = None
    peak: str = ""
    card: str = ""                                     # id of the player card they wear
    games: list[dict] = field(default_factory=list)    # parse_games() records, newest first


def tier_ko(name: str) -> str:
    """"Gold 2" -> "골드 2", "" -> "언랭크"."""
    word, _, rest = (name or "unranked").strip().partition(" ")
    return f"{TIERS.get(word.lower(), word)} {rest}".strip()


def tier_number(name: str) -> int | None:
    """The number a match gives for a tier: "Iron 1" is 3, every division one more, "Radiant" 27. None without a rank."""
    word, _, division = (name or "").strip().lower().partition(" ")
    at = list(TIERS).index(word) if word in TIERS else 99
    return None if at > 8 else 27 if at == 8 else 3 + at * 3 + (int(division) if division in ("1", "2", "3") else 1) - 1


def tier_of(number: int) -> str:
    """The other way round, in Korean: 12 is "골드 1"; "" for no rank."""
    return "" if not 3 <= number <= 27 else TIERS["radiant"] if number == 27 else f"{list(TIERS.values())[(number - 3) // 3]} {(number - 3) % 3 + 1}"


def _dict(x) -> dict:
    return x if isinstance(x, dict) else {}


def _int(x) -> int:
    return x if isinstance(x, int) else 0


def parse_rank(data) -> Player:
    """The v3 mmr reply. An account without ranked games is an empty rank, not an error."""
    d = _dict(_dict(data).get("data"))
    acc, cur, peak = _dict(d.get("account")), _dict(d.get("current")), _dict(d.get("peak"))
    p = Player(name=f"{acc.get('name', '')}#{acc.get('tag', '')}".strip("#"), tier=str(_dict(cur.get("tier")).get("name") or ""),
               rr=cur.get("rr") if isinstance(cur.get("rr"), int) else None, peak=str(_dict(peak.get("tier")).get("name") or ""))
    if not (p.name or p.tier or p.peak):
        raise ProfileError("not_found", "empty mmr")
    return p


def parse_games(data) -> list[dict]:
    """The stored-matches reply, newest first; entries that make no sense are left out."""
    out = []
    for m in _dict(data).get("data") or []:
        m = _dict(m)
        meta, st, teams = _dict(m.get("meta")), _dict(m.get("stats")), _dict(m.get("teams"))
        agent, shots, team = _dict(st.get("character")), _dict(st.get("shots")), str(st.get("team") or "").lower()
        if not meta.get("id") or not agent:
            continue
        mine = theirs = 0
        if team in ("red", "blue"):                                 # in a deathmatch the "team" is the player's own id
            mine, theirs = _int(teams.get(team)), _int(teams.get("blue" if team == "red" else "red"))
            result = "win" if mine > theirs else "loss" if mine < theirs else "draw"
        else:
            result = "none"
        mode = str(meta.get("mode") or "")
        label, rounds = MODES.get(mode, ("기타 모드" if mode in ("", "unknown") else mode, True))
        try:
            ts = datetime.fromisoformat(str(meta.get("started_at")).replace("Z", "+00:00")).timestamp()
        except ValueError:
            ts = 0.0
        out.append({"ts": ts, "mode": label, "rounds": (mine, theirs) if rounds else (0, 0), "score_line": f"{mine} : {theirs}", "result": result,
                    "map": _dict(meta.get("map")).get("id") or "", "map_name": _dict(meta.get("map")).get("name") or "",
                    "agent": agent.get("id") or "", "agent_name": agent.get("name") or "?", "tier": _int(st.get("tier")),
                    "k": _int(st.get("kills")), "d": _int(st.get("deaths")), "a": _int(st.get("assists")), "score": _int(st.get("score")),
                    "head": _int(shots.get("head")), "shots": sum(_int(shots.get(x)) for x in ("head", "body", "leg")),
                    "damage": _int(_dict(st.get("damage")).get("made")), "taken": _int(_dict(st.get("damage")).get("received"))})
    return sorted(out, key=lambda g: -g["ts"])


def _error(e: NewsError) -> ProfileError:
    status = http_status(e)
    return ProfileError({404: "not_found", 401: "denied", 403: "denied", 429: "rate"}.get(status, "unavailable"), f"henrik {status}")


def _regions(path: str, key: str, get, parse):
    """Ask for the Korean region, then the Asian one. A refused key or a dead server is the same everywhere: raised at once."""
    last = ProfileError("not_found")
    for region in REGIONS:
        try:
            return parse(json.loads(get(f"{API}/{path.format(region)}", {"Authorization": key})))
        except NewsError as e:
            last = _error(e)
            if last.kind != "not_found":
                raise last from e
        except ValueError as e:
            raise ProfileError("unavailable", "henrik sent no json") from e
        except ProfileError as e:
            last = e
    raise last


def _card(name: str, tag: str, key: str, get) -> str:
    """The id of the player card on their account, "" if it can't be had (the header then does without)."""
    url = f"{API}/v2/account/{name}/{tag}"
    try:
        found = _dict(_cache.get(url, 3600, lambda: json.loads(get(url, {"Authorization": key})))["data"]).get("card")
    except Exception:
        return ""
    found = found.get("id") if isinstance(found, dict) else found
    return found if isinstance(found, str) and re.fullmatch(r"[0-9a-fA-F-]{36}", found) else ""


def fetch(name: str, tag: str, key: str, get=http_text) -> Player:
    if not key:
        raise ProfileError("no_key")

    def load():
        n, t = urllib.parse.quote(name, safe=""), urllib.parse.quote(tag, safe="")
        with ThreadPoolExecutor(max_workers=3) as pool:
            rank = pool.submit(_regions, f"v3/mmr/{{}}/pc/{n}/{t}", key, get, parse_rank)
            games = pool.submit(_regions, f"v1/stored-matches/{{}}/{n}/{t}?size={ASKED}", key, get, parse_games)
            worn = pool.submit(_card, n, t, key, get)
            p = rank.result()
            try:
                p.games = games.result()
            except ProfileError as e:
                if e.kind != "not_found":
                    raise
            p.card = worn.result()
        p.name = p.name or f"{name}#{tag}"
        return p
    return _cache.get(f"val:{name}#{tag}".lower(), 120, load)


def _tables(get=http_text) -> dict:
    """Korean names and picture addresses: agents and maps by id, tiers by number and by English name."""
    def load():
        agents, maps, tiers = (json.loads(get(f"{TABLES}/{path}"))["data"] for path in
                               ("agents?language=ko-KR&isPlayableCharacter=true", "maps?language=ko-KR", "competitivetiers"))
        tiers = [t for t in tiers[-1]["tiers"] if t.get("smallIcon")]
        return {"agents": {a["uuid"]: (a["displayName"], a.get("displayIcon"), a.get("fullPortrait"), (a.get("role") or {}).get("displayName") or "") for a in agents},
                "maps": {m["uuid"]: (m["displayName"], m.get("listViewIcon")) for m in maps},
                "tiers": {t["tier"]: t["smallIcon"] for t in tiers},
                "names": {(t.get("tierName") or "").strip().lower(): t.get("largeIcon") or t["smallIcon"] for t in tiers}}
    try:
        return _cache.get("tables", 6 * 3600, load)
    except Exception:
        return {"agents": {}, "maps": {}, "tiers": {}, "names": {}}


def _kd(k: int, d: int) -> str:
    return f"{k / d:.2f}" if d else "Perfect"


def summarize(games: list[dict]) -> dict:
    """Totals, per-round numbers over the modes that have rounds, and the three agents played most (id, name, games, wins, K/D)."""
    def add(group, key):
        return sum(g[key] for g in group)
    agents: dict[str, list[dict]] = {}
    for g in games:
        agents.setdefault(g["agent"], []).append(g)
    in_rounds = [g for g in games if sum(g["rounds"])]
    rounds, shots, n = sum(sum(g["rounds"]) for g in in_rounds), add(games, "shots"), len(games)
    wins = [g for g in games if g["result"] == "win"]
    return {"n": n, "wins": len(wins), "losses": sum(g["result"] == "loss" for g in games), "kd": _kd(add(games, "k"), add(games, "d")),
            "avg": tuple(add(games, x) / (n or 1) for x in "kda"), "acs": add(in_rounds, "score") / rounds if rounds else None,
            "adr": add(in_rounds, "damage") / rounds if rounds else None, "hs": add(games, "head") / shots if shots else None,
            "agents": sorted(((a, gs[0]["agent_name"], len(gs), sum(g["result"] == "win" for g in gs), _kd(add(gs, "k"), add(gs, "d"))) for a, gs in agents.items()),
                             key=lambda x: (-x[2], -x[3]))[:3]}


def card(p: Player, get=http_text, now: float | None = None, tab: str = "all") -> bytes:
    every, now = [g for g in p.games if tab == "all" or g["mode"] == TABS[tab]], now or time.time()
    games = every[:GAMES]
    s, t = summarize(games), _tables(get)
    none = ("", None, None, "")
    top = s["agents"][0][0] if s["agents"] else ""
    urls = {"tier": t["names"].get(p.tier.strip().lower()), "card": f"https://media.valorant-api.com/playercards/{p.card}/wideart.png" if p.card else None}
    urls |= {f"agent{a}": t["agents"].get(a, none)[1] for a in {*(x[0] for x in s["agents"]), *(g["agent"] for g in games[:SHOWN])}}
    urls |= {f"map{g['map']}": t["maps"].get(g["map"], none)[1] for g in games[:SHOWN]}
    urls |= {f"tier{g['tier']}": t["tiers"].get(g["tier"]) for g in games[:SHOWN] if g["tier"] > 0}
    if not p.card:
        urls["hero"] = t["agents"].get(top, none)[2]
    pics = cards.fetch_named(urls)

    def agent_name(aid, english):
        return t["agents"].get(aid, none)[0] or english

    def number(v):
        return f"{v:.0f}" if v is not None else "-"

    rank = tier_ko(p.tier) + (f" · {p.rr} RR" if p.rr is not None else "")
    cards.add_facts([f"{p.name} / 발로란트 / {rank}", f"최고 티어: {tier_ko(p.peak)}" if p.peak else "",
                     f"최근 {s['n']}판: {s['wins']}승 {s['losses']}패, K/D {s['kd']}, ACS {number(s['acs'])}, 헤드샷 {pct(s['hs'])}" if s["n"] else "최근 경기 없음",
                     *(f"많이 한 요원 {agent_name(a, en)}: {n}판 {w}승, K/D {kd}" for a, en, n, w, kd in s["agents"]),
                     analysis.valorant(p, tab == "all", TABS[tab], every, agent_name, lambda a: t["agents"].get(a, none)[3],
                                       lambda m, english: t["maps"].get(m, none)[0] or english, tier_number, tier_of)])
    c = Canvas(WIDTH if games else 900)
    accent = cards.ACCENTS["valorant"]
    c.header(p.name, line=rank, detail=f"최고 {tier_ko(p.peak)}" if p.peak else "경쟁전", emblem=pics.get("tier"), card=pics.get("card"), card_w=424,
             art=pics.get("hero"), art_w=360, accent=accent, size=500, focus=head_of(pics.get("hero")))
    if not games:
        return c.png(c.footer(FOOTER, c.empty("기록 없음", "최근 경기 기록이 없음" if tab == "all" else f"최근에 {TABS[tab]} 한 기록이 없음") - X))
    c.record(f"{TABS[tab]} 최근 {s['n']}판", s["wins"], s["losses"], f"K/D {s['kd']}", " / ".join(f"{v:.1f}" for v in s["avg"]), [g["result"] for g in games],
             games=s["n"], accent="#ff8791")
    c.most([(pics.get(f"agent{a}"), agent_name(a, en), n, f"K/D {kd}", w / n, {"focus": (0.5, 0.45)}) for a, en, n, w, kd in s["agents"]])
    c.facts([("ACS", number(s["acs"])), ("ADR", number(s["adr"])), ("헤드샷", pct(s["hs"]))])

    def row(g, y, h):
        cy, (tint, color), face = y + h / 2, result_color(g["result"]), pics.get(f"agent{g['agent']}")
        c.game_row(y, h, tint)                                                       # the map's photo lies under the agent
        c.art(pics.get(f"map{g['map']}"), (RX, y, WIDTH - X, y + h), RX + 240, WIDTH - X - RX - 240, focus=(0.5, 0.5), fade=(0.6, 0), strength=0.4)
        if not c.art(face, (RX, y, WIDTH - X, y + h), RX + 6, 126, focus=(0.5, 0.45), fade=(0, 0.4)):
            c.face(None, RX + 62, cy, 72)
        label = RESULTS.get(g["result"])                                              # a deathmatch has no winner: its name stands there instead
        used = c.text((RX + 132, cy - 29), label or g["mode"], 28, True, color, max_w=190)
        if label:
            c.text((RX + 144 + used, cy - 29), g["score_line"], 26, True, max_w=100)
        c.text((RX + 132, cy + 3), g["mode"] if label else "개인전", 22, max_w=190)
        c.muted((RX + 132, cy + 32), f"{t['maps'].get(g['map'], none)[0] or g['map_name']} · {ago(now - g['ts'])}", max_w=190)
        c.stack(RX + 393, cy, f"{g['k']} / {g['d']} / {g['a']}", f"K/D {_kd(g['k'], g['d'])}", 30, max_w=140)
        rounds = sum(g["rounds"])
        per = [("ACS", number(g["score"] / rounds) if rounds else "-"), ("ADR", number(g["damage"] / rounds) if rounds else "-"),
               ("헤드샷", pct(g["head"] / g["shots"]) if g["shots"] else "-")]
        for i, (name, value) in enumerate(per):
            c.stack(RX + 505 + i * 77, cy, value, name, 28, max_w=74)
        c.icon(pics.get(f"tier{g['tier']}"), RX + 736, cy, 58)                        # only ranked games carry a tier
    c.games(games, SHOWN, row)
    return c.png(c.footer(FOOTER))
