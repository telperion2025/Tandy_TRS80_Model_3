# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Floppy disk images for the Model I Expansion Interface (JV1 and DMK).

Two on-disk formats are supported:

* **JV1** -- Jeff Vavasour's Model I format.  A flat array of 256-byte
  sectors, 10 sectors per track, single sided and single density.  Track 17
  is the TRSDOS 2.3 directory track and its sectors carry DAM 0xFA; every
  other sector uses 0xFB.  [C per Tim Mann's ``dskspec.html`` and xtrs
  ``trs_disk.c``]
* **DMK** -- David Keil's low-level format: a 16-byte disk header, then
  ``ntracks * nsides`` fixed-size track blocks.  **Each track block is
  ``tracklen`` bytes including its leading 128-byte IDAM pointer table**
  (a common misreading is to add 128 to ``tracklen`` -- xtrs
  ``dmk_get_track`` proves the header is inside the block).  Pointer values
  are little-endian offsets into that block, bit 15 marks double density,
  and FM bytes are stored twice unless header flag 0x40/0x80 is set.
  [C per Dave Keil's format docs and xtrs ``trs_disk.c``]

The image objects expose logical sectors to :mod:`model1.fdc`; the DMK
reader/writer keeps the raw track bytes so sector writes and Write Track
update them in place.  No proprietary disk images are shipped with this
repo -- tests build small synthetic images.
"""
from dataclasses import dataclass
import os

# IBM sector length codes used by the 1771 ID field.
SECTOR_LENGTHS = {0: 128, 1: 256, 2: 512, 3: 1024}
SECTOR_CODES = {v: k for k, v in SECTOR_LENGTHS.items()}

JV1_SECTORS_PER_TRACK = 10
JV1_SECTOR_SIZE = 256
JV1_DIRECTORY_TRACK = 17
# Physical file-sector positions around a JV1 track.  Reads/writes use the
# file position as the logical sector number, but Read Address reports the
# sector ID that would have been on the platter at that position.
# [C per xtrs trs_disk.c jv1_interleave]
JV1_INTERLEAVE = (0, 5, 1, 6, 2, 7, 3, 8, 4, 9)
DMK_HEADER_SIZE = 16
DMK_TRACK_HEADER_SIZE = 128
DMK_MAX_TRACKS = 100
DMK_MAX_TRACKLEN = 0x4000

DAMS = (0xFB, 0xFA, 0xF9, 0xF8)


def crc_seed(density: int = 0) -> int:
    """Initial CRC: 0xFFFF for FM, 0xCDB4 for MFM (three 0xA1 preambles)."""
    return 0xCDB4 if density else 0xFFFF


def crc16(values, density: int = 0, seed: int | None = None) -> int:
    """WD1771/CCITT CRC-16 over logical bytes.

    Appending a field's CRC to itself (high byte first) folds the running
    CRC to zero.  [C per xtrs ``crc.c``]
    """
    crc = crc_seed(density) if seed is None else seed
    for value in values:
        crc ^= (value & 0xFF) << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 \
                else (crc << 1) & 0xFFFF
    return crc


@dataclass
class Sector:
    """One logical sector, in the image's physical (file) order."""
    track: int
    sector: int
    data: bytearray
    side: int = 0
    dam: int = 0xFB
    density: int = 0                  # 0 = FM, 1 = MFM
    length_code: int = 1
    crc_error: bool = False
    index: int = -1                   # JV1 file-sector index

    # DMK write-back coordinates, filled in by the DMK parser only:
    dmk_track: int = -1               # flat track/side block index
    dmk_data_offset: int = -1         # offset within that track's data area
    dmk_step: int = 1                 # 2 for double-byte FM, 1 otherwise

    @property
    def length(self) -> int:
        return SECTOR_LENGTHS.get(self.length_code, len(self.data))


class FloppyImage:
    """Common image interface used by the FDC."""

    def __init__(self, sectors=None, write_protected: bool = False,
                 path: str | None = None):
        self.sectors = list(sectors or [])
        self.write_protected = write_protected
        self.path = path

    def find(self, track: int, sector: int, side: int | None = None,
             density: int | None = None):
        """Return the first sector matching the requested ID fields."""
        for sec in self.sectors:
            if sec.track != track or sec.sector != sector:
                continue
            if side is not None and sec.side != side:
                continue
            if density is not None and sec.density != density:
                continue
            return sec
        return None

    def first_on_track(self, track: int, side: int | None = None):
        for sec in self.sectors:
            if sec.track == track and (side is None or sec.side == side):
                return sec
        return None

    def address_sector(self, sec: Sector) -> int:
        """Sector ID reported by a WD1771 Read Address command."""
        return sec.sector

    def raw_track(self, track: int, side: int = 0) -> bytes:
        """Logical bytes returned by a WD1771 Read Track command."""
        return b''.join(bytes(sec.data) for sec in self.sectors
                        if sec.track == track and sec.side == side)

    def write_sector(self, sec: Sector, data: bytes, dam: int,
                     write_protected: bool = False) -> bool:
        if self.write_protected or write_protected:
            return False
        sec.data[:len(data)] = data
        sec.dam = dam
        self.persist()
        return True

    def format_track(self, track: int, side: int, sectors) -> None:
        """Replace every sector on one track (Write Track support)."""
        self.sectors = [s for s in self.sectors
                        if not (s.track == track and s.side == side)]
        self.sectors.extend(sectors)
        self.persist()

    def persist(self) -> None:
        """Write an in-place edit back to the host file, if there is one."""
        if self.path:
            with open(self.path, 'wb') as f:
                f.write(self.to_bytes())

    # Backwards-compatible name used by the first draft of this module.
    flush = persist

    def to_bytes(self) -> bytes:
        return b''.join(bytes(s.data) for s in self.sectors)


class JV1Image(FloppyImage):
    """A single-sided, single-density, 10-sector-per-track JV1 disk."""

    def address_sector(self, sec: Sector) -> int:
        # xtrs reconstructs the ID from the physical file position.
        return JV1_INTERLEAVE[sec.index % JV1_SECTORS_PER_TRACK] \
            if 0 <= sec.index else sec.sector

    def __init__(self, data: bytes, path: str | None = None):
        if len(data) == 0 or len(data) % JV1_SECTOR_SIZE:
            raise ValueError("JV1 image length must be a multiple of 256")
        self._data = bytearray(data)
        sectors = []
        for index in range(len(data) // JV1_SECTOR_SIZE):
            track, sector = divmod(index, JV1_SECTORS_PER_TRACK)
            # A JV1 file has no DAM bytes; convention is FA on the Model I
            # TRSDOS directory track and FB elsewhere.
            dam = 0xFA if track == JV1_DIRECTORY_TRACK else 0xFB
            sectors.append(Sector(
                track=track, sector=sector, index=index,
                data=bytearray(data[index * JV1_SECTOR_SIZE:
                                    (index + 1) * JV1_SECTOR_SIZE]),
                dam=dam, length_code=1))
        super().__init__(sectors, path=path)

    def write_sector(self, sec: Sector, data: bytes, dam: int,
                     write_protected: bool = False) -> bool:
        if not super().write_sector(sec, data, dam, write_protected):
            return False
        if 0 <= sec.index < len(self._data) // JV1_SECTOR_SIZE:
            start = sec.index * JV1_SECTOR_SIZE
            self._data[start:start + JV1_SECTOR_SIZE] = bytes(
                sec.data)[:JV1_SECTOR_SIZE].ljust(JV1_SECTOR_SIZE, b'\0')
        return True

    def format_track(self, track: int, side: int, sectors) -> None:
        if side:
            return                      # JV1 is single-sided
        old = [s for s in self.sectors
               if s.track != track or s.side != side]
        replaced = []
        for slot, sec in enumerate(sectors[:JV1_SECTORS_PER_TRACK]):
            sec.track = track
            sec.side = 0
            sec.index = track * JV1_SECTORS_PER_TRACK + slot
            replaced.append(sec)
            start = sec.index * JV1_SECTOR_SIZE
            if start + JV1_SECTOR_SIZE > len(self._data):
                self._data.extend(b'\0' * (
                    start + JV1_SECTOR_SIZE - len(self._data)))
            self._data[start:start + JV1_SECTOR_SIZE] = bytes(
                sec.data)[:JV1_SECTOR_SIZE].ljust(JV1_SECTOR_SIZE, b'\0')
        self.sectors = old + replaced
        self.persist()

    def to_bytes(self) -> bytes:
        return bytes(self._data)


class DMKImage(FloppyImage):
    """A DMK image with raw track data and an IDAM-offset table."""

    def __init__(self, data: bytes, path: str | None = None):
        if len(data) < DMK_HEADER_SIZE:
            raise ValueError("DMK image is shorter than its 16-byte header")
        if data[0] not in (0x00, 0xFF) or any(data[12:16]):
            raise ValueError("not a DMK image (header check failed)")
        write_protected = data[0] == 0xFF
        tracks = data[1]
        track_len = int.from_bytes(data[2:4], 'little')
        flags = data[4]
        self.flags = flags
        self.track_len = track_len
        self.tracks = tracks
        self.sides = 1 if flags & 0x10 else 2
        self.sden = bool(flags & 0x40)
        self.ignden = bool(flags & 0x80)
        if not (1 <= tracks <= DMK_MAX_TRACKS) or \
                not (128 <= track_len <= DMK_MAX_TRACKLEN):
            raise ValueError("implausible DMK header")
        expected = DMK_HEADER_SIZE + tracks * self.sides * track_len
        if len(data) < expected:
            raise ValueError(
                f"truncated DMK image: {len(data)} bytes, expected {expected}")

        self._blocks = [bytearray(data[base:base + track_len])
                        for base in range(DMK_HEADER_SIZE, expected, track_len)]
        sectors = []
        for idx, block in enumerate(self._blocks):
            header = block[:DMK_TRACK_HEADER_SIZE]
            raw = block[DMK_TRACK_HEADER_SIZE:]
            pointers = []
            for p in range(0, DMK_TRACK_HEADER_SIZE, 2):
                ptr = int.from_bytes(header[p:p + 2], 'little')
                if ptr == 0:
                    break
                density = 1 if ptr & 0x8000 else 0
                offset = (ptr & 0x3FFF) - DMK_TRACK_HEADER_SIZE
                if 0 <= offset < len(raw) - 16:
                    pointers.append((offset, density))
            pointers.sort()
            for n, (offset, density) in enumerate(pointers):
                step = self._step(density)
                if offset + 7 * step > len(raw):
                    continue
                idam = [raw[offset + i * step] for i in range(7)]
                if idam[0] != 0xFE:
                    continue
                _, id_track, id_side, id_sector, code = idam[:5]
                length = SECTOR_LENGTHS.get(code, 256)
                end = (pointers[n + 1][0] if n + 1 < len(pointers)
                       else len(raw))
                dam_pos = None
                pos = offset + 7 * step
                while pos < end - step:
                    if raw[pos] in DAMS:
                        dam_pos = pos
                        break
                    pos += step
                if dam_pos is None:
                    continue
                data_pos = dam_pos + step
                if data_pos + length * step > len(raw):
                    continue
                values = [raw[data_pos + i * step] for i in range(length)]
                crc_bytes = []
                crc_pos = data_pos + length * step
                if crc_pos + step <= len(raw):
                    crc_bytes = [raw[crc_pos], raw[crc_pos + step]]
                id_running = crc16(idam[:5], density)
                id_ok = crc16(idam[5:], density, seed=id_running) == 0
                data_running = crc16([raw[dam_pos]] + values,
                                     density, seed=crc_seed(density))
                data_ok = not crc_bytes or crc16(
                    crc_bytes, density, seed=data_running) == 0
                sectors.append(Sector(
                    track=id_track, sector=id_sector, side=id_side,
                    data=bytearray(values), dam=raw[dam_pos],
                    density=density, length_code=code,
                    crc_error=not (id_ok and data_ok),
                    index=len(sectors), dmk_track=idx,
                    dmk_data_offset=data_pos, dmk_step=step))
        super().__init__(sectors, write_protected, path)

    def _step(self, density: int = 0) -> int:
        return 1 if (self.sden or self.ignden or density) else 2

    def _put(self, raw, offset: int, value: int, step: int) -> None:
        if offset < len(raw):
            raw[offset] = value & 0xFF
            if step == 2 and offset + 1 < len(raw):
                raw[offset + 1] = value & 0xFF

    def raw_track(self, track: int, side: int = 0) -> bytes:
        idx = track * self.sides + side
        if not (0 <= idx < len(self._blocks)):
            return b''
        raw = self._blocks[idx][DMK_TRACK_HEADER_SIZE:]
        step = 1 if (self.sden or self.ignden) else 2
        return bytes(raw[::step])

    def write_sector(self, sec: Sector, data: bytes, dam: int,
                     write_protected: bool = False) -> bool:
        if not super().write_sector(sec, data, dam, write_protected):
            return False
        if sec.dmk_track < 0 or sec.dmk_data_offset < 0:
            return True
        # A bytearray slice is a COPY; use a memoryview so writes reach the
        # stored track block and survive to_bytes()/persist().
        raw = memoryview(self._blocks[sec.dmk_track])[DMK_TRACK_HEADER_SIZE:]
        for i, byte in enumerate(sec.data):
            self._put(raw, sec.dmk_data_offset + i * sec.dmk_step,
                      byte, sec.dmk_step)
        self._put(raw, sec.dmk_data_offset - sec.dmk_step,
                  dam, sec.dmk_step)
        self.persist()
        return True

    def format_track(self, track: int, side: int, sectors) -> None:
        idx = track * self.sides + side
        if not (0 <= idx < len(self._blocks)):
            return
        block = bytearray(self.track_len)
        # Slices of a bytearray copy their bytes; memoryview keeps writes in
        # the block that is installed below.
        view = memoryview(block)
        header = view[:DMK_TRACK_HEADER_SIZE]
        raw = view[DMK_TRACK_HEADER_SIZE:]
        cursor = 16                     # gap between the index and first IDAM
        kept = []
        for slot, sec in enumerate(sectors[:DMK_TRACK_HEADER_SIZE // 2]):
            step = self._step(sec.density)
            length = SECTOR_LENGTHS.get(sec.length_code, 256)
            id_values = [0xFE, sec.track, sec.side, sec.sector,
                         sec.length_code]
            id_crc = crc16(id_values, sec.density)
            id_values.extend([id_crc >> 8, id_crc & 0xFF])
            dam = sec.dam if sec.dam in DAMS else 0xFB
            data = list(bytes(sec.data)[:length].ljust(length, b'\0'))
            data_crc = crc16([dam] + data, sec.density,
                             seed=crc_seed(sec.density))
            logical = id_values + [dam] + data + [data_crc >> 8,
                                                  data_crc & 0xFF]
            if cursor + len(logical) * step > len(raw):
                break
            for i, value in enumerate(logical):
                self._put(raw, cursor + i * step, value, step)
            if slot < DMK_TRACK_HEADER_SIZE // 2:
                pointer = cursor + DMK_TRACK_HEADER_SIZE
                if sec.density:
                    pointer |= 0x8000
                header[slot * 2:slot * 2 + 2] = pointer.to_bytes(2, 'little')
            sec.track, sec.side = track, side
            sec.dmk_track = idx
            sec.dmk_data_offset = cursor + 8 * step   # 7 ID bytes + DAM
            sec.dmk_step = step
            sec.index = len(self.sectors) + slot
            kept.append(sec)
            cursor += len(logical) * step + 8 * step  # inter-sector gap
        self._blocks[idx] = block
        self.sectors = [s for s in self.sectors
                        if not (s.track == track and s.side == side)] + kept
        self.persist()

    def to_bytes(self) -> bytes:
        out = bytearray((0xFF if self.write_protected else 0x00,
                         self.tracks,
                         self.track_len & 0xFF, self.track_len >> 8,
                         self.flags))
        out.extend(bytes(DMK_HEADER_SIZE - len(out)))
        for block in self._blocks:
            out.extend(block)
        return bytes(out)


def load_image(path: str) -> FloppyImage:
    """Load a JV1 or DMK image, identifying the format from its header."""
    with open(path, 'rb') as f:
        data = f.read()
    extension = os.path.splitext(path or '')[1].lower()
    looks_dmk = (len(data) >= DMK_HEADER_SIZE and data[0] in (0x00, 0xFF)
                 and not any(data[12:16])
                 and 1 <= data[1] <= DMK_MAX_TRACKS
                 and 128 <= int.from_bytes(data[2:4], 'little')
                 <= DMK_MAX_TRACKLEN)
    if extension == '.dmk' or (extension != '.jv1' and looks_dmk):
        try:
            image = DMKImage(data, path)
        except ValueError:
            image = JV1Image(data, path)
    else:
        image = JV1Image(data, path)
    if path and not os.access(path, os.W_OK):
        image.write_protected = True
    return image


def make_jv1(sectors: dict | None = None, tracks: int = 40) -> JV1Image:
    """Build a blank JV1 image; ``sectors`` maps (track, sector) to bytes.

    Handy for tests and for mounting a synthetic boot disk without shipping
    a proprietary TRSDOS image.
    """
    data = bytearray(tracks * JV1_SECTORS_PER_TRACK * JV1_SECTOR_SIZE)
    for (track, sector), payload in (sectors or {}).items():
        start = (track * JV1_SECTORS_PER_TRACK + sector) * JV1_SECTOR_SIZE
        data[start:start + JV1_SECTOR_SIZE] = bytes(payload)[:JV1_SECTOR_SIZE].ljust(
            JV1_SECTOR_SIZE, b'\0')
    return JV1Image(bytes(data))


def make_dmk(sectors: dict | None = None, tracks: int = 40,
             sides: int = 1, track_len: int = 0x1900,
             density: int = 0) -> DMKImage:
    """Build a synthetic DMK image; ``sectors`` maps (track, side, sector)
    to bytes.  FM images store every logical byte twice, as real DMK files
    do when header flag 0x40 (single-density size) is clear.  Pass
    ``density=1`` for MFM tracks (IDAM pointers get bit 15 set).  [C]
    """
    flags = 0x10 if sides == 1 else 0x00
    header = bytes([0, tracks, track_len & 0xFF, track_len >> 8, flags]) + \
        bytes(DMK_HEADER_SIZE - 5)
    image = DMKImage(header + bytes(tracks * sides * track_len))
    groups = {}
    for (track, side, sector), payload in (sectors or {}).items():
        groups.setdefault((track, side), []).append(
            Sector(track, sector, bytearray(payload), side=side,
                   density=density, length_code=1))
    for (track, side), group in groups.items():
        group.sort(key=lambda s: s.sector)
        image.format_track(track, side, group)
    return image
