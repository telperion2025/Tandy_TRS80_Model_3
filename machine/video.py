"""Model III video: render the 1K video RAM into a text screen.

The Model III screen is 64 characters x 16 lines = 1024 bytes, mapped at
0x3C00-0x3FFF, one byte per cell.  Character codes follow the Model III
manual (Appendix C) [C]:

    0x00-0x1F: control codes when PRINTed, 32 special display glyphs
               when POKEd directly into video RAM
    0x20-0x7F: standard ASCII text (the Model III, unlike the Model I,
               really does draw lowercase letters)
    0x80-0xBF: the 64 semigraphics codes (2 columns x 3 rows of blocks)
    0xC0-0xFF: space-compression / special character codes

For text diagnostics `screen_text()` intentionally renders graphics and
compression codes as spaces (the ROM blinks a graphics code at the cursor,
and the Stage 1 tests expect a clean `READY\n>` prompt).  `graphics_rows()`
exposes the exact 2x3 block pattern so Stage 3 can test all 64 graphics
codes without changing that text view.  The 32-char (MODSEL) doubling and
pixel geometry helpers were added in Stage 5; `screen_text()` stays unchanged
so earlier acceptance assertions keep their original meaning.
"""

# Screen geometry (TRM p. 15-16).
SCREEN_COLS = 64
SCREEN_ROWS = 16
VRAM_BASE = 0x3C00
VRAM_SIZE = SCREEN_COLS * SCREEN_ROWS   # 1024

# The low six bits of a graphics code are the six squots of the 2x3 cell.
# Model III manual Appendix C / "TRS-80 Tips and Tricks - Graphics":
# bit 0 = top-left, 1 = top-right, 2 = middle-left, 3 = middle-right,
# 4 = bottom-left, 5 = bottom-right.  Thus 0x80 is blank and 0xBF is
# all six squares lit. [C]
GRAPHICS_BITS = (0x01, 0x02, 0x04, 0x08, 0x10, 0x20)


def graphics_rows(code: int):
    """Return the 2x3 block pattern for a Model III graphics code.

    The result is three rows of two booleans, in display order:

        ((top-left,    top-right),
         (middle-left, middle-right),
         (bottom-left, bottom-right))
    """
    mask = code & 0x3F
    return tuple(
        (bool(mask & GRAPHICS_BITS[row * 2]),
         bool(mask & GRAPHICS_BITS[row * 2 + 1]))
        for row in range(3)
    )


class Video:
    """Text-mode view of the video RAM, for tests and the console frame."""

    def __init__(self, bus):
        self.bus = bus

    def cell(self, row: int, col: int) -> int:
        return self.bus.vram[row * SCREEN_COLS + col]

    def char(self, code: int) -> str:
        """One printed character (graphics/compression codes are blank)."""
        if 0x20 <= code < 0x7F:
            return chr(code)
        if code == 0x00 or code >= 0x80:
            # Graphics / compression codes are blank in the text view;
            # the ROM's blinking cursor is a graphics byte (0xB0).
            return ' '
        # 0x01-0x1F: the 32 special display codes.
        return '\u2588'

    def text_line(self, row: int) -> str:
        return ''.join(self.char(self.cell(row, col))
                       for col in range(SCREEN_COLS)).rstrip()

    def expanded_line(self, row: int) -> str:
        """Text line honouring the MODSEL 32-column bit.

        ``screen_text()`` deliberately stays 64-column so all earlier
        acceptance checks keep working; this parallel view exposes the
        doubled 32-character display without disturbing them.  [C per TRM]
        """
        if not getattr(self.bus, 'modsel', False):
            return self.text_line(row)
        return ''.join(self.char(self.cell(row, col)) * 2
                       for col in range(SCREEN_COLS // 2)).rstrip()

    def screen_text(self) -> str:
        """Non-empty lines, top to bottom, stripped of trailing spaces."""
        lines = [self.text_line(r) for r in range(SCREEN_ROWS)]
        while lines and not lines[-1]:
            lines.pop()
        return '\n'.join(lines)

    def screen_text_32(self) -> str:
        """MODSEL-aware text view (32 doubled columns when latched)."""
        lines = [self.expanded_line(r) for r in range(SCREEN_ROWS)]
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
