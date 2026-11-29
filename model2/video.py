"""Model II 80x24 cell renderer skeleton.

The Model II character set differs from the Model I/III set: codes 128..158
are line/box-drawing glyphs and there is no semigraphics or reverse video.
Until Stage M2-0 pins the character ROM, those codes render as a neutral '#'
placeholder rather than borrowing an incorrect Model III table.  [C]
"""
from __future__ import annotations

from .spec import BOX_END, BOX_START, VRAM_HEIGHT, VRAM_WIDTH


def decode_cell_m2(code: int) -> str:
    """Render one Model II character code as a single display cell."""
    code &= 0xFF
    if 0x20 <= code <= 0x7E:
        return chr(code)             # includes lowercase [C]
    if BOX_START <= code <= BOX_END:
        return '#'                   # placeholder until the font is curated
    return ' '


class Video:
    """Minimal 80x24 text view over the separate 2K VRAM array."""

    width = VRAM_WIDTH
    height = VRAM_HEIGHT

    def __init__(self, bus) -> None:
        self.bus = bus

    def screen_text(self) -> str:
        rows = []
        for row in range(self.height):
            base = row * self.width
            rows.append(''.join(
                decode_cell_m2(self.bus.vram[base + col])
                for col in range(self.width)
            ))
        return '\n'.join(rows)

    def screen_text_32(self) -> str:
        """40-column view: the left half of each 80-column row."""
        return '\n'.join(line[:40] for line in self.screen_text().splitlines())
