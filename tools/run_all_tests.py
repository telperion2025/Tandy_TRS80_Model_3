#!/usr/bin/env python3
"""Canonical full test gate for the TRS-80 family emulator.

Runs every ``tests/test_*.py`` module as a script, then the Model 4
compatibility gate.  The script-style suites keep their historical printed
output, but their ``check()`` helpers raise on failure, so any failing check
also makes this runner exit nonzero.  ``python3 -m pytest -q tests`` uses the
same conftest guard for failure detection, but does not run the Model 4 gate.

Usage:
    python3 tools/run_all_tests.py
    python3 tools/run_all_tests.py --no-m4-gate
    MODEL2_TRSDOS_DISK=/path/to/trsdos-2.0b.dmk python3 tools/run_all_tests.py
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent


def run(command: list[str], label: str) -> int:
    print(f"=== {label} ===", flush=True)
    env = os.environ.copy()
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    result = subprocess.run(command, cwd=ROOT, env=env, check=False)
    if result.returncode:
        print(f"FAILED ({result.returncode}): {' '.join(command)}", flush=True)
    return result.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-m4-gate", action="store_true",
                        help="skip tools/run_m4_acceptance.py all")
    parser.add_argument("--only", action="append", default=[],
                        help="run only named test module(s), e.g. test_model4")
    args = parser.parse_args(argv)

    tests = sorted(Path(ROOT, "tests").glob("test_*.py"))
    if args.only:
        wanted = {name if name.endswith(".py") else name + ".py"
                  for name in args.only}
        tests = [path for path in tests if path.name in wanted]
        missing = wanted - {path.name for path in tests}
        if missing:
            print("unknown test module(s): " + ", ".join(sorted(missing)))
            return 2
    if not tests:
        print("no tests selected")
        return 2

    for path in tests:
        module = "tests." + path.stem
        if run([sys.executable, "-m", module], module):
            return 1
    if not args.no_m4_gate and not args.only:
        if run([sys.executable, "-m", "tools.run_m4_acceptance", "all"],
               "tools.run_m4_acceptance all"):
            return 1
    print("ALL SUITES OK", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
