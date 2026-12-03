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
_REGULAR = [_FONT_DIR / "Pretendard-Regular.otf", _FONT_DIR / "NanumGothic.ttf", Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
            Path("C:/Windows/Fonts/malgun.ttf"), Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")]
_BOLD = [_FONT_DIR / "Pretendard-Bold.otf", _FONT_DIR / "NanumGothicBold.ttf", Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
         Path("C:/Windows/Fonts/malgunbd.ttf"), Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")]

BG, PANEL, PANEL2, LINE = "#0b0c10", "#14161c", "#1c1f27", "#2a2d38"
INK, SUB, MUTED = "#f4f5f9", "#d5d9e4", "#9aa0b3"
ACCENT, WIN, LOSE, GOLD = "#6c8cff", "#34d399", "#fb7185", "#fbbf24"
DEFEAT = "#5b9bff"   # a lost game is blue (not red) so a row of losses doesn't read as an error
FRAME = "#7a6a44"    # the thin warm border around the name banner
GRADE_COLORS = {1: "#6b7280", 2: "#4ade80", 3: "#60a5fa", 4: "#c084fc", 5: "#fbbf24", 6: "#f87171"}
GRADE_FILL = {1: "#9aa0aa", 2: "#4caf50", 3: "#2f80ed", 4: "#9b51e0", 5: "#f2a900", 6: "#e5484d"}  # saturated tile colours behind item icons
TIER_THEME = {"이터니티": "#ff6b9a", "데미갓": "#fbbf24"}  # the only tiers the rank alone can name
WEEKDAYS = "월화수목금토일"
S = 2  # supersampling factor
PAD = 20


class RenderError(Exception):
    pass


class Assets(Protocol):
    def char_name(self, cid: int) -> str: ...
    def portrait(self, cid: int, skin: int = 0) -> bytes | None: ...
    def item(self, iid: int) -> bytes | None: ...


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


def _pct(x: float) -> str:
    return f"{x * 100:.1f}%"


def mix(a: str, b: str, t: float) -> str:
    """Blend colour a toward b by t (0..1)."""
    ra, rb = [tuple(int(h[i:i + 2], 16) for i in (1, 3, 5)) for h in (a, b)]
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(ra, rb))


def _png(img: Image.Image) -> bytes:
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


class Canvas:
    """Draws in logical pixels; the backing image is S times larger and scaled down at the end (smooth edges)."""

    def __init__(self, w: int, h: int, bg: str = BG):
        self.w, self.h = w, h
        self.img = Image.new("RGB", (w * S, h * S), bg)
        self.d = ImageDraw.Draw(self.img)

    def rect(self, box, fill, r: int = 0) -> None:
        x0, y0, x1, y1 = (v * S for v in box)
        self.d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), r * S, fill=fill)

    def outline(self, box, color: str, r: int = 0, width: int = 2) -> None:
        x0, y0, x1, y1 = (v * S for v in box)
        self.d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), r * S, outline=color, width=width * S)

    def circle(self, cx: float, cy: float, rad: float, fill: str) -> None:
        self.d.ellipse(((cx - rad) * S, (cy - rad) * S, (cx + rad) * S, (cy + rad) * S), fill=fill)

    def text(self, xy, s: str, size: int = 16, bold: bool = False, fill: str = INK, anchor: str = "la") -> None:
        self.d.text((xy[0] * S, xy[1] * S), s, font=font(round(size * S), bold), fill=fill, anchor=anchor)

    def stack(self, cx: float, cy: float, big: str, label: str, color: str = INK, size: int = 28, label_color: str = MUTED,
              bold_label: bool = False, label_size: int = 16) -> None:
        """Big value over a small label, both centred on cx, the pair centred on cy."""
        self.text((cx, cy - size * 0.42), big, size, True, color, "mm")
        self.text((cx, cy + size * 0.62), label, label_size, bold_label, label_color, "mm")

    def width(self, s: str, size: int, bold: bool = False) -> float:
        return font(round(size * S), bold).getlength(s) / S

    def fit(self, s: str, size: int, bold: bool, max_w: float) -> str:
        if self.width(s, size, bold) <= max_w:
            return s
        while s and self.width(s + "…", size, bold) > max_w:
            s = s[:-1]
        return s + "…"

    def chip(self, x: float, y: float, s: str, fg: str, bg: str, size: int = 15, bold: bool = True) -> float:
        """A pill with text; returns its right edge."""
        w = self.width(s, size, bold) + 22
        h = size + 14
        self.rect((x, y, x + w, y + h), bg, r=h // 2)
        self.text((x + 11, y + 6), s, size, bold, fg)
        return x + w

    def icon(self, data: bytes | None, xy, size: int, circle: bool = False, fallback: str = PANEL2) -> None:
        """Round portraits: a square crop from the top (faces are up there). Item tiles: trim the transparent margin,
        then fit the picture in the box, centred. Nothing is ever stretched."""
        x, y = xy
        img = None
        if data:
            try:
                img = Image.open(io.BytesIO(data)).convert("RGBA")
            except Exception:
                img = None
        if img is None:
            self.circle(x + size / 2, y + size / 2, size / 2, fallback) if circle else self.rect((x, y, x + size, y + size), fallback, r=6)
            return
        px = size * S
        if circle:
            w, h = img.size
            side = min(w, h)
            left = (w - side) // 2
            img = img.crop((left, 0, left + side, side)).resize((px, px), Image.LANCZOS)
            mask = Image.new("L", img.size, 0)
            ImageDraw.Draw(mask).ellipse((0, 0, px - 1, px - 1), fill=255)
            img.putalpha(Image.composite(img.getchannel("A"), Image.new("L", img.size, 0), mask))
            self.img.paste(img, (int(x * S), int(y * S)), img)
            return
        box = img.getchannel("A").getbbox()
        if box:
            img = img.crop(box)
        scale = px / max(img.size)
        nw, nh = max(1, round(img.width * scale)), max(1, round(img.height * scale))
        img = img.resize((nw, nh), Image.LANCZOS)
        self.img.paste(img, (int(x * S) + (px - nw) // 2, int(y * S) + (px - nh) // 2), img)

    def line(self, pts: list[tuple[float, float]], fill: str, width: int = 3) -> None:
        self.d.line([(x * S, y * S) for x, y in pts], fill=fill, width=width * S, joint="curve")

    def png(self, height: int | None = None) -> bytes:
        img = self.img if height is None else self.img.crop((0, 0, self.w * S, height * S))
        out = io.BytesIO()
        img.resize((self.w, (height or self.h)), Image.LANCZOS).save(out, "PNG", optimize=True)
        return out.getvalue()


# Discord shrinks a card to fit roughly 560 x 435 on screen, so the canvases stay narrow (the shrink is then mild) and the
# text sizes below are chosen for the shrunken card, not the canvas.
HEAD_H = 148  # banner + gap


def _banner(c: Canvas, title: str, chips: list[tuple[str, str, str]], tag: str = "ETERNAL RETURN", theme: str = FRAME,
            avatar: bytes | None = None, stats: list[tuple[str, str, str]] = (), level: int = 0,
            rank: tuple[bytes | None, str, str, str] | None = None) -> None:
    """The framed name plate every card starts with: avatar, name with the level beside it, small pills, headline numbers.
    rank = (tier emblem, "4,734 RP", "플래티넘 1 · 84 RP", colour): a block just left of the numbers.
    Everything hangs off one centre line (`mid`); the left and right insides use the same margin."""
    top, h, inset = 20, 116, 26
    mid = top + h // 2
    c.rect((PAD, top, c.w - PAD, top + h), "#13141a", r=18)
    c.outline((PAD, top, c.w - PAD, top + h), theme, 18, 2)
    tx = PAD + inset
    if avatar is not None:
        c.circle(tx + 38, mid, 40, theme)
        c.icon(avatar, (tx + 2, mid - 36), 72, True)
        tx += 100
    cell, emblem_s = 124, 70
    rank_w = 0.0
    if rank:
        emblem, big, small, rank_color = rank
        rank_w = (emblem_s + 12 if emblem else 0) + max(c.width(big, 28, True), c.width(small, 15, True)) + 28
    right = c.w - PAD - inset - cell * len(stats) - rank_w
    lv_w = c.width(f"Lv.{level}", 16, True) + 22 + 14 if level else 0
    name = c.fit(title, 38, True, right - tx - 16 - lv_w)
    cy = mid - 16 if chips else mid               # name and level share one centre line; with no pill row it sits on `mid`
    c.text((tx, cy), name, 38, True, INK, "lm")
    if level:
        c.chip(tx + c.width(name, 38, True) + 14, cy - 15, f"Lv.{level}", SUB, PANEL2, 16, True)
    x = tx
    for text, fg, bg in chips:
        x = c.chip(x, mid + 10, text, fg, bg, 15, True) + 8
    if rank:
        c.rect((right, mid - 30, right + 1, mid + 30), mix("#13141a", INK, 0.14))
        x = right + 16
        if emblem:
            c.icon(emblem, (x, mid - emblem_s / 2), emblem_s)
            x += emblem_s + 12
        c.text((x, mid - 12), big, 28, True, rank_color, "lm")
        c.text((x, mid + 20), small, 15, True, SUB, "lm")
    sx = right + rank_w
    for i, (label, value, color) in enumerate(stats):
        c.rect((sx + cell * i, mid - 30, sx + cell * i + 1, mid + 30), mix("#13141a", INK, 0.14))
        c.stack(sx + cell * (i + 0.5), mid - 2, value, label, color, 32, label_size=16)


def _bar(c: Canvas, x0: float, x1: float, y: float, frac: float, color: str, h: int = 6) -> None:
    c.rect((x0, y, x1, y + h), LINE, r=h // 2)
    c.rect((x0, y, x0 + max(h, (x1 - x0) * max(0.0, min(1.0, frac))), y + h), color, r=h // 2)


def _panel_title(c: Canvas, x: float, y: float, text: str) -> None:
    c.rect((x, y + 2, x + 4, y + 24), ACCENT, r=2)
    c.text((x + 14, y + 13), text, 18, True, INK, "lm")


def recent_header(period: str, summary: MatchSummary) -> str:
    if not summary.n:
        return "최근 전적이 없음"
    return (f"{period} {summary.n}판 · {summary.wins}승 {summary.n - summary.wins}패 · 승률 {_pct(summary.win_rate)} · "
            f"평균 {summary.avg_rank:.1f}등 · 평균 KDA {summary.avg_kda:.2f}")


CARD_H, CARD_GAP, SIDE_W = 130, 14, 250
RECENT_W = 980
COMPACT_W = 720


def _avg(values: list[float]) -> float:
    return sum(values) / len(values) if values else 0.0


def _side_summary(c: Canvas, x: int, y: int, w: int, h: int, period: str, summary: MatchSummary, matches: list[Match],
                  assets: Assets) -> None:
    """Left panel: win/loss, the form strip, three averages and the most-played character."""
    n = summary.n
    c.rect((x, y, x + w, y + h), PANEL, r=18)
    _panel_title(c, x + 20, y + 18, f"{period} {n}판")
    c.text((x + 20, y + 80), f"{summary.wins}승 {summary.n - summary.wins}패", 32, True, INK, "lm")
    c.text((x + w - 20, y + 80), f"{summary.win_rate * 100:.0f}%", 32, True, WIN if summary.win_rate >= 0.5 else INK, "rm")
    _bar(c, x + 20, x + w - 20, y + 104, summary.win_rate, WIN, 8)
    yy = y + 130
    c.text((x + 20, yy + 8), "최근 폼", 16, False, MUTED, "lm")
    for i, m in enumerate(matches[:10]):
        bx = x + 20 + i * 21
        c.rect((bx, yy + 30, bx + 17, yy + 48), WIN if m.win else DEFEAT, r=5)
    yy += 78
    top3 = sum(m.rank <= 3 for m in matches) / n
    rows = [("TOP3", _pct(top3), top3, ACCENT), ("평균 순위", f"{summary.avg_rank:.1f}등", (9 - summary.avg_rank) / 8, ACCENT),
            ("평균 KDA", f"{summary.avg_kda:.2f}", summary.avg_kda / 8, GOLD)]
    for label, value, frac, color in rows:
        c.text((x + 20, yy + 10), label, 16, False, MUTED, "lm")
        c.text((x + w - 20, yy + 10), value, 22, True, INK, "rm")
        _bar(c, x + 20, x + w - 20, yy + 36, frac, color, 5)
        yy += 56
    groups: dict[int, list[Match]] = {}
    for m in matches:
        groups.setdefault(m.character_id, []).append(m)
    if groups:
        c.rect((x + 20, yy + 2, x + w - 20, yy + 3), LINE)
        c.text((x + 20, yy + 24), "많이 한 실험체", 16, False, MUTED, "lm")
        for k, (cid, g) in enumerate(sorted(groups.items(), key=lambda kv: -len(kv[1]))[:2]):
            ry = yy + 44 + k * 62
            c.icon(assets.portrait(cid, g[0].skin_code), (x + 20, ry), 50, True)
            c.text((x + 82, ry + 15), c.fit(assets.char_name(cid), 20, True, 96), 20, True, INK, "lm")
            c.text((x + 82, ry + 38), f"{len(g)}판", 16, False, MUTED, "lm")
            wr = sum(m.win for m in g) / len(g)
            c.text((x + w - 20, ry + 25), f"{wr * 100:.0f}%", 26, True, WIN if wr >= 0.5 else INK, "rm")


def render_recent(name: str, matches: list[Match], summary: MatchSummary, assets: Assets, now: datetime,
                  period: str = "최근", limit: int = 4, level: int = 0, mmr: int = 0, ladder_rank: int = 0,
                  tier_label: str = "", compact: bool = False, tier_text: str = "") -> bytes:
    """compact: just the game cards (no side summary, no empty slots) - for a remark about one game."""
    rows = matches[:limit]
    width = COMPACT_W if compact else RECENT_W
    list_x, list_w = (PAD, width - 2 * PAD) if compact else (PAD + SIDE_W + 14, width - 2 * PAD - SIDE_W - 14)
    body = max(0 if compact else (4 * (CARD_H + CARD_GAP) if summary.n else 0), max(1, len(rows)) * (CARD_H + CARD_GAP))
    top = PAD if compact else HEAD_H                        # compact: no name plate, the game cards start at the margin
    c = Canvas(width, top + body - CARD_GAP + PAD)          # bottom margin = side margin
    chips = []
    rank = None
    if ladder_rank and mmr and not compact:
        tier_image = getattr(assets, "tier_image", None)
        rank = (tier_image(tier_text) if tier_image and tier_text else None, f"{mmr:,} RP", tier_text,
                TIER_THEME.get(tier_label, INK))
    elif tier_text or tier_label:
        chips.append((tier_text or tier_label, "#111319" if tier_label else SUB, TIER_THEME.get(tier_label, PANEL2)))
    stats = []
    if summary.n and compact:
        stats = [("랭크 RP", f"{mmr:,}", TIER_THEME.get(tier_label, INK))] if ladder_rank else []
    elif summary.n:
        stats = [("최근 승률", f"{summary.win_rate * 100:.0f}%", WIN if summary.win_rate >= 0.5 else INK),
                 ("평균 순위", f"{summary.avg_rank:.1f}등", INK)]
    avatar = assets.portrait(matches[0].character_id, matches[0].skin_code) if matches else None
    if not compact:
        _banner(c, name, chips, theme=TIER_THEME.get(tier_label, FRAME), avatar=avatar, stats=stats,
                level=level or (matches[0].account_level if matches else 0), rank=rank)
    if summary.n and not compact:
        _side_summary(c, PAD, HEAD_H, SIDE_W, body - CARD_GAP, period, summary, matches, assets)
    for i, m in enumerate(rows):
        x, y = list_x, top + i * (CARD_H + CARD_GAP)
        cy = y + 78
        color = WIN if m.win else DEFEAT
        c.rect((x, y, x + list_w, y + CARD_H), mix(PANEL, color, 0.10), r=16)
        c.outline((x, y, x + list_w, y + CARD_H), mix(PANEL, color, 0.45), 16, 2)
        c.rect((x, y + 14, x + 5, y + CARD_H - 14), color, r=2)
        c.text((x + 22, y + 32), "승리" if m.win else "패배", 24, True, color, "ls")        # same baseline as the line beside it
        c.text((x + 22 + c.width("승리", 24, True) + 12, y + 32), f"{m.mode_name} · {fmt_duration(m.seconds)} · {ago(m.started, now)}",
               16.5, False, "#e0e4ee", "ls")  # a touch brighter than SUB, not white
        c.icon(assets.portrait(m.character_id, m.skin_code), (x + 22, y + 42), 56, True)
        c.text((x + 50, y + 114), c.fit(assets.char_name(m.character_id), 15, True, 80), 15, True, SUB, "mm")
        # one grid for every card: TK / K / A cells, then 딜량, then 등수, with a hairline between the groups
        edges = [x + 102, x + 160, x + 218, x + 276, x + 398, x + 486]
        for j, (val, label) in enumerate(((m.tk, "TK"), (m.k, "K"), (m.a, "A"))):
            c.stack((edges[j] + edges[j + 1]) / 2, cy, str(val), label, INK, 32)
        c.stack((edges[3] + edges[4]) / 2, cy, f"{m.damage:,}", "딜량", INK, 26)
        if m.mode == 3 and m.mmr_gain:
            c.stack((edges[4] + edges[5]) / 2, cy, f"{m.rank}등", f"{m.mmr_gain:+d}", GOLD if m.rank == 1 else INK, 28,
                    WIN if m.mmr_gain > 0 else LOSE, True)
        else:
            c.stack((edges[4] + edges[5]) / 2, cy, f"{m.rank}등", f"KDA {m.kda:.1f}", GOLD if m.rank == 1 else INK, 28)
        for ex in (edges[0], edges[3], edges[4], edges[5]):
            c.rect((ex, cy - 34, ex + 1, cy + 34), mix(PANEL, INK, 0.13))
        # items: two rows (3 + 2) of bright grade-coloured tiles with the icon filling them - dark icons need a light backing
        tile, step = 44, 50
        x0 = x + list_w - 22 - (2 * step + tile)               # right margin 22 = the left margin of the portrait
        for j, (iid, grade) in enumerate(m.items[:5]):
            col, row = (j, 0) if j < 3 else (j - 3 + 0.5, 1)
            ix, iy = x0 + col * step, y + 18 + row * (tile + 6)   # 18 above, 18 below
            c.rect((ix, iy, ix + tile, iy + tile), GRADE_FILL.get(grade, "#9aa0aa"), r=9)
            c.icon(assets.item(iid), (ix + 2, iy + 2), tile - 4, fallback="#6b7280")
    if not summary.n:
        c.text((list_x, top + 8), "표시할 판이 없음", 20, False, MUTED)
    return c.png()


def _sparkline(c: Canvas, box, values: list[int], color: str) -> None:
    x0, y0, x1, y1 = box
    if len(values) < 2:
        return
    lo, hi = min(values), max(values)
    span = max(1, hi - lo)
    pts = [(x0 + (x1 - x0) * i / (len(values) - 1), y1 - (y1 - y0) * (v - lo) / span) for i, v in enumerate(values)]
    c.line(pts, color, 3)
    c.circle(pts[-1][0], pts[-1][1], 6, color)


def render_season(s: SeasonSummary, chars: list[CharRow], assets: Assets, season_name: str = "") -> bytes:
    width, left_w, hero_h, row2_h = 980, 300, 210, 230
    top = chars[:3]
    modes = ([("랭크", s.ranked)] if s.ranked else []) + [(m.name, m) for m in s.modes[:3]]
    theme = TIER_THEME.get(s.tier_label, FRAME)
    height = HEAD_H + hero_h + (14 + row2_h if (modes or top) else 0) + PAD
    c = Canvas(width, height)
    chips = []
    if s.tier_text or s.tier_label:
        chips.append((s.tier_text or s.tier_label, "#111319" if s.tier_label else SUB, theme if s.tier_label else PANEL2))
    chips.append((f"최근 {s.play}판", MUTED, PANEL2))
    stats = [("전체 순위", f"{s.ladder_rank:,}위", theme if s.tier_label else INK)] if s.ladder_rank else []
    stats += [("승률", _pct(s.win_rate), WIN if s.win_rate >= 0.5 else INK)]
    _banner(c, s.name, chips, theme=theme, avatar=assets.portrait(top[0].character_id) if top else None, stats=stats,
            level=s.level)
    y = HEAD_H
    c.rect((PAD, y, PAD + left_w, y + hero_h), PANEL, r=18)
    if s.ladder_rank:
        _panel_title(c, PAD + 18, y + 16, "랭크 RP")
        c.text((PAD + 24, y + 84), f"{s.mmr:,}", 56, True, theme if s.tier_label else INK, "lm")
        tier_image = getattr(assets, "tier_image", None)
        emblem = tier_image(s.tier_text) if tier_image and s.tier_text else None
        if emblem:
            c.icon(emblem, (PAD + left_w - 24 - 76, y + 40), 76)
    else:
        _panel_title(c, PAD + 18, y + 16, f"{s.win}승 {s.play - s.win}패")
        c.text((PAD + 24, y + 84), _pct(s.win_rate), 56, True, WIN if s.win_rate >= 0.5 else INK, "lm")
    if len(s.mmr_series) >= 2:
        up = s.mmr_series[-1] >= s.mmr_series[0]
        _sparkline(c, (PAD + 26, y + 124, PAD + left_w - 28, y + 168), s.mmr_series, WIN if up else LOSE)
        c.text((PAD + 24, y + 186), f"랭크 {len(s.mmr_series)}판", 15, False, MUTED, "lm")
        c.text((PAD + left_w - 24, y + 186), f"{s.mmr_series[-1] - s.mmr_series[0]:+,} RP", 17, True, WIN if up else LOSE, "rm")
    gx = PAD + left_w + 14
    col_w = (width - PAD - gx - 2 * 14) / 3
    tiles = [("TOP3", _pct(s.top3_rate), INK), ("평균 순위", f"{s.avg_rank:.1f}등", INK),
             ("KDA", f"{s.kda:.2f}", GOLD if s.kda >= 5 else INK), ("평균 딜량", f"{s.avg_damage:,.0f}", INK),
             ("플레이타임", fmt_minutes(s.play_seconds / 60), INK)]
    tiles.insert(0, ("게임 수", f"{s.play:,}", INK) if not s.ladder_rank else ("승률", _pct(s.win_rate), WIN if s.win_rate >= 0.5 else INK))
    th = (hero_h - 14) / 2
    for i, (label, value, color) in enumerate(tiles):
        x, ty = gx + (i % 3) * (col_w + 14), y + (i // 3) * (th + 14)
        c.rect((x, ty, x + col_w, ty + th), PANEL, r=16)
        size = 32
        while size > 18 and c.width(value, size, True) > col_w - 24:
            size -= 2
        c.stack(x + col_w / 2, ty + th / 2, value, label, color, size)
    y += hero_h + 14
    if modes or top:
        c.rect((PAD, y, PAD + left_w, y + row2_h), PANEL, r=18)
        _panel_title(c, PAD + 18, y + 16, "모드별 승률")
        for i, (label, m) in enumerate(modes[:4]):
            my = y + 74 + i * 38
            c.text((PAD + 22, my), label, 18, True, INK, "lm")
            c.text((PAD + left_w - 22, my), _pct(m.win_rate), 20, True, WIN if m.win_rate >= 0.5 else SUB, "rm")
            _bar(c, PAD + 22, PAD + left_w - 22, my + 14, m.win_rate, WIN if m.win_rate >= 0.5 else ACCENT, 5)
        cx0 = PAD + left_w + 14
        c.rect((cx0, y, width - PAD, y + row2_h), PANEL, r=18)
        _panel_title(c, cx0 + 18, y + 16, "모스트 실험체")
        cw = (width - PAD - cx0 - 24) / max(1, len(top))
        for i, ch in enumerate(top):
            cx = cx0 + 12 + cw * i + cw / 2
            c.icon(assets.portrait(ch.character_id), (cx - 36, y + 54), 72, True)
            c.text((cx, y + 144), ch.name, 20, True, INK, "mm")
            c.text((cx, y + 172), _pct(ch.win_rate), 26, True, WIN if ch.win_rate >= 0.5 else SUB, "mm")
            c.text((cx, y + 200), f"{ch.play}게임", 16, False, MUTED, "mm")
    return c.png()


def render_characters(name: str, chars: list[CharRow], assets: Assets, n_games: int = 0) -> bytes:
    rows = chars[:5]
    width, row_h, gap = 800, 92, 10
    c = Canvas(width, HEAD_H + max(1, len(rows)) * (row_h + gap) - gap + PAD)
    stats = ([("모스트", rows[0].name, INK), ("승률", _pct(rows[0].win_rate), WIN if rows[0].win_rate >= 0.5 else INK)] if rows else [])
    _banner(c, name, [("모스트 실험체", INK, PANEL2), (f"최근 {n_games}판" if n_games else "이번 시즌", MUTED, PANEL2)],
            avatar=assets.portrait(rows[0].character_id) if rows else None, stats=stats)
    for i, ch in enumerate(rows):
        y = HEAD_H + i * (row_h + gap)
        cy = y + row_h / 2
        c.rect((PAD, y, width - PAD, y + row_h), PANEL, r=16)
        c.text((PAD + 28, cy), f"{i + 1}", 24, True, GOLD if i == 0 else MUTED, "mm")
        c.icon(assets.portrait(ch.character_id), (PAD + 56, cy - 32), 64, True)
        c.text((PAD + 138, cy - 14), ch.name, 24, True, INK, "lm")
        c.text((PAD + 138, cy + 16), f"{ch.play}게임", 16, False, MUTED, "lm")
        c.stack(width - 330, cy, _pct(ch.win_rate), "승률", WIN if ch.win_rate >= 0.5 else INK, 28)
        c.stack(width - 215, cy, f"{ch.avg_rank:.1f}등", "평균 순위", INK, 28)
        c.stack(width - 105, cy, f"{ch.kda:.2f}", "KDA", GOLD if ch.kda >= 5 else INK, 28)
    if not rows:
        c.text((PAD + 4, HEAD_H + 8), "기록이 없음", 20, False, MUTED)
    return c.png()


def render_duo(name: str, duo: list[DuoRow], n_games: int = 0) -> bytes:
    rows = duo[:5]
    width, row_h, gap = 720, 88, 10
    c = Canvas(width, HEAD_H + max(1, len(rows)) * (row_h + gap) - gap + PAD)
    stats = [("1위 파트너", rows[0].nickname[:8], INK), ("함께", f"{rows[0].play}판", INK)] if rows else []
    _banner(c, name, [("같이 한 사람", INK, PANEL2), (f"최근 {n_games}판" if n_games else "최근", MUTED, PANEL2)], stats=stats)
    for i, r in enumerate(rows):
        y = HEAD_H + i * (row_h + gap)
        cy = y + row_h / 2
        c.rect((PAD, y, width - PAD, y + row_h), PANEL, r=16)
        c.text((PAD + 28, cy), f"{i + 1}", 24, True, GOLD if i == 0 else MUTED, "mm")
        c.text((PAD + 62, cy - 14), c.fit(r.nickname, 24, True, 280), 24, True, INK, "lm")
        c.text((PAD + 62, cy + 16), f"{r.play}게임", 16, False, MUTED, "lm")
        c.stack(width - 215, cy, _pct(r.win_rate), "승률", WIN if r.win_rate >= 0.5 else INK, 28)
        c.stack(width - 105, cy, f"{r.avg_rank:.1f}등", "평균 순위", INK, 28)
    if not rows:
        c.text((PAD + 4, HEAD_H + 8), "같이 한 기록이 없음", 20, False, MUTED)
    return c.png()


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
