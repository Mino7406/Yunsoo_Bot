"""Steam playtime from Valve's Web API (needs STEAM_API_KEY): total hours, the games played most, what was played in the last two
weeks, drawn as one card. Only works for profiles whose game details are public. Every failure is a ProfileError."""
import json
import re
import urllib.parse

from bot.games import cards
from bot.games.common import Cache, http_text
from bot.games.wfprofile import ProfileError

API = "https://api.steampowered.com"
ICON = "https://media.steampowered.com/steamcommunity/public/images/apps/{app}/{icon}.jpg"
_cache = Cache()
_ID64 = re.compile(r"7656119\d{10}")
_URL = re.compile(r"steamcommunity\.com/(id|profiles)/([^/\s?#]+)", re.I)


def clean_ref(ref: str) -> str:
    """A profile link, a vanity name or a 17-digit id -> the vanity name / id."""
    m = _URL.search(ref)
    return (m.group(2) if m else ref).strip().strip("/")


def _get(path: str, key: str, get, **query) -> dict:
    url = f"{API}/{path}?{urllib.parse.urlencode({'key': key, 'format': 'json', **query})}"
    try:
        return json.loads(get(url)).get("response", {})
    except ProfileError:
        raise
    except Exception as e:
        text = str(e)
        if "403" in text or "401" in text:
            raise ProfileError("denied", text) from e
        raise ProfileError("unavailable", text) from e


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
        return {"name": who.get("personaname") or clean_ref(ref), "avatar": who.get("avatarfull"), "since": who.get("timecreated"),
                "games": owned["games"], "count": owned.get("game_count", len(owned["games"])), "recent": recent}
    return _cache.get("steam:" + clean_ref(ref).lower(), 300, load)


def hours(minutes) -> float:
    return round((minutes or 0) / 60, 1)


def card(p: dict, icons: list[bytes | None], avatar: bytes | None) -> bytes:
    games = sorted(p["games"], key=lambda g: -g.get("playtime_forever", 0))
    total = sum(g.get("playtime_forever", 0) for g in games)
    top = games[0] if games else {}
    two_weeks = sum(g.get("playtime_2weeks", 0) for g in p["recent"])
    top_h = max(1.0, hours(top.get("playtime_forever")))
    rows = [cards.Row(g.get("name", "?"), f"최근 2주 {hours(g.get('playtime_2weeks'))}시간" if g.get("playtime_2weeks") else "", hours(g.get("playtime_forever")) / top_h,
                      f"{hours(g.get('playtime_forever')):,}시간", icon) for g, icon in zip(games[:8], icons)]
    stats = [("총 플레이타임", f"{hours(total):,}시간"), ("보유 게임", f"{p['count']:,}개"), ("최근 2주", f"{hours(two_weeks)}시간"),
             ("1위 게임", top.get("name", "-"))]
    played = sum(1 for g in games if g.get("playtime_forever"))
    return cards.render_card("steam", p["name"], f"안 해본 게임 {p['count'] - played}개", f"가장 오래 한 게임: {top.get('name', '-')}", avatar, stats, rows,
                             "출처: Steam (게임 세부 정보가 공개인 프로필만)", "플레이타임 순위", max_rows=8)


def card_for(ref: str, key: str, get=http_text) -> bytes:
    p = fetch(ref, key, get)
    games = sorted(p["games"], key=lambda g: -g.get("playtime_forever", 0))[:8]
    icons = cards.fetch_icons([ICON.format(app=g["appid"], icon=g["img_icon_url"]) if g.get("img_icon_url") else None for g in games])
    avatar = cards.fetch_icons([p.get("avatar")])[0]
    return card(p, icons, avatar)
