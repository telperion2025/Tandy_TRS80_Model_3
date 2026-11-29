#!/usr/bin/env python3
"""Headless acceptance for the curses frontend helpers."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import curses                                      # noqa: E402

from ui.curses_frontend import curses_key_to_trs, render_lines  # noqa: E402
from ui.frontend import FrontendController          # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


def test_keys():
    print("curses key mapping:")
    check("printable characters use ROM shift tables",
          curses_key_to_trs(ord('A'), 4) == ('A', False) and
          curses_key_to_trs(ord('a'), 4) == ('A', True))
    check("Enter maps to the TRS ENTER key",
          curses_key_to_trs(10, 4) == ('ENTER', False))
    check("arrows and F-keys map to matrix keys",
          curses_key_to_trs(curses.KEY_LEFT, 4) == ('LEFT', False) and
          curses_key_to_trs(curses.KEY_F1, 4) == ('F1', False))
    check("Ctrl-C is not a matrix key (it quits the frontend)",
          curses_key_to_trs(3, 4) is None)


def test_render():
    print("curses screen rendering:")
    for model in (1, 2, 3, 4):
        controller = FrontendController(model=model, boot=False)
        controller.run_frames(20 if model != 1 else 5)
        lines = render_lines(controller, 26, 80)
        check(f"model {model} fills the terminal grid",
              len(lines) == 26 and all(len(line) == 79 for line in lines))
        check(f"model {model} shows status and key help",
              f"Model" in lines[-2] and "quit" in lines[-1],
              repr(lines[-2][-40:]))
    controller = FrontendController(
        model=4, rom_path=os.path.join(ROOT, "roms",
                                       "model4-synthetic.rom.b64"),
        boot=False)
    controller.run_frames(100)
    lines = render_lines(controller, 26, 80)
    check("Model 4 80x24 text reaches the curses renderer",
          any("SYNTHETIC ROM" in line for line in lines[:-2]))
    controller = FrontendController(model=2)
    lines = render_lines(controller, 26, 80)
    check("Model II 80x24 text reaches the curses renderer",
          any("MODEL 2 SYNTHETIC DISK" in line for line in lines[:-2]))


TESTS = {"keys": test_keys, "render": test_render}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    names = list(TESTS) if not argv else argv
    unknown = [name for name in names if name not in TESTS]
    if unknown:
        print("unknown test(s): " + ", ".join(unknown))
        print("choose from: " + ", ".join(TESTS))
        return 2
    for name in names:
        TESTS[name]()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print("  " + failure)
        return 1
    print("\nALL CURSES FRONTEND CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
