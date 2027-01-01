#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Regenerate the clean-room Model 4 ROM and boot disk committed here.

The ROM is a small 80x24 monitor assembled in ``machine.model4_synthetic``;
the disk is a JV3 image whose track 0 sector 1 is the matching 256-byte boot
sector.  Neither file contains Tandy ROM, TRSDOS, LS-DOS or CP/M code.

Usage:
    python3 tools/make_synthetic_model4.py
"""
import base64
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from machine.disk import JV3Image, load_image  # noqa: E402
from machine.model4 import ROM_SIZE, load_rom  # noqa: E402
from machine.model4_synthetic import (        # noqa: E402
    BOOT_ROM, MODEL4_BOOT_SECTOR, make_model4_synthetic_disk,
)

ROM_PATH = os.path.join(ROOT, 'roms', 'model4-synthetic.rom.b64')
DISK_PATH = os.path.join(ROOT, 'disks', 'model4-synthetic.dsk')


def main() -> int:
    os.makedirs(os.path.dirname(ROM_PATH), exist_ok=True)
    os.makedirs(os.path.dirname(DISK_PATH), exist_ok=True)

    with open(ROM_PATH, 'wb') as handle:
        handle.write(base64.b64encode(BOOT_ROM))

    image = make_model4_synthetic_disk()
    with open(DISK_PATH, 'wb') as handle:
        handle.write(image.to_bytes())

    rom = load_rom(ROM_PATH)
    disk = load_image(DISK_PATH)
    boot = disk.find(0, 1, density=1)
    checks = (
        (len(rom) == ROM_SIZE and rom == BOOT_ROM,
         f"{os.path.basename(ROM_PATH)}: {len(rom)} bytes"),
        (type(disk) is JV3Image and boot is not None and
         bytes(boot.data) == MODEL4_BOOT_SECTOR,
         f"{os.path.basename(DISK_PATH)}: {type(disk).__name__}, "
         f"{os.path.getsize(DISK_PATH)} bytes"),
    )
    for ok, detail in checks:
        print(f"  {'OK' if ok else 'FAIL'}  {detail}")
        if not ok:
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
