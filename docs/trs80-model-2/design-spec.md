# TRS-80 Model II Emulator — Design Specification

## 1. Purpose and scope

Extend this repo's TRS-80 family with a from-scratch emulator of the Tandy
Radio Shack **TRS-80 Model II** (October 1979): the small-business machine
with the 4 MHz Z80, 8" floppy and 80×24 screen. The Model II is a NEW system,
not a Model I upgrade — different memory map, port-based I/O, BIOS-on-disk —
so almost nothing machine-specific is shared with the existing Model I/III
layers except the proven `z80/core.py`, the media/state plumbing and the
Tk host frontend pattern.

Out of scope for v1: the Model 12/16/16B successors and the Tandy 6000 (68000
path), hard-disk controllers, the graphics expansion board (26-4104, 640×240
pixel overlay), bank-switched RAM beyond the base configuration, and
gate-level accuracy. Sound: none — the Model II has no speaker (just the case
fan and the famously noisy 8" drive, which we do not emulate acoustically).

Confidence marks per house style: **[C]** confirmed against sources,
**[S]** stated in sources, re-verify against the Service Manual /
Technical Reference during implementation, **[TBD]** open blocker.

**ROM and disk-image policy:** Preserved ROM dumps and system disks may be committed only as checksummed development references for boot and regression testing. They are not covered by the MIT license for original source code and are not offered for redistribution; the single repository rule, provenance tables and takedown contact are in `NOTICE`, the main README, `roms/README.md` and `disks/README.md`. The clean-room ROM/disk assets explicitly named in `NOTICE` are original MIT-covered code/assets and are preferred whenever preserved fidelity is not needed.

Primary sources/oracles curated in Stage M2-0 (COMPLETE): the Model II Service
Manual / Technical Reference (archive.org), Ira Goldklang's TRS-80 Revived
Site (`trs-80.com` model-II pages and disassemblies), the Wikipedia/HandWiki
hardware write-ups used for this draft [C], and **trs80gp**, which emulates
the Model II and is the behavioural oracle for timing/boot behaviour.

## 2. Host machine model [C unless marked]

- Passive-backplane machine: 8 proprietary (non-S-100) slots; CPU card,
  floppy-controller card, keyboard/video card and RAM card preinstalled.
- CPU: **Zilog Z80A at 4 MHz** [C per TRM CPU module: an 8 MHz clock is
  divided to 4/2/1 MHz, and normal operation requires the 4 MHz main clock].
- RAM: **32K or 64K** standard on the RAM card; page 0 is `0x0000–0x7FFF`,
  while `0x8000–0xFFFF` selects one of fifteen 32K pages via port `0xFF`
  bits D3–D0 [C]. Banking beyond the base page is v2/out of scope here.
- ROM: **no BIOS ROM** — a **2K boot strap** decoded in the low 4K window and
  banked out by port `0xF9` D0 after boot [C per TRM and trs-80.com]. The
  BIOS is loaded from track 0 of the boot floppy; see
  `docs/trs80-model-2/port-tables.md` for the extracted boot path.
- Video: 12" monochrome composite monitor, **80×24 text** (also 40×24
  mode), lowercase-capable; 2K video RAM at `0xF800–0xFFFF` **bankable out
  of the Z80 space** so the full 64K is usable as main RAM [C]. The character
  generator is an 8×10 dot matrix with a **reverse-video bit (D7)** [C per
  TRM video module p.82]. The seven glyph bits address 128 glyphs; codes
  `0x00–0x1E` are the forms-drawing characters and `0x1F` is an arrow, while
  `0x80–0x9F` are their reverse-video mirrors. The old "128–158 only, no
  reverse video" claim is rejected; `model2/video.py` holds a clean-room
  Unicode rendering table, not a copied ROM.
- Storage: single internal **8" Shugart SA-800** single-sided drive
  (spins continuously; irrelevant to emulation), up to 3 external
  drives; controller = **WD1791** double-density soft-sectored [C].
  Disk format follows IBM 3740: 77 tracks, 26 sectors/track, but
  double-density **256-byte sectors** → ~492K formatted (double-sided
  unofficially 1 MB, unsupported [C]). **Boot track 0 is single density**
  [C] — the image layer must model mixed FM/MFM tracks (DMK or a new
  raw-format container; JV1/JV3 do not suffice).
- I/O: **port-mapped**, not memory-mapped [C] — a bus inversion of the
  Model I/III design. Two SIO channels (`0xF4–0xF7`), Z80 CTC (`0xF0–0xF3`),
  Z80 DMA (`0xF8`), WD1791 FDC/printer board (`0xE0–0xEF`) and the
  video/keyboard card (`0xFC–0xFF`) [C per TRM]. Interrupts are **Mode 2
  vectored via a daisy chain**, not an Intel 8259 [C].
- Keyboard: detachable 76-key capacitive unit with an 8021 microprocessor
  that serialises 8-bit key codes to the video/keyboard card [C]. Host input
  injects composed codes into the `0xFC` data path and asserts keyboard IRQ;
  the complete NORMAL/CAPS/SHIFT/CONTROL translation tables are recovered in
  `model2/keyboard.py`.
- OS/software: TRSDOS II (v4.0+), Model II BASIC (PEEK/POKE deliberately
  absent [C]), third-party CP/M (Pickles & Trout; the Model II memory map
  is CP/M-compatible, BIOS on disk [C]). Model I/III software does NOT run
  [C].

## 3. Memory map

Resolved from the TRM and Eric Smith's boot-ROM reconstruction; see
`port-tables.md` for the extraction and sources.

| Address | Meaning |
|---|---|
| `0x0000–0x0FFF` | Boot ROM window when `0xF9` D0 = 1; only `0x0000–0x07FF` is physically chip-selected [C] |
| `0x0000–0x7FFF` | Base RAM / page 0 [C] |
| `0x8000–0xFFFF` | Banked 32K pages 1–15, selected by `0xFF` D3–D0 [C] |
| `0xF800–0xFFFF` | 2K video RAM when `0xFF` D7 = 1 [C] |

Unmapped read behaviour remains **[S]** (we assume `0xFF`), and bank readback
is not possible because `0xFF` D3–D0 are write-only [C].

## 4. Component design

- **CPU**: reuse `z80/core.py` unchanged (4 MHz = different T/frame budget
  in the machine layer only).
- **Bus**: new `model2/bus.py` — port I/O first-class; boot ROM window at
  `0x0000–0x0FFF` gated by `0xF9` D0, VRAM overlay at `0xF800–0xFFFF` gated
  by `0xFF` D7, unmapped reads 0xFF [S].
- **Video**: 80×24 (and 40×24) cell grid; 2K VRAM; the character ROM/font is
  a clean-room Unicode table (same policy as the Model I MCM6674 font). The
  live screen origin is fixed at CPU `FD00` / VRAM offset `0x500` [S].
- **FDC**: new WD1791 personality beside the existing WD1793/1771, using
  ports `0xE4–0xE7`, `0xE0` status and `0xEF` drive/side/density latch [C];
  8" media at 77/26, FM 128-byte track 0 and MFM 256/512-byte tracks 1+ [C].
- **Keyboard**: host frontend injects 8-bit serial codes into `0xFC`; the
  keyboard IRQ is routed through CTC channel 3 (vector base `0xA0` gives
  vector `0xA6` in TRSDOS). The four translation tables live in
  `model2/keyboard.py`.
- **DMA / CTC / SIO / PIO**: functional IM2 daisy-chain model with cooperative
  DMA, FDC PIO vectors, RTC NMI and `RETI` release; fine cycle timing is
  intentionally coarse [C for chip set; S for timing].
- **Frontend**: the existing Tk pattern; 80-column needs the width-flexible
  cell grid already proven by MODSEL rendering.

## 5. Implementation stages

1. **M2-0 — curation (COMPLETE)**: TRM/OCR, boot-strap ROM reconstruction and
   port-table extraction are complete in `port-tables.md` and
   `resources/trs80-model-2.md`. The clean-room font table and exact DMK/IMD
   density flags for mixed-density track 0 are resolved. The preserved TRSDOS
   2.0b disk is an opt-in local reference (`MODEL2_TRSDOS_DISK`), not a
   committed image; the committed handoff ROM is clean-room.
2. **M2-1 — bus + boot (COMPLETE)**: port I/O, boot ROM, synthetic clean-room
   boot sector on a mixed-density 8" image (the MINIDOS method, adapted to
   WD1791/FM-track-0) — real boot ROM reads track 0 and jumps to our sector.
3. **M2-2 — video/keyboard/FDC (COMPLETE)**: 80×24/40×24 text, D7 reverse-video flags,
   CRTC latches, 30 Hz RTC ticks, serial keyboard code injection and WD1791
   mixed FM/MFM DMK media are implemented in `model2/`, and the forms-glyph
   set now renders through a clean-room Unicode table.
4. **M2-3 — DOS acceptance (COMPLETE for TRSDOS 2.0b)**: the synthetic
   bootstrap in `model2/synthetic.py` boots a clean-room 8" DMK to a banner
   plus synthetic directory listing (`tests/test_model2_boot.py`). The
   preserved TRSDOS 2.0b image boots through `Enter Date`, `Enter Time` and
   `TRSDOS READY`, and accepts `DIR` (`tests/test_model2_handoff.py`). Other
   TRSDOS releases and CP/M are not v2 gates.
5. **M2-4 — shared frontends (COMPLETE)**: `--model m2` is accepted by both the
   Tk and curses frontends; the shared `FrontendController` boots the synthetic
   disk, maps serial key codes, and renders the 80×24/40×24 VRAM grid. Save
   states round-trip like the other machines; cassette actions are reported
   unsupported because the Model II has no cassette port.
6. **M2-5 — preserved DOS handoff (COMPLETE)**: a clean-room bootstrap in
   `model2/bootrom.py` reads all 26 logical track-0 sectors into `0x0E00`,
   verifies `BOOT`/`DIAG`, calls `0x1404` and jumps to `0x1004`. It passes
   synthetic and preserved-image handoff checks, and v2 adds the cooperative
   Z80 DMA, CTC keyboard IRQ, FDC PIO vectors, RTC NMI and `RETI` daisy release
   needed to reach `TRSDOS READY` and accept `DIR`
   (`tests/test_model2_handoff.py`; `roms/model2-handoff.rom.b64` can be
   selected with `--rom` alongside `--disk`). Cycle-exact timing is out of
   scope: functional interrupt traces are checked, but cycle-level latency
   and CRT wait states are deliberately coarse.

## 6. Acceptance targets

- Real boot ROM loads track 0 of our clean-room 8" image and runs it
  (boot sector prints a banner and a `DIR`-like listing of a synthetic
  file table).
- 80×24/40×24 text and D7 reverse-video render correctly; forms codes
  `0x00–0x1E` and the `0x1F` arrow render through the clean-room table, and
  `0x80–0x9F` mirror them with reverse video.
- Preserved TRSDOS 2.0b boots from its system disk to `TRSDOS READY` and
  accepts `DIR`; other TRSDOS releases and CP/M 2.2 are not v2 gates.
