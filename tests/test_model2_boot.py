#!/usr/bin/env python3
"""Stage M2-3 acceptance: synthetic boot strap -> disk -> screen banner."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.machine import Model2                        # noqa: E402
from model2.spec import ROM_SIZE                         # noqa: E402
from model2.synthetic import (                           # noqa: E402
    BOOT_ROM, MODEL2_BOOT_SECTOR, SYNTHETIC_BANNER,
    SYNTHETIC_LISTING, make_synthetic_boot_disk,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def test_artifacts():
    print("Model II synthetic artifacts:")
    check("2K boot strap", len(BOOT_ROM) == ROM_SIZE, str(len(BOOT_ROM)))
    check("128-byte boot sector", len(MODEL2_BOOT_SECTOR) == 128,
          str(len(MODEL2_BOOT_SECTOR)))


def test_boot():
    print("Model II synthetic boot:")
    m = Model2(BOOT_ROM, fdc=True)
    m.mount_disk(0, make_synthetic_boot_disk())
    screen = ''
    for frame in range(5):
        m.run_frames(1)
        screen = m.video.screen_text()
        if SYNTHETIC_BANNER.decode() in screen:
            break
    check("ROM banks itself out", not m.bus.rom_enabled)
    check("boot sector maps VRAM in", m.bus.vram_enabled)
    check("banner rendered", SYNTHETIC_BANNER.decode() in screen,
          repr(screen.splitlines()[0] if screen else ''))
    check("synthetic directory rendered", SYNTHETIC_LISTING.decode() in screen,
          repr(screen.splitlines()[1] if screen else ''))


TESTS = {"artifacts": test_artifacts, "boot": test_boot}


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
    print("\nALL MODEL II BOOT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
