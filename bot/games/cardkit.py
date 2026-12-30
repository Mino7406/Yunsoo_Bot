"""The look every stat card shares (Eternal Return in bot/er/render.py, the other games in cards.py): a wide dark page with a
header that a picture fades into, tinted panels, a win-rate ring and list rows that carry the character's own picture.

Sizes: Discord fits a picture into 550 x 350 on screen, so a page is 1120 wide and at most 712 high (the same shape: nothing
is wasted), and no text is smaller than MIN_TEXT there. A card with little on it uses a narrower page, which Discord shows larger."""
import functools
import io
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

_FONT_DIR = Path(__file__).resolve().parents[2] / "assets" / "fonts"
_REGULAR = [_FONT_DIR / "Pretendard-Regular.otf", _FONT_DIR / "NanumGothic.ttf", Path("/usr/share/fonts/truetype/nanum/NanumGothic.ttf"),
            Path("C:/Windows/Fonts/malgun.ttf"), Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")]
_BOLD = [_FONT_DIR / "Pretendard-Bold.otf", _FONT_DIR / "NanumGothicBold.ttf", Path("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf"),
         Path("C:/Windows/Fonts/malgunbd.ttf"), Path("/System/Library/Fonts/AppleSDGothicNeo.ttc")]

_FAMILIES = {"maple": ([_FONT_DIR / "Maplestory-Light.ttf"], [_FONT_DIR / "Maplestory-Bold.ttf"])}   # a game's own typeface, before the usual one

BG, PANEL, HOLE, VACANT = "#0b0c10", "#14161c", "#2a2d38", "#0f1015"
INK, SUB, MUTED = "#f4f5f9", "#d5d9e4", "#a3a9bb"
ACCENT, GOLD = "#6c8cff", "#fbbf24"
WIN, WIN_TEXT = "#34d399", "#6ee7b7"
DEFEAT, DEFEAT_TEXT = "#5b9bff", "#93bdff"   # a lost game is blue (not red) so a row of losses doesn't read as an error
DOWN = "#fb7185"                              # numbers that went down (points lost)
EVEN = "#7c8596"                              # a game nobody won

S = 2                                         # supersampling factor
WIDTH, HEIGHT = 1120, 712
SCREEN = (550, 350)                           # the box Discord fits a picture into
MIN_TEXT = 21                                 # about 10 px on screen on a full-width page
X, GAP = 16, 8                                # outer margin, space between panels
BODY, BOTTOM = 146, 676                       # where the content starts and ends on a full page (the source line sits below)
SIDE, RX = 306, 16 + 306 + 8                  # width of the left column, x of the list beside it
BADGE = 56                                    # the small picture after a header's name, no taller than the two lines beside it
RADIUS = 14


class RenderError(Exception):
    pass


@functools.lru_cache(maxsize=48)
def font(size: int, bold: bool = False, family: str = "") -> ImageFont.FreeTypeFont:
    for path in [*(_FAMILIES[family][bold] if family else []), *(_BOLD if bold else _REGULAR)]:
        if path.exists():
            return ImageFont.truetype(str(path), size)
    raise RenderError("no Korean font found (install fonts-nanum)")


def rgb(color: str) -> tuple[int, int, int]:
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def mix(a: str, b: str, t: float) -> str:
    """Blend colour a toward b by t (0..1)."""
    return "#%02x%02x%02x" % tuple(round(x + (y - x) * t) for x, y in zip(rgb(a), rgb(b)))


def _smooth(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def open_image(data: bytes | None) -> Image.Image | None:
    if not data:
        return None
    try:
        return Image.open(io.BytesIO(data)).convert("RGBA")
    except Exception:
        return None


def trim(img: Image.Image) -> Image.Image:
    """The picture without its transparent margin."""
    box = img.getchannel("A").getbbox()
    return img.crop(box) if box else img


def tint_of(data: bytes | None) -> str | None:
    """The colour a picture is about (its vivid parts weigh most), at a brightness that mixes well into a dark panel; None if unreadable."""
    img = open_image(data)
    if img is None:
        return None
    raw = img.resize((40, 40), Image.BILINEAR).tobytes()
    total, weight = [0.0, 0.0, 0.0], 0.0
    for i in range(0, len(raw), 4):
        r, g, b, a = raw[i:i + 4]
        w = a / 255 * (((max(r, g, b) - min(r, g, b)) / 255) ** 2 + 0.002)
        total = [total[0] + r * w, total[1] + g * w, total[2] + b * w]
        weight += w
    if not weight:
        return None
    mean = [v / weight for v in total]
    top, grey = max(mean) or 1, sum(mean) / 3
    return "#%02x%02x%02x" % tuple(round(max(0, min(255, (grey + (v - grey) * 1.5) * 190 / top))) for v in mean)


def bright(color: str | None) -> str | None:
    """A tint light enough to be read as text."""
    if not color:
        return None
    return mix("#%02x%02x%02x" % tuple(min(255, round(v * 1.3)) for v in rgb(color)), "#ffffff", 0.25)


def pct(x: float | None) -> str:
    return "-" if x is None else f"{int(x * 100 + 0.5)}%"


def rate_color(x: float | None) -> str:
    return WIN_TEXT if x is not None and x >= 0.5 else INK


def ago(seconds: float) -> str:
    """How long ago something was: "5분 전", "3시간 전", "2일 전"."""
    if seconds < 60:
        return "방금"
    if seconds < 3600:
        return f"{int(seconds // 60)}분 전"
    if seconds < 86400:
        return f"{int(seconds // 3600)}시간 전"
    return f"{int(seconds // 86400)}일 전" if seconds < 86400 * 60 else f"{int(seconds // (86400 * 30))}달 전"


def result_color(result: str) -> tuple[str, str]:
    """(panel colour, text colour) of a game that ended "win", "loss" or otherwise (a draw, or a mode without teams)."""
    return {"win": (WIN, WIN_TEXT), "loss": (DEFEAT, DEFEAT_TEXT)}.get(result, (EVEN, MUTED))


def head_of(data: bytes | None) -> tuple[float, float]:
    """Where the head is in a full-length picture of someone standing (0..1), for art()'s focus."""
    img = open_image(data)
    if img is None:
        return 0.5, 0.2
    alpha = img.getchannel("A").resize((64, max(1, round(64 * img.height / img.width)))).point(lambda a: 255 if a > 128 else 0)
    box = alpha.getbbox()
    if not box:
        return 0.5, 0.2
    neck = alpha.crop((0, box[1], 64, min(alpha.height, box[1] + max(1, round(alpha.height * 0.12))))).getbbox() or box
    return (neck[0] + neck[2]) / 128, box[1] / alpha.height + 0.13


class Canvas:
    """Draws in logical pixels; the backing image is S times larger and scaled down at the end (smooth edges)."""

    def __init__(self, w: int = WIDTH, h: int = HEIGHT, bg: str = BG, family: str = ""):
        self.w, self.h, self.family = w, h, family
        self.img = Image.new("RGB", (w * S, h * S), bg)
        self.d = ImageDraw.Draw(self.img)

    # --- shapes -------------------------------------------------------------------------------------------------
    def rect(self, box, fill: str, r: float = 0) -> None:
        x0, y0, x1, y1 = (v * S for v in box)
        if x1 - x0 >= 1 and y1 - y0 >= 1:
            self.d.rounded_rectangle((x0, y0, x1 - 1, y1 - 1), min(r * S, (x1 - x0) / 2, (y1 - y0) / 2), fill=fill)

    def circle(self, cx: float, cy: float, rad: float, fill: str) -> None:
        self.d.ellipse(((cx - rad) * S, (cy - rad) * S, (cx + rad) * S, (cy + rad) * S), fill=fill)

    def line(self, pts: list[tuple[float, float]], fill: str, width: int = 3) -> None:
        self.d.line([(x * S, y * S) for x, y in pts], fill=fill, width=width * S, joint="curve")

    def under(self, pts: list[tuple[float, float]], foot: float, color: str, top: float, alpha: float = 0.45) -> None:
        """Fill the area between a line and `foot`, fading out towards the foot."""
        x0, y0, x1, y1 = (round(v * S) for v in (pts[0][0], top, pts[-1][0], foot))
        shape = Image.new("L", (x1 - x0, y1 - y0), 0)
        ImageDraw.Draw(shape).polygon([(x * S - x0, y * S - y0) for x, y in [(pts[0][0], foot), *pts, (pts[-1][0], foot)]], fill=255)
        veil = bytes(round(255 * alpha * (1 - j / (y1 - y0))) for j in range(y1 - y0))
        self.img.paste(color, (x0, y0, x1, y1), ImageChops.multiply(shape, Image.frombytes("L", (1, y1 - y0), veil).resize(shape.size, Image.NEAREST)))

    @staticmethod
    def _mask(w: int, h: int, r: float, circle: bool = False) -> Image.Image:
        m = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(m)
        d.ellipse((0, 0, w - 1, h - 1), fill=255) if circle else d.rounded_rectangle((0, 0, w - 1, h - 1), r * S, fill=255)
        return m

    def panel(self, box, tint: str | None = None, strength: float = 0.4, reach: float = 1.0, from_right: bool = False,
              edge: str | None = None, base: str = PANEL, r: float = RADIUS) -> None:
        """A rounded panel. `tint` spreads in from one side and fades out over `reach` of the width; `edge` is a strip on the left."""
        if not tint and not edge:
            return self.rect(box, base, r)
        x0, y0, x1, y1 = (round(v * S) for v in box)
        w, h = x1 - x0, y1 - y0
        flat, strong = rgb(base), rgb(mix(base, tint, strength)) if tint else rgb(base)
        row = bytearray()
        for i in range(w):
            if edge and i < 6 * S:
                row += bytes(rgb(edge))
                continue
            t = i / w
            k = _smooth((1 - t if from_right else t) / reach)
            row += bytes(round(a + (b - a) * k) for a, b in zip(strong, flat))
        self.img.paste(Image.frombytes("RGB", (w, 1), bytes(row)).resize((w, h), Image.NEAREST), (x0, y0), self._mask(w, h, r))

    # --- pictures -----------------------------------------------------------------------------------------------
    def art(self, data: bytes | None, clip, x: float, w: float, size: float | None = None, focus: tuple[float, float] = (0.5, 0.4),
            fade: tuple[float, float] = (0.0, 0.5), below: float = 0.0, r: float = RADIUS, circle: bool = False, trimmed: bool = False,
            strength: float = 1.0) -> bool:
        """Lay a picture into the panel `clip`, between x and x + w, its sides (and with `below` its foot) fading into the panel.
        size: how wide the whole picture would be; focus: the point of it (0..1) that goes in the middle; strength: how solid it is.
        False if there is no picture."""
        src = open_image(data)
        if src is None:
            return False
        if trimmed:
            src = trim(src)
        cx0, cy0, cx1, cy1 = (round(v * S) for v in clip)
        px, pw, ph = round(x * S), round(w * S), cy1 - cy0
        k = (size or w) * S / src.width                                     # canvas pixels per picture pixel
        sw, sh = src.width * k, src.height * k
        left = pw / 2 - focus[0] * sw
        top = (ph - sh) / 2 if sh < ph else min(0.0, max(ph - sh, ph / 2 - focus[1] * sh))   # never show past the top or bottom of the picture
        dx0, dy0, dx1, dy1 = max(0, round(left)), max(0, round(top)), min(pw, round(left + sw)), min(ph, round(top + sh))
        if dx1 <= dx0 or dy1 <= dy0:
            return False
        box = tuple(max(0.0, min(lim, v / k)) for v, lim in ((dx0 - left, src.width), (dy0 - top, src.height), (dx1 - left, src.width), (dy1 - top, src.height)))
        part = src.convert("RGBa").resize((dx1 - dx0, dy1 - dy0), Image.LANCZOS, box=box).convert("RGBA")
        layer = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        layer.paste(part, (dx0, dy0))
        alpha = layer.getchannel("A")
        if fade[0] or fade[1]:
            veil = bytes(round(255 * (_smooth(i / pw / fade[0]) if fade[0] else 1) * (_smooth((1 - i / pw) / fade[1]) if fade[1] else 1)) for i in range(pw))
            alpha = ImageChops.multiply(alpha, Image.frombytes("L", (pw, 1), veil).resize((pw, ph), Image.NEAREST))
        if below:
            veil = bytes(round(255 * _smooth((1 - j / ph) / below)) for j in range(ph))
            alpha = ImageChops.multiply(alpha, Image.frombytes("L", (1, ph), veil).resize((pw, ph), Image.NEAREST))
        if strength < 1:
            alpha = alpha.point(lambda a: round(a * strength))
        shape = Image.new("L", (pw, ph), 0)
        shape.paste(self._mask(cx1 - cx0, ph, r, circle), (cx0 - px, 0))
        self.img.paste(layer.convert("RGB"), (px, cy0), ImageChops.multiply(alpha, shape))
        return True

    def face(self, data: bytes | None, cx: float, cy: float, across: float, hole: str = HOLE, **crop) -> None:
        """A round portrait `across` wide (a plain circle when the picture is missing). crop: art()'s size and focus."""
        h = across / 2
        self.circle(cx, cy, h, hole)
        self.art(data, (cx - h, cy - h, cx + h, cy + h), cx - h, across, **{"focus": (0.5, 0.0), "fade": (0, 0), "circle": True, **crop})

    def icon(self, data: bytes | None, cx: float, cy: float, size: float) -> bool:
        """A picture without its transparent margin, fitted into a square and centred. Never stretched."""
        img = open_image(data)
        if img is None:
            return False
        img = trim(img)
        k = size * S / max(img.size)
        w, h = max(1, round(img.width * k)), max(1, round(img.height * k))
        img = img.convert("RGBa").resize((w, h), Image.LANCZOS).convert("RGBA")
        self.img.paste(img, (round(cx * S - w / 2), round(cy * S - h / 2)), img)
        return True

    def tile(self, data: bytes | None, cx: float, cy: float, size: float, fill: str = HOLE, inner: float | None = None, circle: bool = False) -> None:
        """An item in its slot. circle: a round slot, the picture cut to it."""
        h, inner = size / 2, inner or size - 5
        if circle:
            self.circle(cx, cy, h, fill)
            if inner >= size - 5:
                self.art(data, (cx - h, cy - h, cx + h, cy + h), cx - h, size, fade=(0, 0), focus=(0.5, 0.5), circle=True)
                return
        else:
            self.rect((cx - h, cy - h, cx + h, cy + h), fill, 7)
        self.icon(data, cx, cy, inner)

    # --- text ---------------------------------------------------------------------------------------------------
    def width(self, s: str, size: float, bold: bool = False) -> float:
        return font(round(size * S), bold, self.family).getlength(s) / S

    def fit(self, s: str, size: float, bold: bool, max_w: float) -> str:
        if self.width(s, size, bold) <= max_w:
            return s
        while s and self.width(s + "…", size, bold) > max_w:
            s = s[:-1]
        return s.rstrip() + "…"

    def text(self, xy, s, size: float = 22, bold: bool = False, fill: str = INK, anchor: str = "lm", max_w: float | None = None) -> float:
        """One line; anchor is Pillow's (l/m/r + m). Too wide for max_w: first a little smaller, then cut with an ellipsis. Returns its width."""
        s = str(s)
        if max_w is not None:
            floor = max(MIN_TEXT, size * 0.78)
            while size > floor and self.width(s, size, bold) > max_w:
                size -= 1
            s = self.fit(s, size, bold, max_w)
        self._write(xy, s, size, bold, fill, anchor)
        return self.width(s, size, bold)

    def _write(self, xy, s: str, size: float, bold: bool, fill: str, anchor: str) -> None:
        self.d.text((xy[0] * S, xy[1] * S), s, font=font(round(size * S), bold, self.family), fill=fill, anchor=anchor)

    def muted(self, xy, s, size: float = 22, anchor: str = "lm", max_w: float | None = None) -> float:
        return self.text(xy, s, size, False, MUTED, anchor, max_w)

    def stack(self, cx: float, cy: float, value, label, size: float = 30, color: str = INK, max_w: float | None = None) -> None:
        """A big value over its name, both centred on cx, the pair centred on cy."""
        self.text((cx, cy - 15), value, size, True, color, "mm", max_w)
        self.muted((cx, cy + 6 + size * 0.45), label, 22, "mm", max_w)

    # --- marks --------------------------------------------------------------------------------------------------
    def bar(self, x: float, y: float, w: float, frac: float, color: str = ACCENT, h: float = 10) -> None:
        self.rect((x, y, x + w, y + h), HOLE, h / 2)
        if frac > 0:
            self.rect((x, y, x + max(h, w * min(1.0, frac)), y + h), color, h / 2)

    def split_bar(self, x: float, y: float, w: float, wins: int, losses: int, h: float = 12, draws: int = 0) -> None:
        """Wins, draws and losses as one bar, cut where they meet."""
        parts = [(n, color) for n, color in ((wins, WIN), (draws, EVEN), (losses, DEFEAT)) if n > 0]
        total, room, left = sum(n for n, _ in parts), w - 2 * (len(parts) - 1), x
        sizes = [max(4, room * n / total) for n, _ in parts]
        for (_, color), size in zip(parts, sizes):
            size *= room / sum(sizes)                                  # a sliver is widened to be seen: the others give way
            self.rect((left, y, left + size, y + h), color, 4)
            left += size + 2

    def ring(self, cx: float, cy: float, rad: float, wins: int, losses: int, thick: float = 16, size: float = 28, games: int = 0) -> None:
        """The win rate as a ring, the number in the middle. games: with draws (or games without a winner), whose part stays empty."""
        box = tuple(v * S for v in (cx - rad, cy - rad, cx + rad, cy + rad))
        decided, total = wins + losses, max(games, wins + losses)
        self.d.ellipse(box, fill=HOLE)
        if decided:
            turn = -90 + 360 * wins / total
            if losses:
                self.d.pieslice(box, turn, -90 + 360 * decided / total, fill=DEFEAT)
            if wins:
                self.d.pieslice(box, -90, turn, fill=WIN)
        self.circle(cx, cy, rad - thick, mix(PANEL, WIN if wins >= losses else DEFEAT, 0.12) if decided else PANEL)
        self.text((cx, cy), pct(wins / decided if decided else None), size, True, INK, "mm")

    # --- the parts every page is made of ---------------------------------------------------------------------------
    def header(self, name: str, corner: str = "", line: str = "", detail: str = "", emblem: bytes | None = None, circle: bool = False,
               art: bytes | None = None, art_w: float = 340, card: bytes | None = None, accent: str = ACCENT, line_color: str | None = None,
               tint: str | None = None, w: float | None = None, card_w: float = 600, badge: bytes | None = None, note: str = "", **crop) -> None:
        """The page's top panel: emblem, name (with `corner` beside it), the tier line and the small line, and at the right end a picture.
        card: a wide player card (card_w: how wide the whole of it is drawn) instead of `art`. circle: the emblem is a photo, not a
        badge. w: a panel that leaves room beside it. badge: a small picture after the name. note: a warning in the corner."""
        w = w or self.w - 2 * X
        right, cy = X + w, X + 60
        box = (X, X, right, X + 120)
        picture = card or art
        self.panel(box, tint or tint_of(picture) or accent, 0.5, 0.95, from_right=True, edge=accent)
        if card:
            art_w = min(card_w, w - 330)
            shown = self.art(card, box, right - art_w, art_w, size=card_w, focus=(1 - art_w / card_w / 2, 0.5), fade=(0.55, 0))
        else:
            shown = self.art(art, box, right - art_w, art_w, **{"size": 300, "focus": (0.5, 0.36), "fade": (0.5, 0), **crop})
        tx = X + 128
        if circle and emblem:
            self.circle(X + 66, cy, 49, accent)
            self.face(emblem, X + 66, cy, 92)
        elif not self.icon(emblem, X + 66, cy, 106):
            tx = X + 30
        room = right - tx - ((art_w * 0.68 if card else min(240, w * 0.25)) if shown else 20) - (BADGE + 12 if badge else 0)
        corner_w = self.width(corner, 24) + 14 if corner else 0
        low = 0 if line and detail else (13 if line or detail else 31)       # fewer lines sit closer to the middle
        used = self.text((tx, cy - 31 + low), name, 40, True, INK, "lm", room - corner_w)
        if corner:
            self.muted((tx + used + 14, cy - 27 + low), corner, 24)
        if line:
            self.text((tx, cy + 11 + low), line, 28, True, line_color or (not circle and bright(tint_of(emblem))) or accent, "lm", room)
        if detail:
            self.muted((tx, cy + (43 if line else 10 + low)), detail, max_w=room)
        if badge:
            self.icon(badge, tx + min(room, max(used + corner_w, self.width(detail, 22))) + 12 + BADGE / 2, cy, BADGE)
        if note:
            nw = self.width(note, 22, True) + 28
            self.rect((right - nw - 12, cy + 18, right - 12, cy + 52), "#05080e", 8)
            self.text((right - 12 - nw / 2, cy + 35), note, 22, True, GOLD, "mm")

    def record(self, title: str, wins: int, losses: int, big: str, small: str, results: list[str] | None = None, games: int = 0,
               main: str = "", note: str = "", accent: str = ACCENT) -> float:
        """Left column, first panel: the win-rate ring, the record and two more numbers, then the run of results (given newest first,
        drawn with the newest at the right end) or, for a game without them, a line of text. Returns where the next panel goes."""
        self.panel((X, BODY, X + SIDE, BODY + 186), WIN if wins >= losses else DEFEAT, 0.24 if wins + losses else 0)
        self.ring(X + 68, BODY + 76, 54, wins, losses, games=games)
        self.muted((X + 136, BODY + 28), title, max_w=160)
        self.text((X + 136, BODY + 62), main or f"{wins:,}승 {losses:,}패", 27, True, max_w=160)
        self.text((X + 136, BODY + 95), big, 24, True, accent, max_w=160)
        self.muted((X + 136, BODY + 125), small, max_w=160)
        if note:
            self.muted((X + SIDE / 2, BODY + 158), note, anchor="mm", max_w=SIDE - 28)
        run, cell = (results or [])[:20][::-1], (SIDE - 28) / 20
        for i, r in enumerate(run):
            x = X + 14 + (20 - len(run) + i) * cell
            self.rect((x, BODY + 152, x + cell - 3, BODY + 172), result_color(r)[0] if r in ("win", "loss") else HOLE, 3)
        return BODY + 186 + GAP

    def most(self, rows: list[tuple]) -> None:
        """Left column, second panel: the three characters played most, as (picture, name, games, small text, win rate, crop)."""
        y = BODY + 194
        self.panel((X, y, X + SIDE, y + 208))
        for i, (data, name, games, sub, rate, crop) in enumerate(rows[:3]):
            cy = y + 38 + i * 66
            self.face(data, X + 42, cy, 54, **crop)
            self.text((X + 80, cy - 14), name, 24, True, max_w=138)
            self.text((X + SIDE - 14, cy - 14), pct(rate), 26, True, rate_color(rate), "rm")
            self.muted((X + 80, cy + 16), f"{games}판 · {sub}", max_w=212)

    def facts(self, pairs: list[tuple[str, str]]) -> None:
        """Left column, third panel: three numbers side by side, as (name, value)."""
        y, w = BODY + 410, SIDE / len(pairs)
        self.panel((X, y, X + SIDE, y + 120))
        for i, (label, value) in enumerate(pairs):
            self.stack(X + w * (i + 0.5), y + 60, value, label, 30, max_w=w - 10)

    def games(self, items: list, count: int, each, top: float = BODY) -> None:
        """The list on the right: the height is shared by `count` rows whatever there is to show; each(item, y, height) draws one."""
        pitch = (BOTTOM + GAP - top) / count
        for i, item in enumerate(items[:count]):
            each(item, top + i * pitch, pitch - GAP)
        if len(items) < count:
            self.panel((RX, top + len(items) * pitch, self.w - X, BOTTOM), base=VACANT)

    def game_row(self, y: float, h: float, color: str, art: bytes | None = None, edge: bool = True, strength: float = 0.42, x: float = RX, **crop) -> bool:
        """The ground of a row: the colour of the result (or of the picture) spreads from the left, the character fades into it.
        False when there is no picture."""
        box = (x, y, self.w - X, y + h)
        self.panel(box, color, strength, 1.25, edge=color if edge else None)
        return self.art(art, box, x + (6 if edge else 0), 126, **{"size": 136, "fade": (0, 0.45), **crop})

    def footer(self, s: str, bottom: float = BOTTOM) -> int:
        """The source line under the content; returns the page height."""
        if not s:
            return round(bottom + X)
        self.muted((self.w / 2, bottom + 18), s, 21, "mm", self.w - 40)
        return round(bottom + 36)

    def empty(self, title: str, message: str) -> int:
        """The page for "nothing to show"; returns the page height."""
        self.panel((X, BODY, self.w - X, BODY + 180), ACCENT, 0.14)
        self.text((self.w / 2, BODY + 70), title, 34, True, INK, "mm", self.w - 80)
        self.muted((self.w / 2, BODY + 118), message, 24, "mm", self.w - 80)
        return BODY + 180 + X

    def png(self, height: int | None = None) -> bytes:
        img = self.img if height is None else self.img.crop((0, 0, self.w * S, height * S))
        out = io.BytesIO()
        img.resize((self.w, height or self.h), Image.LANCZOS).save(out, "PNG", compress_level=6)
        return out.getvalue()
