"""Clean-room functional model of the Zilog Z80 DMA on the Model II CPU board.

The device is programmed by a stream of bytes written to port ``0xF8``.  The
base byte selects a write-register group (WR0..WR6) and bit flags request the
associated registers that follow.  WR6 commands load addresses/counts, force
RDY, and enable or disable transfers.  This module models the functional data
path and Mode 2 interrupt vector; it does not steal CPU cycles or model the
Z80 daisy chain at gate level.  [C per Z80 DMA manual; S for timing]

The preserved TRSDOS-II handoff uses the DMA for a memory-to-memory copy:
``WR0`` with Port A as source, WR1/WR2 address modes, WR4/WR3 interrupt setup,
LOAD, FORCE READY, DISABLE INTERRUPTS, ENABLE DMA.  The copy runs once the
CPU's delay loop gives the device time, then firmware disables it with WR6
``0x83``.  No character ROM, DOS image, or MAME code is embedded here.
"""
from __future__ import annotations

# Registers are keyed by (write-group, index): the base byte WR1 and the
# "Port A low address" follower are different registers even though both are
# group/index 1-ish in a flattened numbering.  This mirrors the manual's
# Figure 8b grouping without relying on MAME's implementation.
WR0 = (0, 0)
WR1 = (1, 0)
WR2 = (2, 0)
WR3 = (3, 0)
WR4 = (4, 0)
WR5 = (5, 0)
WR6 = (6, 0)

REG_PORTA_L = (0, 1)
REG_PORTA_H = (0, 2)
REG_BLOCK_L = (0, 3)
REG_BLOCK_H = (0, 4)
REG_PORTA_TIMING = (1, 1)
REG_PORTB_TIMING = (2, 1)
REG_MASK = (3, 1)
REG_MATCH = (3, 2)
REG_PORTB_L = (4, 1)
REG_PORTB_H = (4, 2)
REG_INT_CTRL = (4, 3)
REG_INT_VECTOR = (4, 4)
REG_PULSE_CTRL = (4, 5)
REG_READ_MASK = (6, 1)

ALL_REGS = (
    WR0, REG_PORTA_L, REG_PORTA_H, REG_BLOCK_L, REG_BLOCK_H,
    WR1, REG_PORTA_TIMING,
    WR2, REG_PORTB_TIMING,
    WR3, REG_MASK, REG_MATCH,
    WR4, REG_PORTB_L, REG_PORTB_H, REG_INT_CTRL, REG_INT_VECTOR,
    REG_PULSE_CTRL, WR5, WR6, REG_READ_MASK,
)

# WR6 commands [C].
CMD_CONTINUE = 0x03
CMD_DISABLE_DMA = 0x83
CMD_REINIT_STATUS = 0x8B
CMD_ENABLE_DMA = 0x87
CMD_RESET_A_TIMING = 0xC7
CMD_RESET_B_TIMING = 0xCB
CMD_RESET = 0xC3
CMD_LOAD = 0xCF
CMD_INIT_READ_SEQ = 0xA7
CMD_DISABLE_IRQS = 0xAF
CMD_ENABLE_IRQS = 0xAB
CMD_RESET_DISABLE_IRQS = 0xA3
CMD_FORCE_READY = 0xB3
CMD_READ_STATUS = 0xBF
CMD_READ_MASK_FOLLOWS = 0xBB

# Interrupt levels encoded in the status-modified vector [C].
INT_READY = 0
INT_MATCH = 1
INT_END_OF_BLOCK = 2
INT_MATCH_END_BLOCK = 3

T_STATES_PER_BYTE = 8       # [S] coarse functional pacing, not a bus cycle


class Z80DMA:
    """Port ``0xF8`` Z80 DMA with a cooperative, ticked transfer engine."""

    def __init__(self, bus) -> None:
        self.bus = bus
        self.reset()

    # ------------------------------------------------------------- state
    def reset(self) -> None:
        """Return to the documented power-on/reset disabled state [C]."""
        self.regs = {key: 0 for key in ALL_REGS}
        self.follow: list[tuple[int, int]] = []
        self.read_mask = 0
        self.read_index = 0
        self.enabled = False
        self.force_ready = False
        self.rdy = False
        self.address_a = 0
        self.address_b = 0
        self.count = 0
        self.byte_counter = 0
        self.status = 0x38         # pending/match/EOB bits inactive [S]
        self.interrupt_pending = False
        self.interrupt_under_service = False
        self.vector = 0
        self._accum = 0
        self.last_event = "reset"

    def set_ready(self, state: bool) -> None:
        """Drive the DMA RDY input (WD1791 DRQ is wired here on the M2) [C]."""
        self.rdy = bool(state)

    @property
    def ready(self) -> bool:
        """Effective RDY, including the FORCE READY command [C]."""
        active_high = bool(self.regs[WR5] & 0x08)
        return self.force_ready or (self.rdy == active_high)

    @property
    def _port_a_source(self) -> bool:
        return bool(self.regs[WR0] & 0x04)

    @property
    def _port_a_memory(self) -> bool:
        return ((self.regs[WR1] >> 3) & 1) == 0

    @property
    def _port_b_memory(self) -> bool:
        return ((self.regs[WR2] >> 3) & 1) == 0

    @property
    def _transfer_mode(self) -> int:
        return self.regs[WR0] & 0x03

    @property
    def _interrupt_enable(self) -> bool:
        return bool(self.regs[WR3] & 0x20)

    @property
    def _interrupt_ctrl(self) -> int:
        return self.regs[REG_INT_CTRL]

    # -------------------------------------------------------------- ports
    def read(self) -> int:
        """Read RR0..RR6 in the mask-selected sequence [C]."""
        rr = self.read_index & 7
        if rr == 0:
            value = self.status
        elif rr == 1:
            value = self.byte_counter & 0xFF
        elif rr == 2:
            value = (self.byte_counter >> 8) & 0xFF
        elif rr == 3:
            value = self.address_a & 0xFF
        elif rr == 4:
            value = (self.address_a >> 8) & 0xFF
        elif rr == 5:
            value = self.address_b & 0xFF
        else:
            value = (self.address_b >> 8) & 0xFF
        if self.read_mask and (self.read_mask & (self.read_mask - 1)):
            self.read_index = self._next_readable(rr)
        return value & 0xFF

    def _next_readable(self, start: int) -> int:
        rr = (start + 1) & 7
        for _ in range(8):
            if self.read_mask & (1 << rr):
                return rr
            rr = (rr + 1) & 7
        return start

    def _init_read(self, start: int = 0) -> None:
        self.read_index = self._next_readable((start - 1) & 7) \
            if self.read_mask else start

    def acknowledge(self) -> int:
        """IM2 acknowledge: return the interrupt vector and clear pending."""
        if not self.interrupt_pending:
            return 0xFF
        self.interrupt_pending = False
        self.interrupt_under_service = True
        self.status |= 0x08         # 1 = no interrupt pending [C]
        self.last_event = "ack"
        return self.vector & 0xFF

    def reti(self) -> None:
        """Release the daisy-chain interrupt-under-service state."""
        self.interrupt_under_service = False

    # ------------------------------------------------------------ writes
    def write(self, value: int) -> None:
        """Program one byte of a WR0..WR6 instruction stream [C]."""
        value &= 0xFF
        if self.follow:
            reg = self.follow.pop(0)
            self.regs[reg] = value
            if reg == REG_INT_CTRL:
                # WR4's interrupt-control byte requests pulse/vector followers.
                self.follow.clear()
                if value & 0x08:
                    self.follow.append(REG_PULSE_CTRL)
                if value & 0x10:
                    self.follow.append(REG_INT_VECTOR)
            elif reg == REG_READ_MASK:
                self.read_mask = value
                self._init_read(0)
            self.last_event = f"reg{reg}"
            return

        # Any new control byte except ENABLE DMA disables transfers [C].
        if value != CMD_ENABLE_DMA:
            self.enabled = False

        if (value & 0x87) == 0:                 # WR2
            self.regs[WR2] = value
            if value & 0x40:
                self.follow.append(REG_PORTB_TIMING)
            self.last_event = "WR2"
        elif (value & 0x87) == 0x04:            # WR1
            self.regs[WR1] = value
            if value & 0x40:
                self.follow.append(REG_PORTA_TIMING)
            self.last_event = "WR1"
        elif (value & 0x80) == 0:               # WR0
            self.regs[WR0] = value
            self.follow.extend(reg for bit, reg in (
                (0x08, REG_PORTA_L), (0x10, REG_PORTA_H),
                (0x20, REG_BLOCK_L), (0x40, REG_BLOCK_H),
            ) if value & bit)
            self.last_event = "WR0"
        elif (value & 0x83) == 0x80:            # WR3
            self.regs[WR3] = value
            self.follow.extend(reg for bit, reg in (
                (0x08, REG_MASK), (0x10, REG_MATCH),
            ) if value & bit)
            if value & 0x40:
                self.enabled = True
            self.last_event = "WR3"
        elif (value & 0x83) == 0x81:            # WR4
            self.regs[WR4] = value
            self.follow.extend(reg for bit, reg in (
                (0x04, REG_PORTB_L), (0x08, REG_PORTB_H),
                (0x10, REG_INT_CTRL),
            ) if value & bit)
            self.last_event = "WR4"
        elif (value & 0xC7) == 0x82:            # WR5
            self.regs[WR5] = value
            self.last_event = "WR5"
        elif (value & 0x83) == 0x83:            # WR6 command
            self.regs[WR6] = value
            self._command(value)
        else:
            self.last_event = f"unknown-{value:02X}"

    def _command(self, cmd: int) -> None:
        if cmd == CMD_RESET:
            saved_bus = self.bus
            self.reset()
            self.bus = saved_bus
        elif cmd == CMD_RESET_A_TIMING:
            self.regs[REG_PORTA_TIMING] = 0
        elif cmd == CMD_RESET_B_TIMING:
            self.regs[REG_PORTB_TIMING] = 0
        elif cmd == CMD_LOAD:
            self.address_a = self.regs[REG_PORTA_H] << 8 | self.regs[REG_PORTA_L]
            self.address_b = self.regs[REG_PORTB_H] << 8 | self.regs[REG_PORTB_L]
            # The Z80 DMA transfers BLOCKLEN+1 bytes [C]; CP/M's 0x01FF
            # table therefore moves 0x0200 bytes.
            self.count = ((self.regs[REG_BLOCK_H] << 8 |
                           self.regs[REG_BLOCK_L]) + 1) & 0xFFFF
            self.byte_counter = 0
            self.status |= 0x30
        elif cmd == CMD_CONTINUE:
            self.count = ((self.regs[REG_BLOCK_H] << 8 |
                           self.regs[REG_BLOCK_L]) + 1) & 0xFFFF
            self.byte_counter = 0
            self.status |= 0x30
        elif cmd == CMD_DISABLE_IRQS:
            self.regs[WR3] &= ~0x20
        elif cmd == CMD_ENABLE_IRQS:
            self.regs[WR3] |= 0x20
        elif cmd == CMD_RESET_DISABLE_IRQS:
            self.regs[WR3] &= ~0x20
            self.interrupt_pending = False
            self.interrupt_under_service = False
            self.status |= 0x08
        elif cmd == CMD_FORCE_READY:
            self.force_ready = True
        elif cmd == CMD_ENABLE_DMA:
            self.enabled = True
        elif cmd == CMD_DISABLE_DMA:
            self.enabled = False
        elif cmd == CMD_REINIT_STATUS:
            self.status |= 0x30
            self.interrupt_pending = False
            self.status |= 0x08
        elif cmd == CMD_READ_STATUS:
            self.read_mask = 1
            self.read_index = 0
        elif cmd == CMD_INIT_READ_SEQ:
            self._init_read(0)
        elif cmd == CMD_READ_MASK_FOLLOWS:
            self.follow.append(REG_READ_MASK)
        self.last_event = f"cmd-{cmd:02X}"

    # ----------------------------------------------------------- engine
    def tick(self, tstates: int) -> None:
        """Advance the coarse transfer clock; one byte per 8 T-states [S]."""
        if not self.enabled or tstates <= 0:
            return
        self._accum += tstates
        transfers = 0
        while self.enabled and self._accum >= T_STATES_PER_BYTE \
                and transfers < 64:
            self._accum -= T_STATES_PER_BYTE
            transfers += 1
            if self.ready:
                self._transfer_byte()
        if transfers == 64:
            self._accum = 0                    # avoid unbounded catch-up

    @staticmethod
    def _step(address: int, reg: int) -> int:
        if (reg >> 4) & 0x02:
            return address                      # fixed
        return (address + 1) & 0xFFFF if reg & 0x10 else (address - 1) & 0xFFFF

    def _read_port(self, address: int, memory: bool) -> int:
        return self.bus.read(address) if memory else self.bus.port_in(address)

    def _write_port(self, address: int, value: int, memory: bool) -> None:
        if memory:
            self.bus.write(address, value)
        else:
            self.bus.port_out(address, value)

    def _transfer_byte(self) -> None:
        src_a = self._port_a_source
        src_addr = self.address_a if src_a else self.address_b
        src_mem = self._port_a_memory if src_a else self._port_b_memory
        value = self._read_port(src_addr, src_mem)

        dst_addr = self.address_b if src_a else self.address_a
        dst_mem = self._port_b_memory if src_a else self._port_a_memory
        self._write_port(dst_addr, value, dst_mem)

        self.address_a = self._step(self.address_a, self.regs[WR1])
        self.address_b = self._step(self.address_b, self.regs[WR2])
        self.byte_counter += 1
        if self.count and self.byte_counter >= self.count:
            self._finish()

    def _finish(self) -> None:
        self.enabled = False
        self.status = 0x09 | (0 if self.ready else 0x02)
        if self._transfer_mode == 1:           # transfer: no match expected
            self.status |= 0x10
        self.last_event = "end-of-block"
        if self._interrupt_ctrl & 0x02:
            self._trigger(INT_END_OF_BLOCK)
        elif self._interrupt_ctrl & 0x01 and not (self.status & 0x10):
            self._trigger(INT_MATCH)

    def _trigger(self, level: int) -> None:
        if not self._interrupt_enable or self.interrupt_under_service:
            return
        self.interrupt_pending = True
        if self._interrupt_ctrl & 0x20:
            self.vector = (self.regs[REG_INT_VECTOR] & 0xF9) | ((level & 3) << 1)
        else:
            self.vector = self.regs[REG_INT_VECTOR] & 0xFF
        self.status &= ~0x08                   # 0 = interrupt pending [C]
        self.last_event = f"irq-{level}"
