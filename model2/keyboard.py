"""Model II keyboard state skeleton.

The detachable Keytronic/Cherry capacitive keyboard's scan protocol is still
[TBD] in the design spec.  This class only records host key state; no false
Model I/III matrix is assumed.  A real port decoder will consume ``pressed``
once Stage M2-0 recovers the protocol.
"""
from __future__ import annotations


class Keyboard:
    def __init__(self) -> None:
        self.pressed: set[str] = set()

    def press(self, key: str) -> None:
        self.pressed.add(key)

    def release(self, key: str) -> None:
        self.pressed.discard(key)

    def is_down(self, key: str) -> bool:
        return key in self.pressed

    def clear(self) -> None:
        self.pressed.clear()
