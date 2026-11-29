"""Stage 0 smoke tests for the Z80 core.

These exercise representative instructions from every family plus the
undocumented corners, and check both architectural results (registers,
memory) and reference timing (T-states per instruction).

They are deliberately *not* a substitute for ZEXDOC/ZEXALL: run
`tools/zex_runner.py` with the real test ROMs for that (see its docstring
for where to fetch them).

Usage:
    python3 -m tests.test_z80_core
    python3 -m pytest -q tests
"""
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from z80 import Z80, Bus  # noqa: E402
from z80.core import F_C, F_N, F_H  # noqa: E402

FAILURES = []


def check(name, got, want):
    ok = got == want
    if not ok:
        FAILURES.append(f"{name}: got {got!r}, want {want!r}")
    print(f"  {'PASS' if ok else 'FAIL'}  {name} -> {got!r}")
    if not ok:
        raise AssertionError(f"{name}: got {got!r}, want {want!r}")


def load(cpu, addr, prog, set_pc=True):
    """Write prog at addr; optionally point PC at it (set_pc=False when just
    poking a subroutine/vector into place while PC stays elsewhere)."""
    for i, b in enumerate(prog):
        cpu.bus.write(addr + i, b)
    if set_pc:
        cpu.pc = addr
    return cpu


def run_codes(cpu, codes, addr=0x8000, n=None):
    load(cpu, addr, codes)
    for _ in range(n if n else len(codes)):
        cpu.step()
    return cpu



def test_z80_core():
    # ---------------------------------------------------------------------------
    print("ALU & flags")
    c = Z80(); run_codes(c, [0x3E, 0x05, 0xC6, 0x03])            # LD A,5; ADD A,3
    check("ADD", c.a, 8)
    # Result 8: S/Z/H/C/PV all clear, but X (bit 0x08) copies result bit 3 = 1.
    check("ADD carry flags", c.f, 0x08)

    c = Z80(); run_codes(c, [0x3E, 0xFF, 0xC6, 0x01])
    check("ADD wrap", c.a, 0x00)
    # 0xFF+1: Z set (result 0), H set (0xF+1 carried out of bit 3), C set;
    # Y/X copy result bits 1/3 which are 0, so plain 0x51.
    check("ADD wrap flags", c.f, 0x51)

    c = Z80(); run_codes(c, [0x3E, 0x80, 0x3D])                   # LD A,0x80; DEC A
    check("DEC A", c.a, 0x7F)
    check("DEC PV overflow", c.f & 0x04, 0x04)                    # 0x80 -> 0x7F underflows
    c = Z80(); run_codes(c, [0x3E, 0x81, 0x3D])                   # 0x81 -> 0x80 is in range
    check("DEC no PV", c.f & 0x04, 0)

    c = Z80(); run_codes(c, [0x3E, 0xF0, 0xAF])                   # XOR A after LD
    # XOR A,A clears A and sets Z,Y/X..: A=0
    check("XOR A", c.a, 0)
    check("XOR Z flag", c.f & 0x40, 0x40)

    c = Z80(); run_codes(c, [0xE6, 0x0F, 0x00, 0x00])             # AND 0FH? A=0
    c = Z80(); run_codes(c, [0x3E, 0x0F, 0xE6, 0x07])           # LD A,0F; AND 07
    check("AND 0x07", c.a, 0x07)
    check("AND H flag", c.f & 0x10, 0x10)                         # H always set for AND

    c = Z80(); run_codes(c, [0x3E, 0x05, 0xFE, 0x05])              # CP: A==n
    check("CP equal Z", c.f & 0x40, 0x40)
    check("CP preserves A", c.a, 0x05)

    # DAA sanity: 0x0F + 1 = 0x10 -> DAA -> 0x16 (BCD 15+1=16)
    c = Z80(); run_codes(c, [0x3E, 0x0F, 0x3C, 0x27])             # LD A,0F; INC A; DAA
    check("DAA after ADD", c.a, 0x16)

    c = Z80(); run_codes(c, [0x3E, 0x16, 0x3D, 0x27])             # LD A,16h; DEC A; DAA
    check("DAA after DEC", c.a, 0x15)

    # ---------------------------------------------------------------------------
    # Rotates/shifts incl. SLL
    # ---------------------------------------------------------------------------
    print("Rotates & shifts")
    c = Z80(); run_codes(c, [0x3E, 0x85, 0x07])                    # RLCA
    check("RLCA", c.a, 0x0B)
    check("RLCA carry", c.f & 0x01, 0x01)

    c = Z80(); run_codes(c, [0x3E, 0x01, 0xCB, 0x36])             # SLL A (CB C6? no: SLL r = CB 30+? SLL A = CB 37? Actually SLL r = CB 30|r? SLL A = 0xCB 0x37)
    c2 = Z80(); run_codes(c2, [0x3E, 0x01])                        # marker
    # SLL A opcode: CB 0x37? SLL group starts at 0x30 (SLA) so SLL = 0x38+r? no:
    # CB 00 block: 0=RLC 1=RRC 2=RL 3=RR 4=SLA 5=SRA 6=SLL 7=SRL -> SLL A = CB 0x37
    c = Z80(); run_codes(c, [0x3E, 0x01, 0xCB, 0x37])
    check("SLL A", c.a, 0x03)                                     # 1 shifted left, LSB 1

    c = Z80(); run_codes(c, [0x3E, 0x80, 0xCB, 0x3F])             # SRL A
    check("SRL A", c.a, 0x40)
    check("SRL carry", c.f & 0x01, 0x00)                           # carry from bit0 (0)

    # ---------------------------------------------------------------------------
    # BIT / SET / RES
    # ---------------------------------------------------------------------------
    print("BIT/SET/RES")
    c = Z80(); run_codes(c, [0xCB, 0x7F])                          # BIT 7,A (A=0)
    check("BIT 7 zero -> Z", c.f & 0x40, 0x40)
    c = Z80(); run_codes(c, [0x3E, 0x80, 0xCB, 0x7F])
    check("BIT 7 set -> Z clear", c.f & 0x40, 0x00)
    check("BIT 7 set -> S set", c.f & 0x80, 0x80)

    c = Z80(); run_codes(c, [0xCB, 0xC7])                          # SET 0,A
    check("SET 0,A", c.a, 0x01)
    c = Z80(); run_codes(c, [0x3E, 0x01, 0xCB, 0x87])              # RES 0,A
    check("RES 0,A", c.a, 0x00)


    # BIT n,(HL) X/Y come from WZ (MEMPTR) bits 13/11, not from the tested byte.
    # These cases mirror tools/bit_flags_probe.py, whose 64-case trs80gp 2.5.8
    # comparison matches the core exactly.
    def bit_flags(head, bitop=(0xCB, 0x46), target=None):
        cpu = Z80()
        code = bytearray(head)
        if target is not None:
            code += bytes(target - len(code))
        code += bytearray([0x37]) + bytearray(bitop) + bytearray([0x76])
        for i, value in enumerate(code):
            cpu.bus.write(i, value)
        cpu.pc = 0
        cpu.sp = 0xF000
        for _ in range(100000):
            cpu.step()
            if cpu.halted:
                return cpu.f
        raise AssertionError("bit_flags did not halt")


    HL_MEM = [0x21, 0x00, 0x90, 0x36, 0x5A]   # (HL)=$5A, bit 3 and bit 5 set
    check("BIT A X/Y from operand",
          bit_flags([0x3E, 0x28], [0xCB, 0x5F]), 0x39)              # BIT 3,A
    check("BIT (HL) X/Y from WZ=$0001",
          bit_flags(HL_MEM + [0x3A, 0x00, 0x00]), 0x55)
    check("BIT (HL) X/Y from WZ=$2801",
          bit_flags(HL_MEM + [0x3A, 0x00, 0x28]), 0x7D)
    check("BIT (IX+2) sets WZ=IX+d",
          bit_flags(HL_MEM + [0xDD, 0x21, 0x00, 0x20,
                             0xDD, 0x36, 0x02, 0x5A],
                    [0xDD, 0xCB, 0x02, 0x46]), 0x75)
    check("LD (BC),A sets WZ from A",
          bit_flags(HL_MEM + [0x3E, 0x28, 0x01, 0x00, 0x20, 0x02]), 0x7D)
    check("JP sets WZ to destination",
          bit_flags(HL_MEM + [0x3A, 0x00, 0x28, 0xC3, 0x40, 0x00],
                    target=0x40), 0x55)
    check("CPI keeps WZ",
          bit_flags(HL_MEM + [0x23, 0x36, 0x5A, 0x21, 0x00, 0x90,
                             0x3E, 0x2F, 0x01, 0xFE, 0x00, 0x02,
                             0x01, 0x00, 0x20, 0xED, 0xA1,
                             0x21, 0x00, 0x90]), 0x7D)
    check("IN A,(n) keeps WZ",
          bit_flags(HL_MEM + [0x3A, 0x01, 0x28, 0xDB, 0x01]), 0x7D)
    check("LDIR sets WZ=PC+1",
          bit_flags(HL_MEM + [0x23, 0x36, 0x5A, 0x23, 0x36, 0x5A,
                             0x21, 0x00, 0x90, 0x3A, 0x00, 0x28,
                             0x11, 0x00, 0xA0, 0x01, 0x02, 0x00,
                             0xED, 0xB0, 0x21, 0x00, 0x90]), 0x55)

    # ---------------------------------------------------------------------------
    # 16-bit, stack, jumps
    # ---------------------------------------------------------------------------
    print("16-bit, stack, control flow")
    c = Z80(); run_codes(c, [0x21, 0x34, 0x12])                    # LD HL,1234h
    check("LD HL,nn", c.get_hl(), 0x1234)

    c = Z80(); run_codes(c, [0x01, 0x05, 0x00, 0x09])             # LD BC,5; ADD HL,BC
    check("ADD HL,BC", c.get_hl(), 0x0005)

    c = Z80(); c.sp = 0x8000
    run_codes(c, [0x21, 0xCD, 0xAB, 0xE5], addr=0x8000)            # PUSH HL
    check("PUSH HL", c.bus.read(0x7FFE) | c.bus.read(0x7FFF) << 8, 0xABCD)
    check("PUSH SP", c.sp, 0x7FFE)

    c = Z80(); run_codes(c, [0x18, 0x02, 0x00, 0x00, 0x3E, 0x42, 0x00])
    # JR +2 skips the two NOPs (0x8004 is the LD A,42h)
    check("JR", c.a, 0x42)

    c = Z80(); run_codes(c, [0x10, 0x00, 0x76])                    # DJNZ +0 loops 256
    # (B wraps to 0 on the 256th decrement; too slow to free-run here, just check B dec once per iteration is not asserted)

    c = Z80(); run_codes(c, [0x3E, 0x00, 0xB7, 0x28, 0x02, 0x76, 0x76, 0x3E, 0x77])
    # LD A,0 then OR A sets Z; JR Z,+2 hops both HALT bytes to the final LD.
    check("JR Z taken", c.a, 0x77)

    c = Z80(); load(c, 0x8000, [0xC3, 0x05, 0x80, 0x00, 0x00, 0x3E, 0x42])  # JP 8005
    c.step()                                  # the JP itself
    c.step()                                  # the LD A,42h it lands on
    check("JP nn", c.a, 0x42)

    # CALL/RET
    c = Z80(); c.sp = 0x9000
    load(c, 0x8000, [0xCD, 0x08, 0x80, 0x76])                     # CALL 8008; HALT
    load(c, 0x8008, [0xC9], set_pc=False)                       # RET
    c.step()                                                        # CALL
    c.step()                                                        # RET
    check("CALL/RET returns to 0x8003", c.pc, 0x8003)

    # RST
    c = Z80(); c.sp = 0x9000
    load(c, 0x8000, [0xC7])                                        # RST 00h
    load(c, 0x0000, [0xC9], set_pc=False)                       # RET at vector
    c.step()
    check("RST 00 pc", c.pc, 0x0000)
    check("RST pushed", c.sp, 0x8FFE)

    # ---------------------------------------------------------------------------
    # ED block: ADC/SBC HL, LD (nn),rr, NEG, block copies
    # ---------------------------------------------------------------------------
    print("ED block")
    c = Z80(); run_codes(c, [0x01, 0x34, 0x12, 0xED, 0x4A])       # ADC HL,BC
    check("ADC HL,BC", c.get_hl(), 0x1234)

    c = Z80(); run_codes(c, [0x21, 0x00, 0x40, 0x11, 0x0A, 0x40,
                             0x01, 0x03, 0x00,
                             0x36, 0xAA, 0x36, 0xBB, 0x79,
                             0xED, 0xB0], addr=0x4000)             # LDIR fill check
    # Actually the setup is independent; simpler: manual LDIR below

    c = Z80()
    # LDIR: copy 3 bytes from 0x9000 to 0xA000
    for i, v in enumerate([0x11, 0x22, 0x33]):
        c.bus.write(0x9000 + i, v)
    run_codes(c, [0x21, 0x00, 0x90, 0x11, 0x00, 0xA0, 0x01, 0x03, 0x00, 0xED, 0xB0],
              addr=0x8000)
    check("LDIR dst", [c.bus.read(0xA000), c.bus.read(0xA001), c.bus.read(0xA002)],
          [0x11, 0x22, 0x33])
    check("LDIR BC ends 0", c.get_bc(), 0)

    c = Z80(); run_codes(c, [0x3E, 0x05, 0xED, 0x44])              # NEG
    check("NEG 5 -> -5", c.a == 0xFB, True)

    # IN/OUT with a stub bus that echoes
    class EchoBus(Bus):
        def __init__(self):
            super().__init__()
            self.written = []

        def port_in(self, port):
            return 0x5A

        def port_out(self, port, value):
            self.written.append((port, value))


    b = EchoBus(); c = Z80(b)
    run_codes(c, [0x0E, 0x12, 0xED, 0x78])                         # IN A,(C)
    check("IN A,(C)", c.a, 0x5A)
    run_codes(c, [0xED, 0x79], addr=0x8010)
    check("OUT (C),A port", b.written[-1][0], 0x12)
    check("OUT (C),A value", b.written[-1][1], 0x5A)

    # OUT (C),0 emits 0 (undocumented)
    b2 = EchoBus(); c = Z80(b2); run_codes(c, [0x0E, 0x34, 0xED, 0x71])
    check("OUT (C),0 emits 0", b2.written[0][1], 0)

    # ---------------------------------------------------------------------------
    # DD/FD index register blocks incl. undocumented halves
    # ---------------------------------------------------------------------------
    print("Index registers")
    c = Z80(); run_codes(c, [0xDD, 0x21, 0x00, 0x80])             # LD IX,8000h
    check("LD IX,nn", c.ix, 0x8000)
    c.bus.write(0x8005, 0x42)
    run_codes(c, [0xDD, 0x7E, 0x05], addr=0x8020, n=1)             # LD A,(IX+5)
    check("LD A,(IX+5)", c.a, 0x42)
    # DD 7E 05 is three bytes: PC ends at 0x8023, not 0x8024.
    check("LD A,(IX+d) timing", c.pc, 0x8023)

    c = Z80(); run_codes(c, [0xFD, 0x21, 0x00, 0x80, 0xFD, 0x26, 0x99])  # LD IYH,99
    check("LD IYH,n (undocumented)", (c.iy >> 8) & 0xFF, 0x99)

    # DDCB: SET 4,(IX+2),B -- sets memory AND copies into B (undocumented)
    c = Z80()
    c.ix = 0x9000
    c.bus.write(0x9002, 0x01)
    run_codes(c, [0xDD, 0xCB, 0x02, 0xE0], addr=0x8000, n=1)      # SET 4,(IX+2),B
    check("DDCB SET mem", c.bus.read(0x9002), 0x11)
    check("DDCB SET copy to B", c.b, 0x11)

    # DD timing: LD A,(IX+d) = 19 T
    c = Z80(); c.ix = 0x8000
    c = Z80(); c.ix = 0x8000; load(c, 0x8100, [0xDD, 0x7E, 0x00]); t = c.step()
    check("LD A,(IX+d) T-states", t, 19)

    c = Z80(); load(c, 0x8100, [0x04]); t = c.step()                # INC B
    check("INC B T-states", t, 4)
    c = Z80(); load(c, 0x8100, [0x80]); t = c.step()                # ADD A,B
    check("ADD A,B T-states", t, 4)
    c = Z80(); load(c, 0x8100, [0xCD, 0x00, 0x81]); c.sp = 0x9000; t = c.step()
    check("CALL T-states", t, 17)
    c = Z80(); load(c, 0x8100, [0xED, 0xB0]); c.set_bc(3); t = c.step()
    check("LDIR repeat T-states", t, 21)
    c = Z80(); load(c, 0x8100, [0x18, 0x00]); t = c.step()
    check("JR taken T-states", t, 12)
    # Fresh CPU has F = 0, so Z is CLEAR: JR Z,0 is the genuinely-not-taken case
    # (JR NZ,0 would be taken and cost 12 T instead).
    c = Z80(); load(c, 0x8100, [0x28, 0x00]); t = c.step()         # JR Z,0 not taken
    check("JR not-taken T-states", t, 7)

    # ---- ------------------------------------------------------------------
    # Regression tests for bugs found in the 2026-11-27 code review. Each one
    # broke the real Model III ROM before its fix (see core.py BUGFIX comments).
    # ------------------------------------------------------------------------
    print("Review regression tests")

    # CCF must COMPLEMENT carry (was: a no-op on C). The ROM's CHRGTR tail
    # (1D8B: cp '0' / ccf / inc a / dec a / ret) relies on it to classify a
    # numeric char, so a broken CCF turned `PRINT 9` into ?SN Error.
    c = Z80(); load(c, 0x8200, [0x37, 0x3F])                        # SCF; CCF
    c.step(); c.step()
    check("CCF complements set carry", c.f & F_C, 0)
    c = Z80(); load(c, 0x8200, [0x3F])                              # CCF from C=0
    c.step()
    check("CCF complements clear carry", c.f & F_C, F_C)
    # INC/DEC must preserve the carry CCF just set (Z80 INC/DEC never touch C)
    c = Z80(); load(c, 0x8200, [0x3E, 0x39, 0x3F, 0x3C, 0x3D])      # ld a,9; ccf; inc a; dec a
    c.step(); c.step(); c.step(); c.step()
    check("INC/DEC preserve carry", c.f & F_C, F_C)
    # CHRGTR tail replica: '9' must return C=1 (numeric term), 0x0D C=0
    for ch, want in ((0x39, F_C), (0x0D, 0)):
        c = Z80(); load(c, 0x8200, [0x3E, ch, 0xFE, 0x30, 0x3F, 0x3C, 0x3D])
        for _ in range(6):
            c.step()
        check(f"CHRGTR tail classifies {ch:02X}", c.f & F_C, want)

    # DAA subtract branch (N=1): C must come from ORIGINAL a > 0x99 and H from
    # h_in and lo <= 5. Full 2048-entry table verified against the openMSX DAA
    # builder during the review; 9A/66/B6 was one of the previously-wrong rows.
    # 9A - 06 - 60 = 34, carry stays set; H clears (lo was > 5)
    c = Z80(); c.a = 0x9A; c.f = F_N | F_C | F_H
    load(c, 0x8200, [0x27]); c.step()
    check("DAA sub-branch 9A/66/B6 A", c.a, 0x34)
    check("DAA sub-branch 9A/66/B6 flags", c.f & (F_C | F_N | F_H), F_C | F_N)
    # 00 - 60 = A0, carry stays set (this row had kept C=hi-only before)
    c = Z80(); c.a = 0x00; c.f = F_N | F_C
    load(c, 0x8200, [0x27]); c.step()
    check("DAA sub-branch 00/46/B6 A", c.a, 0xA0)
    check("DAA sub-branch 00/46/B6 flags", c.f & (F_C | F_N | F_H), F_C | F_N)

    # ADD HL,rp must CLEAR N (was: preserved). FIN's *10 chain
    # (ADD HL,HL / ADD HL,DE) runs while N may be set from earlier code.
    c = Z80()
    load(c, 0x8200, [0x3E, 0x05, 0xD6, 0x01, 0x21, 0x34, 0x12, 0x09])
    for _ in range(5):
        c.step()
    check("ADD HL,rp clears N", c.f & F_N, 0)
    check("ADD HL,rp result", c.get_hl(), 0x1234)

    # ------------------------------------------------------------------------
    # ZEXDOC/ZEXALL conformance regressions.  These were found by the exact
    # CRC group probe; the undocumented flag cases below are trs80gp 2.5.8
    # readbacks, not guesses from the core.
    # ------------------------------------------------------------------------
    print("ZEX conformance regressions")

    # DD 29 / FD 29 add the index register to itself, never HL.
    c = Z80(); c.ix = 0x1234; run_codes(c, [0xDD, 0x29], addr=0x8000)
    check("ADD IX,IX", c.ix, 0x2468)
    c = Z80(); c.iy = 0x1234; run_codes(c, [0xFD, 0x29], addr=0x8000)
    check("ADD IY,IY", c.iy, 0x2468)

    # (IX+d)/(IY+d) INC/DEC and LD (IX+d),n consume the displacement once.
    # The old get_r8/set_r8 path fetched it twice and shifted the opcode stream.
    for label, prefix in (("IX", 0xDD), ("IY", 0xFD)):
        c = Z80(); setattr(c, label.lower(), 0x9000); c.bus.write(0x9002, 0x41)
        run_codes(c, [prefix, 0x34, 0x02], addr=0x8000, n=1)
        check(f"INC ({label}+2) value", c.bus.read(0x9002), 0x42)
        check(f"INC ({label}+2) PC", c.pc, 0x8003)

    c = Z80(); c.ix = 0x9000; c.bus.write(0x9002, 0x41)
    run_codes(c, [0xDD, 0x35, 0x02], addr=0x8000, n=1)
    check("DEC (IX+2) value", c.bus.read(0x9002), 0x40)
    check("DEC (IX+2) PC", c.pc, 0x8003)

    c = Z80(); c.ix = 0x9000
    run_codes(c, [0xDD, 0x36, 0x02, 0x5A], addr=0x8000, n=1)
    check("LD (IX+2),n value", c.bus.read(0x9002), 0x5A)
    check("LD (IX+2),n PC", c.pc, 0x8004)

    # LDI/LDD preserve S, Z and C; X/Y come from bits 3/1 of A+(HL).
    def block_ld(a, v, bc, fl, op):
        c = Z80()
        c.a, c.f = a, fl
        c.set_bc(bc); c.set_hl(0x9000); c.set_de(0x9002)
        c.bus.write(0x9000, v)
        load(c, 0x8000, [0xED, op]); c.step()
        return c


    c = block_ld(0x68, 0x52, 1, 0xC1, 0xA8)                           # LDD
    check("LDD flags", c.f, 0xE9)
    c = block_ld(0x60, 0xFE, 2, 0x00, 0xA0)                           # LDI
    check("LDI flags", c.f, 0x2C)

    # CPI/CPD discard the SUB carry/overflow, keep C, and take PV from BC.
    def block_cp(a, v, bc, fl, op):
        c = Z80()
        c.a, c.f = a, fl
        c.set_bc(bc); c.set_hl(0x9000); c.set_de(0x9002)
        c.bus.write(0x9000, v)
        load(c, 0x8000, [0xED, op]); c.step()
        return c


    c = block_cp(0x52, 0x4F, 2, 0xC1, 0xA1)                           # CPI
    check("CPI flags", c.f, 0x37)
    c = block_cp(0x52, 0x52, 2, 0x00, 0xB1)                           # CPIR, matching
    check("CPIR flags", c.f, 0x46)
    c = block_cp(0x68, 0x52, 1, 0xC1, 0xA9)                           # CPD
    check("CPD flags", c.f, 0x23)

    # RLD/RRD rotate A's low nibble through (HL) and use the resulting A for
    # S/Z/PV/X/Y while preserving C.
    def rotate_digit(op):
        c = Z80()
        c.a, c.f = 0x06, 0xC1
        c.set_hl(0x9000); c.bus.write(0x9000, 0x35)
        load(c, 0x8000, [0xED, op]); c.step()
        return c


    c = rotate_digit(0x6F)                                             # RLD
    check("RLD A", c.a, 0x03)
    check("RLD (HL)", c.bus.read(0x9000), 0x56)
    check("RLD flags", c.f, 0x05)
    c = rotate_digit(0x67)                                             # RRD
    check("RRD A", c.a, 0x05)
    check("RRD (HL)", c.bus.read(0x9000), 0x63)
    check("RRD flags", c.f, 0x05)

    # Stage 4 regression: the Model III ROM's disk loader copies the boot sector
    # with two INI instructions per loop (0x34F7). INI previously called a
    # nonexistent get_c() when computing its undocumented flags, so the whole
    # floppy boot crashed on the first data byte.
    class _PortBus(Bus):
        def __init__(self):
            super().__init__()
            self.last_port = None

        def port_in(self, port):
            self.last_port = port & 0xFF   # Z80 I/O uses the low port byte
            return 0x5A


    c = Z80(_PortBus())
    c.b, c.c = 0x00, 0xF0
    c.set_hl(0x8100)
    load(c, 0x8200, [0xED, 0xA2])                                  # INI
    c.step()
    check("INI reads port C", c.bus.last_port, 0xF0)
    check("INI writes (HL)", c.bus.read(0x8100), 0x5A)
    check("INI decrements B", c.b, 0xFF)
    check("INI advances HL", c.get_hl(), 0x8101)

    # ----------------------------------------------------------------------------
    # Interrupts: EI delay, IM1 vector, HALT wake
    # ----------------------------------------------------------------------------
    print("Interrupts")
    c = Z80(); c.sp = 0x9000
    load(c, 0x8000, [0xFB, 0x00])                                  # EI; NOP
    c.step()                                                        # EI (delayed)
    check("EI delayed iff stays low", c.iff1, False)
    c.step()                                                        # NOP: EI commits now
    check("EI committed after next inst", c.iff1, True)

    c = Z80(); c.sp = 0x9000; c.iff1 = True; c.im = 1
    load(c, 0x8000, [0x00])
    c.int_line = True
    t = c.step()
    check("INT IM1 vector", c.pc, 0x0038)
    check("INT disables iff1", c.iff1, False)
    check("INT timing 13T", t, 13)

    # IM2 vectors through a 16-bit table at (I << 8 | data), not to that address.
    # The Model II DMA's status-modified vector relies on this exact behaviour.
    class _VectorBus(Bus):
        def port_in(self, port):
            return 0xAC if (port & 0xFFFF) == 0xFFFF else 0xFF


    c = Z80(_VectorBus()); c.sp = 0x9000; c.iff1 = True; c.im = 2; c.i = 0x16
    load(c, 0x8000, [0x00])
    c.bus.write(0x16AC, 0xBC); c.bus.write(0x16AD, 0x16)  # ISR at 0x16BC
    c.int_line = True
    t = c.step()
    check("INT IM2 table lookup", c.pc, 0x16BC)
    check("INT IM2 timing 19T", t, 19)
    check("INT IM2 pushed return", c.bus.read(0x8FFE) |
          (c.bus.read(0x8FFF) << 8), 0x8000)

    # HALT wakes on interrupt
    c = Z80(); c.sp = 0x9000; c.iff1 = True; c.im = 1
    load(c, 0x8000, [0x76])                                        # HALT
    c.step()                                                        # -> halted
    check("HALT halted flag", c.halted, True)
    c.int_line = True
    c.step()
    check("HALT wakes into vector", c.pc, 0x0038)
    check("HALT cleared", c.halted, False)

    # NMI + RETN restores iff1
    c = Z80(); c.sp = 0x9000; c.iff1 = True
    load(c, 0x8000, [0x00])
    load(c, 0x0066, [0xED, 0x45], set_pc=False)                 # RETN
    c.nmi_line = True
    c.step()
    check("NMI vector 0066", c.pc, 0x0066)
    check("NMI clears iff1", c.iff1, False)
    check("NMI saved iff2", c.iff2, True)
    c.step(); c.step()                                              # RETN
    check("RETN restores iff1", c.iff1, True)

    # ED 47/4F/57/5F opcode mapping (settled with trs80gp 2.5.8)
    c = Z80(); load(c, 0x8000, [0x3E, 0x5A, 0xED, 0x47])
    c.step(); c.step()
    check("LD I,A opcode", c.i, 0x5A)
    c = Z80(); load(c, 0x8000, [0x3E, 0x5A, 0xED, 0x4F])
    c.step(); c.step()
    check("LD R,A opcode", c.r, 0x5A)
    c = Z80(); c.i = 0xA5; load(c, 0x8000, [0xED, 0x57])
    c.step()
    check("LD A,I opcode", c.a, 0xA5)
    c = Z80(); c.r = 0x33; load(c, 0x8000, [0xED, 0x5F])
    c.step()
    check("LD A,R opcode", c.a, 0x35)                               # +2 for ED fetch


    # R increments once per opcode-byte (M1) fetch.  The ED 5F readback itself
    # contributes +2, hence the +2 in every expected value below.
    def r_readback(codes, setup=()):
        cpu = Z80()
        prog = list(setup) + [0x3E, 0x00, 0xED, 0x4F] + list(codes) + \
               [0xED, 0x5F, 0x76]
        load(cpu, 0x8000, prog)
        for _ in range(100000):
            cpu.step()
            if cpu.halted:
                return cpu.a
        raise AssertionError("r_readback did not halt")


    check("R plain NOPs", r_readback([0x00] * 3), 5)
    check("R DD prefix", r_readback([0xDD, 0x00] * 3), 8)
    check("R FD prefix", r_readback([0xFD, 0x00] * 3), 8)
    check("R CB prefix", r_readback([0xCB, 0x00] * 3), 8)
    check("R ED prefix", r_readback([0xED, 0x00] * 3), 8)
    check("R DDCB prefix", r_readback([0xDD, 0xCB, 0x00, 0x00] * 3), 8)

    # HALT dwell and interrupt acceptance are separate R paths: neither fetches
    # a normal opcode, but both perform the M1 refresh cycle(s).  The core models
    # one increment per HALT dwell and two per maskable/NMI acceptance.
    c = Z80(); c.r = 0; load(c, 0x8000, [0x76])
    c.step()
    check("R HALT opcode fetch", c.r, 1)
    c.step()
    check("R HALT dwell", c.r, 2)

    c = Z80(); c.r = 0; c.sp = 0x9000; c.iff1 = True; c.im = 1
    load(c, 0x8000, [0x00]); c.int_line = True
    c.step()
    check("R INT acceptance", c.r, 2)

    c = Z80(); c.r = 0; c.sp = 0x9000
    load(c, 0x8000, [0x00]); c.nmi_line = True
    c.step()
    check("R NMI acceptance", c.r, 2)

    check("R LDIR repeats",
          r_readback([0xED, 0xB0],
                     [0x01, 0x03, 0x00, 0x21, 0x00, 0x90, 0x11, 0x00, 0xA0]),
          8)

def main():
    test_z80_core()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURES:")
        for f in FAILURES:
            print(" -", f)
        return 1
    print("ALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
