# TRS-80 Model II — Port and Memory Reference

Extracted from the *TRS-80 Model II Technical Reference Manual* (Radio Shack,
1980), Eric Smith's reconstructed boot ROM/disassembly set, the TRSDOS-II
reference manual, and trs80gp's documented Model II behaviour. Confidence
marks match `design-spec.md`: **[C]** confirmed, **[S]** stated/secondary,
**[TBD]** a historical marker retained where a source conflict was recorded;
no [TBD] blocker remains open in the delivered v2 scope. Low eight
address bits only are decoded; the upper byte of
the Z80 port word is ignored [C].

## 1. Memory map [C unless marked]

| Address | Meaning |
|---|---|
| `0x0000–0x0FFF` | Boot ROM window when `0xF9` D0 = 1; only `0x0000–0x07FF` is chip-selected. ROM1CE (`0x0800–0x0FFF`) is not connected, so that half of the window remains ordinary RAM. |
| `0x0000–0x7FFF` | Base RAM / page 0. |
| `0x8000–0xFFFF` | Upper 32K bank, pages 1–15 selected by `0xFF` D3–D0. Bank value is write-only (not readable back). |
| `0xF800–0xFFFF` | 2K video RAM when `0xFF` D7 = 1; overlays the upper bank window. |

Unmapped reads are assumed to return `0xFF` **[S]**; this is an emulation
convention, not yet a manual quote. Banking beyond the base page remains out
of scope for both the original v1 baseline and the delivered v2 scope.

Sources: TRM CPU module PDF p.30 (`ROMØCE*`/`ROM1CE*`), TRM video module
(`MA0–MA10`, `F800–FFFF`), and Eric Smith's `m2.inc`/`M2_symbols.asm`.

## 2. CPU board ports `0xF0–0xF9` [C]

| Port | Read | Write |
|---|---|---|
| `0xF0` | CTC channel 0 | CTC channel 0 |
| `0xF1` | CTC channel 1 | CTC channel 1 |
| `0xF2` | CTC channel 2 | CTC channel 2 |
| `0xF3` | CTC channel 3 | CTC channel 3 |
| `0xF4` | SIO A data | SIO A data |
| `0xF5` | SIO B data | SIO B data |
| `0xF6` | SIO A status/command | SIO A command |
| `0xF7` | SIO B status/command | SIO B command |
| `0xF8` | DMA status | DMA command |
| `0xF9` | — | ROM enable latch: D0 = 1 enables, 0 disables |

`0xF9` D0 is tied to RESET, so power-on/manual reset enables the boot ROM.
The ROM is then banked out by firmware after boot. The CPU board uses Z80
peripherals with Mode 2 vectored interrupts in a daisy chain: CTC has highest
priority, then SIO, then DMA, then the FDC board. There is **no Intel 8259**
[C]. The video board's keyboard IRQ is wired to CTC channel 3 rather than the
CPU's direct INT input; the CTC vector base is loaded by an even write to
channel 0 (`0xF0`), so channel 3 acknowledges `base + 6`. TRSDOS loads `0xA0`
and later runs with `I = 0x01`, placing the keyboard ISR pointer at `0x01A6`
[C per MAME `trs80m2.cpp` and the preserved boot trace].

Source: TRM CPU module, port table and interrupt chain sections.

## 3. FDC/printer board ports `0xE0–0xEF` [C]

| Port | Read | Write |
|---|---|---|
| `0xE0` | PIO Port A status | PIO Port A data |
| `0xE1` | PIO Port B data | PIO Port B data |
| `0xE2` | — | PIO Port A control |
| `0xE3` | — | PIO Port B control |
| `0xE4` | WD1791 status | WD1791 command |
| `0xE5` | WD1791 track | WD1791 track |
| `0xE6` | WD1791 sector | WD1791 sector |
| `0xE7` | WD1791 data | WD1791 data |
| `0xE8` | — | Reset FDC (late boards only) [S] |
| `0xEF` | — | Drive/side/density latch |

`0xE0` status bits:

| Bit | Meaning |
|---|---|
| D0 | FDC interrupt request: 1 = interrupting |
| D1 | Two-sided diskette present |
| D2 | Disk/door changed since select |
| D3 | PRIME output; high→low resets printer |
| D4 | Printer fault: 0 = fault |
| D5 | Printer select: 0 = selected |
| D6 | Paper empty: 1 = empty |
| D7 | Printer busy: 1 = busy |

The WD1791 INTRQ is wired to PIO Port A bit 0. Firmware programs Port A in
bit-control mode with an active-high match on that bit and loads the IM2 vector
through the even `0xE2` control word. The vector is phase-dependent: observed
boots use `0xB0`/`0xB2` in the early `I = 0x01` table and `0xCE` on the later
`I = 0x21` TRSDOS path. The acknowledge returns the currently programmed vector
and holds the daisy-chain INT off until `RETI`; reading WD1791 status at `0xE4`
lowers INTRQ. [C per TRM, Zilog PIO manual and MAME `trs80m2/fdc.cpp`]

`0xEF` write bits:

| Bit | Meaning |
|---|---|
| D3–D0 | Drive select, **active low**; at least three bits must be high |
| D6 | Side select: 1 = side 0, 0 = side 1 |
| D7 | Density: 0 = FM/single, 1 = MFM/double |

WD1791 DDEN semantics: DDEN = 1 selects single density, DDEN = 0 double
density [C]. Double-density transfers use DMA [C]; v2 models the data path
functionally through the WD1791 DRQ/RDY handshake rather than cycle-exactly.

Source: TRM FDC/printer board, port table and WD1791 register description;
`M2_symbols.asm` for `0xEF` bits.

## 4. Video/keyboard ports `0xFC–0xFF` [C]

| Port | Read | Write |
|---|---|---|
| `0xFC` | Keyboard 8-bit code; read clears keyboard IRQ | 6845 CRTC address register |
| `0xFD` | 6845 CRTC data | 6845 CRTC data |
| `0xFE` | Clear RTC interrupt | — |
| `0xFF` | Status register | Video/bank/NMI-control latch |

`0xFF` write bits:

| Bit | Meaning |
|---|---|
| D7 | 1 = video RAM at `0xF800–0xFFFF`; 0 = bank RAM |
| D6 | 0 = video on; 1 = video off |
| D5 | 1 = enable RTC interrupt |
| D4 | 0 = 80 columns; 1 = 40 columns |
| D3–D0 | Memory bank select (write-only) |

`0xFF` read bits: D7 keyboard IRQ, D6 video disabled, D5 RTC enable,
D4 80/40; D3–D0 are undefined/not readable.

Reset clears the `0xFF` latch [C per MAME's Model II bus reset], so the
effective defaults are bank 0, VRAM disabled, video on, RTC interrupt disabled
and 80 columns. `F9` D0 is separately tied to reset and enables the boot ROM.

The character generator has 128 glyphs addressed by the low seven bits of a
VRAM byte; bit 7 is a per-cell reverse-video flag [C per TRM video module
p.82]. MAME's Model II renderer uses the same split
(`address = ((code & 0x7f) << 4) | (ra & 0x0f)`, `drevid = BIT(code, 7)`).
Codes `0x00–0x1E` are the forms-drawing characters and `0x1F` is an arrow;
`0x80–0x9F` are their reverse-video mirrors, not a separate graphics font.
The old "no reverse video" claim is therefore rejected. `model2/video.py`
renders these glyphs with a clean-room Unicode table; no character ROM binary
is stored in the repository. Its text view uses a fixed display origin of
`FD00` (VRAM offset `0x500`) [S]: TRSDOS 2.0 writes its prompt there while the
boot ROM leaves the CRTC start address at zero. A fixed bias also keeps the
visible window steady when TRSDOS scrolls by moving VRAM contents; inferring
an origin from nonblank cells would follow stale rows.

The keyboard is an intelligent serial device: an 8021 in the keyboard
converts closures to 8-bit codes and clocks them into a shift register on
the video card. Host input injects those codes into `0xFC`; the per-byte
keyboard IRQ drives CTC channel 3. Reading `0xFC` clears that IRQ. The
controller uses four translation tables — NORMAL, CAPS,
SHIFT and CONTROL — recovered in `model2/keyboard.py`; the confirmed examples
CAPS-A = `0xC1`, CAPS-1 = `0xB1` and CONTROL-1 = `0xA1` are rows in them.

Source: TRM video/keyboard board port table, keyboard-unit theory of
operation, and Eric Smith's hardware notes.

## 5. Boot ROM and boot path [C]

- Boot strap size: **2K**, `0x0000–0x07FF`, decoded across a 4K window [C].
- Reset enables ROM via `0xF9` D0; firmware disables it after boot.
- Power-on diagnostics print `CK ERROR`, `Z8 ERROR`, `MF ERROR` as applicable,
  flush the keyboard, prompt `INSERT DISKETTE`, then read track 0.
- Reconstructed v3 ROM reads **26 × 128-byte sectors from track 0 into
  `0x0E00`**, checks `BOOT` at `0x1000` and `DIAG` at `0x1400`, calls
  `0x1404`, then jumps to `0x1004` (TRSDOS).
- ROM revisions differ: v1 has no hard-disk boot; v3/v4 have hard-disk boot
  logic; v5 has no ROM checksum. Hard disk is out of scope for the delivered
  v2 scope.

Sources: TRM system/troubleshooting section; Eric Smith
`trs80m2boot/boot_v3.asm`, `m2_cpu_roms/bootRomDiffs.txt`; trs80gp docs.
The emulator may use a clean-room equivalent of this handoff as its Stage
M2-1 bootstrap.

## 6. Disk format [C]

- 8" single-sided, double-density, 77 tracks, 26 sectors/track.
- Track 0 is single density with **128-byte sectors**; tracks 1+ are MFM with
  **256-byte sectors** (TRSDOS II also uses 512-byte sectors for tracks 1+).
- Interleave is 5: physical sector order `1, 6, 11, 16, 21, 2, 7, ...`.
- DMK/IMD are the practical preservation containers because they preserve
  per-track density. The preserved 2.0b DMK confirms the exact flags: header
  `0x10` (single-sided, doubled FM bytes), track length `0x2000`, track 0 IDAM
  pointers with bit 15 clear and IBM length code `0` (128 bytes), and tracks
  1+ with bit 15 set and length code `1` (256 bytes) [C]. The clean-room
  `make_model2_dmk()` generator uses the same flags.
- IMD encodes the same layout as track mode `0` (FM 500 kbps) plus sector-size
  code `0` on track 0, and mode `3` (MFM 500 kbps) plus size code `1` on
  tracks 1+ [C per the public-domain IMD format specification].
  `model2/disk.py` reads IMD by content and converts those records to the same
  logical sector model; compressed records are decoded but made
  write-protected.

Source: Eric Smith hardware notes; TRSDOS-II manual; trs80gp floppy docs.

## 7. Clock, video timing and wait states [C/S]

- 8 MHz master divided to 4/2/1 MHz; 4 MHz is the normal CPU clock [C].
- Video dot clock 12.48 MHz in 80-column mode, 6.24 MHz in 40-column mode;
  character clock is 1.56 MHz / 0.78 MHz respectively [C].
- RTC is derived from VSYNC/2: 30 Hz RTC (the latch description also allows
  a 60 Hz selection) [C]. Keyboard IRQ is per received byte and feeds CTC
  channel 3; RTC drives the CPU NMI input and is cleared by reading `0xFE`.
  Both sources show in `0xFF` status.
- Boot ROM requires one wait state per memory access when enabled; certain
  memory configurations add one M1 wait [C]. Fine CRT/timing effects are
  explicitly coarse in the delivered v2 scope; trs80gp itself warns that Model
  II timing and screen effects are incomplete. Functional interrupt sources
  are modeled (keyboard CTC channel 3, RTC NMI, FDC PIO Port A, DMA IM2 and
  `RETI` daisy release) and regression-tested, but cycle-exact interrupt
  latency is out of scope and is not claimed.

## 8. Open verification checklist

- [x] Full keyboard SHIFT/CAPS/CONTROL code table. All four translation
      tables are implemented in `model2/keyboard.py`, anchored by the
      confirmed `0xC1` CAPS-A, `0xB1` CAPS-1 and `0xA1` CONTROL-1 rows.
- [x] Character-generator semantics. D7 is reverse video [C]; the low seven
      bits address 128 glyphs, with forms-drawing codes at `0x00–0x1E` and an
      arrow at `0x1F`. `0x80–0x9F` are reverse-video mirrors, implemented by
      the clean-room Unicode table in `model2/video.py`.
- [x] Exact DMK/IMD density/length flags for mixed-density track 0. DMK:
      header `0x10`, FM/length code `0` on track 0, MFM/length code `1`
      elsewhere. IMD: mode `0`/size `0` on track 0, mode `3`/size `1`
      elsewhere; both mappings are generated and parsed by `model2/disk.py`.
- [x] Reset values for `0xFF` video/bank latch. MAME clears the shared page
      latch at reset: bank 0, VRAM disabled, video on, RTC interrupt disabled,
      80 columns; `F9` D0 independently enables the boot ROM.
- [x] Functional interrupt/timing behaviour against trs80gp traces: the [x]
      means the interrupt sources and daisy order are covered by
      `test_model2_input.py`, `test_model2_dma.py` and the opt-in
      preserved-image boot. Cycle-exact conformance was **not** a target:
      cycle-level latency
      and CRT wait states remain intentionally coarse [S] because trs80gp
      documents Model II timing as incomplete.
- [x] Emulate the Z80 DMA at `0xF8` and its interrupt. Preserved TRSDOS
      programs a DMA instruction stream after the boot handoff and waits on
      it. v2 models the data path cooperatively with the WD1791 DRQ/RDY lines,
      and the DMA IRQ participates in the IM2 daisy chain; the saved-state
      format carries the DMA latches as an optional block.
