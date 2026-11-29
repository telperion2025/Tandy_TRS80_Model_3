#!/usr/bin/env python3
"""Cycle-level video wait regression for Model III and Model 4.

The real ROMs turn DISWAIT on during cold boot, so the whole boot path now
runs with raster-aware WAIT states.  These tests pin the underlying rule
without booting a ROM: a VRAM M-cycle sampled during the displayed part of a
line holds until horizontal retrace; non-VRAM cycles, vertical retrace and
DISWAIT=0 do not wait.  The expected counts are taken from the trs80gp 2.5.8
Model III bus trace fitted in 2026-11.  [C]

Usage:
    python3 -m tests.test_video_timing
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from machine.model3 import Model3, load_rom  # noqa: E402
from machine.model4 import Model4            # noqa: E402
from state import capture, restore           # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    if not ok:
        FAILURES.append(f"{name}: got {got!r}, want {want!r}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name} -> {got!r}")
    if not ok:
        raise AssertionError(f"{name}: got {got!r}, want {want!r}")


def load_write_loop(machine, addr=0x4000):
    """LD (HL),$20; INC HL; JP 4003 (with a dummy LD HL at the start)."""
    prog = [0x21, 0x00, 0x3C,       # LD HL,$3C00 (not executed below)
            0x36, 0x20,             # LD (HL),$20
            0x23,                   # INC HL
            0xC3, 0x03, 0x40]       # JP $4003
    for i, b in enumerate(prog):
        machine.bus.write(addr + i, b)
    machine.cpu.pc = addr + 3
    machine.cpu.h = 0x3C
    machine.cpu.l = 0x00


def load_program(machine, prog, addr=0x4000):
    for i, b in enumerate(prog):
        machine.bus.write(addr + i, b)
    machine.cpu.pc = addr


def test_model3_raster():
    print("Model III raster wait states:")
    rom = load_rom(os.path.join(ROOT, "roms", "model3.rom.b64"))
    m = Model3(rom)
    load_write_loop(m)
    m.bus.diswait = True

    # Start at phase 67 so the write's T2 WAIT sample lands at phase 75.
    # Displayed line => hold until phase 104, i.e. 29 waits.
    m._t = 128 + 67
    ts = m.step()
    check("displayed VRAM write waits 29 T", ts, 39)
    check("write reports 29 waits", m.bus.last_wait_states, 29)
    check("non-VRAM INC HL has no waits", m.step(), 6)
    check("non-VRAM JP has no waits", m.step(), 10)
    check("next write waits to retrace", m.step(), 112)

    # The TRM also lists the last four lines of each 12-line character block
    # as BLANK*.  trs80gp 2.5.8 bus traces keep WAITing through those lines,
    # so the fitted law deliberately has no separate CG-blank gate.  [C]
    m.bus.last_wait_states = 0
    displayed = m.bus.video_wait_states(0x3C00, True, 75)
    m.bus.last_wait_states = 0
    cg_blank = m.bus.video_wait_states(0x3C00, True, 8 * 128 + 75)
    check("CG blank lines wait like displayed lines",
          (displayed, cg_blank), (29, 29))

    # Same WAIT-sample phase in an undisplayed row: no hold.
    m.cpu.pc = 0x4003
    m.cpu.h, m.cpu.l = 0x3C, 0x10
    m._t = 200 * 128 + 67
    check("vertical retrace has no waits", m.step(), 10)

    # DISWAIT is the raw port 0xEC bit; 0 disables the wait generator.
    m.bus.diswait = False
    m.cpu.pc = 0x4003
    m.cpu.h, m.cpu.l = 0x3C, 0x20
    m._t = 128 + 67
    check("DISWAIT=0 has no waits", m.step(), 10)

    # Indexed (IX+d) memory cycles begin five address-calculation T-states
    # after the displacement read; the WAIT sample must see that later phase.
    m.bus.diswait = True
    load_program(m, [0xDD, 0x7E, 0x00])
    m.cpu.ix = 0x3C00
    m._t = 128 + 50                 # sample at phase 67 => 37 waits
    check("indexed VRAM read waits 37 T", m.step(), 56)
    check("indexed read reports 37 waits", m.bus.last_wait_states, 37)

    # LD (IX+d),n overlaps three of those cycles with its immediate read;
    # its write still samples at T18 and keeps the documented 19-T base.
    load_program(m, [0xDD, 0x36, 0x00, 0x20])
    m.cpu.ix = 0x3C00
    m._t = 128 + 50
    check("indexed VRAM write waits 37 T", m.step(), 56)

    # DDCB is 4+4+3+3+2 before the operand read (sample T18), then one
    # internal T before the write.  BIT has the same trailing T but no write.
    load_program(m, [0xDD, 0xCB, 0x00, 0x00])
    m.cpu.ix = 0x3C00
    m._t = 128 + 50
    check("DDCB write form waits 37 T", m.step(), 60)
    check("DDCB write reports 37 waits", m.bus.last_wait_states, 37)

    load_program(m, [0xDD, 0xCB, 0x00, 0x46])
    m.cpu.ix = 0x3C00
    m._t = 128 + 50
    check("DDCB BIT form is 20 T base", m.step(), 57)


def test_model4_raster():
    print("Model 4 raster wait states:")
    rom = load_rom(os.path.join(ROOT, "roms", "model4.rom.b64"))
    m = Model4(rom)
    m.bus.diswait = True
    load_write_loop(m)

    # Map 0 keeps the Model III VRAM window.
    m._t = 128 + 67
    check("map 0 VRAM waits like Model III", m.step(), 39)

    # Map 2 exposes the two 1K pages at $F800-$FFFF; they are video too.
    m.bus.opreg = 2
    m.cpu.pc = 0x4003
    m.cpu.h, m.cpu.l = 0xF8, 0x00
    m._t = 128 + 67
    check("map 2 VRAM waits too", m.step(), 39)

    # Map 3 has no shared video window, so the same phase is unconstrained.
    m.bus.opreg = 3
    m.cpu.pc = 0x4003
    m.cpu.h, m.cpu.l = 0xF8, 0x00
    m._t = 128 + 67
    check("map 3 has no VRAM waits", m.step(), 10)

    # FAST doubles both the raster period and the hblank boundary.  A save
    # state stores the raw FAST latch, so restore must recompute the derived
    # timing before any more video accesses are stepped.
    m.bus.port_out(0xEC, 0x20 | 0x40)   # waits enabled + FAST
    snapshot = capture(m)
    restored = Model4(rom)
    restore(restored, snapshot)
    check("FAST line period restored", restored.bus.video_t_per_line, 256)
    check("FAST hblank boundary restored", restored.bus.video_hblank_start, 208)
    restored.bus.diswait = True
    restored.bus.opreg = 0          # capture happened while map 3 was active
    load_write_loop(restored)
    restored.cpu.h, restored.cpu.l = 0x3C, 0x00
    restored._t = 256 + 163          # sample phase 171 => 37 waits
    check("FAST VRAM write waits 37 T", restored.step(), 47)


def main():
    test_model3_raster()
    test_model4_raster()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAILURE(S):")
        for line in FAILURES:
            print(f"  {line}")
        return 1
    print("\nALL VIDEO TIMING CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
