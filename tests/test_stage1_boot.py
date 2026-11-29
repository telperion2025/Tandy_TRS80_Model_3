#!/usr/bin/env python3
"""Stage 1 boot tests: ROM comes up to the BASIC READY prompt.

These drive the *real* Model III ROM through the full cold-boot path:

    Cass?  (cassette check; no FDC stubbed beyond the 0xFF probe)
      ENTER
    Memory Size?
      ENTER  (empty answer = use all fitted RAM)
    Radio Shack Model III Basic
    (c) '80 Tandy
    READY
    >

plus the line-editor echo (QINLIN types into the buffer at BUFPNT and
echoes through the video driver) and a CLS round-trip.

Keyboard timing note [S]: the ROM's key scan detects *changes* against a
per-row state table (KEYDWN at 0x33F8, 1/50 s debounce), so a scripted key
must be held across at least one interrupt-driven sweep to register.  We
hold each key for 20 frames (~0.4 s at 2.0275 MHz / 50 Hz) and release for
8, which is comfortably inside the window without triggering the ROM's
auto-repeat path.

Known-good as of this writing: boot, prompt flow, line echo, CLS.
Known-broken (tracked for Stage 2, not asserted here): numeric expressions
in statements, e.g. "PRINT 9" -> ?SN Error, which points at a remaining
core bug in the FPA/eval path (DAA or an undocumented flag).  [S]

Usage:
    python3 -m tests.test_stage1_boot     (or: pytest tests/)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machine import Model3, load_rom  # noqa: E402

FAILURES = []
HOLD = 20      # frames a scripted key stays down (see timing note above)
GAP = 8        # frames between keys


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def new_machine():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    rom = load_rom(os.path.join(here, "roms", "model3.rom.b64"))
    return Model3(rom)


def frames(m, n):
    for _ in range(n):
        m.run_tstates(40550)      # one 50 Hz video frame of T-states


def tap(m, key, hold=HOLD, gap=GAP):
    m.keyboard.press(key)
    frames(m, hold)
    m.keyboard.release(key)
    frames(m, gap)


def boot_to_ready():
    """Cold boot through Cass?/Memory Size? to the READY prompt.

    Returns (machine, frames_used)."""
    m = new_machine()
    n = 0
    while "Cass?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
        n += 1
    check("boot reaches Cass? prompt", "Cass?" in m.video.screen_text(),
          f"(frame {n})")
    tap(m, "ENTER")
    n += HOLD + GAP
    txt = m.video.screen_text()
    check("Memory Size? prompt appears", "Memory Size?" in txt, repr(txt[:80]))
    tap(m, "ENTER")
    n += HOLD + GAP
    # The ROM memory-tests all fitted RAM (MEMTST walk from 0x4400 up to
    # the top), then SCRTCH zeroes the BASIC work area and prints the
    # banner; that takes a few seconds of machine time (~100 frames in
    # this build), so wait for READY rather than a fixed frame count. [S]
    while "READY" not in m.video.screen_text() and n < 400:
        frames(m, 1)
        n += 1
    return m, n


def test_boot_to_ready():
    print("boot to READY:")
    m, _ = boot_to_ready()
    txt = m.video.screen_text()
    check("banner printed", "Radio Shack Model III Basic" in txt, repr(txt[:120]))
    check("copyright line", "(c) '80 Tandy" in txt, repr(txt[:160]))
    check("READY shown", "READY" in txt, repr(txt))
    return m


def test_line_editor_echo():
    print("line editor echo:")
    m = test_boot_to_ready()
    for ch in "HELLO":
        tap(m, ch)
    txt = m.video.screen_text()
    check("typed line echoes on screen", "HELLO" in txt, repr(txt[-80:]))


def test_cls_command():
    print("CLS command executes:")
    m = test_boot_to_ready()
    # Fill the screen with some text first so CLS has something to clear.
    for ch in "REM XYZZY":
        tap(m, "SPACE" if ch == " " else ch)
    check("fill text visible", "XYZZY" in m.video.screen_text(), "")
    tap(m, "ENTER")
    frames(m, 30)
    for ch in "CLS":
        tap(m, ch)
    tap(m, "ENTER")
    frames(m, 60)
    txt = m.video.screen_text()
    check("CLS clears screen", "XYZZY" not in txt and "READY" in txt,
          repr(txt[:120]))
    check("CLS gave no error", "Error" not in txt, repr(txt[:120]))


def test_print_numeric():
    """PRINT with a numeric argument: exercises CHRGTR classification,
    EVAL/FRMEVL, FIN and the FRMPRN path end-to-end. This was the
    ?SN Error regression of the 2026-11-27 code review (CCF bug)."""
    print("PRINT 9 executes:")
    m = test_boot_to_ready()
    for ch in "PRINT":
        tap(m, ch)
    tap(m, "SPACE")
    tap(m, "9")
    tap(m, "ENTER")
    frames(m, 80)
    txt = m.video.screen_text()
    check("PRINT 9 prints the value", " 9" in txt, repr(txt[-40:]))
    check("PRINT 9 gives no error", "Error" not in txt, repr(txt[-40:]))
    check("PRINT 9 back at READY", txt.endswith("READY\n>"), repr(txt[-30:]))


if __name__ == "__main__":
    test_boot_to_ready()
    test_line_editor_echo()
    test_cls_command()
    test_print_numeric()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for f in FAILURES:
            print("  -", f)
        sys.exit(1)
    print("ALL STAGE 1 BOOT TESTS PASSED")
