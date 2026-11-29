#!/usr/bin/env python3
"""Model I cassette port tests: the 1977 bit-banged tape interface, driven
by the REAL ROMs' own CSAVE/CLOAD routines.

Port law under test [C per xtrs trs_io.c + Level II ROM source
(kiwisincebirth/TRS-80-ROMS MDL1LEV2.Z80, which matches our v1.3 ROM
byte-for-byte)]:

  OUT 0xFF: bit 3 = screen-mode latch, bit 2 = cassette motor,
            bits 1-0 = cassette data level
  IN  0xFF: (modesel ? 0x7F : 0x3F) | flipflop-in-bit-7

Write pulse law (CTPULS at ROM 0x01D9, measured cycle-exact):
  one pulse = data 1 (227 T) -> data 2 (227 T) -> data 0 (~3.1 ms gap);
  bit 0 = one pulse, bit 1 = two pulses back-to-back, MSB first
  (CASOUT at 0x0264); leader = 255 x 0x00 then 0xA5 sync (CWRTON 0x0284);
  CSAVE writes D3 D3 D3 + first filename char + the program image
  TXTTAB..VARTAB (CSAVE at 0x2BF5 -- the famous "D3D3D3" BASIC header).

Read pulse law (CTBIT at ROM 0x0241): poll IN 0xFF bit 7 (flipflop set by
a tape transition), delay ~700 us, OUT constant-level to RESET the
flipflop, delay ~975 us, IN again: second pulse within the window = 1.

Usage:
    python3 -m tests.test_model1_cassette          # everything
    python3 tests/test_model1_cassette.py port     # fast unit tests only
    python3 tests/test_model1_cassette.py l2       # Level II round trip
    python3 tests/test_model1_cassette.py l1       # Level I round trip

The l2/l1 sections run the real ROMs for several seconds of machine
time each (a full CSAVE leader is ROM-driven and cannot be shortened);
the whole suite takes a few minutes in pure Python.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from model1 import Model1, load_rom          # noqa: E402
from model1.cassette import Cassette         # noqa: E402

CPU_HZ = 1_774_080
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


def boot_level2(m):
    """Level II: through MEM SIZE? (ENTER) to READY."""
    m.run_frames(45)
    m.keyboard.press('ENTER')
    m.run_frames(3)
    m.keyboard.release('ENTER')
    m.run_frames(3)
    m.run_frames(60)


def decode_pulses(pulses, pair_max):
    """Pulse-start times -> bits: a pulse followed within pair_max by
    another pulse is a 1 bit (CASOUT writes two CTPULS back to back);
    a lone pulse is a 0 bit.  MSB first per byte."""
    bits = []
    i = 0
    while i < len(pulses):
        if i + 1 < len(pulses) and (pulses[i + 1] - pulses[i]) < pair_max:
            bits.append(1)
            i += 2
        else:
            bits.append(0)
            i += 1
    out = bytearray()
    for j in range(0, len(bits) - 7, 8):
        v = 0
        for b in bits[j:j + 8]:
            v = (v << 1) | b
        out.append(v)
    return bits, out


def type_chars(m, text):
    """Type characters WITHOUT ENTER -- lets a test arm the pulse capture
    before the ROM starts the motor on the final ENTER keystroke."""
    for ch in text:
        key = 'SPACE' if ch == ' ' else ch
        m.keyboard.press(key)
        m.run_frames(3)
        m.keyboard.release(key)
        m.run_frames(2)


def arm_capture(m, command):
    """Type a cassette command, clear the capture, then press ENTER."""
    type_chars(m, command)
    cas = m.bus.cassette
    cas.out_events.clear()
    m.keyboard.press('ENTER')
    m.run_frames(3)
    m.keyboard.release('ENTER')
    return cas


def run_tape(m, seconds):
    """Run until the cassette motor has started and then stopped."""
    cas = m.bus.cassette
    started = False
    for _ in range(60 * seconds):
        m.run_frames(1)
        if cas.motor:
            started = True
        elif started:
            return True
    return False


# ---------------------------------------------------------------------------
def test_port_law():
    """Port 0xFF unit tests: OUT bit decode, IN idle pattern, flipflop
    set/reset semantics -- all against Cassette directly."""
    print("cassette port law:")
    cas = Cassette()
    # IN with no tape and motor off: 0x3F (bits 5-0 are ones, bit 6 = the
    # modesel latch, bit 7 = flipflop).  NOT 0x00/0xFF.  [C per xtrs]
    check("idle IN reads 0x3F", cas.in_ff(0) == 0x3F, hex(cas.in_ff(0)))
    # Motor on (bit 2), data 0:
    cas.out(0x04); cas.stamp(100)
    check("motor bit decoded", cas.motor is True)
    check("writing flag set after motor on", cas.writing is False)
    # Data transition 1 (bits 1-0) while motor on -> recorded:
    cas.out(0x05); cas.stamp(200)
    check("data transition recorded", cas.out_events == [(200, 1)],
          str(cas.out_events))
    check("writing flag now set", cas.writing is True)
    # Modesel latch (bit 3) echoes in bit 6 of IN:
    cas.out(0x08); cas.stamp(300)
    check("modesel latched", cas.modesel == 1)
    check("idle IN reads 0x7F with modesel", cas.in_ff(400) == 0x7F,
          hex(cas.in_ff(400)))
    cas.out(0x00); cas.stamp(500)     # modesel clear, motor off
    check("motor off decoded", cas.motor is False)
    # Flipflop: scripted transition sets bit 7, constant-level OUT resets:
    cas2 = Cassette()
    cas2.out(0x04); cas2.stamp(0)     # motor on
    cas2.in_transitions = [(1000, 1), (5000, 1)]
    check("no transition yet: bit 7 clear", cas2.in_ff(999) & 0x80 == 0)
    check("transition arrived: bit 7 set", cas2.in_ff(1500) & 0x80 == 0x80)
    cas2.out(0x04); cas2.stamp(2000)  # unchanged level = read-loop reset
    check("constant-level OUT resets flipflop",
          cas2.in_ff(2500) & 0x80 == 0)
    check("second transition re-sets it", cas2.in_ff(6000) & 0x80 == 0x80)
    # Motor-on edge resets the read side:
    cas3 = Cassette()
    cas3.out(0x04); cas3.stamp(0)
    cas3.in_transitions = [(500, 1)]
    cas3.in_ff(1000)
    cas3.out(0x00); cas3.stamp(1500)  # motor off
    cas3.out(0x04); cas3.stamp(2000)  # motor on again
    check("motor-on resets flipflop, tape position persists",
          cas3.in_ff(2500) & 0x80 == 0 and cas3.in_pos == 1)
    # Bus-level: IN through the bus uses the same path and unmapped ports
    # still float high.
    m = new_machine("level1")
    m.bus.port_out(0xFF, 0x04)
    m.bus.cassette.stamp(m._t)
    check("bus IN 0xFF idle pattern", m.bus.port_in(0xFF) in (0x3F, 0x7F),
          hex(m.bus.port_in(0xFF)))
    check("unmapped port floats high", m.bus.port_in(0xFE) == 0xFF)


# ---------------------------------------------------------------------------
def test_level2_roundtrip():
    """Level II: type a program, CSAVE it (capturing the port pulses),
    NEW the machine, CLOAD the captured pulses back in, and LIST.
    This exercises CTPULS (write timing) and CTBIT (read timing) in the
    real ROM end to end."""
    print("Level II CSAVE/CLOAD round trip:")
    m = new_machine("level2")
    boot_level2(m)
    m.type_line('10 PRINT 9')
    m.run_frames(20)
    m.type_line('CSAVE "T"')
    m.bus.cassette.out_events.clear()
    m.run_frames(60 * 7)              # the ROM-driven leader takes ~4.5 s
    cas = m.bus.cassette
    ev = cas.out_events
    check("CSAVE produced pulses", len(ev) > 6000, f"{len(ev)} events")
    check("motor off after save", cas.motor is False)

    # Pulse shape: data levels cycle 1, 2, 0 with 227 T between events
    # (CTPULS ld b,$0B delay) -- cycle-exact against the ROM source.
    d0 = [i for i, (t, d) in enumerate(ev) if d == 0]
    half = ev[d0[0]][0] - ev[d0[0] - 1][0]
    check("half-pulse spacing 227 T (CTPULS ld b,$0B)", half == 227,
          str(half))

    pulses = [t for (t, d) in ev if d == 1]
    # 1-bit pair gap (data0 -> second pulse) measured ~1325 T; the zero-bit
    # boundary gap is ~3116/3246 T.  pair_max between them:
    bits, by = decode_pulses(pulses, pair_max=2200)
    check("leader is 255 zero bytes", all(b == 0 for b in by[:255]) and
          len(by) > 259, f"{len(by)} bytes decoded")
    check("sync byte 0xA5 after leader", by[255] == 0xA5, hex(by[255]))
    check("BASIC header D3 D3 D3", by[256:259] == b"\xd3\xd3\xd3",
          " ".join(hex(b) for b in by[256:259]))
    check("filename char 'T'", by[259] == ord('T'), hex(by[259]))

    # The program image on tape must be byte-identical to RAM
    # (next-line ptr 0x42F1, line 0x000A, PRINT token 0xB2, " 9", 0x00).
    prog = bytes(by[260:])
    check("program image starts with next-line pointer",
          prog[:4] == b"\xf1\x42\x0a\x00",
          " ".join(hex(b) for b in prog[:4]))
    ram = bytes(m.bus.ram)
    idx = ram.find(prog[:8])
    check("tape program image found in RAM verbatim", idx >= 0,
          "offset " + hex(idx) if idx >= 0 else "not found")
    check("PRINT token + ' 9' on tape", b"\xb2 9" in prog, str(prog[:16]))

    # ---- CLOAD it back --------------------------------------------------
    m.type_line('NEW')                 # wipe the program first
    m.run_frames(20)
    check("NEW wiped the program", m.video.screen_text().endswith("READY\n>_"),
          repr(m.video.screen_text()[-30:]))

    # Type CLOAD, wait for the motor, then inject the captured pulses as
    # tape input transitions (one zero-crossing per CTPULS).
    for ch in "CLOAD":
        m.keyboard.press(ch)
        m.run_frames(3)
        m.keyboard.release(ch)
        m.run_frames(2)
    m.keyboard.press('ENTER')
    m.run_frames(3)
    m.keyboard.release('ENTER')
    injected = False
    for _ in range(60 * 15):
        m.run_frames(1)
        if cas.motor and not injected:
            t0 = m._t
            cas.in_transitions = [(t0 + 50000 + (p - pulses[0]), 1)
                                  for p in pulses]
            injected = True
    check("CLOAD turned the motor on", injected)
    m.run_frames(60 * 10)
    check("back at READY after CLOAD",
          m.video.screen_text().endswith("READY\n>_"),
          repr(m.video.screen_text()[-40:]))

    # The proof: LIST shows the reloaded program.
    m.type_line('LIST')
    m.run_frames(30)
    text = m.video.screen_text()
    check("LIST shows '10 PRINT 9' after CLOAD", "10 PRINT 9" in text,
          repr(text[-80:]))


# ---------------------------------------------------------------------------
def test_level1_roundtrip():
    """Level I (250 baud): full CSAVE → decode → CLOAD → LIST round trip.

    The 1977 ROM's CSAVE (0F3BH/0F4BH/0FA9H/0FC5H, per the trs-80.com Level I
    disassembly) writes a 128-byte zero leader, A5 sync, BIG-ENDIAN start and
    end addresses, the program bytes from 0x4200..end, then a checksum whose
    sum with the data is zero.  Each bit has a clock pulse; a 1 bit adds a
    second pulse 3412 T later, while a 0 bit adds a 256-iteration delay and
    so leaves a ~6331 T gap before the next bit's clock.  [C]
    """
    print("Level I CSAVE/CLOAD round trip:")
    m = new_machine("level1")
    m.run_frames(40)
    m.type_line('10 PRINT 9')
    m.run_frames(20)
    ram = bytes(m.bus.ram)

    cas = arm_capture(m, 'CSAVE')
    check("Level I CSAVE finished", run_tape(m, 15))
    ev = cas.out_events
    check("Level I CSAVE produced pulses", len(ev) > 3000, f"{len(ev)} events")
    check("motor off after save", cas.motor is False)
    # Half-pulse spacing (Level I delay loop is one count shorter):
    d0 = [i for i, (t, d) in enumerate(ev) if d == 0]
    half = ev[d0[0]][0] - ev[d0[0] - 1][0]
    check("half-pulse spacing ~222 T", abs(half - 222) <= 2, str(half))
    # Zero-bit gap ~6331 T = 3.57 ms -> bit cell ~3.8 ms = 250 baud:
    gap = ev[d0[0] + 1][0] - ev[d0[0]][0]
    check("zero-bit gap ~6331 T (250-baud cell)", abs(gap - 6331) <= 150,
          str(gap))

    # The short clock→data gap is ~3412 T; the long zero-bit gap is ~6775 T
    # between data-1 pulses.  pair_max sits between them.
    pulses = [t for (t, d) in ev if d == 1]
    bits, by = decode_pulses(pulses, pair_max=5000)
    check("128-byte zero leader", len(by) >= 133 and
          by[:128] == bytes(128), f"{len(by)} bytes decoded")
    check("A5 sync byte after leader", by[128] == 0xA5, hex(by[128]))
    check("start address 0x4200 (big-endian)", by[129:131] == b"\x42\x00",
          by[129:131].hex(' '))
    end = (by[131] << 8) | by[132]
    check("end address points past the program", end == 0x420B, hex(end))
    prog = bytes(by[133:133 + (end - 0x4200)])
    check("tape program image matches RAM verbatim",
          prog == ram[0x4200 - 0x4000:end - 0x4000], prog.hex(' '))
    check("checksum sums to zero with the data",
          len(by) > 133 + len(prog) and
          (sum(prog) + by[133 + len(prog)]) & 0xFF == 0,
          hex(by[133 + len(prog)]) if len(by) > 133 + len(prog) else "absent")

    # ---- CLOAD it back --------------------------------------------------
    m.type_line('NEW')
    m.run_frames(20)
    check("NEW wiped the program", m.video.screen_text().endswith("READY\n>_"),
          repr(m.video.screen_text()[-30:]))

    arm_capture(m, 'CLOAD')
    injected = False
    for _ in range(60 * 15):
        m.run_frames(1)
        if cas.motor and not injected:
            t0 = m._t
            cas.in_transitions = [(t0 + 50000 + (p - pulses[0]), 1)
                                  for p in pulses]
            injected = True
    check("CLOAD turned the motor on", injected)
    m.run_frames(60 * 12)
    check("back at READY after CLOAD",
          m.video.screen_text().endswith("READY\n>_"),
          repr(m.video.screen_text()[-40:]))

    m.type_line('LIST')
    m.run_frames(30)
    check("LIST shows '10 PRINT 9' after CLOAD",
          "10  PRINT 9" in m.video.screen_text(),
          repr(m.video.screen_text()[-80:]))


# ---------------------------------------------------------------------------
def main(argv=None):
    valid = {"all", "port", "l1", "l2"}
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
    if which in ("all", "port"):
        test_port_law()
    if which in ("all", "l2"):
        test_level2_roundtrip()
    if which in ("all", "l1"):
        test_level1_roundtrip()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL CASSETTE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
