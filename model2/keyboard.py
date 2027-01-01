# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model II intelligent serial keyboard.

The keyboard unit contains an 8021 that scans the 12x8 switch matrix, applies
one of four translation tables (normal, CAPS, SHIFT and CONTROL), and clocks
the resulting 8-bit code into the video board's shift register.  The host
reads port ``0xFC``; the read clears the keyboard IRQ.

The four tables below were recovered from the keyboard controller's published
behaviour (the confirmed ``0xC1`` CAPS-A, ``0xB1`` CAPS-1 and ``0xA1`` CONTROL-1
examples are rows in them).  They are data, not controller code, and let the
frontend produce the whole SHIFT/CAPS/CONTROL family rather than a handful of
extrapolated codes.

Host-facing helpers keep their historical meaning: :meth:`code_for` with no
modifier returns the CAPS-family code for letters/digits, and
:meth:`send_char` only handles that alphanumeric family.  Explicit states
(``'NORMAL'``, ``'SHIFT'``, ``'CAPS'``, ``'CONTROL'``) are available through
both :meth:`code_for` and :meth:`press`.
"""
from __future__ import annotations

# Key names are (matrix row, bit position with bit 7 first).  Rows follow the
# Model II keyboard matrix; unnamed switch positions are intentionally absent.
KEY_MATRIX: dict[str, tuple[int, int]] = {
    "SLASH": (0, 1), "SPACE": (0, 2), "V": (0, 3), "Z": (0, 4),
    "KP0": (0, 5), "M": (0, 6),
    "DOT": (1, 1), "N": (1, 2), "B": (1, 3), "X": (1, 4),
    "DOWN": (1, 5), "COMMA": (1, 6),
    "REPEAT": (2, 0), "RSHIFT": (2, 1), "CAPS": (2, 2),
    "LSHIFT": (2, 3), "LOCK": (2, 4), "CONTROL": (2, 6),
    "UNKNOWN": (3, 0), "ZERO": (3, 1), "NINE": (3, 2),
    "FOUR": (3, 3), "THREE": (3, 4), "KPDOT": (3, 5),
    "KP3": (3, 6), "LEFT": (3, 7),
    "BACKSPACE": (4, 0), "L": (4, 1), "O": (4, 2), "D": (4, 3),
    "E": (4, 4), "F2": (4, 5), "KP5": (4, 6), "RIGHT": (4, 7),
    "HOLD": (5, 0), "CLOSEBRACE": (5, 1), "H": (5, 2), "SIX": (5, 3),
    "S": (5, 4), "F1": (5, 5), "KP2": (5, 6), "UP": (5, 7),
    "ENTER": (6, 0), "EQUALS": (6, 1), "K": (6, 2), "Y": (6, 3),
    "TWO": (6, 4), "KPENTER": (6, 5), "KP9": (6, 6), "KP7": (6, 7),
    "QUOTE": (7, 1), "EIGHT": (7, 2), "G": (7, 3), "W": (7, 4),
    "KP6": (7, 6), "KP4": (7, 7),
    "MINUS": (8, 1), "I": (8, 2), "FIVE": (8, 3), "C": (8, 4),
    "KP8": (8, 6), "KP1": (8, 7),
    "OPENBRACE": (9, 1), "J": (9, 2), "T": (9, 3), "A": (9, 4),
    "SEMICOLON": (10, 1), "SEVEN": (10, 2), "F": (10, 3),
    "ONE": (10, 4), "ESC": (10, 6),
    "P": (11, 1), "U": (11, 2), "R": (11, 3), "Q": (11, 4),
    "TAB": (11, 6),
}

# 12 rows of 8 codes, starting with bit 7 of each row.  Zero means the switch
# does not emit a code in that state (modifier keys, unused positions).
STATE_TABLES: dict[str, tuple[int, ...]] = {
    "NORMAL": (
        0x00, 0x2f, 0x20, 0x76, 0x7a, 0x30, 0x6d, 0x00,
        0x00, 0x2e, 0x6e, 0x62, 0x78, 0x1f, 0x2c, 0x00,
        0xa3, 0x83, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x03, 0x30, 0x39, 0x34, 0x33, 0x2e, 0x33, 0x1c,
        0x08, 0x6c, 0x6f, 0x64, 0x65, 0x02, 0x35, 0x1d,
        0x00, 0x7d, 0x68, 0x36, 0x73, 0x01, 0x32, 0x1e,
        0x0d, 0x3d, 0x6b, 0x79, 0x32, 0x0d, 0x39, 0x37,
        0x00, 0x27, 0x38, 0x67, 0x77, 0x00, 0x36, 0x34,
        0x00, 0x2d, 0x69, 0x35, 0x63, 0x00, 0x38, 0x31,
        0x00, 0x7b, 0x6a, 0x74, 0x61, 0x00, 0x00, 0x00,
        0x00, 0x3b, 0x37, 0x66, 0x31, 0x00, 0x1b, 0x00,
        0x00, 0x70, 0x75, 0x72, 0x71, 0x00, 0x09, 0x00,
    ),
    "CAPS": (
        0x00, 0xaf, 0x20, 0xd6, 0xda, 0x30, 0xcd, 0x00,
        0x00, 0xae, 0xce, 0xc2, 0xd8, 0x1f, 0xac, 0x00,
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x03, 0xb0, 0xb9, 0xb4, 0xb3, 0x2e, 0x33, 0x1c,
        0x08, 0xcc, 0xcf, 0xc4, 0xc5, 0x02, 0x35, 0x1d,
        0x00, 0xfd, 0xc8, 0xb6, 0xd3, 0x01, 0x32, 0x1e,
        0x0d, 0xbd, 0xcb, 0xd9, 0xb2, 0x0d, 0x39, 0x37,
        0x00, 0xa7, 0xb8, 0xc7, 0xd7, 0x00, 0x36, 0x34,
        0x00, 0xad, 0xc9, 0xb5, 0xc3, 0x00, 0x38, 0x31,
        0x00, 0xfb, 0xca, 0xd4, 0xc1, 0x00, 0x00, 0x00,
        0x00, 0xbb, 0xb7, 0xc6, 0xb1, 0x00, 0x1b, 0x00,
        0x00, 0xd0, 0xd5, 0xd2, 0xd1, 0x00, 0x09, 0x00,
    ),
    "SHIFT": (
        0x00, 0x3f, 0x20, 0x56, 0x5a, 0x30, 0x4d, 0x00,
        0x00, 0x3e, 0x4e, 0x42, 0x58, 0x1f, 0x3c, 0x00,
        0xa3, 0x83, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x03, 0x29, 0x28, 0x24, 0x23, 0x2e, 0x33, 0x1c,
        0x08, 0x4c, 0x4f, 0x44, 0x45, 0x02, 0x35, 0x1d,
        0x00, 0x5d, 0x48, 0x5e, 0x53, 0x01, 0x32, 0x1e,
        0x0d, 0x2b, 0x4b, 0x59, 0x40, 0x0d, 0x39, 0x37,
        0x00, 0x22, 0x2a, 0x47, 0x57, 0x00, 0x36, 0x34,
        0x00, 0x5f, 0x49, 0x25, 0x43, 0x00, 0x38, 0x31,
        0x00, 0x5b, 0x4a, 0x54, 0x41, 0x00, 0x00, 0x00,
        0x00, 0x3a, 0x26, 0x46, 0x21, 0x00, 0x1b, 0x00,
        0x00, 0x50, 0x55, 0x52, 0x51, 0x00, 0x09, 0x00,
    ),
    "CONTROL": (
        0x00, 0xbf, 0x20, 0x16, 0x1a, 0x30, 0x0d, 0x00,
        0x00, 0xbe, 0x0e, 0x02, 0x18, 0x1f, 0xbc, 0x00,
        0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
        0x03, 0x7c, 0x5c, 0xa4, 0xa3, 0x2e, 0x33, 0x1c,
        0x08, 0x0c, 0x0f, 0x04, 0x05, 0x02, 0x35, 0x1d,
        0x00, 0xdd, 0x08, 0x7e, 0x13, 0x01, 0x32, 0x1e,
        0x0d, 0xab, 0x0b, 0x19, 0xc0, 0x0d, 0x39, 0x37,
        0x00, 0xa2, 0xaa, 0x07, 0x17, 0x00, 0x36, 0x34,
        0x00, 0x7f, 0x09, 0xa5, 0x03, 0x00, 0x38, 0x31,
        0x00, 0xdb, 0x0a, 0x14, 0x01, 0x00, 0x00, 0x00,
        0x00, 0xba, 0xa6, 0x06, 0xa1, 0x00, 0x1b, 0x00,
        0x00, 0x10, 0x15, 0x12, 0x11, 0x00, 0x09, 0x00,
    ),
}

STATE_CODES: dict[tuple[str, str], int] = {}
for _state, _table in STATE_TABLES.items():
    for _name, (_row, _bit) in KEY_MATRIX.items():
        _code = _table[_row * 8 + _bit]
        if _code:
            STATE_CODES[(_name, _state)] = _code

# Historical host-facing table.  A bare name means "CAPS family" for keys that
# have one, falling back to NORMAL for control/function keys.  Explicit states
# and the True alias for CONTROL are also accepted.
KNOWN_CODES: dict[tuple[str, bool | str], int] = {}
for _name in KEY_MATRIX:
    _default = STATE_CODES.get((_name, "CAPS")) or STATE_CODES.get((_name, "NORMAL"))
    if _default:
        KNOWN_CODES[(_name, False)] = _default
        if (_name, "CAPS") in STATE_CODES:
            KNOWN_CODES[(_name, "CAPS")] = STATE_CODES[(_name, "CAPS")]
    for _state in ("NORMAL", "SHIFT", "CONTROL"):
        if (_name, _state) in STATE_CODES:
            KNOWN_CODES[(_name, _state)] = STATE_CODES[(_name, _state)]
            if _state == "CONTROL":
                KNOWN_CODES[(_name, True)] = STATE_CODES[(_name, _state)]

# Frontends and existing callers use the digit glyphs; the switch names are
# ZERO..NINE.  Keep both spellings accepted.
KEY_ALIASES: dict[str, str] = {
    "0": "ZERO", "1": "ONE", "2": "TWO", "3": "THREE", "4": "FOUR",
    "5": "FIVE", "6": "SIX", "7": "SEVEN", "8": "EIGHT", "9": "NINE",
    "CTRL": "CONTROL",
}
for _alias, _canonical in KEY_ALIASES.items():
    for (_known, _mod), _code in list(KNOWN_CODES.items()):
        if _known == _canonical:
            KNOWN_CODES[(_alias, _mod)] = _code

MODIFIER_KEYS = frozenset({
    "SHIFT", "LSHIFT", "RSHIFT", "CAPS", "LOCK", "CONTROL", "CTRL",
})

# Host printable symbol -> (physical key, explicit state).  Letters and
# digits keep the historical CAPS-family mapping in ``typing_key`` below.
SYMBOL_KEYS: dict[str, tuple[str, str]] = {
    "!": ("ONE", "SHIFT"), '"': ("QUOTE", "SHIFT"),
    "#": ("THREE", "SHIFT"), "$": ("FOUR", "SHIFT"),
    "%": ("FIVE", "SHIFT"), "&": ("SEVEN", "SHIFT"),
    "'": ("QUOTE", "NORMAL"), "(": ("NINE", "SHIFT"),
    ")": ("ZERO", "SHIFT"), "*": ("EIGHT", "SHIFT"),
    "+": ("EQUALS", "SHIFT"), ",": ("COMMA", "NORMAL"),
    "-": ("MINUS", "NORMAL"), ".": ("DOT", "NORMAL"),
    "/": ("SLASH", "NORMAL"), ":": ("SEMICOLON", "SHIFT"),
    ";": ("SEMICOLON", "NORMAL"), "<": ("COMMA", "SHIFT"),
    "=": ("EQUALS", "NORMAL"), ">": ("DOT", "SHIFT"),
    "?": ("SLASH", "SHIFT"), "@": ("TWO", "SHIFT"),
    "[": ("OPENBRACE", "SHIFT"), "]": ("CLOSEBRACE", "SHIFT"),
    "^": ("SIX", "SHIFT"), "_": ("MINUS", "SHIFT"),
    "{": ("OPENBRACE", "NORMAL"), "}": ("CLOSEBRACE", "NORMAL"),
}


def _key_name(key: str) -> str:
    """Canonical matrix name for a host key spelling."""
    upper = key.upper()
    return KEY_ALIASES.get(upper, upper)


def _normalise_state(modifier: bool | str) -> bool | str:
    """Turn a frontend modifier into a table name (or False for legacy)."""
    if modifier is False or modifier is None:
        return False
    if modifier is True:
        return "CONTROL"
    name = str(modifier).upper()
    if name in ("NORMAL", "SHIFT", "CAPS", "CONTROL"):
        return name
    if name in ("LSHIFT", "RSHIFT"):
        return "SHIFT"
    if name == "CTRL":
        return "CONTROL"
    return False


def typing_key(ch: str) -> tuple[str, bool | str]:
    """Host printable char -> keyboard key name plus table state.

    Letters and digits retain the historical CAPS-family default (the second
    member is ``False``).  Symbols that need SHIFT return an explicit state so
    the frontend can send the correct table entry.
    """
    if ch == " ":
        return "SPACE", False
    if ch in SYMBOL_KEYS:
        return SYMBOL_KEYS[ch]
    upper = ch.upper()
    if "A" <= upper <= "Z" or "0" <= ch <= "9":
        return upper, False
    return upper, False


class Keyboard:
    def __init__(self) -> None:
        self.pressed: set[str] = set()
        self.bus = None
        self.pending: list[int] = []
        self._latches: set[str] = set()

    def attach(self, bus) -> None:
        """Connect to a :class:`model2.bus.Model2Bus` for code delivery."""
        self.bus = bus

    def press(self, key: str, modifier: bool | str = False) -> None:
        name = _key_name(key)
        if name in MODIFIER_KEYS:
            self.pressed.add(name)
            if name in ("SHIFT", "LSHIFT", "RSHIFT"):
                self._latches.add("SHIFT")
            elif name in ("CONTROL", "CTRL"):
                self._latches.add("CONTROL")
            else:
                self._latches.add("CAPS")
            return
        state = _normalise_state(modifier)
        if state is False:
            for latched in ("CONTROL", "SHIFT", "CAPS"):
                if latched in self._latches:
                    state = latched
                    break
        code = self.code_for(name, state)
        if code is not None:
            self.send_code(code)

    def release(self, key: str, modifier: bool | str = False) -> None:
        name = _key_name(key)
        self.pressed.discard(name)
        if name in ("SHIFT", "LSHIFT", "RSHIFT"):
            self._latches.discard("SHIFT")
        elif name in ("CONTROL", "CTRL"):
            self._latches.discard("CONTROL")
        elif name in ("CAPS", "LOCK"):
            self._latches.discard("CAPS")

    def is_down(self, key: str) -> bool:
        return _key_name(key) in self.pressed

    def clear(self) -> None:
        self.pressed.clear()
        self.pending.clear()
        self._latches.clear()

    def code_for(self, key: str, modifier: bool | str = False) -> int | None:
        """Return the 8-bit serial code for a key, or None if unknown."""
        name = _key_name(key)
        state = _normalise_state(modifier)
        lookup = (name, state) if state is not False else (name, False)
        code = KNOWN_CODES.get(lookup)
        if code is not None:
            return code
        if state is not False:
            return STATE_CODES.get((name, state))
        return None

    def send_char(self, ch: str) -> bool:
        """Send an alphanumeric char using the legacy CAPS code family."""
        name = _key_name(ch)
        if not (("A" <= name <= "Z") or ("0" <= ch <= "9")):
            return False
        code = self.code_for(name)
        if code is None:
            return False
        self.send_code(code)
        return True

    def send_code(self, code: int) -> None:
        """Clock one received keyboard byte into the port ``0xFC`` register."""
        code &= 0xFF
        self.pending.append(code)
        if self.bus is not None:
            self.bus.keyboard_code = code
            self.bus.keyboard_irq = True

    def poll_code(self) -> int | None:
        """Consume the next queued code without touching bus IRQ state."""
        return self.pending.pop(0) if self.pending else None
