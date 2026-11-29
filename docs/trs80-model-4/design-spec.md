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
accuracy. The preserved Montezuma CP/M 2.2 *system disk* is used only as a
boot validation reference; no aftermarket ROM is required. The Model 4P
(luggable) and 4D differences are cosmetic to us —
the one functional 4P difference that matters: **no cassette port**
(cassette-aux audio routes to the internal speaker in Model III mode) [C].

**ROM and disk-image policy:** Preserved ROM dumps and system disks may be committed only as checksummed development references for boot and regression testing. They are not covered by the MIT license for original source code and are not offered for redistribution; the single repository rule, provenance tables and takedown contact are in `NOTICE`, the main README, `roms/README.md` and `disks/README.md`. The clean-room ROM/disk assets explicitly named in `NOTICE` are original MIT-covered code/assets and are preferred whenever preserved fidelity is not needed.

Confidence marks per house style: **[C]** / **[S]** / **[TBD]** (the last is
retained only for unresolved manual conflicts outside delivered scope). The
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
  [C]. Banking via the memory-map register port `0x84` [C per TRM/xtrs].
- ROM: **14K at `0x0000–0x37FF`** (8K + 4K + 2K), bankable out so the full
  64K is RAM (TRSDOS 6 does exactly this with `OUT (0x84),0x86` at boot) [C].
  ROM contains a Model III-compatible Level II BASIC plus the Model 4
  bootstrap; the dump is committed as `roms/model4.rom.b64` like the other
  ROMs, per the policy below.
- Video: **80×24** (640×192, 8×8 cells [S]) AND 64×16 Model III mode; 2K
  video RAM, with one 1K page at `0x3C00` in maps 0/1 and all 2K at
  `0xF800` in map 2 [C]. 64/80-column selection is `0x84` bit 2, inverse
  video is `0x84` bit 3, and the CPU-visible page is `0x84` bit 7;
  `0xEC` carries FAST/DISWAIT/ALTSET/MODSEL instead [C]. See
  `docs/trs80-model-4/port-tables.md`.
- Keyboard: memory-mapped **same `0x3800–0x3BFF` matrix as the Model III**,
  extended with extra keys including F1/F2 and a larger layout; the
  complete key-by-key delta against the Model III matrix is not needed for
  the delivered acceptance [C/S].
- FDC: **FD1793 on original PAL boards, WD1773 on gate-array/4D boards**
  (software-compatible command set; step/settle and Ready/precomp differ)
  [C/S]. Port assignment is `0xF0–0xF3` plus drive select at `0xF4`, exactly
  as on the Model III [C]; `0xC0–0xC7` belongs to the optional hard-disk
  controller. The existing JV1/JV3/DMK image layer is reused unchanged.
- Interrupts: the Model III's `0xE0`/`0xE4` scheme carries over unchanged;
  bit-level status/mask tables are in
  `docs/trs80-model-4/port-tables.md` [C]. There is no separate map-register
  interrupt control.
- OS: **TRSDOS 6 / LS-DOS 6.3** (switches to 80×24, ROM out, all-RAM at
  boot) and **CP/M 3.0 (CP/M Plus)** — Digital Research produced it for
  the Model 4; Montezuma CP/M 2.2 also exists [C]. Model III software
  runs in compatibility mode [C].
- RS-232 option; line printer and cassette as the Model III; cassette
  absent on the 4P [C].

## 3. Memory map

| Range | Contents |
|---|---|
| `0x0000–0x37FF` | 14K ROM in map 0 (bankable out via the map register) [C] |
| `0x0000–0xFFFF` | RAM: full 64K addressable in maps 1–3, or in map 0 after `SEL1 SEL0 != 00` [C] |
| `0x3800–0x3BFF` | Keyboard matrix (Model III-compatible) [C] |
| `0x3C00–0x3FFF` | Video RAM page 0 (1K); page 1 selected via the map register [C] |

Bit-level map, page-select and bank-select assignments of port `0x84` are
extracted into `docs/trs80-model-4/port-tables.md` against the TRM and
cross-checked against xtrs [C]. The map-2 video-page ambiguity was resolved
for the preserved TRSDOS/LS-DOS screens using the manual's contiguous
page-0/page-1 order at `0xF800`.

## 4. Component design

- **CPU**: `z80/core.py` unchanged; `machine/model4.py` keeps the 2.0275 MHz
  compatibility budget for M4-1 and holds the 4 MHz/FAST constants for M4-2.
- **Machine**: `model4/` (or `machine/model4.py`) wrapping the Model III
  bus with the map register, 80×24 video page set and WD1773 FDC.
- **Video**: extend the Model III cell renderer to 80×24 with two VRAM
  pages; the MODSEL 32-column latch logic is reused as-is in III mode.
- **FDC**: WD1773 personality beside WD1793/WD1771 (command set overlaps;
  index-gap and precompensation behaviours differ [S]).
- **Frontend**: `ui/tk_frontend.py --model m4` reuses the Model III draw
  path with the 80-column geometry.

## 5. Implementation stages

1. **M4-0 — curation (artifacts present)**: Model 4/4P TRM port-table
   extraction is in `port-tables.md`; the 14K Model 4 ROM is
   `roms/model4.rom.b64`; preserved boot disks are
   `disks/trsdos-6.02.01-ar-set1.dmk`,
   `disks/lsdos-6.03.01-1h-set1.dmk` and
   `disks/cpm-plus-3.0-model4-1.dsk`. Synthetic equivalents are implemented
   in `machine/model4_synthetic.py` and remain the preferred portable
   alternative.
2. **M4-1 — Model III-compat boot (COMPLETE)**: `machine/model4.py`
   implements the map register + ROM banking, the real 14K ROM boots to
   BASIC `READY` in 64×16 mode, and the **entire unchanged Model III Stage
   1–5 suite passes on the Model 4 in III mode** through
   `tools/run_m4_acceptance.py`. `tests/test_model4.py` covers the new
   OPREG/FAST/CRTC/banking/state behaviour. M4-1 deliberately keeps the
   compatibility clock at 2.0275 MHz / 25 Hz so the unchanged tests' frame
   timing and key-scan cadence hold; FAST switching is prepared but is
   exercised in M4-2.
3. **M4-2 — 4 MHz + 80×24 + banking (core COMPLETE)**: FAST switches the
   frame/RTC timing, `0x84` bit 2 selects the 80×24 geometry in
   `ui/render.py` and `ui/tk_frontend.py`, map 2 exposes the two 1K VRAM
   pages contiguously per the TRM/xtrs, and 128K bank-copy commands are
   covered by `tests/test_model4.py`. The trs80gp reversed-page variant of
   map 2 was not needed: the preserved TRSDOS/LS-DOS 6 screens decode with the
   manual's contiguous page-0/page-1 order at `0xF800`, including after LS-DOS
   switches to map 3.
4. **M4-3 — WD177x floppy (COMPLETE for curated images)**: synthetic-disk boot
   through the real ROM (MINIDOS method) is covered by the unchanged Stage 4
   suite. The preserved TRSDOS 6.02.01 / LS-DOS 6.03.01 images boot through the
   shared 179x port law with the Model 4 WD1773 timing profile, accept
   `01/01/80` (plus `12:00:00` for LS-DOS) and reach `TRSDOS Ready` /
   `LS-DOS Ready`; `tests/test_model4.py dos` verifies this. The shared law is
   sufficient for these boots once `DR` is writable while BUSY, as on real
   hardware. The clean-room ROM/disk pair in `machine/model4_synthetic.py`
   provides a portable Model 4 bootstrap and is covered by
   `tests/test_model4.py synthrom`. The WD1773 profile uses 30 ms r=3 steps,
   30 ms E/V settle and a 24-cycle register-commit interval while the Model
   III FD1793 keeps 40 ms/15 ms and no added commit interval
   (`tests/test_wd1773.py`); flux-level precomp is intentionally unmodelled.
5. **M4-4 — CP/M (COMPLETE)**: the curated CP/M 3 image boots to `A>`, runs
   `DIR` and executes the on-disk `DATE.COM` application, returning to the
   prompt (`tests/test_model4.py cpm`). The preserved Montezuma CP/M 2.2
   system disk also boots to `A>`, renders its inverse-video banner and runs
   `DIR` (`tests/test_model4.py cpm22`). ZEXDOC/ZEXALL full clean passes are
   **historical optional-oracle results** from `tools/zex_runner.py` (flat
   64K fake-BDOS harness); the GPL-2.0 binaries are not bundled, so CI does
   not rerun them and they are not part of CP/M acceptance.

## 6. Acceptance targets

- Real Model 4 ROM boots to READY and passes the existing Model III
  BASIC regression suite unmodified.
- 80×24 text mode via `0x84` bit 2 renders correctly.
- TRSDOS 6 / LS-DOS 6.3 boots from the preserved system-disk image
  (ROM mapped out, 80×24 active).
- CP/M 3.0 boots to `A>` and runs a simple .COM (verified with the curated
  disk's `DATE.COM`). The ZEXDOC/ZEXALL passes were historical CPU-level runs
  of `tools/zex_runner.py` with external binaries, not a CP/M harness or a
  repeatable repository gate.
- A clean-room ROM/disk pair boots to an 80×24 monitor, accepts `DIR` and
  loads its synthetic boot sector without any preserved Tandy or DOS bytes.

M4-1 verification:

```sh
python3 -m tests.test_model4
python3 -m tools.run_m4_acceptance all
```

The launcher injects `Model4`/`Model4Bus` into the unchanged Stage 1–5
modules before import and normalizes only the real ROM's `Cass ?` spelling to
the Model III assertion text; no existing test file is modified.
