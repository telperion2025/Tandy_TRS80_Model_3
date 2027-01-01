#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Deterministic Model I timing/golden-log harness.

This records a compact, repeatable trace of the boot path used by the
acceptance tests:

  Level I:  power-on -> READY -> `PRINT 9` -> 9 -> READY
  Level II: power-on -> MEM SIZE? -> READY -> `PRINT 9` -> 9 -> READY

Events are stamped with machine T-states (1,774,080 Hz).  The harness also
captures scripted keyboard events (with their matrix row/bit) and cassette
port 0xFF write/sound events.  The committed golden is a deterministic local
baseline; its boot and PRINT 9 instruction timing was cross-checked against
trs80gp 2.5.8 bus traces (see docs/trs80-model-1/trs80gp-comparison.md and
tools/compare_trs80gp_trace.py).

Usage:
    python3 -m tools.timing_log --write     # regenerate tests/golden/model1_timing.json
    python3 -m tools.timing_log --verify    # compare against the golden file
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from model1 import Model1, load_rom                    # noqa: E402
from model1.keyboard import KEY_MATRIX, KEYBOARD_SHIFTED  # noqa: E402

GOLDEN_PATH = os.path.join(ROOT, "tests", "golden", "model1_timing.json")
MAX_T = 60 * 29568 * 20           # 20 seconds of machine time is plenty


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")


FAILURES = []


def screen(m):
    return m.video.screen_text()


def note_key(m, trace, name, action):
    key = KEYBOARD_SHIFTED.get(name, name)
    if name == ' ':
        key = 'SPACE'
    row, bit = KEY_MATRIX[key.upper()]
    trace["keys"].append({
        "t": m._t,
        "name": name,
        "action": action,
        "row": row,
        "bit": bit,
    })


def run_until(m, trace, label, predicate, max_t=MAX_T):
    """Step until predicate(screen_text) is true, stamping at the instruction
    boundary that changed VRAM (not at a coarse frame boundary)."""
    previous = bytes(m.bus.vram)
    initial = screen(m)
    if predicate(initial):
        trace["milestones"][label] = m._t
        return initial
    while m._t < max_t:
        m.step()
        current = bytes(m.bus.vram)
        if current == previous:
            continue
        previous = current
        text = screen(m)
        if predicate(text):
            trace["milestones"][label] = m._t
            return text
    raise AssertionError(f"timing log: {label} not reached by T={m._t}")


def tap(m, trace, key, hold=3, gap=2):
    note_key(m, trace, key, "down")
    m.keyboard.press(key)
    m.run_frames(hold)
    note_key(m, trace, key, "up")
    m.keyboard.release(key)
    m.run_frames(gap)


def type_line(m, trace, text, settle_frames=2):
    """Mirror Model1.type_line() exactly, but log each key event."""
    for ch in text.upper():
        key = KEYBOARD_SHIFTED.get(ch, ch)
        shift = key != ch
        if ch == ' ':
            key = 'SPACE'
        if shift:
            note_key(m, trace, 'LSHIFT', "down")
            m.keyboard.press('LSHIFT')
        note_key(m, trace, key, "down")
        m.keyboard.press(key)
        m.run_frames(3)
        note_key(m, trace, key, "up")
        m.keyboard.release(key)
        if shift:
            note_key(m, trace, 'LSHIFT', "up")
            m.keyboard.release('LSHIFT')
        m.run_frames(2)
    note_key(m, trace, 'ENTER', "down")
    m.keyboard.press('ENTER')
    m.run_frames(settle_frames)
    note_key(m, trace, 'ENTER', "up")
    m.keyboard.release('ENTER')
    m.run_frames(settle_frames)


def new_trace():
    return {"milestones": {}, "keys": [], "screen": []}


def capture(which):
    rom = load_rom(os.path.join(ROOT, "roms", f"model1_{which}.rom.b64"))
    m = Model1(rom)
    trace = new_trace()
    if which == "level1":
        run_until(m, trace, "ready", lambda t: "READY" in t)
    else:
        run_until(m, trace, "mem_size", lambda t: "MEM SIZE?" in t)
        tap(m, trace, "ENTER")
        run_until(m, trace, "ready", lambda t: "READY" in t)
    type_line(m, trace, "PRINT 9")
    run_until(m, trace, "print9", lambda t: " 9" in t)
    run_until(m, trace, "print9_ready", lambda t: t.endswith("READY\n>_"))
    m.bus.cassette.flush_sound(m._t)
    trace["screen"] = screen(m).splitlines()
    trace["cassette_writes"] = [list(e) for e in m.bus.cassette.out_events]
    trace["sound_events"] = [list(e) for e in m.bus.cassette.sound_events]
    trace["sound_samples"] = len(m.bus.cassette.sound_pcm)
    trace["t_end"] = m._t
    return trace


def capture_all():
    return {
        "version": 1,
        "cpu_hz": 1_774_080,
        "note": "Deterministic emulator baseline; boot/PRINT 9 timing cross-checked against trs80gp 2.5.8.",
        "runs": {name: capture(name) for name in ("level1", "level2")},
    }


def write_golden():
    data = capture_all()
    os.makedirs(os.path.dirname(GOLDEN_PATH), exist_ok=True)
    with open(GOLDEN_PATH, "w") as f:
        json.dump(data, f, indent=2, sort_keys=True)
        f.write("\n")
    print(f"wrote {GOLDEN_PATH}")
    for name, run in data["runs"].items():
        print(f"  {name}: milestones={run['milestones']} t_end={run['t_end']}")


def verify_golden():
    with open(GOLDEN_PATH) as f:
        golden = json.load(f)
    actual = capture_all()
    check("golden log matches", actual == golden,
          "" if actual == golden else "see diff below")
    if actual != golden:
        import difflib
        a = json.dumps(golden, indent=2, sort_keys=True).splitlines()
        b = json.dumps(actual, indent=2, sort_keys=True).splitlines()
        print("\n".join(difflib.unified_diff(a, b, "golden", "actual",
                                             lineterm="")))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--write", action="store_true")
    group.add_argument("--verify", action="store_true")
    args = ap.parse_args()
    if args.write:
        write_golden()
    else:
        verify_golden()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S)")
        for f in FAILURES:
            print("  -", f)
        sys.exit(1)


if __name__ == "__main__":
    main()
