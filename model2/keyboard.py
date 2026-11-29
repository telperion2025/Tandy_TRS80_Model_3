"""Model II intelligent keyboard state and host code injection.

The keyboard unit contains an 8021 that converts closures to 8-bit codes and
clocks them into a shift register on the video board.  The host reads port
``0xFC`` and the read clears the keyboard IRQ [C].  Full code-table recovery is
still open, but three codes are confirmed in the TRM/notes: CAPS-A = ``0xC1``,
CAPS-1 = ``0xB1``, CONTROL-1 = ``0xA1`` [S for the extrapolated family].

This class is deliberately not a Model I/III switch matrix.  Host frontends
call :meth:`send_code` (or :meth:`send_char` for the known subset), which
updates the bus shift register and IRQ exactly as a received byte would.
"""
from __future__ import annotations

# Confirmed examples [S per docs/trs80-model-2/port-tables.md].
def typing_key(ch: str) -> tuple[str, bool]:
    """Host printable char -> keyboard key name for the frontend."""
    return ch.upper(), False


KNOWN_CODES = {
    ('A', False): 0xC1,
    ('1', False): 0xB1,
    ('1', 'CONTROL'): 0xA1,
}

# Extrapolations from the confirmed examples [S, not yet fully verified].
# CAPS letters are 0xC0 + ASCII; CAPS digits are 0x80 + ASCII; CONTROL digits
# are 0x90 + ASCII.  Unknown combinations are rejected rather than guessed.
for _code in range(ord('A'), ord('Z') + 1):
    KNOWN_CODES.setdefault((chr(_code), False), 0xC0 | _code)
for _code in range(ord('0'), ord('9') + 1):
    KNOWN_CODES.setdefault((chr(_code), False), 0x80 | _code)
    KNOWN_CODES.setdefault((chr(_code), 'CONTROL'), 0x90 | _code)


class Keyboard:
    def __init__(self) -> None:
        self.pressed: set[str] = set()
        self.bus = None
        self.pending: list[int] = []

    def attach(self, bus) -> None:
        """Connect to a :class:`model2.bus.Model2Bus` for code delivery."""
        self.bus = bus

    def press(self, key: str) -> None:
        self.pressed.add(key)
        code = self.code_for(key)
        if code is not None:
            self.send_code(code)

    def release(self, key: str) -> None:
        self.pressed.discard(key)

    def is_down(self, key: str) -> bool:
        return key in self.pressed

    def clear(self) -> None:
        self.pressed.clear()
        self.pending.clear()

    def code_for(self, key: str, modifier: bool | str = False) -> int | None:
        """Return the 8-bit serial code for a host key, or None if unknown."""
        name = key.upper()
        mod = 'CONTROL' if modifier is True else (
            modifier.upper() if isinstance(modifier, str) else False)
        return KNOWN_CODES.get((name, mod))

    def send_char(self, ch: str) -> bool:
        """Send a printable character using the known CAPS code family."""
        code = self.code_for(ch)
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
