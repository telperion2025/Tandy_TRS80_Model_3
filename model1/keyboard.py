# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model I keyboard matrix (1977 layout; TRS-80 Service Manual + xtrs).

Eight rows; the bus ORs every row whose address bit is set (see
model1/bus.py).  Row 7 is the shift row: on the Model I BOTH physical
shift keys close (7, bit 0) -- there is no separate right shift, CONTROL
or function keys (those are Model III/4 additions to the same matrix).

A pressed key reads back as a SET bit; the Level II ROM scan at 0x03E3
(`KBDDRV`: walk 0x3801..0x3880, xor against the rollover table at 0x4036,
`and e` to find newly-closed bits) depends on that sense.  [C]

Shifted-key pairs differ from a modern keyboard: on the Model I,
uppercase is UNSHIFTED, lowercase is shifted (and prints as the
graphics/capitals set because the hardware has no lowercase), '?' is
SHIFT+/, ':' is unshifted and '*' is SHIFT+:.  For typed lines we provide
the shifted-key map as the Model III machine layer does.  [C per xtrs]
"""

# (row, bit) for each key.  Bit values 1..128.
KEY_MATRIX = {
    '@': (0, 0x01), 'A': (0, 0x02), 'B': (0, 0x04), 'C': (0, 0x08),
    'D': (0, 0x10), 'E': (0, 0x20), 'F': (0, 0x40), 'G': (0, 0x80),
    'H': (1, 0x01), 'I': (1, 0x02), 'J': (1, 0x04), 'K': (1, 0x08),
    'L': (1, 0x10), 'M': (1, 0x20), 'N': (1, 0x40), 'O': (1, 0x80),
    'P': (2, 0x01), 'Q': (2, 0x02), 'R': (2, 0x04), 'S': (2, 0x08),
    'T': (2, 0x10), 'U': (2, 0x20), 'V': (2, 0x40), 'W': (2, 0x80),
    'X': (3, 0x01), 'Y': (3, 0x02), 'Z': (3, 0x04),
    '0': (4, 0x01), '1': (4, 0x02), '2': (4, 0x04), '3': (4, 0x08),
    '4': (4, 0x10), '5': (4, 0x20), '6': (4, 0x40), '7': (4, 0x80),
    '8': (5, 0x01), '9': (5, 0x02), ':': (5, 0x04), ';': (5, 0x08),
    ',': (5, 0x10), '-': (5, 0x20), '.': (5, 0x40), '/': (5, 0x80),
    'ENTER': (6, 0x01), 'CLEAR': (6, 0x02), 'BREAK': (6, 0x04),
    # BREAK is a PLAIN MATRIX KEY on the Model I -- no dedicated wire or
    # NMI (NMIs are Model III/4 only); the ROMs poll it via the scan. [C]
    'UP': (6, 0x08), 'DOWN': (6, 0x10), 'LEFT': (6, 0x20),
    'RIGHT': (6, 0x40), 'SPACE': (6, 0x80),
    'LSHIFT': (7, 0x01),          # both physical shift keys on the Model I
}


class Keyboard:
    """Key state + scripted typing for the Model I."""

    def __init__(self):
        self.rows = [0] * 8            # set bit = pressed

    def set_key(self, name: str, down: bool):
        row, bit = KEY_MATRIX[name.upper()]
        if down:
            self.rows[row] |= bit
        else:
            self.rows[row] &= ~bit

    def press(self, name): self.set_key(name, True)
    def release(self, name): self.set_key(name, False)

    def clear(self):
        self.rows = [0] * 8


# Keys typed with SHIFT on the Model I.  Uppercase is unshifted; lowercase
# holds SHIFT, though the Model I ROM renders shifted letters as graphics,
# so BASIC echo remains upper case.  Punctuation differs from a PC keyboard.  [C]
KEYBOARD_SHIFTED = {
    '!': '1', '"': '2', '#': '3', '$': '4', '%': '5',
    '&': '6', "'": '7', '(': '8', ')': '9',
    '*': ':', '+': ';', '<': ',', '=': '-', '>': '.', '?': '/',
}


def typing_key(ch: str) -> tuple[str, bool]:
    """Host character -> (matrix key name, SHIFT held).

    Uppercase letters and the unshifted punctuation printed on the keycaps
    are typed bare; lowercase letters and the shifted punctuation in
    :data:`KEYBOARD_SHIFTED` hold SHIFT.  This is the mapping used by
    :meth:`model1.machine.Model1.type_line`; exposing it keeps host-key
    coverage testable without depending on ROM echo timing.  [C]
    """
    if ch == ' ':
        return 'SPACE', False
    if ch.isalpha():
        return ch.upper(), ch.islower()
    base = KEYBOARD_SHIFTED.get(ch)
    if base is not None:
        return base, True
    return ch.upper(), False
