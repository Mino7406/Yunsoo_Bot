"""A Warframe player's own numbers (mastery rank, play time, missions, the weapons they use most) from the game's public
profile page. The page is found by the 24-character account code a friend gives ("내 워프 코드는 …"); it is keyless.

Every failure ends as a ProfileError whose `kind` says what to tell the friend: a code that is not 24 hex characters
("bad_id"), a profile the server does not know or keeps private ("not_found"), or a server that did not answer
("unavailable"). The answer is a few short lines of 윤수-style numbers, never a promise the bot cannot keep."""
import json
import re
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

from bot.er.news import NewsError
from bot.games import cards
from bot.games.common import Cache, http_text

ID_RE = re.compile(r"(?<![0-9A-Fa-f])[0-9A-Fa-f]{24}(?![0-9A-Fa-f])")
PROFILE_URL = "https://{host}/cdn/getProfileViewingData.php?playerId={pid}"
# where each platform's profile is looked for, in order: the first host that knows the account wins (iOS and Android have their own)
HOSTS = {
    "warframe_pc": ("api.warframe.com",),
    "warframe_mobile": ("api-mob.warframe.com", "api-and.warframe.com"),
    "warframe": ("api.warframe.com", "api-mob.warframe.com", "api-and.warframe.com"),
}
# DE rate-limits this endpoint hard and can block an address that sends many requests, invalid codes above all: so a code that
# did not work is not asked for again for a while, and the host that worked for a code is remembered
MISS_TTL_S = 600
MAX_WEAPONS = 5
_cache = Cache()
_misses: dict[str, tuple[float, str]] = {}   # code -> (when, error kind)
_host_for: dict[str, str] = {}


class ProfileError(Exception):
    def __init__(self, kind: str, detail: str = ""):
        super().__init__(f"{kind}: {detail}")
        self.kind = kind


@dataclass
class WeaponUse:
    unique: str
    seconds: float
    kills: int
    xp: int


@dataclass
class Profile:
    name: str = ""
    mastery: int | None = None
    created: str = ""
    missions: int | None = None
    seconds: float | None = None
    deaths: int | None = None
    guild: str = ""
    weapons: list[WeaponUse] = field(default_factory=list)


def valid_id(text: str) -> bool:
    return bool(re.fullmatch(r"[0-9A-Fa-f]{24}", text or ""))


def _num(x, default=None):
    if isinstance(x, bool) or not isinstance(x, (int, float)):
        return default
    return x


def _date(raw) -> str:
    """{"$date": {"$numberLong": "1462464026233"}} (or a plain number) -> "2016-05-05"."""
    try:
        v = raw.get("$date") if isinstance(raw, dict) else raw
        if isinstance(v, dict):
            v = v.get("$numberLong")
        ms = float(v)
        return datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OverflowError, OSError, AttributeError):
        return ""


def parse_profile(data) -> Profile:
    """The numbers out of the profile JSON. Every field is optional: a missing one stays empty instead of failing."""
    if not isinstance(data, dict):
        raise ProfileError("not_found", "not an object")
    results = data.get("Results")
    res = results[0] if isinstance(results, list) and results and isinstance(results[0], dict) else None
    if res is None:
        raise ProfileError("not_found", "no Results")
    stats = data.get("Stats") if isinstance(data.get("Stats"), dict) else {}
    p = Profile(name=re.sub(r"[-]", "", str(res.get("DisplayName") or "")).strip(),  # the platform icon glyph is not part of the name
                mastery=_num(res.get("PlayerLevel")), created=_date(res.get("Created")),
                missions=_num(stats.get("MissionsCompleted")), seconds=_num(stats.get("TimePlayedSec")),
                deaths=_num(stats.get("Deaths")), guild=str(res.get("GuildName") or "").strip())
    if p.mastery is None:
        p.mastery = _num(stats.get("Rank"))
    weapons = stats.get("Weapons")
    for w in weapons if isinstance(weapons, list) else []:
        if isinstance(w, dict) and isinstance(w.get("type"), str):
            p.weapons.append(WeaponUse(w["type"], float(_num(w.get("equipTime"), 0)), int(_num(w.get("kills"), 0)), int(_num(w.get("xp"), 0))))
    p.weapons.sort(key=lambda w: (-w.seconds, -w.kills))
    return p


def fetch(player_id: str, key: str = "warframe", get: Callable[[str], str] = http_text) -> Profile:
    """The profile for an account code. ProfileError says why not."""
    pid = (player_id or "").strip().lower()
    if not valid_id(pid):
        raise ProfileError("bad_id", pid)
    miss = _misses.get(pid)
    if miss and time.time() - miss[0] < MISS_TTL_S:
        raise ProfileError(miss[1], "asked a moment ago")   # no second request for a code that just failed
    hosts = list(HOSTS.get(key, HOSTS["warframe"]))
    if pid in _host_for and _host_for[pid] in hosts:
        hosts.insert(0, hosts.pop(hosts.index(_host_for[pid])))
    last: Exception | None = None
    answered = False
    for host in hosts:
        url = PROFILE_URL.format(host=host, pid=urllib.parse.quote(pid))
        try:
            body = _cache.get(url, 300, lambda u=url: get(u))
        except NewsError as e:
            last = e
            msg = str(e)
            if "404" in msg:
                answered = True  # the host answered: it just does not have that account
                continue
            if any(c in msg for c in ("403", "429")):
                _misses[pid] = (time.time(), "unavailable")   # rate limited: stop asking at once
                raise ProfileError("unavailable", msg) from e
            continue
        answered = True
        body = (body or "").strip()
        if not body.startswith("{"):
            continue
        try:
            profile = parse_profile(json.loads(body))
        except ValueError as e:
            last = e
            continue
        except ProfileError as e:
            last = e
            continue
        _host_for[pid] = host
        _misses.pop(pid, None)
        return profile
    kind = "not_found" if answered else "unavailable"
    _misses[pid] = (time.time(), kind)
    raise ProfileError(kind, str(last or ""))


def _span(seconds: float) -> str:
    s = int(seconds or 0)
    if s >= 3600:
        return f"{s // 3600}시간"
    return f"{max(1, s // 60)}분" if s >= 60 else f"{s}초"


def fallback_name(unique: str) -> str:
    """No Korean name known: the last part of the internal path, in words ("/Lotus/Weapons/Tenno/Rifle/BoltoRifle" -> "Bolto Rifle")."""
    tail = (unique or "").rstrip("/").rsplit("/", 1)[-1]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", tail) or "?"


def summary_lines(p: Profile, name_of: Callable[[str], str] = fallback_name) -> list[str]:
    head = f"{p.name or '?'}" + (f" 마스터리 {p.mastery}" if p.mastery is not None else "")
    lines = [head]
    bits = []
    if p.seconds:
        bits.append(f"플레이 시간 약 {int(p.seconds) // 3600}시간")
    if p.missions is not None:
        bits.append(f"미션 클리어 {int(p.missions):,}번")
    if bits:
        lines.append(", ".join(bits))
    extra = []
    if p.created:
        extra.append(f"가입 {p.created}")
    if p.guild:
        extra.append(f"클랜 {p.guild}")
    if extra:
        lines.append(", ".join(extra))
    if p.weapons:
        lines.append("제일 많이 쓴 무기: " + _top(p, 3, name_of))
    return lines


def _top(p: Profile, n: int, name_of) -> str:
    out = []
    for w in p.weapons[:n]:
        try:
            nm = name_of(w.unique) or fallback_name(w.unique)
        except Exception:
            nm = fallback_name(w.unique)
        out.append(f"{nm} {_span(w.seconds)}" + (f"(킬 {w.kills:,})" if w.kills else ""))
    return ", ".join(out)


def weapon_lines(p: Profile, name_of: Callable[[str], str] = fallback_name) -> list[str]:
    if not p.weapons:
        return [f"{p.name or '?'} 무기 기록이 비어 있음"]
    lines = [f"{p.name or '?'} 무기 사용 많은 순 (장착 시간)"]
    for i, w in enumerate(p.weapons[:MAX_WEAPONS], 1):
        lines.append(f"{i}. " + _top(Profile(weapons=[w]), 1, name_of))
    return lines


_ERRORS = {
    "bad_id": "그 코드는 24자리(0-9, a-f)가 아님. 다시 확인해서 알려주셈",
    "not_found": "그 코드로는 프로필이 안 나옴. 코드가 틀렸을 수 있음 (warframe.com/api/user-data 의 user_id 값)",
    "unavailable": "워프레임 서버가 지금 안 열림. 나중에 다시 물어보셈",
}


def error_line(e: ProfileError) -> str:
    return _ERRORS.get(e.kind, _ERRORS["unavailable"])


def card(p: Profile, name_of: Callable[[str], str] = fallback_name, kind: str = "summary",
          image_of: Callable[[str], str | None] | None = None) -> bytes:
    """The profile as a picture: mastery, play time, missions and kills, then the weapons used most (with their pictures)."""
    kills = sum(w.kills for w in p.weapons)
    stats = [("플레이 시간", f"{int(p.seconds) // 3600:,}시간" if p.seconds else "-"),
             ("미션 클리어", f"{int(p.missions):,}번" if p.missions is not None else "-"),
             ("무기 킬 합계", f"{kills:,}" if kills else "-"), ("사망", f"{int(p.deaths):,}" if p.deaths is not None else "-")]
    n = cards.MAX_ROWS if kind == "weapons" else 5
    named: list[tuple[WeaponUse, str]] = []
    for w in p.weapons:   # the list also holds companions, Warframes and so on: those with no weapon name are skipped
        try:
            nm = name_of(w.unique)
        except Exception:
            nm = None
        if nm and nm != fallback_name(w.unique):
            named.append((w, nm))
            if len(named) >= n:
                break
    if not named:   # no name source at all: the raw list, in words
        named = [(w, fallback_name(w.unique)) for w in p.weapons[:n]]
    shown = [w for w, _ in named]
    names = [nm for _, nm in named]
    urls = []
    for w in shown:
        try:
            urls.append(image_of(w.unique) if image_of else None)
        except Exception:
            urls.append(None)
    icons = cards.fetch_icons(urls)
    top = shown[0].seconds if shown else 0
    rows = [cards.Row(nm, f"장착 {_span(w.seconds)}" + (f" · 킬 {w.kills:,}" if w.kills else ""), w.seconds / top if top else 0,
                      _span(w.seconds), icon) for nm, w, icon in zip(names, shown, icons)]
    footer = " · ".join(x for x in (f"가입 {p.created}" if p.created else "", f"클랜 {p.guild}" if p.guild else "", "장착 시간 기준") if x)
    headline = f"마스터리 {p.mastery}" if p.mastery is not None else ""
    return cards.render_card("warframe", p.name or "?", "프로필", headline, icons[0] if icons else None, stats, rows, footer, "많이 쓴 무기")
