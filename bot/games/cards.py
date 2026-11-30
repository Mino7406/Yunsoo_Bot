"""One stat-card look for every game, drawn like the Eternal Return cards (dark header with a round emblem, a white stat grid,
white list rows with round portraits and bars). The game's own pictures (champion / hero / weapon icons, tier emblems, the
MapleStory avatar) are downloaded when a source gives them; a missing picture is a plain circle, never an error."""
import io
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from PIL import Image, ImageDraw

from bot.games.common import Cache, http_bytes
from bot.games.cardkit import BG, HEADER, INK, LINE, MUTED, PANEL, _icon, _paste, _png, font

WIDTH, PAD = 760, 24
ACCENTS = {"warframe": "#7c6cf0", "lol": "#3b82f6", "overwatch": "#f2a900", "maple": "#f26b4f", "valorant": "#ff4655", "steam": "#1b9bd8"}
GAME_TITLES = {"warframe": "워프레임", "lol": "리그 오브 레전드", "overwatch": "오버워치 2", "maple": "메이플스토리", "valorant": "발로란트", "steam": "스팀"}
MAX_STATS, MAX_ROWS = 8, 6
_icons = Cache()


@dataclass
class Row:
    name: str
    sub: str = ""                  # muted line under the name ("31승 32패 · 49%")
    frac: float | None = None      # bar 0..1 (None = no bar)
    right: str = ""                # bold text at the right end of the bar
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


def _trim(data: bytes | None) -> bytes | None:
    """An emblem with a wide transparent margin, cut to its picture (so the round header badge is not mostly empty)."""
    if not data:
        return data
    try:
        img = Image.open(io.BytesIO(data)).convert("RGBA")
        box = img.getchannel("A").getbbox()
        if not box or box == (0, 0, *img.size):
            return data
        side = max(box[2] - box[0], box[3] - box[1])
        cx, cy = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
        crop = img.crop((cx - side // 2, cy - side // 2, cx - side // 2 + side, cy - side // 2 + side))
        out = io.BytesIO()
        crop.save(out, "PNG")
        return out.getvalue()
    except Exception:
        return data


def _fit(d: ImageDraw.ImageDraw, text: str, fnt, max_w: int) -> str:
    """The text cut with an ellipsis so it fits the width (a long nickname must not run off the card)."""
    if d.textlength(text, font=fnt) <= max_w:
        return text
    while text and d.textlength(text + "…", font=fnt) > max_w:
        text = text[:-1]
    return text + "…"


_facts = threading.local()


def take_facts() -> list[str]:
    """What the card drawn last in this thread said (header line and stat grid), for a spoken verdict on it. Read once."""
    out, _facts.last = getattr(_facts, "last", []), []
    return out


def render_card(game: str, title: str, subtitle: str = "", headline: str = "", header_icon: bytes | None = None,
                stats: list[tuple[str, str]] | None = None, rows: list[Row] | None = None, footer: str = "",
                rows_title: str = "", max_rows: int = MAX_ROWS) -> bytes:
    """title/subtitle/headline: the dark header (headline = the white line with the rank). stats: (label, value) in a grid of four
    columns. rows: the list below with round pictures."""
    stats, rows = (stats or [])[:MAX_STATS], (rows or [])[:max_rows]
    _facts.last = getattr(_facts, "last", []) + [f"{title} / {subtitle} / {headline}".strip(" /"), *(f"{k}: {v}" for k, v in stats),
                   *(" ".join(str(x) for x in (getattr(r, "name", ""), getattr(r, "right", ""), getattr(r, "sub", "")) if x) for r in rows[:5])]
    accent = ACCENTS.get(game, "#3b82f6")
    head = 110 if (headline or header_icon) else 78
    stat_rows = (len(stats) + 3) // 4
    stat_h = stat_rows * 70 + 20 if stats else 0
    row_h = 64
    height = head + stat_h + 14 + ((34 if rows_title else 0) + len(rows) * row_h + 8 if rows else 0) + (34 if footer else 0) + 14
    img = Image.new("RGB", (WIDTH, height), BG)
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, WIDTH, head), fill=HEADER)
    d.rectangle((0, 0, 8, head), fill=accent)
    text_w = WIDTH - 2 * PAD - (90 if header_icon else 0)
    d.text((PAD, 14), _fit(d, title, font(24, True), text_w), font=font(24, True), fill="white")
    sub = f"{GAME_TITLES.get(game, game)} · {subtitle}" if subtitle else GAME_TITLES.get(game, game)
    d.text((PAD, 48), _fit(d, sub, font(14), text_w), font=font(14), fill="#aab2c0")
    if headline:
        d.text((PAD, 72), _fit(d, headline, font(16, True), text_w), font=font(16, True), fill="white")
    if header_icon is not None:
        _paste(img, _icon(_trim(header_icon), 76, True), (WIDTH - 110, (head - 76) // 2), 76, circle=True)
    y = head
    if stats:
        d.rectangle((0, y, WIDTH, y + stat_h), fill=PANEL)
        col_w = (WIDTH - 2 * PAD) // 4
        for i, (label, value) in enumerate(stats):
            x, ry = PAD + (i % 4) * col_w, y + 14 + (i // 4) * 70
            size = next((z for z in (24, 20, 17, 14) if d.textlength(value, font=font(z, True)) <= col_w - 12), 14)
            d.text((x, ry + (24 - size) // 2), _fit(d, value, font(size, True), col_w - 12), font=font(size, True), fill=INK)
            d.text((x, ry + 34), _fit(d, label, font(13), col_w - 12), font=font(13), fill=MUTED)
        y += stat_h
    y += 14
    if rows:
        if rows_title:
            d.text((PAD, y + 2), rows_title, font=font(16, True), fill=INK)
            y += 34
        for r in rows:
            d.rectangle((0, y, WIDTH, y + row_h - 4), fill=PANEL)
            _paste(img, _icon(r.icon, 46, True), (20, y + 7), 46, circle=True)
            right_w = 150 if r.frac is not None else 0
            name_w = WIDTH - 80 - PAD - (right_w + 150 if r.frac is not None else 0)
            d.text((80, y + 9), _fit(d, r.name, font(17, True), max(120, name_w)), font=font(17, True), fill=INK)
            if r.sub:
                d.text((80, y + 34), _fit(d, r.sub, font(13), max(120, name_w)), font=font(13), fill=MUTED)
            if r.frac is not None:
                bar_x, bar_w = WIDTH - PAD - 280, 150
                d.rounded_rectangle((bar_x, y + 34, bar_x + bar_w, y + 44), 5, fill=LINE)
                f = max(0.0, min(1.0, r.frac))
                if f > 0:
                    d.rounded_rectangle((bar_x, y + 34, bar_x + max(6, int(bar_w * f)), y + 44), 5, fill=accent)
                if r.right:
                    d.text((bar_x, y + 10), r.right, font=font(15, True), fill=INK)
            y += row_h
        y += 8
    if footer:
        d.text((PAD, y + 4), _fit(d, footer, font(13), WIDTH - 2 * PAD), font=font(13), fill=MUTED)
    return _png(img)
