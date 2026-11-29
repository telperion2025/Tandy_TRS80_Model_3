# TRS-80 Model III Emulator — Design Specification

## 1. Purpose and scope

Build a from-scratch emulator of the Tandy Radio Shack **TRS-80 Model III** (1980), targeting **macOS and Linux**, that boots the real 14K Model III ROM into Level II BASIC, loads cassette and floppy software, and boots preserved TRSDOS 1.3 / LDOS 5.3 / NEWDOS/80 / DOSPLUS 3.5 to their native prompts and runs `DIR`.

Out of scope for v1: sound card extras, gate-level accuracy. The machine to emulate is the base Model III: Z80, 16–48K RAM, cassette, optional internal floppy.

**Family extension (2026-11-29):** the repo now also implements the **TRS-80 Model II** (port-I/O business machine, WD1791, 8" floppies, BIOS-on-disk) and the **TRS-80 Model IV / 4/4P/4D** (Model III superset: 4 MHz, 80×24, banked 128K, WD1770/1773, TRSDOS 6 and CP/M 3). Their specifications live at `docs/trs80-model-2/design-spec.md` and `docs/trs80-model-4/design-spec.md`; the Model 4 reuses the Model III layers directly, the Model II reuses only the CPU core and host tooling. Model II v2 and Model 4 M4-1/M4-2/M4-3/M4-4 are complete for their curated acceptance scopes.

**ROM and disk-image policy:** Preserved ROM dumps and system disks may be committed only as checksummed development references for boot and regression testing. They are not covered by the MIT license for original source code and are not offered for redistribution; the single repository rule, provenance tables and takedown contact are in `NOTICE`, the main README, `roms/README.md` and `disks/README.md`. The clean-room ROM/disk assets explicitly named in `NOTICE` are original MIT-covered code/assets and are preferred whenever preserved fidelity is not needed.

Synthetic ROM and system-disk reconstructions remain the preferred portable, redistributable alternative and a standing project goal; preserved originals are development references for validating historical fidelity under this policy.

Confidence marks, as per your emulator house style: **[C]** confirmed against sources, **[S]** stated in sources but re-verify against the manual during implementation, **[TBD]** open blocker.

## 2. Host machine model [C]

- Standalone (integrated box, one board) Z80 machine.
- CPU: Zilog Z80 (later units Z80A derated) at **2.0275 MHz**.
- RAM configurations: 4K / 16K factory, expandable to 48K onboard; a popular 50-pin edge expansion at the rear for further options.
- ROM: **14 KB** (ROM A 8K + ROM B 4K + ROM C 2K), mapped `0x0000–0x37FF`, containing Level II BASIC and the Model III bootstrap/loader. Verified ROM image: `roms/model3.rom.b64` (Rev C) [C].
- Video: 64×16 text, 1K video RAM at `0x3C00–0x3FFF`, bitmap-addressable; **128×48 block graphics** via 2×3 semigraphics cells (ASCII high codes 128–191).
- Storage: cassette (500 and 1500 baud) and optional internal 5.25" floppy (**WD1793** controller, 1 MHz clock, up to 4 drives).
- Ports: centronics line printer, RS-232 option. Sound is 1-bit via the cassette-aux line [S] — no internal speaker.

## 3. Memory map

| Range | Contents |
|---|---|
| `0x0000–0x37FF` | 14 KB system ROM (write-protected); `0x37E8`/`0x37E9` alias printer status |
| `0x3800–0x3BFF` | Keyboard matrix (8 rows selectable by address; see `reference-data.md` for the full keycap map) |
| `0x3C00–0x3FFF` | 1 KB video RAM (64×16 = 1024 bytes), writable |
| `0x4000–0xFFFF` | RAM: 4K/16K factory (first rows populated, jumper-selected), 48K fully populated [C per TRM map] |

I/O space (Z80 `IN`/`OUT`, low port byte decoded — **confirmed from the 1981 Technical Reference Manual, pp. 15, 20–22; see `port-tables.md` for the full bit-level reference**):

- `0xE0` read — interrupt status (RS-232 bits 6–4, I/O bus bit 3, RTC bit 2, 1500-baud cassette edge bits 1–0) [C]
- `0xE0` write — interrupt mask register [C]
- `0xE4` — NMI mask register (write) / NMI status (read): bit 7 FDC INT request, bit 6 Motor Time Out, bit 5 front-panel reset (read, 0 = true) [C]
- `0xE8–0xEB` — RS-232 UART registers (modem status, master reset, baud rate, control, Rx/Tx holding) [C]
- `0xEC` read — clear RTC interrupt; `0xEC` write — MOD OUT: DISWAIT (bit 5, raw latch name; 0 = no video waits, 1 = waits enabled), ENEXTIO (bit 4), ENALTSET (bit 3, alternate character set), MODSEL (bit 2, 32-char mode), CASMOTORON (bit 1) [C]
- `0xF0–0xF3` — disk: status/command, track, sector, data [C]
- `0xF4` — DRVSEL: density (bit 7, FM/MFM), wait-state gen, write precompensation, side select, drive select 4–1 (bits 3–0) [C]
- `0xF8` — line printer status (read: BUSY bit 7, OUTPAPER bit 6, UNIT SELECT bit 5, FAULT bit 4) and data (write); also memory-mapped at `0x37E8` [C]
- `0xFF` — cassette: bit 7 = 500-baud bit, bit 0 = 1500-baud bit, on read; reading `0xFF` clears the 1500-baud cassette interrupts (write: CASOUT, bits 1–0 cassette output level) [C]
- There is **no port `0xFE`** on the Model III; keyboard reads use memory address `0x3800–0x3BFF` only [C]
- The RTC supplies a maskable INT at **30 Hz on 60 Hz machines / 25 Hz on 50 Hz machines** (VDRV divided by 2, latched, cleared by a read of `0xEC`) [C]

## 4. Component design

### 4.1 Z80 core (`z80/core.py`)

- Full documented instruction set: all 252 opcodes plus `CB`, `ED`, `DD`, `FD`, `DDCB`, `FDCB` blocks.
- Undocumented behaviour that software depends on: **X and Y flags** (bits 3 and 5 of the flag register), `OUT (C), 0` emitting 0x00 (not 0xFF), `LD A,I/R` flag effects, `BIT n,(HL)` X/Y quirks (settled against trs80gp: WZ/MEMPTR bits 13/11). Break Mode III disk protections if these are faked [S].
- M-cycle-level timing: T-states are charged per M-cycle (opcode fetch 4+refresh, mem read/write 3, port 4), and the Z80 core exposes each memory WAIT-sample T-state to the bus. TRSDOS timing loops and copy-protected disk reads need believable timing; the Model III/4 buses now add raster-driven video WAIT states on top of that base. Model I and ZEX keep the plain no-wait bus. [C]
- Interrupts: maskable RTC INT at **30 Hz (60 Hz machines) / 25 Hz (50 Hz machines)** in interrupt mode 1, plus maskable cassette-edge and I/O-bus interrupts via the `0xE0` status/mask pair, and NMI from the FDC/Motor-Time-Out path programmed via port `0xE4`. Individual interrupts cleared by their documented strobes (RTC: read `0xEC`; cassette: read `0xFF`) [C].
- **Video wait states (must emulate)**: the hardware forces the CPU to WAIT on video-RAM access unless BLANK* is active (h/retrace, v/retrace, or the last 4 scan lines of each 12-line character block). Port `0xEC` bit 5 gates the generator (0 = disabled, 1 = enabled) despite the DISWAIT name; the field name is retained for save-state compatibility. The implementation uses per-access WAIT samples and gates on the h/v-retrace boundaries fitted from trs80gp 2.5.8; it does not separately model the character-generator blank lines. [C]
- Validation: ZEXDOC/ZEXALL full clean passes were observed with the optional
  `tools/zex_runner.py` (historical result; the GPL-2.0 binaries are not
  bundled). The repeatable gate is `tests/test_z80_core.py`, which locks in the
  flag behaviour settled earlier with optional trs80gp probes; an
  onzeboot/z80test golden-log runner is not shipped. [C]

### 4.2 Memory bus (`machine/bus.py`)

- 64K flat array with read/write hooks per region: ROM (writes ignored unless a debug config allows RAM at 0), keyboard rows (read-only), video RAM (plain RAM; display reads it), main RAM.
- Reads of unmapped/partial-RAM holes: return 0xFF [S].
- One memory trap at `0x37E8`/`0x37E9`, aliasing the line-printer status port `0xF8` (per manual: these two addresses are deleted from the ROMC* strobe) [C].

### 4.3 Video (`machine/video.py`)

- The Model III display is a character-cell grid: byte code points map to a 64-char ASCII subset plus 128 graphics cells, each graphics cell divided into 2×3 blocks by the individual bits (bit 0 = top-left, etc.) [C].
- Render 64×16 and the ROM's 32×16 (business/word processing) mode by scaling; the 32-char mode is MODSEL character-width doubling, not a second video RAM layout [C]. Stage 5 exposes this as `Video.screen_text_32()`; `screen_text()` stays 64-column so earlier assertions are unchanged.
- Output: a 640×240 black-and-white logical screen (64×16 cells, 10×15 px). The core has no separate Model III pixel framebuffer, so the Tk frontend draws the cell grid directly, including real semigraphics squots and MODSEL latching. No CRT timing emulation.
- Ship a code-point→index font table derived from the ROM or a clean redraw (avoid verbatim Tandy font data lifted from other emulators).

### 4.4 Keyboard (`machine/keyboard.py`)

- 8×8 key matrix strobed by KYBD* at `0x3800–0x3BFF`; full keycap↔(address,bit) map in `reference-data.md` (e.g. ENTER/CLEAR/BREAK/arrows/SPACE at `0x3840`, LEFT/RIGHT SHIFT, CONTROL, CAPS, F1–F3 at `0x3880`) [C]. No port `0xFE` on the Model III [C].
- Host frontend maps a host key event to (row, bit), so all 65 keys work incl. BREAK, four arrow keys, CLEAR. BREAK must deliver the ROM's expected key-matrix code and jump behaviour, not a hard CPU reset [S]. Stage 5 adds `typing_key()` for lowercase letters and the full supported shifted-punctuation set; the BASIC ROM still echoes keywords in upper case.

### 4.5 Cassette (`machine/cassette3.py`)

- Both ROM formats: 500 baud and 1500 baud (Model III fast tape) [C from TRM]. 500 baud: 250 µs output pulse, Model I-compatible read circuitry. 1500 baud: output squarewave varying **1320–2680 Hz** (data 01H → 1320 Hz, 02H → 2680 Hz per the TRM's 1500-baud write circuitry); input via zero-crossing detector feeding rising/falling-edge flip-flops, either of which can raise an INT (only one edge latch enabled at a time; reading port `0xFF` clears them) [C].
- Interface: load/save WAV (semi-realistic audio) and a fast "raw bit log" for QA. Stage 5 implements this in the shared `media/cassette_media.py`: mono 8-bit PCM WAV and CAS byte streams at 500/1500 baud, with machine-ready `in_transitions`. `CLOAD`, `CSAVE`, `SYSTEM` and software-tape titles must all work. Cassette motor controlled by CASMOTORON (port `0xEC` bit 1, relay); BASIC reads the tape through port `0xFF` (bit 7 = 500 baud, bit 0 = 1500 baud) [C].
- Leader/sync/header/block layouts documented in `reference-data.md`: 500-baud leader = 255 zero bytes + sync `0xA5`; 1500-baud = 256 × `0x55` + sync `0x7F`; BASIC/SYSTEM/EDTASM/Level-I block structures defined [CLOSED].

### 4.6 Floppy (`machine/fdc.py`, `machine/disk.py`)

- Disk controller is a **WD1793** at ports `0xF0–0xF3` (command/status, track, sector, data) with drive/density/side control at `0xF4`, plus edge-triggered NMI routing via port `0xE4` (INTRQ bit 7 enable/status, Motor Time Out bit 6). Clock 1 MHz, derived from CPU T-states with `TS_PER_CYCLE = 2.0275`; a hardware watchdog caps DRQ wait states at 1024 µs [C].
- Type I–IV commands are implemented: restore/seek/step with TRACK ZERO and INDEX status; sector read/write with DRQ, deleted DAM and CRC/error status; Read Address / Read Track / Write Track; Force Interrupt. Sector access is logical, with per-image interleave preserved from JV1/JV3/DMK headers.
- Image formats at the host boundary: `JV1` (Model I/III SS DOS order), `JV3` (2901 three-byte header block; per-sector density/side/DAM/size; data packed after the writeprot byte), and `DMK` [C]. `.DSK` is generic — `load_image()` fingerprints the content before choosing a parser.
- Fitting disk hardware is opt-in (`Model3(rom, fdc=True)` or `mount_disk()`). The diskless default keeps `0xF0–0xF3` floating at `0xFF`, which is what makes the ROM's `0x3492` probe jump to `Cass?`.

### 4.7 Other I/O

- Line printer: capture text to a host file for v1 (no host hardware printing);
  the Tk View menu shows the captured bytes as text and can save them.
- Cassette-aux sound [S]: with the cassette motor OFF, `0xFC`–`0xFF` data bits
  drive a 1-bit DAC using the Model I level table `{0:127, 1:254, 2:0, 3:127}`
  at 11,025 Hz. The Tk View menu monitors transitions and exports 8-bit PCM WAV.
- RS-232: the Model III's `0xE8–0xEB` window is decoded as an idle stub in
  `machine/bus.py` (no host PTY or UART loopback); the working TR1602 UART is
  implemented for the Model I Expansion Interface in `model1/ei.py`. Host-side
  Model III serial transfer remains out of scope; the old [TBD v2] marker is
  therefore closed as out of scope rather than pending work.
- Real-time-clock, clock chip interrupts: None in the base Model III. Timer exclusion — none.

### 4.8 Host frontends

IMPLEMENTED: a single `tkinter` window (`ui/tk_frontend.py`) drives all four
machines. The Tk-free `ui/frontend.py` controller owns boot, frame stepping,
key press/release, cassette import/export and save states; `ui/keymap.py`
derives SHIFT from the typed character; `ui/render.py` supplies the Model I
PPM raster cell geometry and Model III text/graphics helpers. Model III is
drawn from the 64×16 character grid with real `graphics_rows()` squots and
MODSEL latching (there is no separate Model III pixel framebuffer in the
core). A terminal/`curses` frontend is implemented in `ui/curses_frontend.py`;
the View menu already offers line-printer and cassette-aux sound panels.

## 5. Module architecture

```
z80/core.py       # shared Z80 core
machine/          # Model III/4 bus, video, keyboard, cassette, FDC, disk
model1/           # Model I bus, machine, cassette, FDC, disk and video
model2/           # Model II bus, machine, DMA, CTC, PIO, FDC and video
media/            # shared CAS/WAV conversion layer
ui/
  frontend.py     # Tk-free controller (boot, keys, tape, states)
  keymap.py  render.py
  tk_frontend.py  # Tk window
  curses_frontend.py  # terminal frontend
state.py          # strict JSON/base64 snapshots for all four machines
tools/            # acceptance runners, media generators and external probes
tests/  tests/golden/
roms/  disks/      # preserved and clean-room development assets
```

## 6. Implementation stages

1. **Stage 0 — Z80 core**: COMPLETE (`z80/core.py` + `tests/test_z80_core.py`). Historical optional-oracle runs of ZEXDOC/ZEXALL reached `Tests complete` and warm boot with zero CRC `ERROR` lines; the GPL-2.0 binaries are not bundled, so this is not a repeatable repository gate.
2. **Stage 1 — memory/ROM/video/keyboard**: COMPLETE. Real Rev C ROM boots to `READY`; line editor, `CLS`, `PRINT 9` and the interrupt-driven key scan work.
3. **Stage 2 — cassette**: COMPLETE. Real-ROM `CSAVE`→`CLOAD` round trips at both 1500 and 500 baud, with port/pulse-law unit tests.
4. **Stage 3 — BASIC regression**: COMPLETE 2026-11-28. Real-ROM expression/functions, FOR/NEXT, strings, `PEEK`/`POKE` of video RAM and all 64 graphics codes; see below.
5. **Stage 4 — floppy**: COMPLETE (2026-11-29). WD1793 at `0xF0–0xF3`, JV1/JV3/DMK content-fingerprinted images, real-ROM boot of a clean-room synthetic DOS sector at `0x4300` and a `DIR` command. `tests/test_model3_preserved_dos.py` also boots the committed preserved TRSDOS 1.3, LDOS 5.3.1, NEWDOS/80 2.0 and DOSPLUS 3.5 images through the real ROM and verifies native prompts plus `DIR`; see the Stage 4 validation section.
6. **Stage 5 — polish**: COMPLETE for cassette containers, save states, host keys and MODSEL rendering (2026-11-28). `media/cassette_media.py` round-trips CAS/WAV at 250/500/1500 baud; `state.py` provides explicit versioned snapshots; `typing_key()` covers lowercase and shifted punctuation; `Video.screen_text_32()` renders the MODSEL latch without changing `screen_text()`. The Model I trs80gp timing cross-check is complete (`docs/trs80-model-1/trs80gp-comparison.md`), including a targeted R-register probe that replaced the +2/instruction approximation with per-M1-fetch increments and a 64-case BIT probe that settled X/Y from WZ/MEMPTR; Model III video wait states are now cycle-driven: the Z80 core reports each memory M-cycle's WAIT-sample T-state and the bus holds VRAM accesses until BLANK*, fitted against trs80gp 2.5.8 bus traces (`tests/test_video_timing.py`), while sound/printer panels are now available in the Tk frontend.
7. **Stage 6 — host frontends**: COMPLETE (2026-11-28). One `tkinter` window supports the Model I and Model III via `ui/`, and the shared `FrontendController` now hosts all four family machines; it is Tk-free and acceptance-tested headlessly by `tests/test_stage6_frontend.py` (real-ROM boot, typing, CSAVE→CAS/WAV→CLOAD→LIST, MODSEL, save states, printer capture and cassette-aux WAV export on Models I and III). Model I uses its 384×192 dot raster; Model III draws the 64×16 grid with graphics squots. The `curses` frontend is implemented in `ui/curses_frontend.py` and tested by `tests/test_curses_frontend.py`; Model II is covered by `tests/test_model2_frontend.py`.

### Stage 3 validation (2026-11-28)

`tests/test_stage3_basic.py` boots the real Rev C ROM and drives the actual
BASIC interpreter (no Python reimplementation of the language):

- precedence and floating-point arithmetic (`2+3*4`, `(2+3)*4`, `10/4`),
  `INT`, `ABS`, `SQR` and `LEN`;
- a `FOR`/`NEXT` accumulator summing to 55, and string concatenation with
  `CHR$`;
- `POKE 15360,n` / `PRINT PEEK(15360)` proving `0x3C00` is CPU-visible
  video RAM;
- the Model III manual's 64-character graphics loop (`FOR I=128 TO 191:
  POKE 15360+I-128,I:NEXT I`), checked against `graphics_rows()` for every
  code. The documented bit layout is bit 0/1 = top pair, 2/3 = middle
  pair, 4/5 = bottom pair, so `0x80` is blank and `0xBF` is all six
  squares lit. [C per the Model III manual's graphics chapter]

`screen_text()` deliberately keeps graphics bytes blank so the Stage 1
tests still see a clean `READY\n>` prompt; the Stage 3 graphics check reads
video RAM and `graphics_rows()` instead. All seven test modules pass.

### Stage 4 validation (2026-11-28)

`tests/test_stage4_floppy.py` boots the **real Rev C ROM** with an opt-in
WD1793 and a synthetic double-density JV3 disk built by `machine/minidos.py`:

- diskless default unchanged: no FDC, `0xF0–0xF3` all `0xFF`, boot reaches
  `Cass?`;
- image fingerprinting: JV1, JV3 and DMK are all named `.DSK` but are
  identified from their bytes, and JV3 write-back preserves data and the
  deleted DAM flag;
- committed clean-room media: `disks/minidos-jv3.dsk` and
  `disks/minidos-dmk.dsk` are rebuilt by `tools/make_synthetic_disks.py`,
  fingerprinted from their bytes, and each boots through the real ROM to
  `MINIDOS` and answers `DIR` (DMK tracks use MFM pointer bit 15);
- register level: drive select/density at `0xF4`, restore and Step/Step In/
  Step Out with the track-update flag, INDEX/TRACK ZERO status, sector read
  into DRQ bytes, INTRQ after the last byte, active-low `0xE4` read, and a
  one-shot NMI edge consumed by the CPU; write sector, deleted-DAM write,
  Write Track/format terminated by Force Interrupt, the DRQ byte-time
  watchdog, and the `0xE4` motor-timeout source are checked too;
- end to end: the ROM restores drive 0 in MFM (`0xF4 = 0x81`), waits for
  index pulses, reads track 0 sector 1 into `0x4300` with two `INI`s per
  loop, installs `RETN` at the `0x4049` NMI vector and jumps to the sector;
  the clean-room boot sector prints `MINIDOS`, prompts and answers `DIR`
  through the real keyboard matrix.

The boot sector is original code assembled by `machine/minidos.py`, not a
copy of TRSDOS/LDOS/DOSPLUS. ROM and DOS disassemblies are behavioural
references only; preserved images are curated under the policy in section 1.
Preserved DOS boot and `DIR` acceptance is complete for TRSDOS 1.3, LDOS
5.3.1, NEWDOS/80 2.0 and DOSPLUS 3.5 via
`tests/test_model3_preserved_dos.py`. LDOS's paged directory output is
checked for file entries rather than prompt return; `COPY` is outside the
curated acceptance set. The preserved Model I TRSDOS 2.3 path is covered by
`tests/test_model1_trsdos.py` using the stock Level II ROM bootstrap.

## 7. Reference docs and remaining open items

Closed 2026-11-25 against the 1981 Technical Reference Manual (archive.org item `Model_III_Technical_Reference_Manual_1981_Tandy`): full I/O port and bit assignments, interrupt status/mask registers, NMI logic, RTC rate, video wait logic, cassette write data values. Extracted reference: `docs/trs80-model-3/port-tables.md` in this repo.

Remaining [TBD] — **all closed 2026-11-25**, details in `docs/trs80-model-3/reference-data.md`:

- Cassette leader/sync/header/block formats for BASIC, SYSTEM, EDTASM and Level I files, plus 500/1500-baud bit encodings [CLOSED].
- FDC chip identity: **WD1793** (1 MHz clock, 1024 µs wait watchdog, per the TRM controller-board section) [CLOSED].
- Keyboard matrix map: full keycap ↔ (address `0x3801–0x3880`, bit) table, including LEFT/RIGHT SHIFT, CONTROL, CAPS, F1–F3, BREAK [CLOSED].
- ROM version: **Rev C set** (ROM A 9639, ROM B 407C, ROM C 2EF8 — the Rev C chip that shipped in machines and is used by every major emulator; trs-80.com's 2B91 refers to an earlier ROM C revision). Verified dump committed at `roms/model3.rom.b64`; watch the `0x37E8`/`0x37E9` printer pass-through when dumping ROM C [CLOSED].
