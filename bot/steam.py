"""The real 윤수's public Steam profile, as plain facts the bot can rely on (play time per game, what he plays lately).
Only what the public profile page shows. Refresh with: python -m tools.steam_sync <profile url>"""
import html
import re
import urllib.request

_MONTHS = {"Jan": 1, "Feb": 2, "Mar": 3, "Apr": 4, "May": 5, "Jun": 6, "Jul": 7, "Aug": 8, "Sep": 9, "Oct": 10, "Nov": 11, "Dec": 12}
_KOREAN_NAMES = {"Warframe": "워프레임", "Eternal Return": "이터널 리턴", "Overwatch": "오버워치"}


def _number(text: str) -> float:
    return float(text.replace(",", ""))


def _date_ko(text: str) -> str:
    m = re.match(r"(\d{1,2})\s+([A-Za-z]{3})", text.strip())
    if m and m.group(2) in _MONTHS:
        return f"{_MONTHS[m.group(2)]}월 {int(m.group(1))}일"
    m = re.match(r"([A-Za-z]{3})\s+(\d{1,2})", text.strip())
    if m and m.group(1) in _MONTHS:
        return f"{_MONTHS[m.group(1)]}월 {int(m.group(2))}일"
    return text.strip()


def parse_steam_profile(page: str) -> dict | None:
    """Name, level, games owned, play time over the last two weeks, and the recently played games with total hours.
    None if the page is empty, private, or not a profile."""
    if not page or "actual_persona_name" not in page:
        return None
    def first(rx: str):
        m = re.search(rx, page, re.S)
        return html.unescape(m.group(1)).strip() if m else None
    out = {"name": first(r'class="actual_persona_name">(.*?)<'),
           "level": int(first(r'class="friendPlayerLevelNum">(\d+)<') or 0) or None,
           "country": first(r'class="profile_flag"[^>]*>\s*([^<\n]+)'),
           "games_owned": None, "hours_2weeks": None, "recent": []}
    owned = first(r'Games</span>\s*&nbsp;\s*<span[^>]*>\s*([\d,]+)')
    out["games_owned"] = int(owned.replace(",", "")) if owned else None
    two = first(r'([\d,\.]+)\s*hours past 2 weeks')
    out["hours_2weeks"] = _number(two) if two else None
    section = page[page.find('class="recent_games"'):] if 'class="recent_games"' in page else ""
    for block in re.split(r'<div class="recent_game"', section)[1:]:
        name = re.search(r'class="game_name">\s*<a[^>]*>(.*?)</a>', block, re.S)
        hours = re.search(r'([\d,\.]+)\s*hrs on record', block)
        if not name or not hours:
            continue
        last = re.search(r'last played on ([^<]+?)\s*<', block)
        ach = re.search(r'(\d+)\s*/\s*(\d+)\s*Achievements', block, re.I)
        out["recent"].append({
            "name": html.unescape(name.group(1)).replace("®", "").replace("™", "").strip(),
            "hours": int(_number(hours.group(1))),
            "last_played": _date_ko(last.group(1)) if last else None,
            "achievements": f"{ach.group(1)}/{ach.group(2)}" if ach else None})
    return out


def steam_text(steam: dict | None) -> str:
    """The prompt lines: his real hours, so the bot never contradicts them."""
    if not steam or not steam.get("recent"):
        return ""
    lines = []
    for g in steam["recent"]:
        name = _KOREAN_NAMES.get(g["name"], g["name"])
        extra = f", 업적 {g['achievements']}" if g.get("achievements") else ""
        last = f", 마지막 플레이 {g['last_played']}" if g.get("last_played") else ""
        lines.append(f"- {name} {g['hours']:,}시간{extra}{last}")
    tail = []
    if steam.get("hours_total"):
        tail.append(f"스팀 총 플레이타임 {steam['hours_total']:,}시간")
    if steam.get("games_owned"):
        tail.append(f"스팀 보유 게임 {steam['games_owned']}개")
    if steam.get("hours_2weeks") is not None:
        tail.append(f"최근 2주 {steam['hours_2weeks']:g}시간")
    if steam.get("level"):
        tail.append(f"스팀 레벨 {steam['level']}")
    return "\n".join(lines + ([" · ".join(tail)] if tail else []))


def fetch_profile(url: str, timeout: float = 30.0) -> dict | None:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return parse_steam_profile(r.read().decode("utf-8", "replace"))
