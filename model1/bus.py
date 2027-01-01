# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model I system bus: memory map, EI interrupt latch, Expansion Interface.

Memory map from docs/trs80-model-1/design-spec.md §3, extended for M1-3:

    0x0000-0x0FFF  ROM (Level I) or 0x0000-0x2FFF (Level II)
    0x1000-0x37DB  unmapped, reads 0xFF (bus floats high) [S per xtrs]
    0x37DC-0x37DF  Tic-Toc-80 clock (third-party MSM5832 card) [C]
    0x37E0-0x37E3  EI interrupt latch: read = status (ACTIVE HIGH),
                   and a read ACKNOWLEDGES the timer bit; write = the
                   disk drive/side select latch (the earlier "mask" write
                   was an approximation -- see the note below)
    0x37E4         cassette select (write)
    0x37E8-0x37EB  line printer status (read) / data (write)
    0x37EC-0x37EF  WD1771 FDC (only when an EI is fitted; reads float high
                   as on a diskless machine otherwise)
    0x3800-0x3BFF  keyboard matrix
    0x3C00-0x3FFF  1K video RAM
    0x4000-0xFFFF  RAM

The interrupt polarity is the key Model I / Model III difference: the Model
I latch read returns the latch AS IS (bit set = source requesting), and the
ack-on-read clears the timer bit.  Proven from the Level II ROM's own RST 38H
handler, which reads 0x37E0 and branches per set bit.  [C]

The EI's real 0x37E0-3 write side is the drive-select latch (xtrs
``TRSDISK_SELECT``); a real Model I has no interrupt mask register (xtrs
asserts INT whenever the latch is nonzero).  ``irq_mask`` is retained as an
emulator convenience, writable at I/O port 0xE0, and defaults to all bits so
the unmodified ROMs see the timer interrupt exactly as on real hardware.

An EI is not fitted by default: ``Model1(rom, ei=True)`` (or
``bus.attach_expansion_interface()`` / ``bus.mount_disk()``) installs the
WD1771 FDC, RS-232 UART and MSM5832 clock.  Without it the FDC and serial
windows float high and the clock window is unmapped.
"""
from z80 import Bus


class Model1Bus(Bus):
    """The Model I address space, separate from the CPU core."""

    # Interrupt latch bits (xtrs trs_interrupt.c, cross-checked against the
    # Level II ROM's interrupt handler dispatch):
    #   0x80 = timer (EI 40 Hz clock)   0x40 = disk INTRQ
    TIMER_BIT = 0x80
    DISK_BIT = 0x40

    def __init__(self, rom: bytes, ram_size: int = 0x4000):
        # 4K Level I or 12K Level II; anything else is a caller error.
        assert len(rom) in (0x1000, 0x3000), \
            "Model I ROM must be 4K (Level I) or 12K (Level II)"
        self.rom = rom
        self.ram = bytearray(ram_size)
        self.vram = bytearray(0x400)
        self.keyboard = None          # set by Model1 after construction

        # --- EI interrupt latch / mask --------------------------------------
        # Active high: a SET status bit means "source requesting" (the Model
        # III inverts this; see machine/bus.py).  INT asserts while
        # latch & mask != 0; the mask is an emulator convenience at port 0xE0
        # (a real Model I has no mask register -- the latch itself gates INT).
        self.irq_latch = 0x00
        self.irq_mask = 0xFF

        # --- cassette --------------------------------------------------------
        # Port 0xFF carries the tape interface (motor/data/modesel) and is
        # implemented in model1/cassette.py; 0x37E4 write = cassette UNIT
        # select: bit 0 selects cassette 2 (xtrs trs_cassette_select only
        # implements unit 1 and errors on bit 0 set; no unit-2 hardware is
        # modelled, the bit is just recorded).  Baud rate is pure software
        # timing, NOT this port. [C]
        from model1.cassette import Cassette
        self.cassette = Cassette()
        self.cas_select = False       # 0x37E4 write: bit 0 = cassette 2
        self.cas_in_level = 0         # retained for backwards compatibility
        self.t = 0                     # T-state clock, stamped by Model1.step

        # --- printer ----------------------------------------------------------
        # No printer attached: BUSY=0, OUTPAPER=0, UNIT SELECT=1, FAULT=0.
        # The Model I printer status byte (read 0x37E8): bit 7 BUSY, bit 6
        # OUTPAPER, bit 5 UNIT SELECT, bit 4 FAULT; the ROM only polls it
        # when actually printing.  [C]
        self.printer_status = 0x20
        self.printer_output = []       # captured bytes, for tests/debug

        # --- Expansion Interface (M1-3) -------------------------------------
        # Without an EI fitted the FDC/UART/clock are absent: the FDC window
        # floats high (0xFF), which is the diskless-boot probe the Level II
        # ROM expects.  Model1(ei=True) installs them.
        self.fdc = None
        self.uart = None
        self.clock = None
        self.drvsel = 0x00             # 0x37E0-3 drive/side latch
        self._fdc_acc = 0.0            # fractional 1 MHz FDC clocks

    # ----------------------------------------------------------- expansion
    def attach_expansion_interface(self, uart: bool = True,
                                   clock: bool = True):
        """Fit an EI: WD1771 FDC, optional RS-232 board and Tic-Toc-80."""
        from model1.fdc import WD1771
        from model1.ei import UART, TicToc80Clock
        self.fdc = WD1771(self)
        if uart:
            self.uart = UART()
        if clock:
            self.clock = TicToc80Clock()
        return self.fdc

    def mount_disk(self, drive: int, image) -> None:
        """Mount a :class:`model1.disk.FloppyImage` in an EI drive."""
        if self.fdc is None:
            self.attach_expansion_interface()
        self.fdc.attach(drive, image)

    def set_disk_irq(self, state: bool) -> None:
        """FDC INTRQ -> EI interrupt latch bit 6 (active high)."""
        if state:
            self.irq_latch |= self.DISK_BIT
        else:
            self.irq_latch &= ~self.DISK_BIT

    def tick(self, tstates: int) -> None:
        """Advance EI devices after an instruction (T-states -> 1 MHz FDC)."""
        if self.clock is not None:
            self.clock.tick_cycles(tstates)
        if self.fdc is None:
            return
        # 1.774080 CPU MHz / 1 MHz FDC: carry the fraction so long runs do
        # not drift (the same phase-accumulator approach as the EI hardware).
        self._fdc_acc += tstates * 1_000_000.0 / 1_774_080.0
        cycles = int(self._fdc_acc)
        self._fdc_acc -= cycles
        self.fdc.tick(cycles)

    # ------------------------------------------------------------------ read
    def read(self, addr: int) -> int:
        addr &= 0xFFFF
        if addr < len(self.rom):
            return self.rom[addr]
        if self.clock is not None and 0x37DC <= addr <= 0x37DF:
            return self.clock.read(addr)
        if 0x37E0 <= addr <= 0x37E3:
            # Interrupt latch read: return the status AS IS (active high)
            # and acknowledge the timer bit.  [C per xtrs
            # trs_interrupt_latch_read + the Level II RST 38H handler]
            tmp = self.irq_latch
            self.irq_latch &= ~self.TIMER_BIT
            return tmp
        if 0x37E8 <= addr <= 0x37EB:
            return self.printer_status
        if self.fdc is not None and 0x37EC <= addr <= 0x37EF:
            return self.fdc.read(addr - 0x37EC)
        # 0x37E4 (cassette select) is write-only; the FDC window floats high
        # when no controller is fitted.
        if 0x3000 <= addr < 0x3800:
            return 0xFF
        if 0x3800 <= addr < 0x3C00:
            return self._read_keyboard(addr)
        if addr < 0x4000:
            return 0xFF               # unmapped ROM socket area, floats high
        # Above the fitted RAM the sockets are empty: the bus floats high.
        # The Level I/II RAM-size scan depends on this (write test pattern,
        # read back; a mismatch against 0xFF ends the scan).  [S per xtrs]
        if addr - 0x4000 >= len(self.ram):
            return 0xFF
        return self.ram[addr - 0x4000]

    # ----------------------------------------------------------------- write
    def write(self, addr: int, value: int) -> None:
        addr &= 0xFFFF
        value &= 0xFF
        if self.clock is not None and 0x37DC <= addr <= 0x37DF:
            self.clock.write(addr, value)
            return
        if 0x37E0 <= addr <= 0x37E3:
            # Drive/side select latch: bits 0-3 select drives 0-3 (bit 3 is
            # jumpered as side select on stock EIs, as in xtrs), and any
            # write retriggers the ~1 s motor-on one-shot.  [C]
            self.drvsel = value
            if self.fdc is not None:
                self.fdc.select(value)
            return
        if addr == 0x37E4:
            # Cassette unit select: bit 0 = cassette 2 (only recorded;
            # reads here float high like any unmapped location).  [C per xtrs]
            self.cas_select = bool(value & 0x01)
            return
        if 0x37E8 <= addr <= 0x37EB:
            self.printer_output.append(value)
            return
        if self.fdc is not None and 0x37EC <= addr <= 0x37EF:
            self.fdc.write(addr - 0x37EC, value)
            return
        if addr < 0x3C00:
            return                     # ROM / unmapped / keyboard: ignored
        if addr < 0x4000:
            self.vram[addr - 0x3C00] = value
            return
        if addr - 0x4000 < len(self.ram):
            self.ram[addr - 0x4000] = value

    # ------------------------------------------------------------- keyboard
    def _read_keyboard(self, addr: int) -> int:
        """Model I KYBD decode: each LOW ADDRESS BIT selects a matrix row,
        and the returned byte is the OR of all selected rows (this differs
        from the Model III's one-of-eight decoder).  A pressed key reads
        as a SET bit -- same bit sense as the Model III.  [C per xtrs
        kb_mem_value; the Level II ROM scan at 0x03E3 only ever sets one
        bit at a time, so the OR never masks anything in practice.]"""
        if self.keyboard is None:
            return 0x00
        data = 0
        bits = addr & 0xFF
        for row in range(8):
            if bits & (1 << row):
                data |= self.keyboard.rows[row]
        return data & 0xFF

    # -------------------------------------------------------------- helpers
    def update_irq(self) -> None:
        """Recompute nothing here; the Model1 scheduler derives the INT
        line from latch & mask directly.  Kept for interface symmetry."""
        pass

    # ---------------------------------------------------------------- I/O in
    def port_in(self, port: int) -> int:
        port &= 0xFF
        if self.uart is not None and 0xE8 <= port <= 0xEB:
            return self.uart.port_in(port)
        if port == 0xFF:
            # Cassette port: (modesel ? 0x7F : 0x3F) | flipflop in bit 7.
            # Idle (no tape, motor off) reads 0x3F/0x7F -- NOT 0x00 or 0xFF
            # -- because bits 5-0 are hardwired ones and bit 6 echoes the
            # screen-mode latch.  [C per xtrs trs_io.c `trs_io_in` case 0xFF]
            return self.cassette.in_ff(self.t)
        return 0xFF                    # unmapped ports float high [S]

    # --------------------------------------------------------------- I/O out
    def port_out(self, port: int, value: int) -> None:
        port &= 0xFF
        value &= 0xFF
        if port == 0xE0:
            # Emulator-only interrupt mask; a real Model I has no mask
            # register (see the module docstring).
            self.irq_mask = value
        elif self.uart is not None and 0xE8 <= port <= 0xEB:
            self.uart.port_out(port, value)
        elif port == 0xFF:
            # bit 3 = screen-mode select, bit 2 = cassette motor,
            # bits 1-0 = cassette data -- all decoded by Cassette.
            # [C per xtrs trs_io.c `trs_io_out` case 0xFF]
            self.cassette.out(value)
        # all other ports: unimplemented Expansion Interface hardware
