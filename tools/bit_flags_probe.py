#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Settle BIT n,(HL) / BIT n,(IX+d) X/Y flags against trs80gp 2.5.8.

A tiny 12 KB ROM runs a setup sequence, executes BIT, pushes AF, pops BC,
and exits with F in BC through trs80gp's port 0x47 batch hook.  The same
bytes run through this repository's Z80 core; every case has an exact
external reference.

Usage:
    python3 -m tools.bit_flags_probe /path/to/trs80gp

What is being settled:
  * register BIT forms copy X/Y from the operand byte's bits 3/5;
  * BIT n,(HL) copies them from WZ (MEMPTR) high-byte bits 3/5 (WZ 11/13);
  * indexed BIT forms first set WZ = IX/IY + d;
  * WZ update rules for loads, ADD HL, JP/CALL/JR/RET/RST and repeating
    block operations (WZ = instruction address + 1);
  * trs80gp 2.5.8 leaves WZ untouched by non-repeating block ops and by
    every IN/OUT form.  The local core mirrors that observable behaviour
    even where published real-silicon MEMPTR tables differ.

Keep all probe targets below $3000: trs80gp only maps the custom ROM in the
low 12 KB, so higher addresses silently execute unrelated memory.
"""
import argparse
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from z80 import Z80  # noqa: E402

TAIL = [0xF5, 0xC1, 0x06, 0x00, 0x3E, 0x80, 0xD3, 0x47, 0x76]
BIT_HL = [0xCB, 0x46]


def program(head, bitop=BIT_HL, target=None):
    """Build a 12 KB ROM; optional `target` pads before SCF/BIT/exit."""
    code = bytearray(head)
    if target is not None:
        if target < len(code):
            raise ValueError("target before end of setup")
        code += bytes(target - len(code))
    code += bytearray([0x37])       # SCF: normalise carry before BIT
    code += bytearray(bitop)
    code += bytearray(TAIL)
    if len(code) > 0x3000:
        raise ValueError("probe too large for a 12 KB ROM")
    return bytes(code) + bytes(0x3000 - len(code))


def local_result(code):
    cpu = Z80()
    for i, value in enumerate(code):
        cpu.bus.write(i, value)
    cpu.pc = 0
    cpu.sp = 0xF000
    for _ in range(200000):
        cpu.step()
        if cpu.halted:
            break
    return cpu.c


def reference_result(binary, code, directory):
    path = os.path.join(directory, "bitprobe.rom")
    with open(path, "wb") as f:
        f.write(code)
    proc = subprocess.run(
        [binary, "-batch", "-m1", "-dx", "-ee", "-rom", path, "-ix"],
        capture_output=True, text=True, timeout=20,
    )
    return proc.returncode


HL_MEM = [0x21, 0x00, 0x90, 0x36, 0x5A]     # HL=$9000; (HL)=$5A
SET_WZ = [0x3A, 0x01, 0x28]                 # LD A,($2801) -> WZ=$2802
MEM2 = HL_MEM + [0x23, 0x36, 0x5A, 0x21, 0x00, 0x90]
RESTORE = [0x21, 0x00, 0x90, 0x36, 0x5A, 0x21, 0x00, 0x90]


def set_wz(hi, lo):
    """LD A,hi; LD BC,lo; LD (BC),A -> WZ = (hi<<8)|((lo+1)&0xFF)."""
    return [0x3E, hi, 0x01, lo, 0x00, 0x02]


def cases():
    out = []
    # Register BIT: X/Y always from the operand byte.
    for value in (0x00, 0x08, 0x20, 0x28, 0x5A):
        for bit in (0, 1, 3, 5, 7):
            op = [0xCB, 0x40 + 8 * bit + 7]
            out.append((f"A=${value:02X} bit{bit}",
                        program([0x3E, value], op)))
    # Memory BIT: X/Y from WZ after each WZ-setting family.
    for hi in (0x00, 0x08, 0x20, 0x28):
        nn = hi << 8
        out.append((f"LD A,(${nn:04X})",
                    program(HL_MEM + [0x3A, nn & 0xFF, nn >> 8])))
        out.append((f"LD (${nn:04X}),A=${hi:02X}",
                    program(HL_MEM + [0x3E, hi, 0x32, nn & 0xFF, nn >> 8])))
        out.append((f"LD A,(BC)=${nn:04X}",
                    program(HL_MEM + [0x01, nn & 0xFF, nn >> 8, 0x0A])))
        out.append((f"LD (BC),A=${hi:02X}",
                    program(HL_MEM + [0x01, 0x00, 0x20, 0x3E, hi, 0x02])))
    out.append(("ADD HL,BC",
                program([0x21, 0x00, 0x20, 0x01, 0x01, 0x00,
                         0x09, 0x36, 0x5A])))
    out.append(("ADC HL,BC",
                program([0x21, 0x00, 0x20, 0x01, 0x01, 0x00,
                         0xED, 0x4A, 0x36, 0x5A])))
    out.append(("SBC HL,BC",
                program([0x21, 0x01, 0x20, 0x01, 0x01, 0x00,
                         0xED, 0x42, 0x36, 0x5A])))
    # Control transfers set WZ to the destination: preset WZ high=$28 first
    # so a destination of $0040 (high=$00) is unmistakable.
    preset = HL_MEM + SET_WZ
    out.append(("JP $0040",
                program(preset + [0xC3, 0x40, 0x00], target=0x40)))
    out.append(("CALL $0040",
                program(preset + [0xCD, 0x40, 0x00], target=0x40)))
    jr_head = bytearray(preset)
    jr_head += bytes(0x20 - len(jr_head))
    jr_head += bytearray([0x18, 0x40 - 0x22])  # PC after JR = $0022 -> $0040
    out.append(("JR $0040", program(jr_head, target=0x40)))
    out.append(("RET $0040",
                program([0x21, 0x40, 0x00, 0xE5] + preset + [0xC9],
                        target=0x40)))
    # RST runs first; the setup follows the 8-byte vector.
    out.append(("RST 08",
                program([0xCF] + [0x00] * 7 + preset, target=0x40)))
    # Indexed BIT sets WZ = IX+d before reading X/Y.
    out.append(("BIT 0,(IX+2)",
                program(HL_MEM + [0xDD, 0x21, 0x00, 0x20,
                                  0xDD, 0x36, 0x02, 0x5A],
                        [0xDD, 0xCB, 0x02, 0x46])))
    # Non-repeating block ops leave WZ untouched in trs80gp.  The $2F/$2FFE
    # preset makes a +/-1 change visible in X/Y, and BC=$2000 distinguishes
    # "unchanged" from the published BC+1 rule.
    for name, op in (("CPI", [0xED, 0xA1]), ("CPD", [0xED, 0xA9]),
                     ("LDI", [0xED, 0xA0]), ("LDD", [0xED, 0xA8])):
        out.append((f"{name} keeps WZ",
                    program(MEM2 + set_wz(0x2F, 0xFE) +
                            [0x01, 0x00, 0x20, 0x11, 0x00, 0xA0] +
                            op + RESTORE)))
    # Repeating block ops set WZ = instruction address + 1.
    for name, op in (("LDIR", [0xED, 0xB0]), ("LDDR", [0xED, 0xB8]),
                     ("CPIR", [0xED, 0xB1]), ("CPDR", [0xED, 0xB9])):
        head = bytearray(MEM2 + SET_WZ +
                         [0x11, 0x00, 0xA0, 0x01, 0x02, 0x00])
        head += bytes(0x20 - len(head))
        head += bytearray(op + RESTORE)
        out.append((name, program(head, target=0x40)))
    # trs80gp leaves WZ unchanged for all I/O, including block forms.
    for name, iop in (("IN A,(n)", [0xDB, 0x01]),
                      ("OUT (n),A", [0xD3, 0x01]),
                      ("IN A,(C)", [0xED, 0x78]),
                      ("OUT (C),A", [0xED, 0x79]),
                      ("INI", [0xED, 0xA2]), ("IND", [0xED, 0xAA]),
                      ("OUTI", [0xED, 0xA3]), ("OUTD", [0xED, 0xAB])):
        pre = MEM2 + SET_WZ + [0x01, 0x00, 0x20, 0x3E, 0x5A]
        out.append((f"{name} keeps WZ", program(pre + iop + RESTORE)))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("trs80gp", help="path to the trs80gp executable")
    args = ap.parse_args()
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        print(f"{'case':24} {'trs80gp':>8} {'local':>8} {'ok':>5}")
        for name, code in cases():
            ref = reference_result(args.trs80gp, code, tmp)
            got = local_result(code)
            ok = ref == got
            bad += not ok
            print(f"{name:24} {ref:8} {got:8} {str(ok):>5}")
    print("RESULT:", "MATCH" if not bad else f"{bad} MISMATCHES")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
