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
- `tests/test_z80_core.py` — 74-check smoke suite: all pass.

**Stage 1 (Model III machine layer + ROM boot): COMPLETE.**

- `machine/bus.py` — memory map (14 K ROM, keyboard strobe 0x3800-0x3BFF,
  VRAM 0x3C00-0x3FFF with byte vs bit-7 graphics decode, 48 K RAM), I/O
  ports 0xE0-0xFF. Interrupt status port 0xE0 reads are **active low**
  (proved by the ROM's POLL dispatcher at 0x35C2, which branches on clear
  bits; idle bus reads 0xFF). FDC is stubbed as a floating bus (0xFF) so
  the cold-boot probe at 0x3492 falls through to `Cass?` exactly as a
  diskless machine does.
- `machine/video.py` — 64x16 text model, `screen_text()` for tests.
- `machine/keyboard.py` — 8x8 matrix with ghost-key synthesis; pressed
  keys read back as **set bits** (the Model III's read buffer inverts the
  open-collector matrix), verified against the ROM scan decode (KEYDWN at
  0x33F8, change-detect against the per-row rollover table at 0x4036).
- `machine/model3.py` — frame/timing loop: 2.0275 MHz, 40550 T/frame,
  RTC interrupt every 81100 T (25 Hz, 50 Hz machine), IM1 dispatch.
- `tests/test_stage1_boot.py` — boots the **real Rev C ROM** through
  `Cass?` -> `Memory Size?` -> `Radio Shack Model III Basic /
  (c) '80 Tandy / READY`, exercises the QINLIN line editor echo and a
  `CLS` round-trip. All pass. `python3 -m tests.test_stage1_boot`
- `tools/zex_runner.py` — ZEXDOC/ZEXALL harness (fake BDOS, flat 64 K),
  now with pickle checkpoints (`--save/--load`) so the multi-hour pure-
  Python passes can be run in chunks. Suites are public domain; fetch
  `zexdoc.com`/`zexall.com` from the `agn453/ZEXALL` GitHub repo.

### Stage 1 bugfix of note (Z80 core)

`LD (nn),HL` (and the IX/IY forms) passed the whole 16-bit value to a
single `bus.write()` call, which masks to 8 bits — the high byte was
silently dropped. This corrupted every ROM pointer built with that
opcode (e.g. BUFPNT at 0x40A7 received 0x00E8 instead of 0x42E8, sending
the line editor's buffer into ROM and stalling boot at `Memory Size`).
Fixed with two byte writes; caught by tracing BUFPNT writes during boot.

### Known issues / next (Stage 2)

- **Numeric expressions still fail**: `PRINT 9` at READY echoes fine but
  yields `?SN Error`; `CLS` and other no-argument statements execute
  correctly. This points at a remaining core bug on the numeric/FPA
  evaluation path (DAA or an undocumented flag), not at the editor or
  tokenizer.
- ZEXDOC/ZEXALL not yet run to completion (the harness is ready; a full
  pass takes hours in pure Python — use the checkpoints).
- Documented approximations to settle against trs80gp golden traces:
  R +2/instruction, `BIT (HL)` Y/X from the tested byte, INI/OUTI N-flag
  quirk, DAA H-flag details.

Next: Stage 2 — FDC (WD1793 at 1 MHz with the 1024 us watchdog), cassette,
and ROM BASIC fully functional (PRINT/variables/math).

ROM note: `roms/model3.rom.b64` (Rev C) is private to this repo; it is for use
with the owner's real hardware.
