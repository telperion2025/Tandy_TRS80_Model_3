#!/usr/bin/env python3
"""Stage M2-5 acceptance: Model II through the shared frontend controller."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.spec import PORT_STATUS_BANK              # noqa: E402
from ui.frontend import FrontendController            # noqa: E402
from ui.keymap import char_to_trs, normalise_model    # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def test_controller():
    print("Model II frontend controller:")
    c = FrontendController(model="m2")
    check("m2 normalises to model 2", c.model == 2)
    check("synthetic ROM boots to banner",
          "MODEL 2 SYNTHETIC DISK" in c.screen_text())
    check("synthetic disk mounted", c.machine.bus.fdc is not None)
    check("status names the machine", "Model II" in c.status(), c.status())
    check("status shows 80x24", "80x24" in c.status())

    check("A maps to serial key A", char_to_trs("A", "m2") == ("A", False))
    c.press_key("A")
    check("frontend key press injects serial code",
          c.keyboard.code_for("A") == 0xC1)
    check("keyboard IRQ latched by frontend press", c.machine.bus.keyboard_irq)

    c.machine.bus.port_out(PORT_STATUS_BANK, 0x90)
    check("40-column view via shared controller",
          len(c.screen_text_32().splitlines()[0]) == 40)

    check("no cassette sound on Model II", c.sound_events() == [])
    try:
        c.load_cas("/nonexistent.cas")
    except ValueError as exc:
        check("cassette load rejected", "no cassette port" in str(exc))
    else:
        check("cassette load rejected", False, "no exception")


def test_normalise():
    print("Model II key aliases:")
    for alias in ("2", "m2", "model2", "model ii"):
        check(f"{alias!r} normalises", normalise_model(alias) == 2)


TESTS = {"controller": test_controller, "aliases": test_normalise}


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
    print("\nALL MODEL II FRONTEND CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
