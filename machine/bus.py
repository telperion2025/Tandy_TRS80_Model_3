"""Model III system bus: memory map, I/O ports, interrupt latches.

Implements the map from docs/trs80-model-3/port-tables.md (TRM p. 14 ff.):

    0x0000-0x37E7  ROM (14K Rev C set; 0x37E8/E9 are printer aliases)
    0x37E8/0x37E9  line-printer status (read) -- deleted from the ROMC* strobe
    0x3800-0x3BFF  keyboard (KYBD*; address bits 0-2..7 select the row,
                   data bits the column; a pressed key reads as a SET bit)
    0x3C00-0x3FFF  video RAM (VID*)
    0x4000-0xFFFF  RAM (16K stock; we fit 48K -- jumper S-T/R-P/EE-FF machines)

I/O ports 0xE0/0xE4/0xE8-0xEB/0xEC/0xF0-0xF4/0xF8/0xFF per the port table.
There is no port 0xFE on the Model III.

Cassette (Stage 2) and the optional WD1793 (Stage 4) are real; RS-232 is
still an idle stub.  With no FDC fitted the 0xF0-0xF3 window floats high so
the ROM's cold-boot probe falls through to `Cass?` exactly as on a diskless
machine.  The interrupt latches and mask registers are real because the ROM's
keyboard polling, RTC clock and disk loader depend on them.  [C] marks
confidence per house convention.
"""
from z80 import Bus
from machine.fdc import WD1793

# Model III raster, in CPU T-states (TRM section on video timing).  HDRV is
# 15.840 kHz against a 2.0275 MHz CPU, so one scan line is 128 T; 64 of the
# 80 character slots are displayed and the last 16 are horizontal blanking.
# Fourteen character-generator lines are blanked per frame on a 50 Hz unit
# (row counter modulo 26, rows 0-15 displayed).  [C]
VIDEO_T_PER_LINE = 128
VIDEO_HBLANK_START = 104
VIDEO_ACTIVE_LINES = 16 * 12
VIDEO_ROWS_50HZ = 26


class Model3Bus(Bus):
    """The Model III address space, separate from the CPU core."""

    # FDC variant: Model III uses the FD1793; Model 4 overrides this with
    # the WD1773.  Both share the register/command law.
    fdc_class = WD1793

    def __init__(self, rom: bytes, ram_size: int = 0xC000,
                 fdc: bool = False):
        # 14K ROM image, already the verified Rev C binary.
        assert len(rom) == 0x3800, "Model III ROM must be exactly 14K"
        self.rom = rom
        # RAM from 0x4000 up; 16K stock, 48K is the common fitted maximum.
        self.ram = bytearray(ram_size)
        # Video RAM is its own 1K window (VID* strobe), readable as memory.
        self.vram = bytearray(0x400)
        # Keyboard matrix state lives in the Keyboard object; the bus holds
        # a reference so reads at 0x3800-0x3BFF can interrogate it.
        self.keyboard = None          # set by Model3 after construction

        # --- interrupt state (port 0xE0) -----------------------------------
        # status bits per TRM p. 21: 1 = interrupting.
        self.irq_status = 0x00        # latched requests
        self.irq_mask = 0x00          # written to 0xE0; 1 = enabled

        # --- NMI state (port 0xE4) -----------------------------------------
        self.nmi_mask = 0x00          # bit 7 ENINTRQ, bit 6 ENDRQ
        self.nmi_pending = False      # one-shot edge captured for the CPU
        self.motor_timeout = False    # FDC watchdog, also reported on E4
        self.front_panel_reset = False

        # --- machine-mode latch (port 0xEC write, mirrored in 0xFF reads) --
        # The TRM calls bit 5 DISWAIT but defines 0 = no video waits and
        # 1 = waits enabled; trs80gp's Model III bus trace agrees.  Keep the
        # field name as the raw latch bit for save-state compatibility.
        self.diswait = False         # raw port 0xEC bit 5; 1 enables waits
        self.enextio = False
        self.enaltset = False         # alternate character set
        self.modsel = False           # 1 = 32-char mode
        self.cas_motor = False

        # --- printer --------------------------------------------------------
        # No printer attached: BUSY=0, OUTPAPER=0, UNIT SELECT=0, FAULT=0.
        # (The ROM only polls this if asked to print; zeros are benign.) [C]
        self.printer_status = 0x00
        self.printer_output = []       # captured bytes, for tests/debug

        # --- cassette -------------------------------------------------------
        # Implemented in machine/cassette3.py: motor on the 0xEC mode latch
        # bit 1, data on OUT 0xFC-0xFF bits 1-0, IN 0xFF bit 7 = the
        # 500-baud flipflop and bit 0 = the 1500-baud zero-crossing state.
        # [C per xtrs trs_io.c]
        from machine.cassette3 import Cassette3
        self.cassette = Cassette3()
        self.cas_in_bit500 = 0         # legacy fields kept for Stage 1 tests
        self.cas_in_bit1500 = 0
        self.cas_out = 0
        self.t = 0                      # T-state clock, stamped by Model3.step

        # --- raster wait-state state ---------------------------------------
        # The scheduler stamps `t` at instruction start; the Z80 core passes
        # each WAIT-sample T-state back here so video-RAM accesses can be
        # delayed until BLANK* is asserted.  Counts are cumulative for debug
        # and save-state diagnostics; `last_wait_states` is per instruction.
        self.video_t_per_line = VIDEO_T_PER_LINE
        self.video_hblank_start = VIDEO_HBLANK_START
        self.video_rows = VIDEO_ROWS_50HZ
        self.video_frame_tstates = 40550
        self._vram_waits = 0
        self.last_wait_states = 0

        # --- FDC (WD1793) ----------------------------------------------------
        # Diskless is the default.  Creating the bus with fdc=True (or
        # explicitly mounting a disk) installs the controller; with no FDC
        # fitted the 0xF0-0xF3 window keeps floating high for the ROM probe.
        self.fdc = self.fdc_class(self) if fdc else None

        # --- RTC --------------------------------------------------------------
        # Set by Model3.tick_rtc(); read as status bit 2 of port 0xE0,
        # cleared by any read of port 0xEC.
        self.rtc_pending = False

    # ------------------------------------------------------- video wait logic
    @property
    def video_wait_enabled(self) -> bool:
        """Raw port 0xEC bit 5, per the TRM and trs80gp: 1 enables waits."""
        return self.diswait

    def _is_video_address(self, addr: int) -> bool:
        return 0x3C00 <= addr < 0x4000

    def video_wait_states(self, addr: int, is_write: bool, sample_t: int) -> int:
        """WAIT states for a video-RAM M-cycle sampled at ``sample_t``.

        The fitted BLANK* boundary is horizontal retrace (the last 16 of 80
        character slots, i.e. T 104..127 of each 128-T line) plus the
        undisplayed rows above row 15.  A CPU access outside that window is
        held in WAIT until the next horizontal-retrace boundary.  The TRM also
        describes character-generator blank lines, but trs80gp 2.5.8 bus
        traces keep waiting through those lines, so they are not gated here.
        The plain Z80 bus overrides this with a no-op, keeping Model I and ZEX
        timings intact.  [C per TRM + trs80gp trace fit]
        """
        if not self.video_wait_enabled or not self._is_video_address(addr):
            return 0
        tpl = self.video_t_per_line
        phase = sample_t % tpl
        if phase >= self.video_hblank_start:
            return 0                    # horizontal retrace
        line_in_frame = (sample_t // tpl) % (self.video_rows * 12)
        if line_in_frame >= VIDEO_ACTIVE_LINES:
            return 0                    # vertical retrace / undisplayed rows
        waits = self.video_hblank_start - phase
        self._vram_waits += waits
        # Several M-cycles in one instruction can each be delayed; the
        # machine adds `last_wait_states` to its T-state total after step().
        self.last_wait_states += waits
        return waits

    # ------------------------------------------------------------------ read
    def read(self, addr: int) -> int:
        addr &= 0xFFFF
        if addr < 0x37E8:
            return self.rom[addr]
        if addr in (0x37E8, 0x37E9):
            # Memory-mapped alias of port 0xF8 (LPIN*); deleted from ROMC*.
            return self.printer_status
        if addr < 0x3800:
            # 0x37EA-0x37FF: still ROM.  Only the two printer-alias
            # addresses are deleted from the ROMC* strobe -- the ROM's
            # own CPRMPT message ("Cass?") lives at 0x37F6-0x37FD and
            # the boot code reads it right off the top of the 14K image.
            # (We previously let these addresses fall through to the RAM
            # branch with a negative index, silently returning zeros --
            # the "Cass?" prompt never printed because of it.)  [C]
            return self.rom[addr]
        if 0x3800 <= addr < 0x3C00:
            return self._read_keyboard(addr)
        if 0x3C00 <= addr < 0x4000:
            return self.vram[addr - 0x3C00]
        return self.ram[addr - 0x4000]

    # ----------------------------------------------------------------- write
    def write(self, addr: int, value: int) -> None:
        addr &= 0xFFFF
        value &= 0xFF
        if addr < 0x3800:
            return                     # ROM: writes are silently ignored
        if 0x3800 <= addr < 0x3C00:
            return                     # keyboard: read-only strobe
        if 0x3C00 <= addr < 0x4000:
            self.vram[addr - 0x3C00] = value
            return
        self.ram[addr - 0x4000] = value

    # ------------------------------------------------------------- keyboard
    def _read_keyboard(self, addr: int) -> int:
        """KYBD* read.  The low 8 address bits select the row via a
        one-of-eight decoder: 0x3801=row0 (@-G) .. 0x3880=row7 (shifts).
        Any address with a non-power-of-two pattern (or 0x3800 itself)
        selects no row and reads 0x00.  Polarity: a PRESSED key reads as
        a SET bit -- proven from the ROM's own scan loop at 0x33BF:
        `ld a,(bc) / ld e,a / xor (hl) / and e / jr nz,KEYDWN`, where the
        AND detects newly-set bits as key-downs, and the arrow/CONTROL
        test `bit 4,(hl) / jr z` treats a set bit as pressed.  [C]
        (The port-tables note "open-collector pull-down" describes the
        electrical drive, not the read-back bit sense.)"""
        if self.keyboard is None:
            return 0x00
        rowbits = addr & 0xFF
        if rowbits == 0 or (rowbits & (rowbits - 1)) != 0:
            return 0x00
        row = rowbits.bit_length() - 1  # 1->0, 2->1, ... 128->7
        return self.keyboard.rows[row] & 0xFF   # set bit = key held down

    # ---------------------------------------------------------------- I/O in
    def port_in(self, port: int) -> int:
        port &= 0xFF
        if port == 0xE0:
            # RDINTSTATUS* is ACTIVE LOW: a CLEAR bit means "source inter-
            # rupting", an idle machine reads 0xFF.  Proof from the ROM's
            # own POLL handler at 0x35C2: `in a,(maskprt) / rra / jp nc,...`
            # dispatches to each handler when its bit is CLEAR, and falls
            # out to NOPOLL when every bit is SET.  (The TRM p.21 note
            # "1 = interrupting" has the sense inverted; docs/trs80-
            # model-3/port-tables.md carries the Stage 1 correction.)  [C]
            return 0xFF ^ (self.irq_status & 0x7F)
        if port == 0xE4:
            # Active low: bit 7 FDC INT (0=req), bit 6 motor timeout,
            # bit 5 front-panel reset (0 = true).
            v = 0xFF
            if self.fdc and self.fdc.intrq:
                v &= ~0x80
            if self.motor_timeout:
                v &= ~0x40
            if self.front_panel_reset:
                v &= ~0x20
            return v
        if port == 0xE8:
            return 0x00                # modem status: idle [S]
        if port == 0xEA:
            return 0x00                # UART status: idle [S]
        if port == 0xEB:
            return 0x00                # UART receive: empty [S]
        if port == 0xEC:
            # RTCIN*: reading clears the RTC interrupt latch.
            self.rtc_pending = False
            self._update_irq()
            return 0xFF                # no meaningful data on this read
        if 0xF0 <= port <= 0xF3:
            return self._fdc_read(port)
        if port == 0xF8:
            return self.printer_status
        if port == 0xFF:
            # CASIN*: bit 7 = the 500-baud flipflop, bit 0 = the 1500-baud
            # zero-crossing state (xtrs cassette_lastnonzero == 1), bits 1-5
            # mirror the 0xEC mode latch.  Reading acknowledges the cassette
            # rise/fall interrupt latches (bits 0/1 of status, active low).
            # Transitions themselves are delivered by cas_tick() from the
            # scheduler, not here -- the 1500-baud read is interrupt-driven.
            # [C per xtrs trs_cassette_in + trs_io.c]
            self.irq_status &= ~0x03
            ff, b1500 = self.cassette.in_ff()
            self._update_irq()
            v = (0x80 if ff else 0) | (b1500 & 1)
            v |= (0x20 if self.diswait else 0)
            v |= (0x10 if self.enextio else 0)
            v |= (0x08 if self.enaltset else 0)
            v |= (0x04 if self.modsel else 0)
            v |= (0x02 if self.cas_motor else 0)
            return v
        return 0xFF                    # unmapped: the Model III data bus floats high [S]

    # --------------------------------------------------------------- I/O out
    def port_out(self, port: int, value: int) -> None:
        port &= 0xFF
        value &= 0xFF
        if port == 0xE0:
            self.irq_mask = value
            self._update_irq()
        elif port == 0xE4:
            # WRNMIMASKREG*: bit 7 enables FDC INTRQ -> NMI, bit 6 enables
            # the motor-timeout source.  Writing clears the pending edge
            # before re-latching a currently asserted source.
            self.nmi_mask = value
            self.nmi_pending = False
            if ((value & 0x80 and self.fdc and self.fdc.intrq) or
                    (value & 0x40 and self.motor_timeout)):
                self.nmi_pending = True
        elif port == 0xE8:
            pass                       # UART master reset [S]
        elif port == 0xE9:
            pass                       # baud-rate load [S]
        elif port == 0xEA:
            pass                       # UART/modem control [S]
        elif port == 0xEB:
            pass                       # UART transmit [S]
        elif port == 0xEC:
            # MOD OUT latch (TRM p. 20).  Bit 1 is the cassette motor
            # (xtrs: "cassette motor is on D1"); edge handling lives in
            # the Cassette3 object.  [C]
            self.diswait = bool(value & 0x20)   # 1 = video waits enabled [C]
            self.enextio = bool(value & 0x10)
            self.enaltset = bool(value & 0x08)
            self.modsel = bool(value & 0x04)
            self.cas_motor = bool(value & 0x02)
            self.cassette.motor_set(self.cas_motor, self.t)
        elif 0xF0 <= port <= 0xF3:
            self._fdc_write(port, value)
        elif port == 0xF4:
            if self.fdc:
                self.fdc.select(value)
        elif port == 0xF8:
            self.printer_output.append(value)
        elif 0xFC <= port <= 0xFF:
            # Cassette DATA, bits 1-0 (xtrs: trs_cassette_out(value & 3)).
            # The T stamp is applied by Model3.step after the instruction.
            self.cas_out = value
            self.cassette.out(value)

    # ---------------------------------------------------------------- helpers
    def _fdc_read(self, port):
        if self.fdc:
            return self.fdc.read(port - 0xF0)
        # No controller fitted: the data bus floats high on the Model III,
        # so the CPU reads 0xFF from every WD1793 port.  This is what the
        # ROM's disk probe at 0x3492 relies on: `in a,(0xF0) / inc a /
        # jp z,CASMSG` -- 0xFF+1 wraps to 0, Z is set, and the boot goes
        # straight to the cassette prompt with no 65535-iteration timeout.
        # (Returning 0x00 here made the ROM believe a controller existed
        # and grind through two ~6 s restore-wait loops on every boot.)
        # [C]
        return 0xFF

    # -------------------------------------------------------------- helpers
    def cas_tick(self, t: int) -> None:
        """Scheduler hook (Model3.step, before the INT line is computed):
        deliver scripted cassette transitions up to T-state t and fold
        rise/fall hits into the interrupt latch, but ONLY for bits the
        mask enables (xtrs: `interrupt_latch = (latch & ~bit) |
        (mask & bit)`).  The ROM's IN 0xFF acknowledges the bits.  [C]"""
        cas = self.cassette
        cas.update(t)
        if cas.pending_rise and (self.irq_mask & cas.CASSRISE_BIT):
            self.irq_status |= cas.CASSRISE_BIT
        if cas.pending_fall and (self.irq_mask & cas.CASSFALL_BIT):
            self.irq_status |= cas.CASSFALL_BIT
        cas.pending_rise = cas.pending_fall = False

    def _fdc_write(self, port, value):
        if self.fdc:
            self.fdc.write(port - 0xF0, value)

    # ------------------------------------------------------- Stage 4 wiring
    def attach_fdc(self) -> WD1793:
        """Install the optional FDC; a bare machine stays diskless."""
        if self.fdc is None:
            self.fdc = self.fdc_class(self)
        return self.fdc

    def mount_disk(self, drive: int, image) -> None:
        """Mount a :class:`machine.disk.FloppyImage` (installs FDC if needed)."""
        self.attach_fdc().attach(drive, image)

    def fdc_intrq(self) -> None:
        """Called by the FDC on a low-to-high INTRQ edge."""
        if self.nmi_mask & 0x80:
            self.nmi_pending = True

    def fdc_motor_timeout(self) -> None:
        """Called by the FDC when the drive motor-watchdog expires."""
        self.motor_timeout = True
        if self.nmi_mask & 0x40:
            self.nmi_pending = True

    def take_nmi(self) -> bool:
        """Consume one edge for the CPU; NMI is one-shot, not a level."""
        pending = self.nmi_pending
        self.nmi_pending = False
        return pending

    def tick(self, tstates: int) -> None:
        """Advance optional disk hardware by the instruction's T-states."""
        if self.fdc is not None:
            self.fdc.tick(tstates)

    def _update_irq(self):
        """Recompute irq_status from sources.  The mask register only gates
        the INT line (which the Model3 scheduler watches), not the status
        read-back."""
        if self.rtc_pending:
            self.irq_status |= 0x04
        else:
            self.irq_status &= ~0x04
