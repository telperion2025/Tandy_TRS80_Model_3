"""Western Digital FD1771 floppy controller for the Model I EI.

The Model I Expansion Interface wires the 1771 into MEMORY space at
0x37EC-0x37EF (not I/O ports): 0x37EC is status on read / command on write,
0x37ED track, 0x37EE sector, 0x37EF data.  Drive select is the latch written
at 0x37E0-0x37E3; on a real Model I bit 3 is *shared* between drive 3 and
side select (xtrs ``trs_disk_select_write``).  INTRQ drives interrupt latch
bit 0x40.  [C per xtrs ``trs_disk.h``/``trs_disk.c`` and the Level II ROM
bootstrap at 0x0694-0x06CC]

Command decoding follows the 1771 datasheet Type I-IV table.  Timings are
tracked in 1 MHz FDC cycles (6/12/20/40 ms step rates); sector data comes
from a :class:`model1.disk.FloppyImage`.  With no disk mounted in drive 0
the status register reads 0xFF, matching the diskless-controller probe.
"""
from model1.disk import SECTOR_LENGTHS, Sector, crc16

# Status bits.  The same numeric bit has a different name by command type,
# exactly as on the real part (xtrs trs_disk.h).
BUSY = 0x01
INDEX = 0x02
TRKZERO = 0x04
CRC_ERROR = 0x08
RECORD_NOT_FOUND = 0x10
SEEK_ERROR = 0x10
HEAD_LOADED = 0x20
WRITE_FAULT = 0x20
WRITE_PROTECT = 0x40
NOT_READY = 0x80
DRQ = 0x02
LOST_DATA = 0x04

# The 1771 reports all four FM data address marks in status bits 6-5.
DAM_STATUS = {0xFB: 0x00, 0xFA: 0x20, 0xF9: 0x40, 0xF8: 0x60}
DAM_COMMAND = {0: 0xFB, 1: 0xFA, 2: 0xF9, 3: 0xF8}

STEP_CYCLES = (6_000, 12_000, 20_000, 40_000)
HEAD_LOAD_CYCLES = 30_000
MOTOR_CYCLES = 2_000_000                 # xtrs: 2 s after drive select
SECTOR_DELAY = 1_000                     # first DRQ after head settle
COMMAND_DELAY = 64                       # INTRQ after last data byte

REG_STATUS = 0
REG_TRACK = 1
REG_SECTOR = 2
REG_DATA = 3


class WD1771:
    """Register/command-level FD1771 with four optional drives."""

    def __init__(self, bus=None):
        self.bus = bus
        self.drives = [None, None, None, None]   # FloppyImage objects
        self.track = 0                  # track register
        self.sector = 0
        self.data = 0
        self.intrq = False
        self.busy = False
        self.cycles = 0
        self.selected = -1
        self.side = 0
        self.motor_on = False
        self._motor_until = 0
        self._physical = [0] * 4        # head position, per drive
        self._direction = 1
        self._status_bits = TRKZERO | NOT_READY
        self._queue = []                # read bytes, FIFO
        self._write_data = None         # bytes[] while writing a sector
        self._write_size = 0
        self._write_target = None
        self._write_dam = 0xFB
        self._write_track = None
        self._write_expected = 0
        self._pending = None            # {'delay', 'action'}
        self._done = None               # {'delay', 'bits'}
        self._cmd = 0
        self._type = None

    # ------------------------------------------------------------- wiring
    def attach(self, drive: int, image) -> None:
        if not 0 <= drive < 4:
            raise ValueError("Model I has drives 0-3")
        self.drives[drive] = image

    def set_bus(self, bus) -> None:
        self.bus = bus

    def _set_intrq(self, state: bool) -> None:
        self.intrq = bool(state)
        if self.bus is not None:
            self.bus.set_disk_irq(self.intrq)

    def get_drive(self):
        return self.drives[self.selected] if 0 <= self.selected < 4 else None

    def has_media(self) -> bool:
        return any(drive is not None for drive in self.drives)

    # ---------------------------------------------------------- time/base
    def select(self, value: int) -> None:
        """Write the 0x37E0-3 drive/side latch.

        Bit 3 selects side 1 only when at least one of drives 0-2 is also
        selected; otherwise it selects drive 3.  Any valid drive selection
        clears NOTRDY and retriggers the motor one-shot.  [C per xtrs]
        """
        lines = value & 0x0F
        self.side = 1 if (lines & 0x08 and lines & 0x07) else 0
        if self.side:
            lines &= ~0x08
        self.selected = lines.bit_length() - 1 if lines else -1
        drive = self.get_drive()
        if drive is None:
            self._status_bits |= NOT_READY
        else:
            self._status_bits &= ~NOT_READY
        if self.selected >= 0:
            self.motor_on = True
            self._motor_until = self.cycles + MOTOR_CYCLES

    def tick(self, cycles: int) -> None:
        """Advance the 1 MHz FDC clock; complete delayed commands."""
        if cycles <= 0:
            return
        self.cycles += cycles
        if self.motor_on and self.cycles >= self._motor_until:
            self.motor_on = False
            self._status_bits |= NOT_READY
        if self._pending is not None:
            self._pending['delay'] -= cycles
            if self._pending['delay'] <= 0:
                pending, self._pending = self._pending, None
                action = pending['action']
                if action is not None:
                    action()
                if not self._queue and self._write_data is None \
                        and self._write_track is None:
                    self._finish()
        if self._done is not None and self._pending is None:
            self._done['delay'] -= cycles
            if self._done['delay'] <= 0:
                done, self._done = self._done, None
                self._finish(done['bits'])

    def _schedule(self, delay: int, action=None) -> None:
        self._pending = {'delay': max(0, delay), 'action': action}
        if delay <= 0:
            pending, self._pending = self._pending, None
            if action is not None:
                action()
            if not self._queue and self._write_data is None \
                    and self._write_track is None:
                self._finish()

    def _finish(self, bits: int = 0) -> None:
        self.busy = False
        self._pending = None
        self._done = None
        self._status_bits = (self._status_bits & ~(
            BUSY | DRQ | LOST_DATA)) | bits
        self._set_intrq(True)

    def _schedule_done(self, bits: int = 0, delay: int = COMMAND_DELAY):
        self._done = {'bits': bits, 'delay': max(0, delay)}
        if delay <= 0:
            done, self._done = self._done, None
            self._finish(done['bits'])

    # -------------------------------------------------------------- reads
    def status_read(self) -> int:
        # Absence of the controller itself is handled by the bus (the FDC
        # window floats high only when no EI is fitted); with an EI and no
        # disk, the 1771 reports NOT READY.
        self._set_intrq(False)          # any status read clears INTRQ
        return self.status()

    def status(self) -> int:
        value = self._status_bits
        if self.busy:
            value |= BUSY
        if self._queue or self._write_data is not None \
                or self._write_track is not None:
            value |= DRQ
        if self.get_drive() is None or self._status_bits & NOT_READY:
            value |= NOT_READY
        # Bit 2 is TRACK ZERO only for Type I/IV commands.  Type II/III use
        # the same bit for LOST DATA, so reporting the head's physical track
        # there made TRSDOS 2.3 abort its SYS0/SYS decompression with
        # ``DISK ERROR`` while reading track 0.  [C per WD1771 data sheet]
        if self._type in (None, 'I', 'IV'):
            if self.selected < 0 or self._physical[self.selected] == 0:
                value |= TRKZERO
        return value & 0xFF

    def read(self, reg: int) -> int:
        reg &= 3
        if reg == REG_STATUS:
            return self.status_read()
        if reg == REG_TRACK:
            return self.track
        if reg == REG_SECTOR:
            return self.sector
        if self._queue:
            self.data = self._queue.pop(0)
            if not self._queue:
                self._schedule_done()
        return self.data

    # ------------------------------------------------------------- writes
    def write(self, reg: int, value: int) -> None:
        reg &= 3
        value &= 0xFF
        if reg == REG_STATUS:
            self.command(value)
            return
        if reg == REG_DATA and self._write_data is not None:
            # The 1771 requests each byte with DRQ during a Write Sector.
            self.data = value
            self._write_data.append(value)
            if len(self._write_data) >= self._write_size:
                self._flush_sector_write()
            return
        if reg == REG_DATA and self._write_track is not None:
            # Write Track consumes the formatted byte stream until the
            # controller is terminated (or the expected track length).
            self.data = value
            self._write_track.append(value)
            if len(self._write_track) >= self._write_expected:
                self._flush_track_write()
            return
        if not self.busy:
            if reg == REG_TRACK:
                self.track = value
            elif reg == REG_SECTOR:
                self.sector = value
            elif reg == REG_DATA:
                self.data = value

    def command(self, cmd: int) -> None:
        cmd &= 0xFF
        self._set_intrq(False)
        if self.busy and cmd & 0xF0 != 0xD0:
            return                      # only Force Interrupt is accepted
        self._cmd = cmd
        high = cmd & 0xF0
        if high == 0xD0:
            self._force_interrupt(cmd)
        elif high < 0x80:
            self._type_i(cmd)
        elif high in (0x80, 0x90, 0xA0, 0xB0):
            self._type_ii(cmd)
        elif high in (0xC0, 0xE0, 0xF0):
            self._type_iii(cmd)

    # ------------------------------------------------------------ type I
    def _type_i(self, cmd: int) -> None:
        op = cmd & 0xF0
        delay = STEP_CYCLES[cmd & 0x03]
        head = HEAD_LOADED if cmd & 0x08 else 0
        verify = bool(cmd & 0x04)
        if head:
            delay += HEAD_LOAD_CYCLES

        def action():
            physical = self._physical[self.selected] \
                if self.selected >= 0 else 0
            if op == 0x00:               # restore
                self._direction = -1
                self.track = 0
                physical = 0
            elif op == 0x10:             # seek
                delta = self.data - self.track
                self._direction = 1 if delta > 0 else -1
                self.track = self.data
                physical = max(0, physical + delta)
            else:
                if op in (0x40, 0x50):   # step in
                    self._direction = 1
                elif op in (0x60, 0x70): # step out
                    self._direction = -1
                physical = max(0, physical + self._direction)
                if op & 0x10:            # "update" versions
                    self.track = max(0, min(255, self.track +
                                            self._direction))
            if self.selected >= 0:
                self._physical[self.selected] = physical
            result = head | (TRKZERO if physical == 0 else 0)
            drive = self.get_drive()
            if drive is not None and drive.write_protected:
                result |= WRITE_PROTECT
            if verify and (drive is None or physical != self.track or
                           drive.first_on_track(self.track) is None):
                result |= SEEK_ERROR
            self._status_bits = result

        self._type = 'I'
        self.busy = True
        self._status_bits = 0
        self._queue = []
        self._write_data = None
        self._write_track = None
        self._schedule(delay, action)

    # ----------------------------------------------------------- type II
    def _type_ii(self, cmd: int) -> None:
        high = cmd & 0xF0
        writing = high in (0xA0, 0xB0)
        head = HEAD_LOADED if cmd & 0x04 else 0
        drive = self.get_drive()
        self._type = 'II'
        self.busy = True
        self._status_bits = 0
        self._queue = []
        self._write_data = None
        self._write_track = None
        if drive is None:
            self._status_bits = NOT_READY
            self._schedule_done(NOT_READY, 0)
            return
        if self._physical[self.selected] != self.track:
            self._status_bits = RECORD_NOT_FOUND
            self._schedule_done(RECORD_NOT_FOUND, 0)
            return
        if writing and drive.write_protected:
            self._status_bits = WRITE_PROTECT | WRITE_FAULT
            self._schedule_done(WRITE_PROTECT | WRITE_FAULT, 0)
            return
        dam = DAM_COMMAND[cmd & 3] if writing else 0xFB

        def locate():
            sec = drive.find(self.track, self.sector, side=self.side)
            if sec is None:
                self._status_bits = RECORD_NOT_FOUND
                return
            if writing:
                self._write_target = sec
                self._write_size = sec.length
                self._write_dam = dam
                self._write_data = []
                self._status_bits = 0
            else:
                self._status_bits = DAM_STATUS.get(sec.dam, 0) | (
                    CRC_ERROR if sec.crc_error else 0)
                self._queue = list(sec.data)

        delay = SECTOR_DELAY + (HEAD_LOAD_CYCLES if head else 0)
        self._schedule(delay, locate)
        if writing and self._pending is None:   # immediate error path
            return

    def _flush_sector_write(self) -> None:
        target = self._write_target
        drive = self.get_drive()
        if target is not None and drive is not None and self._write_data:
            drive.write_sector(target,
                               bytes(self._write_data[:self._write_size]),
                               self._write_dam)
        self._write_data = None
        self._write_target = None
        self._schedule_done()

    # ---------------------------------------------------------- type III
    def _type_iii(self, cmd: int) -> None:
        high = cmd & 0xF0
        head = HEAD_LOADED if cmd & 0x04 else 0
        drive = self.get_drive()
        self._type = 'III'
        self.busy = True
        self._status_bits = 0
        self._queue = []
        self._write_data = None
        self._write_track = None
        if drive is None:
            self._status_bits = NOT_READY
            self._schedule_done(NOT_READY, 0)
            return
        delay = SECTOR_DELAY + (HEAD_LOAD_CYCLES if head else 0)

        if high == 0xC0:                # Read Address
            def read_address():
                sec = drive.first_on_track(self.track, self.side)
                if sec is None:
                    self._status_bits = RECORD_NOT_FOUND
                    return
                sector_id = drive.address_sector(sec)
                self.sector = sector_id  # 1771 returns the sector ID
                fields = [0xFE, sec.track, sec.side, sector_id,
                          sec.length_code]
                crc = crc16(fields, sec.density)
                self._status_bits = 0
                self._queue = fields[1:] + [crc >> 8, crc & 0xFF]
            self._schedule(delay, read_address)
        elif high == 0xE0:              # Read Track
            def read_track():
                self._status_bits = 0
                self._queue = list(drive.raw_track(self.track, self.side))
            self._schedule(delay, read_track)
        else:                           # Write Track / format
            self._write_track = []
            self._write_expected = len(drive.raw_track(self.track, self.side))
            self._schedule(delay)

    def _flush_track_write(self) -> None:
        stream = bytes(self._write_track or [])
        self._write_track = None
        drive = self.get_drive()
        sectors = []
        for pos in range(max(0, len(stream) - 7)):
            if stream[pos] != 0xFE:
                continue
            id_bytes = list(stream[pos:pos + 5])
            _, track, side, sector, code = id_bytes
            length = SECTOR_LENGTHS.get(code, 256)
            id_crc = crc16(id_bytes)
            if stream[pos + 5] != id_crc >> 8 or \
                    stream[pos + 6] != id_crc & 0xFF:
                continue
            dam_pos = next((p for p in range(pos + 7,
                                             min(len(stream), pos + 64))
                            if stream[p] in DAM_STATUS), None)
            if dam_pos is None:
                continue
            payload = stream[dam_pos + 1:dam_pos + 1 + length]
            sectors.append(Sector(track, sector, bytearray(payload),
                                  side=side, dam=stream[dam_pos],
                                  length_code=code))
        if drive is not None:
            drive.format_track(self.track, self.side, sectors)
            self._physical[self.selected] = self.track
        self._schedule_done()

    # ------------------------------------------------------------ type IV
    def _force_interrupt(self, cmd: int) -> None:
        self.busy = False
        self._pending = None
        self._done = None
        self._queue = []
        self._write_data = None
        self._write_track = None
        self._type = 'IV'
        physical = self._physical[self.selected] if self.selected >= 0 else 0
        self._status_bits = (HEAD_LOADED if cmd & 0x08 else 0) | (
            TRKZERO if physical == 0 else 0)
        # D0 terminates without interrupt; D8 (I3) raises INTRQ immediately.
        self._set_intrq(bool(cmd & 0x08))
