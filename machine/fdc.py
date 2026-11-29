"""Western Digital WD1793 for the Model III disk controller.

The 1793 is wired to I/O ports ``0xF0-0xF3`` (status/command, track, sector,
data) with drive/density/side select on ``0xF4``.  Its INTRQ reaches the CPU
through the NMI latch at port ``0xE4`` (bit 7 enable on write, active-low
status on read).  The scheduler advances this controller in 1 MHz FDC cycles
derived from the CPU's 2.0275 MHz T-states; the FDC clock is therefore
``tstates / 2.0275``.  [C per TRM pp. 20-22, 45 and Tim Mann's WD179x notes]

Command bodies follow the 179x Type I-IV table.  Media comes from a
:class:`machine.disk.FloppyImage`.  Status bit meanings change with command
type: bit 2 is TRACK ZERO for Type I but LOST DATA for Type II/III, which is
why the Model III ROM's post-boot read checks ``status & 0x1C == 0``.
"""
from machine.disk import SECTOR_CODES, SECTOR_LENGTHS, Sector, crc16

BUSY = 0x01
INDEX = 0x02
TRKZERO = 0x04
CRC_ERROR = 0x08
RECORD_NOT_FOUND = 0x10
SEEK_ERROR = 0x10
HEAD_LOADED = 0x20
LOST_DATA = 0x04
DRQ = 0x02
WRITE_FAULT = 0x20
WRITE_PROTECT = 0x40
NOT_READY = 0x80
DELETED_DAM = 0x20                 # WD179x: only status bit 5 varies

TS_PER_CYCLE = 2.0275
STEP_CYCLES = (6_000, 12_000, 20_000, 40_000)
HEAD_LOAD_CYCLES = 30_000
DELAY_15MS_CYCLES = 15_000          # Type II/III E flag [C per FD1793 data sheet]
MOTOR_CYCLES = 2_000_000
SECTOR_DELAY = 1_000
COMMAND_DELAY = 64
DEFAULT_INDEX_PERIOD = 200_000      # 300 RPM, 200 ms/revolution
DEFAULT_INDEX_WIDTH = 1_000
WATCHDOG_CYCLES = 1_024             # hardware wait-state cap, not a byte time [C]
MAX_TRACK_BYTES = 0x4000            # largest DMK track buffer we accept

REG_STATUS = 0
REG_TRACK = 1
REG_SECTOR = 2
REG_DATA = 3


class WD1793:
    """Register-level WD1793 with four optional drives."""

    # Per-controller timings, in 1 MHz FDC cycles, kept as class attributes so
    # a compatible controller can override them without touching this law.
    # Defaults are the Model III FD1793 values: 6/12/20/40 ms steps, 30 ms
    # head-load settle and 15 ms Type II/III E settle.  [C per FD1793 sheet]
    step_cycles = STEP_CYCLES
    head_load_cycles = HEAD_LOAD_CYCLES
    settle_cycles = DELAY_15MS_CYCLES
    command_commit_cycles = 0          # FD1793: original fixed command delay

    def __init__(self, bus=None, index_period: int = DEFAULT_INDEX_PERIOD,
                 index_width: int = DEFAULT_INDEX_WIDTH):
        self.bus = bus
        self.drives = [None, None, None, None]
        self.track = 0
        self.sector = 0
        self.data = 0
        self.intrq = False
        self.busy = False
        self.cycles = 0.0
        self.index_period = index_period
        self.index_width = index_width
        self.index = False
        self.selected = -1
        self.side = 0
        self.density = 1              # the ROM selects MFM before booting
        self.wait_states = False
        self.precomp = False
        self.motor_on = False
        self._motor_until = 0.0
        self._physical = [0] * 4
        self._direction = 1
        self._status_bits = 0
        self._queue: list[int] = []
        self._queue_pos = 0
        self._sector_ranges: list[tuple[int, int, int]] = []
        self._drq_at = 0.0
        self._multi = False
        self._write_data: list[int] | None = None
        self._write_size = 0
        self._write_targets: list = []
        self._write_lengths: list[int] = []
        self._write_dam = 0xFB
        self._write_track: list[int] | None = None
        self._write_expected = 0
        self._pending = None
        self._done = None
        self._cmd = 0
        self._type = 'I'

    # ------------------------------------------------------------- wiring
    def set_bus(self, bus) -> None:
        self.bus = bus

    def attach(self, drive: int, image) -> None:
        if not 0 <= drive < 4:
            raise ValueError("Model III has drives 0-3")
        self.drives[drive] = image

    def get_drive(self):
        return self.drives[self.selected] if 0 <= self.selected < 4 else None

    def has_media(self) -> bool:
        return any(d is not None for d in self.drives)

    def _set_intrq(self, state: bool) -> None:
        was = self.intrq
        self.intrq = bool(state)
        if self.bus is not None:
            if self.intrq and not was:
                self.bus.fdc_intrq()
            elif not self.intrq and was:
                clear = getattr(self.bus, "fdc_intrq_clear", None)
                if clear is not None:
                    clear()

    def select(self, value: int) -> None:
        """Write the DRVSEL latch at port 0xF4 [C per TRM p. 20]."""
        self.density = 1 if value & 0x80 else 0
        self.wait_states = bool(value & 0x40)
        # WD1773 pin 20 is muxed: RDY normally, ENP (host precomp) only while
        # WG is true.  Latch the host bit, but apply no cycle-exact flux
        # precomp, and never let bit 5 alone clear NOT_READY -- only the
        # drive-select lines below control that.  [C per WD177X data sheet]
        self.precomp = bool(value & 0x20)
        self.side = 1 if value & 0x10 else 0
        lines = value & 0x0F
        self.selected = lines.bit_length() - 1 if lines else -1
        if self.selected >= 0:
            self.motor_on = True
            self._motor_until = self.cycles + MOTOR_CYCLES
            self._status_bits &= ~NOT_READY
            if self.bus is not None:
                self.bus.motor_timeout = False
        else:
            self._status_bits |= NOT_READY

    # --------------------------------------------------------------- clock
    def tick(self, tstates: int) -> None:
        """Advance the 1 MHz FDC clock by ``tstates`` CPU T-states."""
        if tstates <= 0:
            return
        delta = tstates / TS_PER_CYCLE
        self.cycles += delta
        phase = self.cycles % self.index_period
        # A stopped spindle emits no index pulses.  [C per drive hardware]
        self.index = self.motor_on and phase < self.index_width
        if self.motor_on and self.cycles >= self._motor_until:
            self.motor_on = False
            self.index = False
            self._status_bits |= NOT_READY
            if self.bus is not None:
                self.bus.fdc_motor_timeout()
        if self._pending is not None:
            self._pending['delay'] -= delta
            if self._pending['delay'] <= 0:
                pending, self._pending = self._pending, None
                action = pending['action']
                if action is not None:
                    action()
                if not self._queue and self._write_data is None \
                        and self._write_track is None:
                    self._finish()
        # The 179x latches LOST DATA if DRQ is not serviced in time.  On the
        # Model III the limit is a 1024-FDC-cycle hardware wait-state cap,
        # not the nominal byte time; keep the fixed watchdog unchanged.  [C]
        if self._queue and self.cycles - self._drq_at >= WATCHDOG_CYCLES:
            self._queue.clear()
            self._schedule_done(LOST_DATA)
        if self._done is not None and self._pending is None:
            self._done['delay'] -= delta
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
        self._status_bits = (self._status_bits & ~(BUSY | DRQ | LOST_DATA)) \
            | bits
        self._set_intrq(True)

    def _schedule_done(self, bits: int = 0, delay: int = COMMAND_DELAY):
        self._done = {'bits': bits, 'delay': max(0, delay)}
        if delay <= 0:
            done, self._done = self._done, None
            self._finish(done['bits'])

    def _load_queue(self, data, ranges=None) -> None:
        """Stage read bytes for DRQ and stamp the hardware-capped watchdog."""
        self._queue = list(data)
        self._sector_ranges = list(ranges or [])
        self._queue_pos = 0
        self._drq_at = self.cycles

    # -------------------------------------------------------------- reads
    def status(self) -> int:
        value = self._status_bits & 0xFF
        if self.busy:
            value |= BUSY
        if self.get_drive() is None or self._status_bits & NOT_READY:
            value |= NOT_READY
        if self._type in ('I', 'IV'):
            if self.index:
                value |= INDEX
            physical = self._physical[self.selected] \
                if self.selected >= 0 else 0
            if physical == 0:
                value |= TRKZERO
        else:
            if self._queue or self._write_data is not None \
                    or self._write_track is not None:
                value |= DRQ
        return value & 0xFF

    def status_read(self) -> int:
        self._set_intrq(False)         # any F0 read acknowledges INTRQ
        return self.status()

    def read(self, reg: int) -> int:
        reg &= 3
        if reg == REG_STATUS:
            return self.status_read()
        if reg == REG_TRACK:
            return self.track & 0xFF
        if reg == REG_SECTOR:
            return self.sector & 0xFF
        if self._queue:
            self.data = self._queue.pop(0)
            self._queue_pos += 1
            # Every serviced byte rearms the hardware-capped DRQ watchdog.
            self._drq_at = self.cycles
            for start, end, sector_id in self._sector_ranges:
                if start < self._queue_pos <= end:
                    # WD1793 m=1 advances the sector register as each record
                    # is consumed.  [C per FD1793 data sheet]
                    self.sector = sector_id
                    break
            if not self._queue:
                self._schedule_done()
        return self.data & 0xFF

    # ------------------------------------------------------------- writes
    def write(self, reg: int, value: int) -> None:
        reg &= 3
        value &= 0xFF
        if reg == REG_STATUS:
            self.command(value)
            return
        if reg == REG_DATA:
            # DR is writable even while BUSY: the track/sector registers are
            # gated, but the data register is a plain latch.  CP/M's bootstrap
            # loads the next seek track into DR before the previous read has
            # released BUSY, so gating this register sent it to the last byte
            # read from the disk instead.  [C per WD179x data sheet]
            self.data = value
            if self._write_data is not None:
                self._write_data.append(value)
                if len(self._write_data) >= self._write_size:
                    self._flush_sector_write()
            elif self._write_track is not None:
                self._write_track.append(value)
                if len(self._write_track) >= self._write_expected:
                    self._flush_track_write()
            return
        if not self.busy:
            if reg == REG_TRACK:
                self.track = value
            elif reg == REG_SECTOR:
                self.sector = value

    def command(self, cmd: int) -> None:
        cmd &= 0xFF
        self._set_intrq(False)
        if self.busy and cmd & 0xF0 != 0xD0:
            return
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
        # A command write has a short register-commit/recovery interval before
        # the controller begins the timed operation.  The WD1773 data sheet
        # gives 16 us (MFM) / 32 us (FM); 24 cycles at 1 MHz sits inside that
        # window and also keeps polling bootloaders from re-issuing a Type I
        # command in the status-read gap.  [C per WD177X data sheet]
        delay = self.step_cycles[cmd & 0x03] + self.command_commit_cycles
        head = HEAD_LOADED if cmd & 0x08 else 0
        verify = bool(cmd & 0x04)
        if head:
            # 30 ms V/head-load settle on both FD1793 and WD1773.  [C]
            delay += self.head_load_cycles

        def action():
            physical = self._physical[self.selected] \
                if self.selected >= 0 else 0
            if op == 0x00:               # Restore
                self._direction = -1
                self.track = 0
                physical = 0
            elif op == 0x10:             # Seek
                delta = self.data - self.track
                self._direction = 1 if delta > 0 else -1
                self.track = self.data & 0xFF
                physical = max(0, physical + delta)
            elif op in (0x20, 0x30):     # Step (T bit 4 updates the track reg)
                physical = max(0, physical + self._direction)
                if op & 0x10:
                    self.track = physical & 0xFF
            elif op in (0x40, 0x50):     # Step In
                self._direction = 1
                physical += 1
                if op & 0x10:
                    self.track = min(255, self.track + 1)
            elif op in (0x60, 0x70):     # Step Out
                self._direction = -1
                physical = max(0, physical - 1)
                if op & 0x10:
                    self.track = max(0, self.track - 1)
            if self.selected >= 0:
                self._physical[self.selected] = physical
            drive = self.get_drive()
            result = head | (TRKZERO if physical == 0 else 0)
            if drive is not None and drive.write_protected:
                result |= WRITE_PROTECT
            if verify and (drive is None or physical != self.track or
                           drive.first_on_track(self.track) is None):
                result |= SEEK_ERROR
            if drive is None:
                result |= NOT_READY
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
        # Type II command bits [C per FD1793 data sheet]:
        #   b4 m = multiple records, b3 S = side compare value,
        #   b2 E = extended settle (15 ms FD1793 / 30 ms WD1773),
        #   b1 C = side-compare enable, b0 a0 = deleted DAM on writes.
        high = cmd & 0xF0
        writing = high in (0xA0, 0xB0)
        settle = self.settle_cycles if cmd & 0x04 else 0
        compare_side = bool(cmd & 0x02)
        side = (cmd >> 3) & 1 if compare_side else self.side
        multi = bool(cmd & 0x10)
        # The WD179x can only write FB/F8 in MFM; FM uses FA for deleted.
        dam = ((0xF8 if self.density else 0xFA) if cmd & 0x01 else 0xFB)
        drive = self.get_drive()
        self._type = 'II'
        self.busy = True
        self._status_bits = 0
        self._queue = []
        self._sector_ranges = []
        self._write_data = None
        self._write_track = None
        self._write_targets = []
        self._write_lengths = []
        if drive is None:
            self._status_bits = NOT_READY
            self._schedule_done(NOT_READY, 0)
            return
        if self.selected < 0 or self._physical[self.selected] != self.track:
            self._status_bits = RECORD_NOT_FOUND
            self._schedule_done(RECORD_NOT_FOUND, 0)
            return
        if writing and drive.write_protected:
            self._status_bits = WRITE_PROTECT | WRITE_FAULT
            self._schedule_done(WRITE_PROTECT | WRITE_FAULT, 0)
            return

        def locate():
            first = drive.find(self.track, self.sector, side=side,
                               density=self.density)
            if first is None:
                self._status_bits = RECORD_NOT_FOUND
                return
            sectors = [first]
            if multi:
                for sector_id in range(first.sector + 1, 256):
                    nxt = drive.find(self.track, sector_id, side=side,
                                     density=self.density)
                    if nxt is None:
                        break
                    sectors.append(nxt)
            if writing:
                self._write_targets = sectors
                self._write_lengths = [sec.length for sec in sectors]
                self._write_size = sum(self._write_lengths)
                self._write_data = []
                self._write_dam = dam
                self._status_bits = 0
            else:
                status = 0
                ranges = []
                data = []
                for sec in sectors:
                    if sec.dam in (0xF8, 0xF9) or (not sec.density and
                                                    sec.dam == 0xFA):
                        status |= DELETED_DAM
                    if sec.crc_error:
                        status |= CRC_ERROR
                    ranges.append((len(data), len(data) + sec.length,
                                   sec.sector))
                    data.extend(sec.data)
                self._status_bits = status
                self._load_queue(data, ranges)

        delay = SECTOR_DELAY + settle
        self._schedule(delay, locate)

    def _flush_sector_write(self) -> None:
        drive = self.get_drive()
        if drive is not None and self._write_data:
            offset = 0
            for sec, length in zip(self._write_targets, self._write_lengths):
                drive.write_sector(sec,
                                   bytes(self._write_data[offset:offset + length]),
                                   self._write_dam)
                offset += length
        self._write_data = None
        self._write_targets = []
        self._write_lengths = []
        self._schedule_done()

    # ---------------------------------------------------------- type III
    def _type_iii(self, cmd: int) -> None:
        # Type III [C per 179x data sheet]: b2 E is an extended settle
        # (15 ms FD1793 / 30 ms WD1773); opcodes C0 Read Address,
        # E0 Read Track, F0 Write Track.
        high = cmd & 0xF0
        settle = self.settle_cycles if cmd & 0x04 else 0
        drive = self.get_drive()
        self._type = 'III'
        self.busy = True
        self._status_bits = 0
        self._queue = []
        self._sector_ranges = []
        self._write_data = None
        self._write_track = None
        if drive is None:
            self._status_bits = NOT_READY
            self._schedule_done(NOT_READY, 0)
            return
        if high == 0xF0 and drive.write_protected:
            self._status_bits = WRITE_PROTECT | WRITE_FAULT
            self._schedule_done(WRITE_PROTECT | WRITE_FAULT, 0)
            return
        delay = SECTOR_DELAY + settle

        if high == 0xC0:               # Read Address
            def read_address():
                sec = next((s for s in drive.sectors
                            if s.track == self.track and s.side == self.side),
                           None)
                if sec is None:
                    self._status_bits = RECORD_NOT_FOUND
                    return
                self.sector = sec.sector & 0xFF
                fields = [0xFE, sec.track & 0xFF, sec.side & 0xFF,
                          sec.sector & 0xFF,
                          SECTOR_CODES.get(sec.length, 1)]
                crc = crc16(fields, sec.density)
                self._status_bits = (CRC_ERROR if sec.crc_error else 0)
                if sec.crc_error:
                    # Hardware returns the bytes as read, including a bad
                    # CRC; do not silently substitute a corrected one.
                    crc ^= 0x0001
                self._load_queue(fields[1:] + [crc >> 8, crc & 0xFF])
            self._schedule(delay, read_address)
        elif high == 0xE0:             # Read Track
            def read_track():
                self._status_bits = 0
                self._load_queue(drive.raw_track(self.track, self.side))
            self._schedule(delay, read_track)
        else:                          # Write Track / format
            self._write_track = []
            # A format stream ends with a Force Interrupt command, not a
            # byte count; 0x4000 is the largest DMK track buffer we accept.
            self._write_expected = MAX_TRACK_BYTES
            self._schedule(delay)

    def _commit_track(self, stream: bytes) -> None:
        from machine.disk import DAMS
        drive = self.get_drive()
        sectors = []
        for pos in range(max(0, len(stream) - 6)):
            if stream[pos] != 0xFE:
                continue
            id_bytes = list(stream[pos:pos + 5])
            _, track_id, side, sector_id, code = id_bytes
            length = SECTOR_LENGTHS.get(code, 256)
            good_crc = crc16(id_bytes, self.density)
            crc_ok = int.from_bytes(stream[pos + 5:pos + 7], 'big') == good_crc
            dam_pos = next((p for p in range(pos + 7,
                                             min(len(stream), pos + 64))
                            if stream[p] in DAMS), None)
            if dam_pos is None:
                continue
            payload = stream[dam_pos + 1:dam_pos + 1 + length]
            sectors.append(Sector(track_id, sector_id, bytearray(payload),
                                  side=side, dam=stream[dam_pos],
                                  density=self.density, length_code=code,
                                  crc_error=not crc_ok))
        if drive is not None:
            drive.format_track(self.track, self.side, sectors)
            if self.selected >= 0:
                self._physical[self.selected] = self.track

    def _flush_track_write(self) -> None:
        self._commit_track(bytes(self._write_track or []))
        self._write_track = None
        self._schedule_done()

    # ------------------------------------------------------------ type IV
    def _force_interrupt(self, cmd: int) -> None:
        # A Write Track stream is terminated by Force Interrupt, not by a
        # byte count, so commit the buffered format data here.  [C per 179x]
        if self._write_track is not None:
            self._commit_track(bytes(self._write_track))
        self.busy = False
        self._pending = None
        self._done = None
        self._queue = []
        self._write_data = None
        self._write_track = None
        self._type = 'I'
        physical = self._physical[self.selected] if self.selected >= 0 else 0
        # For Type IV, b3 is i3 (immediate interrupt), NOT the Type I head
        # flag; reporting HEAD_LOADED from it is a spurious status bit.
        self._status_bits = TRKZERO if physical == 0 else 0
        if self.get_drive() is None:
            self._status_bits |= NOT_READY
        # D0 terminates without an interrupt; D8 raises INTRQ immediately.
        self._set_intrq(bool(cmd & 0x08))


class WD1773(WD1793):
    """WD1773: register-compatible with the WD1793, with different timings.

    At 1 MHz the WD1773 step rates are 6/12/20/30 ms and its E/V settle is
    30 ms; the Model III FD1793 keeps 6/12/20/40 ms and 15 ms E.  Command,
    status, DRQ and INTRQ behaviour is inherited unchanged.  [C per WD177X
    data sheet, cross-checked against MAME and xtrs]
    """

    step_cycles = (6_000, 12_000, 20_000, 30_000)
    settle_cycles = 30_000
    command_commit_cycles = 24        # register recovery, 16-32 us [C]
    # head_load_cycles stays at 30 ms (30_000) on both controllers.
