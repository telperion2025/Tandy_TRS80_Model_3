"""Model II 80x24 / 40x24 cell renderer.

The Model II character ROM is addressed by seven ASCII bits and an eighth
reverse-video bit (REVID); there is no Model I/III semigraphics set in the
host-visible character space.  The advertised 128..158 business-graphics
range is still [TBD] pending a clean-room font table, so those codes render as
a neutral '#' placeholder.  [C per TRM video module]
"""
from __future__ import annotations

from .spec import BOX_END, BOX_START, VRAM_HEIGHT, VRAM_WIDTH


def decode_cell_m2(code: int) -> str:
    """Render the seven-bit glyph of one Model II character code."""
    code &= 0xFF
    glyph = code & 0x7F               # D7 is reverse video, not part of ASCII
    if 0x20 <= glyph <= 0x7E:
        return chr(glyph)             # includes lowercase [C]
    if BOX_START <= code <= BOX_END:
        return '#'                    # placeholder until the font is curated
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

    def screen_text(self) -> str:
        rows = []
        width = self.columns
        for row in range(self.height):
            base = row * VRAM_WIDTH
            rows.append(''.join(
                decode_cell_m2(self.bus.vram[base + col])
                for col in range(width)
            ))
        return '\n'.join(rows)

    def screen_text_40(self) -> str:
        """40-column view used when ``0xFF`` D4 selects expanded text."""
        return '\n'.join(line[:40] for line in self.screen_text().splitlines())

    def screen_text_32(self) -> str:
        """Backward-compatible alias for the original skeleton helper."""
        return self.screen_text_40()

    def reverse_mask(self) -> list[list[bool]]:
        """Per-cell reverse-video flags for a future pixel renderer [C]."""
        width = self.columns
        return [[is_reverse(self.bus.vram[row * VRAM_WIDTH + col])
                 for col in range(width)]
                for row in range(self.height)]
