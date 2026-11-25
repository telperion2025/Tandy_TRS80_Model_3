name: "trs80-model3-design-spec"
title: "TRS-80 Model III Emulator — Design Specification"
type: "text/markdown"
---

# TRS-80 Model III Emulator — Design Specification

## 1. Purpose and scope

Build a from-scratch emulator of the Tandy Radio Shack **TRS-80 Model III** (1980), targeting **macOS and Linux**, that boots the real 14K Model III ROM into Level II BASIC, loads cassette and floppy software, and passes stock TRSDOS 1.3 / LDOS 5.3 / NEWDOS/80.

Out of scope for v1: Model 4 mode (80-column / CP/M), sound card extras, gate-level accuracy. The machine to emulate is the base Model III: Z80, 16–48K RAM, cassette, optional internal floppy.

Confidence marks, as per your emulator house style: **[C]** confirmed against sources, **[S]** stated in sources but re-verify against the manual during implementation, **[TBD]** open blocker.

## 2. Host machine model [C]

- Standalone (integrated box, one board) Z80 machine.
- CPU: Zilog Z80 (later units Z80A derated) at **2.0275 MHz**.
- RAM configurations: 4K / 16K factory, expandable to 48K onboard; a popular 50-pin edge expansion at the rear for further options.
- ROM: **14 KB**, mapped `0x0000–0x37FF`, containing Level II BASIC and the Model III bootstrap/loader.
- Video: 64×16 text, 1K video RAM at `0x3C00–0x3FFF`, bitmap-addressable; **128×48 block graphics** via 2×3 semigraphics cells (ASCII high codes 128–191).
- Storage: cassette (500 and 1500 baud) and optional internal 5.25" floppy (WD1771-class controller, up to 4 drives, 35-track single-density ~85K/disk).
- Ports: centronics line printer, RS-232 option. Sound is 1-bit via the cassette-aux line [S] — no internal speaker.

## 3. Memory map

| Range | Contents |
|---|---|
| `0x0000–0x37FF` | 14 KB system ROM (write-protected) |
| `0x3800–0x38FF` (mirror to `0x3BFF`) | Keyboard matrix: 8 rows selectable by low 3 bits; a 16-bit read returns the selected row plus a latch byte [S] |
| `0x3C00–0x3FFF` | 1 KB video RAM (64×16 = 1024 bytes), writable |
| `0x4000–0x37FF+n` | Expansion gap: on 16K machines RAM fills from a fixed base; full 48K machine has RAM `0x4000–0xFFFF` minus mapped I/O gadgets below `0x4000` [C for 48K, S for partial-RAM layouts] |

I/O space (Z80 `IN`/`OUT`, low port byte decoded):

- `0xF0` — interrupt latch / command select; `0xF1` — data register for floppy, printer status, RS-232, cassette motor [S].
- `0xFE` — keyboard row select (mirrors the `0x3800` memory select bits) [S].
- `0xFF` — cassette data bit and cassette-aux audio bit [S].
- Exact port assignments and the Model III "mask" register at `0x37E0` (video/keyboard bank behaviour of the III vs Model I) are manual-verification items [TBD].

## 4. Component design

### 4.1 Z80 core (`z80.py`)

- Full documented instruction set: all 252 opcodes plus `CB`, `ED`, `DD`, `FD`, `DDCB`, `FDCB` blocks.
- Undocumented behaviour that software depends on: **X and Y flags** (bits 3 and 5 of the flag register), `OUT (C), 0` emitting 0x00 (not 0xFF), `LD A,I/R` flag effects, `BIT n,(HL)` X/Y quirks. Break Mode III disk protections if these are faked [S].
- M-cycle-level timing: implement T-states per M-cycle (opcode fetch 4+ refresh, mem read/write 3, port 4) rather than flat cycle counts. TRSDOS timing loops and copy-protected disk reads need believable timing; full bus-accuracy is NOT required for v1 [C].
- Interrupts: maskable INT at the video vertical-sync derived rate (Model III ~30 Hz [S]) in interrupt mode 1 from the ROM vector; NMI line exists on the expansion bus. Interrupt acknowledge clears latch `0xF0` [S].
- Validation: run the ZEXDOC/ZEXALL instruction exercisers plus a golden-log test comparing against a reference core (e.g. onzeboot/z80test vectors) [C].

### 4.2 Memory bus (`memory.py`)

- 64K flat array with read/write hooks per region: ROM (writes ignored unless a debug config allows RAM at 0), keyboard rows (read-only), video RAM (plain RAM; display reads it), main RAM.
- Reads of unmapped/partial-RAM holes: return 0xFF [S].
- One memory trap table, keyed by the odd `0x37Ex` gadget addresses once fully documented [TBD].

### 4.3 Video (`video.py`)

- The Model III display is a character-cell grid: byte code points map to a 64-char ASCII subset plus 128 graphics cells, each graphics cell divided into 2×3 blocks by the individual bits (bit 0 = top-left, etc.) [C].
- Render 64×16 and the ROM's 32×16 (business/word processing) mode by scaling; the 32-char mode is a character-width pairing thing, not a second video RAM layout [S].
- Output: a 640×240 black-and-white framebuffer, blitted at 60 fps by the host frontend. No CRT timing emulation; re-render only dirty video-RAM bytes.
- The Model III has electron toroid glyphs; ship a code-point→index font table derived from the ROM or a clean redraw you make (avoid verbatim Tandy font data lifted from other emulators).

### 4.4 Keyboard (`keyboard.py`)

- 8 rows via selected bits of `0x3800` or port `0xFE`; 16-bit read returns the complemented/negated row byte plus a latch byte holding the most recently pressed row [S].
- Host frontend maps a host key event to (row, bit), so all 65 keys work incl. BREAK, four arrow keys, CLEAR. BREAK must deliver the ROM's expected key matrix + a few ROM entry behaviour, not a hard CPU reset [S].

### 4.5 Cassette (`cassette.py`)

- Both ROM formats: 500 baud Level II system, 1500 baud system (faster "Model III high speed") [S]. Bit encoding: cycles of 2024 / 4050 Hz audio tones; leader bit patterns, sync bytes, header (filename, type, load address) — implement per the published format [S].
- Interface: load/save WAV (semi-realistic audio) and a fast "raw bit log" for QA. `CLOAD`, `CSAVE`, `SYSTEM` and software-tape titles must all work. Cassette motor control via the latch; BASIC reads the tape through the cassette bit of `0xFF` [S].

### 4.6 Floppy (`floppy.py`)

- WD1771-based controller [S]: command/status/data-track registers via the `0xF0`/`0xF1` pair, driven by the ROM's 3-shape "disk ROM" or by TRSDOS's own driver.
- Events: single-density FM encoding, 35 tracks × 10 sectors × 256 bytes; sector reads/writes, plus track stepping. Needed v2 minimum: sector-level access; a later DMK-style flux image can be added if disk-copy protection matters.
- Image formats at the host boundary: `JV1` (Model I/III SS DOS order), `JV3`, and `DMK` [C].

### 4.7 Other I/O

- Line printer: capture text to a host file for v1 (no host hardware printing).
- RS-232: bit-banged, speak to a PTY at the host — later item, stub v1 [TBD v2].
- Real-time-clock, clock chip interrupts: None in the base Model III. Timer exclusion — none.

### 4.8 Host frontends

A terminal/`curses` frontend for Linux and macOS for v0, a `pygame`/`tkinter` window for v1 with `cassette-aux` audio toggle, matching your existing Python stack.

## 5. Module architecture

```
z80/            # CPU core package
  z80.py  ops.py  tstates.py  run_tests
trs80/
  bus.py        # memory + I/O trap routing, components' tick
  video.py  keyboard.py  cassette.py  floppy.py  printer.py
  machine.py    # unit assembly, containing all break/reset hooks
frontends/
  tui.py  window.py   # curses, then Tk/pygame
cli.py          # boot, mount disk, convert WAV, disassemble
tests/  assets/
```

## 6. Implementation stages

1. **Stage 0 — Z80 core**, validated with ZEXDOC/ZEXALL. No machine attached.
2. **Stage 1 — memory/ROM/video/keyboard**: real ROM boots to `READY`. Marker: full Level II BASIC prompt, basic typewriter loop and video RAM behaviour correct.
3. **Stage 2 — cassette**: `CLOAD` a real software tape, `CSAVE` round-trips.
4. **Stage 3 — BASIC regression**: run known-compute programs incl. 64-char graphics test, byte-peek/poke `POKE 15360`.
5. **Stage 4 — floppy**: TRSDOS 1.3 boot from a JV1 image, `DIR`, `COPY`; then LDOS 5.3, NEWDOS/80.
6. **Stage 5 — polish**: sound via aux line, printer buffer, UI wrapper, save states.

## 7. Open blockers and reference docs [TBD]

- Full Model III ROM listing / source: TRS-80 Model III “Service Manual” and “Technical Reference” give I/O port details and schematic (archive.org).
- Complete keyboard matrix map and BREAK generation behaviour.
- Interrupt rate and mask-latch (`0xF0`) pull-down detail.
- Cassette 1500-baud format details.

Suggested collection file (in your Olivetti-project house style): `resources/trs80-model-3.md`, with a `docs/trs80-model-3/design-spec.md` once this spec is committed to the repo.