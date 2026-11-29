"""Z80 CPU core for the TRS-80 Model III emulator (Stage 0).

Everything the real 4 MHz-class Z80 presents to the bus is here:

    * full documented instruction set: all 252 documented opcodes,
      the CB/ED/DD/FD/DDCB/FDCB blocks;
    * the undocumented corners real software leans on:
        - X/Y flag bits (F bits 3 and 5) tracked by every flag-writing op;
        - SLL (the "missing" shift), usable in all CB slots;
        - IXH/IXL/IYH/IYL accessed directly (opcodes 0xDD/0xFD + H/L forms);
        - LD A,I / LD A,R (ED 57 / ED 5F) flag rules (S, Z, Y, X from the
          loaded byte, PV = iff2, N cleared); LD I,A / LD R,A are ED 47 /
          ED 4F; that flag rule is unique to those two instructions;
        - BIT n,(HL) / BIT n,(IX+d): X/Y flags come from WZ (MEMPTR) bits
          11/13. WZ tracking follows trs80gp 2.5.8 readback, including its
          quirk of leaving WZ untouched for I/O and non-repeating block ops;
          register BIT forms use the operand byte's bits 3/5;
        - OUT (C),0 emits 0x00 to the port, not 0xFF (NMOS Z80 artefact that
          several Model III protection schemes probe);
        - DDCB/FDCB: the (IX+d) result is also written into the "destination
          register" of the opcode, including the undocumented duplicated
          forms (e.g. SET 0,(IX+d),B writes B as well);
    * interrupt handling:maskable INT in IM0/IM1/IM2 with proper two-instruction
      prefix acceptance (DD 00 00 = NOP, DD 20 nn = JR NZ as documented in
      Zilog app notes but only the common one-byte NOP/ED RETI forms used by
      the Model III hardware are produced, so we accept any opcode).  IM0
      decodes the RST opcode driven by the interrupting device via the
      optional ``bus.im0_vector`` byte (default 0xFF = RST 7 = 0x0038),
      NMI with RETN semantics (iff2 restore), and EI's delayed effect:
      an interrupt is only recognised *after* the instruction following EI,
      because EI ends with the INT flip-flops gated on the very instruction
      that follows.

Timing model
-------------
Each opcode carries its official T-state total. Block instructions record both
the "one pass" and "repeat" costs so the repeat loop burns the right number
of cycles (LDIR: 21 T when repeating, 16 when finishing). Per-M-cycle
breakdowns (which address is on the bus at which T) are deferred to Stage 1,
where the Model III's video wait-state logic actually needs them.

The core is intentionally bus-agnostic: memory and I/O are methods on the
`Bus` object handed in at construction, so Stage 1 replaces `Bus` with the
TRS-80 Model III memory map without touching this file.
"""

from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

# --------------------------------------------------------------------------
# Flag bit masks.  The Z80 flag register F has this layout:
#
#        7   6   5   4   3   2   1   0
#        S   Z   Y   H   X   PV  N   C
#
# Y and X ("bits 5 and 3", "F5"/"F3") are undocumented but loadable/readable
# through every flag operation, and several games/protection schemes read
# them after BIT instructions.  We track them faithfully.
# --------------------------------------------------------------------------
F_C = 0x01  # carry
F_N = 0x02  # add/subtract
F_PV = 0x04  # parity/overflow
F_X = 0x08  # undocumented X (bit 3)
F_H = 0x10  # half carry
F_Y = 0x20  # undocumented Y (bit 5)
F_Z = 0x40  # zero
F_S = 0x80  # sign


@dataclass
class Bus:
    """Default plain 64K RAM bus with stub I/O.

    Stage 1 will subclass/replace this with the Model III memory map
    (14K ROM at 0x0000, keyboard rows at 0x3800, video RAM at 0x3C00,
    the 0x37E8 printer alias, and the 0xE0-0xFF I/O port block).  The CPU
    core only ever calls these four methods, never a bare array.

    An IM0 device may expose ``im0_vector`` (an int or a zero-arg callable)
    with the opcode byte it drives during interrupt acknowledge.  It is only
    consulted in IM0; the default 0xFF is RST 7 and therefore lands at 0x0038,
    the same vector IM1 uses.  Buses without the attribute need no changes.
    """

    ram: bytearray = field(default_factory=lambda: bytearray(0x10000))
    t: int = 0                 # instruction-start T, set by real machines

    def read(self, addr: int) -> int:
        return self.ram[addr & 0xFFFF]

    def write(self, addr: int, value: int) -> None:
        self.ram[addr & 0xFFFF] = value & 0xFF

    def video_wait_states(self, addr: int, is_write: bool, sample_t: int) -> int:
        """Optional per-access wait hook, overridden by the TRS-80 buses.

        The plain bus is used by ZEX and Model I: both have zero video waits,
        so this default keeps their golden T-state accounting byte-for-byte
        unchanged.  `sample_t` is the absolute WAIT-sample T-state of the
        M-cycle, not merely the instruction start.
        """
        return 0

    def port_in(self, port: int) -> int:
        return 0xFF  # unconnected port lines float high

    def port_out(self, port: int, value: int) -> None:
        pass  # placeholder until the Model III port block lands (Stage 1+)


class Z80:
    """One Z80 CPU.  `step()` executes exactly one instruction (prefix bytes
    DD/FD/CB/ED do not count as instructions on their own)."""

    def __init__(self, bus: Optional[Bus] = None) -> None:
        self.bus = bus if bus is not None else Bus()
        # ---- Register file -------------------------------------------------
        # 16-bit pairs are kept as plain ints, split on demand.  The prime
        # ("shadow") set is exchanged wholesale by EXX.
        self.a = 0; self.f = 0
        self.b = 0; self.c = 0
        self.d = 0; self.e = 0
        self.h = 0; self.l = 0
        self.a_ = 0; self.f_ = 0   # shadow set
        self.b_ = 0; self.c_ = 0
        self.d_ = 0; self.e_ = 0
        self.h_ = 0; self.l_ = 0
        self.ix = 0; self.iy = 0   # index registers
        self.sp = 0xFFFF           # stack pointer (caller will set it up)
        self.pc = 0x0000           # program counter
        self.i = 0                 # interrupt vector base (IM2)
        self.r = 0                # DRAM refresh counter (7 bits counted, bit 7 copied on read)
        self.wz = 0               # WZ/MEMPTR: internal 16-bit temp, observable via BIT n,(HL)
        self.iff1 = False         # interrupt flip-flops; iff1 gates INT,
        self.iff2 = False         # iff2 is the NMI save copy
        self.im = 0               # interrupt mode 0, 1 or 2
        self.halted = False       # set by HALT, cleared by any interrupt
        # EI's effect is delayed one instruction: we latch it here and commit
        # it at the *end* of the next step(), so an interrupt arriving in the
        # very next instruction slot is honoured (real NMOS behaviour).
        self._ei_pending = False
        self._ei_waited = False
        # ---- engine scratch state (per-instruction) ---------------------
        self._pfx = 0            # 0 / 0xDD / 0xFD active prefix
        self._disp_used = False   # a (IX+d)/(IY+d) displacement was fetched
        self._last_ts_extra = 0   # extra T-states (branch taken, block repeat)
        self._and_h = False       # AND sets H, OR/XOR clear it
        # Per-instruction bus-cycle cursor.  `_cycle` is the nominal start T of
        # the current M-cycle; `_wait_total` accumulates inserted WAIT states.
        # Together they let a machine bus insert raster-aware waits at the
        # exact WAIT-sample point of each memory access.
        self._cycle = 0
        self._wait_total = 0
        self._extra_mem_t = 0
        # Interrupt lines: the harness raises these between step() calls.
        self.int_line = False
        self.nmi_line = False
        # Tables last: they reference nothing in this instance's state.
        self._table = self._build_tables()

    # ======================================================================
    # Register-pair helpers.  "HL" here is *virtual*: when an instruction is
    # reached through a DD/FD prefix, get_hl()/set_hl() actually touch IX or
    # IY, and (HL) becomes (IX+d)/(IY+d) with a one-byte signed displacement
    # fetched after the opcode.  This is exactly how a real Z80 decodes: the
    # prefix swaps the internal register selecting lines, it does not create
    # new instruction encodings (DDCB aside).
    # ======================================================================
    def get_hl_indexed(self, prefix: int) -> int:
        return self.ix if prefix == 0xDD else self.iy

    def set_hl_indexed(self, prefix: int, value: int) -> None:
        if prefix == 0xDD:
            self.ix = value & 0xFFFF
        elif prefix == 0xFD:
            self.iy = value & 0xFFFF
        else:
            self.set_hl(value)

    def get_bc(self) -> int:
        return (self.b << 8) | self.c

    def set_bc(self, v: int) -> None:
        self.b, self.c = (v >> 8) & 0xFF, v & 0xFF

    def get_de(self) -> int:
        return (self.d << 8) | self.e

    def set_de(self, v: int) -> None:
        self.d, self.e = (v >> 8) & 0xFF, v & 0xFF

    def get_hl(self) -> int:
        return (self.h << 8) | self.l

    def set_hl(self, v: int) -> None:
        self.h, self.l = (v >> 8) & 0xFF, v & 0xFF

    def get_af(self) -> int:
        return (self.a << 8) | self.f

    def set_af(self, v: int) -> None:
        self.a, self.f = (v >> 8) & 0xFF, v & 0xFF

    # ------------------------------------------------------------------
    # 8-bit register file addressed the way opcodes encode it:
    #   0=B 1=C 2=D 3=E 4=H 5=L 6=(HL) 7=A
    # Under DD/FD, slots 4/5 address the *index* high/low halves (IXH/IXL),
    # and slot 6 becomes (IX+d)/(IY+d) with the displacement byte consumed by
    # `hl_addr()` *after* the opcode byte (real Z80 fetch order).
    # ------------------------------------------------------------------
    def hl_addr(self, prefix: int, consume: bool = True) -> int:
        """Address of the virtual (HL) operand under the active prefix.

        `consume` = fetch and burn the one-byte signed displacement that the
        DD/FD opcode forms use.  Plain (HL) has no displacement byte.
        """
        if prefix == 0:
            return self.get_hl()
        base = self.ix if prefix == 0xDD else self.iy
        if not consume:
            return base  # e.g. raw IX/IY already used as address
        d = self._fetch8()
        self._disp_used = True  # step() adds +8 T for this
        # The displacement read is followed by 5 address-calculation T-states
        # before the (IX+d) memory cycle.  Hold them as a pre-cycle here so
        # the WAIT sample sees the real phase, not the displacement's phase.
        # LD (IX+d),n overlaps three of them with its immediate read (see the
        # dedicated opcode handler), and DDCB uses a different split.
        self._extra_mem_t = 5
        addr = (base + (d - 256 if d & 0x80 else d)) & 0xFFFF
        self.wz = addr          # every (IX+d)/(IY+d) access updates WZ
        return addr

    def get_r8(self, idx: int, prefix: int = 0, hl_addr: Optional[int] = None) -> int:
        if idx == 7:
            return self.a
        if idx == 6:
            return self._mem_read(self.hl_addr(prefix) if hl_addr is None else hl_addr)
        if prefix and idx in (4, 5):
            # Undocumented IXH/IXL (IYH/IYL under FD).
            base = self.ix if prefix == 0xDD else self.iy
            return (base >> 8) & 0xFF if idx == 4 else base & 0xFF
        return (self.b, self.c, self.d, self.e, self.h, self.l)[idx]

    def set_r8(self, idx: int, val: int, prefix: int = 0, hl_addr: Optional[int] = None) -> None:
        val &= 0xFF
        if idx == 7:
            self.a = val
            return
        if idx == 6:
            self._mem_write(self.hl_addr(prefix) if hl_addr is None else hl_addr, val)
            return
        if prefix and idx in (4, 5):
            base = self.ix if prefix == 0xDD else self.iy
            if idx == 4:
                base = (base & 0x00FF) | (val << 8)
            else:
                base = (base & 0xFF00) | val
            if prefix == 0xDD:
                self.ix = base
            else:
                self.iy = base
            return
        regs = ("b", "c", "d", "e", "h", "l")
        setattr(self, regs[idx], val)

    # ---- memory / io primitives -----------------------------------------
    def _wait_for_access(self, addr: int, is_write: bool, duration: int,
                         pre_cycles: int = 0) -> None:
        """Ask the bus for WAIT states at this M-cycle's WAIT-sample point.

        Z80 samples WAIT at T2 of a memory cycle, i.e. one T after the cycle
        starts.  `_cycle` counts nominal T-states already spent by the
        instruction, `pre_cycles` are internal cycles that finish before this
        M-cycle, and `_wait_total` shifts later cycles past earlier waits.
        """
        sample_t = getattr(self.bus, 't', 0) + self._cycle + pre_cycles + \
            1 + self._wait_total
        waits = self.bus.video_wait_states(addr & 0xFFFF, is_write, sample_t)
        self._wait_total += waits
        self._cycle += pre_cycles + duration

    def _mem_read(self, addr: int) -> int:
        addr &= 0xFFFF
        pre = self._extra_mem_t
        self._extra_mem_t = 0
        self._wait_for_access(addr, False, 3, pre)
        return self.bus.read(addr)

    def _mem_write(self, addr: int, value: int) -> None:
        addr &= 0xFFFF
        pre = self._extra_mem_t
        self._extra_mem_t = 0
        self._wait_for_access(addr, True, 3, pre)
        self.bus.write(addr, value)

    def _fetch8(self, m1: bool = False) -> int:
        addr = self.pc
        # Opcode bytes are 4-T M1 cycles; immediate/displacement/offset bytes
        # are 3-T operand-read cycles.  The fetch does its own WAIT hook so
        # its M1 duration is not mistaken for a plain memory read.
        self._wait_for_access(addr, False, 4 if m1 else 3)
        v = self.bus.read(addr)
        self.pc = (self.pc + 1) & 0xFFFF
        return v

    def _fetch16(self) -> int:
        lo = self._fetch8()
        return lo | (self._fetch8() << 8)   # Z80 is little-endian

    def _push(self, v: int) -> None:
        self.sp = (self.sp - 1) & 0xFFFF
        self._mem_write(self.sp, (v >> 8) & 0xFF)
        self.sp = (self.sp - 1) & 0xFFFF
        self._mem_write(self.sp, v & 0xFF)

    def _pop(self) -> int:
        lo = self._mem_read(self.sp); self.sp = (self.sp + 1) & 0xFFFF
        hi = self._mem_read(self.sp); self.sp = (self.sp + 1) & 0xFFFF
        return (hi << 8) | lo

    # ---- flag computation --------------------------------------------------
    # Every flag-writing ALU op funnels through one of these four helpers so
    # the undocumented Y/X bits are set consistently everywhere.
    #
    # The trick everywhere is the same: Y and X are copies of bits 5 and 3
    # *of the byte that ends up in the result register* (A for 8-bit ops).
    # For BIT they are quirky (see _flags_bit).

    def _flags_add(self, a: int, b: int, carry_in: int) -> Tuple[int, int]:
        """ADC/ADD: returns (result, new F)."""
        r = a + b + carry_in
        f = r & 0x100 and F_C or 0
        if (a & 0x0F) + (b & 0x0F) + carry_in > 0x0F:
            f |= F_H
        if (a ^ ~b) & (a ^ r) & 0x80:
            f |= F_PV  # signed overflow: operands same sign, result differs
        res = r & 0xFF
        f |= self._szxy(res)
        return res, f

    def _flags_sub(self, a: int, b: int, carry_in: int) -> Tuple[int, int]:
        """SBC/SUB/CP: returns (result, new F).  Note CP throws the result
        away but keeps the flags, and for CP the Y/X bits come from the
        operand, not the (discarded) result -- handled by the caller."""
        r = a - b - carry_in
        f = F_N
        if r < 0:
            f |= F_C
        if (a & 0x0F) - (b & 0x0F) - carry_in < 0:
            f |= F_H
        if (a ^ b) & (a ^ r) & 0x80:
            f |= F_PV
        res = r & 0xFF
        f |= self._szxy(res)
        return res, f

    def _szxy(self, v: int) -> int:
        """S, Z, Y and X for a result byte (no C/N/PV/H)."""
        f = 0
        if v & 0x80:
            f |= F_S
        if v == 0:
            f |= F_Z
        f |= (v & 0x28)  # bits 5 (Y) and 3 (X) copied straight through
        return f

    def _logic(self, v: int) -> None:
        """AND/OR/XOR: C cleared, N cleared, PV = parity of result."""
        self.a = v
        # PV = parity (even parity -> PV set); C, N cleared; H cleared for
        # XOR/OR, but AND sets H!  (See the three AND/OR/XOR wrappers below:
        # AND's H is folded in here because _logic is shared.)
        h = F_H if self._and_h else 0
        self.f = self._szxy(v) | (F_PV if self._parity8[v] else 0) | h

    def _bit(self, v: int, bit: int, xy: int) -> None:
        """BIT b,r / BIT b,(HL) flags.

        Documented bits: H := 1, N := 0, C preserved, Z/PV := complement of
        the tested bit, S := 0 except BIT 7 where S := the tested bit.

        Undocumented Y/X: always copied from bits 5/3 of `xy`.  Register
        forms pass the tested byte; memory forms pass the high byte of WZ
        (MEMPTR), which is the only place WZ is directly observable.
        Settled against trs80gp 2.5.8 readback probes.
        """
        bitval = (v >> bit) & 1
        f = (self.f & F_C) | F_H | (xy & 0x28)
        if not bitval:
            f |= F_Z | F_PV       # Z and PV both report "bit is zero"
        elif bit == 7:
            f |= F_S              # S only for BIT 7, and only when bit is set
        self.f = f

    # ---- parity table (for PV in logic ops) --------------------------------
    # Precomputed at import: _parity8[v] is True when v has *even* parity.
    _parity8: Tuple[bool, ...] = tuple(
        bin(v).count("1") % 2 == 0 for v in range(256)
    )

    # ---- DDA / decimal adjust ---------------------------------------------
    def _daa(self) -> None:
        """DAA: BCD-correct A after ADD/ADC/SUB/SBC/INC/DEC/NAPSHOT.

        The correction value is built from the N, H, C flags and the two
        nibbles of A, exactly per the classic verified table (this is the
        formulation used by yaze/ZEXALL-validated cores):

            diff-for-low-nibble  = 6 if (H or lo > 9)
            diff-for-high-nibble = 0x60 if (C or A > 0x99)

        After ADD (N=0): A = A + diff, and C is *recomputed*
        (set iff it was set or A > 0x99).  After SUB (N=1): A = A - diff
        and C keeps its input value.  H is set iff the low adjustment
        carried/borrowed.  PV is the parity of the corrected value -- NOT
        overflow: ZEXALL's DAA test checks this way round.  S/Z/Y/X are
        the usual ones from the result byte; N survives."""
        a = self.a
        h_in = bool(self.f & F_H)
        c_in = bool(self.f & F_C)
        n_in = bool(self.f & F_N)
        lo = a & 0x0F
        diff = 0
        adjust_lo = h_in or lo > 9
        if adjust_lo:
            diff |= 0x06
        if c_in or a > 0x99:
            diff |= 0x60
        if n_in:
            r = (a - diff) & 0xFF
            # BUGFIX (code review, 2026-11-27): the subtract branch kept
            # C unchanged and computed H as "lo > 9".  Both are wrong.
            # Per the ZEXALL-validated DAA table (openMSX table builder,
            # hardware-verified on an MSX2, and hap's equivalent direct
            # form): C_out = C_in or original A > 0x99 (the 0x60 adjust
            # sets carry in BOTH directions), and H_out = H_in and the
            # ORIGINAL low nibble <= 5 (a borrow out of bit 3 happened
            # iff the nibble could not give up a 6).  Verified against
            # the full 2048-entry table after the fix. [C]
            c_out = c_in or a > 0x99
            h_out = h_in and lo <= 5
        else:
            r = (a + diff) & 0xFF
            c_out = c_in or a > 0x99
            h_out = adjust_lo and (lo + 0x06) > 0x0F
        f = self._szxy(r)
        f |= (F_PV if self._parity8[r] else 0)   # parity of corrected A
        if c_out:
            f |= F_C
        if h_out:
            f |= F_H
        if n_in:
            f |= F_N
        self.a, self.f = r, f

    # ---- rotates / shifts ----------------------------------------------------
    # All take an 8-bit value and return (result, newCarry).  The caller
    # merges S/Z/Y/X/PV (per-op rules) and the C bit.
    # These are shared by the "A-only" implicit opcodes (RLCA etc., which do
    # NOT touch SZ flags) and the CB block (which does).

    @staticmethod
    def _rlc(v: int) -> Tuple[int, int]:
        c = (v >> 7) & 1
        return ((v << 1) | c) & 0xFF, c

    @staticmethod
    def _rrc(v: int) -> Tuple[int, int]:
        c = v & 1
        return (v >> 1) | (c << 7), c

    @staticmethod
    def _rl(v: int, cin: int) -> Tuple[int, int]:
        c = (v >> 7) & 1
        return ((v << 1) | (cin & 1)) & 0xFF, c

    @staticmethod
    def _rr(v: int, cin: int) -> Tuple[int, int]:
        c = v & 1
        return (v >> 1) | ((cin & 1) << 7), c

    # SLA/SRA/SLL/SRL carry always comes from the bit shifted out.
    @staticmethod
    def _sla(v: int) -> Tuple[int, int]:
        return ((v << 1) & 0xFF), (v >> 7) & 1

    @staticmethod
    def _sra(v: int) -> Tuple[int, int]:
        return (v >> 1) | (v & 0x80), v & 1

    @staticmethod
    def _sll(v: int) -> Tuple[int, int]:
        # Undocumented SLL (aka SWAP): shift left, LSB := 1.
        return ((v << 1) | 1) & 0xFF, (v >> 7) & 1

    @staticmethod
    def _srl(v: int) -> Tuple[int, int]:
        return v >> 1, v & 1

    # ---- 16-bit ALU -----------------------------------------------------
    # ADD HL,rr / ADC HL,rr / SBC HL,rr: the F rules for ADC/SBC include
    # PV = signed overflow, H from bit 11, N=0 for ADC / 1 for SBC, and the
    # Y/X bits come from the *high byte of the result* (an undocumented
    # behaviour that ZEXALL checks: bits 5/3 of the high result byte).

    def _add16(self, a: int, b: int, cin: int, subtract: bool) -> int:
        if subtract:
            r = a - b - cin
            carry = r < 0
            half = (a & 0x0FFF) - (b & 0x0FFF) - cin < 0
            over = ((a ^ b) & (a ^ r)) & 0x8000
            nf = F_N
        else:
            r = a + b + cin
            carry = r > 0xFFFF
            half = (a & 0x0FFF) + (b & 0x0FFF) + cin > 0x0FFF
            over = ((a ^ ~b) & (a ^ r)) & 0x8000
            nf = 0
        res = r & 0xFFFF
        hi = (res >> 8) & 0xFF
        f = nf
        if carry:
            f |= F_C
        if half:
            f |= F_H
        if over:
            f |= F_PV
        # S, Y, X come from the high byte; Z from the full 16-bit result
        # (ADC HL/SBC HL *do* set Z -- this differs from ADD HL, which
        # leaves flags mostly alone and is handled inline elsewhere).
        f |= self._szxy(hi) & (F_S | F_Y | F_X)
        if res == 0:
            f |= F_Z
        self.f = f
        return res

    def _daa16_flags(self) -> None:  # pragma: no cover - placeholder for ADC/SBC 16-bit (no DAA)
        pass

    # ======================================================================
    # Opcode tables.
    #
    # Structure: dict opcode -> (handler, base_tstates).  DD/FD re-use the
    # same handlers (they read cpu._pfx to decide HL-vs-IX/IY); their timing
    # is base + 4 (prefix cost) and a further +8 whenever a displacement
    # byte was fetched for a (IX+d)/(IY+d) memory operand.  DDCB/FDCB and ED
    # get their own tables.
    # ======================================================================

    # --- 16-bit register pair access, addressed as the opcodes encode it:
    #     0=BC 1=DE 2=HL(or IX/IY) 3=SP 4=BC(!) special-use in some ED ops.
    def _get_rr(self, idx: int, prefix: int = 0) -> int:
        return (self.get_bc(), self.get_de(),
                self.get_hl() if not prefix else (self.ix if prefix == 0xDD else self.iy),
                self.sp)[idx]

    def _set_rr(self, idx: int, v: int, prefix: int = 0) -> None:
        if idx == 0:
            self.set_bc(v)
        elif idx == 1:
            self.set_de(v)
        elif idx == 2:
            if prefix == 0xDD:
                self.ix = v
            elif prefix == 0xFD:
                self.iy = v
            else:
                self.set_hl(v)
        else:
            self.sp = v

    def _get_rp2(self, idx: int) -> int:  # AF variant for PUSH/POP-style slots
        return (self.get_bc(), self.get_de(), self.get_hl(), self.get_af())[idx]

    def _set_rp2(self, idx: int, v: int) -> None:
        if idx == 0:
            self.set_bc(v)
        elif idx == 1:
            self.set_de(v)
        elif idx == 2:
            self.set_hl(v)
        else:
            self.set_af(v)

    # ---- condition codes, encoded as opcodes do: 0=NZ 1=Z 2=NC 3=C -----
    def _cond(self, idx: int) -> bool:
        """Conditions 0-7: NZ Z NC C PO PE P M.  The last four were
        originally forgotten -- and the genuine Model III ROM executes
        `jp p,nn` (0xF2) inside its keyboard-scroll code, so a core
        without them cannot boot the machine at all."""
        f = self.f
        z = bool(f & F_Z)
        c = bool(f & F_C)
        pv = bool(f & F_PV)
        s = bool(f & F_S)
        return (not z, z, not c, c, not pv, pv, not s, s)[idx]

    # ======================================================================
    # The four 8-bit ALU families used both by the 0x80-0xBF block and the
    # immediate/indexed forms (opcode 0xC6.. etc. and ED-implied variants).
    # ======================================================================
    def _alu(self, op: int, val: int) -> None:
        """op 0..7: ADD ADC SUB SBC AND XOR OR CP with operand val."""
        if op == 0:
            self.a, self.f = self._flags_add(self.a, val, 0)
        elif op == 1:
            self.a, self.f = self._flags_add(self.a, val, 1 if self.f & F_C else 0)
        elif op == 2:
            r, f = self._flags_sub(self.a, val, 0)   # SUB = CP + store result
            self.a, self.f = r, f
        elif op == 3:
            r, f = self._flags_sub(self.a, val, 1 if self.f & F_C else 0)
            self.a, self.f = r, f
        elif op == 4:  # AND
            self._logic_and(val)
        elif op == 5:  # XOR
            self._logic_xor(val)
        elif op == 6:  # OR
            self._logic_or(val)
        else:  # CP: flags only; the X/Y bits come from the *operand*, an
            # undocumented-but-checked detail (per "Undocumented Z80").
            a = self.a
            _, f = self._flags_sub(a, val, 0)
            f &= ~(F_X | F_Y)
            f |= val & 0x28
            self.f = f

    def _logic_and(self, v: int) -> None:
        self._and_h = True
        self._logic(self.a & v)
        self._and_h = False

    def _logic_xor(self, v: int) -> None:
        self._and_h = False
        self._logic(self.a ^ v)

    def _logic_or(self, v: int) -> None:
        self._and_h = False
        self._logic(self.a | v)

    # ---- INC/DEC 8-bit: flags H/N/SZPV set, C *unchanged* -----------------
    def _inc8(self, v: int) -> int:
        f = self.f & F_C                    # carry is preserved
        r = (v + 1) & 0xFF
        if v & 0x0F == 0x0F:
            f |= F_H
        if v == 0x7F:
            f |= F_PV                       # 0x7F -> 0x80 signed overflow
        f |= self._szxy(r)
        self.f = f
        return r

    def _dec8(self, v: int) -> int:
        f = self.f & F_C
        r = (v - 1) & 0xFF
        f |= F_N
        if v & 0x0F == 0:
            f |= F_H
        if v == 0x80:
            # PV flags signed underflow: 0x80 (-128) -> 0x7F (+127).
            f |= F_PV
        f |= self._szxy(r)
        self.f = f
        return r

    # ======================================================================
    # TABLE CONSTRUCTION
    # ======================================================================
    def _build_tables(self):
        base: Dict[int, Tuple[Callable, int]] = {}
        cb: Dict[int, Tuple[Callable, int]] = {}
        ed: Dict[int, Tuple[Callable, int]] = {}

        def op(code, ts, fn):
            base[code] = (fn, ts)

        # ---------------- 0x00-0x3F, hand-coded ---------------------------
        # NOP; 8T when reached through DD/FD is handled by the prefix rule.
        op(0x00, 4, lambda c: None)
        # LD rp,nn  (rp: 0=BC 1=DE 2=HL 3=SP)
        for rp in range(4):
            def _ld_rp(c, rp=rp):
                c._set_rr(rp, c._fetch16(), c._pfx)
            op(0x01 + rp * 0x10, 10, _ld_rp)
        # LD (BC),A / LD (DE),A and reverses.  WZ follows the standard
        # undocumented rules: reads set WZ = addr+1; writes set the low byte
        # to addr+1 and the high byte to A.
        def _st_bc(c):
            addr = c.get_bc()
            c._mem_write(addr, c.a)
            c.wz = (c.a << 8) | ((addr + 1) & 0xFF)
        def _st_de(c):
            addr = c.get_de()
            c._mem_write(addr, c.a)
            c.wz = (c.a << 8) | ((addr + 1) & 0xFF)
        def _ld_bc(c):
            addr = c.get_bc()
            c.a = c._mem_read(addr)
            c.wz = (addr + 1) & 0xFFFF
        def _ld_de(c):
            addr = c.get_de()
            c.a = c._mem_read(addr)
            c.wz = (addr + 1) & 0xFFFF
        op(0x02, 7, _st_bc); op(0x0A, 7, _ld_bc)
        op(0x12, 7, _st_de); op(0x1A, 7, _ld_de)
        # INC/DEC rp
        for rp in range(4):
            def _inc_rp(c, rp=rp):
                c._set_rr(rp, (c._get_rr(rp, c._pfx) + 1) & 0xFFFF, c._pfx)
            def _dec_rp(c, rp=rp):
                c._set_rr(rp, (c._get_rr(rp, c._pfx) - 1) & 0xFFFF, c._pfx)
            op(0x03 + rp * 0x10, 6, _inc_rp)
            op(0x0B + rp * 0x10, 6, _dec_rp)
        # LD (nn),HL / HL,(nn) / (nn),A / A,(nn)
        def _st_nn_hl(c):
            # 16-bit store must go out as TWO byte writes: the Bus contract
            # takes one byte per call (mirrors the Z80's two memory cycles).
            # BUGFIX (Stage 1): previously the whole 16-bit value was passed
            # in a single bus.write() call; the bus masked it to 8 bits, so
            # the high byte was silently dropped.  This corrupted every
            # LD (nn),HL / LD (nn),IX / LD (nn),IY in the ROM, e.g. BUFPNT
            # at 0x40A7 received 0x00E8 instead of 0x42E8, which sent the
            # QINLIN line editor buffering into the ROM and crashed boot.
            a = c._fetch16()
            c.wz = (a + 1) & 0xFFFF
            v = c.get_hl() if not c._pfx else (c.ix if c._pfx == 0xDD else c.iy)
            c._mem_write(a, v & 0xFF)
            c._mem_write((a + 1) & 0xFFFF, (v >> 8) & 0xFF)
        op(0x22, 16, _st_nn_hl)
        def _ld_hl_mnn(c):
            a = c._fetch16()
            c.wz = (a + 1) & 0xFFFF
            v = c._mem_read(a) | (c._mem_read((a + 1) & 0xFFFF) << 8)
            c._set_rr(2, v, c._pfx)
        op(0x2A, 16, _ld_hl_mnn)
        def _st_nn_a(c):
            a = c._fetch16()
            c._mem_write(a, c.a)
            c.wz = (c.a << 8) | ((a + 1) & 0xFF)
        def _ld_a_mnn(c):
            a = c._fetch16()
            c.a = c._mem_read(a)
            c.wz = (a + 1) & 0xFFFF
        op(0x32, 13, _st_nn_a); op(0x3A, 13, _ld_a_mnn)
        # ADD HL,rp — real Z80: H/C from the add, N CLEARED, S/Z/PV preserved.
        # BUGFIX (code review, 2026-11-27): F_N was previously kept in the
        # survive-mask, i.e. ADD HL,rp preserved N. Real silicon clears it.
        # BASIC's FIN *10 chain (ADD HL,HL / ADD HL,DE) relies on N state
        # (e.g. before a later DAA/SBC path), so a stale N corrupts parsing.
        for src in range(4):
            def _add_hl(c, src=src):
                a = c._get_rr(2, c._pfx)
                c.wz = (a + 1) & 0xFFFF   # WZ = HL/IX/IY before the add + 1
                # For DD 29 / FD 29 the source pair is IX / IY, not HL.
                b = c._get_rr(src, c._pfx if src == 2 else 0)
                r = a + b
                f = c.f & (F_S | F_Z | F_PV)   # these survive; N is CLEARED
                if r > 0xFFFF:
                    f |= F_C
                if (a & 0x0FFF) + (b & 0x0FFF) > 0x0FFF:
                    f |= F_H
                # undocumented: Y/X from the high byte of the result
                f |= (((r >> 8) & 0xFF) & 0x28)
                c.f = f
                c._set_rr(2, r & 0xFFFF, c._pfx)
            op(0x09 + src * 0x10, 11, _add_hl)
        # rotates of A (no SZ flags!)
        def _rlca(c):
            r, cy = c._rlc(c.a)
            c.f = (c.f & (F_S | F_Z | F_PV)) | cy | ((r & 0x28))  # Y/X from A
            c.a = r
        def _rrca(c):
            r, cy = c._rrc(c.a)
            c.f = (c.f & (F_S | F_Z | F_PV)) | cy | (r & 0x28)
            c.a = r
        def _rla(c):
            r, cy = c._rl(c.a, 1 if c.f & F_C else 0)
            c.f = (c.f & (F_S | F_Z | F_PV)) | cy | (r & 0x28)
            c.a = r
        def _rra(c):
            r, cy = c._rr(c.a, 1 if c.f & F_C else 0)
            c.f = (c.f & (F_S | F_Z | F_PV)) | cy | (r & 0x28)
            c.a = r
        op(0x07, 4, _rlca); op(0x0F, 4, _rrca)
        op(0x17, 4, _rla);  op(0x1F, 4, _rra)
        # DAA / CPL / SCF / CCF
        op(0x27, 4, lambda c: c._daa())
        def _cpl(c):
            c.a = c.a ^ 0xFF
            c.f = (c.f & (F_C | F_Z | F_PV | F_S)) | F_H | F_N | (c.a & 0x28)
        op(0x2F, 4, _cpl)
        def _scf(c):
            # C:=1, H:=0, N:=0; S/Z/PV preserved; Y/X from A (undocumented)
            c.f = (c.f & (F_S | F_Z | F_PV)) | F_C | (c.a & 0x28)
        def _ccf(c):
            # C:=not C, H:=old C, N:=0; Y/X from A
            # BUGFIX (code review, 2026-11-27): the new carry was set to the
            # OLD carry (`| carry`), i.e. CCF was a no-op on C. Real Z80
            # complements it. This broke the Model III CHRGTR tail
            # (cp '0' / ccf / inc a / dec a / ret), so every numeric char
            # classified as "not a term start" and `PRINT 9` gave ?SN Error.
            carry = 1 if c.f & F_C else 0
            c.f = (c.f & (F_S | F_Z | F_PV)) | (1 - carry) | (c.a & 0x28)
            if carry:
                c.f |= F_H
        op(0x37, 4, _scf); op(0x3F, 4, _ccf)
        # EX AF,AF' / DJNZ / JR / JR cc
        def _exaf(c):
            (c.a, c.a_), (c.f, c.f_) = (c.a_, c.a), (c.f_, c.f)
        op(0x08, 4, _exaf)
        def _jr(c):
            d = c._fetch8()
            off = d - 256 if d & 0x80 else d
            c.pc = (c.pc + off) & 0xFFFF
            c.wz = c.pc              # JR sets WZ to the taken destination
        op(0x18, 12, _jr)
        # LD r,n  (0x06 + 8r) / INC r (0x04 + 8r) / DEC r (0x05 + 8r)
        # Timing: 7 T / 5 T (wait: INC r is 4 T) -- see each line.
        for r in range(8):
            def _ld_rn(c, r=r):
                if r == 6:
                    # (IX+d)/(IY+d) must consume the displacement exactly once
                    # before the immediate byte; get_r8/set_r8 would each call
                    # hl_addr() and fetch it twice.
                    addr = c.hl_addr(c._pfx)
                    n = c._fetch8()
                    # The immediate read overlaps three of the five indexed
                    # address-calculation T-states; only two remain before the
                    # (IX+d) write's WAIT sample.  step() applies the same -3
                    # correction to its flat T-state total.  Plain (HL),n has
                    # no indexed address calculation and keeps the normal 3 T.
                    if c._pfx:
                        c._extra_mem_t = 2
                    c._mem_write(addr, n)
                else:
                    c.set_r8(r, c._fetch8(), c._pfx)
            def _inc_r(c, r=r):
                if r == 6:
                    addr = c.hl_addr(c._pfx)
                    v = c._inc8(c._mem_read(addr))
                    c._extra_mem_t = 1
                    c._mem_write(addr, v)
                else:
                    c.set_r8(r, c._inc8(c.get_r8(r, c._pfx)), c._pfx)
            def _dec_r(c, r=r):
                if r == 6:
                    addr = c.hl_addr(c._pfx)
                    v = c._dec8(c._mem_read(addr))
                    c._extra_mem_t = 1
                    c._mem_write(addr, v)
                else:
                    c.set_r8(r, c._dec8(c.get_r8(r, c._pfx)), c._pfx)
            op(0x06 + r * 8, 10 if r == 6 else 7, _ld_rn)   # LD (HL),n = 10
            op(0x04 + r * 8, 11 if r == 6 else 4, _inc_r)   # INC (HL) = 11
            op(0x05 + r * 8, 11 if r == 6 else 4, _dec_r)   # DEC (HL) = 11
        for cc in range(4):
            def _jrcc(c, cc=cc):
                if c._cond(cc):
                    d = c._fetch8()
                    off = d - 256 if d & 0x80 else d
                    c.pc = (c.pc + off) & 0xFFFF
                    c.wz = c.pc
                    c._last_ts_extra = 5   # 12 T taken vs 7 not
                else:
                    c._fetch8()
            op(0x20 + cc * 8, 7, _jrcc)
        def _djnz(c):
            c.b = (c.b - 1) & 0xFF
            if c.b:
                d = c._fetch8()
                off = d - 256 if d & 0x80 else d
                c.pc = (c.pc + off) & 0xFFFF
                c.wz = c.pc
                c._last_ts_extra = 5
            else:
                c._fetch8()
        op(0x10, 8, _djnz)

        # ---------------- 0x40-0x7F: LD r,r' -------------------------------
        # dest = y (bits 5-3), src = z (bits 2-0); only 0x76 is HALT.
        # Timing: 4 T, except any operand touching (HL) costs 7.
        for code in range(0x40, 0x80):
            if code == 0x76:
                def _halt(c):
                    # PC is already at HALT+1 (fetch advanced it); a halted
                    # CPU burns 4 T per step() internally re-fetching NOPs,
                    # which step() models.  An interrupt resumes at HALT+1.
                    c.halted = True
                op(0x76, 4, _halt)
                continue
            dst, src = (code >> 3) & 7, code & 7

            def _ld(c, dst=dst, src=src):
                # Under DD/FD, z=6 turns (HL) into (IX+d).  Crucially, the
                # *other* register field is then the plain H or L: the IXH/IXL
                # substitution applies only to the pure register-to-register
                # forms.  Zilog documents DD 66 = LD H,(IX+d) and DD 74 =
                # LD (IX+d),H; there is no "LD IXH,(IX+d)" on the real chip.
                # (The genuine Model III ROM's driver dispatch at 0x068D
                # depends on this: ld l,(ix+1) / ld h,(ix+2) / jp (hl).)
                if dst == 6 or src == 6:
                    addr = c.hl_addr(c._pfx)
                    if src == 6:
                        c.set_r8(dst, c._mem_read(addr), 0)
                    else:
                        c._mem_write(addr, c.get_r8(src, 0))
                else:
                    c.set_r8(dst, c.get_r8(src, c._pfx), c._pfx)
            op(code, 7 if dst == 6 or src == 6 else 4, _ld)

        # ---------------- 0x80-0xBF: ALU A,r -------------------------------
        for code in range(0x80, 0xC0):
            al, src = (code >> 3) & 7, code & 7

            def _alur(c, al=al, src=src):
                c._alu(al, c.get_r8(src, c._pfx))
            op(code, 7 if src == 6 else 4, _alur)

        # ---------------- 0xC0-0xFF, hand-coded ----------------------------
        # RET cc (all eight conditions incl. the PO/PE/P/M half)
        for cc in range(8):
            def _retcc(c, cc=cc):
                if c._cond(cc):
                    c.pc = c._pop()
                    c.wz = c.pc               # RET sets WZ to the return address
                    c._last_ts_extra = 6      # 11 T taken vs 5 not
            op(0xC0 + cc * 8, 5, _retcc)
        # POP RP2
        for rp in range(4):
            def _pop2(c, rp=rp):
                v = c._pop()
                if rp == 2:
                    c._set_rr(2, v, c._pfx)   # POP IX under DD/FD
                else:
                    c._set_rp2(rp, v)
            op(0xC1 + rp * 0x10, 10, _pop2)
        # JP cc,nn / CALL cc,nn (all eight conditions)
        for cc in range(8):
            def _jpcc(c, cc=cc):
                a = c._fetch16()
                c.wz = a                      # even when the condition is false
                if c._cond(cc):
                    c.pc = a
            def _callcc(c, cc=cc):
                a = c._fetch16()
                c.wz = a                      # even when the condition is false
                if c._cond(cc):
                    c._push(c.pc)
                    c.pc = a
                    c._last_ts_extra = 7      # taken 17 vs 10
            op(0xC2 + cc * 8, 10, _jpcc)
            op(0xC4 + cc * 8, 10, _callcc)
        # PUSH RP2
        for rp in range(4):
            def _push2(c, rp=rp):
                # rp 2 is HL (IX/IY under DD/FD -- PUSH IX is a real op).
                c._push(c._get_rp2(rp) if rp != 2 else c._get_rr(2, c._pfx))
            op(0xC5 + rp * 0x10, 11, _push2)
        # ALU A,n immediate
        for al in range(8):
            def _alun(c, al=al):
                c._alu(al, c._fetch8())
            op(0xC6 + al * 8, 7, _alun)
        # RST
        for t in range(8):
            def _rst(c, t=t):
                c._push(c.pc)
                c.pc = t * 8
                c.wz = c.pc
            op(0xC7 + t * 8, 11, _rst)
        # RET / EXX / JP (HL) / EX (SP),HL / EX DE,HL / DI / EI / LD SP,HL
        def _ret(c):
            c.pc = c._pop()
            c.wz = c.pc
        op(0xC9, 10, _ret)
        def _exx_real(c):
            (c.b, c.c, c.d, c.e, c.h, c.l), (c.b_, c.c_, c.d_, c.e_, c.h_, c.l_) = \
                (c.b_, c.c_, c.d_, c.e_, c.h_, c.l_), (c.b, c.c, c.d, c.e, c.h, c.l)
        base[0xD9] = (_exx_real, 4)   # EXX: swap BC/DE/HL with primes
        def _jp_hl(c):
            c.pc = c.get_hl() if not c._pfx else (c.ix if c._pfx == 0xDD else c.iy)
        op(0xE9, 4, _jp_hl)
        def _ex_sp_hl(c):
            sp = c.sp
            v = c._mem_read(sp) | (c._mem_read((sp + 1) & 0xFFFF) << 8)
            cur = c.get_hl() if not c._pfx else (c.ix if c._pfx == 0xDD else c.iy)
            c._mem_write(sp, cur & 0xFF)
            c._mem_write((sp + 1) & 0xFFFF, cur >> 8)
            c._set_rr(2, v, c._pfx)
            c.wz = v                          # WZ = the value loaded into HL/IX/IY
        op(0xE3, 19, _ex_sp_hl)
        def _ex_de_hl(c):
            # EX DE,HL.  The DD/FD prefix before 0xEB has no effect on real
            # NMOS silicon (the prefix is simply ignored for this opcode),
            # so we do the plain swap regardless -- matching trs80gp/xtrs.
            c.d, c.h = c.h, c.d
            c.e, c.l = c.l, c.e
        op(0xEB, 4, _ex_de_hl)
        def _di(c):
            c.iff1 = c.iff2 = False
        def _ei(c):
            c._ei_pending = True   # committed after the NEXT instruction
        op(0xF3, 4, _di); op(0xFB, 4, _ei)
        def _ld_sp_hl(c):
            c.sp = c.get_hl() if not c._pfx else (c.ix if c._pfx == 0xDD else c.iy)
        op(0xF9, 6, _ld_sp_hl)
        # IN A,(n) / OUT (n),A  /  IN A,(C)-family is in ED
        def _in_a_n(c):
            hi = c.a
            port = (hi << 8) | c._fetch8()
            c.a = c.bus.port_in(port)
            # trs80gp 2.5.8 leaves WZ unchanged for I/O; BIT n,(HL) probes
            # confirm this, so we mirror it rather than the published
            # real-silicon rule (A_before<<8 | port)+1.
        def _out_n_a(c):
            hi = c.a
            n = c._fetch8()
            c.bus.port_out((hi << 8) | n, c.a)
        op(0xDB, 11, _in_a_n); op(0xD3, 11, _out_n_a)
        # LD A,I-style/via 0xED; and the two direct IX-family LD A,(rp) already
        # covered. 0xF6/0xFE are OR A,n / CP A,n (already in the immediate
        # ALU loop). 0xCD CALL nn:
        def _call(c):
            a = c._fetch16()
            c.wz = a
            c._push(c.pc)
            c.pc = a
        op(0xCD, 17, _call)
        # JP nn
        def _jp_nn(c):
            a = c._fetch16()
            c.pc = c.wz = a
        op(0xC3, 10, _jp_nn)

        # ---------------- CB block -----------------------------------------
        # Layout: op = (grp << 6) | (y << 3) | z
        #   grp 0: rot/shift #z on r[y]     (z 0..7: RLC RRC RL RR SLA SRA SLL SRL)
        #   grp 1: BIT y, r[z]
        #   grp 2: RES y, r[z]
        #   grp 3: SET y, r[z]
        # Timing: 8 T on a register, 15 T on (HL).
        ROT = (self._rlc, self._rrc, self._rl, self._rr,
               self._sla, self._sra, self._sll, self._srl)
        for code in range(0x100):
            grp, y, z = code >> 6, (code >> 3) & 7, code & 7

            def _cb(c, grp=grp, y=y, z=z):
                if z == 6:  # (HL) variant: read-modify-write
                    addr = c.hl_addr(c._pfx)
                    v = c._mem_read(addr)
                else:
                    v = c.get_r8(z, c._pfx)
                if grp == 0:
                    fn = ROT[y]
                    if y in (2, 3):  # RL/RR need carry in
                        r, cy = fn(v, 1 if c.f & F_C else 0)
                    else:
                        r, cy = fn(v)
                    f = (cy and F_C or 0)
                    f |= c._szxy(r)
                    f |= (F_PV if self._parity8[r] else 0)
                    c.f = f
                    out = r
                elif grp == 1:
                    # Register BIT reads X/Y from the operand; (HL)/(IX+d)
                    # reads them from WZ high bits 5/3 (11/13 of WZ).
                    xy = (c.wz >> 8) & 0xFF if z == 6 else v
                    c._bit(v, y, xy)
                    out = None          # BIT never writes
                elif grp == 2:
                    out = v & ~(1 << y)
                    # RES keeps S/Z/PV/N/H? No: RES affects nothing?! Per
                    # Zilog, RES and SET leave ALL flags unchanged.
                else:
                    out = v | (1 << y)
                if out is not None:
                    if z == 6:
                        # One internal T between the read and write halves of
                        # a read-modify-write CB cycle (15 T on (HL)).
                        c._extra_mem_t = 1
                        c._mem_write(addr, out)
                    else:
                        c.set_r8(z, out, c._pfx)
            cb[code] = (_cb, 15 if z == 6 else 8)

        # CB rotate/shift wrappers (bound methods, defined at end of class)
        # ---------------- ED block -----------------------------------------
        # Documented: ADC/SBC HL,rr; LD rr,(nn); LD (nn),rr; NEG; RETN/RETI;
        # IM 0/1/2; LD I,A / LD R,A / LD A,I / LD A,R; IN r,(C); OUT (C),r;
        # the block LDI/CPI/INI/OUTI families (+R); plain nothing for rest.
        for rr in range(4):
            def _adc_hl(c, rr=rr):
                before = c._get_rr(2, c._pfx)
                c.wz = (before + 1) & 0xFFFF
                c._set_rr(2, c._add16(before, c._get_rr(rr, 0),
                                       1 if c.f & F_C else 0, subtract=False), c._pfx)
                # ADC HL: Z set if 16-bit result is zero; handled in _add16.
            def _sbc_hl(c, rr=rr):
                before = c._get_rr(2, c._pfx)
                c.wz = (before + 1) & 0xFFFF
                c._set_rr(2, c._add16(before, c._get_rr(rr, 0),
                                       1 if c.f & F_C else 0, subtract=True), c._pfx)
            ed[0x4A + rr * 0x10] = (_adc_hl, 15)
            ed[0x42 + rr * 0x10] = (_sbc_hl, 15)
            def _ld_mnn_rr(c, rr=rr):
                a = c._fetch16()
                c.wz = (a + 1) & 0xFFFF
                v = c._get_rr(rr, 0)
                c._mem_write(a, v & 0xFF)
                c._mem_write((a + 1) & 0xFFFF, v >> 8)
            def _ld_rr_mnn(c, rr=rr):
                a = c._fetch16()
                c.wz = (a + 1) & 0xFFFF
                c._set_rr(rr, c._mem_read(a) | (c._mem_read((a + 1) & 0xFFFF) << 8), 0)
            ed[0x43 + rr * 0x10] = (_ld_mnn_rr, 20)
            ed[0x4B + rr * 0x10] = (_ld_rr_mnn, 20)
        # NEG = 0 - A; flags as SUB 0,A
        def _neg(c):
            r, f = c._flags_sub(0, c.a, 0)
            c.a, c.f = r, f
        ed[0x44] = (_neg, 8)
        # RETN/RETI: iff1 := iff2 (and peripheral acknowledge on RETI is
        # the business of the interrupting device, which is daisy-chained)
        def _retn(c):
            c.iff1 = c.iff2
            c.pc = c._pop()
            c.wz = c.pc
        def _reti(c):
            # Unlike RETN, RETI also ends the daisy chain's interrupt-under-
            # service state.  The optional bus hook is absent outside machines
            # with modelled interrupt controllers, so shared-core timing and
            # Model I/III/4 behaviour are unchanged.
            _retn(c)
            hook = getattr(c.bus, "interrupt_reti", None)
            if hook is not None:
                hook()
        ed[0x45] = (_retn, 14)   # RETN
        ed[0x4D] = (_reti, 14)   # RETI
        # IM 0/1/2, with the real undocumented alias encodings:
        #   IM 0: ED 46, 4E, 66, 6E    IM 1: ED 56, 76
        #   IM 2: ED 5E, 7E
        # (The first attempt had these shifted; ED 56 is IM 1, which the
        # Model III ROM executes at 0x3455, so the mapping is load-bearing.)
        for opc in (0x46, 0x4E, 0x66, 0x6E):
            ed[opc] = (lambda c: setattr(c, "im", 0), 8)
        for opc in (0x56, 0x76):
            ed[opc] = (lambda c: setattr(c, "im", 1), 8)
        for opc in (0x5E, 0x7E):
            ed[opc] = (lambda c: setattr(c, "im", 2), 8)
        # ED 47/4F/57/5F are LD I,A / LD R,A / LD A,I / LD A,R respectively
        # (settled against trs80gp 2.5.8: ED 5F reads R, ED 47 writes I).
        ed[0x47] = (lambda c: setattr(c, "i", c.a), 9)      # LD I,A
        ed[0x4F] = (lambda c: setattr(c, "r", c.a), 9)      # LD R,A
        ed[0x57] = (lambda c: c._ld_a_ir(c.i), 9)           # LD A,I
        ed[0x5F] = (lambda c: c._ld_a_ir(c.r), 9)           # LD A,R
        # IN r,(C) / OUT (C),r / OUT (C),0
        for r in range(8):
            def _inr(c, r=r):
                # IN r,(C): S/Z/Y/X from the input byte, PV = parity of it,
                # H = N = 0, C preserved.  (r = 6 is the flags-only form
                # "IN F,(C)" and stores nothing.)
                v = c.bus.port_in(c.get_bc())
                # trs80gp leaves WZ unchanged for the IN/OUT families.
                f = c.f & F_C
                f |= c._szxy(v)
                f |= (F_PV if self._parity8[v] else 0)
                c.f = f
                if r != 6:
                    c.set_r8(r, v, c._pfx)
            def _outr(c, r=r):
                c.bus.port_out(c.get_bc(), 0 if r == 6 else c.get_r8(r, c._pfx))
            ed[0x40 + r * 8] = (_inr, 12)
            ed[0x41 + r * 8] = (_outr, 12)
        # ---------------- block transfer & compare -------------------------
        def _ldi_like(c, inc, repeat):
            # LDI/LDD (+IR variants): (DE) := (HL); BC--
            v = c._mem_read(c.get_hl())
            c._mem_write(c.get_de(), v)
            c.set_de((c.get_de() + (1 if inc else -1)) & 0xFFFF)
            c.set_hl((c.get_hl() + (1 if inc else -1)) & 0xFFFF)
            c.set_bc((c.get_bc() - 1) & 0xFFFF)
            # Flags: H,N cleared; PV = BC != 0; Y/X from (A + value) high
            # bits (undocumented quirk the protections like to test).
            q = (c.a + v) & 0xFF
            f = c.f & (F_S | F_Z | F_C)  # LDI/LDD leave S, Z and C alone
            f |= (F_PV if c.get_bc() else 0)
            f |= ((q & 0x02) and F_Y or 0) | ((q & 0x08) and F_X or 0)
            c.f = f
            if repeat and c.get_bc():
                # LDIR/LDDR with BC != 1: WZ = instruction address + 1
                # (post-rewind PC is the instruction address).
                c.pc = (c.pc - 2) & 0xFFFF
                c.wz = (c.pc + 1) & 0xFFFF
                c._last_ts_extra = 5
        def _cpi_like(c, inc, repeat):
            v = c._mem_read(c.get_hl())
            _, f = c._flags_sub(c.a, v, 0)
            # CPI/CPD keep C and use BC-1 for PV; the SUB carry/overflow are
            # discarded.  Undocumented X/Y come from n = A - (HL) - H with
            # YF = bit 1 of n and XF = bit 3 of n (Sean Young / ZEX).
            f &= ~(F_C | F_PV | F_X | F_Y)
            f |= c.f & F_C
            half = (c.a & 0x0F) - (v & 0x0F) < 0
            q = (c.a - v - (1 if half else 0)) & 0xFF
            f |= (F_Y if q & 0x02 else 0) | (F_X if q & 0x08 else 0)
            c.f = f
            c.set_hl((c.get_hl() + (1 if inc else -1)) & 0xFFFF)
            c.set_bc((c.get_bc() - 1) & 0xFFFF)
            c.f |= (F_PV if c.get_bc() else 0)
            if repeat and c.get_bc() and not (c.f & F_Z):
                # CPIR/CPDR repeats: WZ = instruction address + 1; the
                # terminating iteration (BC=1 or A=(HL)) follows CPI/CPD.
                c.pc = (c.pc - 2) & 0xFFFF
                c.wz = (c.pc + 1) & 0xFFFF
                c._last_ts_extra = 5
            # trs80gp 2.5.8 leaves WZ untouched by non-repeating CPI/CPD;
            # published MEMPTR tables differ, but BIT n,(HL) readback is
            # the authority for this emulator.
        def _ini_like(c, inc, repeat):
            c.b = (c.b - 1) & 0xFF
            v = c.bus.port_in(c.get_bc())
            c._mem_write(c.get_hl(), v)
            # Undocumented flags of INI: N := bit 7 of input; S/Z/PV reflect
            # the decremented B in a peculiar (K-style) way. Standard EXX
            # docs only promise N=1, C preserved. We set N and leave it.
            v2 = (v + ((c.c + (1 if inc else -1)) & 0xFF)) & 0xFF
            f = c.f & F_C
            # Undocumented Z80: N = bit 7 of the I/O byte and PV = parity of
            # ((v2 & 7) ^ B); S/Z/Y/X come from decremented B.  [C]
            if v & 0x80:
                f |= F_N
            if v2 < v:
                f |= F_H
            if c._parity8[(v2 ^ c.b) & 0x07]:
                f |= F_PV
            f |= (((v2 & 0x08) and F_Y or 0) | ((v2 & 0x02) and F_X or 0))
            f |= c._szxy(c.b) & (F_S | F_Z)
            c.f = f
            c.set_hl((c.get_hl() + (1 if inc else -1)) & 0xFFFF)
            if repeat and c.b:
                c.pc = (c.pc - 2) & 0xFFFF
                c._last_ts_extra = 5
        def _outi_like(c, inc, repeat):
            v = c._mem_read(c.get_hl())
            c.b = (c.b - 1) & 0xFF
            c.bus.port_out(c.get_bc(), v)
            # trs80gp leaves WZ untouched by all I/O, including INI/OUTI.
            v2 = (v + c.l) & 0xFF
            f = c.f & F_C
            # OUTI/OUTD use the same undocumented rule with the L register.
            if v & 0x80:
                f |= F_N
            if v2 < v:
                f |= F_H
            if c._parity8[(v2 ^ c.b) & 0x07]:
                f |= F_PV
            f |= (((v2 & 0x08) and F_Y or 0) | ((v2 & 0x02) and F_X or 0))
            f |= c._szxy(c.b) & (F_S | F_Z)
            c.f = f
            c.set_hl((c.get_hl() + (1 if inc else -1)) & 0xFFFF)
            if repeat and c.b:
                c.pc = (c.pc - 2) & 0xFFFF
                c._last_ts_extra = 5
        ed[0xA0] = (lambda c: _ldi_like(c, True, False), 16)
        ed[0xA8] = (lambda c: _ldi_like(c, False, False), 16)
        ed[0xB0] = (lambda c: _ldi_like(c, True, True), 16)
        ed[0xB8] = (lambda c: _ldi_like(c, False, True), 16)
        ed[0xA1] = (lambda c: _cpi_like(c, True, False), 16)
        ed[0xA9] = (lambda c: _cpi_like(c, False, False), 16)
        ed[0xB1] = (lambda c: _cpi_like(c, True, True), 16)
        ed[0xB9] = (lambda c: _cpi_like(c, False, True), 16)
        ed[0xA2] = (lambda c: _ini_like(c, True, False), 12)
        ed[0xAA] = (lambda c: _ini_like(c, False, False), 12)
        ed[0xB2] = (lambda c: _ini_like(c, True, True), 12)
        ed[0xBA] = (lambda c: _ini_like(c, False, True), 12)
        ed[0xA3] = (lambda c: _outi_like(c, True, False), 12)
        ed[0xAB] = (lambda c: _outi_like(c, False, False), 12)
        ed[0xB3] = (lambda c: _outi_like(c, True, True), 12)
        ed[0xBB] = (lambda c: _outi_like(c, False, True), 12)
        # RLD / RRD: rotate the low nibble of A through (HL)'s two nibbles.
        def _rld_rrd(c, left):
            addr = c.get_hl()
            c.wz = (addr + 1) & 0xFFFF
            v = c._mem_read(addr)
            alo = c.a & 0x0F
            if left:  # RLD: A.lo <- (HL).hi, (HL) <- old (HL).lo : A.lo
                c._mem_write(addr, ((v & 0x0F) << 4) | alo)
                na = (c.a & 0xF0) | (v >> 4)
            else:      # RRD: A.lo <- (HL).lo, (HL) <- A.lo : old (HL).hi
                c._mem_write(addr, (alo << 4) | (v >> 4))
                na = (c.a & 0xF0) | (v & 0x0F)
            f = c.f & F_C
            f |= c._szxy(na)
            if c._parity8[na]:
                f |= F_PV
            c.a, c.f = na, f
        ed[0x67] = (lambda c: _rld_rrd(c, False), 18)   # RRD
        ed[0x6F] = (lambda c: _rld_rrd(c, True), 18)    # RLD
        # EX (SP),IX under DD is handled by the base table + prefix.
        # All other ED xx opcodes: behave like two NOPs, burn 8 T.
        for code in range(0x100):
            ed.setdefault(code, (lambda c: None, 8))
        # Undefined ED xx: real NMOS silicon executes the pair as two
        # NOP-ish cycles (total 8 T); some protection code probes these.
        # Without this the KeyError would crash the emulator -- the genuine
        # Model III ROM reaches ED F2 via an odd path, so holes must exist.
        def _ed_nop(c):
            pass
        for missing in range(0x100):
            if missing not in ed:
                ed[missing] = (_ed_nop, 8)
        # Same treatment for any base-table holes (there are none in a
        # full Z80, but DDCB z=6 BIT etc. are handled separately).
        self._t_base, self._t_cb, self._t_ed = base, cb, ed
        return base, cb, ed

    # ======================================================================
    # EXECUTION ENGINE
    # ======================================================================
    def _ld_a_ir(self, v: int) -> None:
        """LD A,I / LD A,R shared flag rules: S/Z/Y/X from the loaded byte,
        PV = iff2, N = 0, C preserved.  (The X-from-IFF2 folklore is wrong;
        the byte's own bit 3 is what lands in X -- verified by ZEXALL.)"""
        self.a = v & 0xFF
        f = self.f & F_C
        f |= self._szxy(v & 0xFF)
        if self.iff2:
            f |= F_PV
        self.f = f

    # ---- r register: 7-bit counter, bit 7 read back as written by LD R,A.
    # Bit 7 is sticky (as on real NMOS silicon).  The low 7 bits increment
    # once per opcode-byte fetch, i.e. +1 for a plain instruction and +2
    # for DD/FD/CB/ED-prefixed instructions (prefix byte + opcode byte).
    # Settled with trs80gp 2.5.8 R-readback probes; block repeats re-fetch
    # their two opcode bytes per iteration and are extended in their
    # handlers below.
    def _bump_r(self, m: int = 1) -> None:
        self.r = (self.r & 0x80) | ((self.r + m) & 0x7F)

    def _im0_opcode(self) -> int:
        """Opcode byte an IM0 peripheral drives during interrupt acknowledge.

        Real devices normally drive RST n; an unconnected bus floats to 0xFF
        (RST 7 -> 0x0038).  ``im0_vector`` may be a byte or a zero-arg
        callable, so a device can change its vector per acknowledge without
        touching the CPU.  This hook is deliberately IM0-only.
        """
        source = getattr(self.bus, "im0_vector", None)
        if callable(source):
            source = source()
        return 0xFF if source is None else int(source) & 0xFF

    def step(self) -> int:
        """Execute one instruction; return the T-states it consumed.

        Interrupt lines: the harness raises `int_line`/`nmi_line` (plain bool
        attributes) before calling step(); acceptance happens here, at the
        start of the instruction boundary, which is the only point a real
        Z80 samples them (with the EI-delay rule handled below).
        """
        # ---- interrupt acceptance -------------------------------------
        self._cycle = 0
        self._wait_total = 0
        self._extra_mem_t = 0
        accept_ts = 0
        if getattr(self, "nmi_line", False):
            # NMI: unconditional; saves iff1 into iff2 and clears iff1.
            self.nmi_line = False       # NMI is edge-triggered: one-shot
            self.halted = False
            self.iff2 = self.iff1
            self.iff1 = False
            # Hardware: 4-T (ignored) opcode fetch, one internal T, then the
            # two stack writes at T6-8 and T9-11.  The legacy 17-T total is
            # retained for Model III golden timings; only the WAIT-sample
            # cursor is aligned here so a stack in VRAM ages correctly.
            self._cycle = 5
            self._push(self.pc)
            self.pc = 0x0066             # fixed NMI vector
            self.wz = self.pc            # interrupt calls set WZ to the vector
            accept_ts = 17
            self._bump_r(2)
            return accept_ts + self._wait_total
        # INT is accepted iff iff1 is set.  A halted CPU wakes and resumes
        # at the instruction after HALT; the harness owns the line's level.
        if self.int_line and self.iff1:
            self.halted = False
            self.iff1 = self.iff2 = False
            # IM0/IM1/IM2 start with a 7-T acknowledge, so the first stack write
            # samples WAIT at relative T9 (cursor T7 under our convention).
            self._cycle = 7
            self._push(self.pc)
            if self.im == 2:
                data = self.bus.port_in(0xFFFF) & 0xFF   # vector on data bus
                # IM2 uses the acknowledged byte as the low half of a pointer
                # into a 16-bit ISR table; it is not itself the jump target.
                # The vector-table fetch is part of the acknowledge sequence,
                # so read it without adding fresh instruction-cycle WAITs.
                table = ((self.i << 8) | data) & 0xFFFF
                lo = self.bus.read(table)
                hi = self.bus.read((table + 1) & 0xFFFF)
                self.wz = table
                self.pc = lo | (hi << 8)
                accept_ts = 19
            elif self.im == 0:
                # IM0 executes the opcode driven by the interrupting device.
                # The scoped core decodes the RST family (what TRS-80
                # peripherals actually supply); any other byte keeps the
                # historical unconnected-bus RST 7 target.  No extra cycles:
                # IM0 RST and IM1 have the same 13-T acknowledge sequence.
                opcode = self._im0_opcode()
                self.pc = (opcode & 0x38) if (opcode & 0xC7) == 0xC7 else 0x38
                self.wz = self.pc
                accept_ts = 13
            else:
                # IM1 (and any legacy non-IM2/non-IM0 mode) pushes 0x0038.
                self.pc = 0x0038
                self.wz = self.pc
                accept_ts = 13
            self._bump_r(2)
            return accept_ts + self._wait_total

        # ---- HALT: burn 4 T per NOP-equivalent -------------------------
        if self.halted:
            self._bump_r(1)
            self._ei_commit()
            return 4

        # ---- fetch / decode / execute ---------------------------------
        self._last_ts_extra = 0
        self._disp_used = False
        self._pfx = 0
        table = self._t_base
        ts_extra_prefix = 0
        opcode = self._fetch8(m1=True)
        self._bump_r()   # one increment per opcode-byte (M1) fetch
        # Prefix handling: DD/FD/CB chain; DD/FD immediately before CB makes
        # an indexed CB.  Multiple DD/FD: the LAST one wins (real chips).
        # Each prefix byte and the final opcode byte are separate M1 fetches,
        # so both bump R; displacement/immediate bytes do not.
        while opcode in (0xDD, 0xFD, 0xCB, 0xED):
            if opcode == 0xDD:
                self._pfx = 0xDD
                ts_extra_prefix = 4
            elif opcode == 0xFD:
                self._pfx = 0xFD
                ts_extra_prefix = 4
            elif opcode == 0xCB:
                if self._pfx:
                    # DD CB d op / FD CB d op: indexed bit/rot block.
                    t = self._exec_ddcb(ts_extra_prefix)
                    self._ei_commit()
                    return t + self._wait_total
                table = self._t_cb
                opcode = self._fetch8(m1=True)  # the CB sub-opcode (second M1)
                self._bump_r()
                break
            else:  # ED: cancels any DD/FD pending on real silicon
                self._pfx = 0
                ts_extra_prefix = 0
                table = self._t_ed
                opcode = self._fetch8(m1=True)  # the ED sub-opcode (second M1)
                self._bump_r()
                break
            opcode = self._fetch8(m1=True)   # next prefix/opcode (second M1)
            self._bump_r()

        fn, ts = table[opcode]
        # Some handlers flag extra T-states (conditional jumps taken, block
        # repeats).  Prefixes add 4 T; (IX+d) adds a further 8 T.
        self._index_time = 4 + (8 if self._disp_used else 0)
        fn(self)
        if self._disp_used and opcode == 0x36:
            # LD (IX+d),n: officially 19 T.  The displacement is consumed by
            # the handler, so this correction has to run after `fn()`.
            ts -= 3
        total = ts + ts_extra_prefix + self._last_ts_extra + \
            (8 if self._disp_used else 0)
        self._pfx = 0
        self._ei_commit()
        return total + self._wait_total

    def _ei_commit(self):
        """EI-delay bookkeeping, run at the END of each executed step.

        EI itself only arms interrupts (`_ei_pending`).  The instruction
        immediately after EI runs with interrupts still masked; the enable
        takes effect as that instruction completes, which is exactly the
        boundary where the NEXT interrupt sample can succeed.  This is the
        standard way to dodge the classic EI-then-HALT and EI-then-LDIR
        pitfalls: EI;HALT still wakes, and an interrupt proposed during
        the LDIR after an EI is only accepted between its repetitions.
        """
        if self._ei_pending:
            if self._ei_waited:
                self.iff1 = self.iff2 = True
                self._ei_pending = self._ei_waited = False
            else:
                self._ei_waited = True

    def _exec_ddcb(self, ts_extra_prefix: int) -> int:
        """DDCB/FDCB: displacement first, then the CB opcode byte.

        Layout of the real instruction:  DD CB d op.  The CB opcode is a
        3-T non-M1 read, followed by two address-calculation T-states; the
        operand read samples WAIT at relative T18.  ROT/SET/RES add one
        internal T and write back at T21-23; BIT has the same trailing
        internal T but no write, for 20 T total.  The result is also copied
        into register z for the undocumented z!=6 forms (z=4/5 are the index
        halves under the active prefix).
        """
        d = self._fetch8()
        disp = d - 256 if d & 0x80 else d
        opcode = self._fetch8()      # pseudo M-cycle, 3 T, no R increment
        grp, y, z = opcode >> 6, (opcode >> 3) & 7, opcode & 7
        base = self.ix if self._pfx == 0xDD else self.iy
        addr = (base + disp) & 0xFFFF
        self.wz = addr              # any (INDEX+d) instruction sets WZ = INDEX+d
        self._extra_mem_t = 2       # T15-16 before the operand read
        v = self._mem_read(addr)
        # R was already bumped for the DD/FD prefix and the CB opcode fetch;
        # displacement and operand bytes are not M1 cycles.
        ROT = (self._rlc, self._rrc, self._rl, self._rr,
               self._sla, self._sra, self._sll, self._srl)
        if grp == 0:
            fn = ROT[y]
            if y in (2, 3):
                r, cy = fn(v, 1 if self.f & F_C else 0)
            else:
                r, cy = fn(v)
            self.f = (cy and F_C or 0) | self._szxy(r) | \
                (F_PV if self._parity8[r] else 0)
        elif grp == 1:
            self._bit(v, y, (addr >> 8) & 0xFF)
            r = None
        elif grp == 2:
            r = v & ~(1 << y)
        else:
            r = v | (1 << y)
        if r is not None:
            self._extra_mem_t = 1   # T20 before the write-back
            self._mem_write(addr, r)
            if z != 6:
                # Undocumented: result also copied into reg z (z=4/5 = the
                # index halves under the current prefix, which is what the
                # real Z80 does here -- not plain H/L!).
                self.set_r8(z, r, self._pfx, hl_addr=None)
        else:
            self._cycle += 1        # BIT's trailing internal T (20 T total)
        return 20 if grp == 1 else 23

    # Convenience for harnesses: run n instructions.
    def run(self, n: int) -> int:
        t = 0
        for _ in range(n):
            t += self.step()
        return t
