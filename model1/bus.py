"""Model I system bus: memory map, EI interrupt latch, I/O stubs.

Implements the 1977 base machine (no Expansion Interface devices beyond
the interrupt latch address decode) from docs/trs80-model-1/design-spec.md §3:

    0x0000-0x0FFF  ROM (Level I) or 0x0000-0x2FFF (Level II)
    0x1000-0x37DF  unmapped, reads 0xFF (bus floats high) [S per xtrs]
    0x37E0-0x37E3  EI interrupt latch: read = status (ACTIVE HIGH),
                   and a read ACKNOWLEDGES the timer bit; write = mask
    0x37E4         cassette select (write)
    0x37E8         line printer status (read) / data (write)
    0x37EC-0x37EF  WD1771 FDC (Expansion Interface; no controller fitted,
                   reads float high as on a diskless machine)
    0x3800-0x3BFF  keyboard matrix
    0x3C00-0x3FFF  1K video RAM
    0x4000-0xFFFF  RAM

The interrupt polarity is the key Model I / Model III difference: the Model
I latch read returns the latch AS IS (bit set = source requesting), and the
ack-on-read clears the timer bit.  Proven from the Level II ROM's own RST 38H
handler, which reads 0x37E0 and branches per set bit.  [C]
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
        # III inverts this; see machine/bus.py).  The mask written to
        # 0x37E0 gates the INT line: int asserts while latch & mask != 0.
        self.irq_latch = 0x00
        self.irq_mask = 0x00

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

    # ------------------------------------------------------------------ read
    def read(self, addr: int) -> int:
        addr &= 0xFFFF
        if addr < len(self.rom):
            return self.rom[addr]
        if 0x37E0 <= addr <= 0x37E3:
            # Interrupt latch read: return the status AS IS (active high)
            # and acknowledge the timer bit.  [C per xtrs
            # trs_interrupt_latch_read + the Level II RST 38H handler]
            tmp = self.irq_latch
            self.irq_latch &= ~self.TIMER_BIT
            return tmp
        if addr == 0x37E8:
            return self.printer_status
        # 0x37E4 (cassette select) and 0x37EC-0x37EF (FDC) are write/strobe
        # or controller registers; with no FDC fitted the bus floats high.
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
        if 0x37E0 <= addr <= 0x37E3:
            # Interrupt mask register.  The INT line follows latch & mask.
            self.irq_mask = value
            return
        if addr == 0x37E4:
            # Cassette unit select: bit 0 = cassette 2 (only recorded;
            # reads here float high like any unmapped location).  [C per xtrs]
            self.cas_select = bool(value & 0x01)
            return
        if addr == 0x37E8:
            self.printer_output.append(value)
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
        if port == 0xFF:
            # bit 3 = screen-mode select, bit 2 = cassette motor,
            # bits 1-0 = cassette data -- all decoded by Cassette.
            # [C per xtrs trs_io.c `trs_io_out` case 0xFF]
            self.cassette.out(value)
        # all other ports: Expansion Interface hardware, swallowed
