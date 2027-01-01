# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""TRS-80 Model I emulator: machine layer plus optional Expansion Interface.

Reuses the Stage 0 Z80 core (z80/) unchanged.  See
docs/trs80-model-1/design-spec.md for the hardware facts this implements.
"""
from model1.machine import Model1, load_rom  # noqa: F401
