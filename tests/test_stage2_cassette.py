#!/usr/bin/env python3
"""Model III cassette port tests: the 1500-baud interrupt-driven tape.

Port law under test [C per xtrs trs_io.c + the Model III Rev C ROM source
(kiwisincebirth/TRS-80-ROMS MDL3LEV2.Z80, byte-identical to our ROM)]:

  OUT 0xEC   mode latch: bit 1 = cassette motor (among other bits)
  OUT 0xFC-0xFF  cassette DATA, bits 1-0
  IN  0xFF   (mode latch & 0x7E) | flipflop<<7 | 1500-state bit 0

Write law (BITOUT 0x3335 / BIT0 0x333E, FAST 1500-baud, the ROM default:
CASDCB at 0x4211 powers up as $03): each bit = one data-2 then data-1
pair, MSB first; 1-bit delays DE=$1217 (2->1 gap ~378 T), 0-bit
DE=$2B2F (~765 T); each payload byte is prefixed by a 0 START bit
(DATAW 0x32BA); the header (SYNCW 0x329B) = 256 x 0x55 pilot + 0x7F
marker, WITHOUT start bits -- the A5 sync is only the SLOW 500-baud
format's marker (SYNCW loads it and jumps to EXITH without writing).

Read law (SEEK 0x3350 + SYNCR 0x32DA + RCASIN/FCASIN 0x3365/0x3369):
the 1500-baud read is INTERRUPT-driven -- SYNCR writes mask 0x01
(cassette rise), the RST 38H dispatch routes the active-low latch bit
to RCASIN whose CASINT reads IN 0xFF bit 0 and unwinds SEEK with the
pulse width in C.  So the scheduler must deliver tape transitions
between instructions (bus.cas_tick from Model3.step).

Also regression-tests the keyboard SHIFT table (empirically recovered
from the ROM 2026-11-27: '"' is SHIFT+2, SHIFT+@ is a backtick).

Usage:
    python3 tests/test_stage2_cassette.py        # everything (slow)
    python3 tests/test_stage2_cassette.py port   # fast unit tests only
    python3 tests/test_stage2_cassette.py rt     # fast 1500-baud round trip
    python3 tests/test_stage2_cassette.py slow   # slow 500-baud round trip

The rt/slow sections boot the real Rev C ROM and run several seconds of
machine time per direction (the pilots are ROM-driven).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machine.model3 import Model3          # noqa: E402
from machine.cassette3 import Cassette3   # noqa: E402
from machine import load_rom              # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def here():
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def new_machine():
    return Model3(load_rom(os.path.join(here(), "roms", "model3.rom.b64")))


def frames(m, n):
    for _ in range(n):
        m.run_frames(1)


def boot_to_ready(m):
    """Cold boot through Cass?/Memory Size? to READY."""
    n = 0
    while "Cass?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
        n += 1
    m.keyboard.press('ENTER')
    frames(m, 4)
    m.keyboard.release('ENTER')
    frames(m, 4)
    n = 0
    while "Memory Size?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
        n += 1
    m.keyboard.press('ENTER')
    frames(m, 4)
    m.keyboard.release('ENTER')
    frames(m, 4)
    n = 0
    while "READY" not in m.video.screen_text() and n < 500:
        frames(m, 1)
        n += 1
    check("boot reaches READY", "READY" in m.video.screen_text(), "")


# ---------------------------------------------------------------------------
def test_port_law():
    """Unit tests against Cassette3 + the bus wiring directly."""
    print("Model III cassette port law:")
    cas = Cassette3()
    cas.motor_set(True)
    check("motor-on resets flipflop", cas.flipflop is False)
    cas.out(0x02); cas.out(0x01); cas.stamp(1000)
    check("data transitions recorded while motor on",
          cas.out_events == [(1000, 2), (1000, 1)] or
          (len(cas.out_events) == 2 and cas.writing),
          str(cas.out_events))
    # scripted transition delivery + rise/fall hits (a FRESH object: a
    # machine that has written data transitions is in WRITE state and
    # does not consume input -- same as the real relay logic)
    cas2 = Cassette3()
    cas2.motor_set(True)
    cas2.in_transitions = [(2000, 1), (3000, 2)]
    cas2.update(2500)
    check("rise delivered: flipflop + 1500 state",
          cas2.flipflop and cas2.lastnonzero == 1 and cas2.pending_rise)
    cas2.pending_rise = cas2.pending_fall = False
    cas2.update(3500)
    check("fall delivered: 1500 state clears",
          cas2.lastnonzero == 2 and cas2.pending_fall)
    check("in_ff bits: flipflop in 7, state==1 in 0",
          cas2.in_ff() == (True, 0))
    # motor off stops delivery
    cas2.pending_rise = cas2.pending_fall = False
    cas2.motor_set(False)
    cas2.in_transitions.append((4000, 1))
    cas2.update(5000)
    check("motor off: no delivery, no hits",
          cas2.in_pos == 2 and not cas2.pending_rise)

    # ---- bus wiring ------------------------------------------------------
    m = new_machine()
    bus = m.bus
    # OUT 0xEC bit 1 drives the motor
    bus.port_out(0xEC, 0x02)
    check("0xEC bit 1 = motor on", bus.cas_motor and bus.cassette.motor)
    # IN 0xFF mirrors the mode latch in bits 1-5: with the motor on,
    # bit 1 (0x02) reads back; nothing else is set.
    v = bus.port_in(0xFF)
    check("IN 0xFF echoes the motor bit in the mode mirror", v == 0x02,
          hex(v))
    bus.port_out(0xEC, 0x00)
    check("motor off: IN 0xFF idle reads 0x00",
          bus.port_in(0xFF) == 0x00, hex(bus.port_in(0xFF)))
    # a scripted rise sets the (masked) latch bit; IN 0xFF acks it
    bus.port_out(0xEC, 0x02)               # motor back on for delivery
    bus.port_out(0xE0, 0x01)               # enable cassette-rise mask
    bus.cassette.writing = False
    bus.cassette.in_transitions = [(m._t + 10, 1)]
    bus.cas_tick(m._t + 20)
    check("rise sets active-low latch bit 0 while masked",
          bus.irq_status & 0x01, hex(bus.irq_status))
    bus.port_in(0xFF)
    check("IN 0xFF acknowledges the latch bit",
          not (bus.irq_status & 0x01), hex(bus.irq_status))
    # with the mask closed the transition never latches
    bus.port_out(0xE0, 0x00)
    bus.cassette.in_transitions.append((m._t + 40, 2))
    bus.cas_tick(m._t + 50)
    check("unmasked transition does not latch",
          not (bus.irq_status & 0x02), hex(bus.irq_status))
    # OUT 0xFC-0xFF all hit the cassette data path (motor still on)
    n_before = len(bus.cassette.out_events)
    bus.port_out(0xFC, 0x01)
    bus.cassette.stamp(m._t)
    check("OUT 0xFC is cassette data",
          len(bus.cassette.out_events) == n_before + 1,
          str(bus.cassette.out_events[-1]))


# ---------------------------------------------------------------------------
def test_roundtrip():
    """The real ROM end to end: program -> CSAVE -> decode the 1500-baud
    stream -> NEW -> CLOAD from the captured pulses -> LIST."""
    print("Model III CSAVE/CLOAD round trip:")
    m = new_machine()
    boot_to_ready(m)
    m.type_line('10 PRINT 9')
    frames(m, 20)
    # The CSAVE line itself regression-tests the recovered SHIFT table:
    # '"' must come out as SHIFT+2 (the old wrong map typed a backtick
    # and the ROM answered ?SN Error).
    m.type_line('CSAVE "T"')
    text = m.video.screen_text()
    check("shift table: CSAVE \"T\" echoed correctly (no ?SN Error)",
          'CSAVE "T"' in text and "?SN" not in text,
          repr(text[-60:]))
    m.bus.cassette.out_events.clear()
    frames(m, 50 * 8)
    cas = m.bus.cassette
    ev = cas.out_events
    check("CSAVE produced pulses", len(ev) > 4000, f"{len(ev)} events")
    check("motor off after save", cas.motor is False)

    # Decode the FAST stream: events alternate (2=fall, 1=rise); each
    # (2,1) pair is one bit, classified by the 2->1 gap.
    pairs = []
    i = 0
    ok_pairs = True
    while i + 1 < len(ev):
        if ev[i][1] == 2 and ev[i + 1][1] == 1:
            pairs.append(ev[i + 1][0] - ev[i][0])
            i += 2
        else:
            ok_pairs = False
            break
    check("stream is (fall, rise) pairs", ok_pairs and len(pairs) > 2000,
          f"{len(pairs)} pairs")
    bits = [1 if g < 600 else 0 for g in pairs]

    def tobytes(bs):
        out = bytearray()
        for j in range(0, len(bs) - 7, 8):
            v = 0
            for b in bs[j:j + 8]:
                v = (v << 1) | b
            out.append(v)
        return out

    # Header: 256 x 0x55 pilot then the 0x7F fast marker, no start bits.
    hb = tobytes(bits[:256 * 8 + 8])
    check("pilot is 256 x 0x55", all(b == 0x55 for b in hb[:256]),
          f"{len(hb)} header bytes")
    check("fast marker byte 0x7F (A5 is slow-format only)",
          hb[256] == 0x7F, hex(hb[256]))

    # Payload: each byte = 0 start bit + 8 data bits (DATAW 0x32BA).
    rest = bits[256 * 8 + 8:]
    payload = bytearray()
    j = 0
    while j + 8 < len(rest) and rest[j] == 0:
        payload.append(tobytes(rest[j + 1:j + 9])[0])
        j += 9
    check("payload = D3 D3 D3 header + filename",
          payload[:4] == b"\xd3\xd3\xd3T",
          " ".join(hex(b) for b in payload[:4]))
    prog = bytes(payload[4:])
    check("tape program image matches RAM verbatim",
          bytes(m.bus.ram).find(prog[:8]) >= 0,
          " ".join(hex(b) for b in prog[:8]))

    # ---- CLOAD it back ---------------------------------------------------
    m.type_line('NEW')
    frames(m, 20)
    check("NEW wiped the program",
          m.video.screen_text().endswith("READY\n>"))
    for ch in "CLOAD":
        m.keyboard.press(ch)
        frames(m, 4)
        m.keyboard.release(ch)
        frames(m, 4)
    m.keyboard.press('ENTER')
    frames(m, 4)
    m.keyboard.release('ENTER')
    injected = False
    save = [(t, lvl) for (t, lvl) in ev]
    for _ in range(50 * 20):
        frames(m, 1)
        if cas.motor and not injected:
            t0 = m._t
            cas.in_transitions = [(t0 + 60000 + (t - save[0][0]), lvl)
                                  for (t, lvl) in save]
            injected = True
    check("CLOAD turned the motor on", injected)
    frames(m, 50 * 15)
    check("back at READY after CLOAD",
          m.video.screen_text().endswith("READY\n>"),
          repr(m.video.screen_text()[-40:]))
    m.type_line('LIST')
    frames(m, 30)
    text = m.video.screen_text()
    check("LIST shows '10 PRINT 9' after CLOAD", "10 PRINT 9" in text,
          repr(text[-80:]))


# ---------------------------------------------------------------------------
def test_slow_roundtrip():
    """The SLOW 500-baud format: answer 'L' at the boot Cass? prompt
    (CPRMPT 0x37B5: ENTER or 'H' = 1500, 'L' = 500 -- the baud flag
    CASDCB is set there, not by a BASIC statement).  The slow law is the
    Model I's: one CTPULS (0x31A5) = data 1 -> 2 -> 0 (half-pulses
    ~190 T, the ld b,$0D delay), bit 0 = one pulse, bit 1 = two
    back-to-back (pair gap ~1632 T), zero-bit gap ~3669 T; leader =
    83 x 0x00 then a REAL 0xA5 sync byte (WSYNC 0x325E -- unlike the
    fast format), payload = D3 D3 D3 + filename + program image, 8 bits
    per byte with NO start bit."""
    print("Model III SLOW 500-baud CSAVE/CLOAD round trip:")
    m = new_machine()
    # boot, answering 'L' at Cass?
    n = 0
    while "Cass?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
        n += 1
    m.keyboard.press('L')
    frames(m, 4)
    m.keyboard.release('L')
    frames(m, 4)
    check("Cass? L selects 500 baud",
          "Memory Size?" in m.video.screen_text(), repr(m.video.screen_text()[:40]))
    n = 0
    while "Memory Size?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
    m.keyboard.press('ENTER')
    frames(m, 4)
    m.keyboard.release('ENTER')
    frames(m, 4)
    n = 0
    while "READY" not in m.video.screen_text() and n < 500:
        frames(m, 1)
    check("READY after L boot", "READY" in m.video.screen_text())
    m.type_line('10 PRINT 9')
    frames(m, 20)
    m.type_line('CSAVE "T"')
    m.bus.cassette.out_events.clear()
    frames(m, 50 * 10)
    cas = m.bus.cassette
    ev = cas.out_events
    check("slow CSAVE produced pulses", len(ev) > 2000, f"{len(ev)} events")
    check("motor off after save", cas.motor is False)
    # pulse shape: (1, 2, 0) triplets, half-pulse ~190 T (ld b,$0D)
    d0 = [i for i, (t, d) in enumerate(ev) if d == 0]
    check("slow stream is (1,2,0) pulses",
          ev[0][1] == 1 and ev[1][1] == 2 and ev[2][1] == 0,
          str(ev[:3]))
    half = ev[1][0] - ev[0][0]
    check("half-pulse spacing ~189-203 T (CTPULS ld b,$0D)",
          185 <= half <= 207, str(half))

    # decode: pulse = data-1 events; 1-bit = two pulses < 2500 T apart
    pulses = [t for (t, d) in ev if d == 1]
    bits = []
    i = 0
    while i < len(pulses):
        if i + 1 < len(pulses) and (pulses[i + 1] - pulses[i]) < 2500:
            bits.append(1)
            i += 2
        else:
            bits.append(0)
            i += 1
    by = bytearray()
    for j in range(0, len(bits) - 7, 8):
        v = 0
        for b in bits[j:j + 8]:
            v = (v << 1) | b
        by.append(v)
    check("slow leader is 83 x 0x00", all(b == 0 for b in by[:83]),
          f"{len(by)} bytes decoded")
    check("0xA5 sync byte after the leader (real in the slow format)",
          by[83] == 0xA5, hex(by[83]))
    check("payload D3 D3 D3 + filename",
          by[84:88] == b"\xd3\xd3\xd3T",
          " ".join(hex(b) for b in by[84:88]))
    prog = bytes(by[88:])
    check("tape program image matches RAM verbatim",
          bytes(m.bus.ram).find(prog[:8]) >= 0,
          " ".join(hex(b) for b in prog[:8]))

    # ---- CLOAD it back (slow, polled CTBIT 0x3220) ------------------------
    m.type_line('NEW')
    frames(m, 20)
    for ch in "CLOAD":
        m.keyboard.press(ch)
        frames(m, 4)
        m.keyboard.release(ch)
        frames(m, 4)
    m.keyboard.press('ENTER')
    frames(m, 4)
    m.keyboard.release('ENTER')
    injected = False
    for _ in range(50 * 20):
        frames(m, 1)
        if cas.motor and not injected:
            t0 = m._t
            cas.in_transitions = [(t0 + 60000 + (p - pulses[0]), 1)
                                  for p in pulses]
            injected = True
    check("slow CLOAD turned the motor on", injected)
    frames(m, 50 * 12)
    m.type_line('LIST')
    frames(m, 30)
    text = m.video.screen_text()
    check("LIST shows '10 PRINT 9' after slow CLOAD", "10 PRINT 9" in text,
          repr(text[-80:]))


# ---------------------------------------------------------------------------
def main(argv=None):
    valid = {"all", "port", "rt", "slow"}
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
    if which in ("all", "rt"):
        test_roundtrip()
    if which in ("all", "slow"):
        test_slow_roundtrip()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for f in FAILURES:
            print("  -", f)
        return 1
    print("ALL MODEL III CASSETTE TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
