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

BG, PANEL, HOLE, VACANT = "#0b0c10", "#14161c", "#2a2d38", "#0f1015"
INK, SUB, MUTED = "#f4f5f9", "#d5d9e4", "#a3a9bb"
ACCENT, GOLD = "#6c8cff", "#fbbf24"
WIN, WIN_TEXT = "#34d399", "#6ee7b7"
DEFEAT, DEFEAT_TEXT = "#5b9bff", "#93bdff"   # a lost game is blue (not red) so a row of losses doesn't read as an error
DOWN = "#fb7185"                              # numbers that went down (points lost)

S = 2                                         # supersampling factor
WIDTH, HEIGHT = 1120, 712
SCREEN = (550, 350)                           # the box Discord fits a picture into
MIN_TEXT = 21                                 # about 10 px on screen on a full-width page
X, GAP = 16, 8                                # outer margin, space between panels
BODY, BOTTOM = 146, 676                       # where the content starts and ends on a full page (the source line sits below)
SIDE, RX = 306, 16 + 306 + 8                  # width of the left column, x of the list beside it
RADIUS = 14


class RenderError(Exception):
    pass


@functools.lru_cache(maxsize=48)
def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    for path in (_BOLD if bold else _REGULAR):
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
    return "-" if x is None else f"{x * 100:.0f}%"


def rate_color(x: float | None) -> str:
    return WIN_TEXT if x is not None and x >= 0.5 else INK


class Canvas:
    """Draws in logical pixels; the backing image is S times larger and scaled down at the end (smooth edges)."""

    def __init__(self, w: int = WIDTH, h: int = HEIGHT, bg: str = BG):
        self.w, self.h = w, h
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
            fade: tuple[float, float] = (0.0, 0.5), below: float = 0.0, r: float = RADIUS, circle: bool = False, trimmed: bool = False) -> bool:
        """Lay a picture into the panel `clip`, between x and x + w, its sides (and with `below` its foot) fading into the panel.
        size: how wide the whole picture would be; focus: the point of it (0..1) that goes in the middle. False if there is no picture."""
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

    def tile(self, data: bytes | None, cx: float, cy: float, size: float, fill: str = HOLE) -> None:
        """An item in its slot."""
        h = size / 2
        self.rect((cx - h, cy - h, cx + h, cy + h), fill, 7)
        self.icon(data, cx, cy, size - 5)

    # --- text ---------------------------------------------------------------------------------------------------
    def width(self, s: str, size: float, bold: bool = False) -> float:
        return font(round(size * S), bold).getlength(s) / S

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
        self.d.text((xy[0] * S, xy[1] * S), s, font=font(round(size * S), bold), fill=fill, anchor=anchor)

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

    def split_bar(self, x: float, y: float, w: float, wins: int, losses: int, h: float = 12) -> None:
        """Wins and losses as one bar, cut where they meet."""
        parts = [(n, color) for n, color in ((wins, WIN), (losses, DEFEAT)) if n > 0]
        total, room, left = sum(n for n, _ in parts), w - 2 * (len(parts) - 1), x
        for n, color in parts:
            size = max(4, room * n / total)
            self.rect((left, y, left + size, y + h), color, 4)
            left += size + 2

    def ring(self, cx: float, cy: float, rad: float, wins: int, losses: int, thick: float = 16, size: float = 28) -> None:
        """The win rate as a ring, the number in the middle."""
        box = tuple(v * S for v in (cx - rad, cy - rad, cx + rad, cy + rad))
        total = wins + losses
        self.d.ellipse(box, fill=HOLE)
        if total:
            cut = -90 + 360 * wins / total
            if losses:
                self.d.pieslice(box, cut, 270, fill=DEFEAT)
            if wins:
                self.d.pieslice(box, -90, cut, fill=WIN)
        self.circle(cx, cy, rad - thick, mix(PANEL, WIN if wins >= losses else DEFEAT, 0.12) if total else PANEL)
        self.text((cx, cy), pct(wins / total if total else None), size, True, INK, "mm")

    # --- the parts every page is made of ---------------------------------------------------------------------------
    def header(self, name: str, corner: str = "", line: str = "", detail: str = "", emblem: bytes | None = None, circle: bool = False,
               art: bytes | None = None, art_w: float = 340, card: bytes | None = None, accent: str = ACCENT, line_color: str | None = None,
               tint: str | None = None, **crop) -> None:
        """The page's top panel: emblem, name (with `corner` beside it), the tier line and the small line, and at the right end a picture.
        card: a wide player card instead of `art`. circle: the emblem is a photo, not a badge."""
        w, right, cy = self.w - 2 * X, self.w - X, X + 60
        box = (X, X, right, X + 120)
        picture = card or art
        self.panel(box, tint or tint_of(picture) or accent, 0.5, 0.95, from_right=True, edge=accent)
        if card:
            art_w = min(600, w - 330)
            shown = self.art(card, box, right - art_w, art_w, size=600, focus=(1 - art_w / 1200, 0.5), fade=(0.55, 0))
        else:
            shown = self.art(art, box, right - art_w, art_w, **{"size": 300, "focus": (0.5, 0.36), "fade": (0.5, 0), **crop})
        tx = X + 128
        if circle and emblem:
            self.circle(X + 68, cy, 48, accent)
            self.face(emblem, X + 68, cy, 90)
        elif not self.icon(emblem, X + 68, cy, 104):
            tx = X + 30
        room = right - tx - (art_w * (0.62 if card else 0.72) if shown else 20)
        corner_w = self.width(corner, 24) + 14 if corner else 0
        low = 0 if line and detail else (13 if line or detail else 31)       # fewer lines sit closer to the middle
        shown_w = self.text((tx, cy - 31 + low), name, 40, True, INK, "lm", room - corner_w)
        if corner:
            self.muted((tx + shown_w + 14, cy - 27 + low), corner, 24)
        if line:
            self.text((tx, cy + 10 + low), line, 28, True, line_color or (not circle and bright(tint_of(emblem))) or accent, "lm", room)
        if detail:
            self.muted((tx, cy + (43 if line else 10 + low)), detail, max_w=room)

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
