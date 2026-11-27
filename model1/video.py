"""Model I video: render the 1K video RAM into a text screen.

Same geometry as the Model III (64x16, 1K at 0x3C00) but a very different
character decode -- the Model I has a 64-glyph character ROM addressed by
video byte bits 5-0, with bits 6-7 selecting which of two 64-glyph halves
is used.  Verified empirically against BOTH ROMs booting in this emulator:

  * the Level II v1.3 ROM stores 'M' as 0x0D -- i.e. letters at 0x01-0x1A,
    punctuation/digits as plain ASCII 0x20-0x3F (half 0, bits 6-7 = 00);
  * the Level I ROM stores plain ASCII ('R' = 0x52, half 1, bits 6-7 = 01,
    which holds @ A-Z arrows _ at its 0x00-0x1F end);
  * and BOTH displays come out correct under one decode, which is exactly
    the two-half 64-char set the hardware implements.  [C]

    bits 6-7 = 00 (0x00-0x3F): A-Z at 0x01-0x1A, ASCII 0x20-0x3F as
                               written; 0x00 and 0x1B-0x1F are block glyphs
    bits 6-7 = 01 (0x40-0x7F): @ at 0x40, A-Z at 0x41-0x5A, arrows
                               0x5B-0x5E, '_' 0x5F; 0x60-0x7F block glyphs
    0x80-0xBF: the 64 2x3 block-graphics codes
    0xC0-0xFF: ANOTHER COPY of 0x80-0xBF (bit 6 is not decoded by the
               stock char ROM wiring, so the top two quarters alias)
               [C per xtrs trs_screen_write_char: "On Model I,
               0xc0-0xff is another copy of 0x80-0xbf" -- settled
               2026-11-27, previously [S] TBD vs trs80gp]

The ROM's print driver intercepts 0x00-0x1F control codes (cursor moves,
0x0C/0x0D cursor flash) before storage, so VRAM only ever holds display
bytes.  For boot testing we render text codes to ASCII and the graphics
ranges as a box-glyph placeholder. [C]
"""

SCREEN_COLS = 64
SCREEN_ROWS = 16
VRAM_BASE = 0x3C00
VRAM_SIZE = SCREEN_COLS * SCREEN_ROWS   # 1024

# Half 1, indices 0x00-0x1F (bytes 0x40-0x5F): @, A-Z, arrows, underscore.
_HALF1 = "@" + "ABCDEFGHIJKLMNOPQRSTUVWXYZ" + "\u2191\u2193\u2190\u2192" + "_"


def display_char(c: int) -> str:
    """Map a video byte to its displayed character ('' if graphics)."""
    c &= 0xFF
    if c & 0x80:
        # 0x80-0xBF graphics; 0xC0-0xFF is the same set again (bit 6
        # undecoded -- see xtrs trs_screen_write_char, settled [C]).
        return ''
    if c < 0x40:
        # Half 0: 0x01-0x1A letters, 0x20-0x3F ASCII; the rest are block
        # graphics codes (0x00, 0x1B-0x1F).
        if 0x01 <= c <= 0x1A:
            return chr(ord('A') + c - 1)
        if 0x20 <= c <= 0x3F:
            return chr(c)
        return ''
    # Half 1: bytes 0x40-0x5F text, 0x60-0x7F block graphics.
    if c <= 0x5F:
        return _HALF1[c - 0x40]
    return ''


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
            ch = display_char(c)
            if ch:
                out.append(ch)
            elif c == 0x00 or c == 0x20:
                out.append(' ')
            else:
                # graphics codes render as a filled block so graphics
                # tests can eyeball them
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
        None.  The screen stores single-case ASCII; needle is compared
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

