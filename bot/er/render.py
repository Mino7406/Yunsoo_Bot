"""Stat cards drawn with Pillow, modelled on dak.gg's own screens: a recent-games list, season summary,
most-played characters, duo partners, and the 7-day play-time calendar. Every function returns PNG bytes."""
import functools
import io
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Protocol

from PIL import Image, ImageDraw, ImageFont

from bot.er.stats import CharRow, DuoRow, Match, MatchSummary, PlaytimeReport, SeasonSummary

KST = timezone(timedelta(hours=9))
_FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_REGULAR = [_FONT_DIR / "NanumGothic.ttf", Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
            Path("C:/Windows/Fonts/malgun.ttf"), Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")]
_BOLD = [_FONT_DIR / "NanumGothicBold.ttf", Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
         Path("C:/Windows/Fonts/malgunbd.ttf"), Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")]

BG, PANEL, HEADER = "#f2f4f7", "#ffffff", "#2d3340"
INK, MUTED, LINE = "#1b1f27", "#8a93a2", "#e3e6eb"
WIN, LOSE = "#14b88a", "#9aa0aa"
GRADE_COLORS = {1: "#9aa0aa", 2: "#4caf50", 3: "#2f80ed", 4: "#9b51e0", 5: "#f2a900", 6: "#e5484d"}
WEEKDAYS = "월화수목금토일"


class RenderError(Exception):
    pass


class Assets(Protocol):
    def char_name(self, cid: int) -> str: ...
    def portrait(self, cid: int) -> bytes | None: ...
    def item(self, iid: int) -> bytes | None: ...
    def tier(self, tid: int) -> tuple[str, bytes | None]: ...


@functools.lru_cache(maxsize=32)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for path in (_BOLD if bold else _REGULAR):
        if path.exists():
            return ImageFont.truetype(str(path), size)
    raise RenderError("no Korean font found (install fonts-nanum)")


def fmt_minutes(minutes: float) -> str:
    m = round(minutes)
    if m <= 0:
        return "-"
    h, rest = divmod(m, 60)
    if h and rest:
        return f"{h}시간 {rest}분"
    return f"{h}시간" if h else f"{rest}분"


def fmt_duration(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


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


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def _icon(data: bytes | None, size: int, circle: bool = False) -> Image.Image | None:
    if not data:
        return None
    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA").resize((size, size), Image.LANCZOS)
    except Exception:
        return None
    if circle:
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size - 1, size - 1), fill=255)
        img.putalpha(Image.composite(img.getchannel("A"), Image.new("L", (size, size), 0), mask))
    return img


def _paste(img: Image.Image, icon: Image.Image | None, xy: tuple[int, int], size: int, fallback: str = "#c9ced6",
           circle: bool = False) -> None:
    if icon is not None:
        img.paste(icon, xy, icon)
        return
    d = ImageDraw.Draw(img)
    box = (xy[0], xy[1], xy[0] + size, xy[1] + size)
    d.ellipse(box, fill=fallback) if circle else d.rounded_rectangle(box, 6, fill=fallback)


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def _header(d: ImageDraw.ImageDraw, width: int, title: str, sub: str, height: int = 78) -> None:
    d.rectangle((0, 0, width, height), fill=HEADER)
    d.text((24, 14), title, font=font(24, True), fill="white")
    d.text((24, 48), sub, font=font(14), fill="#aab2c0")


FOOTER_H = 40


def recent_header(period: str, summary: MatchSummary) -> str:
    if not summary.n:
        return "최근 전적이 없음"
    return (f"{period} {summary.n}판 · {summary.wins}승 {summary.n - summary.wins}패 · 승률 {_pct(summary.win_rate)} · "
            f"평균 {summary.avg_rank:.1f}등 · 평균 KDA {summary.avg_kda:.2f}")


def recent_footer(shown: list[Match], summary: MatchSummary) -> str:
    """The card lists only the latest games while the header counts more: say where the rest (and their wins) are."""
    hidden = summary.n - len(shown)
    if hidden <= 0:
        return ""
    shown_wins = sum(m.win for m in shown)
    return f"위는 최근 {len(shown)}판 ({shown_wins}승) · 이전 {hidden}판에 {summary.wins - shown_wins}승 더 있음"


def render_recent(name: str, matches: list[Match], summary: MatchSummary, assets: Assets, now: datetime,
                  period: str = "최근", limit: int = 5) -> bytes:
    rows = matches[:limit]
    width, head, row_h = 840, 78, 108
    footer = recent_footer(rows, summary)
    img = Image.new("RGB", (width, head + max(1, len(rows)) * row_h + (FOOTER_H if footer else 12)), BG)
    d = ImageDraw.Draw(img)
    _header(d, width, name, recent_header(period, summary), head)
    for i, m in enumerate(rows):
        y = head + i * row_h
        color = WIN if m.win else LOSE
        d.rectangle((0, y + 6, width, y + row_h - 2), fill=PANEL)
        d.rectangle((0, y + 6, 8, y + row_h - 2), fill=color)
        d.text((26, y + 16), "승리" if m.win else "패배", font=font(18, True), fill=color)
        d.text((26, y + 42), m.mode_name, font=font(14), fill=INK)
        d.text((26, y + 62), fmt_duration(m.seconds), font=font(13), fill=MUTED)
        d.text((26, y + 80), ago(m.started, now), font=font(13), fill=MUTED)
        _paste(img, _icon(assets.portrait(m.character_id), 64, True), (118, y + 14), 64, circle=True)
        d.text((150, y + 84), assets.char_name(m.character_id), font=font(12), fill=MUTED, anchor="ma")
        for x, big, label in ((205, f"{m.tk} / {m.k} / {m.a}", "TK / K / A"), (335, f"{m.damage:,}", "딜량"),
                              (445, f"{m.kda:.2f}", "평점(KDA)"), (545, f"#{m.rank}", "등수")):
            d.text((x, y + 30), big, font=font(20, True), fill=INK)
            d.text((x, y + 58), label, font=font(12), fill=MUTED)
        for j, (iid, grade) in enumerate(m.items[:5]):
            x = 620 + j * 40
            d.rounded_rectangle((x, y + 32, x + 36, y + 68), 6, fill=GRADE_COLORS.get(grade, "#9aa0aa"))
            _paste(img, _icon(assets.item(iid), 32), (x + 2, y + 34), 32, fallback="#6b7280")
    if not rows:
        d.text((24, head + 36), "표시할 판이 없음", font=font(18), fill=MUTED)
    if footer:
        d.text((24, head + len(rows) * row_h + 12), footer, font=font(14), fill=MUTED)
    return _png(img)


def _stat(d: ImageDraw.ImageDraw, x: int, y: int, label: str, value: str) -> None:
    d.text((x, y), value, font=font(24, True), fill=INK)
    d.text((x, y + 34), label, font=font(13), fill=MUTED)


def render_season(s: SeasonSummary, chars: list[CharRow], assets: Assets) -> bytes:
    width = 760
    top = chars[:3]
    height = 210 + 150 + (len(s.modes[:3]) + (1 if s.ranked else 0)) * 30 + (len(top) * 64 + 40 if top else 0)
    img = Image.new("RGB", (width, height), BG)
    d = ImageDraw.Draw(img)
    tier_name, tier_icon = assets.tier(s.tier_id)
    _header(d, width, s.name, f"계정 레벨 {s.level}", 110)
    _paste(img, _icon(tier_icon, 76, True), (width - 110, 17), 76, circle=True)
    grade = f" {s.grade}" if s.grade and tier_name not in ("이터니티", "데미갓", "미스릴", "언랭크", "") else ""
    d.text((24, 72), f"{tier_name or '티어 정보 없음'}{grade} · {s.mmr:,} MMR · {s.rp} RP", font=font(16, True), fill="white")
    d.rectangle((0, 110, width, 270), fill=PANEL)
    cols = [(24, "게임 수", f"{s.play:,}"), (210, "승률", _pct(s.win_rate)), (396, "TOP3", _pct(s.top3_rate)),
            (582, "평균 순위", f"#{s.avg_rank:.1f}")]
    for x, label, value in cols:
        _stat(d, x, 130, label, value)
    cols2 = [(24, "KDA", f"{s.kda:.2f}"), (210, "평균 딜량", f"{s.avg_damage:,.0f}"), (396, "평균 TK", f"{s.avg_tk:.1f}"),
             (582, "플레이타임", fmt_minutes(s.play_seconds / 60))]
    for x, label, value in cols2:
        _stat(d, x, 200, label, value)
    y = 290
    lines = ([("랭크", s.ranked)] if s.ranked else []) + [(m.name, m) for m in s.modes[:3]]
    for label, m in lines:
        d.text((24, y), f"{label}", font=font(15, True), fill=INK)
        d.text((150, y), f"{m.play}게임 · 승률 {_pct(m.win_rate)} · {fmt_minutes(m.seconds / 60)}", font=font(15), fill=MUTED)
        y += 30
    y += 14
    for c in top:
        d.rectangle((0, y, width, y + 58), fill=PANEL)
        _paste(img, _icon(assets.portrait(c.character_id), 46, True), (20, y + 6), 46, circle=True)
        d.text((80, y + 10), c.name, font=font(17, True), fill=INK)
        d.text((80, y + 34), f"{c.play}게임 · 승률 {_pct(c.win_rate)} · 평균 {c.avg_rank:.1f}등", font=font(13), fill=MUTED)
        y += 64
    return _png(img.crop((0, 0, width, y + 12)) if y + 12 < height else img)


def render_characters(name: str, chars: list[CharRow], assets: Assets) -> bytes:
    rows = chars[:6]
    width, head, row_h = 760, 78, 70
    img = Image.new("RGB", (width, head + max(1, len(rows)) * row_h + 12), BG)
    d = ImageDraw.Draw(img)
    _header(d, width, name, "많이 한 실험체 (이번 시즌)", head)
    for i, c in enumerate(rows):
        y = head + i * row_h
        d.rectangle((0, y + 6, width, y + row_h - 2), fill=PANEL)
        _paste(img, _icon(assets.portrait(c.character_id), 52, True), (20, y + 12), 52, circle=True)
        d.text((88, y + 14), c.name, font=font(18, True), fill=INK)
        d.text((88, y + 40), f"{c.play}게임 · {fmt_minutes(c.seconds / 60)}", font=font(13), fill=MUTED)
        bar_x, bar_w = 270, 150
        d.rounded_rectangle((bar_x, y + 36, bar_x + bar_w, y + 46), 5, fill=LINE)
        d.rounded_rectangle((bar_x, y + 36, bar_x + max(4, int(bar_w * c.win_rate)), y + 46), 5, fill=WIN)
        d.text((bar_x, y + 12), f"승률 {_pct(c.win_rate)}", font=font(15, True), fill=INK)
        for x, big, label in ((450, f"#{c.avg_rank:.1f}", "평균 순위"), (550, f"{c.kda:.2f}", "KDA"),
                              (640, f"{c.avg_damage:,.0f}", "평균 딜량")):
            d.text((x, y + 14), big, font=font(17, True), fill=INK)
            d.text((x, y + 40), label, font=font(12), fill=MUTED)
    if not rows:
        d.text((24, head + 24), "기록이 없음", font=font(18), fill=MUTED)
    return _png(img)


def render_duo(name: str, duo: list[DuoRow]) -> bytes:
    rows = duo[:6]
    width, head, row_h = 680, 78, 66
    img = Image.new("RGB", (width, head + max(1, len(rows)) * row_h + 12), BG)
    d = ImageDraw.Draw(img)
    _header(d, width, name, "함께 플레이 (이번 시즌)", head)
    d.text((width - 24, 50), "승률 · 평균 순위", font=font(13), fill="#aab2c0", anchor="ra")
    for i, r in enumerate(rows):
        y = head + i * row_h
        d.rectangle((0, y + 6, width, y + row_h - 2), fill=PANEL)
        d.text((24, y + 12), r.nickname, font=font(18, True), fill=INK)
        d.text((24, y + 38), f"{r.play}게임", font=font(14), fill=MUTED)
        d.text((width - 150, y + 20), _pct(r.win_rate), font=font(20, True), fill=INK, anchor="ra")
        d.text((width - 24, y + 20), f"#{r.avg_rank:.1f}", font=font(20, True), fill=INK, anchor="ra")
    if not rows:
        d.text((24, head + 24), "함께 한 기록이 없음", font=font(18), fill=MUTED)
    return _png(img)


def _heat(minutes: float) -> tuple[int, int, int]:
    if minutes <= 0:
        return (52, 56, 66)
    t = min(minutes / 60, 1.0)
    return tuple(int(a + (b - a) * t) for a, b in zip((72, 82, 150), (104, 120, 255)))


def render_playtime(name: str, r: PlaytimeReport) -> bytes:
    width, left, top = 900, 100, 200
    cell_w, cell_h, gap = 24, 30, 3
    height = top + len(r.days) * (cell_h + gap) + 120
    img = Image.new("RGB", (width, height), "#16181d")
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((16, 16, width - 16, height - 16), 14, fill="#202329")
    d.text((40, 36), f"{name} · 이터널 리턴", font=font(16, True), fill="#d6dae2")
    d.text((40, 64), fmt_minutes(r.total) if r.total else "플레이 기록 없음", font=font(40, True), fill="white")
    diff = r.total - r.prev_total
    cmp = (f"이전 {len(r.days)}일보다 {fmt_minutes(abs(diff))} {'많음' if diff > 0 else '적음'}"
           if r.prev_total or r.total else "")
    d.text((40, 128), " | ".join(p for p in (f"최근 {len(r.days)}일", cmp, f"{r.games}게임") if p), font=font(15), fill="#a8afbd")
    for hour in (0, 6, 12, 18, 24):
        d.text((left + hour * (cell_w + gap) / 1.0 - (0 if hour == 24 else 0), top - 22), f"{hour}시",
               font=font(12), fill="#8a93a2", anchor="ma" if 0 < hour < 24 else ("la" if hour == 0 else "ra"))
    for i, day in enumerate(r.days):
        y = top + i * (cell_h + gap)
        wd = WEEKDAYS[day.date.weekday()]
        d.text((40, y + 6), f"{day.date.month}/{day.date.day} {wd}", font=font(13), fill="#a8afbd")
        for h in range(24):
            x = left + h * (cell_w + gap)
            d.rounded_rectangle((x, y, x + cell_w, y + cell_h), 4, fill=_heat(day.hours[h]))
        d.text((left + 24 * (cell_w + gap) + 14, y + 6), fmt_minutes(day.total), font=font(13, True), fill="#d6dae2")
    y = top + len(r.days) * (cell_h + gap) + 14
    d.text((40, y), f"하루 평균 {fmt_minutes(r.avg_per_day)} | 게임당 {fmt_minutes(r.avg_per_game)}", font=font(15), fill="#d6dae2")
    if r.longest_session:
        day = r.longest_session_day
        d.text((40, y + 28), f"최장 연속 {fmt_minutes(r.longest_session)} {day.month}/{day.day}", font=font(15), fill="#d6dae2")
    return _png(img)
