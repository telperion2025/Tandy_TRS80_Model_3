# Tandy TRS80 Model 3

From-scratch emulator of the Tandy TRS-80 Model III, in Python, targeting macOS and Linux.

Design spec: `docs/trs80-model-3/design-spec.md` (port tables in `docs/trs80-model-3/port-tables.md`, reference data in `docs/trs80-model-3/reference-data.md`).

## Status

**Stage 0 (Z80 CPU core): COMPLETE.**

- `z80/core.py` — full Z80 (NMOS-accurate enough for the Model III):
  table-driven decode for the base / CB / ED pages; DD/FD via virtual HL with
  the +4 T prefix and +8 T displacement timing rules (including the 19 T
  `LD (IX+d),n` special case); DDCB/FDCB with the undocumented
  register-copy semantics; undocumented IXH/IXL/IYH/IYL halves, SLL, and
  `OUT (C),0`; IM0/1/2 and NMI, with a two-stage EI-delay model; X/Y flag
  copying in the 8-bit ALU, rotates, and BIT; R sticky bit 7.
- `tests/test_z80_core.py` — smoke suite (all pass) plus 11 regression
  checks from the 2026-11-27 review.

**Stage 1 (Model III machine layer + ROM boot): COMPLETE.**

- `machine/bus.py` — memory map (14 K ROM, keyboard strobe 0x3800-0x3BFF,
  VRAM 0x3C00-0x3FFF, 48 K RAM), I/O ports 0xE0-0xFF. Interrupt status
  port 0xE0 reads are **active low** (proved by the ROM's POLL dispatcher
  at 0x35C2, which branches on clear bits; idle bus reads 0xFF). FDC is
  stubbed as a floating bus (0xFF) so the cold-boot probe at 0x3492 falls
  through to `Cass?` exactly as a diskless machine does.
- `machine/video.py` — 64x16 text model, `screen_text()` for tests.
- `machine/keyboard.py` — 8x8 matrix with ghost-key synthesis; pressed
  keys read back as **set bits**, verified against the ROM scan decode
  (KEYDWN at 0x33F8, change-detect against the per-row rollover table at
  0x4036).
- `machine/model3.py` — frame/timing loop: 2.0275 MHz, 40550 T/frame,
  RTC interrupt every 81100 T (25 Hz, 50 Hz machine), IM1 dispatch.
- `tests/test_stage1_boot.py` — boots the **real Rev C ROM** through
  `Cass?` -> `Memory Size?` -> `Radio Shack Model III Basic /
  (c) '80 Tandy / READY`, exercises the QINLIN line editor echo, a `CLS`
  round-trip, and `PRINT 9` (full expression evaluation). All pass.
  `python3 -m tests.test_stage1_boot`
- `tools/zex_runner.py` — ZEXDOC/ZEXALL harness (fake BDOS, flat 64 K),
  with pickle checkpoints (`--save/--load`) so the multi-hour pure-Python
  passes can be run in chunks. Suites are public domain; fetch
  `zexdoc.com`/`zexall.com` from the `agn453/ZEXALL` GitHub repo.

### Z80 core bugfixes of note

1. **`LD (nn),HL` dropped the high byte** (Stage 1): the whole 16-bit value
   went to one `bus.write()` call, which masks to 8 bits. Corrupted every
   ROM pointer built with that opcode (BUFPNT at 0x40A7 got 0x00E8 instead
   of 0x42E8, stalling boot at `Memory Size`). Fixed with two byte writes.
2. **`CCF` did not complement carry** (2026-11-27 review): it copied the
   old carry instead of inverting it. The ROM's CHRGTR tail
   (`cp '0' / ccf / inc a / dec a / ret` at 0x1D8B) relies on the
   complement to classify a numeric character, so every expression
   evaluation (`PRINT 9`) ended in `?SN Error`. Root cause traced with a
   single-step trace to EVAL/FRMPRN at 0x252C-0x2335.
3. **`DAA` subtract branch** (2026-11-27 review): carry came from
   `c_in` only (should include the *original* A > 0x99) and H used
   `lo > 9` (should be `h_in and lo <= 5`). Now matches the openMSX
   reference table across all 2048 (A, N/H/C) combinations.
4. **`ADD HL,rp` preserved N** (2026-11-27 review): the real Z80 clears
   N. Matters to BASIC's FIN *10 chain (`ADD HL,HL` / `ADD HL,DE`).

Each fix has a regression check in `tests/test_z80_core.py`.

### Known issues / next (Stage 2)

- ZEXDOC/ZEXALL: harness ready and validated in chunks (`<adc,sbc>` group
  passes OK so far); a full pass takes hours in pure Python — use the
  checkpoints.
- Documented approximations to settle against trs80gp golden traces:
  R +2/instruction, `BIT (HL)` Y/X from the tested byte, INI/OUTI N-flag
  quirk.
- Video wait states are a flat +6 T penalty; exact M-cycle alignment
  deferred to the golden-log pass.

Next: Stage 2 — FDC (WD1793 at 1 MHz with the 1024 us watchdog), cassette,
and ROM BASIC fully functional (variables/math/string functions).

ROM note: `roms/model3.rom.b64` (Rev C) is private to this repo; it is for use
with the owner's real hardware.
