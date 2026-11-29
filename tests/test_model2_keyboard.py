#!/usr/bin/env python3
"""Model II full serial keyboard code-table acceptance."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.keyboard import Keyboard, STATE_CODES, typing_key  # noqa: E402
from ui.frontend import FrontendController                    # noqa: E402
from ui.keymap import char_to_trs, keysym_to_trs              # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def test_code_tables():
    print("Model II keyboard translation tables:")
    kb = Keyboard()
    expected = {
        ("A", "NORMAL"): 0x61,
        ("A", "CAPS"): 0xC1,
        ("A", "SHIFT"): 0x41,
        ("A", "CONTROL"): 0x01,
        ("1", "NORMAL"): 0x31,
        ("1", "CAPS"): 0xB1,
        ("1", "SHIFT"): 0x21,
        ("1", "CONTROL"): 0xA1,
        ("SLASH", "NORMAL"): 0x2F,
        ("SLASH", "SHIFT"): 0x3F,
        ("ENTER", "NORMAL"): 0x0D,
        ("UP", "NORMAL"): 0x1E,
        ("DOWN", "NORMAL"): 0x1F,
        ("F1", "NORMAL"): 0x01,
        ("F2", "NORMAL"): 0x02,
        ("ESC", "NORMAL"): 0x1B,
        ("BACKSPACE", "NORMAL"): 0x08,
        ("TAB", "NORMAL"): 0x09,
    }
    for (key, state), code in expected.items():
        check(f"{key}/{state}", kb.code_for(key, state) == code,
              f"want {code:#04x}, got {kb.code_for(key, state)!r}")
    check("all four tables are populated",
          all(sum(1 for (_key, st) in STATE_CODES if st == state) > 50
              for state in ("NORMAL", "CAPS", "SHIFT", "CONTROL")))
    check("historical bare CAPS alias preserved", kb.code_for("A") == 0xC1)


def test_frontend_states():
    print("Model II frontend keyboard states:")
    check("uppercase letter keeps CAPS alias",
          char_to_trs("A", "m2") == ("A", False))
    check("shifted punctuation selects SHIFT table",
          char_to_trs("!", "m2") == ("ONE", "SHIFT"))
    check("bare punctuation selects NORMAL table",
          char_to_trs(".", "m2") == ("DOT", "NORMAL"))
    check("escape uses Model II ESC key",
          keysym_to_trs("Escape", "m2") == ("ESC", False))
    check("typing key exposes punctuation state",
          typing_key("?") == ("SLASH", "SHIFT"))

    c = FrontendController(model="m2")
    c.press_key("CONTROL")
    c.press_key("A")
    check("CONTROL latch sends control-A",
          c.machine.bus.keyboard_code == 0x01,
          hex(c.machine.bus.keyboard_code))
    c.release_key("A")
    c.release_key("CONTROL")
    c.press_key("A")
    check("bare press returns to CAPS family",
          c.machine.bus.keyboard_code == 0xC1,
          hex(c.machine.bus.keyboard_code))
    c.release_key("A")


TESTS = {"tables": test_code_tables, "frontend": test_frontend_states}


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
    print("\nALL MODEL II KEYBOARD CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
