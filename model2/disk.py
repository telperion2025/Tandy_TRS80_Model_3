# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model II 8" floppy media: mixed FM/MFM DMK images.

The Model II uses 77-track, 26-sector 8" disks: track 0 is FM with 128-byte
sectors, tracks 1+ are MFM with 256-byte sectors (TRSDOS II also uses 512-byte
sectors).  DMK is the first container because it stores density per track via
the IDAM pointer bit 15.  [C per docs/trs80-model-2/port-tables.md]
"""
from __future__ import annotations

from machine.disk import load_image as _load_image  # noqa: F401
from model1.disk import (
    DMK_HEADER_SIZE, DMK_TRACK_HEADER_SIZE, SECTOR_CODES, SECTOR_LENGTHS,
    DMKImage, Sector,
)

TRACKS = 77
SECTORS_PER_TRACK = 26
TRACK_LEN = 0x2000          # enough for 26 MFM 256-byte records plus gaps

# Physical sector order for interleave 5 [C].  Grouped by column so the
# sequence is 1,6,11,16,21,2,7,... as documented for TRSDOS II.
PHYSICAL_ORDER = tuple(
    [offset + 5 * step for offset in range(1, 6) for step in range(5)] + [26]
)


def track_density(track: int) -> int:
    """0 = FM/single density, 1 = MFM/double density [C]."""
    return 0 if track == 0 else 1


def track_length_code(track: int) -> int:
    """128-byte sectors on track 0, 256-byte sectors elsewhere [C]."""
    return SECTOR_CODES[128 if track == 0 else 256]


def make_model2_dmk(sectors: dict | None = None, tracks: int = TRACKS,
                    sides: int = 1, track_len: int = TRACK_LEN) -> DMKImage:
    """Build a clean-room mixed-density DMK image.

    ``sectors`` maps ``(track, sector)`` or ``(track, side, sector)`` to byte
    payloads.  Density and sector length are derived from the track number so
    a synthetic boot disk automatically matches the Model II layout.
    """
    flags = 0x10 if sides == 1 else 0x00
    header = bytes([0, tracks, track_len & 0xFF, track_len >> 8, flags]) + \
        bytes(DMK_HEADER_SIZE - 5)
    image = DMKImage(header + bytes(max(1, tracks) * max(1, sides) * track_len))
    groups: dict[tuple[int, int], list[Sector]] = {}
    for key, payload in (sectors or {}).items():
        if len(key) == 2:
            track, sector = key
            side = 0
        elif len(key) == 3:
            track, side, sector = key
        else:
            raise ValueError("sector key must be (track, sector) or (track, side, sector)")
        code = track_length_code(track)
        length = SECTOR_LENGTHS[code]
        groups.setdefault((track, side), []).append(Sector(
            track, sector, bytearray(bytes(payload)[:length].ljust(length, b'\0')),
            side=side, density=track_density(track), length_code=code,
        ))
    for (track, side), group in groups.items():
        group.sort(key=lambda sec: PHYSICAL_ORDER.index(sec.sector + 1)
                   if sec.sector + 1 in PHYSICAL_ORDER else 99)
        image.format_track(track, side, group)
    return image


def load_image(path: str):
    """Fingerprint and load any supported preserved/synthetic floppy image."""
    return _load_image(path)
