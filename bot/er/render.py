"""Eternal Return stat cards: the last games, the season, most-played characters, duo partners and the 7-day play-time calendar.
The page, panels and pictures come from bot/games/cardkit.py (shared with the other games). Every function returns PNG bytes."""
from datetime import datetime, timedelta, timezone
from typing import Protocol

from bot.er.stats import CharRow, DuoRow, Match, MatchSummary, PlaytimeReport, SeasonSummary
from bot.games.cardkit import (ACCENT, BODY, BOTTOM, DEFEAT, DEFEAT_TEXT, DOWN, GAP, GOLD, HOLE, INK, MUTED, PANEL, RX, SIDE, VACANT, WIDTH,
                               WIN, WIN_TEXT, X, Canvas, RenderError, font, mix, pct, rate_color, tint_of)  # noqa: F401  (RenderError, font: re-exported)

KST = timezone(timedelta(hours=9))
GRADE_FILL = {1: "#6b7280", 2: "#3f9a55", 3: "#2f7fd9", 4: "#8f4fd8", 5: "#dd9e14", 6: "#e5484d"}  # tile colours behind item icons
TIER_THEME = {"이터니티": "#ff6b9a", "데미갓": "#fbbf24"}  # the only tiers the rank alone can name
WEEKDAYS = "월화수목금토일"
RANKED, COBALT = 3, 6
FACE = (0.5, 0.36)          # where the face is in the half-length character pictures
SEASON_CHARS, CHAR_ROWS, DUO_ROWS = 3, 7, 8


class Assets(Protocol):
    def char_name(self, cid: int) -> str: ...
    def art(self, cid: int, skin: int = 0) -> bytes | None: ...        # half-length picture, the big one
    def portrait(self, cid: int, skin: int = 0) -> bytes | None: ...   # small portrait, used when there is no art
    def item(self, iid: int) -> bytes | None: ...


def fmt_minutes(minutes: float) -> str:
    m = round(minutes)
    if m <= 0:
        return "-"
    h, rest = divmod(m, 60)
    if h and rest:
        return f"{h}시간 {rest}분"
    return f"{h}시간" if h else f"{rest}분"


def fmt_duration(seconds: int) -> str:
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def ago(started: datetime | None, now: datetime) -> str:
    if started is None:
        return ""
    secs = (now - started).total_seconds()
    if secs < 60:
        return "방금"
    if secs < 3600:
        return f"{int(secs // 60)}분 전"
    if secs < 86400:
        return f"{int(secs // 3600)}시간 전"
    return f"{int(secs // 86400)}일 전"


def recent_header(period: str, summary: MatchSummary) -> str:
    if not summary.n:
        return "최근 전적이 없음"
    return (f"{period} {summary.n}판 · {summary.wins}승 {summary.n - summary.wins}패 · 승률 {summary.win_rate * 100:.1f}% · "
            f"평균 {summary.avg_rank:.1f}등 · 평균 KDA {summary.avg_kda:.2f}")


# --- pieces ---------------------------------------------------------------------------------------------------------
def _art(assets: Assets, cid: int, skin: int = 0) -> bytes | None:
    get = getattr(assets, "art", None)
    return get(cid, skin) if get and cid else None


def _face(c: Canvas, assets: Assets, cid: int, skin: int, cx: float, cy: float, size: float) -> None:
    """A round face: cut out of the big picture when there is one, else the small portrait."""
    big = _art(assets, cid, skin)
    if big:
        c.face(big, cx, cy, size, size=size * 1.95, focus=FACE)
    else:
        c.face(assets.portrait(cid, skin), cx, cy, size)


def _header(c: Canvas, assets: Assets, name: str, level: int = 0, tier_text: str = "", tier_label: str = "", mmr: int = 0,
            ladder_rank: int = 0, hero: tuple[int, int] = (0, 0), note: str = "") -> None:
    """hero: (character id, skin) of the picture at the right end."""
    emblem = getattr(assets, "tier_image", lambda _: None)(tier_text) if tier_text else None
    detail = [note, f"{mmr:,} RP" if mmr else "", f"전체 {ladder_rank:,}위" if ladder_rank else ""]
    c.header(name, f"Lv.{level}" if level else "", tier_text, " · ".join(d for d in detail if d) or "이터널 리턴", emblem,
             art=_art(assets, *hero), art_w=310, size=320, focus=FACE, line_color=TIER_THEME.get(tier_label))


def _row_art(c: Canvas, assets: Assets, cid: int, skin: int, box, size: float, x: float) -> None:
    """The character fading into a list row, or a round portrait when there is only the small one."""
    if not c.art(_art(assets, cid, skin), box, x, size * 0.8, size=size, focus=FACE, fade=(0, 0.45)):
        c.face(assets.portrait(cid, skin), x + 58, (box[1] + box[3]) / 2, min(72, box[3] - box[1] - 12))


def _signed(n: int) -> str:
    return f"{n:+,}" if n else "0"


def _sign_color(n: int) -> str:
    return WIN_TEXT if n > 0 else DOWN if n < 0 else MUTED


# --- the last games ---------------------------------------------------------------------------------------------------
def _game_row(c: Canvas, m: Match, x: float, y: float, w: float, h: float, assets: Assets, now: datetime) -> None:
    cy, color, text = y + h / 2, *((WIN, WIN_TEXT) if m.win else (DEFEAT, DEFEAT_TEXT))
    box = (x, y, x + w, y + h)
    c.panel(box, color, 0.34, 1.25, edge=color)
    _row_art(c, assets, m.character_id, m.skin_code, box, 178, x + 6)
    tx, room = x + 146, 226
    result = ("승리" if m.win else "패배") if m.mode == COBALT else f"{m.rank}등"   # cobalt is team against team: it has no places
    used = c.text((tx, cy - 34), result, 32, True, text)
    if m.mode == RANKED and m.mmr_gain:
        c.text((tx + used + 12, cy - 33), f"{_signed(m.mmr_gain)} RP", 24, True, _sign_color(m.mmr_gain))
    c.text((tx, cy + 1), assets.char_name(m.character_id), 26, True, max_w=room)
    c.muted((tx, cy + 34), " · ".join(p for p in (m.mode_name, f"{round(m.seconds / 60)}분", ago(m.started, now)) if p), max_w=room)
    c.stack(x + 429, cy, f"{m.tk} / {m.k} / {m.a}", f"KDA {m.kda:.2f}", 30, max_w=130)
    c.stack(x + 556, cy, f"{m.damage:,}", "딜량", 28, max_w=98)
    tile, step = 46, 51                                                            # two rows of items, 3 + 2
    x0, y0 = x + w - 14 - (2 * step + tile), cy - (step + tile) / 2
    for j, (iid, grade) in enumerate(m.items[:5]):
        col, row = (j, 0) if j < 3 else (j - 2.5, 1)
        c.tile(assets.item(iid), x0 + col * step + tile / 2, y0 + row * step + tile / 2, tile, GRADE_FILL.get(grade, "#6b7280"))


def _side_summary(c: Canvas, period: str, summary: MatchSummary, matches: list[Match], assets: Assets) -> None:
    """The left column: win-rate ring with the run of results, the characters played most, three averages."""
    n, wins = summary.n, summary.wins
    c.panel((X, BODY, X + SIDE, BODY + 186), WIN if wins * 2 >= n else DEFEAT, 0.24)
    c.ring(X + 68, BODY + 76, 54, wins, n - wins)
    tx, room = X + 138, SIDE - 138 - 12
    c.muted((tx, BODY + 30), f"{period} {n}판", max_w=room)
    c.text((tx, BODY + 62), f"{wins}승 {n - wins}패", 28, True, max_w=room)
    c.text((tx, BODY + 95), f"KDA {summary.avg_kda:.2f}", 24, True, ACCENT, max_w=room)
    c.muted((tx, BODY + 125), f"평균 TK {_mean([m.tk for m in matches]):.1f}", max_w=room)
    form = matches[:20][::-1]                                                      # the newest game is at the right end
    cell = (SIDE - 28) / max(10, len(form))
    for i, m in enumerate(form):
        c.rect((X + 14 + i * cell, BODY + 152, X + 14 + (i + 1) * cell - 3, BODY + 172), WIN if m.win else DEFEAT, 4)
    y = BODY + 194
    c.panel((X, y, X + SIDE, y + 208))
    groups: dict[int, list[Match]] = {}
    for m in matches:
        groups.setdefault(m.character_id, []).append(m)
    for i, (cid, g) in enumerate(sorted(groups.items(), key=lambda kv: -len(kv[1]))[:3]):
        cy, rate = y + 38 + i * 66, sum(m.win for m in g) / len(g)
        _face(c, assets, cid, g[0].skin_code, X + 42, cy, 56)
        c.text((X + 80, cy - 14), assets.char_name(cid), 24, True, max_w=138)
        c.text((X + SIDE - 14, cy - 14), pct(rate), 26, True, rate_color(rate), "rm")
        kda = sum(m.k + m.a for m in g) / max(1, sum(m.deaths for m in g))
        c.muted((X + 80, cy + 16), f"{len(g)}판 · KDA {kda:.2f}", max_w=212)
    y = BODY + 410
    c.panel((X, y, X + SIDE, BOTTOM))
    facts = [("TOP 3", pct(sum(m.rank <= 3 for m in matches) / n)), ("평균 순위", f"{summary.avg_rank:.1f}등"), ("평균 딜량", f"{summary.avg_damage:,.0f}")]
    for i, (label, value) in enumerate(facts):
        c.stack(X + SIDE * (i + 0.5) / 3, (y + BOTTOM) / 2, value, label, 29, max_w=SIDE / 3 - 8)


def _mean(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def render_recent(name: str, matches: list[Match], summary: MatchSummary, assets: Assets, now: datetime,
                  period: str = "최근", limit: int = 4, level: int = 0, mmr: int = 0, ladder_rank: int = 0,
                  tier_label: str = "", compact: bool = False, tier_text: str = "") -> bytes:
    """compact: just the game rows (no header, no side column) - for a remark about one game."""
    rows = matches[:limit]
    list_w = WIDTH - X - RX
    pitch = (BOTTOM + GAP - BODY) / 4
    if compact:
        c = Canvas(list_w + 2 * X, round(2 * X + max(1, len(rows)) * pitch - GAP))
        for i, m in enumerate(rows):
            _game_row(c, m, X, X + i * pitch, list_w, pitch - GAP, assets, now)
        return c.png()
    c = Canvas(WIDTH if summary.n else 900)
    hero = (matches[0].character_id, matches[0].skin_code) if matches else (0, 0)
    _header(c, assets, name, level or (matches[0].account_level if matches else 0), tier_text or tier_label, tier_label, mmr, ladder_rank, hero)
    if not summary.n:
        return c.png(c.empty("기록 없음", "표시할 판이 없음"))
    _side_summary(c, period, summary, matches, assets)
    for i, m in enumerate(rows):
        _game_row(c, m, RX, BODY + i * pitch, list_w, pitch - GAP, assets, now)
    if len(rows) < 4:
        c.panel((RX, BODY + len(rows) * pitch, WIDTH - X, BOTTOM), base=VACANT)
    return c.png(BOTTOM + X)


# --- the season --------------------------------------------------------------------------------------------------------
def _rp_chart(c: Canvas, series: list[int], x: float, y: float, w: float, h: float) -> None:
    """How the points moved: the line for the ups and downs, the numbers as text instead of an axis."""
    if len(series) < 2:
        c.muted((x, y + h / 2), "랭크를 두 판 이상 하면 흐름이 보임" if series else "이번 시즌 랭크 기록이 없음", max_w=w)
        return
    lo, hi, foot = min(series), max(series), y + h
    pts = [(x + 6 + i * (w - 12) / (len(series) - 1), foot - 8 - (v - lo) * (h - 16) / ((hi - lo) or 1)) for i, v in enumerate(series)]
    c.under(pts, foot, ACCENT, y)
    c.line(pts, ACCENT, 3)
    c.circle(*pts[-1], 7, INK)
    diff = series[-1] - series[0]
    c.text((x + w, y - 48), f"{_signed(diff)} RP", 28, True, _sign_color(diff), "rm")
    c.muted((x + w, y - 17), f"랭크 {len(series)}판 동안", anchor="rm")
    c.muted((x, foot + 20), f"최저 {lo:,}")
    c.muted((x + w, foot + 20), f"최고 {hi:,}", anchor="rm")


def render_season(s: SeasonSummary, chars: list[CharRow], assets: Assets, season_name: str = "") -> bytes:
    top = chars[:SEASON_CHARS]
    c = Canvas()
    _header(c, assets, s.name, s.level, s.tier_text or s.tier_label, s.tier_label, s.mmr, s.ladder_rank,
            (top[0].character_id, top[0].skin_code) if top else (0, 0), season_name)
    right, lw, th = WIDTH - X, 440, 240
    tx, y2 = X + lw + GAP, BODY + th + GAP
    cw = (right - tx - 2 * GAP) / 3
    c.panel((X, BODY, X + lw, BODY + th), ACCENT, 0.2)
    c.muted((X + 20, BODY + 28), "랭크 RP")
    c.text((X + 20, BODY + 72), f"{s.mmr:,}" if s.mmr else "-", 54, True, max_w=220)
    _rp_chart(c, s.mmr_series, X + 20, BODY + 106, lw - 40, 92)
    tiles = [("승률", pct(s.win_rate), rate_color(s.win_rate)), ("TOP 3", pct(s.top3_rate), INK), ("평균 순위", f"{s.avg_rank:.1f}등", INK),
             ("KDA", f"{s.kda:.2f}", INK), ("평균 딜량", f"{s.avg_damage:,.0f}", INK), ("플레이타임", fmt_minutes(s.play_seconds / 60), INK)]
    ch = (th - GAP) / 2
    for i, (label, value, color) in enumerate(tiles):
        x, y = tx + (i % 3) * (cw + GAP), BODY + (i // 3) * (ch + GAP)
        c.panel((x, y, x + cw, y + ch))
        c.stack(x + cw / 2, y + ch / 2, value, label, 34, color, cw - 20)
    c.panel((X, y2, X + lw, BOTTOM))
    c.muted((X + 20, y2 + 30), f"모드별 승률 · 최근 {s.play}판", max_w=lw - 40)
    modes = ([s.ranked] if s.ranked else []) + s.modes[:4]
    step = min(66, (BOTTOM - y2 - 58) / max(1, len(modes)))
    for i, m in enumerate(modes[:5]):
        cy = y2 + 52 + (i + 0.5) * step
        c.text((X + 20, cy), m.name, 24, True, max_w=104)
        c.split_bar(X + 126, cy - 6, 132, m.win, m.play - m.win)
        c.muted((X + 334, cy), f"{m.play}판", anchor="rm", max_w=70)
        c.text((X + lw - 16, cy), pct(m.win_rate), 26, True, rate_color(m.win_rate), "rm")
    for i in range(SEASON_CHARS):
        x = tx + i * (cw + GAP)
        if i >= len(top):
            c.panel((x, y2, x + cw, BOTTOM), base=VACANT)
            continue
        r = top[i]
        art, box, mid = _art(assets, r.character_id, r.skin_code), (x, y2, x + cw, BOTTOM), x + cw / 2
        c.panel(box, tint_of(art) or ACCENT, 0.38, 1.6)
        if not c.art(art, (x, y2, x + cw, y2 + 176), x, cw, size=250, focus=(0.5, 0.42), fade=(0, 0), below=0.45):
            c.face(assets.portrait(r.character_id, r.skin_code), mid, y2 + 84, 110)
        c.text((mid, y2 + 178), r.name, 27, True, INK, "mm", cw - 24)
        c.text((x + 18, y2 + 219), pct(r.win_rate), 34, True, rate_color(r.win_rate))
        c.text((x + cw - 18, y2 + 219), f"{r.play}판", 24, False, INK, "rm")
        c.muted((x + 18, y2 + 256), f"KDA {r.kda:.2f}", max_w=108)
        c.muted((x + cw - 18, y2 + 256), f"{r.avg_rank:.1f}등", anchor="rm", max_w=70)
    return c.png(BOTTOM + X)


# --- most-played characters ---------------------------------------------------------------------------------------------
def render_characters(name: str, chars: list[CharRow], assets: Assets, n_games: int = 0, level: int = 0, mmr: int = 0, ladder_rank: int = 0,
                      tier_label: str = "", tier_text: str = "") -> bytes:
    rows = chars[:CHAR_ROWS]
    c = Canvas(WIDTH if rows else 900)
    _header(c, assets, name, level, tier_text, tier_label, mmr, ladder_rank, (rows[0].character_id, rows[0].skin_code) if rows else (0, 0))
    if not rows:
        return c.png(c.empty("기록 없음", "이번 시즌에 한 실험체가 없음"))
    right = WIDTH - X
    columns = [("승률", 560, lambda r: pct(r.win_rate)), ("평균 순위", 694, lambda r: f"{r.avg_rank:.1f}등"), ("KDA", 822, lambda r: f"{r.kda:.2f}"),
               ("평균 딜량", 974, lambda r: f"{r.avg_damage:,.0f}")]
    c.muted((X + 6, BODY + 16), f"최근 {n_games}판 중 많이 한 실험체" if n_games else "이번 시즌에 많이 한 실험체")
    for label, x, _ in columns:
        c.muted((x, BODY + 16), label, anchor="mm")
    top, pitch = BODY + 34, (BOTTOM + GAP - BODY - 34) / CHAR_ROWS
    for i, r in enumerate(rows):
        y, art = top + i * pitch, _art(assets, r.character_id, r.skin_code)
        cy, box = y + (pitch - GAP) / 2, (X, y, right, y + pitch - GAP)
        c.panel(box, tint_of(art) or ACCENT, 0.5, 1.25)
        _row_art(c, assets, r.character_id, r.skin_code, box, 156, X)
        c.text((X + 138, cy), r.name, 27, True, max_w=200)
        c.text((456, cy), f"{r.play}판", 24, False, INK, "rm")
        for label, x, value in columns:
            c.text((x, cy), value(r), 28, True, rate_color(r.win_rate) if label == "승률" else INK, "mm", 120)
    return c.png(round(top + len(rows) * pitch - GAP + X))


# --- duo partners ---------------------------------------------------------------------------------------------------------
def render_duo(name: str, duo: list[DuoRow], n_games: int = 0, assets: Assets | None = None, hero: tuple[int, int] = (0, 0), level: int = 0,
               mmr: int = 0, ladder_rank: int = 0, tier_label: str = "", tier_text: str = "") -> bytes:
    rows = duo[:DUO_ROWS]
    c = Canvas(980 if rows else 900)
    _header(c, assets, name, level, tier_text, tier_label, mmr, ladder_rank, hero)
    if not rows:
        return c.png(c.empty("기록 없음", "같이 한 기록이 없음"))
    right = c.w - X
    c.muted((X + 6, BODY + 16), f"최근 {n_games}판에서 같은 팀이었던 사람" if n_games else "최근에 같은 팀이었던 사람")
    for label, x in (("승률", 730), ("평균 순위", 874)):
        c.muted((x, BODY + 16), label, anchor="mm")
    top, pitch, most = BODY + 34, 62, rows[0].play
    for i, r in enumerate(rows):
        y, wins = top + i * pitch, round(r.win_rate * r.play)
        cy = y + (pitch - GAP) / 2
        c.panel((X, y, right, y + pitch - GAP), ACCENT, 0.5 * r.play / most)               # the more games together, the stronger the colour
        c.text((X + 34, cy), i + 1, 28, True, GOLD if i == 0 else MUTED, "mm")
        c.text((X + 70, cy), r.nickname, 27, True, max_w=300)
        c.split_bar(X + 400, cy - 7, 110 * max(0.2, r.play / most), wins, r.play - wins, 14)
        c.text((X + 600, cy), f"{r.play}판", 24, False, INK, "rm")
        c.text((730, cy), pct(r.win_rate), 28, True, rate_color(r.win_rate), "mm")
        c.text((874, cy), f"{r.avg_rank:.1f}등", 27, True, INK, "mm")
    return c.png(round(top + len(rows) * pitch - GAP + X))


# --- play time --------------------------------------------------------------------------------------------------------------
def render_playtime(name: str, r: PlaytimeReport, assets: Assets | None = None, hero: tuple[int, int] = (0, 0), level: int = 0,
                    mmr: int = 0, ladder_rank: int = 0, tier_label: str = "", tier_text: str = "") -> bytes:
    """Four numbers on the left; on the right a day x hour grid, brighter where more was played."""
    c = Canvas(WIDTH if r.games else 900)
    _header(c, assets, name, level, tier_text, tier_label, mmr, ladder_rank, hero)
    n = len(r.days)
    if not r.games:
        return c.png(c.empty("기록 없음", f"최근 {n}일 동안 한 판이 없음"))
    right, th = WIDTH - X, (BOTTOM - BODY - 3 * GAP) / 4
    longest = f" · {r.longest_session_day.month}/{r.longest_session_day.day}" if r.longest_session_day else ""
    facts = [(f"최근 {n}일 · {r.games}판", r.total), ("하루 평균", r.avg_per_day), ("한 판 평균", r.avg_per_game), (f"가장 오래 이어서{longest}", r.longest_session)]
    for i, (label, minutes) in enumerate(facts):
        y = BODY + i * (th + GAP)
        c.panel((X, y, X + SIDE, y + th), None if i else ACCENT, 0.45)
        c.stack(X + SIDE / 2, y + th / 2, fmt_minutes(minutes), label, 32 if i else 40, max_w=SIDE - 24)
    c.panel((RX, BODY, right, BOTTOM))
    x0, y0, cw, ch = RX + 108, BODY + 50, 22.6, (BOTTOM - BODY - 50 - 54) / n
    for hour in range(0, 24, 3):
        c.muted((x0 + hour * cw + cw / 2, BODY + 28), f"{hour}시", 21, "mm")
    for i, day in enumerate(r.days):
        y = y0 + i * ch
        cy = y + ch / 2 - 3
        c.text((RX + 16, cy), WEEKDAYS[day.date.weekday()], 24, True)
        c.muted((RX + 46, cy), f"{day.date.month}/{day.date.day}", 21, max_w=58)
        for hour, minutes in enumerate(day.hours):
            x = x0 + hour * cw
            c.rect((x, y, x + cw - 3, y + ch - 6), mix(PANEL, ACCENT, 0.35 + 0.65 * min(1, minutes / 60)) if minutes > 0 else mix(PANEL, HOLE, 0.6), 4)
        c.text((right - 12, cy), fmt_minutes(day.total), 22, False, INK if day.total else MUTED, "rm", 110)
    diff = r.total - r.prev_total
    c.muted((RX + 16, BOTTOM - 26), "밝을수록 오래 함 · 한국 시간", 21)
    c.text((right - 12, BOTTOM - 26), f"이전 {n}일보다 {fmt_minutes(abs(diff))} {'많음' if diff > 0 else '적음'}" if round(diff) else f"이전 {n}일과 똑같음",
           22, False, INK, "rm", 380)
    return c.png(BOTTOM + X)
