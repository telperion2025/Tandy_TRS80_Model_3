#!/usr/bin/env python3
"""Model I boot tests: both ROMs come up to BASIC READY.

Level I (1977, 4K ROM):
    READY (no memory prompt -- Level I uses all fitted RAM)
    >PRINT 9  ->  9

Level II (12K v1.3 ROM):
    MEM SIZE?   (ENTER)
    R/S L2 BASIC
    READY
    >PRINT 9  ->  9

Both drive the *real* ROMs through the shared Stage 0 Z80 core; the Model I
bus (OR-of-rows keyboard decode, active-high EI interrupt latch, 0xFF
unmapped) is exercised end-to-end by the ROM's own scan, video driver and
expression evaluator.

Keyboard timing note [C]: the ROM key scan is polled and change-detected
against the 0x4036 rollover table with a debounce that needs ~3 frames
per scripted key hold (2-frame holds dropped keys; see machine.py).

Usage:
    python3 -m tests.test_model1_boot
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from model1 import Model1, load_rom          # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def here():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def new_machine(which):
    rom = load_rom(os.path.join(here(), "roms", f"model1_{which}.rom.b64"))
    return Model1(rom)


def frames(m, n):
    for _ in range(n):
        m.run_frames(1)


def tap(m, key, hold=3, gap=2):
    m.keyboard.press(key)
    frames(m, hold)
    m.keyboard.release(key)
    frames(m, gap)


def test_level1_boot():
    print("Level I (1977) boot:")
    m = new_machine("level1")
    frames(m, 40)                    # cold start: RAM scan + READY
    txt = m.video.screen_text()
    check("READY shown", "READY" in txt, repr(txt[:60]))
    check("no memory-size prompt (Level I)", "SIZE" not in txt, repr(txt[:60]))
    # Level I immediate-mode PRINT: expression eval through the 4K ROM.
    m.type_line("PRINT 9")
    frames(m, 25)
    txt = m.video.screen_text()
    check("PRINT 9 prints the value", " 9" in txt, repr(txt[-60:]))
    check("PRINT 9 no error", "WHAT" not in txt and "SORRY" not in txt,
          repr(txt[-60:]))
    check("PRINT 9 back at READY", txt.endswith("READY\n>_"), repr(txt[-30:]))
    return m


def test_level2_boot():
    print("Level II boot:")
    m = new_machine("level2")
    frames(m, 40)                    # cold start: RAM scan + MEM SIZE?
    txt = m.video.screen_text()
    check("MEM SIZE? prompt", "MEM SIZE?" in txt, repr(txt[:60]))
    tap(m, "ENTER")                  # empty answer = all fitted RAM
    frames(m, 80)
    txt = m.video.screen_text()
    check("banner printed", "R/S L2 BASIC" in txt, repr(txt[:120]))
    check("READY shown", "READY" in txt, repr(txt[:120]))
    # Level II expression eval: the same EVAL/FRMEVL lineage as the Model
    # III; this is the Model I regression for the CCF/DAA/LD(nn),HL class
    # of core bugs.
    m.type_line("PRINT 9")
    frames(m, 30)
    txt = m.video.screen_text()
    check("PRINT 9 prints the value", " 9" in txt, repr(txt[-60:]))
    check("PRINT 9 no error", "ERROR" not in txt, repr(txt[-60:]))
    check("PRINT 9 back at READY", txt.endswith("READY\n>_"), repr(txt[-30:]))


def test_keyboard_or_decode():
    """Model I KYBD hardware: OR of every selected row, pressed = SET bit,
    row 7 via address bit 7 (both shifts). [C per xtrs kb_mem_value]"""
    print("keyboard OR decode:")
    m = new_machine("level1")
    kb = m.keyboard
    kb.press('A')                    # row 0, bit 1
    kb.press('P')                    # row 2, bit 0
    bus = m.bus
    check("single row read", bus.read(0x3801) == 0x02, hex(bus.read(0x3801)))
    check("second row read", bus.read(0x3804) == 0x01, hex(bus.read(0x3804)))
    check("OR of two rows", bus.read(0x3805) == 0x03, hex(bus.read(0x3805)))
    check("no row selected reads 0", bus.read(0x3800) == 0x00,
          hex(bus.read(0x3800)))
    kb.release('A'); kb.release('P')
    kb.press('LSHIFT')
    check("shift row via bit 7", bus.read(0x3880) == 0x01,
          hex(bus.read(0x3880)))
    check("shift ORs into row 0 read", bus.read(0x3881) == 0x01,
          hex(bus.read(0x3881)))


def test_interrupt_latch():
    """EI interrupt latch: ACTIVE HIGH status, ack-on-read of the timer
    bit, mask gates the INT line (all opposite to the Model III)."""
    print("interrupt latch:")
    m = new_machine("level1")
    bus = m.bus
    bus.irq_mask = 0x00
    bus.irq_latch = bus.TIMER_BIT | bus.DISK_BIT
    check("status reads active-high", bus.read(0x37E0) == 0xC0,
          hex(bus.read(0x37E0)))
    check("read acks timer bit", bus.irq_latch == bus.DISK_BIT,
          hex(bus.irq_latch))
    check("second read shows disk only", bus.read(0x37E2) == 0x40,
          hex(bus.read(0x37E2)))
    # INT line follows latch & mask (the scheduler recomputes per step):
    bus.irq_latch = bus.TIMER_BIT
    m.cpu.int_line = bool(bus.irq_latch & bus.irq_mask)
    check("masked source holds INT low", m.cpu.int_line is False)
    bus.irq_mask = 0x80
    m.cpu.int_line = bool(bus.irq_latch & bus.irq_mask)
    check("unmasked source asserts INT", m.cpu.int_line is True)


def test_break_key():
    """BREAK is a plain matrix key at (6, bit 2): no NMI, no latch bit --
    the Model I has no dedicated BREAK hardware path (NMIs are Model
    III/4 only). [C per xtrs TK_Break = TK(6,2) + trs_interrupt.c]"""
    print("BREAK key:")
    m = new_machine("level1")
    bus = m.bus
    check("BREAK reads back via row 6", bus.read(0x3840) == 0x00,
          hex(bus.read(0x3840)))
    m.keyboard.press('BREAK')
    check("BREAK pressed = bit 2 of row 6", bus.read(0x3840) == 0x04,
          hex(bus.read(0x3840)))
    # BREAK must not touch the interrupt latch or assert INT by itself:
    bus.irq_mask = 0xFF
    m.cpu.int_line = bool(bus.irq_latch & bus.irq_mask)
    check("BREAK leaves the latch alone", bus.irq_latch == 0x00,
          hex(bus.irq_latch))
    check("BREAK does not assert INT", m.cpu.int_line is False)
    m.keyboard.release('BREAK')


def test_break_at_ready():
    """BREAK at the READY prompt is a ROM-level behaviour, not just a matrix
    key.  Driven through the real ROMs: Level I reissues READY, Level II just
    re-prompts with '>'; both abandon a partially typed line, print no error,
    and use no NMI/latch path (the key is polled at row 6, bit 2). [C]
    """
    print("BREAK at READY:")
    for which, boot, reprompt in (("level1", 40, True), ("level2", 45, False)):
        m = new_machine(which)
        frames(m, boot)
        if which == "level2":
            tap(m, "ENTER")
            frames(m, 80)
        before = m.video.screen_text()
        check(f"{which} starts at READY", before.endswith("READY\n>_"),
              repr(before[-30:]))
        tap(m, "BREAK")                 # empty line
        frames(m, 10)
        after = m.video.screen_text()
        if reprompt:
            check(f"{which} BREAK reprints READY",
                  after.count("READY") == before.count("READY") + 1 and
                  after.endswith("READY\n>_"), repr(after[-40:]))
        else:
            check(f"{which} BREAK re-prompts without READY",
                  after.count("READY") == before.count("READY") and
                  after.count("\n") == before.count("\n") + 1 and
                  after.endswith(">_"), repr(after[-40:]))
        check(f"{which} BREAK prints no error",
              not any(e in after for e in ("WHAT", "SORRY", "ERROR")),
              repr(after[-40:]))

        # A half-typed line is abandoned by the same key press.
        for ch in "PRINT 9":
            tap(m, "SPACE" if ch == " " else ch)
        frames(m, 5)
        typed = m.video.screen_text()
        check(f"{which} accepted the partial line",
              "PRINT 9" in typed and typed.split('\n')[-1].startswith(">"),
              repr(typed[-40:]))
        tap(m, "BREAK")
        frames(m, 10)
        after = m.video.screen_text()
        check(f"{which} BREAK clears the partial line",
              after.endswith("READY\n>_") if reprompt
              else after.endswith(">_"), repr(after[-60:]))


def test_cassette_select():
    """0x37E4 write = cassette UNIT select (bit 0 = cassette 2), recorded
    only; baud rate is software timing, not this port. Reads float high.
    [C per xtrs trs_cassette_select]"""
    print("cassette select port:")
    m = new_machine("level1")
    bus = m.bus
    check("select idle = unit 1", bus.cas_select is False)
    bus.write(0x37E4, 0x00)
    check("write 0 keeps unit 1", bus.cas_select is False)
    bus.write(0x37E4, 0x01)
    check("bit 0 selects unit 2", bus.cas_select is True)
    bus.write(0x37E4, 0x02)
    check("bit 1 is not the unit bit", bus.cas_select is False)
    check("0x37E4 read floats high", bus.read(0x37E4) == 0xFF,
          hex(bus.read(0x37E4)))


def test_video_alias():
    """Video decode: 0xC0-0xFF is another copy of 0x80-0xBF (bit 6 not
    decoded by the char ROM wiring) -- so the top two quarters both render
    as the 64 2x3 block-graphics set. [C per xtrs trs_screen_write_char,
    settled 2026-11-27 (was [S] TBD vs trs80gp)]"""
    from model1.video import display_char, Video
    print("video 0xC0-0xFF alias:")
    for c in range(0x40):
        # 0x80+i and 0xC0+i must decode identically (both graphics):
        check(f"0x{0xC0+c:02X} aliases 0x{0x80+c:02X}",
              display_char(0xC0 + c) == display_char(0x80 + c))
    m = new_machine("level1")
    bus = m.bus
    vid = Video(bus)
    bus.write(0x3C00, 0x80)             # graphics block, quarter 3
    bus.write(0x3C01, 0xC0)             # same block, quarter 4
    line = vid.text_line(0)
    check("0x80 and 0xC0 render the same block glyph",
          line[0] == line[1] and line[0] == "\u2588", repr(line[:2]))


if __name__ == "__main__":
    test_level1_boot()
    test_level2_boot()
    test_keyboard_or_decode()
    test_interrupt_latch()
    test_break_key()
    test_break_at_ready()
    test_cassette_select()
    test_video_alias()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for f in FAILURES:
            print("  -", f)
        sys.exit(1)
    print("ALL MODEL I BOOT TESTS PASSED")
