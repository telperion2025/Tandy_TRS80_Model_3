#!/usr/bin/env python3
"""Stage 5 acceptance: host keys, MODSEL rendering and save states.

These are fast host-side checks plus short ROM boots.  ``screen_text()`` is
intentionally unchanged so all earlier suites stay valid; MODSEL is exposed
through the parallel ``screen_text_32()`` view.  Save states use the explicit
schema in :mod:`state` (ROM digest, no ROM bytes, no in-flight FDC command).

Usage:
    python3 -m tests.test_stage5_polish
    python3 tests/test_stage5_polish.py keys|modsel|state
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machine.keyboard import typing_key as key3              # noqa: E402
from machine.model3 import KEYBOARD_SHIFTED as SHIFT3        # noqa: E402
from model1.keyboard import typing_key as key1               # noqa: E402
from model1.machine import KEYBOARD_SHIFTED as SHIFT1        # noqa: E402
from state import load_file, save_file                       # noqa: E402
from tests.test_model1_cassette import boot_level2, new_machine as new1  # noqa: E402
from tests.test_stage1_boot import boot_to_ready              # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


# ---------------------------------------------------------------------------
def test_host_keys():
    """Lowercase letters and shifted punctuation map to matrix + SHIFT."""
    print("Host-key coverage:")
    for label, mapping, fn in (("Model I", SHIFT1, key1),
                               ("Model III", SHIFT3, key3)):
        check(f"{label}: bare uppercase", fn('A') == ('A', False), str(fn('A')))
        check(f"{label}: lowercase holds SHIFT", fn('a') == ('A', True),
              str(fn('a')))
        check(f"{label}: space", fn(' ') == ('SPACE', False))
        check(f"{label}: every shifted punctuation entry",
              all(fn(ch) == (base, True) for ch, base in mapping.items()),
              f"{len(mapping)} entries")
    check("Model III: backtick is SHIFT+@", key3('`') == ('@', True))
    check("Model III: every printable key resolves",
          all(key3(chr(c))[0] for c in range(0x20, 0x7F)))
    check("Model I: every printable key resolves",
          all(key1(chr(c))[0] for c in range(0x20, 0x7F)))

    # ROM-level smoke: lowercase input and shifted quotes must not produce a
    # syntax error.  The ROM echoes BASIC keywords in upper case.  [S]
    m, _ = boot_to_ready()
    m.type_line('print "a"')
    text = m.video.screen_text()
    check("Model III: lowercase/quote line ran", "?SN" not in text and
          'PRINT "A"' in text, repr(text[-40:]))


# ---------------------------------------------------------------------------
def test_modsel():
    """MODSEL doubles 32 columns in the parallel view only."""
    print("MODSEL 32-column view:")
    m, _ = boot_to_ready()
    m.type_line('10 PRINT 9')
    m.run_frames(5)
    before = m.video.screen_text()
    m.bus.modsel = True
    check("Model III: screen_text unchanged by MODSEL",
          m.video.screen_text() == before)
    line = m.video.screen_text_32().splitlines()[-2]
    plain = before.splitlines()[-2]
    check("Model III: 32-col view doubles characters",
          len(line) == 2 * len(plain) and line == ''.join(c * 2 for c in plain),
          repr(line))

    m1 = new1("level2")
    boot_level2(m1)
    m1.type_line('10 PRINT 9')
    m1.run_frames(5)
    plain1 = m1.video.screen_text().splitlines()[-2]
    m1.bus.cassette.modesel = 1
    line1 = m1.video.screen_text_32().splitlines()[-2]
    check("Model I: screen-mode latch doubles characters",
          line1 == ''.join(c * 2 for c in plain1), repr(line1))


# ---------------------------------------------------------------------------
def _snap_checks(m, label):
    m.type_line('10 PRINT 9')
    m.run_frames(5)
    if hasattr(m.bus, "modsel"):
        m.bus.modsel = True
    else:
        m.bus.cassette.modesel = 1

    # Live cassette/keyboard state: event logs are tuples, held keys a set.
    cas = m.bus.cassette
    cas.out_events = [(m._t + 10, 1), (m._t + 20, 0)]
    cas.in_transitions = [(m._t + 30, 1), (m._t + 40, 0)]
    cas.in_pos = 1
    # Host-side peripheral captures are snapshots too, even though they are
    # not architectural: the printer panel and sound monitor must not lose
    # their history across a state restore.  [S]
    m.bus.printer_output[:] = [0x41, 0x0D, 0x0A, 0x42]
    cas.sound_events = [(m._t + 50, 1), (m._t + 60, 2)]
    cas.sound_pcm = bytearray((127, 254, 0))
    cas.sound_level = 2
    cas._sound_armed = True
    cas._sound_flushed_t = m._t + 60
    cas._sound_roundoff = 0.25
    m.keyboard.set_key("LSHIFT", True)
    snapshot = m.save_state()
    m.keyboard.set_key("LSHIFT", False)
    saved_out = list(cas.out_events)
    saved_in = list(cas.in_transitions)
    saved_printer = list(m.bus.printer_output)
    saved_sound = (list(cas.sound_events), bytes(cas.sound_pcm),
                   cas.sound_level, cas._sound_armed,
                   cas._sound_flushed_t, cas._sound_roundoff)

    before = (m.video.screen_text(), m._t, m.cpu.pc,
              bytes(m.bus.ram), bytes(m.bus.vram))
    cas.out_events = []
    cas.in_transitions = []
    cas.in_pos = 0
    m.bus.printer_output.clear()
    cas.sound_events.clear()
    cas.sound_pcm.clear()
    cas.sound_level = 0
    cas._sound_armed = False
    cas._sound_flushed_t = 0
    cas._sound_roundoff = 0.0
    m.type_line("NEW")
    m.run_frames(10)
    if hasattr(m.bus, "modsel"):
        m.bus.modsel = False
    else:
        m.bus.cassette.modesel = 0
    check(f"{label}: state mutation changed the screen",
          m.video.screen_text() != before[0])
    m.load_state(snapshot)
    after = (m.video.screen_text(), m._t, m.cpu.pc,
             bytes(m.bus.ram), bytes(m.bus.vram))
    check(f"{label}: save/load restores machine exactly", after == before)
    check(f"{label}: cassette event logs restored",
          cas.out_events == saved_out and cas.in_transitions == saved_in
          and cas.in_pos == 1, repr(cas.out_events))
    check(f"{label}: printer capture restored",
          m.bus.printer_output == saved_printer, repr(m.bus.printer_output))
    sound_now = (list(cas.sound_events), bytes(cas.sound_pcm),
                 cas.sound_level, cas._sound_armed,
                 cas._sound_flushed_t, cas._sound_roundoff)
    check(f"{label}: cassette-aux sound capture restored",
          isinstance(cas.sound_pcm, bytearray) and sound_now == saved_sound,
          repr(sound_now))
    held_restored = ("LSHIFT" in m.keyboard._down
                     if hasattr(m.keyboard, "_down")
                     else bool(m.keyboard.rows[7] & 0x01))
    check(f"{label}: held-key state restored", held_restored)
    m.keyboard.set_key("LSHIFT", False)
    latch = m.bus.modsel if hasattr(m.bus, "modsel") else \
        m.bus.cassette.modesel
    check(f"{label}: MODSEL latch included in state", bool(latch))


def test_save_state():
    """Versioned snapshots restore CPU, RAM, clocks and latches."""
    print("Save states:")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "machine.state")
        m, _ = boot_to_ready()
        sound3 = [(m._t + 7, 3)]
        m.bus.printer_output[:] = [0x5A]
        m.bus.cassette.sound_events = list(sound3)
        save_file(m, path)
        _snap_checks(m, "Model III")
        load_file(m, path)
        check("Model III: file round trip restores boot screen",
              m.video.screen_text().endswith("READY\n>"))
        check("Model III: file round trip restores peripheral captures",
              m.bus.printer_output == [0x5A]
              and m.bus.cassette.sound_events == sound3,
              repr((m.bus.printer_output, m.bus.cassette.sound_events)))
        m1 = new1("level2")
        boot_level2(m1)
        sound1 = [(m1._t + 9, 1)]
        m1.bus.printer_output[:] = [0x4B]
        m1.bus.cassette.sound_events = list(sound1)
        save_file(m1, path)
        _snap_checks(m1, "Model I")
        load_file(m1, path)
        check("Model I: file round trip restores boot screen",
              m1.video.screen_text().endswith("READY\n>_"))
        check("Model I: file round trip restores peripheral captures",
              m1.bus.printer_output == [0x4B]
              and m1.bus.cassette.sound_events == sound1,
              repr((m1.bus.printer_output, m1.bus.cassette.sound_events)))


# ---------------------------------------------------------------------------
def main(argv=None):
    valid = {"all", "keys", "modsel", "state"}
    if argv is None:
        args = list(sys.argv)
        which = args[1] if len(args) > 1 else "all"
    else:
        args = list(argv)
        # Accept either ["selector"] or a full ["prog", "selector"].
        if not args:
            which = "all"
        elif len(args) > 1 and args[0] not in valid:
            which = args[1]
        else:
            which = args[0]
    if which not in valid:
        print(f"unknown selector: {which!r} "
              f"(expected one of: {', '.join(sorted(valid))})", file=sys.stderr)
        return 1
    if which in ("all", "keys"):
        test_host_keys()
    if which in ("all", "modsel"):
        test_modsel()
    if which in ("all", "state"):
        test_save_state()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print("  " + failure)
        return 1
    print("All Stage 5 polish checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
