"""Stage M1-1 of the TRS-80 Model I emulator: the machine layer.

Reuses the Stage 0 Z80 core (z80/) unchanged.  See
docs/trs80-model-1/design-spec.md for the hardware facts this implements.
"""
from model1.machine import Model1, load_rom  # noqa: F401
