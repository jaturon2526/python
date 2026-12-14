"""Header-button icons, drawn at runtime with Pillow.

Why not emoji in the button text (the previous approach)? On Windows, Tk
draws colour emoji through a fallback font whose glyphs are smaller than the
label text and sit on a different baseline - so they look tiny and float
above the text. A `CTkImage` placed with ``compound="left"`` is laid out by
Tk next to the text instead, at an exact pixel size, and scales with
CustomTkinter's DPI scaling.

The icons are simple monochrome line drawings (no font or asset files to
ship): each painter draws on a 24 x 24 unit design grid, rendered 4x
supersampled and downsampled with LANCZOS for smooth edges.

``bottom_pad`` leaves transparent rows under the glyph. Tk centres an image
vertically against the whole text line (ascent + descent), so without it the
glyph's bottom would sit at the descender line, a few pixels below the text
baseline; the padding lifts it so the icon's bottom lines up with the text.
"""

from __future__ import annotations

import customtkinter as ctk

from .ui_core.icons import BOTTOM_PAD, ICON_SIZE, render_icon


def ctk_icon(name: str, size: int = ICON_SIZE, bottom_pad: int = BOTTOM_PAD) -> ctk.CTkImage:
    """`render_icon` wrapped as a CTkImage (same image in light and dark mode)."""
    image = render_icon(name, size=size, bottom_pad=bottom_pad)
    return ctk.CTkImage(light_image=image, dark_image=image, size=(size, size + bottom_pad))
