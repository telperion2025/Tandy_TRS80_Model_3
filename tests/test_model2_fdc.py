#!/usr/bin/env python3
"""Stage M2-2 acceptance: WD1791 wiring and mixed-density 8" media."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.disk import make_model2_dmk, PHYSICAL_ORDER  # noqa: E402
from model2.fdc import WD1791                            # noqa: E402
from model2.machine import Model2                        # noqa: E402
from model2.spec import (                                # noqa: E402
    PORT_FDC_COMMAND, PORT_FDC_DATA, PORT_FDC_DRIVE,
    PORT_FDC_SECTOR, PORT_FDC_STATUS, PORT_FDC_TRACK,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def sample_disk():
    track0 = bytes(range(128))
    track1 = bytes((i * 3) & 0xFF for i in range(256))
    return make_model2_dmk({
        (0, 1): track0,
        (1, 1): track1,
    })


def test_media():
    print("Model II mixed-density media:")
    image = sample_disk()
    check("26-sector interleave", len(PHYSICAL_ORDER) == 26)
    sec0 = image.find(0, 1, density=0)
    sec1 = image.find(1, 1, density=1)
    check("track 0 sector found as FM", sec0 is not None)
    check("track 0 sector is 128 bytes", sec0.length == 128, str(sec0.length))
    check("track 0 is not MFM", image.find(0, 1, density=1) is None)
    check("track 1 sector found as MFM", sec1 is not None)
    check("track 1 sector is 256 bytes", sec1.length == 256, str(sec1.length))
    check("track 1 is not FM", image.find(1, 1, density=0) is None)


def test_select_and_clock():
    print("Model II WD1791 latch and clock:")
    fdc = WD1791()
    check("reset density is FM", fdc.density == 0)
    fdc.select(0x4E)                 # drive 0 active low, side 0, FM
    check("active-low drive select", fdc.selected == 0, str(fdc.selected))
    check("D6=1 selects side 0", fdc.side == 0, str(fdc.side))
    check("D7=0 selects FM", fdc.density == 0)
    fdc.select(0xCE)                 # drive 0, side 0, MFM
    check("D7=1 selects MFM", fdc.density == 1)
    fdc.select(0x0F)                 # no active-low drive line
    check("invalid drive select is none", fdc.selected == -1)
    fdc.cycles = 0
    fdc.tick(4000)                   # 4 MHz CPU -> 1 MHz FDC
    check("4 MHz clock scaling", fdc.cycles == 1000, str(fdc.cycles))


def test_sector_read():
    print("Model II WD1791 sector read:")
    m = Model2(b'', fdc=True)
    m.mount_disk(0, sample_disk())
    m.bus.port_out(PORT_FDC_DRIVE, 0x4E)   # drive 0, side 0, FM
    m.bus.port_out(PORT_FDC_TRACK, 0)
    m.bus.port_out(PORT_FDC_SECTOR, 1)
    m.bus.port_out(PORT_FDC_COMMAND, 0x80)  # read sector
    m.bus.tick(5000)                       # settle + locate + INTRQ delay
    status = m.bus.port_in(PORT_FDC_COMMAND)   # E4 status side
    check("status reports DRQ", status & 0x02, hex(status))
    data = [m.bus.port_in(PORT_FDC_DATA) for _ in range(128)]
    check("FM track 0 data read", bytes(data) == bytes(range(128)))
    m.bus.tick(2000)                       # let the completion delay expire
    check("INTRQ raised after read", m.bus.fdc_irq)
    check("E0 reports FDC interrupt", m.bus.port_in(0xE0) & 0x01)
    m.bus.port_in(PORT_FDC_COMMAND)         # acknowledge INTRQ via E4
    check("status read clears INTRQ", not m.bus.fdc_irq)


def test_mfm_track_read():
    print("Model II WD1791 MFM seek/read:")
    m = Model2(b'', fdc=True)
    m.mount_disk(0, sample_disk())
    m.bus.port_out(PORT_FDC_DRIVE, 0x4E)
    m.bus.port_out(PORT_FDC_DATA, 1)
    m.bus.port_out(PORT_FDC_COMMAND, 0x10)  # seek track 1
    m.bus.tick(24_000)
    check("seek completed", not m.bus.fdc.busy)
    m.bus.port_out(PORT_FDC_DRIVE, 0xCE)    # switch to MFM
    m.bus.port_out(PORT_FDC_TRACK, 1)
    m.bus.port_out(PORT_FDC_SECTOR, 1)
    m.bus.port_out(PORT_FDC_COMMAND, 0x80)
    m.bus.tick(5000)
    data = [m.bus.port_in(PORT_FDC_DATA) for _ in range(256)]
    expected = bytes((i * 3) & 0xFF for i in range(256))
    check("MFM track 1 data read", bytes(data) == expected)


TESTS = {
    "media": test_media,
    "select": test_select_and_clock,
    "read": test_sector_read,
    "mfm": test_mfm_track_read,
}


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
    print("\nALL MODEL II FDC CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
