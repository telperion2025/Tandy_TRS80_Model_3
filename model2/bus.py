"""Model II bus: port-mapped I/O, gated boot ROM and bankable video RAM.

The Model II is independent of ``machine.model3.Model3Bus``.  Its boot ROM is
a 2K strap decoded across `0x0000–0x0FFF` while port `0xF9` D0 is set, and its
2K VRAM overlays `0xF800–0xFFFF` while port `0xFF` D7 is set.  Upper 32K RAM
banking exists on the hardware but is deferred to v2; the base 64K array is
kept visible so the skeleton runs real instructions.  [C per port-tables.md]
"""
from __future__ import annotations

from machine.fdc import DRQ
from z80.core import Bus

from .ctc import Z80CTC
from .dma import Z80DMA
from .fdc import WD1791
from .spec import (
    ADDRESS_SPACE, PORT_CRTC_DATA, PORT_CTC_BASE, PORT_CTC_CHANNELS,
    PORT_DMA, PORT_FDC_COMMAND, PORT_FDC_DATA, PORT_FDC_DRIVE,
    PORT_FDC_PIO_A_CONTROL, PORT_FDC_PIO_B_CONTROL, PORT_FDC_SECTOR,
    PORT_FDC_STATUS, PORT_FDC_TRACK, PORT_KEYBOARD_CRTC, PORT_RTC_CLEAR,
    PORT_ROM_ENABLE, PORT_STATUS_BANK, ROM_SIZE, VRAM_BASE, VRAM_SIZE,
)


class Z80PIOA:
    """Port A of the FDC board's Z80 PIO, decoded from control writes.

    Only the interrupt path needed by the WD1791 is modelled: Port A is
    programmed in bit-control mode with the FDC INTRQ on D0, an interrupt
    enable bit, and a full 8-bit IM2 vector.  The control-word sequence is the
    documented Z80 PIO one (mode -> I/O register -> interrupt control -> mask)
    [C per Zilog manual and MAME's z80pio device].
    """

    MODE_OUTPUT = 0
    MODE_INPUT = 1
    MODE_BIDIRECTIONAL = 2
    MODE_BIT_CONTROL = 3

    ANY = 0
    IOR = 1
    MASK = 2

    def __init__(self, bus: "Model2Bus") -> None:
        self.bus = bus
        self.reset()

    def reset(self) -> None:
        self.mode = self.MODE_INPUT
        self.next = self.ANY
        self.icw = 0
        self.vector = 0xFF
        self.ior = 0
        self.mask = 0xFF
        self.input = 0
        self.output = 0
        self.ie = False
        self.ip = False
        self.ius = False
        self.match = False

    @property
    def pending(self) -> bool:
        """Daisy-chain INT: enabled, pending, and not already under service."""
        return bool(self.ie and self.ip and not self.ius)

    def set_bit(self, bit: int, state: bool) -> None:
        """Drive one Port A input line and re-evaluate bit-control matching."""
        mask = 1 << bit
        self.input = (self.input & ~mask) | (mask if state else 0)
        self._evaluate()

    def _evaluate(self) -> None:
        if self.mode != self.MODE_BIT_CONTROL:
            return
        data = (self.input & self.ior) | (self.output & ~self.ior) & 0xFF
        data &= ~self.mask & 0xFF
        logic = self.icw & 0x60
        if logic == 0x00:      # OR, active low
            match = data != (~self.mask & 0xFF)
        elif logic == 0x20:    # OR, active high
            match = data != 0
        elif logic == 0x40:    # AND, active low
            match = data == 0
        else:                  # AND, active high
            match = data == (~self.mask & 0xFF)
        if match and not self.match and not self.ius:
            self.ip = True
        self.match = match
        self.bus.sync_pio_irq()

    def control_write(self, value: int) -> None:
        value &= 0xFF
        if self.next == self.IOR:
            self.ior = value
            self.ie = bool(self.icw & 0x80)
            self.next = self.ANY
        elif self.next == self.MASK:
            self.mask = value
            self.ie = bool(self.icw & 0x80)
            self.next = self.ANY
            self._evaluate()
        elif not value & 0x01:
            self.vector = value       # even control word loads the vector
        elif value & 0x0F == 0x0F:
            self.mode = (value >> 6) & 0x03
            if self.mode == self.MODE_BIT_CONTROL:
                self.ie = False
                self.ip = False
                self.ius = False
                self.match = False
                self.next = self.IOR
        elif value & 0x0F == 0x07:
            self.icw = value
            if value & 0x10:          # mask follows
                self.ie = False
                self.ip = False
                self.match = False
                self.next = self.MASK
            else:
                self.ie = bool(value & 0x80)
                self.next = self.ANY
        elif value & 0x0F == 0x03:
            self.icw = (self.icw & 0x7F) | (value & 0x80)
            self.ie = bool(self.icw & 0x80)
        self.bus.sync_pio_irq()

    def acknowledge(self) -> int:
        """IM2 acknowledge: clear pending and hold INT off until RETI."""
        self.ip = False
        self.ius = True
        self.bus.sync_pio_irq()
        return self.vector

    def reti(self) -> None:
        self.ius = False
        self.bus.sync_pio_irq()


class Model2Bus(Bus):
    """Machine-facing bus for Stage M2-1/M2-2.

    Unmapped memory reads return 0xFF [S], writes into the boot ROM window are
    ignored, and unmapped ports float high (0xFF).  Port writes are latched in
    ``ports`` so later stages can attach real peripherals without changing the
    CPU core.
    """

    def __init__(self, rom: bytes, ram_size: int = ADDRESS_SPACE) -> None:
        super().__init__(ram=bytearray(ram_size))
        self.rom = bytes(rom)
        self.vram = bytearray(VRAM_SIZE)
        self.ports: dict[int, int] = {}
        self.keyboard = None
        self.fdc: WD1791 | None = None
        self.fdc_irq = False          # raw WD1791 INTRQ level/latch [C]
        self.pio_a = Z80PIOA(self)    # FDC board PIO Port A (INTRQ + vector)
        self.ctc = Z80CTC()           # CPU-board CTC (keyboard on channel 3)
        self.dma: Z80DMA | None = None
        self.dma_irq = False
        # IM2 acknowledge returns this vector only when no implemented card on
        # the daisy chain claims the interrupt.  Model II peripherals are not
        # on an Intel 8259.
        self.interrupt_vector = 0xFF
        self.motor_timeout = False

        # Reset latches.  F9 D0 is tied to reset, so the ROM is enabled [C].
        # MAME's Model II bus reset clears the shared 0xFF page latch [C per
        # mame/src/devices/bus/trs80m2/slot.cpp], giving bank 0, VRAM disabled,
        # video on, RTC interrupt disabled and 80 columns.
        self.rom_enabled = True
        self.vram_enabled = False
        self.video_on = True
        self.rtc_enabled = False
        self.columns_80 = True
        self.bank = 0
        self.keyboard_irq = False
        self.keyboard_code = 0xFF
        self.rtc_pending = False
        self.crtc_address = 0
        self.crtc_regs: dict[int, int] = {}

    # ------------------------------------------------------------- memory
    def _in_rom_window(self, addr: int) -> bool:
        # Only the low 2K of the 4K decoded window is chip-selected; 0800-0FFF
        # remains RAM even while the boot strap is enabled. [C]
        return addr < ROM_SIZE and self.rom_enabled

    def _in_vram_window(self, addr: int) -> bool:
        return addr >= VRAM_BASE and self.vram_enabled

    def read(self, addr: int) -> int:
        addr &= 0xFFFF
        if self._in_rom_window(addr):
            return self.rom[addr] if addr < len(self.rom) else 0xFF
        if self._in_vram_window(addr):
            return self.vram[addr - VRAM_BASE]
        if addr < len(self.ram):
            return self.ram[addr]
        return 0xFF  # [S] unmapped memory floats high

    def write(self, addr: int, value: int) -> None:
        addr &= 0xFFFF
        value &= 0xFF
        if self._in_rom_window(addr):
            return                   # boot strap is read-only while enabled
        if self._in_vram_window(addr):
            self.vram[addr - VRAM_BASE] = value
            return
        if addr < len(self.ram):
            self.ram[addr] = value

    # --------------------------------------------------------------- wiring
    def attach_fdc(self) -> WD1791:
        """Install the optional WD1791; a bare machine stays diskless.

        The DMA controller is on the CPU board rather than the FDC board, but
        only a disk-equipped machine needs it, so they are fitted together.
        """
        if self.fdc is None:
            self.fdc = WD1791(self)
        self.attach_dma()
        return self.fdc

    def attach_dma(self) -> Z80DMA:
        """Install the port ``0xF8`` Z80 DMA controller."""
        if self.dma is None:
            self.dma = Z80DMA(self)
        return self.dma

    def sync_dma_irq(self) -> None:
        """Mirror the DMA's interrupt pending state onto the bus latch."""
        self.dma_irq = bool(self.dma is not None and
                            self.dma.interrupt_pending)

    def sync_pio_irq(self) -> None:
        """Placeholder for the derived PIO INT line (kept explicit)."""
        # ``pio_a.pending`` is computed from its own latches; no separate bus
        # mirror is needed, but this hook keeps the device wiring visible.

    @property
    def pio_irq(self) -> bool:
        """FDC board PIO interrupt output (daisy-chain aware)."""
        return self.pio_a.pending

    def interrupt_reti(self) -> None:
        """Release the daisy-chain interrupt-under-service latches on RETI."""
        self.pio_a.reti()
        if self.dma is not None:
            self.dma.reti()
            self.sync_dma_irq()

    def mount_disk(self, drive: int, image) -> None:
        """Mount a :class:`model2.disk` image, installing the FDC if needed."""
        self.attach_fdc().attach(drive, image)

    def fdc_intrq(self) -> None:
        """Called by the WD1791 on a low-to-high INTRQ edge."""
        self.fdc_irq = True
        self.pio_a.set_bit(0, True)

    def fdc_intrq_clear(self) -> None:
        """Called by the WD1791 when INTRQ falls (status read/command)."""
        self.fdc_irq = False
        self.pio_a.set_bit(0, False)

    def fdc_motor_timeout(self) -> None:
        self.motor_timeout = True

    def tick(self, tstates: int) -> None:
        """Advance optional disk/DMA hardware by the instruction's T-states."""
        if self.fdc is not None:
            self.fdc.tick(tstates)
        if self.dma is not None:
            # WD1791 DRQ is wired to the DMA RDY input [C per TRM/MAME].
            if self.fdc is not None:
                self.dma.set_ready(bool(self.fdc.status() & DRQ))
            self.dma.tick(tstates)
            self.sync_dma_irq()

    # --------------------------------------------------------------- ports
    def port_in(self, port: int) -> int:
        # The Z80 core uses the synthetic full port word 0xFFFF for an IM2
        # acknowledge.  Do not collapse that into the video/status port: the
        # daisy chain places the interrupting peripheral's vector on the bus.
        if (port & 0xFFFF) == 0xFFFF:
            # Daisy-chain order: CTC, SIO, DMA, then the slot-card FDC PIO.
            if self.ctc.interrupt_pending:
                return self.ctc.acknowledge()
            if self.dma is not None and self.dma.interrupt_pending:
                vector = self.dma.acknowledge()
                self.sync_dma_irq()
                return vector
            if self.pio_a.pending:
                return self.pio_a.acknowledge()
            return self.interrupt_vector

        # The upper byte of the Z80 port word is ignored by Model II address
        # decoding [C].  Keep the full word in ``ports`` for diagnostics, but
        # select devices and latches by the low eight bits only.
        port &= 0xFF
        if port == PORT_DMA:
            return self.dma.read() if self.dma is not None \
                else self.ports.get(port, 0xFF)
        if port == PORT_KEYBOARD_CRTC:
            self.keyboard_irq = False     # [C] read clears keyboard IRQ
            return self.keyboard_code
        if port == PORT_CRTC_DATA:
            return self.crtc_regs.get(self.crtc_address, 0xFF)
        if port == PORT_RTC_CLEAR:
            self.rtc_pending = False      # [C] read clears RTC interrupt
            return 0xFF
        if port == PORT_FDC_STATUS:
            # E0 PIO/FDC status.  Printer bits default to inactive; D0 follows
            # WD1791 INTRQ.  [C per TRM FDC board]
            return 0x30 | (0x01 if self.fdc_irq else 0)
        if PORT_FDC_COMMAND <= port <= PORT_FDC_DATA:
            if self.fdc is None:
                return 0xFF
            value = self.fdc.read(port - PORT_FDC_COMMAND)
            self.fdc_irq = self.fdc.intrq
            self.pio_a.set_bit(0, self.fdc_irq)
            return value
        if port == PORT_STATUS_BANK:
            status = 0
            if self.keyboard_irq:
                status |= 0x80
            if not self.video_on:
                status |= 0x40
            if self.rtc_enabled:
                status |= 0x20
            if self.columns_80:
                status |= 0x10
            return status
        return self.ports.get(port, 0xFF)

    def port_out(self, port: int, value: int) -> None:
        full_port = port & 0xFFFF
        port &= 0xFF
        value &= 0xFF
        self.ports[full_port] = value
        self.ports[port] = value
        if PORT_CTC_BASE <= port < PORT_CTC_BASE + PORT_CTC_CHANNELS:
            self.ctc.write(port - PORT_CTC_BASE, value)
        elif port == PORT_DMA:
            if self.dma is not None:
                self.dma.write(value)
                self.sync_dma_irq()
        elif port == PORT_ROM_ENABLE:
            self.rom_enabled = bool(value & 0x01)
        elif port == PORT_KEYBOARD_CRTC:
            self.crtc_address = value & 0x1F
        elif port == PORT_CRTC_DATA:
            self.crtc_regs[self.crtc_address] = value
        elif port == PORT_FDC_DRIVE:
            if self.fdc is not None:
                self.fdc.select(value)
        elif port == PORT_FDC_PIO_A_CONTROL:
            self.pio_a.control_write(value)
        elif port == PORT_FDC_PIO_B_CONTROL:
            # The PIO's Port B drives the Centronics latch; printer interrupts
            # are outside the boot path, so its control stream is only latched.
            pass
        elif PORT_FDC_COMMAND <= port <= PORT_FDC_DATA:
            if self.fdc is not None:
                self.fdc.write(port - PORT_FDC_COMMAND, value)
        elif port == PORT_STATUS_BANK:
            self.vram_enabled = bool(value & 0x80)
            self.video_on = not bool(value & 0x40)
            self.rtc_enabled = bool(value & 0x20)
            self.columns_80 = not bool(value & 0x10)
            self.bank = value & 0x0F     # stored only; paging is v2 [C]
