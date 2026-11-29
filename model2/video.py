"""Model II 80x24 / 40x24 cell renderer.

The character generator has 128 glyphs addressed by seven data bits; VRAM
bit 7 is a per-cell reverse-video flag and is *not* part of the glyph address.
This is confirmed by the TRS-80 Model II Technical Reference Manual video
module ("the 8th bit is used as a Reverse Video signal") and by MAME's
``crtc_update_row`` (``address = ((code & 0x7f) << 4) | (ra & 0x0f)``).

Codes ``0x00..0x1E`` are the forms-drawing glyphs and ``0x1F`` is an arrow.
Setting VRAM bit 7 gives their reverse-video mirrors at ``0x80..0x9F``; it
does not select a second font.
The Unicode strings in ``FORM_GLYPHS`` are a clean-room, semantic rendering of
the 8x10 dot patterns (corners, tees, crosses, bars and blocks).  Pixel-exact
dot patterns are intentionally not stored here.
"""
from __future__ import annotations

from .spec import (VRAM_DISPLAY_ORIGIN, VRAM_HEIGHT, VRAM_SIZE, VRAM_WIDTH,
                   FORM_START, FORM_END)

VRAM_MASK = VRAM_SIZE - 1

# Indexed by glyph code 0x00..0x1E.  The shapes follow the confirmed dot
# patterns: four corners, four tees, four thin-stroke tees, four crosses and
# fifteen bars/blocks/arrow variants.  Heavy box symbols are used where the
# ROM draws the thick stroke variants.
FORM_GLYPHS: tuple[str, ...] = (
    '┏', '┓', '┛', '┗',            # 00..03 corners (thick/thick)
    '┳', '┫', '┻', '┣',            # 04..07 tees (thick/thick)
    '┬', '┤', '┴', '├',            # 08..0B tees (thick H, thin V)
    '╋', '┼', '┼', '┼',            # 0C..0F crosses
    '│', '│', '│', '│', '│', '│',  # 10..15 vertical stubs/bars
    '━', '─', '━', '█', '▄', '█',  # 16..1B horizontal bars/blocks
    '│', '┃', '┃', '↑',            # 1C..1F left bars and arrow
)


def decode_cell_m2(code: int) -> str:
    """Render one Model II VRAM byte as a text glyph.

    Bit 7 selects reverse video; the remaining seven bits select the glyph.
    Reverse video is exposed separately by :func:`is_reverse`, so both
    ``0x41`` and ``0xC1`` decode to ``'A'``.
    """
    glyph = code & 0x7F
    if FORM_START <= glyph <= FORM_END:
        return FORM_GLYPHS[glyph]
    if 0x20 <= glyph <= 0x7E:
        return chr(glyph)             # includes lowercase [C]
    return ' '


def is_reverse(code: int) -> bool:
    """True when the character cell's D7 reverse-video bit is set [C]."""
    return bool(code & 0x80)


class Video:
    """Text view over the separate 2K VRAM array."""

    width = VRAM_WIDTH
    height = VRAM_HEIGHT

    def __init__(self, bus) -> None:
        self.bus = bus

    @property
    def columns(self) -> int:
        return VRAM_WIDTH if getattr(self.bus, 'columns_80', True) else 40

    @property
    def display_origin(self) -> int:
        """Stable VRAM offset of the live screen (CPU ``FD00``) [S].

        TRSDOS 2.0 writes its prompt at ``FD00`` while the CRTC start-address
        registers remain zero.  A fixed bias keeps the visible window steady
        when TRSDOS scrolls by moving VRAM contents.
        """
        return VRAM_DISPLAY_ORIGIN

    def screen_text(self) -> str:
        rows = []
        width = self.columns
        origin = self.display_origin
        vram = self.bus.vram
        for row in range(self.height):
            base = origin + row * VRAM_WIDTH
            rows.append(''.join(
                decode_cell_m2(vram[(base + col) & VRAM_MASK])
                for col in range(width)
            ))
        return '\n'.join(rows)

    def screen_text_40(self) -> str:
        """40-column view used when ``0xFF`` D4 selects expanded text."""
        return '\n'.join(line[:40] for line in self.screen_text().splitlines())

    def screen_text_32(self) -> str:
        """Backward-compatible alias for the original row-text helper."""
        return self.screen_text_40()

    def reverse_mask(self) -> list[list[bool]]:
        """Per-cell reverse-video flags for a future pixel renderer [C]."""
        width = self.columns
        origin = self.display_origin
        vram = self.bus.vram
        return [[is_reverse(vram[(origin + row * VRAM_WIDTH + col) & VRAM_MASK])
                 for col in range(width)]
                for row in range(self.height)]
