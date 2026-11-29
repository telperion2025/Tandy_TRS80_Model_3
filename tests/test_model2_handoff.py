#!/usr/bin/env python3
"""Stage M2-5 acceptance: clean-room boot ROM -> TRSDOS handoff contract.

The bootstrap is tested without shipping preserved media: sector 5 carries the
``BOOT`` signature plus a tiny screen writer, sector 13 carries ``DIAG`` plus
a marker routine, and the ROM must verify both signatures, call the DIAG
entry and jump to the boot entry.  An optional preserved-image check can be
enabled with ``MODEL2_TRSDOS_DISK`` for local development.
"""
import base64
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

HANDOFF_ROM_SHA256 = (
    'd3d8c7eb9441bf0c5876615a316ac03cb41d3c4e0bb142bece54a2cff5ae3762'
)

from model2.bootrom import (                             # noqa: E402
    BOOT_ENTRY, BOOT_SIGNATURE, DIAG_ENTRY, DIAG_SIGNATURE,
    TRSDOS_HANDOFF_ROM,
)
from model2.disk import load_image, make_model2_dmk      # noqa: E402
from model2.keyboard import typing_key                   # noqa: E402
from model2.machine import Model2                        # noqa: E402
from model2.spec import (ROM_SIZE, VRAM_BASE, VRAM_DISPLAY_ORIGIN)  # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def _handoff_disk():
    # BOOT code disables the ROM, maps VRAM and writes a visible marker.
    marker = VRAM_BASE + VRAM_DISPLAY_ORIGIN
    boot_code = bytes([
        0x3E, 0x00, 0xD3, 0xF9,              # LD A,0 / OUT (F9),A
        0x3E, 0x80, 0xD3, 0xFF,              # LD A,80 / OUT (FF),A
        0x21, marker & 0xFF, marker >> 8,    # LD HL,FD00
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


def test_committed_rom_hash():
    """Pin the committed base64 artifact so source/asset drift fails CI."""
    print("Model II committed handoff ROM:")
    path = os.path.join(ROOT, 'roms', 'model2-handoff.rom.b64')
    with open(path, encoding='ascii') as handle:
        committed = base64.b64decode(''.join(handle.read().split()),
                                     validate=True)
    digest = hashlib.sha256(committed).hexdigest()
    check("committed handoff ROM sha256", digest == HANDOFF_ROM_SHA256,
          digest)
    check("committed ROM matches model2.bootrom",
          committed == TRSDOS_HANDOFF_ROM)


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


def _trsdos_screen(machine) -> str:
    """Read the prompt through the same renderer used by the frontends."""
    return machine.video.screen_text()


def _send_key(machine, ch: str) -> None:
    """Clock one key and let the CTC interrupt consume it before returning."""
    if ch == '\n':
        name, state = 'ENTER', False
    else:
        name, state = typing_key(ch)
    code = machine.keyboard.code_for(name, state)
    assert code is not None, ch
    machine.keyboard.send_code(code)
    start = machine._t
    while ((machine.bus.keyboard_irq or machine.bus.ctc.interrupt_pending)
           and machine._t - start < 300_000):
        machine.step()
    # The IM2 acknowledge happens before the ISR has echoed the key; wait for
    # its EI/RETI so screen assertions observe the completed keystroke.
    while not machine.cpu.iff1 and machine._t - start < 300_000:
        machine.step()


def test_preserved_image():
    path = os.environ.get('MODEL2_TRSDOS_DISK')
    if not path:
        print("Model II preserved-image handoff: SKIP (set MODEL2_TRSDOS_DISK)")
        return
    print("Model II preserved-image handoff:")
    m = Model2(TRSDOS_HANDOFF_ROM, fdc=True)
    m.mount_disk(0, load_image(path))
    image = m.bus.fdc.drives[0]
    check("preserved DMK density flags match Model II",
          getattr(image, 'flags', None) == 0x10
          and all(sec.density == 0 and sec.length_code == 0
                  for sec in image.sectors if sec.track == 0)
          and all(sec.density == 1 and sec.length_code == 1
                  for sec in image.sectors if sec.track == 1),
          hex(getattr(image, 'flags', 0)))
    # The DIAG prologue runs a long calibrated delay before banking the ROM
    # out.  Check its signatures before TRSDOS reuses that RAM, then run to
    # the copyright/date screen.
    m.run_frames(80)
    check("preserved BOOT signature verified",
          bytes(m.bus.ram[BOOT_SIGNATURE:BOOT_SIGNATURE + 4]) == b'BOOT')
    check("preserved DIAG signature verified",
          bytes(m.bus.ram[DIAG_SIGNATURE:DIAG_SIGNATURE + 4]) == b'DIAG')
    m.run_frames(370)
    check("preserved boot code disables ROM", not m.bus.rom_enabled)
    check("preserved boot code entered TRSDOS",
          m.bus.ram[BOOT_ENTRY] not in (0, 0xFF),
          hex(m.bus.ram[BOOT_ENTRY]))
    check("TRSDOS boots to the date prompt",
          'Enter Date (MM/DD/YYYY)' in _trsdos_screen(m))
    check("frontend renderer finds the TRSDOS screen origin",
          m.video.display_origin == 0x500, hex(m.video.display_origin))
    check("keyboard CTC vector loaded", m.bus.ctc.vector(3) == 0xA6,
          hex(m.bus.ctc.vector(3)))

    for ch in '01/01/1981\n':
        _send_key(m, ch)
    for ch in '00.00.00\n':
        _send_key(m, ch)
    m.run_frames(60)
    ready_screen = _trsdos_screen(m)
    check("date prompt accepted", '01/01/1981' in ready_screen)
    check("time prompt accepted", '00.00.00' in ready_screen)
    check("TRSDOS reaches READY prompt", 'TRSDOS READY' in ready_screen)

    for ch in 'DIR\n':
        _send_key(m, ch)
    m.run_frames(180)
    check("READY prompt accepts a command",
          'FREE GRANULES' in _trsdos_screen(m))


TESTS = {"hash": test_committed_rom_hash, "contract": test_contract,
         "preserved": test_preserved_image}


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
