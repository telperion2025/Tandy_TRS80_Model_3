# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model III floppy images: JV1, JV3 and DMK, identified by content.

The file extension is only a hint.  ``.DSK`` is used for all three formats in
the wild, so :func:`load_image` fingerprints the bytes first (the same rule
curated in ``resources/trs80-model-3.md``).  JV1 and DMK share the Model I
implementations in :mod:`model1.disk`; JV3 is added here because it is the
native Model III/4 container and carries density, side and DAM per sector.

No proprietary DOS media is shipped: tests construct small synthetic disks.
"""
from dataclasses import dataclass
import os

from model1.disk import (  # noqa: F401
    DAMS, DMK_HEADER_SIZE, DMK_TRACK_HEADER_SIZE, JV1_DIRECTORY_TRACK,
    JV1_INTERLEAVE, JV1_SECTORS_PER_TRACK, JV1_SECTOR_SIZE,
    SECTOR_CODES, SECTOR_LENGTHS, crc16, crc_seed,
    DMKImage, FloppyImage, JV1Image, Sector,
)

JV3_HEADERS = 2901
JV3_HEADER_SIZE = 3
JV3_HEADER_END = JV3_HEADERS * JV3_HEADER_SIZE   # 8703
JV3_DATA_BASE = JV3_HEADER_END + 1               # writeprot byte at 8703

JV3_DENSITY = 0x80
JV3_DAM = 0x60
JV3_SIDE = 0x10
JV3_ERROR = 0x08
JV3_NONIBM = 0x04
JV3_SIZE = 0x03


def jv3_used_code(flags: int) -> int:
    """IBM length code from an in-use JV3 header [C per Tim Mann]."""
    return (flags & JV3_SIZE) ^ 1


def jv3_free_code(flags: int) -> int:
    """IBM length code from a free JV3 header [C per Tim Mann]."""
    return (flags & JV3_SIZE) ^ 2


def jv3_size(flags: int, free: bool) -> int:
    code = jv3_free_code(flags) if free else jv3_used_code(flags)
    return SECTOR_LENGTHS.get(code, 256)


def jv3_dam(flags: int, density: int) -> int:
    """Translate the JV3 DAM bits to the byte an emulated read would see."""
    code = (flags & JV3_DAM) >> 5
    if density:
        return 0xF8 if code == 1 else 0xFB
    return (0xFB, 0xFA, 0xF9, 0xF8)[code]


def _jv3_flags(sec: Sector) -> int:
    code = SECTOR_CODES.get(SECTOR_LENGTHS.get(sec.length_code, 256), 1) ^ 1
    dam = sec.dam if sec.dam in DAMS else 0xFB
    if sec.density:
        dam_bits = 0x20 if dam == 0xF8 else 0
    else:
        dam_bits = {0xFB: 0, 0xFA: 0x20, 0xF9: 0x40, 0xF8: 0x60}[dam]
    flags = (JV3_DENSITY if sec.density else 0) | \
        (JV3_SIDE if sec.side else 0) | \
        (JV3_ERROR if sec.crc_error else 0) | dam_bits | code
    return flags & 0xFF


@dataclass
class _Block:
    header_offset: int
    data_offset: int
    end: int


class JV3Image(FloppyImage):
    """Jeff Vavasour's Model III/4 container, with per-sector headers."""

    def __init__(self, data: bytes, path: str | None = None):
        if len(data) < JV3_DATA_BASE:
            raise ValueError("JV3 image is shorter than its header block")
        self._data = bytearray(data)
        self.write_protected = data[JV3_HEADER_END] == 0x00
        self._blocks: list[_Block] = []
        sectors: list[Sector] = []
        header = 0
        while header + JV3_DATA_BASE <= len(self._data):
            block, found = self._parse_block(
                header, header + JV3_DATA_BASE)
            if block is None:
                break
            self._blocks.append(block)
            sectors.extend(found)
            next_header = block.end
            # The second header block exists only when the file is long
            # enough to contain both it and its writeprot/padding byte.
            if next_header + JV3_DATA_BASE > len(self._data):
                break
            if not _looks_like_header_block(self._data, next_header):
                break
            header = next_header
        super().__init__(sectors, self.write_protected, path)

    def _parse_block(self, header_offset: int, data_offset: int):
        sectors: list[Sector] = []
        cursor = data_offset
        last_used = -1
        for index in range(JV3_HEADERS):
            pos = header_offset + index * JV3_HEADER_SIZE
            track = self._data[pos]
            sector_id = self._data[pos + 1]
            flags = self._data[pos + 2]
            free = (track == 0xFF and sector_id == 0xFF and
                    (flags & 0xFC) == 0xFC)
            if not free and (track == 0xFF or sector_id == 0xFF):
                return None, []
            length = jv3_size(flags, free)
            if not free:
                if cursor + length > len(self._data):
                    # A valid file may omit data after the last used sector;
                    # don't mistake trailing free slots for corruption.
                    return None, []
                sec = Sector(
                    track=track, sector=sector_id,
                    data=bytearray(self._data[cursor:cursor + length]),
                    side=(flags & JV3_SIDE) >> 4,
                    dam=jv3_dam(flags, bool(flags & JV3_DENSITY)),
                    density=1 if flags & JV3_DENSITY else 0,
                    length_code=jv3_used_code(flags),
                    crc_error=bool(flags & JV3_ERROR),
                    index=index)
                sec.jv3_offset = cursor
                sec.jv3_header_offset = pos
                sectors.append(sec)
                last_used = index
            cursor += length
        if last_used < 0:
            return None, []
        end = data_offset + sum(
            jv3_size(self._data[header_offset + i * JV3_HEADER_SIZE + 2],
                     (self._data[header_offset + i * JV3_HEADER_SIZE] == 0xFF
                      and self._data[header_offset + i * JV3_HEADER_SIZE + 1]
                      == 0xFF and
                      (self._data[header_offset + i * JV3_HEADER_SIZE + 2]
                       & 0xFC) == 0xFC))
            for i in range(last_used + 1))
        return _Block(header_offset, data_offset, end), sectors

    def find(self, track: int, sector: int, side: int | None = None,
             density: int | None = None):
        for sec in self.sectors:
            if sec.track != track or sec.sector != sector:
                continue
            if side is not None and sec.side != side:
                continue
            # WD179x density is a drive latch, not a property of the sector
            # request; the ROM selects MFM before reading the boot sector.
            if density is not None and sec.density != density:
                continue
            return sec
        return None

    def raw_track(self, track: int, side: int = 0) -> bytes:
        return b''.join(bytes(s.data) for s in self.sectors
                        if s.track == track and s.side == side)

    def write_sector(self, sec: Sector, data: bytes, dam: int,
                     write_protected: bool = False) -> bool:
        if self.write_protected or write_protected:
            return False
        sec.data[:len(data)] = data
        sec.dam = dam
        offset = getattr(sec, 'jv3_offset', -1)
        if offset >= 0:
            self._data[offset:offset + len(sec.data)] = bytes(sec.data)
        header = getattr(sec, 'jv3_header_offset', -1)
        if header >= 0:
            self._data[header + 2] = _jv3_flags(sec)
        # Persist after the backing bytes/flags are updated; the base-class
        # helper would write the stale image first when a path is attached.
        self.persist()
        return True

    def format_track(self, track: int, side: int, sectors) -> None:
        """Replace a whole track, rebuilding the tightly packed JV3 file.

        JV3 has no per-slot fixed data offset: bytes are packed in header
        order after the writeprot byte.  Changing the number or size of the
        sectors on a track therefore shifts every later offset, so an
        in-place patch cannot stay consistent.  Rebuilding from the logical
        sector list keeps ``self.sectors`` and the backing bytes in sync.
        """
        replacements = [
            Sector(track=track, sector=sec.sector & 0xFF,
                   data=bytearray(sec.data), side=side, dam=sec.dam,
                   density=sec.density, length_code=sec.length_code,
                   crc_error=sec.crc_error)
            for sec in sectors
        ]
        kept = [s for s in self.sectors
                if not (s.track == track and s.side == side)]
        rows = sorted(kept + replacements,
                      key=lambda s: (s.track, s.side, s.sector))
        if len(rows) > JV3_HEADERS:
            raise ValueError("too many sectors for one JV3 header block")
        raw = bytearray()
        for index in range(JV3_HEADERS):
            if index < len(rows):
                sec = rows[index]
                raw.extend((sec.track & 0xFF, sec.sector & 0xFF,
                            _jv3_flags(sec)))
            else:
                raw.extend((0xFF, 0xFF, 0xFE))  # free 128-byte slot marker
        raw.append(0x00 if self.write_protected else 0xFF)
        for sec in rows:
            length = SECTOR_LENGTHS.get(sec.length_code, len(sec.data))
            raw.extend(bytes(sec.data)[:length].ljust(length, b'\0'))
        fresh = JV3Image(bytes(raw))
        fresh.write_protected = self.write_protected
        fresh.path = self.path
        self._data = fresh._data
        self._blocks = fresh._blocks
        self.sectors = fresh.sectors
        self.persist()

    def to_bytes(self) -> bytes:
        return bytes(self._data)


def _looks_like_header_block(data: bytearray, header: int) -> bool:
    if header + JV3_DATA_BASE > len(data) or data[header + JV3_HEADER_END] \
            not in (0x00, 0xFF):
        return False
    for i in range(JV3_HEADERS):
        pos = header + i * JV3_HEADER_SIZE
        t, s, f = data[pos:pos + 3]
        free = t == 0xFF and s == 0xFF and (f & 0xFC) == 0xFC
        if not free and (t >= 0xFF or s >= 0xFF):
            return False
    return True


def looks_jv3(data: bytes) -> bool:
    """Fingerprint a JV3 file from its fixed header block, not its name."""
    if len(data) < JV3_DATA_BASE or data[JV3_HEADER_END] not in (0x00, 0xFF):
        return False
    cursor = JV3_DATA_BASE
    last_used = -1
    for index in range(JV3_HEADERS):
        pos = index * JV3_HEADER_SIZE
        t, s, f = data[pos], data[pos + 1], data[pos + 2]
        free = t == 0xFF and s == 0xFF and (f & 0xFC) == 0xFC
        if not free and (t == 0xFF or s == 0xFF):
            return False
        size = jv3_size(f, free)
        if not free:
            last_used = index
        cursor += size
    if last_used < 0:
        return False
    # A single-block JV3 file ends exactly after the last in-use data block.
    # Extra bytes are only acceptable when they start a real second header
    # block; a loose size bound would misclassify JV1/DMK files.
    end = JV3_DATA_BASE
    for index in range(last_used + 1):
        pos = index * JV3_HEADER_SIZE
        t, s, f = data[pos], data[pos + 1], data[pos + 2]
        end += jv3_size(f, t == 0xFF and s == 0xFF and (f & 0xFC) == 0xFC)
    if len(data) < end:
        return False
    if len(data) == end:
        return True
    return _looks_like_header_block(data, end)


def make_jv3(sectors: dict | None = None, tracks: int = 35,
             sides: int = 2, density: int = 1,
             sector_size: int = 256) -> JV3Image:
    """Build a synthetic JV3 disk.

    ``sectors`` maps ``(track, sector)`` or ``(track, side, sector)`` to
    payload bytes.  Entries are written in sorted physical order, which is
    how JV3 represents track interleave.  Unused slots stay free.  [C]
    """
    if sector_size not in SECTOR_CODES:
        raise ValueError("JV3 builder supports 128/256/512/1024-byte sectors")
    code = SECTOR_CODES[sector_size] ^ 1
    ordered = []
    for key, payload in (sectors or {}).items():
        if len(key) == 2:
            track, sector = key
            side = 0
        else:
            track, side, sector = key
        if not 0 <= track < tracks or not 0 <= side < sides:
            raise ValueError(f"sector {key} outside {tracks}x{sides} geometry")
        ordered.append((track, side, sector, bytes(payload)))
    # JV3 data blocks are packed in physical header order: track, then side,
    # then sector -- not sector-major as the previous sort assumed.
    ordered.sort(key=lambda row: (row[0], row[1], row[2]))
    if len(ordered) > JV3_HEADERS:
        raise ValueError("too many sectors for one JV3 header block")

    raw = bytearray()
    for index in range(JV3_HEADERS):
        if index < len(ordered):
            track, side, sector, payload = ordered[index]
            flags = (JV3_DENSITY if density else 0) | \
                (JV3_SIDE if side else 0) | code
            raw.extend((track & 0xFF, sector & 0xFF, flags))
        else:
            raw.extend((0xFF, 0xFF, 0xFC | (code ^ 2)))
    raw.append(0xFF)                    # writeprot: 0xFF = writable
    for _, _, _, payload in ordered:
        raw.extend(payload[:sector_size].ljust(sector_size, b'\0'))
    return JV3Image(bytes(raw))


def load_image(path: str) -> FloppyImage:
    """Load a disk image, identifying JV1/JV3/DMK from its contents."""
    with open(path, 'rb') as f:
        data = f.read()
    extension = os.path.splitext(path or '')[1].lower()
    looks_dmk = (len(data) >= DMK_HEADER_SIZE and data[0] in (0x00, 0xFF)
                 and not any(data[12:16])
                 and 1 <= data[1] <= 100
                 and 128 <= int.from_bytes(data[2:4], 'little') <= 0x4000)
    image = None
    if extension == '.dmk' or (extension not in ('.jv1', '.jv3') and looks_dmk):
        try:
            image = DMKImage(data, path)
        except ValueError:
            image = None
    if image is None and (extension == '.jv3' or looks_jv3(data)):
        try:
            image = JV3Image(data, path)
        except ValueError:
            image = None
    if image is None:
        image = JV1Image(data, path)
    if path and not os.access(path, os.W_OK):
        image.write_protected = True
    return image
