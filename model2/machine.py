# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""TRS-80 Model II machine skeleton.

The Model II is a NEW machine, not a Model I upgrade: port I/O, a boot strap
plus BIOS-on-disk, and bankable video RAM.  This Stage M2-1 module wires the
shared Z80 core to an independent port-mapped bus and provides the same
stepping/run-loop shape as the other family members.  Interrupt sources and
keyboard decoding remain [TBD] and are deliberately absent here rather than
guessed.  [C/S per docs/trs80-model-2/design-spec.md]
"""
from __future__ import annotations

import base64
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from z80 import Z80                      # noqa: E402
from model2.bus import Model2Bus         # noqa: E402
from model2.keyboard import Keyboard     # noqa: E402
from model2.video import Video           # noqa: E402
from model2.spec import (                # noqa: E402
    ADDRESS_SPACE, CPU_HZ, FRAME_HZ, T_PER_FRAME, T_PER_RTC,
)


class Model2:
    """Bootable-shape TRS-80 Model II machine (Stage M2-1 skeleton)."""

    cpu_hz = CPU_HZ
    frame_hz = FRAME_HZ

    def __init__(self, rom: bytes, ram_size: int = ADDRESS_SPACE,
                 fdc: bool = False) -> None:
        self.bus = Model2Bus(rom, ram_size)
        if fdc:
            self.bus.attach_fdc()
        self.keyboard = Keyboard()
        self.keyboard.attach(self.bus)
        self.bus.keyboard = self.keyboard
        self.video = Video(self.bus)
        self.cpu = Z80(self.bus)
        # Power-on defaults.  The real BIOS will set its own stack; the top of
        # implemented RAM is a safe placeholder for the skeleton.  [S]
        self.cpu.pc = 0x0000
        self.cpu.sp = ram_size - 1
        self._t = 0                      # T-states since power-on
        self._next_rtc = T_PER_RTC       # 30 Hz RTC from VSYNC/2 [C]

    # --------------------------------------------------------- disk wiring
    def attach_fdc(self):
        """Fit the optional WD1791; a bare Model2 stays diskless."""
        return self.bus.attach_fdc()

    def mount_disk(self, drive: int, image) -> None:
        """Mount a :class:`model2.disk` image (installs the FDC if needed)."""
        self.bus.mount_disk(drive, image)

    # ------------------------------------------------------------ stepping
    def step(self) -> int:
        """Execute one Z80 instruction; return the T-states consumed."""
        # Functional IM2 placeholder: the real daisy chain is out of v1 scope,
        # but level sources still need to reach the CPU INT line.
        self.cpu.int_line = bool(self.bus.fdc_irq or self.bus.keyboard_irq or
                                 (self.bus.rtc_pending and
                                  self.bus.rtc_enabled))
        self.bus.t = self._t
        ts = self.cpu.step()
        self._t += ts
        self.bus.tick(ts)
        while self._t >= self._next_rtc:
            self.bus.rtc_pending = True
            self._next_rtc += T_PER_RTC
        # Refresh after timer updates so the next instruction samples the
        # current interrupt level (the start-of-step assignment covers the
        # CPU's own sample for this instruction).
        self.cpu.int_line = bool(self.bus.fdc_irq or self.bus.keyboard_irq or
                                 (self.bus.rtc_pending and
                                  self.bus.rtc_enabled))
        return ts

    def run_tstates(self, tstates: int) -> None:
        target = self._t + tstates
        while self._t < target:
            self.step()

    def run_frames(self, frames: int) -> None:
        for _ in range(frames):
            self.run_tstates(T_PER_FRAME)


def load_rom(path: str) -> bytes:
    """Load a boot strap; accepts raw binary or the repo's base64 form.

    No length check yet: the exact strap size is still [TBD] in Stage M2-0.
    """
    with open(path, 'rb') as fh:
        data = fh.read()
    if str(path).lower().endswith('.b64'):
        return base64.b64decode(b''.join(data.split()), validate=True)
    return data
