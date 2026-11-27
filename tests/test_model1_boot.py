#!/usr/bin/env python3
"""Model I boot tests: both ROMs come up to BASIC READY.

Level I (1977, 4K ROM):
    READY (no memory prompt -- Level I uses all fitted RAM)
    >PRINT 9  ->  9

Level II (12K v1.3 ROM):
    MEM SIZE?   (ENTER)
    R/S L2 BASIC
    READY
    >PRINT 9  ->  9

Both drive the *real* ROMs through the shared Stage 0 Z80 core; the Model I
bus (OR-of-rows keyboard decode, active-high EI interrupt latch, 0xFF
unmapped) is exercised end-to-end by the ROM's own scan, video driver and
expression evaluator.

Keyboard timing note [C]: the ROM key scan is polled and change-detected
against the 0x4036 rollover table with a debounce that needs ~3 frames
per scripted key hold (2-frame holds dropped keys; see machine.py).

Usage:
    python3 -m tests.test_model1_boot
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from model1 import Model1, load_rom          # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")


def here():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def new_machine(which):
    rom = load_rom(os.path.join(here(), "roms", f"model1_{which}.rom.b64"))
    return Model1(rom)


def frames(m, n):
    for _ in range(n):
        m.run_frames(1)


def tap(m, key, hold=3, gap=2):
    m.keyboard.press(key)
    frames(m, hold)
    m.keyboard.release(key)
    frames(m, gap)


def test_level1_boot():
    print("Level I (1977) boot:")
    m = new_machine("level1")
    frames(m, 40)                    # cold start: RAM scan + READY
    txt = m.video.screen_text()
    check("READY shown", "READY" in txt, repr(txt[:60]))
    check("no memory-size prompt (Level I)", "SIZE" not in txt, repr(txt[:60]))
    # Level I immediate-mode PRINT: expression eval through the 4K ROM.
    m.type_line("PRINT 9")
    frames(m, 25)
    txt = m.video.screen_text()
    check("PRINT 9 prints the value", " 9" in txt, repr(txt[-60:]))
    check("PRINT 9 no error", "WHAT" not in txt and "SORRY" not in txt,
          repr(txt[-60:]))
    check("PRINT 9 back at READY", txt.endswith("READY\n>_"), repr(txt[-30:]))
    return m


def test_level2_boot():
    print("Level II boot:")
    m = new_machine("level2")
    frames(m, 40)                    # cold start: RAM scan + MEM SIZE?
    txt = m.video.screen_text()
    check("MEM SIZE? prompt", "MEM SIZE?" in txt, repr(txt[:60]))
    tap(m, "ENTER")                  # empty answer = all fitted RAM
    frames(m, 80)
    txt = m.video.screen_text()
    check("banner printed", "R/S L2 BASIC" in txt, repr(txt[:120]))
    check("READY shown", "READY" in txt, repr(txt[:120]))
    # Level II expression eval: the same EVAL/FRMEVL lineage as the Model
    # III; this is the Model I regression for the CCF/DAA/LD(nn),HL class
    # of core bugs.
    m.type_line("PRINT 9")
    frames(m, 30)
    txt = m.video.screen_text()
    check("PRINT 9 prints the value", " 9" in txt, repr(txt[-60:]))
    check("PRINT 9 no error", "ERROR" not in txt, repr(txt[-60:]))
    check("PRINT 9 back at READY", txt.endswith("READY\n>_"), repr(txt[-30:]))


def test_keyboard_or_decode():
    """Model I KYBD hardware: OR of every selected row, pressed = SET bit,
    row 7 via address bit 7 (both shifts). [C per xtrs kb_mem_value]"""
    print("keyboard OR decode:")
    m = new_machine("level1")
    kb = m.keyboard
    kb.press('A')                    # row 0, bit 1
    kb.press('P')                    # row 2, bit 0
    bus = m.bus
    check("single row read", bus.read(0x3801) == 0x02, hex(bus.read(0x3801)))
    check("second row read", bus.read(0x3804) == 0x01, hex(bus.read(0x3804)))
    check("OR of two rows", bus.read(0x3805) == 0x03, hex(bus.read(0x3805)))
    check("no row selected reads 0", bus.read(0x3800) == 0x00,
          hex(bus.read(0x3800)))
    kb.release('A'); kb.release('P')
    kb.press('LSHIFT')
    check("shift row via bit 7", bus.read(0x3880) == 0x01,
          hex(bus.read(0x3880)))
    check("shift ORs into row 0 read", bus.read(0x3881) == 0x01,
          hex(bus.read(0x3881)))


def test_interrupt_latch():
    """EI interrupt latch: ACTIVE HIGH status, ack-on-read of the timer
    bit, mask gates the INT line (all opposite to the Model III)."""
    print("interrupt latch:")
    m = new_machine("level1")
    bus = m.bus
    bus.irq_mask = 0x00
    bus.irq_latch = bus.TIMER_BIT | bus.DISK_BIT
    check("status reads active-high", bus.read(0x37E0) == 0xC0,
          hex(bus.read(0x37E0)))
    check("read acks timer bit", bus.irq_latch == bus.DISK_BIT,
          hex(bus.irq_latch))
    check("second read shows disk only", bus.read(0x37E2) == 0x40,
          hex(bus.read(0x37E2)))
    # INT line follows latch & mask (the scheduler recomputes per step):
    bus.irq_latch = bus.TIMER_BIT
    m.cpu.int_line = bool(bus.irq_latch & bus.irq_mask)
    check("masked source holds INT low", m.cpu.int_line is False)
    bus.irq_mask = 0x80
    m.cpu.int_line = bool(bus.irq_latch & bus.irq_mask)
    check("unmasked source asserts INT", m.cpu.int_line is True)


if __name__ == "__main__":
    test_level1_boot()
    test_level2_boot()
    test_keyboard_or_decode()
    test_interrupt_latch()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for f in FAILURES:
            print("  -", f)
        sys.exit(1)
    print("ALL MODEL I BOOT TESTS PASSED")
