"""Turn raw official-API game rows into small, plain summaries the cards and the commentary use."""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
# matchingMode ids as the game reports them; anything unknown is shown as "모드N"
NORMAL, RANKED, COBALT = 2, 3, 6
MODE_NAMES = {2: "일반", 3: "랭크", 6: "코발트", 8: "유니온", 11: "특별전"}
SESSION_GAP_MIN = 10  # games closer than this are one sitting


def mode_name(mode: int) -> str:
    return MODE_NAMES.get(mode, f"모드{mode}")


def kda(k: int, a: int, deaths: int) -> float:
    return (k + a) / max(1, deaths)


def _rate(num: float, den: float) -> float:
    return num / den if den else 0.0


@dataclass
class Match:
    game_id: int
    mode: int
    mode_name: str
    character_id: int
    rank: int
    win: bool
    tk: int
    k: int
    a: int
    deaths: int
    damage: int
    kda: float
    mmr_gain: int
    started: datetime | None
    seconds: int
    items: list[tuple[int, int]]  # (item id, grade)
    season_id: int = 0
    nickname: str = ""
    account_level: int = 0
    team_number: int = 0
    mmr_after: int = 0
    skin_code: int = 0
    killers: list[str] = field(default_factory=list)   # English names of the characters that killed this player
    give_up: bool = False


def _parse_time(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%f%z")
    except ValueError:
        return None


def _slots(v) -> list:
    """Equipment comes as {"0": id, "1": id ...} from the official API (older sources used a plain list)."""
    if isinstance(v, dict):
        return [x for _, x in sorted(v.items(), key=lambda kv: int(kv[0]))]
    return list(v or [])


def _gear(equipment, grades) -> list[tuple[int, int]]:
    return [(i, g) for i, g in zip(_slots(equipment), _slots(grades)) if i]


def parse_match(m: dict) -> Match:
    k, a, d = m.get("playerKill", 0), m.get("playerAssistant", 0), m.get("playerDeaths", 0)
    mode = m.get("matchingMode", 0)
    rank = m.get("gameRank", 0)
    return Match(
        game_id=m.get("gameId", 0), mode=mode, mode_name=mode_name(mode), character_id=m.get("characterNum", 0),
        rank=rank, win=bool(m["victory"]) if "victory" in m else rank == 1,
        tk=m.get("teamKill", 0), k=k, a=a, deaths=d, damage=m.get("damageToPlayer", 0), kda=kda(k, a, d),
        mmr_gain=m.get("mmrGain", m.get("mmrGainInGame", 0)) or 0, started=_parse_time(m.get("startDtm")),
        seconds=m.get("playTime", m.get("duration", 0)) or 0,
        items=_gear(m.get("equipment"), m.get("equipmentGrade")), season_id=m.get("seasonId", 0), nickname=m.get("nickname", ""),
        account_level=m.get("accountLevel", 0), team_number=m.get("teamNumber", 0), mmr_after=m.get("mmrAfter", 0) or 0,
        skin_code=m.get("skinCode", 0) or 0,
        killers=[m[k] for k in ("killerCharacter", "killerCharacter2", "killerCharacter3") if m.get(k)],
        give_up=bool(m.get("giveUp")),
    )


@dataclass
class MatchSummary:
    n: int = 0
    wins: int = 0
    win_rate: float = 0.0
    avg_rank: float = 0.0
    avg_kda: float = 0.0
    avg_damage: float = 0.0


def match_summary(matches: list[Match]) -> MatchSummary:
    n = len(matches)
    if not n:
        return MatchSummary()
    wins = sum(m.win for m in matches)
    return MatchSummary(n, wins, wins / n, sum(m.rank for m in matches) / n, sum(m.kda for m in matches) / n,
                        sum(m.damage for m in matches) / n)


@dataclass
class ModeLine:
    mode_id: int
    name: str
    play: int
    win: int
    win_rate: float
    seconds: int


@dataclass
class SeasonSummary:
    name: str
    level: int
    mmr: int = 0
    ladder_rank: int = 0        # place on the squad ladder, 0 = unranked
    tier_label: str = ""        # only 데미갓 / 이터니티 can be told from the rank alone; the official API has no tier names
    tier_text: str = ""         # "플래티넘 2 · 312 RP" / "이터니티 · 123위", worked out from the RP
    play: int = 0
    win: int = 0
    win_rate: float = 0.0
    top3_rate: float = 0.0
    avg_rank: float = 0.0
    kda: float = 0.0
    avg_damage: float = 0.0
    avg_tk: float = 0.0
    play_seconds: int = 0
    ranked: ModeLine | None = None
    modes: list[ModeLine] = field(default_factory=list)
    mmr_series: list[int] = field(default_factory=list)  # ranked MMR after each game, oldest first


ETERNITY_RANK, DEMIGOD_RANK = 300, 1000
# RP where each tier starts (the game's support page and wiki); 아이언..다이아몬드 split into 4 equal divisions, 4 up to 1
TIER_FLOORS = (("아이언", 0), ("브론즈", 600), ("실버", 1400), ("골드", 2400), ("플래티넘", 3600), ("다이아몬드", 5000),
               ("메테오라이트", 6400), ("미스릴", 6800))
DIVIDED_TIERS = 6


def tier_label(mmr: int, ladder_rank: int) -> str:
    """이터니티 / 데미갓: the top of the ladder among 미스릴 players (the only tiers the rank names), else ""."""
    if not ladder_rank or mmr < TIER_FLOORS[-1][1]:
        return ""
    if ladder_rank <= ETERNITY_RANK:
        return "이터니티"
    return "데미갓" if ladder_rank <= DEMIGOD_RANK else ""


def division_tier(rp: int) -> tuple[str, int]:
    """("플래티넘 2", 312): the tier and division an RP total falls in, and how far into it."""
    i = max(k for k, (_, floor) in enumerate(TIER_FLOORS) if rp >= floor)
    name, floor = TIER_FLOORS[i]
    if i >= DIVIDED_TIERS:
        return name, rp - floor
    step = (TIER_FLOORS[i + 1][1] - floor) // 4
    div = min(3, (rp - floor) // step)
    return f"{name} {4 - div}", rp - floor - div * step


def tier_text(rp: int, ladder_rank: int) -> str:
    """How the tier is shown: "플래티넘 2 · 312 RP", or "이터니티 · 123위" at the top of the ladder. Never "MMR"."""
    if not rp:
        return ""
    apex = tier_label(rp, ladder_rank)
    if apex:
        return f"{apex} · {ladder_rank:,}위"
    name, into = division_tier(rp)
    return f"{name} · {into:,} RP"


def _mode_line(mode_id: int, rows: list[Match]) -> ModeLine:
    wins = sum(m.win for m in rows)
    return ModeLine(mode_id, mode_name(mode_id), len(rows), wins, _rate(wins, len(rows)), sum(m.seconds for m in rows))


def season_summary(matches: list[Match], season_id: int, name: str = "", mmr: int = 0, ladder_rank: int = 0) -> SeasonSummary | None:
    """Summary of the games we could see in `season_id` (newest first, as the API returns them)."""
    rows = [m for m in matches if m.season_id == season_id]
    if not rows:
        return None
    n = len(rows)
    s = SeasonSummary(name or rows[0].nickname, rows[0].account_level, mmr, ladder_rank, tier_label(mmr, ladder_rank),
                      tier_text(mmr, ladder_rank))
    s.play, s.win = n, sum(m.win for m in rows)
    s.win_rate = s.win / n
    s.top3_rate = sum(m.rank <= 3 for m in rows) / n
    s.avg_rank = sum(m.rank for m in rows) / n
    s.kda = kda(sum(m.k for m in rows), sum(m.a for m in rows), sum(m.deaths for m in rows))
    s.avg_damage, s.avg_tk = sum(m.damage for m in rows) / n, sum(m.tk for m in rows) / n
    s.play_seconds = sum(m.seconds for m in rows)
    ranked = [m for m in rows if m.mode == 3]
    s.ranked = _mode_line(3, ranked) if ranked else None
    by_mode: dict[int, list[Match]] = {}
    for m in rows:
        if m.mode != 3:
            by_mode.setdefault(m.mode, []).append(m)
    s.modes = sorted((_mode_line(k, v) for k, v in by_mode.items()), key=lambda x: -x.play)
    s.mmr_series = [m.mmr_after for m in reversed(ranked) if m.mmr_after]
    return s


@dataclass
class CharRow:
    character_id: int
    name: str
    play: int
    win_rate: float
    avg_rank: float
    kda: float
    avg_damage: float
    seconds: int
    skin_code: int = 0          # the skin worn in the newest of these games (for the picture)


def character_rows(matches: list[Match], season_id: int, names: dict[int, str]) -> list[CharRow]:
    groups: dict[int, list[Match]] = {}
    for m in matches:
        if m.season_id == season_id:
            groups.setdefault(m.character_id, []).append(m)
    rows = []
    for cid, g in groups.items():
        n = len(g)
        rows.append(CharRow(cid, names.get(cid, f"실험체 {cid}"), n, sum(m.win for m in g) / n, sum(m.rank for m in g) / n,
                            kda(sum(m.k for m in g), sum(m.a for m in g), sum(m.deaths for m in g)),
                            sum(m.damage for m in g) / n, sum(m.seconds for m in g), g[0].skin_code))
    return sorted(rows, key=lambda r: -r.play)


@dataclass
class DuoRow:
    nickname: str
    play: int
    win_rate: float
    avg_rank: float


def duo_rows(mine: list[Match], teams: dict[int, list[str]], me: str) -> list[DuoRow]:
    """Who shared a team with `me`: `teams` maps gameId -> the nicknames on my team in that game."""
    seen: dict[str, list[Match]] = {}
    for m in mine:
        for nick in teams.get(m.game_id, []):
            if nick and nick.lower() != me.lower():
                seen.setdefault(nick, []).append(m)
    rows = [DuoRow(nick, len(g), sum(m.win for m in g) / len(g), sum(m.rank for m in g) / len(g)) for nick, g in seen.items()]
    return sorted(rows, key=lambda r: (-r.play, r.nickname))


@dataclass
class DayRow:
    date: date
    hours: list[float]  # minutes played in each hour 0..23
    total: float = 0.0


@dataclass
class PlaytimeReport:
    days: list[DayRow]
    total: float = 0.0          # minutes in the window
    prev_total: float = 0.0     # minutes in the same-length window before it
    games: int = 0
    avg_per_day: float = 0.0
    avg_per_game: float = 0.0
    longest_session: float = 0.0
    longest_session_day: date | None = None


def _spread(day_rows: dict[date, DayRow], start: datetime, seconds: int) -> None:
    """Add the minutes of one game to the day/hour cells it covers (a game can cross hours and midnight)."""
    t, end = start, start + timedelta(seconds=seconds)
    while t < end:
        nxt = min(end, t.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        row = day_rows.get(t.date())
        if row is not None:
            minutes = (nxt - t).total_seconds() / 60
            row.hours[t.hour] += minutes
            row.total += minutes
        t = nxt


def playtime(matches: list[Match], now: datetime, days: int = 7) -> PlaytimeReport:
    now = now.astimezone(KST)
    today = now.date()
    window = [today - timedelta(days=i) for i in range(days - 1, -1, -1)]
    rows = {d: DayRow(d, [0.0] * 24) for d in window}
    timed = sorted((m for m in matches if m.started is not None), key=lambda m: m.started)
    in_window = [m for m in timed if m.started.astimezone(KST).date() in rows]
    prev_days = {today - timedelta(days=days + i) for i in range(days)}
    prev_total = sum(m.seconds for m in timed if m.started.astimezone(KST).date() in prev_days) / 60
    for m in in_window:
        _spread(rows, m.started.astimezone(KST), m.seconds)
    report = PlaytimeReport([rows[d] for d in window], prev_total=prev_total, games=len(in_window))
    report.total = sum(r.total for r in report.days)
    report.avg_per_day = report.total / days
    report.avg_per_game = report.total / len(in_window) if in_window else 0.0
    session_start = session_end = None
    for m in in_window:
        s = m.started.astimezone(KST)
        e = s + timedelta(seconds=m.seconds)
        if session_end is not None and s <= session_end + timedelta(minutes=SESSION_GAP_MIN):
            session_end = max(session_end, e)
        else:
            session_start, session_end = s, e
        length = (session_end - session_start).total_seconds() / 60
        if length > report.longest_session:
            report.longest_session, report.longest_session_day = length, session_start.date()
    return report
