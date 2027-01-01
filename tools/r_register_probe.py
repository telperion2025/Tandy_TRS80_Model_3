#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Settle Z80 R-register increments against trs80gp 2.5.8.

A tiny 12 KB ROM writes a known value to R (ED 4F), executes a probe
sequence, reads R back with ED 5F, and exits with the result in BC via the
trs80gp batch hook at port 0x47.  The same bytes are executed by this
repository's Z80 core, so mismatches are unambiguous.

Usage:
    python3 -m tools.r_register_probe /path/to/trs80gp

Observed trs80gp model: R increments once per opcode-byte (M1) fetch.
Plain instructions add 1; DD/FD/CB/ED-prefixed instructions add 2
(prefix byte + opcode byte), and block repeats add 2 per iteration.
"""
import argparse
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from z80 import Z80  # noqa: E402

TAIL = bytes([0xED, 0x5F,       # LD A,R (adds 2 before the read)
              0x4F,             # LD C,A
              0x06, 0x00,       # LD B,0
              0x3E, 0x80,       # LD A,128
              0xD3, 0x47,       # OUT (0x47),A -- trs80gp exit code BC
              0x76])            # HALT


def rom_bytes(seq, setup=b""):
    code = bytearray(setup)
    code += bytes([0x3E, 0x00, 0xED, 0x4F])   # LD A,0; LD R,A
    code += seq
    code += TAIL
    if len(code) > 0x3000:
        raise ValueError("probe too large for a 12 KB ROM")
    return bytes(code) + bytes(0x3000 - len(code))


def local_result(seq, setup=b""):
    cpu = Z80()
    for i, value in enumerate(rom_bytes(seq, setup)):
        cpu.bus.write(i, value)
    cpu.pc = 0
    cpu.sp = 0xF000
    for _ in range(100000):
        cpu.step()
        if cpu.halted:
            break
    return cpu.c


def reference_result(binary, seq, setup=b"", directory=None):
    path = os.path.join(directory, "rprobe.rom")
    with open(path, "wb") as f:
        f.write(rom_bytes(seq, setup))
    proc = subprocess.run(
        [binary, "-batch", "-m1", "-dx", "-ee", "-rom", path, "-ix"],
        capture_output=True, text=True, timeout=20,
    )
    return proc.returncode


def cases():
    out = []
    for n in (0, 1, 2, 4, 8):
        out.append((f"nop{n}", bytes([0x00]) * n, b""))
        out.append((f"dd{n}", bytes([0xDD, 0x00]) * n, b""))
        out.append((f"fd{n}", bytes([0xFD, 0x00]) * n, b""))
        out.append((f"cb{n}", bytes([0xCB, 0x00]) * n, b""))
        out.append((f"ed{n}", bytes([0xED, 0x00]) * n, b""))
        out.append((f"ddcb{n}", bytes([0xDD, 0xCB, 0x00, 0x00]) * n, b""))
    for n in (1, 2, 3, 4):
        setup = bytes([0x01, n, 0x00,        # LD BC,n
                       0x21, 0x00, 0x90,    # LD HL,$9000
                       0x11, 0x00, 0xA0])   # LD DE,$A000
        out.append((f"ldir{n}", bytes([0xED, 0xB0]), setup))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("trs80gp", help="path to the trs80gp executable")
    args = ap.parse_args()
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        print(f"{'case':10} {'trs80gp':>8} {'local':>8} {'ok':>5}")
        for name, seq, setup in cases():
            ref = reference_result(args.trs80gp, seq, setup, tmp)
            got = local_result(seq, setup)
            ok = ref == got
            bad += not ok
            print(f"{name:10} {ref:8} {got:8} {str(ok):>5}")
    print("RESULT:", "MATCH" if not bad else f"{bad} MISMATCHES")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
