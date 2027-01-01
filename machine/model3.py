# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""The Model III machine: CPU + bus + keyboard + video + scheduler.

Clock: the Model III CPU is a Z80 running at 2.0275 MHz nominal (the TRM
rates it 2.03 MHz; trs80gp uses 2.0275 MHz, derived from the 10.1376 MHz
master / 5).  One 'frame' here is 1/50 s of CPU time (40550 T-states) --
the machine is sold in both 60 Hz (row counter 22) and 50 Hz (row counter
26) variants; we model a 50 Hz machine, so the RTC interrupt fires at
25 Hz (TRM p. 18). [C]

The scheduler is deliberately simple: run the CPU in T-state chunks,
raise the RTC interrupt every 81100 T-states (25 Hz), and let the harness
press keys between chunks.  Video waits are cycle-level: the Z80 core
reports each memory M-cycle's WAIT-sample T-state and the bus holds VRAM
accesses until the fitted BLANK* boundary (h-retrace or undisplayed rows).
Port 0xEC bit 5 enables the generator; clearing it disables waits.  This is
fitted to trs80gp 2.5.8 bus traces, not a gate-level CRT model.  [C]

Usage:
    m = Model3(rom_bytes)                 # diskless by default
    m.run_frames(5)
    print(m.video.screen_text())

    m = Model3(rom_bytes, fdc=True)       # optional Stage 4 disk hardware
    m.mount_disk(0, image)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from z80 import Z80          # noqa: E402
from machine.bus import Model3Bus        # noqa: E402
from machine.keyboard import Keyboard, SHIFTED_KEY, typing_key  # noqa: E402
from machine.video import Video         # noqa: E402

CPU_HZ = 2_027_500          # 10.1376 MHz master / 5
FRAME_HZ = 50
T_PER_FRAME = CPU_HZ // FRAME_HZ        # 40550
RTC_HZ = 25                 # VDRV/2 on a 50 Hz machine
T_PER_RTC = CPU_HZ // RTC_HZ            # 81100
VIDEO_WAIT_TS = None        # kept for callers; waits are raster-driven now


class Model3:
    """A complete bootable Model III (48K, 50 Hz)."""

    def __init__(self, rom: bytes, ram_size: int = 0xC000,
                 fdc: bool = False):
        self.bus = Model3Bus(rom, ram_size, fdc=fdc)
        self.keyboard = Keyboard()
        self.bus.keyboard = self.keyboard
        self.video = Video(self.bus)
        self.cpu = Z80(self.bus)
        # Power-on: the real Z80 comes up with PC=0x0000; the Model III
        # ROM begins with the cold-start checksum-and-init sequence.
        self.cpu.pc = 0x0000
        self.cpu.sp = 0x43FF          # ROM sets its own; benign default
        self._t = 0                  # T-states since power-on
        self._next_rtc = T_PER_RTC
        self._vram_waits = 0         # cumulative video-wait diagnostics

    # ------------------------------------------------------- Stage 4 wiring
    def attach_fdc(self):
        """Fit the optional WD1793.  A bare Model3 stays diskless."""
        return self.bus.attach_fdc()

    def mount_disk(self, drive: int, image) -> None:
        """Mount a :class:`machine.disk.FloppyImage` (installs the FDC)."""
        self.bus.mount_disk(drive, image)

    # ------------------------------------------------------------ stepping
    def step(self) -> int:
        """One instruction, plus RTC scheduling.  Returns T-states spent."""
        if self._t >= self._next_rtc:
            self.bus.rtc_pending = True
            self.bus._update_irq()      # latch bit 2 into the status reg
            self._next_rtc += T_PER_RTC
        # Cassette scheduler tick: scripted tape transitions are delivered
        # here (between instructions) so they can assert the (masked)
        # cassette interrupt bits in time for the RST 38H dispatch --
        # the Model III's 1500-baud read is interrupt-driven.  [C]
        self.bus.cas_tick(self._t)
        # The INT line asserts when a latched source is enabled in the mask.
        irq = self.bus.irq_status & self.bus.irq_mask
        self.cpu.int_line = bool(irq & 0xFF)
        # FDC INTRQ is edge-triggered into NMI once port E4 bit 7 is set.
        # Consume the edge before the instruction so the core can vector
        # through 0x0066 on this boundary, exactly as the ROM's boot loader
        # expects after its final DRQ at 0x34F7.  [C]
        self.cpu.nmi_line = self.bus.take_nmi()
        # Cassette port timing: IN 0xFF uses the instruction-start T;
        # OUT data values are queued by the core during the step and
        # stamped below with the end-of-instruction T (same scheme as
        # the Model I; see model1/cassette.py).
        self.bus.t = self._t
        self.bus.last_wait_states = 0
        ts = self.cpu.step()
        self._vram_waits += self.bus.last_wait_states
        self._t += ts
        self.bus.cassette.stamp(self._t)
        self.bus.tick(ts)
        return ts

    def run_tstates(self, tstates: int) -> None:
        target = self._t + tstates
        while self._t < target:
            self.step()

    def run_frames(self, frames: int) -> None:
        for _ in range(frames):
            self.run_tstates(T_PER_FRAME)

    # ------------------------------------------------------------ typing
    def type_line(self, text: str, settle_frames: int = 2) -> None:
        """Type text as if at the keyboard, ENTER at the end.

        The ROM's key scan runs from the 25 Hz RTC interrupt, so a key
        must be held across at least one interrupt-driven sweep: one
        20 ms frame straddles two 40 ms interrupt periods and can fall
        entirely inside the *gap* between sweeps (observed: with 1-frame
        holds the ROM silently dropped keystrokes and QINLIN saw an
        empty line).  Two frames per hold guarantees a sweep sees it --
        still what a fast human typist looks like to the machine.
        SHIFT is held alongside keys that need it.  [C]
        """
        for ch in text:
            key, shift = typing_key(ch)
            if ch == ' ':
                key = 'SPACE'
            if shift:
                self.keyboard.press('LSHIFT')
            self.keyboard.press(key)
            self.run_frames(2)
            self.keyboard.release(key)
            if shift:
                self.keyboard.release('LSHIFT')
            self.run_frames(2)
        self.keyboard.press('ENTER')
        self.run_frames(settle_frames)
        self.keyboard.release('ENTER')
        self.run_frames(settle_frames)


# Keys typed with SHIFT on the Model III (uppercase is unshifted on the
# real machine's ASCII layout; punctuation differs from a PC keyboard).
# Empirically recovered from the real Rev C ROM's shift table 2026-11-27
# (probe: hold LSHIFT + each key at READY, read the echo) -- note in
# particular that '"' is SHIFT+2 and SHIFT+@ is a BACKTICK, the opposite
# of what the old two-entry guess assumed.  [C]
KEYBOARD_SHIFTED = SHIFTED_KEY   # kept for callers/tests that import it here


def load_rom(path: str) -> bytes:
    """Load the ROM; accepts raw binary or the repo's base64 form."""
    with open(path, 'rb') as f:
        data = f.read()
    if len(data) != 0x3800:
        # base64 form? decode and retry
        import base64
        try:
            rom = base64.b64decode(b''.join(data.split()))
            if len(rom) == 0x3800:
                return rom
        except Exception:
            pass
        raise ValueError("ROM must be 14K (raw or base64)")
    return data


# Stage 5: versioned save states (explicit fields, no ROM bytes in snapshot).
from state import attach as _attach_state  # noqa: E402
_attach_state(Model3)
