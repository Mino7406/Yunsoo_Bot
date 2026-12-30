"""One stat card for every game but Eternal Return, on the page of cardkit.py: a header with the player's emblem and a picture of
what they play most, their numbers, and a list whose rows carry the champion / hero / weapon / game they are about.
The pictures are downloaded when a source gives them; a missing one leaves its place in the game's own colour, never an error."""
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from bot.games.cardkit import (ACCENT, BODY, BOTTOM, DEFEAT, GAP, INK, PANEL, RX, SIDE, WIDTH, WIN, X, Canvas, bright, mix, pct, rate_color, tint_of)
from bot.games.common import Cache, http_bytes

ACCENTS = {"warframe": "#7c6cf0", "lol": "#c8aa6e", "overwatch": "#f99e1a", "maple": "#f26b4f", "valorant": "#ff4655", "steam": "#1b9bd8"}
GAME_TITLES = {"warframe": "워프레임", "lol": "리그 오브 레전드", "overwatch": "오버워치 2", "maple": "메이플스토리", "valorant": "발로란트", "steam": "스팀"}
MAX_STATS, MAX_ROWS = 8, 6
# where the picture sits in the header and in a row, as Canvas.art() takes it: how wide the whole picture is drawn, and which point of it is in the middle
HEADER_ART = {"lol": {"size": 340, "focus": (0.5, 0.36)}, "overwatch": {"size": 340, "focus": (0.5, 0.42)},
              "warframe": {"size": 330, "focus": (0.5, 0.5), "fade": (0, 0), "trimmed": True}, "steam": {"size": 460, "focus": (0.5, 0.5), "fade": (0.6, 0)},
              "maple": {"size": 150, "focus": (0.5, 0.42), "fade": (0, 0), "trimmed": True}}
HEADER_ART_W = {"steam": 460, "maple": 200}
ROW_ART = {"lol": {"size": 150, "focus": (0.5, 0.36)}, "overwatch": {"size": 128, "focus": (0.5, 0.42)},
           "warframe": {"size": 116, "focus": (0.5, 0.5), "fade": (0, 0), "trimmed": True}, "steam": {"size": 206, "focus": (0.46, 0.5), "fade": (0, 0.4)}}
ROW_ART_W = {"steam": 168}
EMBLEM_GAMES = {"lol", "valorant"}            # the header icon is a rank emblem: the rank line takes its colour
_icons = Cache()


@dataclass
class Row:
    name: str
    sub: str = ""                              # muted line under the name ("31승 32패")
    frac: float | None = None                  # bar 0..1 (None = no bar)
    right: str = ""                            # bold text at the right end
    icon: bytes | None = None                  # a small picture (a badge, an item)
    art: bytes | None = None                   # a big picture that fades into the row; used instead of the icon
    record: tuple[int, int] | None = None      # (wins, losses): the bar shows both, and `right` is coloured as a win rate
    tint: str | None = None                    # the row's colour (default: taken from its picture)


@dataclass
class Badge:
    """A small box above the list: a role and its tier."""
    label: str
    value: str
    icon: bytes | None = None


def fetch_icons(urls: list[str | None], get: Callable[[str], bytes] = http_bytes) -> list[bytes | None]:
    """The pictures at these URLs, in order (None where there is no URL or the download failed). Downloaded side by side and
    kept for a day, so a card costs a handful of quick requests at most."""
    def one(url: str | None) -> bytes | None:
        if not url:
            return None
        try:
            return _icons.get(url, 86400, lambda: get(url))
        except Exception:
            return None
    if not urls:
        return []
    with ThreadPoolExecutor(max_workers=min(6, len(urls))) as pool:
        return list(pool.map(one, urls))


_facts = threading.local()


def take_facts() -> list[str]:
    """What the card drawn last in this thread said (header line and stat grid), for a spoken verdict on it. Read once."""
    out, _facts.last = getattr(_facts, "last", []), []
    return out


def _record_column(c: Canvas, title: str, record: tuple[int, int], stats: list[tuple[str, str]], bottom: float) -> None:
    """The left column of a game with wins and losses: the win rate as a big ring, then the other numbers line by line."""
    wins, losses = record
    c.panel((X, BODY, X + SIDE, bottom), WIN if wins >= losses else DEFEAT, 0.2, 1.3)
    cx = X + SIDE / 2
    c.muted((cx, BODY + 28), title, anchor="mm", max_w=SIDE - 32)
    c.ring(cx, BODY + 134, 84, wins, losses, 22, 42)
    c.text((cx, BODY + 250), f"{wins:,}승 {losses:,}패", 30, True, INK, "mm", SIDE - 32)
    top = BODY + 288
    step = min(66.0, (bottom - 10 - top) / max(1, len(stats)))
    for i, (label, value) in enumerate(stats):
        cy = top + (i + 0.5) * step
        c.rect((X + 18, top + i * step, X + SIDE - 18, top + i * step + 1), mix(PANEL, INK, 0.13))
        used = c.muted((X + 18, cy), label)
        c.text((X + SIDE - 18, cy), value, 25, True, INK, "rm", SIDE - 48 - used)


def _stat_column(c: Canvas, stats: list[tuple[str, str]], accent: str, bottom: float) -> None:
    """The left column without wins and losses: the numbers as tiles, the first one in the game's colour."""
    h = (bottom - BODY - GAP * (len(stats) - 1)) / len(stats)
    for i, (label, value) in enumerate(stats):
        y = BODY + i * (h + GAP)
        c.panel((X, y, X + SIDE, y + h), None if i else accent, 0.45)
        c.stack(X + SIDE / 2, y + h / 2, value, label, 34 if i else 42, max_w=SIDE - 28)


def _stat_grid(c: Canvas, stats: list[tuple[str, str]], h: float) -> float:
    """The numbers as tiles across the whole page, four to a line; returns where they end."""
    cols = min(4, len(stats))
    w = (c.w - 2 * X - GAP * (cols - 1)) / cols
    for i, (label, value) in enumerate(stats):
        x, y = X + (i % cols) * (w + GAP), BODY + (i // cols) * (h + GAP)
        c.panel((x, y, x + w, y + h))
        c.stack(x + w / 2, y + h / 2, value, label, 30, max_w=w - 20)
    return BODY + ((len(stats) + cols - 1) // cols) * (h + GAP)


def _badges(c: Canvas, badges: list[Badge], accent: str) -> float:
    """Role and tier boxes above the list; returns where the list starts."""
    w = (WIDTH - X - RX - GAP * (len(badges) - 1)) / len(badges)
    for i, b in enumerate(badges):
        x = RX + i * (w + GAP)
        c.panel((x, BODY, x + w, BODY + 92), tint_of(b.icon) or accent, 0.42)
        tx = x + (112 if c.icon(b.icon, x + 58, BODY + 46, 84) else 20)
        c.muted((tx, BODY + 28), b.label, max_w=x + w - tx - 8)
        c.text((tx, BODY + 62), b.value, 27, True, max_w=x + w - tx - 8)
    return BODY + 92 + GAP


def _row(c: Canvas, r: Row, game: str, accent: str, x: float, y: float, w: float, h: float, right_w: float) -> None:
    """right_w: the room kept for `right`, the same in every row so that the bars line up."""
    cy, box = y + h / 2, (x, y, x + w, y + h)
    c.panel(box, r.tint or tint_of(r.art or r.icon) or accent, 0.46, 1.2)
    art_w = ROW_ART_W.get(game, 126)
    if c.art(r.art, box, x, art_w, **ROW_ART.get(game, {})):
        tx = x + art_w + 8
    elif c.icon(r.icon, x + 14 + (h - 14) / 2, cy, min(76, h - 14)):
        tx = x + h + 14
    else:
        tx = x + 20
    end, narrow = x + w - 18, w < 600
    color = rate_color(r.record[0] / max(1, sum(r.record))) if r.record else INK
    if r.right:
        c.text((end, cy), r.right, 26 if narrow else 29, True, color, "rm", right_w)
    if right_w:
        end -= right_w + 18
    if r.frac is not None and not narrow:
        end -= 170
        if r.record:
            c.split_bar(end, cy - 6, 170, *r.record)
        else:
            c.bar(end, cy - 5, 170, max(0.0, min(1.0, r.frac)), bright(accent) or accent)
        end -= 18
    if r.sub:
        off = min(14.5, h * 0.235)                                                   # the two lines move together in a low row
        c.text((tx, cy - off), r.name, 23 if h < 64 else 24 if narrow else 26, True, max_w=end - tx)
        c.muted((tx, cy + off), r.sub, 21 if narrow else 22, max_w=end - tx)
    else:
        c.text((tx, cy), r.name, 24 if narrow else 26, True, max_w=end - tx)


def _right_width(c: Canvas, rows: list[Row], size: float) -> float:
    return min(170, max(c.width(r.right, size, True) for r in rows))


def render_card(game: str, title: str, subtitle: str = "", headline: str = "", header_icon: bytes | None = None,
                stats: list[tuple[str, str]] | None = None, rows: list[Row] | None = None, footer: str = "",
                rows_title: str = "", max_rows: int = MAX_ROWS, art: bytes | None = None, wide: bytes | None = None, photo: bool = False,
                record: tuple[int, int] | None = None, record_title: str = "", badges: list[Badge] | None = None) -> bytes:
    """title / subtitle / headline: the header (headline = the coloured line with the rank). stats: (label, value). rows: the list.
    art: a picture of what this player plays most, for the header; wide: their player card, used instead of it. photo: header_icon is
    a round profile picture, not an emblem. record: (wins, losses) for the ring, record_title: what they
    are of. badges: boxes above the list (then the header shows
    the subtitle in place of the headline, which the badges already say).
    With a record, or few numbers and a short list, the numbers stand in a column beside the list; else above it."""
    stats, rows, badges = (stats or [])[:MAX_STATS], (rows or [])[:max_rows], (badges or [])[:4]
    _facts.last = getattr(_facts, "last", []) + [f"{title} / {subtitle} / {headline}".strip(" /"), *(f"{k}: {v}" for k, v in stats),
                   *([f"승률: {pct(record[0] / sum(record))} ({record[0]}승 {record[1]}패)"] if record and sum(record) else []),
                   *(" ".join(str(x) for x in (getattr(r, "name", ""), getattr(r, "right", ""), getattr(r, "sub", "")) if x) for r in rows[:5])]
    accent, game_title = ACCENTS.get(game, ACCENT), GAME_TITLES.get(game, game)
    beside = bool(record or 0 < len(stats) <= 4) and 0 < len(rows) <= 6
    c = Canvas(WIDTH if rows or len(stats) > 4 else 900)
    line, detail = (subtitle, game_title) if badges else (headline, " · ".join(p for p in (game_title, subtitle) if p))
    c.header(title, "", line, detail, header_icon, photo, art, HEADER_ART_W.get(game, 340), wide, accent, None if header_icon and game in EMBLEM_GAMES else bright(accent),
             **HEADER_ART.get(game, {}))
    bottom = BOTTOM if footer else BOTTOM + 20
    if beside:
        if record:
            _record_column(c, record_title or subtitle, record, stats, bottom)
        else:
            _stat_column(c, stats, accent, bottom)
        y = _badges(c, badges, accent) if badges else BODY
        if rows_title:
            c.muted((RX + 6, y + 13), rows_title)
            y += 30
        pitch, right_w = (bottom + GAP - y) / max(4, len(rows)), _right_width(c, rows, 29)
        for i, r in enumerate(rows):
            _row(c, r, game, accent, RX, y + i * pitch, WIDTH - X - RX, pitch - GAP, right_w)
        return c.png(c.footer(footer, bottom))
    y = BODY
    if stats:
        y = _stat_grid(c, stats, 74 if len(rows) > 10 else 88)
    if rows:
        if rows_title and len(rows) <= 10:                                           # a long list needs the height more than a title
            c.muted((X + 6, y + 13), rows_title)
            y += 30
        cols = 2 if len(rows) > 4 else 1
        lines = (len(rows) + cols - 1) // cols
        pitch, w = min(114.0, (bottom + GAP - y) / lines), (c.w - 2 * X - GAP * (cols - 1)) / cols
        right_w = _right_width(c, rows, 26 if w < 600 else 29)
        for i, r in enumerate(rows):                                               # down the left column first, then the right one
            _row(c, r, game, accent, X + (i // lines) * (w + GAP), y + (i % lines) * pitch, w, pitch - GAP, right_w)
        y += lines * pitch
    return c.png(c.footer(footer, y - GAP))
