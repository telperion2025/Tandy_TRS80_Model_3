# TRS-80 Model 4 — Port and Bit Reference

Extracted from the *TRS-80 Model 4/4P Technical Reference Manual*, Tandy cat.
26-2119 (1984/1985), PDF pp. 7–14, 20–21, 31 and 81–86 in the Dunfield
mirror `http://dunfield.classiccmp.org/trs80/m4tech.pdf` (printed pages
Hardware 3–10, 16–17, 29 and 79–84). The same tables appear in the Lo-Tech
mirror. This file closes the `[TBD]` blockers in
`docs/trs80-model-4/design-spec.md` §§2–3 and §5.

Confidence and conflict marks follow the house style: **[C]** confirmed by
the manual or cross-checked emulation behaviour, **[S]** strong inference,
**[TBD]** historical marker retained only where a manual conflict remains
unresolved. All blockers relevant to the delivered M4 acceptance are closed.
Where the manual contradicts itself, the contradiction is recorded rather than
silently smoothed over.

## Port map (manual PDF pp. 7–9; Hardware 3–5)

| Port | R/W | Name | Function |
|---|---|---|---|
| `0xFC–0xFF` | R | `CASIN*` / `MODIN*` | Bit 7 = 500-baud cassette; bit 6 = CPU FAST mirror; bits 5–1 mirror port `0xEC`; bit 0 = 1500-baud cassette |
| `0xFC–0xFF` | W | `CASOUT*` | Bits 1–0 = cassette output levels; any output also latches the sound/cassette data |
| `0xF8–0xFB` | R | `LPIN*` | Bit 7 BUSY, bit 6 OUTPAPER, bit 5 UNIT SELECT, bit 4 FAULT |
| `0xF8–0xFB` | W | `LPOUT*` | Printer data byte |
| `0xF4–0xF7` | W | `DRVSEL*` | FDC drive/side/density latch (see below) |
| `0xF0–0xF3` | R/W | `DISKIN*` / `DISKOUT*` | FDC status/command `0xF0`, track `0xF1`, sector `0xF2`, data `0xF3` |
| `0xEC–0xEF` | R | `RTCIN*` | Any read clears the RTC interrupt; port `0xFF` reads the mode latch mirror |
| `0xEC–0xEF` | W | `MODOUT*` | Mode/configuration latch (see below) |
| `0xE8–0xEB` | R/W | `RS232IN*` / `RS232OUT*` | `0xE8` modem status/master reset, `0xE9` baud-rate register, `0xEA` UART status/control, `0xEB` receive/transmit holding |
| `0xE4–0xE7` | R | `RDNMISTATUS*` | Bit 7 Disk INTRQ, bit 6 Drive-not-ready/motor-timeout, bit 5 RESET* — all active low |
| `0xE4–0xE7` | W | `WRNMIMASKREG*` | Bit 7 ENINTRQ, bit 6 ENDRQ/motor-off NMI enable |
| `0xE0–0xE3` | R | `RDINTSTATUS*` | Maskable interrupt status, **active low** (see below) |
| `0xE0–0xE3` | W | `WRINTMASKREG*` | Maskable interrupt enables, active high (see below) |
| `0xC0–0xC7` | R/W | Hard-disk option | `0xC0` data, `0xC1` error/write-precomp, `0xC2` sector count, `0xC3` sector number, `0xC4–0xC5` cylinder, `0xC6` size/drive/head, `0xC7` status/command; `0xC8–0xCB` hard-disk CTC, `0xCC–0xCE` device/control/write-protect. Out of scope for v1. |
| `0x94–0x9F` | R/W | Options | Sound at `0x90–0x93`; 4P boot-ROM enable at `0x9C`. `0x80–0x8F` are graphics-option registers. |
| `0x88–0x8B` | W | CRTC | Even addresses select a 6845-family register, odd addresses write it [C] |
| `0x84–0x87` | W | `OPREG*` | Model 4 options register: memory map, 80-column mode, inverse video, 128K banking, video page (see below) |

**Correction to the design spec:** the FDC is at `0xF0–0xF3` with drive
select at `0xF4`, exactly as on the Model III. The `0xC0–0xC4` range in the
spec is the optional hard-disk controller, not the floppy controller. **[C]**
The earlier "WD1770/1773 at `0xC0–0xC4`" note is withdrawn.

The 6845-family CRTC controller is identified as a 68045/MC6835 in the
manual; `0x88`/`0x8A` are register-select and `0x89`/`0x8B` are data writes
(PDF p. 82; Hardware 80). The Model 4 ROM programs it during boot, so the
emulator must at least accept and latch these writes. **[C]**

## `OPREG*` — options register, port `0x84` write (PDF p. 86; Hardware 84)

Write only. Reset selects `0x00`; xtrs also resets the register to `0x00`.
**[C]**

| Bit | Name | Meaning |
|---|---|---|
| 0 | `SEL0` | Memory-map selector bit 0 |
| 1 | `SEL1` | Memory-map selector bit 1 (`SEL1 SEL0`: 00 → map 0, 01 → map 1, 10 → map 2, 11 → map 3) |
| 2 | `80/64` | 0 = 64×16 (or 32×16 with `0xEC` bit 2), 1 = 80×24 (or 40×24) |
| 3 | `INVERSE` | 1 = bit 7 of a character selects inverse video instead of semigraphics |
| 4 | `SRCPAGE` | 128K source half: 0 = upper 64K/lower 32K, 1 = upper 64K/upper 32K |
| 5 | `ENPAGE` | 1 = enable 32K bank swapping |
| 6 | `DESPAGE` | 128K destination: 0 = lower 64K/upper 32K, 1 = lower 64K/lower 32K |
| 7 | `PAGE` | CPU-visible 1K video page at `0x3C00` in maps 0/1 |

The bit map on PDF p. 10 (Hardware 6) labels these bits `Page Memory`,
`Fix Upr`, `Memory Bit 1`, `Memory Bit 0`, `Invert Video`, `80/64`, `Select
Bit 1` and `Select Bit 0`. The 4P section (PDF p. 86) gives the expanded
names above; xtrs `trs_memory.c`/`trs_io.c` uses the same decoding. **[C]**

`80/64` is the 80-column video-mode bit. The spec's earlier reference to
"video-mode bits of port `0xEC`" is incorrect: `0xEC` carries FAST, wait-state
and keyboard/video character-set controls, but the 64/80 and page selection
are in `0x84`. **[C]**

### Memory maps (PDF pp. 10–11 and 31; Hardware 6–7 and 29)

| Map | `0000–37FF` | `3800–3BFF` | `3C00–3FFF` | `4000–F3FF` | `F400–F7FF` | `F800–FFFF` |
|---|---|---|---|---|---|---|
| 0 (Model III) | ROM, except `37E8–37E9` printer status | keyboard | video, 1K page selected by bit 7 | RAM | RAM | RAM |
| 1 | RAM | keyboard | video, 1K page selected by bit 7 | RAM | RAM | RAM |
| 2 | RAM | RAM | RAM | RAM | keyboard | video, all 2K |

Map 3 is all RAM (`0000–FFFF`). **[C]** A 16K machine has only map 0. The
ROM is 14K in three parts (8K + 4K + 2K) and is present only in map 0
(PDF p. 11; Hardware 7). In map 0, `0x37E8–0x37E9` are the memory-mapped
printer-status alias; `0x37EA–0x37FF` remain ROM. **[C]**

For a 64K machine, bits 4–6 are ignored: there is only one set of 32K RAM
halves. With 128K, the three bank bits form the command
`(value >> 4) & 0x07`, decoded by xtrs as follows. **[C per xtrs]**

| Bits 6–4 | Effect |
|---|---|
| `000` | banking disabled: both halves map to physical bank 0 |
| `010` | source lower 32K of upper 64K replaces destination upper 32K |
| `011` | source upper 32K of upper 64K replaces destination upper 32K |
| `110` | source lower 32K of upper 64K replaces destination lower 32K |
| `111` | source upper 32K of upper 64K replaces destination lower 32K |

The manual's names are `SRCPAGE` (bit 4), `ENPAGE` (bit 5) and `DESPAGE`
(bit 6). Other combinations are not defined by xtrs and should be treated
as no-op/preserve-last-state until a hardware probe says otherwise. **[S]**

**Video-page order in map 2:** the manual says the whole 2K video RAM
appears at `0xF800–0xFFFF` and xtrs implements that directly. trs80gp instead
splits it into two 1K pages selected by `OPREG` bit 7 (reversed page order).
The preserved TRSDOS 6 and LS-DOS 6 screens render correctly with the manual's
contiguous page-0/page-1 order at `0xF800`; LS-DOS continues to render after
switching to map 3 (`0x84 = 0x87`), so the reverse-page variant is not needed
for these images. **[C by preserved-image boot]**

## `MODOUT*` — mode output latch, port `0xEC` write (PDF pp. 10, 20, 84; Hardware 6, 16, 82)

| Bit | Name | Meaning |
|---|---|---|
| 7 | — | Undefined |
| 6 | `FAST` | 0 = 2.02752 MHz, 1 = 4.05504 MHz; mirrored at port `0xFF` bit 6. RTC rate is 30 Hz slow, 60 Hz fast. **[C]** |
| 5 | `DISWAIT` | 0 = no CPU wait states, 1 = waits enabled while accessing active video RAM; mirrored at `0xFF` bit 5. Same raw-latch sense as the Model III bit, despite the name. **[C]** |
| 4 | `ENEXTIO` | 1 enables the external I/O bus; mirrored at `0xFF` bit 4 |
| 3 | `ENALTSET` | 1 enables the alternate character set; mirrored at `0xFF` bit 3 |
| 2 | `MODSEL` | 1 = 32/40-column double width, 0 = 64/80 columns; mirrored at `0xFF` bit 2 |
| 1 | `CASMOTORON` | Cassette motor relay (on desktop Model 4); mirrored at `0xFF` bit 1 |
| 0 | — | Undefined |

Conflicts resolved:

- The detailed "MOD OUT" entry on printed page Hardware 16 omits `FAST` and
  calls bit 5 `DISWAIT`. The port bit map on Hardware 6 shows `CPU Fast` in
  bit 6; the gate-array section says `MODOUT` contains `FAST`; and the 4P
  port description on Hardware 82 explicitly defines bit 6 as `FAST`. Use
  bit 6 = `FAST`. **[C]**
- Hardware 82 (4P) calls bit 5 reserved and the port bit map leaves it blank,
  but Hardware 16 and the `0xFF` read-back both define `DISWAIT`. Use bit 5
  = `DISWAIT` for the desktop Model 4; for the 4P it may be hard-wired.
  The TRM bit definition and trs80gp traces make 1 the wait-enabled state,
  so the emulator keeps the raw name but treats it as an enable. **[C/S]**

Any read of `0xEC–0xEF` clears the RTC interrupt latch. Reads return `0xFF`
in xtrs; software recovers the latch through port `0xFF` bits 5–1 plus bit 6
for `FAST`. **[C]**

## Interrupt ports (PDF pp. 20–21; Hardware 16–17)

### `0xE0` read — `RDINTSTATUS*` (active low)

A clear bit means that source is interrupting; idle reads `0xFF`. **[C]**
This matches the Model III correction already recorded in
`docs/trs80-model-3/port-tables.md`.

| Bit | Source |
|---|---|
| 7 | Undefined |
| 6 | RS-232 error |
| 5 | RS-232 receive |
| 4 | RS-232 transmit |
| 3 | I/O bus |
| 2 | RTC |
| 1 | 1500-baud cassette falling edge |
| 0 | 1500-baud cassette rising edge |

### `0xE0` write — `WRINTMASKREG*`

Active high enables: bit 6 RS-232 error, bit 5 receive, bit 4 transmit,
bit 3 I/O bus, bit 2 RTC, bit 1 cassette falling, bit 0 cassette rising.
**[C]** Only one cassette edge latch may be enabled at a time.

### `0xE4` read — `RDNMISTATUS*`

All status bits are active low (0 = asserted). **[C]**

| Bit | Source |
|---|---|
| 7 | Disk `INTRQ` |
| 6 | Disk `DRQ` in the original-Model-4 description; motor-off/timeout in the gate-array and Model III descriptions |
| 5 | `RESET*` asserted (front-panel reset) |

The Model III implementation already models bit 6 as motor timeout. The
1985 manual uses both meanings in different sections. Keep the existing
motor-timeout model for Model 4 compatibility and revisit only if a DOS
driver depends on DRQ-as-NMI. **[S]**

### `0xE4` write — `WRNMIMASKREG*`

Bit 7 enables Disk `INTRQ` → NMI; bit 6 enables the bit-6 source above.
**[C]** As on the Model III, the emulator latches an NMI on an enabled
low-to-high edge and clears it when the status/command port is read.

## Floppy controller (PDF pp. 7–9, 21, 50–51)

`0xF0` status/command, `0xF1` track, `0xF2` sector, `0xF3` data; `0xF4`
drive select. **[C]**

| `0xF4` bit | Name | Meaning |
|---|---|---|
| 7 | `FM*/MFM` | 0 = single density (FM), 1 = double density (MFM) |
| 6 | `WSGEN` | 1 = generate FDC wait states |
| 5 | `PRECOMP` | 1 = write precompensation |
| 4 | `SDSEL` | 0 = side 0, 1 = side 1 |
| 3–0 | drive select | drives 4–1 |

Original PAL Model 4 boards use an FD1793 on a separate card; gate-array
boards and the 4D use a WD1773 on the main board. The 1773 is advertised as
software-compatible with the 1793; the practical differences are step/settle
timing and the Ready/precomp line. **[C/S]** The emulator fits a `WD1773`
profile for the Model 4: 6/12/20/30 ms steps, 30 ms E/V settle and a
24-cycle register-commit interval, while the Model III `WD1793` profile keeps
6/12/20/40 ms, 15 ms E and no added commit interval. Port `0xF4` bit 5 is
latched as host precomp only; flux-level precomp is out of scope.
`tests/test_wd1773.py` pins the profile split.

## Cassette, sound, printer and 4P additions

- `0xFF` read = `(mode_latch & 0x7E) | cassette_500_bit << 7 |
  cassette_1500_state`, with the port-`0xEC` bits mirrored in 5–1 and FAST
  in bit 6. Reading clears the 1500-baud edge latches. **[C]** The Model III
  cassette layer already implements this law; Model 4 adds the FAST mirror.
- `0x90–0x93` write latches bit 0 to the piezo sounder. **[C]**
- `0xF8–0xFB` printer port and the map-0 `0x37E8`/`0x37E9` aliases are
  unchanged from the Model III. **[C]**
- `0x9C` bit 0 (4P only) maps the 4K boot ROM in (1) or out (0) in maps 0/1;
  maps 2/3 hide it. **[C]** The 4P also has no cassette circuit, two drive
  selects only, and routes `0xFF` bit 0 to the sounder when the cassette
  motor bit is off. These are 4P-only follow-on items.

## Video and timing notes

- 64×16 uses a 10.1376 MHz shift clock and 12 scan lines per character;
  80×24 uses 12.672 MHz and 10 scan lines per character. Both derive from
  the 20.2752 MHz master clock. **[C]**
- The 2K video RAM is shared with the 68045 CRTC; CPU access is delayed to
  avoid display "hashing". `DISWAIT` controls the wait generation on the
  desktop Model 4. **[C]**
- 80-column mode and inverse video are `0x84` bits 2 and 3; 32/40-column
  double width and alternate character set are `0xEC` bits 2 and 3. **[C]**
- The original PAL board stretches the fast-clock M1 cycle; the gate-array
  board runs a clean 4.05504 MHz. Gate Array timing is the reference model;
  PAL wait states are a documented approximation knob. **[S]**
