"""Model III video: render the 1K video RAM into a text screen.

The Model III screen is 64 characters x 16 lines = 1024 bytes, mapped at
0x3C00-0x3FFF, one byte per cell.  The byte is the character code; the
character generator's low 64 codes are the standard TRS-80 set (space,
punctuation, digits, uppercase) and codes 64-127 form the 2x3-block
graphics set, entered on the real keyboard as SHIFT+key.

For Stage 1 we render ASCII text; the pixel-accurate 128x48 graphics
grid and the 32-char (MODSEL) doubling arrive with the graphical frame
renderer.  Character semantics (TRM p. 16):

    code < 0x80:  bit 7 clear = text cell
    code >= 0x80: bit 7 set, bit 6 clear = graphics cell (bits 0-5 select
                  one of 64 2x3 block patterns); bit 6 set is invalid on
                  the Model III but renders as blank on real hardware.

The TRS-80 character set is *not* ASCII: codes 0x00-0x1F are the
graphics set (space, then blocks), 0x20-0x7F is text.  The ROM's
keyboard/BASIC always writes 0x20-0x7F for text, so for boot testing
we map 0x20-0x7F straight to ASCII and render everything else as a
box-glyph placeholder. [C]
"""

# Screen geometry (TRM p. 15-16).
SCREEN_COLS = 64
SCREEN_ROWS = 16
VRAM_BASE = 0x3C00
VRAM_SIZE = SCREEN_COLS * SCREEN_ROWS   # 1024


class Video:
    """Text-mode view of the video RAM, for tests and the console frame."""

    def __init__(self, bus):
        self.bus = bus

    def cell(self, row: int, col: int) -> int:
        return self.bus.vram[row * SCREEN_COLS + col]

    def text_line(self, row: int) -> str:
        out = []
        for col in range(SCREEN_COLS):
            c = self.cell(row, col)
            if 0x20 <= c < 0x7F:
                out.append(chr(c))
            elif c == 0x00 or c >= 0x80:
                out.append(' ' if c == 0 or c >= 0x80 else '\u2588')
            else:
                # 0x01-0x1F: the 32 graphics codes; render as a filled
                # block so graphics tests can eyeball them.
                out.append('\u2588')
        return ''.join(out).rstrip()

    def screen_text(self) -> str:
        """Non-empty lines, top to bottom, stripped of trailing spaces."""
        lines = [self.text_line(r) for r in range(SCREEN_ROWS)]
        while lines and not lines[-1]:
            lines.pop()
        return '\n'.join(lines)

    def find_text(self, needle: str):
        """Return (row, col) of the first cell where needle appears, else
        None.  Screen only stores single-case ASCII; needle is compared
        against the raw uppercased text too."""
        up = needle.upper()
        for r in range(SCREEN_ROWS):
            line = self.text_line(r)
            c = line.find(needle)
            if c < 0:
                c = line.upper().find(up)
            if c >= 0:
                return (r, c)
        return None
