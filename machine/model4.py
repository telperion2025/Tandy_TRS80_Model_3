"""TRS-80 Model 4 machine: Model III bus plus the Model 4 option register.

M4-1 is deliberately conservative: in map 0 the machine is the already
validated Model III bus (14K ROM, 1K video page at ``0x3C00``, same keyboard
and cassette), so the existing Model III ROM suite must boot and run with no
behavioural changes.  Model 4 differences are layered on top:

* port ``0x84`` OPREG, with maps 0-3 and the 80-column/page bits;
* a second 1K video page and the 2K map-2 window at ``0xF800``;
* the port ``0xEC`` FAST bit and its ``0xFF`` mirror;
* 4 MHz gate-array clock and 30/60 Hz RTC constants (wired in M4-2; M4-1
  keeps the Model III compatibility clock so unchanged tests still pass).

The ROM is 14K (8K + 4K + 2K), not 16K; TRSDOS 6 boots with
``OUT (0x84),0x86``, which selects map 2 and removes the ROM from the address
space.  See ``docs/trs80-model-4/port-tables.md`` for the TRM extraction.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from z80 import Z80                    # noqa: E402
from machine.bus import Model3Bus      # noqa: E402
from machine.fdc import WD1773         # noqa: E402
from machine.keyboard import Keyboard  # noqa: E402
from machine.video import Video        # noqa: E402
from machine.model3 import Model3, load_rom as load_model3_rom  # noqa: E402

# M4-1 runs the Model III-compatible clock so the unchanged Stage 1-5 suite
# sees exactly its familiar 40550 T/frame and 25 Hz key-scan cadence.  Port
# 0xEC bit 6 switches to the gate-array 4 MHz clock (T_PER_FRAME_FAST and
# T_PER_RTC_FAST); that path is exercised by M4-2.  [C/S]
CPU_HZ_SLOW = 2_027_500                # 10.1376 MHz master / 5
FRAME_HZ = 50
T_PER_FRAME_SLOW = CPU_HZ_SLOW // FRAME_HZ  # 40550
RTC_HZ_SLOW = 25
T_PER_RTC_SLOW = CPU_HZ_SLOW // RTC_HZ_SLOW  # 81100

CPU_HZ_FAST = 4_055_040                # 20.2752 MHz master / 5
T_PER_FRAME_FAST = CPU_HZ_FAST // FRAME_HZ  # 81100
RTC_HZ_FAST = 60
T_PER_RTC_FAST = CPU_HZ_FAST // RTC_HZ_FAST  # 67584

CPU_HZ = CPU_HZ_SLOW
T_PER_FRAME = T_PER_FRAME_SLOW

ROM_SIZE = 0x3800


class Model4Bus(Model3Bus):
    """Model 4 address space and OPREG/mode-latch emulation."""

    # The Model 4 FDC is a WD1773: 30 ms step r=3 and 30 ms E/V settle.
    fdc_class = WD1773

    def __init__(self, rom: bytes, ram_size: int = 0x10000,
                 fdc: bool = False):
        assert len(rom) == ROM_SIZE, "Model 4 ROM must be exactly 14K"
        # The parent's 48K-at-0x4000 RAM array is replaced by one absolute
        # 64K/128K array; maps 1-3 expose its low half at 0x0000.  ``ram``
        # remains a view based at 0x4000 so unchanged Model III helpers that
        # index ``bus.ram[addr - 0x4000]`` still see the expected bytes.
        # Keyboard, interrupts, cassette, printer and FDC state are inherited.
        super().__init__(rom, 0x4000, fdc=fdc)
        self.memory = bytearray(ram_size)
        self.ram = memoryview(self.memory)[0x4000:]
        # 128K machines have a second physical 64K bank.  Bank-copy commands
        # from OPREG bits 4-6 move 32K halves between it and self.memory.
        self.bank_ram = bytearray(0x10000) if ram_size >= 0x20000 else None
        # 2K of video RAM, presented as two active 1K pages in maps 0/1 and
        # as one contiguous 2K window in map 2.  ``self.vram`` remains the
        # active 1K page so the existing Model III Video helpers and Tk draw
        # path keep working in compatibility mode.
        self.vram_pages = [bytearray(0x400), bytearray(0x400)]
        self.vram = self.vram_pages[0]
        self.opreg = 0x00
        self.crtc_select = 0
        self.crtc_regs = {}
        self.sounder = False
        self.fast = False
        self._sync_video_timing()

    # ------------------------------------------------------------ OPREG bits
    @property
    def map_sel(self) -> int:
        return self.opreg & 0x03

    @property
    def video_page(self) -> int:
        return (self.opreg >> 7) & 1

    @property
    def width_80(self) -> bool:
        return bool(self.opreg & 0x04)

    @property
    def inverse_video(self) -> bool:
        return bool(self.opreg & 0x08)

    def _sync_video_page(self) -> None:
        self.vram = self.vram_pages[self.video_page]

    def _sync_video_timing(self) -> None:
        """FAST doubles the CPU clock, so raster phases double in T-states."""
        scale = 2 if self.fast else 1
        self.video_t_per_line = 128 * scale
        self.video_hblank_start = 104 * scale
        self.video_frame_tstates = (T_PER_FRAME_FAST if self.fast
                                    else T_PER_FRAME_SLOW)

    def _is_video_address(self, addr: int) -> bool:
        selected = self.map_sel
        if selected in (0, 1):
            return 0x3C00 <= addr < 0x4000
        if selected == 2:
            return 0xF800 <= addr <= 0xFFFF
        return False                    # map 3 has no shared video window

    def _apply_banking(self, old: int, new: int) -> None:
        """Implement xtrs's 32K page-copy commands (M4-2 groundwork)."""
        if self.bank_ram is None or (new & 0x70) == (old & 0x70):
            return
        command = (new >> 4) & 0x07
        if command not in (0x02, 0x03, 0x06, 0x07):
            return                     # no copy for disabled/undefined codes
        # SRCPAGE selects a 32K half of the *upper* physical 64K bank;
        # DESPAGE selects a 32K half of the *lower* 64K address bank. [C]
        src = 0x0000 if not (new & 0x10) else 0x8000
        dst = 0x8000 if not (new & 0x40) else 0x0000
        self.memory[dst:dst + 0x8000] = self.bank_ram[src:src + 0x8000]

    # -------------------------------------------------------------- memory
    def _read_active_vram(self, offset: int) -> int:
        return self.vram_pages[self.video_page][offset & 0x3FF]

    def _write_active_vram(self, offset: int, value: int) -> None:
        self.vram_pages[self.video_page][offset & 0x3FF] = value & 0xFF

    def read(self, addr: int) -> int:
        addr &= 0xFFFF
        selected = self.map_sel
        if selected == 0:
            # Compatibility mode: the validated Model III memory law, over
            # absolute physical memory with the relative ``ram`` view intact.
            if addr < 0x37E8:
                return self.rom[addr]
            if addr in (0x37E8, 0x37E9):
                return self.printer_status
            if addr < 0x3800:
                return self.rom[addr]
            if addr < 0x3C00:
                return self._read_keyboard(addr)
            if addr < 0x4000:
                return self._read_active_vram(addr - 0x3C00)
            return self.memory[addr]
        if selected == 1:
            if addr < 0x3800:
                return self.memory[addr]
            if addr < 0x3C00:
                return self._read_keyboard(addr)
            if addr < 0x4000:
                return self._read_active_vram(addr - 0x3C00)
            return self.memory[addr]
        if selected == 2:
            if addr < 0xF400:
                return self.memory[addr]
            if addr < 0xF800:
                return self._read_keyboard(addr)
            offset = addr - 0xF800
            return self.vram_pages[offset >> 10][offset & 0x3FF]
        return self.memory[addr]

    def write(self, addr: int, value: int) -> None:
        addr &= 0xFFFF
        value &= 0xFF
        selected = self.map_sel
        if selected == 0:
            if addr < 0x3C00:
                return                  # ROM and keyboard are read-only
            if addr < 0x4000:
                self._write_active_vram(addr - 0x3C00, value)
                return
            self.memory[addr] = value
            return
        if selected == 1:
            if addr < 0x3800:
                self.memory[addr] = value
            elif addr < 0x3C00:
                return                 # keyboard is read-only
            elif addr < 0x4000:
                self._write_active_vram(addr - 0x3C00, value)
            else:
                self.memory[addr] = value
            return
        if selected == 2:
            if addr < 0xF400:
                self.memory[addr] = value
            elif addr >= 0xF800:
                offset = addr - 0xF800
                self.vram_pages[offset >> 10][offset & 0x3FF] = value
            return
        self.memory[addr] = value

    # ---------------------------------------------------------------- I/O
    def port_in(self, port: int) -> int:
        port &= 0xFF
        value = super().port_in(port)
        if port == 0xFF and self.fast:
            value |= 0x40               # CPU FAST mirror [C per TRM]
        return value

    def port_out(self, port: int, value: int) -> None:
        port &= 0xFF
        value &= 0xFF
        if 0x84 <= port <= 0x87:
            old = self.opreg
            self.opreg = value
            self._sync_video_page()
            self._apply_banking(old, value)
            return
        if 0x88 <= port <= 0x8B:
            # 6845-family CRTC: even = register select, odd = data write.
            if port & 1:
                self.crtc_regs[self.crtc_select & 0x1F] = value
            else:
                self.crtc_select = value
            return
        if 0x90 <= port <= 0x93:
            self.sounder = bool(value & 1)
            return
        if port == 0xEC:
            super().port_out(port, value)
            self.fast = bool(value & 0x40)
            self._sync_video_timing()
            return
        super().port_out(port, value)


class Model4(Model3):
    """A complete bootable Model 4 (64K, 50 Hz, gate-array timing)."""

    CPU_HZ = CPU_HZ_SLOW
    FRAME_HZ = FRAME_HZ
    T_PER_FRAME = T_PER_FRAME_SLOW

    def __init__(self, rom: bytes, ram_size: int = 0x10000,
                 fdc: bool = False):
        self.bus = Model4Bus(rom, ram_size, fdc=fdc)
        self.keyboard = Keyboard()
        self.bus.keyboard = self.keyboard
        self.video = Video(self.bus)
        self.cpu = Z80(self.bus)
        self.cpu.pc = 0x0000
        self.cpu.sp = 0x43FF
        self._t = 0
        self._next_rtc = self.rtc_period
        self._vram_waits = 0

    @property
    def fast_clock(self) -> bool:
        return bool(self.bus.fast)

    @property
    def cpu_hz(self) -> int:
        return CPU_HZ_FAST if self.fast_clock else CPU_HZ_SLOW

    @property
    def rtc_period(self) -> int:
        return T_PER_RTC_FAST if self.fast_clock else T_PER_RTC_SLOW

    @property
    def frame_tstates(self) -> int:
        return T_PER_FRAME_FAST if self.fast_clock else T_PER_FRAME_SLOW

    # ------------------------------------------------------------ stepping
    def step(self) -> int:
        """One instruction with Model 4 clock/RTC scheduling."""
        while self._t >= self._next_rtc:
            self.bus.rtc_pending = True
            self.bus._update_irq()
            self._next_rtc += self.rtc_period
        self.bus.cas_tick(self._t)
        irq = self.bus.irq_status & self.bus.irq_mask
        self.cpu.int_line = bool(irq & 0xFF)
        self.cpu.nmi_line = self.bus.take_nmi()
        self.bus.t = self._t
        self.bus.last_wait_states = 0
        ts = self.cpu.step()
        self._vram_waits += self.bus.last_wait_states
        self._t += ts
        self.bus.cassette.stamp(self._t)
        self.bus.tick(ts)
        return ts

    def run_frames(self, frames: int) -> None:
        for _ in range(frames):
            self.run_tstates(self.frame_tstates)


def load_rom(path: str) -> bytes:
    """Load the shared 14K Model III/4 ROM image (raw or base64)."""
    return load_model3_rom(path)
