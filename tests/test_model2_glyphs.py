#!/usr/bin/env python3
"""Model II character-generator semantics acceptance."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.machine import Model2                       # noqa: E402
from model2.spec import PORT_STATUS_BANK                # noqa: E402
from model2.video import (                              # noqa: E402
    FORM_GLYPHS, decode_cell_m2, is_reverse,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def test_forms_table():
    print("Model II forms glyph table:")
    check("32 low control glyphs are defined", len(FORM_GLYPHS) == 32,
          str(len(FORM_GLYPHS)))
    check("all low control glyphs decode", all(
        decode_cell_m2(code) == FORM_GLYPHS[code]
        for code in range(0x00, 0x20)
    ))
    check("corners keep their arms", [decode_cell_m2(c) for c in range(4)]
          == ['┏', '┓', '┛', '┗'])
    check("ascii remains ascii", decode_cell_m2(0x41) == 'A')
    check("unknown control still blanks", decode_cell_m2(0x7F) == ' ')


def test_reverse_mirror():
    print("Model II reverse-video mirror:")
    check("D7 is reverse, not glyph data",
          all(decode_cell_m2(code | 0x80) == decode_cell_m2(code)
              and is_reverse(code | 0x80)
              and not is_reverse(code)
              for code in range(0x00, 0x20)))
    check("reverse A stays A", decode_cell_m2(0xC1) == 'A')

    m = Model2(b'')
    m.bus.port_out(PORT_STATUS_BANK, 0x80)
    base = m.video.display_origin
    m.bus.vram[base] = 0x80              # reverse forms glyph 0
    m.bus.vram[base + 1] = 0x00          # plain forms glyph 0
    m.bus.vram[base + 2] = 0xC1          # reverse A
    check("screen keeps the glyph, not the reverse bit",
          m.video.screen_text().splitlines()[0][:3] == '┏┏A')
    mask = m.video.reverse_mask()[0]
    check("forms reverse mask is per cell",
          mask[:3] == [True, False, True], str(mask[:3]))


TESTS = {"forms": test_forms_table, "reverse": test_reverse_mirror}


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
    print("\nALL MODEL II GLYPH CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
