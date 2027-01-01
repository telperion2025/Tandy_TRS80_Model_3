#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Compare trs80gp bus traces against the Model I Level II timing model.

The external oracle is trs80gp 2.5.8.  Useful batch invocations:

    trs80gp -batch -m1 -dx -trace -id 60 -ix              # boot-only trace
    trs80gp -batch -m1 -dx -trace -id 60 \
        -i 'PRINT 9\\r' -id 60 -ix                       # typed trace

`-dx` is essential: without it trs80gp boots TRS-DOS and the FDC status at
0x37EC takes a different path from the diskless Model I modelled here.

This script reads the two bus-trace files, regenerates the equivalent traces
from this repository, and reports the first instruction-level divergence and
the per-keystroke blocks.  Only instruction lines are compared; trs80gp's
first column is the T-state at instruction start, which is also how this
script records the local trace.

Usage:
    python3 -m tools.compare_trs80gp_trace BOOT_TRACE INPUT_TRACE
"""
import argparse
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

RX = re.compile(r"^\s*(\d+)\s+@([0-9a-fA-F]{4})\s")
KBD_HANDLER = 0x05E3          # Level II ROM's "process input character" entry


def load_reference(path):
    """Return [(t_state, pc), ...] from a trs80gp bus trace."""
    out = []
    with open(path) as f:
        for line in f:
            mo = RX.match(line)
            if mo:
                out.append((int(mo.group(1)), int(mo.group(2), 16)))
    return out


def capture_local(typing):
    """Return [(t_state, pc), ...] and milestones from the local Model I."""
    from model1 import Model1, load_rom
    from tools.timing_log import new_trace, run_until, tap, type_line

    rom = load_rom(os.path.join(ROOT, "roms", "model1_level2.rom.b64"))
    m = Model1(rom)
    trace = []
    original_step = m.step

    def step():
        pc, t = m.cpu.pc, m._t
        ts = original_step()
        trace.append((t, pc))
        return ts

    m.step = step
    tr = new_trace()
    run_until(m, tr, "mem_size", lambda s: "MEM SIZE?" in s)
    if typing:
        tap(m, tr, "ENTER")
        run_until(m, tr, "ready", lambda s: "READY" in s)
        type_line(m, tr, "PRINT 9")
        run_until(m, tr, "print9", lambda s: " 9" in s)
        run_until(m, tr, "print9_ready", lambda s: s.endswith("READY\n>_"))
    else:
        # No ENTER: the ROM sits at "MEM SIZE?" just as the -dx trace does.
        # Keep stepping so the boot/idle path can be compared past READY-equivalent T.
        while m._t < 1_800_000:
            step()
    return trace, tr["milestones"]


def common_prefix(ref, ours):
    """First mismatching index, or the length of the common prefix."""
    for i, (r, o) in enumerate(zip(ref, ours)):
        if r != o:
            return i
    return min(len(ref), len(ours))


def anchors(seq, min_t):
    return [i for i, (t, pc) in enumerate(seq) if pc == KBD_HANDLER and t > min_t]


def block_match(ref, ri, ours, oi, limit=2000):
    """Instructions matching in both PC and relative T-state from an anchor."""
    r0, o0 = ref[ri][0], ours[oi][0]
    for k in range(limit):
        if ri + k >= len(ref) or oi + k >= len(ours):
            return k, "end of trace"
        r, o = ref[ri + k], ours[oi + k]
        if r[1] != o[1]:
            return k, "PC"
        if r[0] - r0 != o[0] - o0:
            return k, "T-state"
    return limit, "limit"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("boot_trace")
    ap.add_argument("input_trace")
    args = ap.parse_args()

    ref_boot = load_reference(args.boot_trace)
    ref_input = load_reference(args.input_trace)
    ours_boot, boot_ms = capture_local(typing=False)
    ours_input, input_ms = capture_local(typing=True)

    n = common_prefix(ref_boot, ours_boot)
    print(f"boot prefix: {n} instructions, T=0..{ref_boot[n-1][0]}, "
          f"mismatch={'none' if n == min(len(ref_boot), len(ours_boot)) else 'yes'}")
    if n < min(len(ref_boot), len(ours_boot)):
        print(f"  first divergence: ref={ref_boot[n]} ours={ours_boot[n]}")
    print(f"local milestones: {boot_ms} / {input_ms}")

    rh, oh = anchors(ref_input, 1_700_000), anchors(ours_input, 1_400_000)
    print(f"keyboard-handler anchors: trs80gp={len(rh)} local={len(oh)}")
    ok = len(rh) == len(oh)
    for i, (ri, oi) in enumerate(zip(rh, oh), 1):
        matched, why = block_match(ref_input, ri, ours_input, oi)
        print(f"  char {i}: {matched} instructions matched "
              f"(stop: {why}, refT={ref_input[ri][0]}, localT={ours_input[oi][0]})")
        ok &= matched >= 180
    print("RESULT:", "MATCH" if ok else "DIVERGENCE")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
