"""Light-theme drawing helpers shared by the game cards in cards.py (the Eternal Return cards have their own dark theme)."""
import io

from PIL import Image, ImageDraw

from bot.er.render import font  # noqa: F401  (re-exported for cards.py)

BG, PANEL, HEADER = "#f2f4f7", "#ffffff", "#2d3340"
INK, MUTED, LINE = "#1b1f27", "#8a93a2", "#e3e6eb"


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
