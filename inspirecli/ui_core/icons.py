"""Header-button icons, drawn at runtime with Pillow - shared by the
CustomTkinter window (gui_icons.ctk_icon) and the Qt window.

The icons are simple monochrome line drawings (no font or asset files to
ship): each painter draws on a 24 x 24 unit design grid, rendered 4x
supersampled and downsampled with LANCZOS for smooth edges.

``bottom_pad`` leaves transparent rows under the glyph. Tk centres an image
vertically against the whole text line (ascent + descent), so without it the
glyph's bottom would sit at the descender line, a few pixels below the text
baseline; the padding lifts it so the icon's bottom lines up with the text.
Qt centres on the text itself, so the Qt window passes bottom_pad=0.

Moved out of gui_icons.py (no behaviour change); imports no GUI toolkit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, List, Tuple

from PIL import Image, ImageDraw

ICON_SIZE = 18  # logical px (the toolkit applies DPI scaling on top)
BOTTOM_PAD = 5  # logical px of transparent space under the glyph (see module doc)
ICON_COLOR = "#FFFFFF"  # buttons are the blue theme colour in light and dark mode

_GRID = 24.0  # design grid units per glyph side
_SUPERSAMPLE = 4
_SOURCE_SCALE = 2  # source bitmap is 2x the logical size so 150-200% DPI stays crisp

Rgba = Tuple[int, int, int, int]
Painter = Callable[[ImageDraw.ImageDraw, Callable[[float], float], Rgba, int], None]


def _hex_to_rgba(color: str) -> Rgba:
    value = color.lstrip("#")
    if len(value) != 6:
        raise ValueError(f"Expected #RRGGBB colour, got {color!r}")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16), 255


def _paint_save(d: ImageDraw.ImageDraw, u: Callable[[float], float], c: Rgba, w: int) -> None:
    # Floppy disk: body with a clipped top-right corner, shutter, label.
    body = [(u(3), u(3)), (u(17), u(3)), (u(21), u(7)), (u(21), u(21)), (u(3), u(21))]
    d.line(body + [body[0]], fill=c, width=w, joint="curve")
    d.rectangle([u(7), u(3), u(15), u(8.5)], outline=c, width=w)
    d.rectangle([u(7), u(13), u(17), u(21)], outline=c, width=w)


def _paint_new(d: ImageDraw.ImageDraw, u: Callable[[float], float], c: Rgba, w: int) -> None:
    # New file: page with a folded corner and a "+".
    page = [(u(4), u(2)), (u(14), u(2)), (u(20), u(8)), (u(20), u(22)), (u(4), u(22))]
    d.line(page + [page[0]], fill=c, width=w, joint="curve")
    d.line([(u(14), u(2)), (u(14), u(8)), (u(20), u(8))], fill=c, width=w, joint="curve")
    d.line([(u(12), u(11)), (u(12), u(19))], fill=c, width=w)
    d.line([(u(8), u(15)), (u(16), u(15))], fill=c, width=w)


def _paint_folder(d: ImageDraw.ImageDraw, u: Callable[[float], float], c: Rgba, w: int) -> None:
    # Folder with a tab.
    outline = [(u(2), u(5)), (u(9), u(5)), (u(11), u(7.5)), (u(22), u(7.5)), (u(22), u(20)), (u(2), u(20))]
    d.line(outline + [outline[0]], fill=c, width=w, joint="curve")
    d.line([(u(2), u(10.5)), (u(22), u(10.5))], fill=c, width=w)


def _paint_book(d: ImageDraw.ImageDraw, u: Callable[[float], float], c: Rgba, w: int) -> None:
    # Open book: two pages meeting at the spine.
    left = [(u(12), u(6)), (u(9), u(4)), (u(2), u(4)), (u(2), u(19)), (u(9), u(19)), (u(12), u(21))]
    right = [(u(12), u(6)), (u(15), u(4)), (u(22), u(4)), (u(22), u(19)), (u(15), u(19)), (u(12), u(21))]
    d.line(left, fill=c, width=w, joint="curve")
    d.line(right, fill=c, width=w, joint="curve")
    d.line([(u(12), u(6)), (u(12), u(21))], fill=c, width=w)


def _paint_info(d: ImageDraw.ImageDraw, u: Callable[[float], float], c: Rgba, w: int) -> None:
    # Circle with a lower-case "i".
    d.ellipse([u(2), u(2), u(22), u(22)], outline=c, width=w)
    dot = 1.6
    d.ellipse([u(12 - dot), u(7.5 - dot), u(12 + dot), u(7.5 + dot)], fill=c)
    d.line([(u(12), u(11)), (u(12), u(17.5))], fill=c, width=w)


PAINTERS: Dict[str, Painter] = {
    "save": _paint_save,
    "new": _paint_new,
    "folder": _paint_folder,
    "book": _paint_book,
    "info": _paint_info,
}


def render_icon(name: str, size: int = ICON_SIZE, bottom_pad: int = BOTTOM_PAD, color: str = ICON_COLOR) -> Image.Image:
    """Renders icon `name` as an RGBA image of ``size x (size + bottom_pad)``
    logical px, scaled by `_SOURCE_SCALE` for high-DPI screens.

    Raises KeyError for an unknown name (a programming error, not user input).
    """
    painter = PAINTERS[name]
    glyph_px = size * _SOURCE_SCALE
    big = glyph_px * _SUPERSAMPLE
    scale = big / _GRID
    stroke = max(1, round(2.0 * scale))  # 2 grid units = a medium line weight

    canvas = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    painter(ImageDraw.Draw(canvas), lambda v: v * scale, _hex_to_rgba(color), stroke)
    glyph = canvas.resize((glyph_px, glyph_px), Image.Resampling.LANCZOS)

    out = Image.new("RGBA", (glyph_px, glyph_px + bottom_pad * _SOURCE_SCALE), (0, 0, 0, 0))
    out.paste(glyph, (0, 0))
    return out


# ------------------------------------------------------------ program icon

APP_ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)  # what Windows picks from for title bars, taskbar, Explorer
_APP_GRID = 256.0
_PALETTE_BODY = "#F3D9A4"
_PALETTE_EDGE = "#8D6A3A"
_PAINT_DOTS = (  # (centre x, centre y, colour) on the 256 grid
    (74, 96, "#E53935"),
    (124, 70, "#FDD835"),
    (178, 82, "#43A047"),
    (64, 152, "#1E88E5"),
    (110, 188, "#8E24AA"),
)


def render_app_icon(size: int = 256) -> Image.Image:
    """The program icon - a painter's palette, like the 🎨 in the window
    header - as a size x size RGBA image."""
    big = size * _SUPERSAMPLE
    s = big / _APP_GRID

    def box(cx: float, cy: float, rx: float, ry: float) -> List[float]:
        return [(cx - rx) * s, (cy - ry) * s, (cx + rx) * s, (cy + ry) * s]

    image = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.ellipse(box(128, 132, 118, 100), fill=_hex_to_rgba(_PALETTE_EDGE))
    draw.ellipse(box(128, 132, 108, 90), fill=_hex_to_rgba(_PALETTE_BODY))
    # Thumb hole: an edge-coloured ring around a see-through middle.
    draw.ellipse(box(180, 166, 28, 26), fill=_hex_to_rgba(_PALETTE_EDGE))
    draw.ellipse(box(180, 166, 19, 17), fill=(0, 0, 0, 0))
    for cx, cy, colour in _PAINT_DOTS:
        draw.ellipse(box(cx, cy, 22, 22), fill=_hex_to_rgba(_PALETTE_EDGE))
        draw.ellipse(box(cx, cy, 17, 17), fill=_hex_to_rgba(colour))
    return image.resize((size, size), Image.Resampling.LANCZOS)


def save_app_icon(path: Path) -> None:
    """Writes the program icon as a Windows .ico with every APP_ICON_SIZES
    size drawn separately (sharper than one image scaled down)."""
    images = [render_app_icon(size) for size in APP_ICON_SIZES]
    images[-1].save(path, format="ICO", sizes=[(size, size) for size in APP_ICON_SIZES], append_images=images[:-1])


if __name__ == "__main__":  # python -m inspirecli.ui_core.icons -> regenerates inspirecli/assets/app.ico
    target = Path(__file__).resolve().parent.parent / "assets" / "app.ico"
    target.parent.mkdir(exist_ok=True)
    save_app_icon(target)
    print(f"Wrote {target}")
