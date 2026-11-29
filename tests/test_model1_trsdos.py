#!/usr/bin/env python3
"""Model I preserved TRSDOS 2.3 acceptance on the real Level II ROM.

The stock 12K Level II ROM already contains the disk bootstrap, so no after-
market EI boot ROM is needed.  This test mounts the committed development
reference image through the WD1771 Expansion Interface and checks that the
native DOS reaches ``DOS READY`` and answers a harmless ``DIR`` command.

Usage:
    python3 -m tests.test_model1_trsdos
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model1 import Model1, load_rom                    # noqa: E402
from model1.bus import Model1Bus                       # noqa: E402
from model1.disk import load_image, make_jv1           # noqa: E402
from model1.keyboard import typing_key                 # noqa: E402

ROM = load_rom(os.path.join(ROOT, "roms", "model1_level2.rom.b64"))
DISK = os.path.join(ROOT, "disks", "trsdos-2.3-model1.dmk")
DISK_SHA256 = "85c8c26559500367143a329f266e6b59389b924887dc9bfe8c64ba359342fb45"
DISK_SIZE = 114_256
FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


def slow_type(machine, text):
    """Type with the holds the TRSDOS keyboard scanner needs to see every key."""
    for ch in text:
        key, shift = typing_key(ch)
        if ch == ' ':
            key = 'SPACE'
        if shift:
            machine.keyboard.press('LSHIFT')
        machine.keyboard.press(key)
        machine.run_frames(8)
        machine.keyboard.release(key)
        if shift:
            machine.keyboard.release('LSHIFT')
        machine.run_frames(5)
    machine.keyboard.press('ENTER')
    machine.run_frames(8)
    machine.keyboard.release('ENTER')
    machine.run_frames(5)


def wait_for_text(machine, needle, frames=800):
    for _ in range(frames):
        machine.run_frames(1)
        screen = machine.video.screen_text_32()
        if needle in screen:
            return screen
    return machine.video.screen_text_32()


def wait_for_after(machine, anchor, needle, frames=800):
    for _ in range(frames):
        machine.run_frames(1)
        screen = machine.video.screen_text_32()
        pos = screen.rfind(anchor)
        if pos >= 0 and needle in screen[pos + len(anchor):]:
            return screen
    return machine.video.screen_text_32()


def test_committed_image():
    print("committed Model I TRSDOS image:")
    with open(DISK, "rb") as fh:
        data = fh.read()
    check("trsdos-2.3-model1.dmk sha256",
          hashlib.sha256(data).hexdigest() == DISK_SHA256,
          hashlib.sha256(data).hexdigest())
    check("trsdos-2.3-model1.dmk size", len(data) == DISK_SIZE,
          str(len(data)))


def test_status_bit_command_law():
    """Bit 2 is LOST DATA, not TRACK ZERO, for Type II/III commands."""
    print("WD1771 command-dependent status bit 2:")
    bus = Model1Bus(bytes(0x3000))
    bus.attach_expansion_interface(uart=False, clock=False)
    bus.mount_disk(0, make_jv1({(0, 1): bytes(256)}, tracks=40))
    bus.write(0x37E0, 1)                  # drive 0, head at track 0
    check("Type I reports TRACK ZERO at track 0",
          bus.fdc.status() & 0x04 != 0, hex(bus.fdc.status()))

    bus.write(0x37ED, 0)
    bus.write(0x37EE, 1)
    bus.write(0x37EC, 0x80)               # Type II Read Sector
    bus.fdc.tick(1_001)
    check("Type II clears TRACK ZERO/LOST DATA at track 0",
          bus.fdc._type == 'II' and bus.fdc.status() & 0x04 == 0,
          f"type={bus.fdc._type} status={hex(bus.fdc.status())}")
    bus.fdc.tick(64)


def test_trsdos_23_boot_and_dir():
    print("TRSDOS 2.3 preserved boot:")
    machine = Model1(ROM, ram_size=0x4000, ei=True)
    machine.bus.mount_disk(0, load_image(DISK))
    screen = wait_for_text(machine, "DOS READY")
    check("TRSDOS 2.3 reaches native prompt",
          "TRSDOS - DISK OPERATING SYSTEM - VER 2.3" in screen and
          "DOS READY" in screen, repr(screen[-160:]))

    slow_type(machine, "DIR")
    screen = wait_for_text(machine, "FILE DIRECTORY", frames=1200)
    screen = wait_for_text(machine, "TAPEDISK/CMD", frames=1200)
    screen = wait_for_after(machine, "TAPEDISK/CMD", "DOS READY",
                            frames=1200)
    tail = screen[screen.find("FILE DIRECTORY"):]
    check("TRSDOS 2.3 DIR lists disk",
          "FILE DIRECTORY --- DRIVE 0" in tail and
          "TAPEDISK/CMD" in tail, repr(tail[-300:]))
    check("TRSDOS 2.3 returns to ready after DIR",
          "DOS READY" in tail, repr(tail[-120:]))


TESTS = {
    "image": test_committed_image,
    "status": test_status_bit_command_law,
    "boot": test_trsdos_23_boot_and_dir,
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
    print("\nALL MODEL I TRSDOS CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
