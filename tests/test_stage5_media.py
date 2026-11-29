#!/usr/bin/env python3
"""Stage 5 acceptance: CAS/WAV cassette containers for both machines.

The container layer is exercised twice:

1. pure host-side round trips (CAS -> edges -> WAV -> edges -> CAS) for the
   four dialects we support (Level I 250, Level II/Model III 500, Model III
   1500 baud), including real ``.cas``/``.wav`` files via :mod:`tempfile`;
2. ROM-driven end-to-end captures: CSAVE writes a tape, the pulse timeline
   is exported to WAV, decoded back, and injected into CLOAD.  ``LIST`` is
   the final oracle, exactly as in the earlier cassette suites.

No proprietary tape image is used -- fixtures are synthetic BASIC programs
or captured from this emulator's own ROM-driven CSAVE.

Usage:
    python3 -m tests.test_stage5_media          # everything
    python3 tests/test_stage5_media.py unit     # container unit tests only
    python3 tests/test_stage5_media.py m1       # Model I Level II WAV CLOAD
    python3 tests/test_stage5_media.py m3       # Model III fast/slow WAV CLOAD
    python3 tests/test_stage5_media.py l1       # Level I WAV CLOAD
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machine import Model3, load_rom as load3              # noqa: E402
from media import (                                           # noqa: E402
    MODEL1_CPU_HZ, MODEL3_CPU_HZ, CassetteFormat, cas_to_edges,
    edges_to_cas, edges_to_wav, load_cas, load_wav, out_events_to_edges,
    save_cas, save_wav, wav_to_edges, wav_to_transitions,
)
from tests.test_model1_cassette import (                       # noqa: E402
    arm_capture, boot_level2, new_machine as new_model1, run_tape,
)
from tests.test_stage1_boot import boot_to_ready               # noqa: E402
from tests.test_stage2_cassette import frames                  # noqa: E402

FAILURES = []
PROGRAM = b"\xf1\x42\x0a\x00\xb2 9\x00"   # 10 PRINT 9, TXTTAB..VARTAB


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


# ---------------------------------------------------------------------------
def test_container_roundtrip():
    """Synthetic CAS/WAV files: byte-for-byte round trip in all dialects."""
    print("CAS/WAV container round trips:")
    cases = [
        ("level1", CassetteFormat.level1(PROGRAM, 0x4200), 250, MODEL1_CPU_HZ),
        ("level2", CassetteFormat.level2("T", PROGRAM), 500, MODEL1_CPU_HZ),
        ("m3-slow", CassetteFormat.model3("T", PROGRAM), 500, MODEL3_CPU_HZ),
        ("m3-fast", CassetteFormat.model3("T", PROGRAM, fast=True), 1500,
         MODEL3_CPU_HZ),
    ]
    for name, cas, rate, cpu_hz in cases:
        edges = cas_to_edges(cas, bit_rate=rate)
        wav = edges_to_wav(edges, cpu_hz=cpu_hz)
        decoded = wav_to_edges(wav, cpu_hz=cpu_hz, bit_rate=rate)
        back = edges_to_cas(decoded.edges, bit_rate=rate)
        check(f"{name}: WAV preserves every edge", len(decoded.edges) == len(edges),
              f"{len(decoded.edges)}/{len(edges)}")
        check(f"{name}: CAS bytes survive WAV round trip", back.data == cas.data,
              f"{len(back.data)} bytes")

    with tempfile.TemporaryDirectory() as tmp:
        cas_path = os.path.join(tmp, "program.cas")
        wav_path = os.path.join(tmp, "program.wav")
        cas = cases[1][1]
        save_cas(cas, cas_path)
        loaded = load_cas(cas_path)
        check("load_cas identifies Level II", loaded.format == "level2",
              loaded.format)
        check("load_cas preserves bytes", loaded.data == cas.data)
        wav = edges_to_wav(cas_to_edges(cas, bit_rate=500), cpu_hz=MODEL1_CPU_HZ)
        save_wav(wav, wav_path)
        restored = load_wav(wav_path, bit_rate=500)
        check("load_wav recovers CAS bytes",
              restored.cas.data == cas.data, f"{len(restored.cas.data)} bytes")
        check("WAV header is mono 8-bit PCM",
              wav[22:24] == b"\x01\x00" and wav[34:36] == b"\x08\x00",
              wav[20:36].hex())


# ---------------------------------------------------------------------------
def _capture_model1(m, command):
    m.type_line("10 PRINT 9")
    m.run_frames(20)
    m.type_line(command)
    cas = m.bus.cassette
    cas.out_events.clear()
    run_tape(m, 15)
    return cas


def _cload_model1(m, transitions, seconds=15):
    m.type_line("NEW")
    m.run_frames(20)
    cas = m.bus.cassette
    for ch in "CLOAD":
        m.keyboard.press(ch)
        m.run_frames(3)
        m.keyboard.release(ch)
        m.run_frames(2)
    m.keyboard.press("ENTER")
    m.run_frames(3)
    m.keyboard.release("ENTER")
    injected = False
    for _ in range(60 * seconds):
        m.run_frames(1)
        if cas.motor and not injected:
            cas.in_transitions = transitions(m._t + 50000)
            injected = True
    check("CLOAD motor started", injected)
    m.run_frames(60 * (seconds - 3))
    m.type_line("LIST")
    m.run_frames(30)
    return m.video.screen_text()


def test_model1_wav_roundtrip():
    """Level II: CSAVE pulses -> WAV -> decoded transitions -> CLOAD."""
    print("Model I Level II WAV capture/CLOAD round trip:")
    m = new_model1("level2")
    boot_level2(m)
    cas = _capture_model1(m, 'CSAVE "T"')
    edges = out_events_to_edges(cas.out_events)
    check("captured slow pulse starts", len(edges) > 2000, f"{len(edges)} edges")
    wav = edges_to_wav(edges, cpu_hz=MODEL1_CPU_HZ)
    decoded = wav_to_edges(wav, cpu_hz=MODEL1_CPU_HZ, bit_rate=500)
    check("WAV round trip preserves tape edges",
          len(decoded.edges) == len(edges), f"{len(decoded.edges)}")
    raw = edges_to_cas(decoded.edges, bit_rate=500).data
    check("recovered CAS header D3 D3 D3 'T'",
          raw[255:260] == b"\xa5\xd3\xd3\xd3T", raw[255:260].hex(" "))
    text = _cload_model1(m, lambda t0: wav_to_transitions(
        decoded, model=1, bit_rate=500, t0=t0))
    check("LIST shows reloaded program", "10 PRINT 9" in text,
          repr(text[-80:]))


def test_level1_wav_roundtrip():
    """Level I (250 baud): same path with the 128-byte zero leader."""
    print("Model I Level I WAV capture/CLOAD round trip:")
    m = new_model1("level1")
    m.run_frames(40)
    m.type_line("10 PRINT 9")
    m.run_frames(20)
    cas = arm_capture(m, "CSAVE")       # no quote, so arm before ENTER
    check("Level I CSAVE finished", run_tape(m, 15))
    edges = out_events_to_edges(cas.out_events)
    check("captured Level I pulse starts", len(edges) > 1100, f"{len(edges)}")
    wav = edges_to_wav(edges, cpu_hz=MODEL1_CPU_HZ)
    decoded = wav_to_edges(wav, cpu_hz=MODEL1_CPU_HZ, bit_rate=250)
    check("Level I WAV round trip preserves edges",
          len(decoded.edges) == len(edges), f"{len(decoded.edges)}")
    raw = edges_to_cas(decoded.edges, bit_rate=250).data
    check("recovered Level I sync/addresses",
          raw[128:133] == b"\xa5\x42\x00\x42\x0b", raw[128:133].hex(" "))
    text = _cload_model1(m, lambda t0: wav_to_transitions(
        decoded, model=1, bit_rate=250, t0=t0), seconds=18)
    check("LIST shows reloaded Level I program", "10  PRINT 9" in text,
          repr(text[-80:]))


def _boot_model3(slow=False):
    if not slow:
        return boot_to_ready()[0]
    m = Model3(load3("roms/model3.rom.b64"))
    n = 0
    while "Cass?" not in m.video.screen_text() and n < 600:
        frames(m, 1)
        n += 1
    m.keyboard.press("L")
    frames(m, 4)
    m.keyboard.release("L")
    frames(m, 4)
    while "Memory Size?" not in m.video.screen_text():
        frames(m, 1)
    m.keyboard.press("ENTER")
    frames(m, 4)
    m.keyboard.release("ENTER")
    frames(m, 4)
    while "READY" not in m.video.screen_text():
        frames(m, 1)
    return m


def _model3_roundtrip(slow=False):
    rate = 500 if slow else 1500
    label = "slow 500" if slow else "fast 1500"
    print(f"Model III {label}-baud WAV capture/CLOAD round trip:")
    m = _boot_model3(slow)
    m.type_line("10 PRINT 9")
    frames(m, 20)
    m.type_line('CSAVE "T"')
    cas = m.bus.cassette
    cas.out_events.clear()
    frames(m, 50 * (10 if slow else 8))
    edges = out_events_to_edges(cas.out_events)
    check(f"{label}: captured edges", len(edges) > (700 if slow else 4000),
          f"{len(edges)}")
    wav = edges_to_wav(edges, cpu_hz=MODEL3_CPU_HZ)
    decoded = wav_to_edges(wav, cpu_hz=MODEL3_CPU_HZ, bit_rate=rate)
    check(f"{label}: WAV preserves edges",
          len(decoded.edges) == len(edges), f"{len(decoded.edges)}")
    raw = edges_to_cas(decoded.edges, bit_rate=rate).data
    if slow:
        check("slow CAS sync D3 D3 D3 'T'",
              raw[83:88] == b"\xa5\xd3\xd3\xd3T", raw[83:88].hex(" "))
    else:
        check("fast CAS pilot/7F marker",
              raw[:256] == b"\x55" * 256 and raw[256] == 0x7F,
              f"{len(raw)} bytes")
    m.type_line("NEW")
    frames(m, 20)
    for ch in "CLOAD":
        m.keyboard.press(ch)
        frames(m, 4)
        m.keyboard.release(ch)
        frames(m, 4)
    m.keyboard.press("ENTER")
    frames(m, 4)
    m.keyboard.release("ENTER")
    injected = False
    for _ in range(50 * 20):
        frames(m, 1)
        if cas.motor and not injected:
            cas.in_transitions = wav_to_transitions(
                decoded, model=3, bit_rate=rate, t0=m._t + 60000)
            injected = True
    check("CLOAD motor started", injected)
    frames(m, 50 * 15)
    m.type_line("LIST")
    frames(m, 30)
    check("LIST shows reloaded program", "10 PRINT 9" in m.video.screen_text(),
          repr(m.video.screen_text()[-80:]))


def test_model3_wav_roundtrip():
    _model3_roundtrip(slow=True)
    _model3_roundtrip(slow=False)


# ---------------------------------------------------------------------------
def main(argv=None):
    valid = {"all", "unit", "m1", "l1", "m3"}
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
        test_container_roundtrip()
    if which in ("all", "m1"):
        test_model1_wav_roundtrip()
    if which in ("all", "l1"):
        test_level1_wav_roundtrip()
    if which in ("all", "m3"):
        test_model3_wav_roundtrip()
    print()
    if FAILURES:
        print(f"{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print("  " + failure)
        return 1
    print("All Stage 5 media checks passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
