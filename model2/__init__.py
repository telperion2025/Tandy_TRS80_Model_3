"""TRS-80 Model II machine package.

The CPU core is shared with the rest of the family, but the Model II has its
own port-mapped bus, memory law and video layout. This package now includes
the bus, FDC, DMA, PIO, CTC, keyboard and video needed for the scoped M2 v2
acceptance; see ``docs/trs80-model-2/design-spec.md``.
"""
from .machine import Model2, load_rom  # noqa: F401

__all__ = ("Model2", "load_rom")
