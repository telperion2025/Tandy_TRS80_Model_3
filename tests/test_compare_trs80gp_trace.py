#!/usr/bin/env python3
"""Focused regressions for trs80gp trace comparison guards.

Uses the repository's script-style ``check()`` convention so the canonical
gate runs it without pytest installed.  The individual ``test_*`` functions
remain collectable by pytest.

Usage:
    PYTHONDONTWRITEBYTECODE=1 python3 -m tests.test_compare_trs80gp_trace
"""
import contextlib
import io
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tools import compare_trs80gp_trace as compare             # noqa: E402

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


def _write_trace(directory, name, seq):
    path = os.path.join(directory, name)
    with open(path, "w") as fh:
        fh.write("".join(f"{t} @{pc:04X} NOP\n" for t, pc in seq))
    return path


def _input_pair(anchor_ref_t, anchor_local_t, after=250):
    """Two aligned traces with one keyboard-handler anchor and 250 matches."""
    def build(anchor_t, pc_after_anchor):
        seq = [(anchor_t - 100_000 + i * 10, 0x0100) for i in range(100)]
        seq.extend((anchor_t + i * 10,
                    compare.KBD_HANDLER if i == 0 else pc_after_anchor)
                   for i in range(after))
        return seq
    return build(anchor_ref_t, 0x0100), build(anchor_local_t, 0x0100)


def _run_main(boot, typed, boot_path, input_path):
    """Run main() with stubbed local capture and captured stdout/stderr."""
    original = compare.capture_local
    compare.capture_local = (
        lambda typing: (boot, {}) if not typing else (typed, {})
    )
    out, err = io.StringIO(), io.StringIO()
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = compare.main([boot_path, input_path])
    finally:
        compare.capture_local = original
    return rc, out.getvalue(), err.getvalue()


def test_valid_traces_still_match():
    print("valid traces still match:")
    boot = [(i * 10, 0x0100) for i in range(300)]
    ref_input, ours_input = _input_pair(1_800_000, 1_500_000)
    with tempfile.TemporaryDirectory() as tmp:
        boot_path = _write_trace(tmp, "boot.trace", boot)
        input_path = _write_trace(tmp, "input.trace", ref_input)
        rc, out, _ = _run_main(boot, ours_input, boot_path, input_path)
    check("valid comparison exits 0", rc == 0, rc)
    check("MATCH reported", "RESULT: MATCH" in out)
    check("anchor counts reported",
          "keyboard-handler anchors: trs80gp=1 local=1" in out)
    check("block coverage reported", "250 instructions matched" in out)


def test_empty_anchor_comparison_fails():
    print("empty anchor comparison fails:")
    boot = [(i * 10, 0x0100) for i in range(300)]
    ref_input = [(1_800_000 + i * 10, 0x0100) for i in range(300)]
    ours_input = [(1_500_000 + i * 10, 0x0100) for i in range(300)]
    with tempfile.TemporaryDirectory() as tmp:
        boot_path = _write_trace(tmp, "boot.trace", boot)
        input_path = _write_trace(tmp, "input.trace", ref_input)
        rc, out, _ = _run_main(boot, ours_input, boot_path, input_path)
    check("missing anchors exit nonzero", rc != 0, rc)
    check("missing anchors explained", "no keyboard-handler anchors" in out)
    check("DIVERGENCE reported", "RESULT: DIVERGENCE" in out)


def test_truncated_reference_fails():
    print("truncated reference fails:")
    ref_input, ours_input = _input_pair(1_800_000, 1_500_000)
    ours_boot = [(i * 10, 0x0100) for i in range(1000)]
    with tempfile.TemporaryDirectory() as tmp:
        boot_path = _write_trace(tmp, "boot.trace", [(0, 0x0100)] * 20)
        input_path = _write_trace(tmp, "input.trace", ref_input)
        rc, out, _ = _run_main(ours_boot, ours_input, boot_path, input_path)
    check("short reference exits nonzero", rc != 0, rc)
    check("minimum coverage explained", "minimum 200" in out)
    check("truncation explained", "truncated" in out)
    check("DIVERGENCE reported", "RESULT: DIVERGENCE" in out)


def test_reference_must_cover_local_fraction():
    print("reference/local fraction enforced:")
    ref_input, ours_input = _input_pair(1_800_000, 1_500_000)
    ours_boot = [(i * 10, 0x0100) for i in range(1000)]
    with tempfile.TemporaryDirectory() as tmp:
        boot_path = _write_trace(
            tmp, "boot.trace", [(i * 10, 0x0100) for i in range(200)])
        input_path = _write_trace(tmp, "input.trace", ref_input)
        rc, out, _ = _run_main(ours_boot, ours_input, boot_path, input_path)
    check("under-covered reference exits nonzero", rc != 0, rc)
    check("under-coverage explained", "reference trace is truncated" in out)


def test_load_reference_warns_and_rejects_malformed():
    print("non-trace lines are reported:")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "trace")
        with open(path, "w") as fh:
            fh.write("trs80gp bus trace\n")
            fh.write("".join(f"{i * 10} @0100 NOP\n" for i in range(20)))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            parsed = compare.load_reference(path)
        check("valid lines parsed",
              parsed == [(i * 10, 0x0100) for i in range(20)])
        check("ignored line warned", "ignored 1 non-trace line(s)" in err.getvalue())

        with open(path, "w") as fh:
            fh.write("junk\nmore junk\n0 @0100 NOP\n")
        ok = raises_value_error(lambda: compare.load_reference(path),
                                "ignored lines")
        check("malformed reference rejected", ok)


def test_empty_block_comparison_rejected():
    print("empty block comparison rejected:")
    ok = raises_value_error(
        lambda: compare.block_match([(0, 0x0100)], 0,
                                    [(0, 0x0100)], 0, limit=0),
        "empty block comparison")
    check("zero limit rejected", ok)
    ok = raises_value_error(
        lambda: compare.block_match([], 0, [(0, 0x0100)], 0),
        "empty block comparison")
    check("empty reference rejected", ok)


TESTS = {
    "valid": test_valid_traces_still_match,
    "anchors": test_empty_anchor_comparison_fails,
    "truncated": test_truncated_reference_fails,
    "fraction": test_reference_must_cover_local_fraction,
    "lines": test_load_reference_warns_and_rejects_malformed,
    "blocks": test_empty_block_comparison_rejected,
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
    print("\nALL TRACE COMPARISON TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
