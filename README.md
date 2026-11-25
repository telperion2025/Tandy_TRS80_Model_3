# Tandy TRS80 Model 3

From-scratch emulator of the Tandy TRS-80 Model III, in Python, targeting macOS and Linux.

Design spec: `docs/trs80-model-3/design-spec.md` (port tables in `docs/trs80-model-3/port-tables.md`, reference data in `docs/trs80-model-3/reference-data.md`).

## Status

**Stage 0 (Z80 CPU core): COMPLETE.**

- `z80/core.py` — full Z80 (NMOS, NMOS-accurate enough for the Model III):
  table-driven decode for the base / CB / ED pages; DD/FD via virtual HL with
  the +4 T prefix and +8 T displacement timing rules (including the 19 T
  `LD (IX+d),n` special case); DDCB/FDCB with the undocumented
  register-copy semantics; undocumented IXH/IXL/IYH/IYL halves, SLL, and
  `OUT (C),0`; IM0/1/2 and NMI, with a two-stage EI-delay model that keeps
  the EI-then-HALT and EI-then-LDIR pitfalls faithful; X/Y flag copying
  in the 8-bit ALU, rotates, and BIT; R sticky bit 7.
- `z80/__init__.py` — public surface: `Z80`, `Bus`.
- `tests/test_z80_core.py` — 74-check smoke suite (registers, flags,
  undocumented corners, reference T-state timings, interrupts): all pass.
  `python3 tests/test_z80_core.py`
- `tools/zex_runner.py` — ZEXDOC/ZEXALL harness (fake BDOS, flat 64 K).
  The suites are public domain; fetch `zexdoc.com`/`zexall.com` e.g. from
  the `agn453/ZEXALL` GitHub repo. Note: a full pass takes minutes-to-hours
  in pure Python; ZEXALL tortures the undocumented corners ZEXDOC skips.

Known, documented approximations (flagged in code comments): R advances 2
per instruction rather than per M-cycle pattern, `BIT (HL)` Y/X derived from
the tested byte rather than the bus cycle, and the INI/OUTI N-flag quirk.
To be settled in Stage 1 against trs80gp golden traces.

Next: Stage 1 — Model III memory map, video, keyboard, and ROM boot to READY.

ROM note: `roms/model3.rom.b64` (Rev C) is private to this repo; it is for use
with the owner's real hardware.
