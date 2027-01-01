# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model II bus: port-mapped I/O, gated boot ROM and bankable video RAM.

The Model II is independent of ``machine.model3.Model3Bus``.  Its boot ROM is
a 2K strap decoded across `0x0000–0x0FFF` while port `0xF9` D0 is set, and its
2K VRAM overlays `0xF800–0xFFFF` while port `0xFF` D7 is set.  Upper 32K RAM
banking exists on the hardware but is deferred to v2; the base 64K array is
kept visible so the skeleton runs real instructions.  [C per port-tables.md]
"""
from __future__ import annotations

from z80.core import Bus

from .fdc import WD1791
from .spec import (
    ADDRESS_SPACE, PORT_CRTC_DATA, PORT_FDC_COMMAND, PORT_FDC_DATA,
    PORT_FDC_DRIVE, PORT_FDC_SECTOR, PORT_FDC_STATUS, PORT_FDC_TRACK,
    PORT_KEYBOARD_CRTC, PORT_RTC_CLEAR, PORT_ROM_ENABLE, PORT_STATUS_BANK,
    ROM_SIZE, VRAM_BASE, VRAM_SIZE,
)


class Model2Bus(Bus):
    """Machine-facing bus for Stage M2-1/M2-2.

    Unmapped memory reads return 0xFF [S], writes into the boot ROM window are
    ignored, and unmapped ports float high (0xFF).  Port writes are latched in
    ``ports`` so later stages can attach real peripherals without changing the
    CPU core.
    """

    def __init__(self, rom: bytes, ram_size: int = ADDRESS_SPACE) -> None:
        super().__init__(ram=bytearray(ram_size))
        self.rom = bytes(rom)
        self.vram = bytearray(VRAM_SIZE)
        self.ports: dict[int, int] = {}
        self.keyboard = None
        self.fdc: WD1791 | None = None
        self.fdc_irq = False
        self.motor_timeout = False

        # Reset latches.  The ROM is enabled by hardware reset [C]; the other
        # defaults are conservative skeleton values, not asserted reset states.
        self.rom_enabled = True
        self.vram_enabled = False
        self.video_on = True
        self.rtc_enabled = False
        self.columns_80 = True
        self.bank = 1
        self.keyboard_irq = False
        self.keyboard_code = 0xFF
        self.rtc_pending = False
        self.crtc_address = 0
        self.crtc_regs: dict[int, int] = {}

    # ------------------------------------------------------------- memory
    def _in_rom_window(self, addr: int) -> bool:
        # Only the low 2K of the 4K decoded window is chip-selected; 0800-0FFF
        # remains RAM even while the boot strap is enabled. [C]
        return addr < ROM_SIZE and self.rom_enabled

    def _in_vram_window(self, addr: int) -> bool:
        return addr >= VRAM_BASE and self.vram_enabled

    def read(self, addr: int) -> int:
        addr &= 0xFFFF
        if self._in_rom_window(addr):
            return self.rom[addr] if addr < len(self.rom) else 0xFF
        if self._in_vram_window(addr):
            return self.vram[addr - VRAM_BASE]
        if addr < len(self.ram):
            return self.ram[addr]
        return 0xFF  # [S] unmapped memory floats high

    def write(self, addr: int, value: int) -> None:
        addr &= 0xFFFF
        value &= 0xFF
        if self._in_rom_window(addr):
            return                   # boot strap is read-only while enabled
        if self._in_vram_window(addr):
            self.vram[addr - VRAM_BASE] = value
            return
        if addr < len(self.ram):
            self.ram[addr] = value

    # --------------------------------------------------------------- wiring
    def attach_fdc(self) -> WD1791:
        """Install the optional WD1791; a bare machine stays diskless."""
        if self.fdc is None:
            self.fdc = WD1791(self)
        return self.fdc

    def mount_disk(self, drive: int, image) -> None:
        """Mount a :class:`model2.disk` image, installing the FDC if needed."""
        self.attach_fdc().attach(drive, image)

    def fdc_intrq(self) -> None:
        """Called by the WD1791 on a low-to-high INTRQ edge."""
        self.fdc_irq = True

    def fdc_motor_timeout(self) -> None:
        self.motor_timeout = True

    def tick(self, tstates: int) -> None:
        """Advance optional disk hardware by the instruction's T-states."""
        if self.fdc is not None:
            self.fdc.tick(tstates)

    # --------------------------------------------------------------- ports
    def port_in(self, port: int) -> int:
        # The upper byte of the Z80 port word is ignored by Model II address
        # decoding [C].  Keep the full word in ``ports`` for diagnostics, but
        # select devices and latches by the low eight bits only.
        port &= 0xFF
        if port == PORT_KEYBOARD_CRTC:
            self.keyboard_irq = False     # [C] read clears keyboard IRQ
            return self.keyboard_code
        if port == PORT_CRTC_DATA:
            return self.crtc_regs.get(self.crtc_address, 0xFF)
        if port == PORT_RTC_CLEAR:
            self.rtc_pending = False      # [C] read clears RTC interrupt
            return 0xFF
        if port == PORT_FDC_STATUS:
            # E0 PIO/FDC status.  Printer bits default to inactive; D0 follows
            # WD1791 INTRQ.  [C per TRM FDC board]
            return 0x30 | (0x01 if self.fdc_irq else 0)
        if PORT_FDC_COMMAND <= port <= PORT_FDC_DATA:
            if self.fdc is None:
                return 0xFF
            value = self.fdc.read(port - PORT_FDC_COMMAND)
            self.fdc_irq = self.fdc.intrq
            return value
        if port == PORT_STATUS_BANK:
            status = 0
            if self.keyboard_irq:
                status |= 0x80
            if not self.video_on:
                status |= 0x40
            if self.rtc_enabled:
                status |= 0x20
            if self.columns_80:
                status |= 0x10
            return status
        return self.ports.get(port, 0xFF)

    def port_out(self, port: int, value: int) -> None:
        full_port = port & 0xFFFF
        port &= 0xFF
        value &= 0xFF
        self.ports[full_port] = value
        self.ports[port] = value
        if port == PORT_ROM_ENABLE:
            self.rom_enabled = bool(value & 0x01)
        elif port == PORT_KEYBOARD_CRTC:
            self.crtc_address = value & 0x1F
        elif port == PORT_CRTC_DATA:
            self.crtc_regs[self.crtc_address] = value
        elif port == PORT_FDC_DRIVE:
            if self.fdc is not None:
                self.fdc.select(value)
        elif PORT_FDC_COMMAND <= port <= PORT_FDC_DATA:
            if self.fdc is not None:
                self.fdc.write(port - PORT_FDC_COMMAND, value)
        elif port == PORT_STATUS_BANK:
            self.vram_enabled = bool(value & 0x80)
            self.video_on = not bool(value & 0x40)
            self.rtc_enabled = bool(value & 0x20)
            self.columns_80 = not bool(value & 0x10)
            self.bank = value & 0x0F     # stored only; paging is v2 [C]
