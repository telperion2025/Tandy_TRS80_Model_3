#!/usr/bin/env python3
"""Stage 6 acceptance: Tkinter frontend logic (no window is opened).

The controller and helpers are Tk-free, so these checks run headlessly:

    python3 -m tests.test_stage6_frontend unit
    python3 -m tests.test_stage6_frontend m1
    python3 -m tests.test_stage6_frontend m3
    python3 -m tests.test_stage6_frontend

The ROM-driven checks boot through the real ROMs, capture a synthetic CSAVE,
round-trip it through the controller's CAS/WAV importer and verify CLOAD.
"""
import os
import sys
import tempfile
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ui.frontend import FrontendController                  # noqa: E402
from ui.keymap import keysym_to_trs                          # noqa: E402
from ui.render import (                                      # noqa: E402
    bits_to_ppm, decode_cell, model3_cell_rects, model3_layout,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


# ---------------------------------------------------------------------------
def test_unit():
    print("Headless frontend helpers:")
    check("ENTER keysym", keysym_to_trs("Return", 3, "") == ("ENTER", False))
    check("BREAK is Escape", keysym_to_trs("Escape", 1, "") == ("BREAK", False))
    check("CLEAR is Home", keysym_to_trs("Home", 3, "") == ("CLEAR", False))
    check("lowercase holds SHIFT",
          keysym_to_trs("a", 3, "a") == ("A", True))
    check("uppercase does not hold SHIFT",
          keysym_to_trs("A", 3, "A") == ("A", False))
    check("shifted punctuation fallback",
          keysym_to_trs("exclam", 3, "") == ("1", True))
    check("Model III backtick is SHIFT+@",
          keysym_to_trs("grave", 3, "") == ("@", True))
    check("Model I unmapped backtick rejected",
          keysym_to_trs("grave", 1, "") is None)
    check("unmapped bracket rejected",
          keysym_to_trs("bracketleft", 3, "") is None)
    check("Shift modifier ignored", keysym_to_trs("Shift_L", 3, "") is None)

    ppm = bits_to_ppm([[1, 0], [0, 1]], scale=2)
    check("PPM header", ppm.startswith(b"P6\n4 4\n255\n"),
          repr(ppm[:20]))
    check("PPM pixel count", len(ppm) > len(b"P6\n4 4\n255\n") and
          len(ppm) - len(b"P6\n4 4\n255\n") == 4 * 4 * 3)

    check("text cell decoded", decode_cell(0x41) == ("text", "A"))
    check("control cell is a block", decode_cell(0x01)[0] == "block")
    check("blank cell decoded", decode_cell(0x00)[0] == "blank")
    check("all-lit graphics cell has six squots",
          len(model3_cell_rects(0, 0, 0xBF, 10, 15)) == 6)
    check("blank graphics cell has no squots",
          len(model3_cell_rects(0, 0, 0x80, 10, 15)) == 0)
    check("MODSEL layout doubles character width",
          model3_layout(True) == (32, 20, 15, 640))


def _wait_tape(controller, seconds=20):
    for _ in range(60 * seconds):
        controller.advance(1)
        if controller.tape_running:
            return True
    return False


def _check_peripherals(ctrl):
    """Headless coverage for the optional printer/sound panel controller API."""
    bus = ctrl.machine.bus
    bus.printer_output.extend([0x41, 0x0D, 0x0A, 0x42])
    check("printer text decodes CR/LF", ctrl.printer_text() == "A\nB",
          repr(ctrl.printer_text()))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "printer.txt")
        ctrl.save_printer_text(path)
        with open(path, encoding="utf-8") as fh:
            check("printer text saved", fh.read() == "A\nB")
    ctrl.clear_printer()
    check("printer capture cleared", ctrl.printer_text() == "")

    ctrl.clear_sound()
    t0 = ctrl.machine._t
    cas = bus.cassette
    cas.out(0)
    cas.stamp(t0 + 200)
    cas.out(1)
    cas.stamp(t0 + 400)
    cas.out(2)
    cas.stamp(t0 + 600)
    events = ctrl.sound_events()
    check("cassette-aux transitions captured",
          events == [(t0 + 400, 1), (t0 + 600, 2)], repr(events))
    check("cassette-aux level tracked", ctrl.sound_level() == 2)
    samples = ctrl.sound_sample_count()
    check("cassette-aux PCM generated", samples > 0, f"{samples} samples")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "sound.wav")
        ctrl.export_sound_wav(path)
        with wave.open(path, "rb") as wav:
            params = wav.getparams()
            check("sound WAV is 8-bit mono 11,025 Hz",
                  (params.nchannels, params.sampwidth, params.framerate)
                  == (1, 1, 11025), repr(params))
            check("sound WAV frame count", params.nframes == samples,
                  f"{params.nframes}/{samples}")
    ctrl.clear_sound()
    check("sound capture cleared",
          ctrl.sound_events() == [] and ctrl.sound_sample_count() == 0)


# ---------------------------------------------------------------------------
def test_model1():
    print("Model I frontend controller (real ROM, CAS/WAV and states):")
    ctrl = FrontendController(model=1, level="level2")
    check("Level II boots to READY", ctrl.screen_text().endswith("READY\n>_"),
          repr(ctrl.screen_text()[-30:]))
    ctrl.type_text("10 PRINT 9")
    check("host typing reaches BASIC", "10 PRINT 9" in ctrl.screen_text())
    _check_peripherals(ctrl)

    edges = ctrl.capture_csave()
    check("CSAVE captured", len(edges) > 2000, f"{len(edges)} edges")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "program.cas")
        image = ctrl.export_cas(path)
        check("CAS export has Level II leader",
              image.data[255:260] == b"\xa5\xd3\xd3\xd3T",
              image.data[255:260].hex(" "))
        ctrl.type_text("NEW")
        ctrl.run_frames(20)      # let the ROM finish NEW before typing again
        parsed, rate = ctrl.load_cas(path)
        check("CAS import fingerprints Level II",
              parsed.format == "level2" and rate == 500,
              f"{parsed.format}/{rate}")
        ctrl.type_text("CLOAD")
        check("tape motor started", _wait_tape(ctrl))
        for _ in range(60 * 12):
            ctrl.advance(1)
        ctrl.type_text("LIST")
        ctrl.run_frames(30)
        check("CLOAD restores program", "10 PRINT 9" in ctrl.screen_text(),
              repr(ctrl.screen_text()[-80:]))

        snap_path = os.path.join(tmp, "machine.state")
        ctrl.save_state(snap_path)
        before = ctrl.screen_text()
        ctrl.type_text("NEW")
        ctrl.run_frames(5)
        ctrl.load_state(snap_path)
        check("save state restores screen", ctrl.screen_text() == before)


# ---------------------------------------------------------------------------
def test_model3():
    print("Model III frontend controller (real ROM, keys, MODSEL, states):")
    ctrl = FrontendController(model=3)
    check("Model III boots to READY", ctrl.screen_text().endswith("READY\n>"),
          repr(ctrl.screen_text()[-30:]))
    ctrl.type_text('print "a"')
    text = ctrl.screen_text()
    check("lowercase/quote host typing runs", 'PRINT "A"' in text and "\nA\n" in text,
          repr(text[-40:]))
    _check_peripherals(ctrl)

    plain = ctrl.screen_text()
    ctrl.machine.bus.modsel = True
    check("screen_text unchanged by MODSEL", ctrl.screen_text() == plain)
    check("controller reports MODSEL", ctrl.modsel)
    expanded = ctrl.screen_text_32().splitlines()[-2]
    doubled = "".join(c * 2 for c in plain.splitlines()[-2])
    check("32-column view doubles characters", expanded == doubled,
          repr(expanded))

    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "state.dat")
        ctrl.save_state(path)
        before = (ctrl.screen_text(), ctrl.machine._t, ctrl.modsel)
        ctrl.machine.bus.modsel = False   # perturb the latched mode
        ctrl.type_text("NEW")
        ctrl.run_frames(5)
        ctrl.load_state(path)
        check("save state restores screen, clock and MODSEL",
              (ctrl.screen_text(), ctrl.machine._t, ctrl.modsel) == before)

    ctrl.machine.bus.modsel = False
    ctrl.type_text("10 PRINT 9")
    edges = ctrl.capture_csave()
    check("Model III CSAVE captured", len(edges) > 700, f"{len(edges)} edges")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "program.wav")
        ctrl.export_wav(path)
        ctrl.type_text("NEW")
        ctrl.run_frames(20)
        ctrl.load_wav(path, bit_rate=1500)
        ctrl.type_text("CLOAD")
        check("tape motor started", _wait_tape(ctrl, seconds=25))
        for _ in range(50 * 15):
            ctrl.advance(1)
        ctrl.type_text("LIST")
        ctrl.run_frames(30)
        check("CLOAD restores program", "10 PRINT 9" in ctrl.screen_text(),
              repr(ctrl.screen_text()[-80:]))


# ---------------------------------------------------------------------------
def main(argv=None):
    valid = {"all", "unit", "m1", "m3"}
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
    if which in ("all", "unit"):
        test_unit()
    if which in ("all", "m1"):
        test_model1()
    if which in ("all", "m3"):
        test_model3()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print("  " + failure)
        return 1
    print("All Stage 6 frontend checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
