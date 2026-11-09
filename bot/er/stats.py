"""Turn raw dak.gg JSON (profile / matches) into small, plain summaries the cards and the commentary use."""
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
# matchingMode ids as dak.gg reports them; anything unknown is shown as "모드N"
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


def _parse_time(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S.%f%z")
    except ValueError:
        return None


def parse_match(m: dict) -> Match:
    k, a, d = m.get("playerKill", 0), m.get("playerAssistant", 0), m.get("playerDeaths", 0)
    mode = m.get("matchingMode", 0)
    rank = m.get("gameRank", 0)
    return Match(
        game_id=m.get("gameId", 0), mode=mode, mode_name=mode_name(mode), character_id=m.get("characterNum", 0),
        rank=rank, win=bool(m["victory"]) if "victory" in m else rank == 1,
        tk=m.get("teamKill", 0), k=k, a=a, deaths=d, damage=m.get("damageToPlayer", 0), kda=kda(k, a, d),
        mmr_gain=m.get("mmrGainInGame", m.get("mmrGain", 0)) or 0, started=_parse_time(m.get("startDtm")),
        seconds=m.get("playTime", m.get("duration", 0)) or 0,
        items=list(zip(m.get("equipment", []), m.get("equipmentGrade", []))),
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
    team_id: int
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
    tier_id: int = 0
    grade: int = 0
    rp: int = 0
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


def _mode_line(o: dict) -> ModeLine:
    play = o.get("play", 0)
    return ModeLine(o.get("matchingModeId", 0), o.get("teamModeId", 0), mode_name(o.get("matchingModeId", 0)), play,
                    o.get("win", 0), _rate(o.get("win", 0), play), o.get("playTime", 0))


def _all_modes(profile: dict, season_id: int) -> dict | None:
    return next((o for o in profile.get("playerSeasonOverviews", [])
                 if o.get("seasonId") == season_id and o.get("matchingModeId") == 0 and o.get("teamModeId") == 0), None)


def season_summary(profile: dict, season_id: int) -> SeasonSummary | None:
    ov = _all_modes(profile, season_id)
    if ov is None:
        return None
    player = profile.get("player", {})
    play = ov.get("play", 0)
    s = SeasonSummary(player.get("name", ""), player.get("accountLevel", 0))
    ps = next((x for x in profile.get("playerSeasons", []) if x.get("seasonId") == season_id), None)
    if ps:
        s.mmr, s.tier_id, s.grade, s.rp = ps.get("mmr", 0), ps.get("tierId", 0), ps.get("tierGradeId", 0), ps.get("tierMmr", 0)
    s.play, s.win = play, ov.get("win", 0)
    s.win_rate, s.top3_rate = _rate(s.win, play), _rate(ov.get("top3", 0), play)
    s.avg_rank = _rate(ov.get("place", 0), play)
    s.kda = kda(ov.get("playerKill", 0), ov.get("playerAssistant", 0), ov.get("playerDeaths", 0))
    s.avg_damage, s.avg_tk = _rate(ov.get("damageToPlayer", 0), play), _rate(ov.get("teamKill", 0), play)
    s.play_seconds = ov.get("playTime", 0)
    per_mode = [o for o in profile.get("playerSeasonOverviews", [])
                if o.get("seasonId") == season_id and o.get("teamModeId") != 0 and o.get("matchingModeId") not in (0, 3)]  # 랭크 has its own line
    s.modes = sorted((_mode_line(o) for o in per_mode if o.get("play", 0)), key=lambda m: -m.play)
    ranked = next((o for o in profile.get("playerSeasonOverviews", [])
                   if o.get("seasonId") == season_id and o.get("matchingModeId") == 3 and o.get("teamModeId") == 0), None)
    s.ranked = _mode_line(ranked) if ranked and ranked.get("play") else None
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


def character_rows(profile: dict, season_id: int, names: dict[int, str]) -> list[CharRow]:
    ov = _all_modes(profile, season_id) or {}
    rows = []
    for c in ov.get("characterStats", []):
        play = c.get("play", 0)
        if not play:
            continue
        cid = c.get("key", 0)
        rows.append(CharRow(cid, names.get(cid, f"실험체 {cid}"), play, _rate(c.get("win", 0), play),
                            _rate(c.get("place", 0), play),
                            kda(c.get("playerKill", 0), c.get("playerAssistant", 0), c.get("playerDeaths", 0)),
                            _rate(c.get("damageToPlayer", 0), play), c.get("playTime", 0)))
    return sorted(rows, key=lambda r: -r.play)


@dataclass
class DuoRow:
    nickname: str
    play: int
    win_rate: float
    avg_rank: float


def duo_rows(profile: dict, season_id: int) -> list[DuoRow]:
    ov = _all_modes(profile, season_id) or {}
    rows = [DuoRow(d.get("nickname", "?"), d.get("play", 0), _rate(d.get("win", 0), d.get("play", 0)),
                   _rate(d.get("place", 0), d.get("play", 0))) for d in ov.get("duoStats", []) if d.get("play")]
    return sorted(rows, key=lambda r: -r.play)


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
