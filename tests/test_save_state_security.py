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
from state import MAGIC, capture, decode_document, load_file, restore, save_file  # noqa: E402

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


def main():
    test_file_roundtrip_preserves_wz()
    test_pickle_payload_is_rejected()
    test_snapshot_metadata_is_checked()
    test_inflight_fdc_cannot_be_saved()
    test_media_identity_is_content_based()
    if FAILURES:
        print(f"\n{len(FAILURES)} FAILURE(S):")
        for failure in FAILURES:
            print(" -", failure)
        return 1
    print("\nALL TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
