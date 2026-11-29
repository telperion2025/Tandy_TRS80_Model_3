#!/usr/bin/env python3
"""Model III Stage 3 BASIC regression tests (real Rev C ROM).

These drive the *actual* ROM interpreter, not a Python reimplementation:
expressions with precedence, floating division and functions, a FOR/NEXT
loop, string concatenation with CHR$, and the two video-RAM landmarks from
the stage definition:

    POKE 15360,n : PRINT PEEK(15360)     (0x3C00 is video RAM)
    10 FOR I=128 TO 191:POKE 15360+I-128,I:NEXT I : RUN

The graphics program is the Model III manual's "show all 64 graphics
characters" loop.  `machine.video.graphics_rows()` is checked against the
documented 2x3 bit layout for every code, so Stage 3 exercises all 64
semigraphics patterns rather than just the VRAM byte values.

Usage:
    python3 -m tests.test_stage3_basic
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machine import Model3, load_rom                 # noqa: E402
from machine.video import graphics_rows              # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def new_machine():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return Model3(load_rom(os.path.join(here, "roms", "model3.rom.b64")))


def frames(m, n):
    for _ in range(n):
        m.run_frames(1)


def boot_to_ready(m):
    """Cold boot through Cass?/Memory Size? to the READY prompt."""
    n = 0
    while "Cass?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
        n += 1
    check("boot reaches Cass?", "Cass?" in m.video.screen_text())
    m.keyboard.press("ENTER")
    frames(m, 4)
    m.keyboard.release("ENTER")
    frames(m, 4)
    n = 0
    while "Memory Size?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
        n += 1
    check("boot reaches Memory Size?", "Memory Size?" in m.video.screen_text())
    m.keyboard.press("ENTER")
    frames(m, 4)
    m.keyboard.release("ENTER")
    frames(m, 4)
    n = 0
    while "READY" not in m.video.screen_text() and n < 500:
        frames(m, 1)
        n += 1
    check("boot reaches READY", "READY" in m.video.screen_text(),
          repr(m.video.screen_text()[-40:]))


def command(m, line, wait=40):
    """Type a BASIC statement and let the ROM execute it."""
    m.type_line(line)
    frames(m, wait)
    txt = m.video.screen_text()
    check(f"{line} has no BASIC error", "Error" not in txt and "?SN" not in txt,
          repr(txt[-80:]))
    return txt


def printed_value(m):
    """The value printed by the last PRINT, before READY / the next prompt."""
    lines = [ln.rstrip() for ln in m.video.screen_text().splitlines()
             if ln.strip()]
    if (len(lines) >= 3 and lines[-2].strip() == "READY"
            and lines[-1].lstrip().startswith(">")):
        return lines[-3].strip()
    return ""


def check_print(m, line, expected):
    command(m, line)
    got = printed_value(m)
    check(f"{line} -> {expected}", got == expected, repr(got))


def test_expressions_and_functions():
    print("BASIC expressions and functions:")
    m = new_machine()
    boot_to_ready(m)
    command(m, "CLS")
    check_print(m, "PRINT 2+3*4", "14")          # precedence
    check_print(m, "PRINT (2+3)*4", "20")        # parentheses
    check_print(m, "PRINT 10/4", "2.5")          # floating-point division
    check_print(m, "PRINT INT(7/2)", "3")
    check_print(m, "PRINT ABS(-5)", "5")
    check_print(m, "PRINT SQR(144)", "12")
    check_print(m, 'PRINT LEN("HELLO")', "5")


def test_loops_and_strings():
    print("BASIC loop and string handling:")
    m = new_machine()
    boot_to_ready(m)
    command(m, "CLS")
    check_print(m, "S=0:FOR I=1 TO 10:S=S+I:NEXT I:PRINT S", "55")
    check_print(m, 'A$="ABC":B$=A$+CHR$(68):PRINT B$', "ABCD")


def test_peek_poke_vram():
    print("PEEK/POKE of video RAM at 15360 (0x3C00):")
    m = new_machine()
    boot_to_ready(m)
    command(m, "CLS")
    command(m, "POKE 15360,65")
    check("POKE writes VRAM byte 0", m.bus.vram[0] == 65 and
          m.bus.read(0x3C00) == 65, hex(m.bus.vram[0]))
    check_print(m, "PRINT PEEK(15360)", "65")

    command(m, "POKE 15360,191")
    check("POKE of a graphics code sticks", m.bus.vram[0] == 191,
          hex(m.bus.vram[0]))
    check_print(m, "PRINT PEEK(15360)", "191")

    command(m, "POKE 15361,66")
    check("upper-left two cells hold both POKEd bytes before the next echo",
          list(m.bus.vram[:2]) == [191, 66],
          str(list(m.bus.vram[:2])))
    check_print(m, "PRINT PEEK(15361)", "66")


def test_all_64_graphics_codes():
    print("64-character graphics program:")
    m = new_machine()
    boot_to_ready(m)
    command(m, "CLS")
    command(m, "10 FOR I=128 TO 191:POKE 15360+I-128,I:NEXT I")
    command(m, "RUN", wait=120)
    codes = list(m.bus.vram[:64])
    check("ROM program wrote codes 128-191 into the top row",
          codes == list(range(128, 192)),
          " ".join(str(c) for c in codes[:8]) + "...")

    # Documented squot layout: bit 0/1 top pair, 2/3 middle pair,
    # 4/5 bottom pair.  Check every pattern, not just the endpoints.
    expected = []
    for code in range(128, 192):
        mask = code - 128
        expected.append((
            (bool(mask & 1), bool(mask & 2)),
            (bool(mask & 4), bool(mask & 8)),
            (bool(mask & 16), bool(mask & 32)),
        ))
    got = [graphics_rows(code) for code in range(128, 192)]
    check("all 64 graphics codes decode to the right 2x3 pattern",
          got == expected)
    check("code 128 is blank", not any(s for row in graphics_rows(128)
                                       for s in row))
    check("code 191 lights all six squots",
          all(s for row in graphics_rows(191) for s in row))
    check("code 149 lights the left column only",
          graphics_rows(149) == ((True, False), (True, False), (True, False)),
          str(graphics_rows(149)))

    check("blank, partial and full patterns are distinct",
          graphics_rows(128) != graphics_rows(149) != graphics_rows(191))


def main():
    for test in (test_expressions_and_functions, test_loops_and_strings,
                 test_peek_poke_vram, test_all_64_graphics_codes):
        test()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print("  -", failure)
        return 1
    print("ALL MODEL III STAGE 3 BASIC TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
