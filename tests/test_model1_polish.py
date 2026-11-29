#!/usr/bin/env python3
"""M1-4 Model I polish tests: pixel raster, cassette-aux sound, golden log.

The renderer tests use xtrs CG 1 (stock Model I character generator) as the
font oracle, including the Z30 gate that reconstructs the unstored video RAM
bit 6.  The sound tests check xtrs' 11,025 Hz 1-bit-DAC law with the motor
off.  The golden log is the deterministic boot/PRINT 9 timing baseline in
``tests/golden/model1_timing.json``.

Usage:
    python3 -m tests.test_model1_polish
    python3 tests/test_model1_polish.py video
    python3 tests/test_model1_polish.py sound
    python3 tests/test_model1_polish.py timing
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from model1.cassette import Cassette          # noqa: E402
from model1.video import (                   # noqa: E402
    FRAME_COLS, FRAME_ROWS, PHYS_COLS, PHYS_ROWS,
    Video, cg_index, glyph_rows, graphics_bits,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def blank_video():
    class Bus:
        vram = bytearray(0x400)
    return Video(Bus())


# ---------------------------------------------------------------------------
def test_video():
    print("Model I pixel renderer:")
    # Z30 gate: Level II letters at 0x01-0x1A land in the ASCII half;
    # Level I plain ASCII (bit 5 set) lands in the lower half.
    check("Level II 'M' CG address", cg_index(0x0D) == 0x4D,
          hex(cg_index(0x0D)))
    check("Level I 'R' CG address", cg_index(0x52) == 0x52,
          hex(cg_index(0x52)))
    m_rows = glyph_rows(0x0D)
    check("stock CG 'M' scan lines",
          m_rows[1:9] == (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11, 0x00),
          " ".join(hex(x) for x in m_rows[1:9]))

    # Graphics: bit 0/1 top, 2/3 middle, 4/5 bottom; bit 6 undecoded.
    check("0x80 blank", graphics_bits(0x80) == (0,) * 6,
          str(graphics_bits(0x80)))
    check("0xBF all lit", graphics_bits(0xBF) == (1,) * 6,
          str(graphics_bits(0xBF)))
    check("0x81 top-left only",
          graphics_bits(0x81) == (1, 0, 0, 0, 0, 0),
          str(graphics_bits(0x81)))
    check("0xC0 aliases 0x80", graphics_bits(0xC0) == graphics_bits(0x80))
    check("0xFF aliases 0xBF", graphics_bits(0xFF) == graphics_bits(0xBF))
    check("text byte has no graphics bits", graphics_bits(0x41) is None)

    vid = blank_video()
    vid.bus.vram[0] = 0x80                 # blank squots
    vid.bus.vram[1] = 0x81                 # top-left squot only
    check("framebuffer geometry",
          len(vid.framebuffer()) == FRAME_ROWS == 48
          and all(len(r) == FRAME_COLS == 128 for r in vid.framebuffer()))
    check("0x80 squots are dark",
          vid.framebuffer()[0][:2] == [0, 0],
          str(vid.framebuffer()[0][:2]))
    check("0x81 lights top-left squot",
          vid.framebuffer()[0][2:4] == [1, 0],
          str(vid.framebuffer()[0][2:4]))
    check("semigraphics dot geometry 384x192",
          len(vid.physical_framebuffer()) == PHYS_ROWS == 192
          and all(len(r) == PHYS_COLS == 384
                  for r in vid.physical_framebuffer()))
    check("one squot is a solid 3x4 dot block",
          [vid.physical_pixel(x, 0) for x in range(6, 12)] == [1] * 3 + [0] * 3
          and [vid.physical_pixel(6, y) for y in range(4)] == [1] * 4
          and vid.physical_pixel(6, 4) == 0)

    # Text is rasterized from the CG bitmap, then downsampled by coverage
    # for the 128x48 logical view.
    text_vid = blank_video()
    text_vid.bus.vram[0] = 0x0D            # 'M' in Level II encoding
    rows = glyph_rows(0x0D)
    physical = text_vid.physical_framebuffer()
    check("physical text glyph row 0 matches CG",
          physical[1][:6] == [(rows[1] >> x) & 1 for x in range(6)],
          str(physical[1][:6]))
    check("logical text downsample has lit squots",
          any(text_vid.framebuffer()[0]),
          str(text_vid.framebuffer()[0][:10]))


# ---------------------------------------------------------------------------
def test_sound():
    print("cassette-aux sound:")
    check("DAC level law",
          [Cassette.pcm_level(n) for n in range(4)] == [127, 254, 0, 127])
    cas = Cassette()
    cas.out(0x01); cas.stamp(1000)          # motor off, data 1
    cas.out(0x02); cas.stamp(2000)          # data 2
    cas.out(0x02); cas.stamp(3000)          # repeated level: no retrigger
    cas.flush_sound(4000)
    # The first motor-off write arms the DAC without a transient event;
    # only later level changes are audible transitions.
    check("motor-off data edges recorded",
          cas.sound_events == [(2000, 2)], str(cas.sound_events))
    check("PCM is 6 samples of 127, 6 of 254, then 13 of 0",
          list(cas.sound_pcm) == [127] * 6 + [254] * 6 + [0] * 13,
          f"{len(cas.sound_pcm)} samples")

    # Motor-on switches the port from sound back to tape, with no loss of
    # write-side pulse capture (M1-2 behaviour preserved).
    cas2 = Cassette()
    cas2.out(0x01); cas2.stamp(1000)
    cas2.out(0x05); cas2.stamp(2000)        # motor on, data 1
    cas2.out(0x06); cas2.stamp(3000)        # tape write transition
    cas2.flush_sound(4000)
    check("motor-on leaves sound events alone",
          cas2.sound_events == [], str(cas2.sound_events))
    check("tape pulses still captured",
          cas2.out_events == [(2000, 1), (3000, 2)], str(cas2.out_events))
    check("motor state still decoded", cas2.motor is True)


# ---------------------------------------------------------------------------
def test_timing():
    print("golden timing log:")
    from tools.timing_log import GOLDEN_PATH, capture_all
    with open(GOLDEN_PATH) as f:
        golden = json.load(f)
    actual = capture_all()
    check("boot/PRINT 9 timing log matches golden", actual == golden)
    check("golden has both ROMs",
          set(golden["runs"]) == {"level1", "level2"})
    check("golden stamps key port events",
          all(len(r["keys"]) >= 12 for r in golden["runs"].values()))


def main(argv=None):
    valid = {"all", "video", "sound", "timing"}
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
    if which in ("all", "video"):
        test_video()
    if which in ("all", "sound"):
        test_sound()
    if which in ("all", "timing"):
        test_timing()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL MODEL I POLISH TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
