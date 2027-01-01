# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Stage 0 of the TRS-80 Model III emulator: the Z80 CPU core.

Design notes (house conventions):

- Table-driven: every opcode maps to (handler, T-states). The DD/FD prefixes
  rebind which 16-bit register "HL" means inside the same handler, so prefixed
  code costs almost nothing extra to implement.
- Undocumented behaviour is *not* optional: X/Y flags (bits 3 and 5 of F),
  LD A,I/R flag semantics, BIT n,(HL) X/Y quirks, SLL, IXH/IXL halves and
  OUT (C),0 emitting 0 are all implemented, because real Model III disk
  protection code depends on them.
- Timing is per-opcode T-state totals (M-cycle granularity: the exact per-
  M-cycle breakdown matters only for bus contention, which arrives in Stage 1
  when the Model III video wait-state logic is wired in).

See docs/trs80-model-3/design-spec.md §4.1 for the requirements this implements.
"""
from z80.core import Z80, Bus  # noqa: F401
