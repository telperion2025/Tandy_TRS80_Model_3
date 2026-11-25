# TRS-80 Model III — Reference Data

Closes the four remaining design-spec [TBD]s. Sources: 1981 Technical Reference Manual (TRM, archive.org item `Model_III_Technical_Reference_Manual_1981_Tandy`), lkesteloot/trs80 `trs80-cassette` package docs, kiwisincebirth/TRS-80-ROMS, and Ira Goldklang's trs-80.com (via the Wayback Machine).

## 1. Cassette leader/header/block formats [CLOSED]

### Bit encodings (lkesteloot/trs80-cassette)

**Low-speed, 500 baud (FM, Level II):** each bit = 2 pulses of 1 ms each; first pulse is the clock (always present), second is data (present = 1 bit, absent = 0). Pulse shape 125 µs +, 125 µs −, 750 µs neutral. Bytes MSB-first. **Header: ~2040 zero bits (255 zero bytes) followed by sync byte `0xA5`.** ~1 ms pause between header and program; ROM read code is permissive on clock-pulse timing.

**High-speed, 1500 baud (Model III, FSK):** each bit = 1 cycle of a squarewave; 0 bit = 1320 Hz cycle (768 T-states @ 2.0275 MHz), 1 bit = 2680 Hz (1536 T-states). Precise timing: start bit ~903–1007 T high + 765 low (1777 total); zero bit 771 high + 765 low; one bit 378 high + 381 low. Bytes MSB-first, each preceded by a 0-valued start bit. **Header: 256 × `0x55` then sync byte `0x7F`.**

### File formats (trs-80.com tape-structure tables)

| Format | After leader (500 baud: 256 zeros + A5) |
|---|---|
| BASIC file | `D3 D3 D3` header bytes, 1-char filename in ASCII, then tokenized lines: ptr-lsb,ptr-msb, line#-lsb,msb, line bytes, `00` end-of-line; file ends `00 00` |
| SYSTEM file | `55` header byte, 6-char ASCII filename; then per block: `3C` data-header, length byte (`00` = 256), load-address lsb,msb, data, checksum (data + load address); repeat 3C→checksum per block; end `78`, then entry-point lsb,msb |
| Editor/Assembler source | `D3` header byte, 6-char filename, then per line: 5 ASCII line-number digits (bit 7 set), `20` data-header, source line (≤128 bytes), `0D` end-of-line; end-of-file `1A` |
| Level I tape | leader + `A5` sync, then start addr msb,lsb, end addr msb,lsb (big-endian addresses!), data, checksum byte (data + checksum = 0; checksum loads into RAM after data) |

BASIC programs on tape always have `D3 D3 D3` as the first three bytes (also the CAS-file in-memory signature used by trs80 tooling).

## 2. FDC chip identity [CLOSED]

**WD1793**, named explicitly in the TRM Floppy Controller Board section (p. 59ff):

- 4 MHz crystal oscillator ÷2 → 2 MHz and ÷2 again → **1 MHz clock drives the 1793** and the watchdog counter.
- **Watchdog timer**: a 12-bit counter (1 MHz clock) limits any CPU wait state to 1024 µs even if the FDC fails to produce DRQ/INTRQ.
- Two disk buses: J4 internal drives, J1 external; a quad 2-to-1 selector (U22, EXTSEL*) routes either set to the 1793. Drives 2/3 select external.
- Selecting any drive asserts head-load/ready immediately (no drive-specific READY signal).
- Read/write data pulses shaped by one-shots to ~450 ns.
- Supports up to four 5.25" drives (two internal, two external); density control via DRVSEL port `0xF4` bit 7 (FM*/MFM) matches the 1793's capability.
- NMI routing per port `0xE4`: bit 7 = INTRQ, bit 6 = Motor Time Out.

Design impact: implement a WD1793-accurate core (not 1771/1791); DMK flux images for copy protection remain valid for 1793 FM/MFM.

## 3. Keyboard matrix map [CLOSED]

Model III keyboard matrix, from trs-80.com's keyboard-map table (decimal addresses; hex = decimal − 14336 + 0x3800, i.e. 14337 = `0x3801`; the base address `14336` = `0x3800` reads the row-address ladder). Bit values 1/2/4/8/16/32/64/128:

| Address (dec / hex) | bit=1 | 2 | 4 | 8 | 16 | 32 | 64 | 128 |
|---|---|---|---|---|---|---|---|---|
| 14337 / 3801 | @ | A | B | C | D | E | F | G |
| 14338 / 3802 | H | I | J | K | L | M | N | O |
| 14340 / 3804 | P | Q | R | S | T | U | V | W |
| 14344 / 3808 | X | Y | Z | – | – | – | – | – |
| 14352 / 3810 | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
| 14368 / 3820 | 8 | 9 | : | ; | , | − | . | / |
| 14400 / 3840 | ENTER | CLEAR | BREAK | ↑ | ↓ | ← | → | SPACE |
| 14464 / 3880 | LEFT SHIFT | RIGHT SHIFT | CONTROL | CAPS | F1 | F2 | F3 | – |

Notes:
- Model III shift handling differs from Model I: **left shift = bit 0 (value 1), right shift = value 2**, both at 14464.
- Multiple simultaneous keys read back as the sum of their bit values (no full N-key rollover); trs80gp documents a genuine **4th-key ghosting** artefact of this matrix worth emulating for authenticity (e.g. F+G+O ghosting N).
- BREAK is bit 3 (value 8) at address 3840H; useable in machine-language tests but intercepted by the ROM in BASIC.

## 4. ROM version to standardise on [CLOSED — verified dump in this repo]

The standard Model III Level II ROM set is **revision C (V3, 1981)**. Per kiwisincebirth/TRS-80-ROMS's rebuild-from-source project, cross-checked against trs-80.com's checksum page:

| ROM | Range | Size | Tandy part | Checksum |
|---|---|---|---|---|
| ROM A | 0x0000–0x1FFF | 8K | 8041364 | **9639** |
| ROM B | 0x2000–0x2FFF | 4K | 8040332 | **407C** |
| ROM C | 0x3000–0x37FF | 2K | 8040316B | **2EF8** (V3 – Rev C – 1981) |

- The full 14,336-byte image is stored in this repo at `roms/model3.rom.b64` (base64; decode with `base64 -d`) and verified: **md5 `ecd0a5a83fca19ea860fe565fad4b061`, sha256 `beeb3741175a8b8706cc384d5b2534ebf32e383662864054e5a0ce4d861a43bb`**. ROM A and ROM B match the official Tandy checksums exactly; ROM C matches Rev C's 2EF8 (checksum computed with the two aliased bytes zeroed).
- trs-80.com's official-combination list shows ROM C `2B91`; that refers to an earlier ROM C revision than the Rev C chip that circulated in machines and is used by every major emulator (trs80gp/xtrs/sdltrs). We standardise on Rev C.
- Network III variants (ROM C 2764 / 676A) — reject for v1.
- **ROM C quirk**: locations `0x37E8`/`0x37E9` are printer pass-throughs (deleted from the ROMC* strobe), not ROM — a naive PEEK-dump of ROM C returns the printer-status byte there; the dump in `roms/` carries `0xFF 0xFF` at those offsets, as every circulating dump does. Emulator's ROM-dump debug command must account for this alias.
- The two independently sourced copies compared (dmkeil trs80-62.zip `model3.rom` and kiwisincebirth `Model3-RevC-2EF8.bin`) are byte-identical.
- kiwisincebirth/TRS-80-ROMS provides documented, buildable ROM source (`MDL3LEV2.Z80`) with optional patches (FASTMEM, FreHD boot, Level-1 autocomplete, ROM bug-fixes 5/8/28/30/40) — useful as an oracle for ROM behaviour, but we boot the genuine binary above.
