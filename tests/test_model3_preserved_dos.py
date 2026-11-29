#!/usr/bin/env python3
"""Model III preserved DOS acceptance: boot and harmless command on real media.

These tests exercise the committed preserved Model III system disks through the
existing ``Model3`` + WD1793 + ``machine.disk.load_image`` path using the real
Rev C ROM.  Images are development references committed under the repository
ROM/disk-image policy; no proprietary bytes are embedded in this test.
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from machine import Model3, load_rom  # noqa: E402
from machine.disk import load_image   # noqa: E402

ROM = load_rom(os.path.join(ROOT, "roms", "model3.rom.b64"))
DISK_DIR = os.path.join(ROOT, "disks")

IMAGES = {
    "trsdos-1.3-model3.dmk": {
        "sha256": "e3b191b45852e802b38d9140f291254c223d0154f6e8af71a47ee42ad16e1fa4",
        "size": 256016,
    },
    "ldos-5.3.1-model3.dmk": {
        "sha256": "779149f68124713f479c5c95f3bed5a28475fbdddddb507a268c66113c8c51d8",
        "size": 261136,
    },
    "newdos80-2.0-model3.dmk": {
        "sha256": "902fbbc2795ee1953d818fbf7b962d0176b0b0acef87479ed98820279376dc9f",
        "size": 512016,
    },
    "dosplus-3.5-model3.dmk": {
        "sha256": "93c5af2841fae5b9c3bc612a5528691a4fc396b5a3d8cd9d1ee842f1dc1fa336",
        "size": 261136,
    },
}

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


def disk_path(name):
    return os.path.join(DISK_DIR, name)


def disk_bytes(name):
    with open(disk_path(name), "rb") as fh:
        return fh.read()


def make_machine(name):
    m = Model3(ROM, fdc=True)
    # Time-compress rotation only; command timings and port law are unchanged.
    m.bus.fdc.index_period = 10_000
    m.bus.fdc.index_width = 500
    m.mount_disk(0, load_image(disk_path(name)))
    return m


def wait_for_text(m, needles, frames=1200):
    needles = tuple(needles)
    for _ in range(frames):
        m.run_frames(1)
        screen = m.video.screen_text()
        if all(n in screen for n in needles):
            return screen
    return m.video.screen_text()


def wait_for_prompt_after(m, anchor, prompt, frames=1200):
    """Wait for prompt to appear after anchor text in the screen."""
    for _ in range(frames):
        m.run_frames(1)
        screen = m.video.screen_text()
        pos = screen.find(anchor)
        if pos >= 0 and prompt in screen[pos + len(anchor):]:
            return screen
    return m.video.screen_text()


def test_committed_image_hashes():
    print("committed Model III DOS image hashes:")
    for name, meta in IMAGES.items():
        data = disk_bytes(name)
        digest = hashlib.sha256(data).hexdigest()
        check(f"{name} sha256", digest == meta["sha256"], digest)
        check(f"{name} size", len(data) == meta["size"], str(len(data)))


def test_trsdos_13_boot_and_dir():
    print("TRSDOS 1.3 preserved boot:")
    m = make_machine("trsdos-1.3-model3.dmk")
    screen = wait_for_text(m, ("Enter Date (MM/DD/YY)?",), frames=400)
    check("TRSDOS 1.3 reaches date prompt",
          "Enter Date (MM/DD/YY)?" in screen, repr(screen[-120:]))

    m.type_line("01/01/80", settle_frames=2)
    screen = wait_for_text(m, ("Enter Time (HH:MM:SS)?",), frames=400)
    check("TRSDOS 1.3 reaches time prompt",
          "Enter Time (HH:MM:SS)?" in screen, repr(screen[-120:]))

    m.type_line("12:00:00", settle_frames=2)
    screen = wait_for_text(m, ("TRSDOS Ready",), frames=700)
    check("TRSDOS 1.3 reaches ready prompt",
          "TRSDOS Ready" in screen, repr(screen[-160:]))

    m.run_frames(30)
    m.type_line("DIR", settle_frames=3)
    screen = wait_for_text(m, ("Free Granules",), frames=1200)
    screen = wait_for_prompt_after(m, "Free Granules", "TRSDOS Ready", frames=1000)
    tail = screen[screen.find("Free Granules"):]
    check("TRSDOS 1.3 DIR lists disk",
          "Free Granules" in screen and "LPC/CMD" in screen,
          repr(screen[-220:]))
    check("TRSDOS 1.3 returns to ready after DIR",
          "TRSDOS Ready" in tail.splitlines()[-1] or
          "TRSDOS Ready" in tail.splitlines()[-2] if len(tail.splitlines()) > 1 else False,
          repr(screen[-120:]))


def test_ldos_531_boot_and_dir():
    print("LDOS 5.3.1 preserved boot:")
    m = make_machine("ldos-5.3.1-model3.dmk")
    screen = wait_for_text(m, ("Date ?",), frames=400)
    check("LDOS 5.3.1 reaches date prompt", "Date ?" in screen,
          repr(screen[-120:]))

    m.type_line("01/01/80", settle_frames=2)
    screen = wait_for_text(m, ("Time ?",), frames=500)
    check("LDOS 5.3.1 reaches time prompt", "Time ?" in screen,
          repr(screen[-120:]))

    m.type_line("12:00:00", settle_frames=2)
    screen = wait_for_text(m, ("LDOS Ready",), frames=800)
    check("LDOS 5.3.1 reaches ready prompt", "LDOS Ready" in screen,
          repr(screen[-160:]))

    m.type_line("DIR", settle_frames=2)
    screen = wait_for_text(m, ("KSM/FLT",), frames=1500)
    check("LDOS 5.3.1 DIR lists disk",
          "CONV/CMD" in screen and "KSM/FLT" in screen,
          repr(screen[-220:]))
    # LDOS DIR pauses for page/continuation on this disk; ENTER advances it.
    # The test validates the harmless command produced directory output.


def test_newdos80_20_boot_and_dir():
    print("NEWDOS/80 2.0 preserved boot:")
    m = make_machine("newdos80-2.0-model3.dmk")
    screen = wait_for_text(m, ("NEWDOS/80 READY",), frames=400)
    check("NEWDOS/80 2.0 reaches ready prompt",
          "NEWDOS/80 READY" in screen, repr(screen[-160:]))

    m.type_line("DIR", settle_frames=2)
    screen = wait_for_text(m, ("DRIVE   0", "NEWDOS/80 READY"), frames=800)
    check("NEWDOS/80 2.0 DIR lists disk",
          "DRIVE   0" in screen and "NEWDOS/80 READY" in screen,
          repr(screen[-220:]))
    check("NEWDOS/80 2.0 returns to ready after DIR",
          screen.rstrip().endswith("NEWDOS/80 READY"), repr(screen[-120:]))


def test_dosplus_35_boot_and_dir():
    print("DOSPLUS 3.5 preserved boot:")
    m = make_machine("dosplus-3.5-model3.dmk")
    screen = wait_for_text(m, ("Date:",), frames=400)
    check("DOSPLUS 3.5 reaches date prompt", "Date:" in screen,
          repr(screen[-120:]))

    m.type_line("01/01/80", settle_frames=2)
    screen = wait_for_text(m, ("Time:",), frames=500)
    check("DOSPLUS 3.5 reaches time prompt", "Time:" in screen,
          repr(screen[-120:]))

    m.type_line("12:00:00", settle_frames=2)
    screen = wait_for_text(m, ("DOS PLUS",), frames=800)
    check("DOSPLUS 3.5 reaches command prompt",
          "DOS PLUS" in screen and screen.rstrip().endswith("_"),
          repr(screen[-160:]))

    m.type_line("DIR", settle_frames=2)
    screen = wait_for_text(m, ("EDAS/PAT",), frames=1500)
    screen = wait_for_prompt_after(m, "EDAS/PAT", "DOS PLUS", frames=800)
    check("DOSPLUS 3.5 DIR lists disk",
          "DO/DVR" in screen and "EDAS/PAT" in screen, repr(screen[-220:]))
    tail_lines = screen.splitlines()[-4:]
    check("DOSPLUS 3.5 returns to command prompt after DIR",
          any("DOS PLUS" in ln for ln in tail_lines) or
          screen.rstrip().endswith("_"),
          repr(screen[-120:]))


TESTS = {
    "hashes": test_committed_image_hashes,
    "trsdos13": test_trsdos_13_boot_and_dir,
    "ldos531": test_ldos_531_boot_and_dir,
    "newdos80": test_newdos80_20_boot_and_dir,
    "dosplus35": test_dosplus_35_boot_and_dir,
}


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
    print("\nALL MODEL III PRESERVED DOS CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
