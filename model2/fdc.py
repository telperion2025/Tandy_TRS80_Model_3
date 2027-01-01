# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Western Digital WD1791 for the Model II FDC/printer board.

The register-level command engine is the validated WD1793 implementation;
the Model II wiring differs in three ways [C per TRM]:

* registers live at ports ``0xE4–0xE7`` and drive/side/density at ``0xEF``;
* drive select is active low, and side is *inverted* on ``0xEF`` D6;
* the CPU runs at 4 MHz, so one 1 MHz FDC cycle is 4.0 CPU T-states.

Fine DMA/PIC cycle timing is intentionally coarse in v1.
"""
from __future__ import annotations

from machine.fdc import (
    MOTOR_CYCLES, NOT_READY, TS_PER_CYCLE as BASE_TS_PER_CYCLE, WD1793,
)


class WD1791(WD1793):
    """WD1791 personality with Model II ``0xEF`` drive latch semantics."""

    CPU_T_PER_FDC_CYCLE = 4.0

    def __init__(self, bus=None, index_period: int = 200_000,
                 index_width: int = 1_000):
        super().__init__(bus, index_period=index_period,
                         index_width=index_width)
        self.density = 0                # EF D7 = 0 selects FM after reset

    def attach(self, drive: int, image) -> None:
        if not 0 <= drive < 4:
            raise ValueError("Model II has drives 0-3")
        self.drives[drive] = image

    def select(self, value: int) -> None:
        """Write the active-low drive/side/density latch at port ``0xEF``.

        D3–D0 are active-low drive selects (at least three must be high), D6
        is inverted side select (1 = side 0), and D7 selects density
        (0 = FM, 1 = MFM).  [C per TRM and M2_symbols.asm]
        """
        value &= 0xFF
        self.density = 1 if value & 0x80 else 0
        self.side = 0 if value & 0x40 else 1
        high_lines = value & 0x0F
        if bin(high_lines).count('1') < 3:
            self.selected = -1
            self._status_bits |= NOT_READY
            return
        low = (~value & 0x0F) & 0x0F
        self.selected = low.bit_length() - 1
        self.motor_on = True
        self._motor_until = self.cycles + MOTOR_CYCLES
        self._status_bits &= ~NOT_READY
        if self.bus is not None:
            self.bus.motor_timeout = False

    def tick(self, tstates: int) -> None:
        """Advance the 1 MHz FDC clock using the 4 MHz CPU T-state scale."""
        if tstates <= 0:
            return
        super().tick(tstates * BASE_TS_PER_CYCLE / self.CPU_T_PER_FDC_CYCLE)
