# TRS-80 Model I Emulator — Design Specification

## 1. Purpose and scope

Extend this repository to also emulate the original **Tandy/Radio Shack TRS-80
Model I (1977)** — the silver-and-black keyboard unit sold as catalog 26-1001 —
reusing the Stage 0 Z80 core (`z80/`) unchanged. Target: macOS and Linux,
Python, same house conventions as the Model III (spec before code,
[C]/[S]/[TBD] confidence marks, detailed inline comments).

The headline target is the **1977 machine as shipped**: Z80, 4 KB Level I
BASIC ROM, 4 KB RAM, cassette, 64×16 monochrome video, no Expansion
Interface. The 12 KB Level II ROM (v1.3, 1978–79 upgrade) is supported as a
second ROM option because it is the software platform the Model I is best
remembered by.

Out of scope for v1: Expansion Interface (FDC/WD1771, RS-232, printer buffer,
clock/timer chip details beyond the interrupt source), lowercase kits,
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
- Storage: cassette (250/500 baud in Level I; 500/1500 baud in Level II) via
  port 0xFF [C]. No floppy without the Expansion Interface (out of scope v1).
- Sound: none in the base unit [C].

## 3. Memory map [C]

| Range | Contents |
|---|---|
| `0x0000–0x0FFF` | ROM (Level I) — or `0x0000–0x2FFF` ROM (Level II) |
| `0x1000–0x37DF` | unmapped in the base machine (reads 0xFF) [S per xtrs] |
| `0x37E0–0x37E3` | **Expansion Interface interrupt latch**: read = status (active HIGH, 1 = requesting), write = mask register. A read acknowledges and clears the timer bit [C per xtrs `trs_interrupt_latch_read`] |
| `0x37E4` | cassette unit select (write; bit 0 = cassette 2 — xtrs itself only implements unit 1 and errors on bit 0 set) [C per xtrs `trs_cassette_select`] |
| `0x37E8` | line printer: read status / write data (memory-mapped alias) [C per xtrs] |
| `0x37EC–0x37EF` | WD1771 FDC registers (Expansion Interface; stubbed, no controller → reads 0xFF) [C per xtrs, diskless base machine] |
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
TK(6,2) + `trs_interrupt.c` "NMIs (M3/4/4P only)"].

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
  - **Level I law** (measured 2026-11-27): same pulse shape, half-pulse
    222 T, zero-bit gap 6331 T → bit cell ≈ 3.8 ms (~250 baud); CSAVE
    takes no filename operand.
  - Verified end-to-end: Level II CSAVE captured → decoded (leader/A5/
    D3D3D3/'T'/program image byte-identical to RAM) → re-injected as tape
    input → CLOAD → LIST shows the program.  `tests/test_model1_cassette.py`.
- Everything else: unmapped; reads 0xFF (bus floats high), writes ignored
  [S per xtrs]. (The Expansion Interface UART/FDC ports arrive with the
  EI scope.)

## 5. Interrupts [C per xtrs `trs_interrupt.c`]

- One maskable source set in the EI latch: **timer bit 0x80** (the EI's
  40 Hz clock — `TIMER_HZ_1 = 40`; 44352 T-states at 1.774080 MHz), plus
  disk bit 0x40 (EI FDC INTRQ; stubbed low).
- Latch read (0x37E0–0x37E3) returns the latch **as-is, active high** —
  the opposite of the Model III's active-low status port — and
  acknowledges the timer bit. Mask write stores the enabled set; the INT
  line asserts while `latch & mask` is nonzero.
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

## 7. ROM images

`roms/model1_level1.rom.b64` — 4 KB Level I BASIC (1977).
`roms/model1_level2.rom.b64` — 12 KB Level II v1.3 (ROM A 8K + ROM B 4K).
Built from the RetroStack `TRS-80-Model-I-System-ROMs` preservation repo
(`rom_a_L1.bin` first 4K; `rom_a_L2_v13.bin` + `rom_b_L2_v13.bin`).
Level II md5 `6f0ac8179fa01cc44720da319ce12a92`, Level I md5
`1136f64e2c249848f956343862742e1e` [C, computed]. ROMs stay private to
this repo, for use with the owner's real hardware.

## 8. Stages

- **M1-1 (this stage)**: bus + keyboard + video + machine loop + Level I and
  Level II boot to READY, `PRINT 9` on both. ✔
- **M1-2**: cassette port hardware. ✔ COMPLETE 2026-11-27 (port law +
  pulse capture/injection + Level II CSAVE→CLOAD round trip + Level I
  250-baud law; remaining nicety: .cas/.wav container import-export, and
  Level I CLOAD round trip).
- **M1-3**: Expansion Interface: FDC (WD1771, JV1/DMK images, TRSDOS 2.3
  boot), RS-232, clock. [TBD]
- **M1-4**: video frame renderer (pixel-accurate 128×48 graphics), sound
  (cassette-aux), golden-log timing pass vs trs80gp. [TBD]
