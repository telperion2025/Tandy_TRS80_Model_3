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

**ROM and disk-image policy (2026-11-29):** ROM dumps and proprietary system disks are no longer treated as legal blockers. This project is historical preservation and digital archaeology of a discontinued, 40-plus-year-old product line: ROM and system-disk images may be committed for development and testing under the repository's ROM and disk-image policy (main README) — checksum-verified, base64-wrapped, private to this repo, never publicly redistributed. Sourcing them from preservation archives (trs-80.com, the Internet Archive, emulator ROM collections) is a curation task, not an acceptance blocker.

Primary sources/oracles to curate in Stage M2-0: the Model II Service
Manual / Technical Reference (archive.org), Ira Goldklang's TRS-80 Revived
Site (`trs-80.com` model-II pages and disassemblies), the Wikipedia/HandWiki
hardware write-ups used for this draft [C], and **trs80gp**, which emulates
the Model II and is the behavioural oracle for timing/boot behaviour.

## 2. Host machine model [C unless marked]

- Passive-backplane machine: 8 proprietary (non-S-100) slots; CPU card,
  floppy-controller card, keyboard/video card and RAM card preinstalled.
- CPU: **Zilog Z80A at 4 MHz** [C per Wikipedia/pski; re-verify exact
  effective clock vs the Service Manual — [S]].
- RAM: **32K or 64K** standard on the RAM card; architecture supports a
  bank-switched upper 32K page (up to fifteen pages, 512K theoretical)
  [C] — not enough card slots to actually populate it; banking v2 [TBD].
- ROM: **no BIOS ROM** — only a small boot strap (size to confirm, ~2K expected; the dump is a
  preservation artifact to source and commit base64 like the other ROMs,
  per the policy above). The BIOS is loaded from the boot floppy, so the
  emulator's first milestone needs a bootable disk image (see Stage M2-1's
  clean-room sector approach).
- Video: 12" monochrome composite monitor, **80×24 text** (also 40×24
  mode), lowercase-capable; 2K video RAM **bankable out of the Z80 space**
  so the full 64K is usable as main RAM [C]. Character set differs from
  Model I/III: math/currency symbols plus **30 line/box-drawing codes
  (128–158)**; NO semigraphics cells and NO reverse video [C].
- Storage: single internal **8" Shugart SA-800** single-sided drive
  (spins continuously; irrelevant to emulation), up to 3 external
  drives; controller = **WD1791** double-density soft-sectored [C].
  Disk format follows IBM 3740: 77 tracks, 26 sectors/track, but
  double-density **256-byte sectors** → ~492K formatted (double-sided
  unofficially 1 MB, unsupported [C]). **Boot track 0 is single density**
  [C] — the image layer must model mixed FM/MFM tracks (DMK or a new
  raw-format container; JV1/JV3 do not suffice).
- I/O: **port-mapped**, not memory-mapped [C] — a bus inversion of the
  Model I/III design. Two RS-232 ports, one Centronics parallel port
  (separate rear PCB); **DMA** and vectored interrupts (Intel 8259-class
  PIC [S]) — exact controllers/port assignments [TBD].
- Keyboard: detachable capacitive unit (Keytronic, later Cherry capacitive)
  with numeric keypad and two function keys, linked to the keyboard/video
  card [C]; scan protocol [TBD — likely serial to the kbd/video card [S]].
- OS/software: TRSDOS II (v4.0+), Model II BASIC (PEEK/POKE deliberately
  absent [C]), third-party CP/M (Pickles & Trout; the Model II memory map
  is CP/M-compatible, BIOS on disk [C]). Model I/III software does NOT run
  [C].

## 3. Memory map

Flat 64K: boot ROM at the bottom, video RAM bankable, main RAM filling the
space. Exact ROM/VRAM addresses and the banking register port are **[TBD]**
until extracted from the Service Manual into a `port-tables.md` for this
model (mirroring the Model III workflow that closed all Stage-1 TBDs
against its 1981 TRM).

## 4. Component design

- **CPU**: reuse `z80/core.py` unchanged (4 MHz = different T/frame budget
  in the machine layer only).
- **Bus**: new `model2/bus.py` — port I/O first-class, memory traps for
  the bankable ROM/VRAM windows; unmapped reads 0xFF [S].
- **Video**: 80×24 (and 40×24) cell grid; 2K VRAM; the 30 box-drawing
  glyphs need a clean-room font table (same policy as the Model I MCM6674
  font: derived/redrawn, copyright notice retained if borrowed).
- **FDC**: new WD1791 personality beside the existing WD1793/1771 —
  command overlaps are large but drive-ready/terminator-era behaviours
  differ [S]; 8" media at 77/26, mixed-density track 0.
- **Keyboard**: host frontend maps to the detachable keyboard's scan
  protocol once recovered [TBD].
- **DMA / PIC**: model functionally (cycle counts coarse [S]); which
  physical chips is a Stage M2-0 documentation task [TBD].
- **Frontend**: the existing Tk pattern; 80-column needs the width-flexible
  cell grid already proven by MODSEL rendering.

## 5. Implementation stages

1. **M2-0 — curation**: Service Manual/TRM, boot-strap ROM dump (sourced
   from preservation archives and committed base64, per the policy above),
   clean-room font, port-tables extraction, and TRSDOS-II / CP/M system-disk
   images sourced from preservation archives (trs-80.com, archive.org),
   checksum-verified and committed to the repo.
2. **M2-1 — bus + boot**: port I/O, boot ROM, synthetic clean-room boot
   sector on a mixed-density 8" image (the MINIDOS method, adapted to
   WD1791/FM-track-0) — real boot ROM reads track 0 and jumps to our sector.
3. **M2-2 — video/keyboard**: 80×24 render, box-drawing glyphs, keyboard
   scan protocol, Tk frontend entry `--model m2`.
4. **M2-3 — DOS acceptance**: TRSDOS II 4.x / CP/M boot from the preserved
   system-disk images (the synthetic clean-room sector remains a Stage M2-1
   intermediate check, not the ceiling).

## 6. Acceptance targets

- Real boot ROM loads track 0 of our clean-room 8" image and runs it
  (boot sector prints a banner and a `DIR`-like listing of a synthetic
  file table).
- 80×24 text and the 128–158 glyph set render correctly.
- TRSDOS II 4.x boots from its preserved system disk; CP/M 2.2 boots to `A>`.
