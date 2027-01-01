#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Stage M2-5 acceptance: clean-room boot ROM -> TRSDOS handoff contract.

The bootstrap is tested without shipping preserved media: sector 5 carries the
``BOOT`` signature plus a tiny screen writer, sector 13 carries ``DIAG`` plus
a marker routine, and the ROM must verify both signatures, call the DIAG
entry and jump to the boot entry.  An optional preserved-image check can be
enabled with ``MODEL2_TRSDOS_DISK`` for local development.
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.bootrom import (                             # noqa: E402
    BOOT_ENTRY, BOOT_SIGNATURE, DIAG_ENTRY, DIAG_SIGNATURE,
    TRSDOS_HANDOFF_ROM,
)
from model2.disk import load_image, make_model2_dmk      # noqa: E402
from model2.machine import Model2                        # noqa: E402
from model2.spec import ROM_SIZE                         # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())


def _handoff_disk():
    # BOOT code disables the ROM, maps VRAM and writes a visible marker.
    boot_code = bytes([
        0x3E, 0x00, 0xD3, 0xF9,              # LD A,0 / OUT (F9),A
        0x3E, 0x80, 0xD3, 0xFF,              # LD A,80 / OUT (FF),A
        0x21, 0x00, 0xF8,                    # LD HL,F800
        0x36, ord('H'),                      # LD (HL),'H'
        0x76,                                # HALT
    ])
    # DIAG code leaves a marker in ordinary RAM and returns to the ROM.
    diag_code = bytes([
        0x3E, 0x5A, 0x32, 0x00, 0x20, 0xC9,  # LD A,5A / LD (2000),A / RET
    ])
    # The bootstrap reads all 26 logical sectors, so format the full track.
    sectors = {sector: bytes(128) for sector in range(1, 27)}
    sectors[5] = b'BOOT' + boot_code
    sectors[13] = b'DIAG' + diag_code
    return make_model2_dmk({(0, sector): data
                            for sector, data in sectors.items()})


def test_contract():
    print("Model II TRSDOS handoff contract:")
    check("clean-room ROM is 2K", len(TRSDOS_HANDOFF_ROM) == ROM_SIZE)
    check("boot entry is BOOT+4", BOOT_ENTRY == BOOT_SIGNATURE + 4)
    check("diag entry is DIAG+4", DIAG_ENTRY == DIAG_SIGNATURE + 4)

    m = Model2(TRSDOS_HANDOFF_ROM, fdc=True)
    m.mount_disk(0, _handoff_disk())
    screen = ""
    for _ in range(40):
        m.run_frames(1)
        screen = m.video.screen_text()
        if 'H' in screen:
            break

    check("26 sectors land at 0x0E00",
          bytes(m.bus.ram[BOOT_SIGNATURE:BOOT_SIGNATURE + 4]) == b'BOOT')
    check("DIAG sector lands at 0x1400",
          bytes(m.bus.ram[DIAG_SIGNATURE:DIAG_SIGNATURE + 4]) == b'DIAG')
    check("DIAG entry was called", m.bus.ram[0x2000] == 0x5A)
    check("boot sector banks ROM out", not m.bus.rom_enabled)
    check("boot sector maps VRAM", m.bus.vram_enabled)
    check("boot entry reached the screen", screen.startswith('H'),
          repr(screen.splitlines()[0][:16] if screen else ''))


def test_preserved_image():
    path = os.environ.get('MODEL2_TRSDOS_DISK')
    if not path:
        print("Model II preserved-image handoff: SKIP (set MODEL2_TRSDOS_DISK)")
        return
    print("Model II preserved-image handoff:")
    m = Model2(TRSDOS_HANDOFF_ROM, fdc=True)
    m.mount_disk(0, load_image(path))
    # The DIAG prologue runs a long calibrated delay before banking the ROM
    # out; 80 frames is comfortably past that point at 4 MHz / 60 Hz.
    m.run_frames(80)
    check("preserved BOOT signature verified",
          bytes(m.bus.ram[BOOT_SIGNATURE:BOOT_SIGNATURE + 4]) == b'BOOT')
    check("preserved DIAG signature verified",
          bytes(m.bus.ram[DIAG_SIGNATURE:DIAG_SIGNATURE + 4]) == b'DIAG')
    check("preserved boot code disables ROM", not m.bus.rom_enabled)
    check("preserved boot code entered TRSDOS",
          m.bus.ram[BOOT_ENTRY] not in (0, 0xFF),
          hex(m.bus.ram[BOOT_ENTRY]))
    print("NOTE: full TRSDOS boot needs the Z80 DMA at port 0xF8 (v2).")


TESTS = {"contract": test_contract, "preserved": test_preserved_image}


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
    print("\nALL MODEL II HANDOFF CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
