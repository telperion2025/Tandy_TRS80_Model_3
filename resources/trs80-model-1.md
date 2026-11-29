# TRS-80 Model I — Curated Resources

Source collection for the Model I extension of the from-scratch TRS-80 emulator. Companion to this file: `docs/trs80-model-1/design-spec.md` (the design specification). Model III resources live in `resources/trs80-model-3.md`.

## Hardware documentation

- **Model I Technical Reference Manual (Level II, Radio Shack, 1979-1982 editions)** — the original hardware reference; memory map, keyboard matrix, cassette and expansion-interface detail. Scans circulate on archive.org and the trs-80.com documentation hub: ([trs-80.com docs hub](https://www.trs-80.com/sub-publications-manuals-technical.htm)). The exact scan is not pinned; behavioural details used here were settled against xtrs/trs80gp and the real ROMs.
- **Sams Computerfacts TRS-80 Model I** — schematic folds with signal-level detail (useful for the interrupt latch polarity and video shift-register path): ([archive.org search](https://archive.org/search?query=howard+sams+computerfacts+trs-80+model+I)). Exact item unpinned; not required for current acceptance.
- **Model I Service Manual (Radio Shack)** — board layouts and troubleshooting flowcharts: ([archive.org search](https://archive.org/search?query=trs-80+model+I+service+manual+radio+shack)). Exact item unpinned; not required for current acceptance.

## Source code oracles

- **xtrs (Tim Mann, later EtchedPixels/xtrs)** — the reference behaviour oracle used for the Model I port: clock 1.774080 MHz, 40 Hz timer interrupt (44352 T), interrupt latch at 0x37E0-0x37E3 (memory-mapped, active-high, read-acknowledges the timer bit, write = mask), keyboard rows 0x3800-0x3BFF OR-ed (NOT one-hot like Model III), printer 0x37E8, cassette select 0x37E4, FDC 0x37EC-0x37EF: ([GitHub](https://github.com/EtchedPixels/xtrs)).
- **trs80gp (George Phillips)** — timing-accuracy reference for the Model I; its video decode handles the two 64-glyph character-ROM halves the Level II ROM relies on. The 0xC0–0xFF aliasing question is **settled**: those codes are another copy of 0x80–0xBF per xtrs `trs_screen_write_char` (see `docs/trs80-model-1/design-spec.md` §2).

## ROM sources and disassemblies

- **kiwisincebirth/TRS-80-ROMS** — documented, buildable source for the official ROMs; the Level II keyboard driver (KBDDRV at 0x03E3, rlc c row walk 0x3801..0x3880 with change-detect against the rollover table at 0x4036) was confirmed from the MDL1REV4.Z80 listing: ([GitHub](https://github.com/kiwisincebirth/TRS-80-ROMS)).
- **RetroStack/TRS-80-Model-I-System-ROMs** — the ROM binaries this repo wraps (Option 2x64 pack: `rom_a_L1.bin` 4 K Level I; `rom_a_L2_v13.bin` + `rom_b_L2_v13.bin` = 12 K Level II v1.3): ([GitHub](https://github.com/RetroStack/TRS-80-Model-I-System-ROMs)).
- **trs-80.com Level I ROM disassembly** — line-by-line listing of the 4K
  ROM; CSAVE at `0F3BH`/`0F4BH`, write-byte `0FA9H` and write-bit `0FC5H`
  settle the 250-baud clock/data pulse law and the 128-zero + `A5` + big-
  endian address header: ([trs-80.com](http://trs-80.com/sub-disassem-rom-level-1.htm)).
- **trs-80.com tape/file structures** — Level I, Level II BASIC, SYSTEM and
  editor/assembler tape layouts: ([trs-80.com](https://www.trs-80.com/sub-tips-file-formats.htm)).
- **trs-80.com ROM hub** — ROM versions and checksums for the Model I: ([trs-80.com](https://www.trs-80.com/main-internal-rom-related.htm)).

## Design-spec blockers (closed)

1. Empty-socket reads use 0xFF per xtrs; the crystal division remains a
   documented [S] derivation while the 1.774080 MHz clock itself is [C].
2. Cassette containers are implemented in Stage 5 (`media/cassette_media.py`);
   250/500/1500-baud CAS/WAV round trips and real-ROM CLOAD from WAV are
   covered by `tests/test_stage5_media.py`.

Settled 2026-11-27: 0xC0-0xFF video aliasing (another copy of 0x80-0xBF, per xtrs `trs_screen_write_char`); BREAK as plain matrix key (6, bit 2), no NMI; 0x37E4 = cassette unit select (bit 0 = unit 2, per xtrs `trs_cassette_select`); the full cassette port 0xFF law (per xtrs `trs_io.c` + the Level II ROM source MDL1LEV2.Z80 — CTPULS/CASOUT/CWRTON/CSAVE/CTBIT/CLOAD, verified with a CSAVE→CLOAD round trip in this emulator).

Settled 2026-11-28: the Level I CSAVE→CLOAD→LIST round trip (128-zero leader, `A5`, big-endian `4200`/end addresses, verbatim program bytes, zero-sum checksum) against the Level I ROM disassembly; and BREAK at READY through both real ROMs (Level I reprints `READY`, Level II re-prompts with `>`, both abandon a partial line).

Settled 2026-11-28 (Stage 5): the shared CAS/WAV byte laws (FM clock/data pulse framing at 250/500 baud, 0x55 pilot + 0x7F marker + start-framed payload at 1500 baud) now round-trip through `media/cassette_media.py`, including ROM-driven CSAVE → WAV → CLOAD → LIST for Level I and Level II. The Model I MODSEL latch is exposed via `Video.screen_text_32()` without changing `screen_text()`.
