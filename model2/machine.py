"""TRS-80 Model II machine.

The Model II is a NEW machine, not a Model I upgrade: port I/O, a boot strap
plus BIOS-on-disk, and bankable video RAM.  This module wires the shared Z80
core to an independent port-mapped bus with DMA/CTC interrupt sources, serial
keyboard translation and the same stepping/run-loop shape as the other family
members.  Timing is functional rather than cycle-exact.  [C/S per
docs/trs80-model-2/design-spec.md]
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
    """Bootable TRS-80 Model II machine for the scoped v2 acceptance."""

    cpu_hz = CPU_HZ
    frame_hz = FRAME_HZ

    def __init__(self, rom: bytes, ram_size: int = ADDRESS_SPACE,
                 fdc: bool = False, dma: bool = False) -> None:
        self.bus = Model2Bus(rom, ram_size)
        if fdc:
            self.bus.attach_fdc()    # also fits the CPU-board Z80 DMA
        elif dma:
            self.bus.attach_dma()
        self.keyboard = Keyboard()
        self.keyboard.attach(self.bus)
        self.bus.keyboard = self.keyboard
        self.video = Video(self.bus)
        self.cpu = Z80(self.bus)
        # Power-on defaults.  The real BIOS will set its own stack; the top of
        # implemented RAM is a safe placeholder until then.  [S]
        self.cpu.pc = 0x0000
        self.cpu.sp = ram_size - 1
        self._t = 0                      # T-states since power-on
        self._next_rtc = T_PER_RTC       # 30 Hz RTC from VSYNC/2 [C]
        self._nmi_level = False          # previous RTC/NMI line level [C]
        self._kbirq_level = False        # previous keyboard IRQ line level [C]

    # --------------------------------------------------------- disk wiring
    def attach_fdc(self):
        """Fit the optional WD1791; a bare Model2 stays diskless."""
        return self.bus.attach_fdc()

    def mount_disk(self, drive: int, image) -> None:
        """Mount a :class:`model2.disk` image (installs the FDC if needed)."""
        self.bus.mount_disk(drive, image)

    # ------------------------------------------------------------ stepping
    def _int_pending(self) -> bool:
        """Level of the implemented daisy-chain INT sources [C/S].

        The RTC is deliberately absent: on the Model II video board it drives
        the CPU's NMI input, not the daisy-chained IM2 IRQ line [C per MAME's
        Model II video/keyboard interface].
        """
        return bool(self.bus.ctc.interrupt_pending or self.bus.pio_irq or
                    self.bus.dma_irq)

    def _nmi_pending(self) -> bool:
        """Level of the video board's RTC NMI line [C]."""
        return bool(self.bus.rtc_pending and self.bus.rtc_enabled)

    def step(self) -> int:
        """Execute one Z80 instruction; return the T-states consumed."""
        # CTC/DMA and FDC PIO are the implemented daisy-chain level sources.
        self.cpu.int_line = self._int_pending()
        # The Z80 samples NMI on a rising edge.  The video card holds the line
        # until port 0xFE is read, so only the latch's enabled transition may
        # present a fresh edge to the CPU.
        nmi_level = self._nmi_pending()
        if nmi_level and not self._nmi_level:
            self.cpu.nmi_line = True
        self._nmi_level = nmi_level
        # The keyboard's IRQ output triggers CTC channel 3 rather than the
        # CPU's direct INT input [C per MAME's trs80m2.cpp].
        kbirq_level = bool(self.bus.keyboard_irq)
        if kbirq_level and not self._kbirq_level:
            self.bus.ctc.keyboard_trigger()
        self._kbirq_level = kbirq_level
        self.bus.t = self._t
        ts = self.cpu.step()
        self._t += ts
        self.bus.tick(ts)
        # Refresh the keyboard line after the instruction: an ISR can read
        # ``0xFC`` and clear the line in the same step that sampled the edge.
        self._kbirq_level = bool(self.bus.keyboard_irq)
        while self._t >= self._next_rtc:
            self.bus.rtc_pending = True
            self._next_rtc += T_PER_RTC
        # Refresh after timer updates so the next instruction samples the
        # current interrupt level (the start-of-step assignment covers the
        # CPU's own sample for this instruction).
        self.cpu.int_line = self._int_pending()
        return ts

    def run_tstates(self, tstates: int) -> None:
        target = self._t + tstates
        while self._t < target:
            self.step()

    def run_frames(self, frames: int) -> None:
        for _ in range(frames):
            self.run_tstates(T_PER_FRAME)


def load_rom(path: str) -> bytes:
    """Load a 2K boot strap; accepts raw binary or the repo's base64 form."""
    with open(path, 'rb') as fh:
        data = fh.read()
    if str(path).lower().endswith('.b64'):
        return base64.b64decode(b''.join(data.split()), validate=True)
    return data


# Save states share the family-wide strict codec and are attached to every
# machine class, including Model II.
from state import attach as _attach_state  # noqa: E402
_attach_state(Model2)
