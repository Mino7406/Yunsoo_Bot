"""Steam playtime from Valve's Web API (needs STEAM_API_KEY): total hours, the games played most, what was played in the last two
weeks, drawn as one card. Only works for profiles whose game details and hours are public. Every failure is a ProfileError."""
import json
import re
import time
import urllib.parse

from bot.games import analysis, cards
from bot.games.common import Cache, http_status, http_text
from bot.games.wfprofile import ProfileError

API = "https://api.steampowered.com"
ICON = "https://media.steampowered.com/steamcommunity/public/images/apps/{app}/{icon}.jpg"
ART = "https://cdn.cloudflare.steamstatic.com/steam/apps/{app}/header.jpg"   # the store picture (460 x 215); a few new games have none there
_cache = Cache()
_ID64 = re.compile(r"7656119\d{10}")
_URL = re.compile(r"steamcommunity\.com/(id|profiles)/([^/\s?#]+)", re.I)


def clean_ref(ref: str) -> str:
    """A profile link, a vanity name or a 17-digit id -> the vanity name / id."""
    m = _URL.search(ref)
    return (m.group(2) if m else ref).strip().strip("/")


def _get(path: str, key: str, get, inside: str = "response", **query) -> dict:
    """One call. The key stands in the address and so in the text of what goes wrong: nothing of that goes on into the ProfileError."""
    url = f"{API}/{path}?{urllib.parse.urlencode({'key': key, 'format': 'json', **query})}"
    try:
        return json.loads(get(url)).get(inside, {})
    except ProfileError:
        raise
    except Exception as e:
        status = http_status(e)
        raise ProfileError("denied" if status in (401, 403) else "unavailable", f"steam {status or type(e.__cause__ or e).__name__}") from None


def resolve(ref: str, key: str, get=http_text) -> str:
    ref = clean_ref(ref)
    if _ID64.fullmatch(ref):
        return ref
    r = _get("ISteamUser/ResolveVanityURL/v1/", key, get, vanityurl=ref)
    if r.get("success") != 1 or not r.get("steamid"):
        raise ProfileError("not_found", ref)
    return r["steamid"]


def fetch(ref: str, key: str, get=http_text) -> dict:
    def load():
        sid = resolve(ref, key, get)
        who = (_get("ISteamUser/GetPlayerSummaries/v2/", key, get, steamids=sid).get("players") or [{}])[0]
        owned = _get("IPlayerService/GetOwnedGames/v1/", key, get, steamid=sid, include_appinfo=1, include_played_free_games=1)
        if "games" not in owned:
            raise ProfileError("private", ref)   # game details are not public (or the account owns nothing)
        recent = _get("IPlayerService/GetRecentlyPlayedGames/v1/", key, get, steamid=sid, count=5).get("games", [])
        if owned["games"] and not any(g.get("playtime_forever") for g in owned["games"]):
            raise ProfileError("no_hours", ref)  # the games are public, the hours are not: Steam then says 0 for every one of them
        return {"id": sid, "name": who.get("personaname") or clean_ref(ref), "avatar": who.get("avatarfull"), "since": who.get("timecreated"),
                "games": owned["games"], "count": owned.get("game_count", len(owned["games"])), "recent": recent}
    return _cache.get("steam:" + clean_ref(ref).lower(), 300, load)


def circle(ref: str, key: str, get=http_text) -> dict[str, str]:
    """{profile id: Steam nickname} of this person and everyone on their friends list (just themselves if the list is not public)."""
    def load():
        sid = resolve(ref, key, get)
        try:
            friends = _get("ISteamUser/GetFriendList/v1/", key, get, "friendslist", steamid=sid, relationship="friend").get("friends") or []
        except ProfileError as e:
            if e.kind != "denied":
                raise
            friends = []
        ids, out = [sid, *(f["steamid"] for f in friends if f.get("steamid"))], {}
        for i in range(0, len(ids), 100):                              # the most the API takes at once
            for p in _get("ISteamUser/GetPlayerSummaries/v2/", key, get, steamids=",".join(ids[i:i + 100])).get("players") or []:
                out[p["steamid"]] = p.get("personaname") or ""
        return out
    return _cache.get("steam-circle:" + clean_ref(ref).lower(), 6 * 3600, load)


def hours(minutes) -> float:
    return round((minutes or 0) / 60, 1)


def compared(p: dict, top: int = 8) -> dict[str, float]:
    """What two people can be compared by: {"총 플레이타임": hours, game: hours for the ones played most}."""
    games = sorted((g for g in p["games"] if g.get("playtime_forever")), key=lambda g: -g["playtime_forever"])
    return {"총 플레이타임": hours(sum(g["playtime_forever"] for g in games)), **{g.get("name", "?"): hours(g["playtime_forever"]) for g in games[:top]}}


def record_of(p: dict, before: dict | None) -> dict:
    """The profile as persona_data/steam.json has it (see bot/steam.py), so that ordinary talk goes by today's hours as well."""
    recent = [{"name": g.get("name", "?"), "hours": int(hours(g.get("playtime_forever"))), "last_played": None, "achievements": None} for g in p["recent"]]
    return {**(before or {}), "name": p["name"], "games_owned": p["count"], "hours_total": int(compared(p)["총 플레이타임"]),
            **({"recent": recent, "hours_2weeks": hours(sum(g.get("playtime_2weeks", 0) for g in p["recent"]))} if recent else {})}


def span(minutes) -> str:
    """How long, without a decimal nobody needs: "31.5시간", "1,204시간"."""
    h = hours(minutes)
    return f"{h:,.0f}시간" if h >= 100 or h == int(h) else f"{h}시간"


def card(p: dict, icons: list[bytes | None], avatar: bytes | None, arts: list[bytes | None]) -> bytes:
    games = sorted(p["games"], key=lambda g: -g.get("playtime_forever", 0))
    total = sum(g.get("playtime_forever", 0) for g in games)
    top = games[0] if games else {}
    two_weeks = sum(g.get("playtime_2weeks", 0) for g in p["recent"])
    top_h = max(1.0, hours(top.get("playtime_forever")))
    rows = [cards.Row(g.get("name", "?"), f"최근 2주 {span(g.get('playtime_2weeks'))}" if g.get("playtime_2weeks") else "", hours(g.get("playtime_forever")) / top_h,
                      span(g.get("playtime_forever")), icon, art) for g, icon, art in zip(games[:8], icons, arts)]
    played = sum(1 for g in games if g.get("playtime_forever"))
    stats = [("총 플레이타임", span(total)), ("최근 2주", span(two_weeks)), ("보유 게임", f"{p['count']:,}개"), ("안 해본 게임", f"{p['count'] - played:,}개")]
    return cards.render_card("steam", p["name"], "플레이타임", f"가장 오래 한 게임: {top.get('name', '-')}", avatar, stats, rows,
                             "출처: Steam (게임 세부 정보가 공개인 프로필만)", "플레이타임 순위", max_rows=8, art=arts[0] if arts else None, photo=True)


def card_for(ref: str, key: str, get=http_text) -> bytes:
    p = fetch(ref, key, get)
    games = sorted(p["games"], key=lambda g: -g.get("playtime_forever", 0))[:8]
    avatar, *arts = cards.fetch_icons([p.get("avatar"), *[ART.format(app=g["appid"]) for g in games]])
    icons = cards.fetch_icons([ICON.format(app=g["appid"], icon=g["img_icon_url"]) if g.get("img_icon_url") and not art else None for g, art in zip(games, arts)])
    png = card(p, icons, avatar, arts)
    cards.add_facts([analysis.steam(p, time.time())])
    return png
