# TRS-80 Model IV (Model 4/4P/4D) Emulator — Design Specification

## 1. Purpose and scope

Extend the repo's TRS-80 family with the **TRS-80 Model 4** (April 1983): the
Model III's successor in the same all-in-one cabinet, and the last Z80 TRS-80.
Unlike the Model II, the Model 4 is a **near-superset of the Model III** and
reuses this repo's Model III work directly: same keyboard matrix, same video
base layout, same interrupt scheme — plus 4 MHz operation, banked memory, an
80×24 screen and official CP/M support. It is the natural next machine on top
of the existing `machine/` layers.

Out of scope for v1: the 68000/Z800 upgrade paths, hard-disk controllers,
the 4P modem slot, the Misosys/Montezuma aftermarket ROMs, and gate-level
accuracy. The Model 4P (luggable) and 4D differences are cosmetic to us —
the one functional 4P difference that matters: **no cassette port**
(cassette-aux audio routes to the internal speaker in Model III mode) [C].

**ROM and disk-image policy (2026-11-29):** ROM dumps and proprietary system disks are no longer treated as legal blockers. This project is historical preservation and digital archaeology of a discontinued, 40-plus-year-old product line: ROM and system-disk images may be committed for development and testing under the repository's ROM and disk-image policy (main README) — checksum-verified, base64-wrapped, private to this repo, never publicly redistributed. Sourcing them from preservation archives (trs-80.com, the Internet Archive, emulator ROM collections) is a curation task, not an acceptance blocker.

Confidence marks per house style: **[C]** / **[S]** / **[TBD]**. The
behavioural oracle for the whole model is the **TRS-80 Model 4/4P Technical
Reference Manual** (Tandy cat. 26-2119, PDF mirrored at
dunfield.classiccmp.org and vintagecomputer.net), plus xtrs and trs80gp as
emulation cross-checks.

## 2. Host machine model

- Same all-in-one cabinet as the Model III [C].
- CPU: **Z80A at 4 MHz**; note the two board revisions — the original
  PAL-based 26-1069 runs with wait states (~3.58 MHz effective), the
  late-1984 **Gate Array 26-1069A** runs a true 4 MHz [C]. Emulate the
  Gate Array timing as the reference; a PAL-mode wait-state knob is a
  documented approximation [S].
- RAM: **64K standard, expandable to 128K** via a banked upper 32K
  (4161/4164 DRAMs; 64×16 vs 80×24 and diskless/16K entry configs exist)
  [C]. Banking via the memory-map register port `0x84` [S].
- ROM: **16K banked at `0x0000–0x3FFF`**, switchable out so the full 64K
  is RAM (TRSDOS 6 does exactly this at boot) [C]. ROM contains a Model
  III-compatible Level II BASIC plus the Model 4 bootstrap; the dump is a
  preservation artifact to source and commit base64 like the other ROMs,
  per the policy below.
- Video: **80×24** (640×192, 8×8 cells [S]) AND 64×16 Model III mode; 1K
  video RAM at `0x3C00` with a **second 1K page** [C]. Model 4 mode is
  selected through the video-mode register (port `0xEC`, bits [TBD]) and
  the map register, not by a second memory layout.
- Keyboard: memory-mapped **same `0x3800–0x3BFF` matrix as the Model III**,
  extended (extra keys incl. F1/F2 function keys and a bigger layout;
  full deltas [TBD vs TRM]) [C/S].
- FDC: **WD1770/1773** (NOT the 1793) — allows a larger gap between index
  hole and first sector; later TRSDOS/LDOS releases patched for it [C].
  Port assignment `0xC0–0xC4` [S]; the existing JV1/JV3/DMK image layer
  is reused unchanged.
- Interrupts: the Model III's `0xE0`/`0xE4` scheme carries over, extended
  with the map-register interrupt control [S]; bit-level table [TBD].
- OS: **TRSDOS 6 / LS-DOS 6.3** (switches to 80×24, ROM out, all-RAM at
  boot) and **CP/M 3.0 (CP/M Plus)** — Digital Research produced it for
  the Model 4; Montezuma CP/M 2.2 also exists [C]. Model III software
  runs in compatibility mode [C].
- RS-232 option; line printer and cassette as the Model III; cassette
  absent on the 4P [C].

## 3. Memory map

| Range | Contents |
|---|---|
| `0x0000–0x3FFF` | 16K ROM (bankable out via the map register) [C] |
| `0x4000–0x37FF`-style RAM fill | RAM: full 64K addressable with ROM/VRAM mapped out [C] |
| `0x3800–0x3BFF` | Keyboard matrix (Model III-compatible) [C] |
| `0x3C00–0x3FFF` | Video RAM page 0 (1K); page 1 selected via the map register [C] |

Bit-level ROM/VRAM-out, page-select and bank-select assignments of port
`0x84`, and the video-mode bits of `0xEC`, are **[TBD]** pending extraction
into `docs/trs80-model-4/port-tables.md` against the TRM (the same
workflow that closed the Model III Stage-1 TBDs).

## 4. Component design

- **CPU**: `z80/core.py` unchanged; 4 MHz T/frame budget in `model4.py`.
- **Machine**: `model4/` (or `machine/model4.py`) wrapping the Model III
  bus with the map register, 80×24 video page set and WD1770 FDC.
- **Video**: extend the Model III cell renderer to 80×24 with two VRAM
  pages; the MODSEL 32-column latch logic is reused as-is in III mode.
- **FDC**: WD1770 personality beside WD1793/WD1771 (command set overlaps;
  index-gap and precompensation behaviours differ [S]).
- **Frontend**: `ui/tk_frontend.py --model m4` reuses the Model III draw
  path with the 80-column geometry.

## 5. Implementation stages

1. **M4-0 — curation**: Model 4/4P TRM port-table extraction, Model 4
   ROM dump sourced from preservation archives and committed base64, and
   TRSDOS 6 / LS-DOS 6.3 / CP/M 3 system-disk images sourced from
   preservation archives, checksum-verified and committed to the repo.
2. **M4-1 — Model III-compat boot**: map register + ROM banking; real
   Model 4 ROM boots to BASIC `READY` in 64×16 mode; the **entire
   existing Model III test suite (Stages 1–5) must pass on the Model 4
   in III mode** — that is the acceptance gate.
3. **M4-2 — 4 MHz + 80×24 + banking**: video-mode register, second VRAM
   page, 80-column render, 128K bank tests (LDOS 6 `MEMORY`-style probe).
4. **M4-3 — WD1770 floppy**: synthetic-disk boot through the real ROM
   (MINIDOS method), then TRSDOS 6 / LS-DOS 6.3 boot from the preserved system-disk image.
5. **M4-4 — CP/M**: CP/M 3 boots to `A>`; Montezuma CP/M 2.2 optional.

## 6. Acceptance targets

- Real Model 4 ROM boots to READY and passes the existing Model III
  BASIC regression suite unmodified.
- 80×24 text mode via the video-mode register renders correctly.
- TRSDOS 6 / LS-DOS 6.3 boots from the preserved system-disk image
  (ROM mapped out, 80×24 active).- CP/M 3.0 boots to `A>` and runs a simple .COM (e.g. the ZEXDOC
  harness, reusing this repo's CP/M ZEX runner).
