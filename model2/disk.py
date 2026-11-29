"""Model II 8" floppy media: mixed FM/MFM DMK images.

The Model II uses 77-track, 26-sector 8" disks: track 0 is FM with 128-byte
sectors, tracks 1+ are MFM with 256-byte sectors (TRSDOS II also uses 512-byte
sectors).  DMK is the first container because it stores density per track via
the IDAM pointer bit 15.  [C per docs/trs80-model-2/port-tables.md]
"""
from __future__ import annotations

import os

from machine.disk import load_image as _load_image  # noqa: F401
from model1.disk import (
    DMK_HEADER_SIZE, DMK_TRACK_HEADER_SIZE, SECTOR_CODES, SECTOR_LENGTHS,
    DMKImage, FloppyImage, Sector,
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
    with open(path, 'rb') as handle:
        data = handle.read()
    if data.startswith(IMD_MAGIC):
        image = IMDImage(data, path)
        if path and not os.access(path, os.W_OK):
            image.write_protected = True
        return image
    return _load_image(path)


# ImageDisk (IMD) is the other preservation container that carries density per
# track.  Its track header mode is 0/1/2 for FM and 3/4/5 for MFM at 500/300/
# 250 kbps; Model II 8" media uses modes 0 and 3.  The sector-size code is
# log2(size)-7, so track 0's 128-byte sectors use code 0 and tracks 1+ use
# code 1 for 256 bytes.  [C per the public-domain IMD format specification]
IMD_MAGIC = b'IMD '
IMD_TERMINATOR = 0x1A
IMD_FM_MODES = frozenset((0, 1, 2))
IMD_MFM_MODES = frozenset((3, 4, 5))
IMD_RECORD_UNAVAILABLE = 0
IMD_RECORD_NORMAL = 1
IMD_RECORD_COMPRESSED = frozenset((2, 4, 6, 8))
IMD_RECORD_DELETED = frozenset((3, 4, 7, 8))
IMD_RECORD_ERROR = frozenset((5, 6, 7, 8))
IMD_HEADER = b'IMD 1.00: 01/01/1980 00:00:00\r\n'


def imd_track_mode(track: int) -> int:
    """IMD mode byte for a Model II track: FM on 0, MFM elsewhere [C]."""
    return 0 if track_density(track) == 0 else 3


def imd_size_code(track: int) -> int:
    """IMD sector-size code for a Model II track [C]."""
    return track_length_code(track)


def _decode_imd_compressed(data: bytes, pos: int, size: int) -> tuple[bytes, int]:
    """Decode IMD's run-length sector compression [C].

    A byte with bit 7 set repeats the following byte ``(b & 0x7F) + 1``
    times; otherwise the next ``b + 1`` bytes are literal.
    """
    out = bytearray()
    while len(out) < size:
        if pos >= len(data):
            raise ValueError("truncated IMD compressed sector")
        control = data[pos]
        pos += 1
        if control & 0x80:
            if pos >= len(data):
                raise ValueError("truncated IMD compressed run")
            out.extend(bytes([data[pos]]) * ((control & 0x7F) + 1))
            pos += 1
        else:
            count = control + 1
            out.extend(data[pos:pos + count])
            pos += count
    return bytes(out[:size]), pos


class IMDImage(FloppyImage):
    """Read-only-capable IMD image exposing logical Model II sectors.

    Normal, deleted and error records are decoded.  Compressed records are
    decoded for reading but make the image write-protected because rewriting
    them in place could change the track's byte length.
    """

    def __init__(self, data: bytes, path: str | None = None):
        if not data.startswith(IMD_MAGIC):
            raise ValueError("not an IMD image")
        terminator = data.find(bytes([IMD_TERMINATOR]))
        if terminator < 0:
            raise ValueError("IMD header terminator missing")
        self._data = bytearray(data)
        sectors = []
        self._records: list[tuple[int, bool]] = []  # (data offset, compressed)
        pos = terminator + 1
        while pos < len(data):
            if pos + 5 > len(data):
                raise ValueError("truncated IMD track header")
            mode, cylinder, head_flags, count, size_code = data[pos:pos + 5]
            pos += 5
            if mode not in IMD_FM_MODES | IMD_MFM_MODES:
                raise ValueError(f"unsupported IMD track mode {mode}")
            if size_code not in SECTOR_LENGTHS:
                raise ValueError(f"unsupported IMD sector size code {size_code}")
            if pos + count > len(data):
                raise ValueError("truncated IMD sector numbering map")
            numbering = list(data[pos:pos + count])
            pos += count
            for present in (0x80, 0x40):  # cylinder map, then head map
                if head_flags & present:
                    if pos + count > len(data):
                        raise ValueError("truncated IMD track map")
                    pos += count
            side = head_flags & 0x01
            density = 1 if mode in IMD_MFM_MODES else 0
            size = SECTOR_LENGTHS[size_code]
            compressed_records = False
            for sector_id in numbering:
                if pos >= len(data):
                    raise ValueError("truncated IMD sector record")
                record_type = data[pos]
                pos += 1
                data_offset = -1
                compressed = record_type in IMD_RECORD_COMPRESSED
                if record_type == IMD_RECORD_UNAVAILABLE:
                    payload = b''
                elif compressed:
                    payload, pos = _decode_imd_compressed(data, pos, size)
                    data_offset = pos - size
                    compressed_records = True
                elif record_type in (IMD_RECORD_NORMAL, 3, 5, 7):
                    data_offset = pos
                    payload = bytes(data[pos:pos + size])
                    pos += size
                    if len(payload) != size:
                        raise ValueError("truncated IMD sector data")
                else:
                    raise ValueError(f"unsupported IMD sector record {record_type}")
                sectors.append(Sector(
                    track=cylinder, sector=sector_id, side=side,
                    data=bytearray(payload),
                    dam=0xFA if record_type in IMD_RECORD_DELETED else 0xFB,
                    density=density, length_code=size_code,
                    crc_error=record_type in IMD_RECORD_ERROR,
                ))
                self._records.append((data_offset, compressed))
        super().__init__(sectors, write_protected=compressed_records, path=path)

    def to_bytes(self) -> bytes:
        out = bytearray(self._data)
        for sec, (offset, compressed) in zip(self.sectors, self._records):
            if offset >= 0 and not compressed:
                out[offset:offset + sec.length] = bytes(sec.data)[:sec.length]
        return bytes(out)


def make_model2_imd(sectors: dict | None = None) -> IMDImage:
    """Build a clean-room mixed-density IMD image for Model II media."""
    groups: dict[tuple[int, int], list[Sector]] = {}
    for key, payload in (sectors or {}).items():
        if len(key) == 2:
            track, sector = key
            side = 0
        elif len(key) == 3:
            track, side, sector = key
        else:
            raise ValueError("sector key must be (track, sector) or (track, side, sector)")
        if side != 0:
            raise ValueError("Model II IMD media is single-sided")
        code = track_length_code(track)
        length = SECTOR_LENGTHS[code]
        groups.setdefault((track, side), []).append(Sector(
            track, sector, bytearray(bytes(payload)[:length].ljust(length, b'\0')),
            side=side, density=track_density(track), length_code=code,
        ))
    out = bytearray(IMD_HEADER + bytes([IMD_TERMINATOR]))
    for (track, _side), group in sorted(groups.items()):
        group.sort(key=lambda sec: PHYSICAL_ORDER.index(sec.sector + 1)
                   if sec.sector + 1 in PHYSICAL_ORDER else 99)
        out.extend((imd_track_mode(track), track, 0, len(group),
                    imd_size_code(track)))
        out.extend(sec.sector for sec in group)
        for sec in group:
            out.append(IMD_RECORD_NORMAL)
            out.extend(bytes(sec.data)[:sec.length])
    return IMDImage(bytes(out))
