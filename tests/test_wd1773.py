#!/usr/bin/env python3
"""Focused WD1773 timing and wiring acceptance checks.

The WD1773 shares the WD1793 register/command law, but at 1 MHz its r=3 step
is 30 ms (not 40 ms) and its Type II/III E settle is 30 ms (not 15 ms).
These checks exercise both controllers directly and through their buses, and
confirm the Model III constants, INTRQ law and precomp/NOT_READY behaviour
are unchanged.  [C per WD177X data sheet, cross-checked with MAME and xtrs]

Usage:
    PYTHONDONTWRITEBYTECODE=1 python3 tests/test_wd1773.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from machine.bus import Model3Bus                   # noqa: E402
from machine.disk import make_jv3                   # noqa: E402
from machine.fdc import (                           # noqa: E402
    DELAY_15MS_CYCLES, HEAD_LOAD_CYCLES, NOT_READY,
    STEP_CYCLES, WD1773, WD1793,
)
from machine.model4 import Model4Bus                 # noqa: E402

EMPTY_ROM = bytes(0x3800)
FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def sample_disk():
    return make_jv3({(0, 1): bytes((i * 7) & 0xFF for i in range(256))})


def test_model3_constants_unchanged():
    print("Model III FD1793 constants (unchanged):")
    check("STEP_CYCLES global", STEP_CYCLES == (6_000, 12_000, 20_000, 40_000),
          str(STEP_CYCLES))
    check("HEAD_LOAD_CYCLES global", HEAD_LOAD_CYCLES == 30_000,
          str(HEAD_LOAD_CYCLES))
    check("DELAY_15MS_CYCLES global", DELAY_15MS_CYCLES == 15_000,
          str(DELAY_15MS_CYCLES))
    check("WD1793.step_cycles", WD1793.step_cycles == STEP_CYCLES,
          str(WD1793.step_cycles))
    check("WD1793.head_load_cycles", WD1793.head_load_cycles == 30_000,
          str(WD1793.head_load_cycles))
    check("WD1793.settle_cycles", WD1793.settle_cycles == 15_000,
          str(WD1793.settle_cycles))


def test_bus_controller_classes():
    print("Controller class per bus:")
    m3 = Model3Bus(EMPTY_ROM, fdc=True)
    m4 = Model4Bus(EMPTY_ROM, fdc=True)
    check("Model3Bus builds WD1793", type(m3.fdc) is WD1793,
          type(m3.fdc).__name__)
    check("Model4Bus builds WD1773", type(m4.fdc) is WD1773,
          type(m4.fdc).__name__)
    check("Model3Bus.attach_fdc builds WD1793",
          type(Model3Bus(EMPTY_ROM).attach_fdc()) is WD1793)
    check("Model4Bus.attach_fdc builds WD1773",
          type(Model4Bus(EMPTY_ROM).attach_fdc()) is WD1773)


def test_step_timing():
    print("Type I step timings (r = 3):")
    for klass, expected in ((WD1793, 40_000), (WD1773, 30_024)):
        fdc = klass()
        fdc.command(0x13)             # Seek, r=3, no verify, no head load
        delay = fdc._pending['delay'] if fdc._pending else None
        check(f"{klass.__name__} r=3 step delay", delay == expected,
              f"{delay} vs {expected}")
        fdc = klass()
        fdc.command(0x1B)             # Seek, r=3, head load (V settle)
        delay = fdc._pending['delay'] if fdc._pending else None
        check(f"{klass.__name__} r=3 + head load", delay == expected + 30_000,
              f"{delay} vs {expected + 30_000}")
    check("WD1773 step_r3 is 30 ms", WD1773.step_cycles[3] == 30_000,
          str(WD1773.step_cycles))
    check("WD1773 commit/recovery is 24 cycles",
          WD1773.command_commit_cycles == 24 and
          WD1793.command_commit_cycles == 0)
    check("WD1793 step_r3 stays 40 ms", WD1793.step_cycles[3] == 40_000,
          str(WD1793.step_cycles))


def test_settle_timing():
    print("Type II/III E settle timings:")
    for klass, expected in ((WD1793, 15_000), (WD1773, 30_000)):
        for cmd, label in ((0x84, "Read Sector"), (0xC4, "Read Address")):
            fdc = klass()
            fdc.attach(0, sample_disk())
            fdc.select(0x81)          # MFM, drive 0 selected
            fdc._physical[0] = 0
            fdc.track = 0
            fdc.sector = 1
            fdc.command(cmd)          # E = 1
            delay = fdc._pending['delay'] if fdc._pending else None
            check(f"{klass.__name__} {label} E settle",
                  delay == 1_000 + expected,
                  f"{delay} vs {1_000 + expected}")
    check("WD1773 head-load settle stays 30 ms",
          WD1773.head_load_cycles == WD1793.head_load_cycles == 30_000)


def test_intrq_cleared():
    print("INTRQ command law (shared):")
    for klass in (WD1793, WD1773):
        fdc = klass()
        fdc._set_intrq(True)
        check(f"{klass.__name__} INTRQ raised", fdc.intrq)
        fdc.status_read()
        check(f"{klass.__name__} status read clears INTRQ", not fdc.intrq)
        fdc._set_intrq(True)
        fdc.command(0xD0)             # Force Interrupt
        check(f"{klass.__name__} command write clears INTRQ", not fdc.intrq)


def test_precomp_and_not_ready():
    print("Precomp latch vs NOT_READY:")
    for bus_type, klass in ((Model3Bus, WD1793), (Model4Bus, WD1773)):
        bus = bus_type(EMPTY_ROM, fdc=True)
        bus.mount_disk(0, sample_disk())
        name = klass.__name__
        bus.port_out(0xF4, 0x01)      # drive 0 selected, precomp off
        before = bus.fdc.status() & NOT_READY
        bus.port_out(0xF4, 0x21)      # drive 0 selected, precomp on
        after = bus.fdc.status() & NOT_READY
        check(f"{name} selected drive stays ready when precomp changes",
              before == 0 and after == 0, f"{before:#x} -> {after:#x}")
        check(f"{name} precomp bit latched", bus.fdc.precomp)
        bus.port_out(0xF4, 0x00)      # no drive selected
        before = bus.fdc.status() & NOT_READY
        bus.port_out(0xF4, 0x20)      # precomp on, still no drive selected
        after = bus.fdc.status() & NOT_READY
        check(f"{name} unselected drive stays not-ready on precomp change",
              before == NOT_READY and after == NOT_READY,
              f"{before:#x} -> {after:#x}")


def test_model3_bus_smoke():
    print("Model III bus smoke (shared command law unchanged):")
    bus = Model3Bus(EMPTY_ROM, fdc=True)
    bus.fdc.index_period = 10_000
    bus.fdc.index_width = 500
    payload = bytes((i * 7) & 0xFF for i in range(256))
    bus.mount_disk(0, make_jv3({(0, 1): payload}))
    bus.port_out(0xF4, 0x81)          # MFM, drive 0
    bus.port_out(0xF1, 0)             # track register
    bus.port_out(0xF2, 1)             # sector register
    bus.port_out(0xF0, 0x80)          # Read Sector
    bus.tick(5_000)
    data = bytes(bus.port_in(0xF3) for _ in range(256))
    check("Model III WD1793 sector read", data == payload,
          data[:8].hex())
    bus.tick(500)
    check("Model III WD1793 INTRQ after read", bus.fdc.intrq)


TESTS = {
    "constants": test_model3_constants_unchanged,
    "bus": test_bus_controller_classes,
    "model3": test_model3_bus_smoke,
    "step": test_step_timing,
    "settle": test_settle_timing,
    "intrq": test_intrq_cleared,
    "precomp": test_precomp_and_not_ready,
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    names = argv or sorted(TESTS)
    for name in names:
        TESTS[name]()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print(f"  {failure}")
        return 1
    print("\nALL WD1773 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
