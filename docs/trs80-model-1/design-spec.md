# TRS-80 Model I Emulator — Design Specification

## 1. Purpose and scope

Extend this repository to also emulate the original **Tandy/Radio Shack TRS-80
Model I (1977)** — the silver-and-black keyboard unit sold as catalog 26-1001 —
reusing the Stage 0 Z80 core (`z80/`) unchanged. Target: macOS and Linux,
Python, same house conventions as the Model III (spec before code,
[C]/[S]/[TBD] confidence marks, detailed inline comments).

The headline target is the **1977 machine as shipped**: Z80, 4 KB Level I
BASIC ROM, 4 KB RAM, cassette, 64×16 monochrome video, no Expansion
Interface. The 12 KB Level II ROM (v1.3, 1982 upgrade) is supported as a
second ROM option because it is the software platform the Model I is best
remembered by.

The original base-machine scope is unchanged (diskless; no Expansion
Interface).  M1-3 adds an **optional** EI: WD1771 FDC (JV1/DMK), RS-232 and
a Tic-Toc-80/MSM5832 clock.  It is not fitted by default, so M1-1/M1-2
behaviour is preserved.  Still out of scope: printer buffer, lowercase kits,
Stringy Floppy, hi-res graphics boards, gate-level accuracy. [C]

## 2. Host machine model

- Standalone keyboard unit (the CRT and PSU live in a separate monitor case).
- CPU: Zilog Z80 at **1.774080 MHz** [C] (xtrs `CLOCK_MHZ_1 = 1.77408`; the
  crystal is a TV-related 14.31818 MHz-ish part divided by 8 — the exact
  derivation is [S], the frequency is [C]).
- ROM: **4 KB Level I** (1977, one TMS4732-style 4K part) **or 12 KB Level II**
  (ROM A 8K at `0x0000` + ROM B 4K at `0x2000`, i.e. `0x0000–0x2FFF`) [C].
  Both are supported: `load_rom()` accepts 4096 or 12288 bytes and the bus
  maps whatever it is given; unmapped ROM space reads 0xFF [S per xtrs].
- RAM: 4 KB stock 1977 (at `0x4000–0x4FFF`), 16 KB common, 48 KB maximum
  [C]. Default emulator RAM: 16 KB.
- Video: **64×16** text, 1 KB static video RAM at `0x3C00–0x3FFF`, no video
  wait states (discrete 2102 SRAMs, CPU-speed reads) [C].
- Character set: codes 0x00–0x1F block graphics, 0x20–0x7F text
  (uppercase only — no lowercase in hardware; lowercase kits were
  third-party mods), 0x80–0xBF the 64 2×3 block-graphics set,
  **0xC0–0xFF is another copy of 0x80–0xBF** (bit 7 addresses the
  graphics set, bit 6 is simply not decoded by the char-ROM wiring, so
  the top two quarters alias) [C per xtrs `trs_screen_write_char`:
  `if (trs_model == 1 && char_index >= 0xc0) char_index -= 0x40;` —
  settled 2026-11-27; previously [S] TBD vs trs80gp].
  The CG address itself is reconstructed by the Z30 gate
  (`bit6 = !(bit7 | bit5)`), since video RAM physically omits bit 6
  [C per xtrs `trs_memory.c`]; `cg_index()` in `model1/video.py` models
  it. The M1-4 renderer uses xtrs CG 1 (stock MCM6674-derived font with
  arrows) for the 384×192 dot raster and samples it into the 128×48
  logical squot grid.
- Storage: cassette (250/500 baud in Level I; 500/1500 baud in Level II) via
  port 0xFF [C]. No floppy without the Expansion Interface (out of scope v1).
- Sound: no dedicated sound chip in the base unit, but with the cassette
  motor OFF the port `0xFF` data bits drive a 1-bit DAC ("game sound"):
  levels `{0:127, 1:254, 2:0, 3:127}` at 11,025 Hz [C per xtrs
  `trs_cassette_out` / Model I technical manual].

## 3. Memory map [C]

| Range | Contents |
|---|---|
| `0x0000–0x0FFF` | ROM (Level I) — or `0x0000–0x2FFF` ROM (Level II) |
| `0x1000–0x37DB` | unmapped in the base machine (reads 0xFF) [S per xtrs] |
| `0x37DC–0x37DF` | optional Tic-Toc-80/MSM5832 clock (M1-3), mapped only when an EI with a clock card is fitted; otherwise reads 0xFF [C] |
| `0x37E0–0x37E3` | **EI interrupt latch**: read = status (active HIGH, 1 = requesting); a read acknowledges and clears the timer bit. The WRITE side is the **drive/side select latch** (`TRSDISK_SELECT`), not a mask register [C per xtrs `trs_interrupt_latch_read`, `trs_disk_select_write`] |
| `0x37E4` | cassette unit select (write; bit 0 = cassette 2 — xtrs itself only implements unit 1 and errors on bit 0 set) [C per xtrs `trs_cassette_select`] |
| `0x37E8` | line printer: read status / write data (memory-mapped alias) [C per xtrs] |
| `0x37EC–0x37EF` | WD1771 FDC: status/command, track, sector, data. With no EI fitted the window floats high (0xFF); with an EI but no disk the FDC reports NOT READY [C per xtrs `trs_disk.h`] |
| `0x3800–0x3BFF` | keyboard matrix (see below) |
| `0x3C00–0x3FFF` | 1 KB video RAM |
| `0x4000–0xFFFF` | RAM (4/16/48 KB) |

**Keyboard decode** (different from the Model III!) [C per xtrs
`kb_mem_value`]: the eight *low address bits* each select a matrix row —
row n is read by setting address bit n — and the returned byte is the
**OR of all selected rows**. A pressed key reads as a SET bit (same bit
sense as the Model III; the Model III added a 74LS155 one-of-eight decoder
and RSHIFT/CONTROL/F1–F3 in row 7). Row 7 (address bit 7, `0x3880`) is the
shift row; on the Model I both physical shift keys are (row 7, bit 0).

Matrix layout (row-select bit → key bit 1..128) [C per xtrs TK table,
cross-checked against the Level II scan at ROM 0x03E3]:

    3801  @ A B C D E F G
    3802  H I J K L M N O
    3804  P Q R S T U V W
    3808  X Y Z [ \ ] ^ _   (brackets and friends are not on the keycaps)
    3810  0 1 2 3 4 5 6 7
    3820  8 9 : ; , - . /
    3840  ENTER CLEAR BREAK UP DOWN LEFT RIGHT SPACE
    3880  LSHIFT (both shifts)

The Level II ROM scan (`KBDDRV` at 0x03E3) walks `0x3801, 0x3802, 0x3804,
… 0x3880` (`rlc c / jp p`), compares each row against the rollover table at
0x4036 and detects *changes* — the same change-detect + debounce scheme as
the Model III, so scripted keys must be held across a poll [C].

**BREAK** is a plain matrix key at (6, bit 2): the Model I has no dedicated
BREAK hardware path — NMIs exist only on the Model III/4, and the EI latch
carries only the timer and disk bits, so the ROMs must poll BREAK via the
matrix scan. Settled 2026-11-27 [C per xtrs `trs_keyboard.c` TK_Break =
TK(6,2) + `trs_interrupt.c` "NMIs (M3/4/4P only)"]. At READY the real
ROMs consume it through that polled scan (settled 2026-11-28): Level I
prints a newline and a fresh `READY` prompt; Level II prints only a
fresh `>` prompt; both abandon a partially typed line and print no error.
`tests/test_model1_boot.py::test_break_at_ready` [C].

## 4. I/O ports (Z80 IN/OUT, low port byte decoded)

- `0xFF` — **cassette port** (implemented in `model1/cassette.py`; the port
  is NOT memory-mapped on the Model I, unlike the 0x37E0-0x37EF block):
  [C per xtrs trs_io.c `trs_io_out`/`trs_io_in` + Level II ROM source
  MDL1LEV2.Z80, verified end-to-end 2026-11-27]
  - **OUT**: bit 3 = screen-mode select latch (64/32-char; recorded only),
    bit 2 = cassette motor (the remote relay), bits 1-0 = cassette data.
    The ROM drives it via the CAST shadow byte (CTCHG at 0x0221:
    `A = (CAST & 0xFC) | data`).
  - **IN**: `(modesel ? 0x7F : 0x3F) | flipflop` — bit 7 is the
    zero-crossing-detector FLIPFLOP (set by a tape transition, cleared by
    an unchanged-level OUT, i.e. the ROM read loop's reset), bit 6 echoes
    the mode latch, bits 5-0 are ones.  Idle (no tape) reads 0x3F/0x7F.
  - **Write pulse law** (CTPULS at 0x01D9, CASOUT at 0x0264): one pulse =
    data 1 → data 2 → data 0, consecutive events 227 T apart, then a
    ~3.1 ms gap; **bit 0 = one pulse, bit 1 = two pulses back-to-back**
    (pair gap ~1325 T), MSB first.  Bit cell ≈ 3.7-4 ms → the nominal
    "500 baud".  Leader = 255 × 0x00 then 0xA5 sync (CWRTON at 0x0284);
    CSAVE then writes `D3 D3 D3` + the first filename char + the program
    image TXTTAB..VARTAB (CSAVE at 0x2BF5).
  - **Read pulse law** (CTBIT at 0x0241): poll IN bit 7 until a
    transition, delay ~700 µs, OUT constant level to reset the flipflop,
    delay ~975 µs, IN again: second pulse in the window = 1 bit.
  - **Level I law** (measured 2026-11-27/28): same pulse shape, half-pulse
    222 T, zero-bit gap 6331 T → bit cell ≈ 3.8 ms (~250 baud); CSAVE
    takes no filename operand.  Per the Level I ROM disassembly
    (CSAVE 0F3BH → 0F4BH → write-byte 0FA9H → write-bit 0FC5H), every bit
    has a clock pulse, a `1` adds a second pulse ~3412 T later, and a `0`
    adds a 256-iteration delay.  The file is 128 × `00`, `A5`, start MSB/
    LSB (`42 00` for BASIC), end MSB/LSB, verbatim bytes from 0x4200 to
    end, then a checksum whose sum with the data is zero. [C]
  - Verified end-to-end for both ROMs: CSAVE captured → decoded →
    re-injected as tape input → CLOAD → LIST shows the program.
    `tests/test_model1_cassette.py`.
- `0xE0` — emulator-only interrupt mask convenience. A real Model I has no
  interrupt mask register; the INT line is asserted whenever the active-high
  latch is nonzero (xtrs does this). Default 0xFF so the unmodified ROMs see
  the timer interrupt. Writes to memory `0x37E0-3` are drive/side select,
  **not** mask writes.
- `0xE8–0xEB` — optional EI RS-232 (TR1602-style): E8 modem status / master
  reset, E9 DIP switches / baud, EA status / line control, EB data. With no
  EI fitted the ports float high. [C per xtrs `trs_uart.h`]
- Everything else: unmapped; reads 0xFF (bus floats high), writes ignored
  [S per xtrs].

## 5. Interrupts [C per xtrs `trs_interrupt.c`]

- Two sources in the EI latch: **timer bit 0x80** (the EI's 40 Hz clock —
  `TIMER_HZ_1 = 40`; 44352 T-states at 1.774080 MHz) and **disk bit 0x40**
  (WD1771 INTRQ). With no EI the timer latch is still emulated for M1-1
  compatibility, but the disk bit stays low.
- Latch read (0x37E0–0x37E3) returns the latch **as-is, active high** —
  the opposite of the Model III's active-low status port — and
  acknowledges the timer bit. A real Model I has no mask register; this
  emulator's convenience mask is written at port `0xE0`, and the INT line
  asserts while `latch & mask` is nonzero.
- NMI: the reset button only (SYSRES*); not modelled in v1.
- Level I BASIC runs with interrupts disabled; Level II enables the
  timer (mask 0x80) to drive TIME$. Both boot paths verified in tests.

## 6. Boot targets (acceptance)

1. **Level I (1977)**: cold start → RAM scan → `READY` and the block cursor,
   no memory-size prompt (Level I always uses all fitted RAM). `PRINT 9`
   evaluates. Errors print `WHAT?`/`SORRY` [C per ROM strings].
2. **Level II**: cold start → `MEM SIZE?` → ENTER → `R/S L2 BASIC` →
   `READY`. `PRINT 9` evaluates through the same EVAL/FRMEVL path validated
   on the Model III [C: the v1.3 ROM shares the Microsoft Level II lineage;
   banner and prompt strings verified in the ROM image].
3. **Optional EI disk boot (M1-3)**: with an EI fitted and a mounted JV1/DMK
   image, the stock 12K Level II ROM bootstrap reads the boot sector through
   the WD1771 register window and hands control to it. The committed
   preserved TRSDOS 2.3 disk reaches `TRSDOS - DISK OPERATING SYSTEM - VER
   2.3`, `DOS READY` and a working `DIR` in `tests/test_model1_trsdos.py`; no
   separate EI boot ROM is needed on that path. Hardware-level acceptance is
   covered by `tests/test_model1_ei.py` with synthetic images.

## 6a. M1-3 Expansion Interface implementation

- **Fit state**: `Model1(rom, ei=True)` or `bus.attach_expansion_interface()`
  installs the FDC, optional UART and optional clock. `bus.mount_disk()`
  auto-attaches the EI. The default remains a diskless Model I.
- **FDC**: `model1/fdc.py` implements the WD1771 Type I–IV commands at
  `0x37EC-0x37EF`: restore/seek/step, read/write sector, read address,
  read/write track and force interrupt; INTRQ maps to latch bit 0x40. Drive
  select at `0x37E0-3` follows xtrs (`TRSDISK_SELECT`, bit 3 shared with side
  select), and the 1 MHz FDC clock is phase-accumulated from the 1.774080 MHz
  CPU T-states in `Model1.step()`.
- **Images**: `model1/disk.py` reads/writes JV1 and DMK. JV1 uses 10×256-byte
  sectors with the xtrs physical interleave reported by Read Address;
  DMK's `tracklen` includes its 128-byte IDAM table, FM bytes are stored
  twice unless flag 0x40/0x80 is set, and ID/data CRCs are checked.
- **UART/clock**: `model1/ei.py` implements the TR1602 register set at ports
  `0xE8-0xEB` and MSM5832 BCD time/date registers at `0x37DC-0x37DF`, with
  host-side RX/TX FIFOs and deterministic wall-clock injection for tests.
- **Status**: hardware, synthetic-image and preserved TRSDOS 2.3 boot
  acceptance all pass (see §6 item 3). `model1/fdc.py` reports bit 2 as TRACK
  ZERO only for Type I/IV commands; Type II/III use the same bit for LOST
  DATA. Reporting TRACK ZERO unconditionally made TRSDOS 2.3 abort while
  reading track 0.

## 7. ROM images

`roms/model1_level1.rom.b64` — 4 KB Level I BASIC (1977).
`roms/model1_level2.rom.b64` — 12 KB Level II v1.3 (ROM A 8K + ROM B 4K).
Built from the RetroStack `TRS-80-Model-I-System-ROMs` preservation repo
(`rom_a_L1.bin` first 4K; `rom_a_L2_v13.bin` + `rom_b_L2_v13.bin`).
Level II md5 `6f0ac8179fa01cc44720da319ce12a92`, Level I md5
`1136f64e2c249848f956343862742e1e` [C, computed]. These preserved dumps are
committed only as checksummed development references under `NOTICE`; the MIT
license covers original code and the clean-room assets named there, not these
images.

## 8. Stages

- **M1-1**: bus + keyboard + video + machine loop + Level I and
  Level II boot to READY, `PRINT 9` on both. ✔
- **M1-2**: cassette port hardware. ✔ COMPLETE 2026-11-28 (port law +
  pulse capture/injection + Level II *and* Level I CSAVE→CLOAD round trips).
  Stage 5 adds `.cas`/`.wav` container import/export via the shared
  `media/cassette_media.py` layer.
- **M1-3**: Expansion Interface: FDC (WD1771 Type I-IV, JV1/DMK images),
  RS-232 and clock. ✔ COMPLETE 2026-11-29. `tests/test_model1_ei.py` covers
  the hardware/register level; `tests/test_model1_trsdos.py` boots the
  committed preserved TRSDOS 2.3 disk to `DOS READY` and runs `DIR` through
  the stock Level II ROM.
- **M1-4**: video frame renderer, cassette-aux sound, golden timing log.
  ✔ COMPLETE 2026-11-28 as an internal golden baseline: `font_data.py`
  (xtrs CG 1 with retained copyright notice), `video.py` (`cg_index`,
  128×48 squots and 384×192 dot rasters), `cassette.py` (motor-off 1-bit
  DAC with T-stamped PCM/events), `tools/timing_log.py` and
  `tests/golden/model1_timing.json` (boot → `READY` → `PRINT 9` → `9`
  → `READY` for both real ROMs), and `tests/test_model1_polish.py`.
  External trs80gp 2.5.8 bus traces were captured and compared: 227,651
  consecutive boot/READY instructions match cycle-for-cycle, as do all eight
  keyboard-character blocks of `PRINT 9`. See `trs80gp-comparison.md` and
  `tools/compare_trs80gp_trace.py`. A targeted R-readback probe
  (`tools/r_register_probe.py`) settled R as +1 per opcode-byte fetch (+2
  for prefixes and block repeats) and corrected the ED 47/4F/57/5F mapping;
  A follow-up BIT probe (`tools/bit_flags_probe.py`, 64 exact trs80gp cases)
  settled X/Y: register BIT reads the operand byte, memory BIT reads
  WZ/MEMPTR bits 13/11, and trs80gp leaves WZ unchanged for non-repeating
  block ops and every IN/OUT form.
- **Stage 5**: polish. ✔ COMPLETE 2026-11-28 for `.cas`/`.wav` containers,
  MODSEL 32-column rendering, explicit versioned save states and host-key
  coverage (lowercase + shifted punctuation) on both models.
  `tests/test_stage5_media.py` proves four container round trips and real-ROM
  CSAVE → WAV → CLOAD → LIST for Level I and Level II;
  `tests/test_stage5_polish.py` covers keys, MODSEL and snapshots. The
  trs80gp timing cross-check is recorded in `trs80gp-comparison.md`.
- **Stage 6**: Tkinter host frontend. ✔ COMPLETE 2026-11-28. The shared `ui/`
  frontend drives both models; Model I uses its real 384×192 dot raster via
  `PhotoImage`, and `ui/keymap.py` derives SHIFT from the typed character.
  `tests/test_stage6_frontend.py` boots the real Level II ROM headlessly and
  proves host typing, CSAVE → CAS → CLOAD → LIST, printer/sound capture and
  save-state restore.
  Launch with `python3 -m ui.tk_frontend --model m1 --level level1|level2`.
