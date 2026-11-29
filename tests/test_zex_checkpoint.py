#!/usr/bin/env python3
"""Focused regressions for ZEX checkpoint resume evidence and schema checks.

Uses the repository's script-style ``check()`` convention so the canonical
gate runs it without pytest installed.  The individual ``test_*`` functions
remain collectable by pytest.

Usage:
    PYTHONDONTWRITEBYTECODE=1 python3 -m tests.test_zex_checkpoint
"""
import contextlib
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from state import decode_document, encode_document            # noqa: E402
from tools import zex_runner as runner                       # noqa: E402
from z80 import Z80                                          # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


def raises_value_error(fn, needle):
    try:
        fn()
    except ValueError as exc:
        if needle not in str(exc):
            FAILURES.append(f"unexpected error detail: {exc}")
            return False
        return True
    return False


def _binary(messages):
    """Tiny CP/M image: BDOS print each '$'-terminated string, then warm boot."""
    code_size = 8 * len(messages) + 3
    addresses = []
    pos = 0x0100 + code_size
    for text in messages:
        addresses.append(pos)
        pos += len(text) + 1
    code = bytearray()
    for text, addr in zip(messages, addresses):
        code.extend((0x0E, 0x09,                       # LD C,9
                     0x11, addr & 0xFF, addr >> 8,    # LD DE,msg
                     0xCD, 0x05, 0x00))                # CALL 0005 (BDOS)
    code.extend((0xC3, 0x00, 0x00))                    # JP 0000 (warm boot)
    return bytes(code) + b"".join(text.encode() + b"$" for text in messages)


def _run(path, max_steps=None, load=None, save=None):
    """Run a chunk with stdout captured, returning ``(rc, output)``."""
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        rc = runner.run(str(path), max_steps=max_steps,
                        load=None if load is None else str(load),
                        save=None if save is None else str(save))
    return rc, output.getvalue()


def test_checkpoint_version_bumped():
    print("ZEX checkpoint format:")
    check("checkpoint version is at least 2", runner.CHECKPOINT_VERSION >= 2,
          runner.CHECKPOINT_VERSION)


def test_prior_error_survives_resume():
    print("prior ERROR survives resume:")
    with tempfile.TemporaryDirectory() as tmp:
        binary = os.path.join(tmp, "zex.com")
        checkpoint = os.path.join(tmp, "zex.checkpoint")
        with open(binary, "wb") as fh:
            fh.write(_binary(["ERROR prior chunk failed", "Z80 SUCCEEDED"]))

        # Stop just after the ERROR string was printed by BDOS, before the
        # success string or the warm boot.
        rc, _ = _run(binary, max_steps=4, save=checkpoint)
        check("first chunk is incomplete", rc == 1, rc)
        with open(checkpoint, "rb") as fh:
            document = decode_document(fh.read())
        check("checkpoint version recorded",
              document["version"] == runner.CHECKPOINT_VERSION)
        check("ERROR carried in checkpoint",
              any("ERROR" in line for line in document["failures"]),
              repr(document["failures"]))

        # The resumed chunk prints Z80 SUCCEEDED, but the earlier ERROR must
        # still make the whole run fail.
        rc, output = _run(binary, load=checkpoint)
        check("resume fails on prior ERROR", rc == 1, rc)
        check("later success marker still printed", "Z80 SUCCEEDED" in output)
        check("resume message printed",
              "resumed with 1 prior failure line(s)" in output)
        check("final result is FAIL", "[ZEX FAIL]" in output)
        check("no false PASS", "[ZEX PASS]" not in output)


def test_failure_survives_multiple_checkpoints():
    print("ERROR survives chained checkpoints:")
    with tempfile.TemporaryDirectory() as tmp:
        binary = os.path.join(tmp, "zex.com")
        first = os.path.join(tmp, "first.cp")
        second = os.path.join(tmp, "second.cp")
        with open(binary, "wb") as fh:
            fh.write(_binary(["ERROR prior chunk failed", "Z80 SUCCEEDED"]))
        rc, _ = _run(binary, max_steps=4, save=first)
        check("first chunk saved", rc == 1, rc)
        rc, _ = _run(binary, max_steps=6, load=first, save=second)
        check("second chunk saved", rc == 1, rc)
        with open(second, "rb") as fh:
            document = decode_document(fh.read())
        check("ERROR carried into second checkpoint",
              any("ERROR" in line for line in document["failures"]))
        rc, output = _run(binary, load=second)
        check("chained resume still fails", rc == 1, rc)
        check("success marker with FAIL result",
              "Z80 SUCCEEDED" in output and "[ZEX FAIL]" in output)


def test_clean_checkpoint_still_passes():
    print("clean checkpoint still passes:")
    with tempfile.TemporaryDirectory() as tmp:
        binary = os.path.join(tmp, "zex.com")
        checkpoint = os.path.join(tmp, "zex.checkpoint")
        with open(binary, "wb") as fh:
            fh.write(_binary(["Z80 SUCCEEDED"]))
        rc, _ = _run(binary, max_steps=3, save=checkpoint)
        check("clean chunk saved", rc == 1, rc)
        with open(checkpoint, "rb") as fh:
            check("no failure evidence", decode_document(fh.read())["failures"] == [])
        rc, output = _run(binary, load=checkpoint)
        check("clean resume passes", rc == 0, rc)
        check("PASS printed", "[ZEX PASS]" in output)


def test_tampered_checkpoint_is_rejected():
    print("tampered checkpoint rejection:")
    cases = (
        ("unexpected field", "unexpected", 1, "fields"),
        ("float CPU scalar", "cpu-a-float", 1.5, "CPU scalar"),
        ("string CPU scalar", "cpu-a-string", "1", "CPU scalar"),
        ("integer CPU bool", "cpu-halted-int", 1, "CPU scalar"),
        ("boolean step count", "steps-bool", True, "step count"),
    )
    cpu, bus = Z80(), runner.CpmBus()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "zex.checkpoint")
        for label, field, value, needle in cases:
            runner._save_checkpoint(path, cpu, bus, 10,
                                    ["ERROR prior failure"])
            with open(path, "rb") as fh:
                document = decode_document(fh.read())
            if field == "unexpected":
                document[field] = value
            elif field.startswith("cpu-"):
                key = "halted" if field == "cpu-halted-int" else "a"
                document["cpu"][key] = value
            else:
                document["steps"] = value
            with open(path, "wb") as fh:
                fh.write(encode_document(document))
            ok = raises_value_error(
                lambda p=path, c=cpu, b=bus: runner._load_checkpoint(p, c, b),
                needle)
            check(label + " rejected", ok)


def test_missing_failure_evidence_field_is_rejected():
    print("missing failure evidence:")
    cpu, bus = Z80(), runner.CpmBus()
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "zex.checkpoint")
        runner._save_checkpoint(path, cpu, bus, 10, ["ERROR prior failure"])
        with open(path, "rb") as fh:
            document = decode_document(fh.read())
        del document["failures"]
        with open(path, "wb") as fh:
            fh.write(encode_document(document))
        ok = raises_value_error(
            lambda: runner._load_checkpoint(path, cpu, bus), "fields")
        check("missing failure list rejected", ok)


TESTS = {
    "format": test_checkpoint_version_bumped,
    "resume": test_prior_error_survives_resume,
    "chained": test_failure_survives_multiple_checkpoints,
    "clean": test_clean_checkpoint_still_passes,
    "tampered": test_tampered_checkpoint_is_rejected,
    "missing": test_missing_failure_evidence_field_is_rejected,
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
    print("\nALL ZEX CHECKPOINT TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
