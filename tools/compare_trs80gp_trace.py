#!/usr/bin/env python3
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

# A comparison needs real coverage: a trace that stops early can otherwise
# produce a vacuous "match" (no anchors, no block, or a one-instruction boot
# prefix).  These are deliberately modest floors; the important guard is that
# the reference covers the same *proportion* of the local trace.
MIN_TRACE_INSTRUCTIONS = 200
MIN_ANCHORS = 1
MIN_BLOCK_INSTRUCTIONS = 180
MIN_REFERENCE_FRACTION = 0.25


def load_reference(path, ignored_out=None):
    """Return [(t_state, pc), ...] from a trs80gp bus trace.

    Non-matching, non-blank lines are never silently discarded: they are
    reported on stderr (and collected in ``ignored_out`` when supplied).  A
    file with no instruction lines, or more ignored lines than instruction
    lines, is malformed rather than a usable oracle.
    """
    out = []
    ignored = []
    with open(path) as f:
        for lineno, line in enumerate(f, 1):
            if not line.strip():
                continue
            mo = RX.match(line)
            if mo:
                out.append((int(mo.group(1)), int(mo.group(2), 16)))
            else:
                ignored.append((lineno, line.rstrip("\n")))
    if ignored:
        sample = "; ".join(f"line {n}: {text[:80]!r}"
                           for n, text in ignored[:3])
        print(f"warning: ignored {len(ignored)} non-trace line(s) in {path} "
              f"({sample})", file=sys.stderr)
    if not out or (ignored and len(ignored) > len(out)):
        raise ValueError(f"{path} has no usable trace lines or more ignored "
                         "lines than trace lines (truncated or malformed reference)")
    if ignored_out is not None:
        ignored_out.extend(ignored)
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


def coverage_errors(label, ref, ours):
    """Reject traces too short, or too little of the local trace, to compare."""
    errors = []
    for name, seq in (("reference", ref), ("local", ours)):
        if len(seq) < MIN_TRACE_INSTRUCTIONS:
            errors.append(f"{label}: {name} trace has only {len(seq)} "
                          f"instructions (minimum {MIN_TRACE_INSTRUCTIONS})")
    if ref and ours:
        if len(ref) < MIN_REFERENCE_FRACTION * len(ours):
            errors.append(f"{label}: reference trace is truncated "
                          f"({len(ref)} vs {len(ours)} local instructions)")
        if ref[-1][0] < MIN_REFERENCE_FRACTION * ours[-1][0]:
            errors.append(f"{label}: reference trace is truncated in time "
                          f"(T={ref[-1][0]} vs {ours[-1][0]} local)")
    return errors


def block_match(ref, ri, ours, oi, limit=2000):
    """Instructions matching in both PC and relative T-state from an anchor."""
    if limit <= 0 or not (0 <= ri < len(ref)) or not (0 <= oi < len(ours)):
        raise ValueError("empty block comparison (invalid anchor or limit)")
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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("boot_trace")
    ap.add_argument("input_trace")
    args = ap.parse_args(argv)

    try:
        ref_boot = load_reference(args.boot_trace)
        ref_input = load_reference(args.input_trace)
    except (OSError, ValueError) as exc:
        print(f"compare_trs80gp_trace: {exc}", file=sys.stderr)
        return 2
    ours_boot, boot_ms = capture_local(typing=False)
    ours_input, input_ms = capture_local(typing=True)

    errors = []
    errors.extend(coverage_errors("boot", ref_boot, ours_boot))
    errors.extend(coverage_errors("input", ref_input, ours_input))

    n = common_prefix(ref_boot, ours_boot)
    shortest = min(len(ref_boot), len(ours_boot))
    boot_prefix_ok = bool(shortest) and n == shortest
    last_t = ref_boot[n - 1][0] if n else 0
    print(f"boot prefix: {n} instructions, T=0..{last_t}, "
          f"mismatch={'none' if boot_prefix_ok else 'yes'}")
    if not boot_prefix_ok:
        if shortest:
            print(f"  first divergence: ref={ref_boot[n]} ours={ours_boot[n]}")
        else:
            errors.append("boot: nothing to compare (empty trace)")
    print(f"local milestones: {boot_ms} / {input_ms}")

    rh, oh = anchors(ref_input, 1_700_000), anchors(ours_input, 1_400_000)
    print(f"keyboard-handler anchors: trs80gp={len(rh)} local={len(oh)}")
    if len(rh) < MIN_ANCHORS or len(oh) < MIN_ANCHORS:
        errors.append(f"no keyboard-handler anchors to compare "
                      f"(minimum {MIN_ANCHORS}, got {len(rh)}/{len(oh)})")
    if len(rh) != len(oh):
        errors.append(f"anchor count differs (trs80gp={len(rh)}, local={len(oh)})")
    blocks_ok = True
    for i, (ri, oi) in enumerate(zip(rh, oh), 1):
        try:
            matched, why = block_match(ref_input, ri, ours_input, oi)
        except ValueError as exc:
            matched, why, blocks_ok = 0, str(exc), False
        print(f"  char {i}: {matched} instructions matched "
              f"(stop: {why}, refT={ref_input[ri][0]}, localT={ours_input[oi][0]})")
        if matched < MIN_BLOCK_INSTRUCTIONS:
            blocks_ok = False
            errors.append(f"char {i}: only {matched} block instructions matched "
                          f"(minimum {MIN_BLOCK_INSTRUCTIONS})")
    for error in errors:
        print("  ERROR: " + error)
    ok = not errors and boot_prefix_ok and blocks_ok
    print("RESULT:", "MATCH" if ok else "DIVERGENCE")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
