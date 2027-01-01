#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Regenerate the lawful synthetic boot disks committed under ``disks/``.

These are clean-room media built from ``machine.minidos.BOOT_SECTOR``.  No
proprietary TRSDOS/LDOS/NEWDOS/DOSPLUS bytes or boot ROMs are used.  Both
files use the generic ``.dsk`` extension on purpose: ``machine.disk.load_image``
fingerprints the contents, so one is JV3 and the other DMK.  The real Model
III ROM selects MFM (``0xF4 = 0x81``), so both images store their boot sector
in double density and are bootable through the same ROM path.

Usage:
    python3 tools/make_synthetic_disks.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from machine.disk import DMKImage, JV3Image, load_image, make_jv3  # noqa: E402
from machine.minidos import BOOT_SECTOR  # noqa: E402
from model1.disk import make_dmk  # noqa: E402

VOLUME = b'VOLUME: SYNTHETIC\0'.ljust(256, b'\0')
OUT_DIR = os.path.join(ROOT, 'disks')


def build_jv3():
    """Canonical double-density JV3 boot disk."""
    return make_jv3({
        (0, 1): BOOT_SECTOR,
        (0, 2): VOLUME,
    }, tracks=35, sides=2, density=1)


def build_dmk():
    """Double-density DMK boot disk (same boot sector, different container)."""
    return make_dmk({
        (0, 0, 1): BOOT_SECTOR,
        (0, 0, 2): VOLUME,
    }, tracks=35, sides=1, track_len=0x1900, density=1)


DISKS = (
    ('minidos-jv3.dsk', build_jv3, JV3Image),
    ('minidos-dmk.dsk', build_dmk, DMKImage),
)


def main() -> int:
    os.makedirs(OUT_DIR, exist_ok=True)
    for name, build, expected in DISKS:
        path = os.path.join(OUT_DIR, name)
        with open(path, 'wb') as handle:
            handle.write(build().to_bytes())
        loaded = load_image(path)
        boot = loaded.find(0, 1, density=1)
        ok = type(loaded) is expected and boot is not None and \
            bytes(boot.data) == BOOT_SECTOR
        print(f"  {'OK' if ok else 'FAIL'}  {name}: "
              f"{type(loaded).__name__} ({os.path.getsize(path)} bytes)")
        if not ok:
            return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
