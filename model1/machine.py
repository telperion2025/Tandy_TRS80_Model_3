# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""The Model I machine: CPU + bus + keyboard + video + scheduler.

Clock: the Model I runs its Z80 at 1.774080 MHz [C].  One 'frame' here is
1/60 s of CPU time (29568 T-states) -- the video is a 60 Hz NTSC-derived
raster.  The only emulated interrupt source is the Expansion Interface
timer bit, which ticks at 40 Hz (44352 T-states; xtrs TIMER_HZ_1=40): the
scheduler raises the latch bit, and the INT line is asserted while
`latch & mask` is nonzero -- note the Model I latch is ACTIVE HIGH and a
latch read acknowledges the timer bit (the Model III, in contrast, has an
active-low status port and a separate RTC acknowledge port).  [C]

The keyboard is POLLED, not interrupt-driven: the ROM's device dispatcher
calls the keyboard driver (Level II: KBDDRV at 0x03E3) from its input
loops, so a scripted key needs to be held across a poll -- two frames per
hold, as on the Model III (the change-detect against the 0x4036 rollover
table plus the ROM's debounce means 1-frame holds can fall between
polls).  [C]

Usage:
    m = Model1(level2_rom)
    m.run_frames(5)
    print(m.video.screen_text())

    # With an Expansion Interface and a mounted JV1 disk:
    m = Model1(level2_rom, ei=True)
    m.bus.mount_disk(0, image)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from z80 import Z80                      # noqa: E402
from model1.bus import Model1Bus        # noqa: E402
from model1.keyboard import Keyboard, KEYBOARD_SHIFTED, typing_key  # noqa: E402
from model1.video import Video          # noqa: E402

CPU_HZ = 1_774_080
FRAME_HZ = 60
T_PER_FRAME = CPU_HZ // FRAME_HZ        # 29568
TIMER_HZ = 40                           # EI clock interrupt source
T_PER_TIMER = CPU_HZ // TIMER_HZ        # 44352


class Model1:
    """A bootable TRS-80 Model I (1977 base machine, 16K RAM default)."""

    def __init__(self, rom: bytes, ram_size: int = 0x4000,
                 ei: bool = False, uart: bool = True, clock: bool = True):
        self.bus = Model1Bus(rom, ram_size)
        if ei:
            self.bus.attach_expansion_interface(uart=uart, clock=clock)
        self.keyboard = Keyboard()
        self.bus.keyboard = self.keyboard
        self.video = Video(self.bus)
        self.cpu = Z80(self.bus)
        # Power-on: the Z80 comes up at PC=0x0000; the Model I ROM starts
        # with the cold-start RAM test and initialisation.
        self.cpu.pc = 0x0000
        self.cpu.sp = 0x41FF          # ROM sets its own; benign default
        self._t = 0                  # T-states since power-on
        self._next_timer = T_PER_TIMER

    # ------------------------------------------------------------ stepping
    def step(self) -> int:
        """One instruction, plus timer + cassette-port scheduling.  Returns
        T-states consumed."""
        if self._t >= self._next_timer:
            # EI timer tick: set the latch bit (active high).  The INT line
            # follows latch & mask; a latch read (0x37E0-3) acknowledges.
            self.bus.irq_latch |= self.bus.TIMER_BIT
            self._next_timer += T_PER_TIMER
        irq = self.bus.irq_latch & self.bus.irq_mask
        self.cpu.int_line = bool(irq & 0xFF)
        # The cassette port reads use the T at the START of the instruction
        # (bus.t is the machine clock for IN 0xFF); OUT values are queued by
        # the core during the step and stamped below with the END T.
        self.bus.t = self._t
        ts = self.cpu.step()
        self._t += ts
        self.bus.cassette.stamp(self._t)
        # EI FDC and clock run from the same CPU T-states; with no EI the
        # bus short-circuits this, so diskless behaviour is unchanged.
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

        The ROM's keyboard driver is polled from the input loops, and its
        change-detect against the rollover table plus debounce means a
        key held for a single 16.7 ms frame can fall between polls (same
        class of problem as the Model III's interrupt-driven scan).  The
        Level II debounce loop needs ~3 frames per hold -- at 2 frames it
        dropped keystrokes (observed: "PRINT" echoed as "PRIN"). [C]
        """
        for ch in text:
            key, shift = typing_key(ch)
            if ch == ' ':
                key = 'SPACE'
            if shift:
                self.keyboard.press('LSHIFT')
            self.keyboard.press(key)
            self.run_frames(3)
            self.keyboard.release(key)
            if shift:
                self.keyboard.release('LSHIFT')
            self.run_frames(2)
        self.keyboard.press('ENTER')
        self.run_frames(settle_frames)
        self.keyboard.release('ENTER')
        self.run_frames(settle_frames)


def load_rom(path: str) -> bytes:
    """Load a Model I ROM; accepts raw binary or the repo's base64 form.

    Accepts the 4K Level I image or the 12K Level II image.
    """
    with open(path, 'rb') as f:
        data = f.read()
    if len(data) in (0x1000, 0x3000):
        return data
    import base64
    try:
        rom = base64.b64decode(b''.join(data.split()))
        if len(rom) in (0x1000, 0x3000):
            return rom
    except Exception:
        pass
    raise ValueError("Model I ROM must be 4K (Level I) or 12K (Level II), "
                     "raw or base64")


# Stage 5: versioned save states (explicit fields, no ROM bytes in snapshot).
from state import attach as _attach_state  # noqa: E402
_attach_state(Model1)
