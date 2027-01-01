# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""TRS-80 Model II machine package.

Stage M2-1 skeleton only: the CPU core is shared with the rest of the family,
but the Model II has its own port-mapped bus, memory law and video layout.
Hardware details still marked [TBD] in ``docs/trs80-model-2/design-spec.md``
are deliberately not guessed here.
"""
from .machine import Model2, load_rom  # noqa: F401

__all__ = ("Model2", "load_rom")
