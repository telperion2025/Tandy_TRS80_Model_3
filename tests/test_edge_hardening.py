#!/usr/bin/env python3
"""Edge-case regressions for the strict save-state and harness fixes.

Uses the repository's script-style ``check()`` convention so the canonical
gate runs it without pytest.  The individual ``test_*`` functions remain
collectable by pytest.

Usage:
    PYTHONDONTWRITEBYTECODE=1 python3 -m tests.test_edge_hardening
"""
from __future__ import annotations

import contextlib
import copy
import io
import os
import stat
import sys
import tempfile
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

import state as state_module                                        # noqa: E402
from model1 import Model1, load_rom as load_model1_rom               # noqa: E402
from machine.model3 import Model3, load_rom as load_model3_rom       # noqa: E402
from machine.model4 import Model4, load_rom as load_model4_rom       # noqa: E402
from model2.ctc import Z80CTC                                      # noqa: E402
from model2.machine import Model2                                    # noqa: E402
from state import (MAX_FILE_BYTES, MAGIC, STATE_VERSION, capture,     # noqa: E402
                   decode_document, encode_document, load_file,
                   restore, save_file)
from tools import compare_trs80gp_trace as compare                  # noqa: E402
from tools import zex_runner as zex                                 # noqa: E402
from z80 import Bus, Z80                                            # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


def rejects(name, fn, needle):
    try:
        fn()
    except ValueError as exc:
        return check(name, needle in str(exc), str(exc))
    except Exception as exc:
        return check(name, False, f"wrong exception {type(exc).__name__}: {exc}")
    return check(name, False, "no exception raised")


M2_ROM = bytes((i * 7 + 3) & 0xFF for i in range(2048))
M4_ROM = load_model4_rom(os.path.join(ROOT, "roms", "model4.rom.b64"))
M1_ROM = load_model1_rom(os.path.join(ROOT, "roms", "model1_level2.rom.b64"))


def _fingerprint(machine):
    bus = machine.bus
    return (machine.cpu.pc, machine.cpu.sp, machine.cpu.a, machine._t,
            bytes(bus.ram[:32]), dict(getattr(bus, "ports", {})),
            dict(getattr(bus, "crtc_regs", {})),
            getattr(bus, "bank", None), getattr(bus, "video_on", None),
            getattr(bus, "ctc", None) and bus.ctc.vector_base,
            getattr(bus, "clock", None) and bus.clock._now)


def test_codec_document_edges():
    print("save-state document edges:")
    rejects("v2 magic rejected",
            lambda: decode_document(b"TRS80STATE2\n{}"), "not a TRS-80")
    rejects("v3 magic rejected after schema change",
            lambda: decode_document(b"TRS80STATE3\n{}"), "not a TRS-80")
    rejects("duplicate JSON member rejected",
            lambda: decode_document(
                MAGIC + ('{"version":%d,"version":%d}' %
                         (STATE_VERSION, STATE_VERSION)).encode()),
            "duplicate key")
    rejects("oversized file rejected",
            lambda: decode_document(MAGIC + b"x" * MAX_FILE_BYTES),
            "too large")
    rejects("non-finite float rejected",
            lambda: encode_document({"x": float("inf")}), "non-finite")
    rejects("oversized integer rejected",
            lambda: encode_document({"x": 1 << 2000}), "oversized")


def test_vram_page_length_is_validated():
    print("VRAM page length:")
    machine = Model4(M4_ROM, ram_size=0x20000)
    snapshot = capture(machine)
    bad = copy.deepcopy(snapshot)
    bad["vram_pages"][0] = b"xy"
    before = _fingerprint(machine)
    rejects("short VRAM page rejected atomically",
            lambda: restore(machine, bad), "VRAM page 0 size")
    check("VRAM page length unchanged",
          _fingerprint(machine) == before and len(machine.bus.vram_pages[0]) == 0x400)


def test_optional_hardware_blocks_are_symmetric():
    print("optional hardware block symmetry:")
    machine = Model4(M4_ROM, ram_size=0x20000)
    snapshot = capture(machine)
    bad = copy.deepcopy(snapshot)
    del bad["crtc_regs"]
    before = _fingerprint(machine)
    rejects("missing CRTC block rejected atomically",
            lambda: restore(machine, bad), "optional hardware blocks")
    check("CRTC state unchanged", _fingerprint(machine) == before)

    machine = Model1(M1_ROM, ei=True)
    snapshot = capture(machine)
    bad = copy.deepcopy(snapshot)
    del bad["ei_clock"]
    rejects("missing EI clock block rejected atomically",
            lambda: restore(machine, bad), "optional hardware blocks")

    machine = Model2(M2_ROM)
    snapshot = capture(machine)
    bad = copy.deepcopy(snapshot)
    bad["memory"] = b"\x00"
    rejects("unexpected memory block rejected atomically",
            lambda: restore(machine, bad), "optional hardware blocks")


def test_cassette_configuration_is_symmetric():
    print("cassette configuration symmetry:")
    machine = Model3(load_model3_rom(os.path.join(ROOT, "roms", "model3.rom.b64")))
    snapshot = capture(machine)
    bad = copy.deepcopy(snapshot)
    bad["cassette"] = None
    before = _fingerprint(machine)
    rejects("null cassette on cassette-equipped machine rejected",
            lambda: restore(machine, bad), "cassette configuration")
    check("cassette rejection is atomic", _fingerprint(machine) == before)

    diskless = Model2(M2_ROM)
    snapshot = capture(diskless)
    bad = copy.deepcopy(snapshot)
    bad["cassette"] = {"motor": True}
    rejects("cassette block on diskless machine rejected",
            lambda: restore(diskless, bad), "cassette configuration")


def test_printer_output_hardware_symmetry():
    print("printer capture symmetry:")
    machine = Model2(M2_ROM)
    snapshot = capture(machine)
    check("printerless Model II captures no output",
          snapshot["printer_output"] == [], repr(snapshot["printer_output"]))
    bad = copy.deepcopy(snapshot)
    bad["printer_output"] = [0x41, 0x0A]
    rejects("printer output on printerless machine rejected",
            lambda: restore(machine, bad), "printer output does not match")


def test_model2_full_port_key_round_trip():
    print("Model II 16-bit port keys:")
    source = Model2(M2_ROM, fdc=True)
    source.bus.ports[0x4EEF] = 0x5A
    target = Model2(M2_ROM, fdc=True)
    restore(target, capture(source))
    check("full port word survives restore",
          target.bus.ports.get(0x4EEF) == 0x5A,
          repr(target.bus.ports.get(0x4EEF)))


def test_architectural_scalar_ranges():
    print("architectural scalar ranges:")
    machine = Model2(M2_ROM, fdc=True)
    base = capture(machine)

    cases = (
        ("16-bit PC bound", "cpu", "pc", 1 << 20, "outside 0..65535"),
        ("byte latch bound", "bus", "keyboard_code", 0x100, "outside 0..255"),
        ("port value bound", "bus_ports", 0x70, 0x100, "outside 0..255"),
        ("CRTC value bound", "crtc_regs", 1, 0x100, "outside 0..255"),
        ("IM bound", "cpu", "im", 3, "outside 0..2"),
        ("IM2 vector byte bound", "bus", "interrupt_vector", 0x100,
         "outside 0..255"),
        ("instruction timing delta bound", "cpu", "_last_ts_extra", 8,
         "outside 0..7"),
    )
    for label, section, key, value, needle in cases:
        bad = copy.deepcopy(base)
        bad[section][key] = value
        before = _fingerprint(machine)
        rejects(label + " rejected",
                lambda s=bad: restore(machine, s), needle)
        check(label + " is atomic", _fingerprint(machine) == before)

    bad = copy.deepcopy(base)
    bad["bus_ports"][0x10000] = 0x12
    before = _fingerprint(machine)
    rejects("16-bit port map key bound rejected",
            lambda: restore(machine, bad), "port map key")
    check("port map key rejection is atomic",
          _fingerprint(machine) == before
          and machine.bus.ports == dict(base["bus_ports"]))

    bad = copy.deepcopy(base)
    bad["version"] = float(STATE_VERSION)
    rejects("float version rejected",
            lambda: restore(machine, bad), "unsupported save-state version")

    bad = copy.deepcopy(base)
    bad["ctc"]["vector_base"] = 1
    rejects("unaligned CTC vector rejected atomically",
            lambda: restore(machine, bad), "aligned byte")
    check("CTC vector unchanged", machine.bus.ctc.vector_base == 0)


def test_ctc_validator_is_directly_strict():
    print("CTC direct validation:")
    ctc = Z80CTC()
    good = ctc.snapshot()
    Z80CTC.validate_snapshot(good)
    check("valid CTC snapshot accepted", True)
    bad = copy.deepcopy(good)
    bad["vector_base"] = 0x29
    rejects("direct restore validates unaligned vector",
            lambda: ctc.restore(bad), "aligned byte")
    check("direct restore left vector unchanged", ctc.vector_base == 0)


def test_ei_clock_timestamp_survives_resume():
    print("EI clock timestamp:")
    source = Model1(M1_ROM, ei=True)
    source.bus.clock._now = datetime(2020, 2, 3, 4, 5, 6)
    source.bus.clock._encode()
    snapshot = capture(source)
    target = Model1(M1_ROM, ei=True)
    target.bus.clock._now = datetime(1999, 1, 1, 0, 0, 0)
    restore(target, snapshot)
    check("timestamp restored", target.bus.clock._now == source.bus.clock._now,
          str(target.bus.clock._now))
    source.bus.clock.advance(10)
    target.bus.clock.advance(10)
    check("registers stay aligned after advance",
          target.bus.clock.registers == source.bus.clock.registers,
          repr(target.bus.clock.registers))

    bad = copy.deepcopy(snapshot)
    del bad["ei_clock"]["_now"]
    rejects("missing EI timestamp rejected",
            lambda: restore(Model1(M1_ROM, ei=True), bad),
            "timestamp is missing")

    bad = copy.deepcopy(snapshot)
    bad["ei_clock"]["_now"] = "not-a-date"
    rejects("invalid EI timestamp rejected",
            lambda: restore(Model1(M1_ROM, ei=True), bad), "timestamp is invalid")


def test_load_file_bounds():
    print("save-state file loading:")
    machine = Model2(M2_ROM)
    missing = os.path.join(ROOT, "roms", "does-not-exist.state")
    rejects("missing file raises ValueError",
            lambda: load_file(machine, missing), "cannot read save state")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "huge.state")
        with open(path, "wb") as fh:
            fh.truncate(MAX_FILE_BYTES + 1)
        rejects("oversized file rejected before restore",
                lambda: load_file(machine, path), "too large")


def test_save_file_replaces_atomically():
    print("save-state file atomicity:")
    machine = Model2(M2_ROM)
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "state.bin")
        original = b"previous valid snapshot"
        with open(path, "wb") as fh:
            fh.write(original)
        os.chmod(path, 0o644)

        real_replace = state_module.os.replace

        def fail_replace(src, dst):
            raise OSError("simulated rename failure")

        state_module.os.replace = fail_replace
        try:
            try:
                save_file(machine, path)
            except OSError as exc:
                check("rename failure propagates",
                      "simulated rename failure" in str(exc), str(exc))
            else:
                check("rename failure propagates", False, "no exception")
        finally:
            state_module.os.replace = real_replace

        with open(path, "rb") as fh:
            check("previous snapshot survives failed rename",
                  fh.read() == original)
        check("temporary file cleaned up",
              not any(name.startswith(".trs80state-")
                      for name in os.listdir(tmp)))

        save_file(machine, path)
        with open(path, "rb") as fh:
            check("successful save replaces destination",
                  fh.read().startswith(MAGIC))
        check("existing file mode preserved",
              stat.S_IMODE(os.stat(path).st_mode) == 0o644,
              oct(stat.S_IMODE(os.stat(path).st_mode)))

        linked = os.path.join(tmp, "linked.state")
        link = os.path.join(tmp, "link.state")
        with open(linked, "wb") as fh:
            fh.write(b"stale")
        os.symlink(linked, link)
        save_file(machine, link)
        check("symlink itself preserved", os.path.islink(link))
        with open(linked, "rb") as fh:
            check("save through symlink updates its target",
                  fh.read().startswith(MAGIC))


def test_zex_checkpoint_scalar_and_evidence_edges():
    print("ZEX checkpoint scalar/evidence edges:")
    cpu, bus = Z80(), zex.CpmBus()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "zex.cp")

        def tamper(mutate):
            zex._save_checkpoint(path, cpu, bus, 5, ["ERROR prior"])
            with open(path, "rb") as fh:
                doc = decode_document(fh.read())
            mutate(doc)
            with open(path, "wb") as fh:
                fh.write(encode_document(doc))
            return lambda: zex._load_checkpoint(path, Z80(), zex.CpmBus())

        rejects("float checkpoint version rejected",
                tamper(lambda d: d.__setitem__("version", 2.0)),
                "unsupported ZEX checkpoint version")
        rejects("non-string checkpoint kind rejected",
                tamper(lambda d: d.__setitem__("kind", 2)),
                "not a ZEX runner checkpoint")
        rejects("string failure list rejected",
                tamper(lambda d: d.__setitem__("failures", "ERROR x")),
                "failure evidence is invalid")
        rejects("non-marker failure line rejected",
                tamper(lambda d: d.__setitem__("failures", ["harmless"])),
                "failure evidence is invalid")
        rejects("overlong failure line rejected",
                tamper(lambda d: d.__setitem__(
                    "failures", ["ERROR " + "x" * 5000])),
                "failure evidence is invalid")
        rejects("save rejects overlong console evidence",
                lambda: zex._save_checkpoint(
                    path, cpu, bus, 5, ["ERROR " + "x" * 5000]),
                "failure evidence is invalid")


def test_trace_empty_file_and_selector_strictness():
    print("trace comparator and selector strictness:")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "empty.trace")
        open(path, "w").close()
        rejects("empty reference rejected by loader",
                lambda: compare.load_reference(path), "no usable trace lines")

    from tests import test_model1_polish as suite

    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        rc = suite.main(["bogus"])
    check("unknown selector rejected", rc == 1, rc)
    check("unknown selector explains valid choices",
          "unknown selector" in stderr.getvalue()
          and "timing" in stderr.getvalue(), stderr.getvalue().strip())

    stderr = io.StringIO()
    with contextlib.redirect_stderr(stderr):
        rc = suite.main(["bogus", "all"])
    check("extra selectors rejected", rc == 1, rc)
    check("extra selector uses arity message",
          "expected at most one selector" in stderr.getvalue(),
          stderr.getvalue().strip())


class _VectorBus(Bus):
    def __init__(self, vector):
        super().__init__()
        self.im0_vector = vector


class _AlternatingBus(Bus):
    def __init__(self):
        super().__init__()
        self.n = 0

    def im0_vector(self):
        self.n += 1
        return None if self.n == 1 else (0x1CF if self.n == 2 else 0xCF)


class _WaitBus(Bus):
    def video_wait_states(self, addr, is_write, sample_t):
        return 1


def _accept(cpu):
    cpu.sp = 0x9000
    cpu.pc = 0x8000
    cpu.iff1 = True
    cpu.int_line = True
    cpu.bus.write(0x8000, 0x00)
    return cpu.step()


def test_im0_edge_vectors():
    print("IM0 edge vectors:")
    cpu = Z80(_AlternatingBus())
    cpu.im = 0
    _accept(cpu)
    check("callable None falls back to RST 7", cpu.pc == 0x0038, hex(cpu.pc))
    cpu.int_line = False
    _accept(cpu)
    check("high vector bits masked", cpu.pc == 0x0008, hex(cpu.pc))
    cpu.int_line = False
    _accept(cpu)
    check("callable vector can change again", cpu.pc == 0x0008, hex(cpu.pc))

    cpu = Z80(_VectorBus(0x00))
    cpu.im = 0
    _accept(cpu)
    check("non-RST byte falls back to RST 7", cpu.pc == 0x0038, hex(cpu.pc))

    cpu = Z80(_VectorBus(0xCF))
    cpu.im = 2
    cpu.i = 0x20
    # The default unconnected data bus supplies 0xFF, so the IM2 pointer is
    # (I << 8) | 0xFF; the IM0 vector attribute must not affect this path.
    cpu.bus.write(0x20FF, 0x34)
    cpu.bus.write(0x2100, 0x12)
    ticks = _accept(cpu)
    check("IM2 ignores IM0 vector", cpu.pc == 0x1234, hex(cpu.pc))
    check("IM2 timing unchanged", ticks == 19, ticks)

    plain_im0 = Z80(_VectorBus(0xCF))
    plain_im0.im = 0
    check("IM0 timing still 13T", _accept(plain_im0) == 13)

    class WaitVectorBus(_WaitBus):
        im0_vector = 0xCF

    im0 = Z80(WaitVectorBus())
    im0.im = 0
    im0_ticks = _accept(im0)
    im1 = Z80(_WaitBus())
    im1.im = 1
    im1_ticks = _accept(im1)
    check("IM0/IM1 WAIT timing identical", im0_ticks == im1_ticks == 15,
          f"im0={im0_ticks} im1={im1_ticks}")
    check("base bus WAIT hook still a no-op",
          Bus().video_wait_states(0x3C00, False, 123) == 0)


TESTS = {
    "codec": test_codec_document_edges,
    "vram": test_vram_page_length_is_validated,
    "optional": test_optional_hardware_blocks_are_symmetric,
    "cassette": test_cassette_configuration_is_symmetric,
    "ports": test_model2_full_port_key_round_trip,
    "printer": test_printer_output_hardware_symmetry,
    "scalars": test_architectural_scalar_ranges,
    "ctc": test_ctc_validator_is_directly_strict,
    "clock": test_ei_clock_timestamp_survives_resume,
    "file": test_load_file_bounds,
    "savefile": test_save_file_replaces_atomically,
    "zex": test_zex_checkpoint_scalar_and_evidence_edges,
    "trace": test_trace_empty_file_and_selector_strictness,
    "im0": test_im0_edge_vectors,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    names = argv or sorted(TESTS)
    unknown = [name for name in names if name not in TESTS]
    if unknown:
        print("unknown test(s): " + ", ".join(unknown))
        print("choose from: " + ", ".join(TESTS))
        return 2
    for name in names:
        TESTS[name]()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print(" -", failure)
        return 1
    print("\nALL EDGE HARDENING TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
