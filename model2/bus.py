"""Model II bus: port-mapped I/O, gated boot ROM and bankable video RAM.

The Model II is independent of ``machine.model3.Model3Bus``.  Its boot ROM is
a 2K strap decoded across `0x0000–0x0FFF` while port `0xF9` D0 is set, and its
2K VRAM overlays `0xF800–0xFFFF` while port `0xFF` D7 is set.  Upper 32K RAM
banking exists on the hardware but is deferred to v2; the base 64K array is
kept visible so the skeleton runs real instructions.  [C per port-tables.md]
"""
from __future__ import annotations

from z80.core import Bus

from .spec import (
    ADDRESS_SPACE, PORT_KEYBOARD_CRTC, PORT_RTC_CLEAR,
    PORT_ROM_ENABLE, PORT_STATUS_BANK, ROM_WINDOW, VRAM_BASE, VRAM_SIZE,
)


class Model2Bus(Bus):
    """Minimal machine-facing bus for Stage M2-1.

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

    # ------------------------------------------------------------- memory
    def _in_rom_window(self, addr: int) -> bool:
        return addr < ROM_WINDOW and self.rom_enabled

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

    # --------------------------------------------------------------- ports
    def port_in(self, port: int) -> int:
        port &= 0xFFFF
        if port == PORT_KEYBOARD_CRTC:
            self.keyboard_irq = False     # [C] read clears keyboard IRQ
            return self.keyboard_code
        if port == PORT_RTC_CLEAR:
            self.rtc_pending = False      # [C] read clears RTC interrupt
            return 0xFF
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
        port &= 0xFFFF
        value &= 0xFF
        self.ports[port] = value
        if port == PORT_ROM_ENABLE:
            self.rom_enabled = bool(value & 0x01)
        elif port == PORT_STATUS_BANK:
            self.vram_enabled = bool(value & 0x80)
            self.video_on = not bool(value & 0x40)
            self.rtc_enabled = bool(value & 0x20)
            self.columns_80 = not bool(value & 0x10)
            self.bank = value & 0x0F     # stored only; paging is v2 [C]

    def tick(self, tstates: int) -> None:
        """Placeholder for future FDC/DMA/PIC devices; no side effects yet."""
        return None
