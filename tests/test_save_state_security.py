#!/usr/bin/env python3
"""Security and negative tests for the strict save-state document format.

The old format used pickle, which made a save-state file an arbitrary-code
input through the frontend's Load State menu.  These checks pin the new
JSON/base64 boundary: only the fixed magic document is accepted, unknown
fields and type tags are rejected, WZ/MEMPTR survives a round trip, and disk
media is verified by content rather than just by path.

Usage:
    PYTHONDONTWRITEBYTECODE=1 python3 -m tests.test_save_state_security
"""
import base64
import copy
import json
import os
import pickle
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from machine.disk import make_jv3                    # noqa: E402
from machine.model3 import Model3                    # noqa: E402
from model2.machine import Model2                    # noqa: E402
from state import (MAGIC, capture, decode_document, load_file, restore,  # noqa: E402
                   save_file)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


def blank_machine():
    return Model3(bytes(0x3800))


def raises_value_error(fn, needle):
    try:
        fn()
    except ValueError as exc:
        return needle in str(exc)
    return False


def test_file_roundtrip_preserves_wz():
    print("strict save-state round trip:")
    machine = blank_machine()
    machine.cpu.pc = 0x1234
    machine.cpu.wz = 0xABCD
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "state.trs80")
        snapshot = save_file(machine, path)
        with open(path, "rb") as fh:
            raw = fh.read()
        machine.cpu.pc = 0
        machine.cpu.wz = 0
        load_file(machine, path)
    check("document has version magic", raw.startswith(MAGIC))
    check("snapshot records WZ", snapshot["cpu"]["wz"] == 0xABCD)
    check("PC restored", machine.cpu.pc == 0x1234)
    check("WZ restored", machine.cpu.wz == 0xABCD)


def test_pickle_payload_is_rejected():
    print("untrusted document rejection:")
    machine = blank_machine()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "bad.trs80")
        with open(path, "wb") as fh:
            fh.write(pickle.dumps({"version": 1}))
        ok = raises_value_error(lambda: load_file(machine, path),
                                "not a TRS-80 save-state document")
    check("pickle payload never loads", ok)

    unknown_tag = {
        "__trs80__": "dict",
        "items": [["payload", {"__trs80__": "object", "args": []}]],
    }
    raw = MAGIC + json.dumps(unknown_tag).encode("utf-8")
    ok = raises_value_error(lambda: decode_document(raw), "unknown type tag")
    check("unknown type tag rejected", ok)

    snapshot = capture(machine)
    snapshot["__class__"] = "builtins.object"
    ok = raises_value_error(lambda: restore(machine, snapshot),
                            "unexpected fields")
    check("unknown root field rejected", ok)


def test_snapshot_metadata_is_checked():
    print("snapshot metadata:")
    machine = blank_machine()
    base = capture(machine)
    cases = (
        ("wrong version", "version", 1, "unsupported save-state version"),
        ("wrong machine", "kind", "Model4", "different machine"),
        ("wrong ROM", "rom_sha256", "0" * 64, "different ROM"),
    )
    for label, field, value, needle in cases:
        snapshot = copy.deepcopy(base)
        snapshot[field] = value
        ok = raises_value_error(lambda s=snapshot: restore(machine, s), needle)
        check(label + " rejected", ok)


def test_inflight_fdc_cannot_be_saved():
    print("FDC guard:")
    machine = blank_machine()
    machine.mount_disk(0, make_jv3({(0, 1): b"A" * 256}))
    fdc = machine.bus.fdc
    fdc._pending = object()
    try:
        ok = raises_value_error(lambda: capture(machine), "in-flight FDC")
    finally:
        fdc._pending = None
    check("in-flight command cannot be saved", ok)


def test_media_identity_is_content_based():
    print("media identity:")
    machine = blank_machine()
    machine.mount_disk(0, make_jv3({(0, 1): b"A" * 256}))
    snapshot = capture(machine)
    drive = machine.bus.fdc.drives[0]
    check("digest recorded", len(snapshot["fdc_media_sha256"][0]) == 64)
    drive.sectors[0].data[0] ^= 0xFF
    ok = raises_value_error(lambda: restore(machine, snapshot),
                            "mount the same disk media")
    check("changed sector blocks restore", ok)


def _fingerprint(machine):
    """Plain snapshot of live fields used to detect partial restores."""
    bus = machine.bus
    return {
        "cpu": dict(vars(machine.cpu)),
        "clock": {key: getattr(machine, key, None)
                  for key in ("_t", "_next_timer", "_next_rtc", "_vram_waits",
                              "_nmi_level", "_kbirq_level")},
        "ram": bytes(bus.ram),
        "bus": {key: getattr(bus, key, None)
                for key in ("irq_status", "irq_mask", "nmi_mask", "modsel",
                            "t", "rtc_pending", "motor_timeout", "printer_status")},
        "keyboard": dict(vars(machine.keyboard)),
    }


def test_rejected_restore_is_atomic():
    print("atomic restore:")
    machine = blank_machine()
    machine.cpu.pc = 0x1234
    machine.cpu.sp = 0x4321
    machine.bus.t = 7
    bad = capture(machine)
    bad["cpu"]["pc"] = 0x2222
    bad["clock"]["_t"] = 999
    bad["keyboard"]["late_bad"] = True
    before = _fingerprint(machine)
    ok = raises_value_error(lambda: restore(machine, bad), "keyboard fields")
    check("late schema error rejected", ok)
    check("rejected restore leaves machine unchanged",
          _fingerprint(machine) == before)


def test_architectural_scalar_shapes_are_strict():
    print("scalar shape validation:")
    machine = blank_machine()
    base = capture(machine)
    initial = (machine.cpu.pc, machine.cpu.sp, machine.bus.t)
    cases = (
        ("float PC", "cpu", "pc", 1.5, "not a bounded int"),
        ("negative SP", "cpu", "sp", -4, "not a bounded int"),
        ("float bus clock", "bus", "t", 12.5, "not a bounded int"),
        ("string bus clock", "bus", "t", "12", "not a bounded int"),
    )
    for label, section, key, value, needle in cases:
        snapshot = copy.deepcopy(base)
        snapshot[section][key] = value
        ok = raises_value_error(lambda s=snapshot: restore(machine, s), needle)
        check(label + " rejected", ok)
    check("bad scalars did not mutate machine",
          (machine.cpu.pc, machine.cpu.sp, machine.bus.t) == initial)


def test_model2_latches_survive_file_roundtrip():
    print("Model II latch round trip:")
    rom_path = os.path.join(ROOT, "roms", "model2-synthetic.rom.b64")
    with open(rom_path, "rb") as fh:
        rom = base64.b64decode(b"".join(fh.read().split()), validate=True)
    machine = Model2(rom, fdc=True)
    latches = {
        "rom_enabled": False,
        "vram_enabled": True,
        "video_on": False,
        "rtc_enabled": True,
        "columns_80": False,
        "bank": 3,
        "keyboard_irq": True,
        "keyboard_code": 0x42,
        "fdc_irq": True,
        "dma_irq": True,
        "interrupt_vector": 0x55,
        "crtc_address": 0x2A,
        "motor_timeout": True,
        "rtc_pending": True,
        "t": 12345,
    }
    for key, value in latches.items():
        setattr(machine.bus, key, value)
    machine.bus.ports[0xEF] = 0x5A
    # Model II ``port_out`` also records the full 16-bit port word.
    machine.bus.ports[0x4EEF] = 0x33
    machine.bus.crtc_regs[0x0A] = 0x31
    check("Model II exposes save/load methods",
          hasattr(machine, "save_state") and hasattr(machine, "load_state"))
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "model2.state")
        save_file(machine, path)
        for key, value in latches.items():
            saved = latches[key]
            if type(saved) is bool:
                setattr(machine.bus, key, not saved)
            elif key == "t":
                setattr(machine.bus, key, 0)
            else:
                setattr(machine.bus, key, 0)
        machine.bus.ports[0xEF] = 0x00
        machine.bus.ports[0x4EEF] = 0x00
        machine.bus.crtc_regs[0x0A] = 0x00
        load_file(machine, path)
        for key, value in latches.items():
            check("restored " + key, getattr(machine.bus, key) == value)
        check("restored port latch", machine.bus.ports.get(0xEF) == 0x5A)
        check("restored 16-bit port key",
              machine.bus.ports.get(0x4EEF) == 0x33)
        check("restored CRTC register", machine.bus.crtc_regs.get(0x0A) == 0x31)
        fresh = Model2(rom, fdc=True)
        load_file(fresh, path)
        check("file restores into fresh Model II",
              all(getattr(fresh.bus, key) == value
                  for key, value in latches.items())
              and fresh.bus.ports.get(0xEF) == 0x5A
              and fresh.bus.ports.get(0x4EEF) == 0x33
              and fresh.bus.crtc_regs.get(0x0A) == 0x31)


def main():
    test_file_roundtrip_preserves_wz()
    test_pickle_payload_is_rejected()
    test_snapshot_metadata_is_checked()
    test_inflight_fdc_cannot_be_saved()
    test_media_identity_is_content_based()
    test_rejected_restore_is_atomic()
    test_architectural_scalar_shapes_are_strict()
    test_model2_latches_survive_file_roundtrip()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print(" -", failure)
        return 1
    print("\nALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
