#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Run the unchanged Model III Stage 1-5 suites against the Model 4.

The M4-1 acceptance gate requires the existing suites to pass in Model III
compatibility mode.  Rather than editing those tests, this launcher swaps the
machine symbols they import and rewrites only the two known Model 4 ROM text
differences inside ``Video.screen_text()`` for the duration of the run:

* the Model 4 ROM prints ``Cass ?`` where the Model III ROM prints ``Cass?``;
  both mean the same cold-boot prompt.

All ROM paths in the tests are redirected to the preserved Model 4 ROM unless
``TRS80_M4_ROM`` overrides it.  Model 4 timing defaults to the Model III
2 MHz / 25 Hz compatibility clock, so the tests' hard-coded 40550 T-states per
frame remain valid.

Usage:
    python3 -m tools.run_m4_acceptance stage1
    python3 -m tools.run_m4_acceptance stage2 rt
    python3 -m tools.run_m4_acceptance all
"""
from __future__ import annotations

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import machine            # noqa: E402
import machine.bus        # noqa: E402
import machine.model3     # noqa: E402
import machine.model4     # noqa: E402
from machine.video import Video  # noqa: E402

STAGES = {
    "stage1": "tests.test_stage1_boot",
    "stage2": "tests.test_stage2_cassette",
    "stage3": "tests.test_stage3_basic",
    "stage4": "tests.test_stage4_floppy",
    "stage5_media": "tests.test_stage5_media",
    "stage5_polish": "tests.test_stage5_polish",
}
ALL_STAGES = tuple(STAGES)


def _m4_rom_path() -> str:
    raw = os.environ.get("TRS80_M4_ROM", "roms/model4.rom.b64")
    path = Path(raw)
    return str(path if path.is_absolute() else ROOT / path)


def install_compat_shims() -> None:
    """Patch the Model III symbols used by the unchanged test modules."""
    rom_path = _m4_rom_path()

    def load_rom_alias(path):
        text = str(path)
        if text.endswith("model3.rom.b64"):
            text = rom_path
        return machine.model4.load_rom(text)

    machine.Model3 = machine.model4.Model4
    machine.load_rom = load_rom_alias
    machine.model3.Model3 = machine.model4.Model4
    machine.model3.load_rom = load_rom_alias
    machine.bus.Model3Bus = machine.model4.Model4Bus

    # Test harness-only text normalization: the real Model 4 screen still
    # displays the space; the unchanged Model III assertions look for the
    # older spelling of the same prompt.
    original_screen_text = Video.screen_text

    def screen_text(self):
        text = original_screen_text(self)
        if isinstance(getattr(self, "bus", None), machine.model4.Model4Bus):
            return text.replace("Cass ?", "Cass?")
        return text

    Video.screen_text = screen_text


def run_stage(name: str, args: list[str]) -> int:
    module = STAGES[name]
    print(f"\n=== Model 4 compatibility gate: {name} ({module}) ===")
    old_argv = sys.argv
    sys.argv = [module] + args
    try:
        runpy.run_module(module, run_name="__main__", alter_sys=False)
    except SystemExit as exc:
        code = exc.code if isinstance(exc.code, int) else (1 if exc.code else 0)
        return code
    finally:
        sys.argv = old_argv
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        argv = ["all"]
    selected = argv[0]
    rest = argv[1:]
    names = ALL_STAGES if selected == "all" else (selected,)
    unknown = [name for name in names if name not in STAGES]
    if unknown:
        print(f"unknown stage(s): {', '.join(unknown)}", file=sys.stderr)
        print(f"choose from: all, {', '.join(ALL_STAGES)}", file=sys.stderr)
        return 2
    install_compat_shims()
    for name in names:
        if selected == "all" and name in ("stage2", "stage5_media"):
            # These modules dispatch by argv selector; 'all' has none, which
            # is exactly their documented run-everything mode.
            rest = []
        code = run_stage(name, rest if selected != "all" else [])
        if code:
            print(f"{name} failed with exit code {code}", file=sys.stderr)
            return code
    return 0


if __name__ == "__main__":
    sys.exit(main())
