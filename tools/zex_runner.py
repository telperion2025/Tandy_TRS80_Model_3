#!/usr/bin/env python3
"""ZEXDOC / ZEXALL runner for the Stage 0 Z80 core.

ZEXDOC and ZEXALL are the canonical Z80 conformance suites (by Frank Cringle,
derived from YY_corpus by Jan Louwerffs).  They are *CP/M command binaries*
that load at 0x0100 with SP set to the top of memory, print progress via
BDOS call 9 (DE -> '$'-terminated string, jump to 0x0005) and results term-
by-term, then finish with "Z80 SUCCEEDED" or "Z80 FAILED" followed by the
failing case.

Where to get them (public domain):
    https://github.com/ivanizag/z80/tree/master/zex
    (zexdoc.com, zexall.com -- plain CP/M binaries; mirrors are plentiful)

This harness fakes just enough CP/M for them to run:
  * the binary image is loaded at 0x0100 in a flat 64K RAM bus
  * PC = 0x0100, SP = 0x0000 (stack lives at the top of the 64K page)
  * a jump to 0x0005 (BDOS) prints the '$'-terminated string at DE (call 9)
    and performs a warm boot exit (call 0)
  * execution stops on HALT

IMPORTANT: a full pass in pure Python takes several minutes to an hour
(depending on machine); this is expected.  ZEXDOC checks only documented
behaviour; ZEXALL additionally tortures the undocumented DDCB/FDCB and
flag-copy corners that the Model III ROM and games rely on.

Usage:
    python3 tools/zex_runner.py path/to/zexdoc.com [max_instructions]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from z80 import Z80, Bus  # noqa: E402


class CpmBus(Bus):
    """Flat 64K RAM with a 0x0005 hook for the two BDOS calls ZEX uses."""

    def __init__(self):
        super().__init__()
        self.ram = bytearray(0x10000)
        self.out = sys.stdout          # printed BDOS strings go here

    def read(self, addr):
        return self.ram[addr & 0xFFFF]

    def write(self, addr, value):
        self.ram[addr & 0xFFFF] = value & 0xFF

    def port_in(self, port):
        return 0xFF                    # ZEX never reads ports

    def port_out(self, port, value):
        pass


def run(path, max_steps=None):
    # Load the image at the standard CP/M TPA base and set up the machine.
    bus = CpmBus()
    with open(path, "rb") as f:
        image = f.read()
    bus.ram[0x0100:0x0100 + len(image)] = image

    cpu = Z80(bus)
    cpu.pc = 0x0100
    cpu.sp = 0x0000          # first PUSH wraps to 0xFFFE/0xFFFF

    steps = 0
    while True:
        # BDOS hook: CP/M programs CALL 0x0005; we spot the PC *arriving*
        # there right after the CALL is executed and emulate the service.
        # CP/M warm boot: a jump to 0x0000 means the program is done
        # (the disc-system jump vector lives there in a real machine).
        if cpu.pc == 0x0000:
            print("\n[warm boot exit after %d instructions]" % steps)
            return 0
        if cpu.pc == 0x0005:
            dma = cpu.get_de()          # BDOS function number is in C
            if cpu.c == 2:              # console output (single char in E)
                bus.out.write(chr(dma & 0xFF))
            elif cpu.c == 9:            # print '$'-terminated string at DE
                s = []
                a = dma
                while True:
                    ch = bus.read(a)
                    if ch == 0x24:      # '$'
                        break
                    s.append(chr(ch))
                    a = (a + 1) & 0xFFFF
                bus.out.write("".join(s))
            # Service complete: return to the caller, exactly as the real
            # BDOS would (the CALL to 0x0005 pushed its return address).
            # Read the stack via the bus rather than the core's private
            # pop helper: a harness should only use the public CPU surface.
            cpu.pc = bus.read(cpu.sp) | (bus.read((cpu.sp + 1) & 0xFFFF) << 8)
            cpu.sp = (cpu.sp + 2) & 0xFFFF
        if cpu.halted:
            print("\n[HALT after %d instructions]" % steps)
            return 0
        cpu.step()
        steps += 1
        if max_steps and steps >= max_steps:
            print("\n[step limit %d reached]" % max_steps)
            return 1


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(2)
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else None
    sys.exit(run(sys.argv[1], limit))
