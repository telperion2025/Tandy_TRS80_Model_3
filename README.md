# Tandy TRS-80 Family Emulator

From-scratch emulator of the Tandy TRS-80 family, in Python, targeting macOS and Linux. It supports the **Model III**, **Model I (1977)**, **Model II (1980)** and **Model 4 (1983)**, including Model III compatibility mode and native Model 4 mode.

Design specs: Model III in `docs/trs80-model-3/design-spec.md` (port tables in `docs/trs80-model-3/port-tables.md`, reference data in `docs/trs80-model-3/reference-data.md`); Model I in `docs/trs80-model-1/design-spec.md`; Model II in `docs/trs80-model-2/design-spec.md` (port/interrupt reference in `docs/trs80-model-2/port-tables.md`); Model 4 in `docs/trs80-model-4/design-spec.md` (port/bit reference in `docs/trs80-model-4/port-tables.md`). The concise matrix is `docs/STATUS.md`.

## Quickstart

Python 3.10 or newer is required. The emulator core and test suite are
standard-library only; Tk is needed for `ui/tk_frontend.py`, and curses is
available on macOS/Linux for `ui/curses_frontend.py`.

```sh
python3 -m ui.tk_frontend --model m3
python3 -m ui.tk_frontend --model m1 --level level2
python3 -m ui.tk_frontend --model m2
python3 -m ui.tk_frontend --model m4 --fdc
python3 -m ui.curses_frontend --model m3
```

Run directly from a checkout as above; no installation or third-party package
is required. pytest is optional for collection-based runs (`python3 -m pip
install -e '.[test]'`); no console scripts are installed.

Run the full gate with `python3 tools/run_all_tests.py`; see `tests/README.md`
for pytest scope (pytest does not run the Model 4 gate) and optional external
oracles. The same gate runs in GitHub Actions on Python 3.10 and 3.11 for every
push and pull request.

## Status

**Stage 0 (Z80 CPU core): COMPLETE.**

- `z80/core.py` — full Z80 (NMOS-accurate enough for the Model III):
  table-driven decode for the base / CB / ED pages; DD/FD via virtual HL with
  the +4 T prefix and +8 T displacement timing rules (including the 19 T
  `LD (IX+d),n` special case); DDCB/FDCB with the undocumented
  register-copy semantics; undocumented IXH/IXL/IYH/IYL halves, SLL, and
  `OUT (C),0`; IM0/1/2 and NMI, with a two-stage EI-delay model; X/Y flag
  copying in the 8-bit ALU and rotates, plus WZ/MEMPTR-driven X/Y for
  `BIT n,(HL)`/`BIT n,(IX+d)`; R sticky bit 7.
- `tests/test_z80_core.py` — pytest-collected smoke suite (all pass) plus
  regression checks from the 2026-11-27 review and the Stage 4 `INI` boot-path
  fix.

**M4-1 (Model 4 compatibility boot): COMPLETE.**

- `machine/model4.py` — `Model4Bus(Model3Bus)` adds OPREG `0x84` maps 0–3,
  the 2K video/page view, 128K bank-copy bits, CRTC/sound latches and the
  `0xEC`/`0xFF` FAST bit. Map 0 keeps the validated Model III memory and
  port law; `Model4` uses the 2.0275 MHz / 25 Hz compatibility clock until
  FAST selects the gate-array timing.
- `roms/model4.rom.b64` boots the real Model 4 ROM v1 to BASIC `READY`
  (`Cass ?` → `Memory Size?` → banner), and `PRINT 9` works through the
  shared Tk-free `FrontendController`.
- `tools/run_m4_acceptance.py` drives the **unchanged** Model III Stage 1–5
  suites against `Model4` by swapping the imported machine symbols; the
  only text adjustment is the ROM's `Cass ?` spelling in the harness.
- Verify with `python3 -m tests.test_model4` and
  `python3 -m tools.run_m4_acceptance all`.

**M4-2 (FAST clock + 80×24 core): COMPLETE.**

- `0xEC` FAST switches `Model4` to 4.05504 MHz frames (81100 T) and a 60 Hz
  RTC; `ui/render.py` adds the 640×192 / 8×8 80-column geometry, MODSEL's
  40-column layout, inverse-text decoding and the map-2 2K page view, and
  `ui/tk_frontend.py --model m4` draws it.

**M4-3 (preserved DOS boot): COMPLETE for the curated disks.**

- With `--fdc`, the curated TRSDOS 6.02.01 and LS-DOS 6.03.01 images boot
  through the real Model 4 ROM, accept `01/01/80` (plus `12:00:00` for LS-DOS)
  and reach `TRSDOS Ready` / `LS-DOS Ready`. TRSDOS stays in map 2 (OPREG
  `0x86`); LS-DOS switches to map 3 (OPREG `0x87`) after setup. The 80×24
  text helper follows both maps.
- The curated CP/M 3 image boots to `A>` after the date/time prompts, runs
  `DIR` and executes the on-disk `DATE.COM` application
  (`tests/test_model4.py cpm`). The preserved Montezuma CP/M 2.2 disk boots
  to `A>`, renders its inverse-video banner and runs `DIR`
  (`tests/test_model4.py cpm22`). Wiring `DR` as a plain latch even while the
  WD1793 is BUSY fixed the bootstrap's overlapping seek loads.
- A clean-room Model 4 ROM (`roms/model4-synthetic.rom.b64`) and JV3 disk
  (`disks/model4-synthetic.dsk`) boot end-to-end without preserved code: the
  ROM shows an 80×24 monitor, `DIR` lists a synthetic directory and `B` reads
  the disk boot sector through the shared 179x port law
  (`tests/test_model4.py synthrom`). The Model 4 fits a WD1773 timing profile
  (30 ms r=3 step, 30 ms E/V settle and a 24-cycle register-commit interval)
  while the Model III keeps the FD1793 values (`tests/test_wd1773.py`);
  flux-level precomp remains intentionally unmodelled.

**M2 (Model II, 1980): COMPLETE for the v2 scope.**

- `model2/` adds the port-I/O business-machine bus, boot-ROM gate, bank/VRAM
  latch, 80×24 and 40×24 VRAM text, clean-room character table, serial
  keyboard translation tables, WD1791 FDC, mixed-density 8" DMK/IMD media,
  Z80 DMA, CTC, FDC PIO and RTC NMI. The live display is rendered from the
  fixed CPU origin `FD00` (VRAM offset `0x500`).
- Preserved TRSDOS 2.0b boots through `Enter Date`, `Enter Time` and
  `TRSDOS READY`, and accepts `DIR`. The preserved-image path is opt-in via
  `MODEL2_TRSDOS_DISK`; the committed handoff ROM and synthetic disks are
  clean-room equivalents.
- The preserved TRSDOS 2.0b image is intentionally **not committed**; the
  opt-in `MODEL2_TRSDOS_DISK` test accepts a local copy with SHA-256
  `c41e626f79acbb77e18a93a92407619d09f263bac8682cfbf365404c23f2dde6`.
  The committed handoff ROM and synthetic disks are clean-room equivalents.
  Verify with `MODEL2_TRSDOS_DISK=... python3 -m tests.test_model2_handoff`;
  `python3 -m tests.test_model2`, `test_model2_fdc.py`, `test_model2_keyboard.py`,
  `test_model2_input.py`, `test_model2_glyphs.py`, `test_model2_boot.py`,
  `test_model2_dma.py` and `test_model2_frontend.py` cover the rest.
- Model 12/16, Tandy 6000, hard disks, the graphics expansion board, banked
  RAM beyond base, sound and cycle-exact timing are out of scope. The Model II
  has no cassette port, so cassette actions report unsupported; save states
  are supported like the other machines.

**Stage 2 (cassette port): COMPLETE for the tape interface.**

- `machine/cassette3.py` — the cassette hardware: motor on the 0xEC mode
  latch bit 1, data on OUT 0xFC-0xFF bits 1-0, IN 0xFF =
  `(mode latch & 0x7E) | flipflop<<7 | 1500-state bit 0`. The 1500-baud
  read is INTERRUPT-driven (rise/fall latch bits 0x01/0x02, masked, acked
  by IN 0xFF), so scripted tape transitions are delivered by the
  scheduler between instructions.  [C per xtrs + Rev C ROM source]
- `tests/test_stage2_cassette.py` — the real Rev C ROM end to end, BOTH
  baud rates: fast 1500 (the boot default — answering ENTER or 'H' at
  `Cass?`): 256 × 0x55 pilot, 0x7F fast marker, start-bit-framed payload;
  and slow 500 (answering 'L' at `Cass?` sets CASDCB — the baud flag is
  a boot-prompt choice, not a BASIC statement): 83 × 0x00 leader, real
  0xA5 sync, Model I-style pulse law. Both decode to D3 D3 D3 + filename
  + program image byte-identical to RAM, and both re-inject as tape →
  CLOAD → LIST. Plus the keyboard SHIFT-table regression (`"` is
  SHIFT+2, SHIFT+@ is a backtick; the old map's quote gave `?SN Error`).
  `python3 -m tests.test_stage2_cassette`

**Stage 1 (Model III machine layer + ROM boot): COMPLETE.**

- `machine/bus.py` — memory map (14 K ROM, keyboard strobe 0x3800-0x3BFF,
  VRAM 0x3C00-0x3FFF, 48 K RAM), I/O ports 0xE0-0xFF. Interrupt status
  port 0xE0 reads are **active low** (proved by the ROM's POLL dispatcher
  at 0x35C2, which branches on clear bits; idle bus reads 0xFF). With no
  FDC fitted the disk window floats high (0xFF), so the cold-boot probe at
  0x3492 falls through to `Cass?` exactly as a diskless machine does.
- `machine/video.py` — 64x16 text model, `screen_text()` for tests.
- `machine/keyboard.py` — 8x8 matrix with ghost-key synthesis; pressed
  keys read back as **set bits**, verified against the ROM scan decode
  (KEYDWN at 0x33F8, change-detect against the per-row rollover table at
  0x4036).
- `machine/model3.py` — frame/timing loop: 2.0275 MHz, 40550 T/frame,
  RTC interrupt every 81100 T (25 Hz, 50 Hz machine), IM1 dispatch.
- `tests/test_stage1_boot.py` — boots the **real Rev C ROM** through
  `Cass?` -> `Memory Size?` -> `Radio Shack Model III Basic /
  (c) '80 Tandy / READY`, exercises the QINLIN line editor echo, a `CLS`
  round-trip, and `PRINT 9` (full expression evaluation). All pass.
  `python3 -m tests.test_stage1_boot`
- `tools/zex_runner.py` — ZEXDOC/ZEXALL harness (fake BDOS, flat 64 K) with
  strict JSON/base64 checkpoints (`--save/--load`) so the multi-hour
  pure-Python passes can be run in chunks. It exits 0 only on an explicit
  success marker and warm boot. The suites are GPL-2.0, not public domain;
  fetch `zexdoc.com`/`zexall.com` from the `agn453/ZEXALL` GitHub repo.

**Stage 3 (ROM BASIC regression): COMPLETE.**

- `tests/test_stage3_basic.py` — boots the **real Rev C ROM** and drives the
  interpreter directly: `2+3*4` (precedence), `(2+3)*4`, `10/4`, `INT`,
  `ABS`, `SQR`, `LEN`, a `FOR`/`NEXT` sum to 55, `CHR$` and string
  concatenation, `POKE 15360` / `PRINT PEEK(15360)`, and the manual's
  64-character graphics loop (`FOR I=128 TO 191:POKE 15360+I-128,I:NEXT I`).
  All pass with the full suite. `python3 -m tests.test_stage3_basic`
- `machine/video.py` — `graphics_rows()` decodes the Model III's 64
  semigraphics codes into the documented 2×3 squot pattern (bit 0/1 top
  pair, 2/3 middle, 4/5 bottom; `0x80` blank, `0xBF` all lit). The text
  view still blanks graphics bytes so the blinking cursor does not break
  Stage 1's `READY\n>` assertion.

**Stage 4 (floppy / disk boot): COMPLETE, including preserved TRSDOS 1.3 /
LDOS 5.3.1 / NEWDOS/80 2.0 / DOSPLUS 3.5 boots.**

- `machine/fdc.py` — WD1793 registers at `0xF0-0xF3` (status/command, track,
  sector, data): Type I restore/seek/step, Type II sector read/write, Type III
  address/track read and track write, and Type IV force interrupt. Type I
  status reports TRACK ZERO/INDEX; Type II/III report DRQ, lost data, CRC,
  record-not-found and deleted DAM. DRQ/INTRQ follow the byte transfers and
  commands are timed from a 1 MHz FDC clock derived from CPU T-states.
- `machine/disk.py` — JV1 and DMK reuse the Model I parsers; JV3 adds the
  2901 three-byte header block, per-sector density/side/DAM/size flags and
  write-back. `load_image()` **fingerprints the bytes first** because `.DSK`
  is a generic extension that may hold JV1, JV3 or DMK.
- `machine/bus.py` / `machine/model3.py` — `Model3(rom, fdc=True)` or
  `model.mount_disk(drive, image)` opts in the controller; `0xF4` carries
  density/side/drive select, `0xE4` carries the active-low NMI status and
  INTRQ mask, and `bus.tick(ts)` advances the FDC between instructions.
  The default remains diskless: no controller, `0xF0-0xF3` read `0xFF`,
  unchanged `Cass?` boot.
- `machine/minidos.py` — a clean-room 256-byte synthetic boot sector in
  track 0 sector 1 of a double-density JV3 disk. It is **not** TRSDOS,
  LDOS, NEWDOS or DOSPLUS code: it prints a banner, accepts `DIR` from the
  real keyboard matrix and prints a synthetic listing. The real Rev C ROM
  performs the disk probe, restores drive 0 in MFM, waits for index pulses,
  copies the sector into `0x4300` with two `INI`s per loop, rewinds the NMI
  vector at `0x4049` to `RETN` and jumps to the loaded sector. [C]
- `disks/minidos-jv3.dsk` / `disks/minidos-dmk.dsk` — committed clean-room
  boot media in two containers (JV3 and DMK, both double density and both
  bootable by the real ROM). Regenerate with `tools/make_synthetic_disks.py`;
  see `disks/README.md`. Proprietary system disks may also be committed
  under the repository's ROM and disk-image policy (below).
- `tests/test_stage4_floppy.py` — diskless regression, .DSK fingerprinting,
  JV3 write-back/format (data + deleted DAM), WD1793 register/status/NMI
  checks (Step, Write Track, DRQ watchdog, motor timeout, E4 latch),
  booting both committed `.dsk` files, and the real-ROM boot → `MINIDOS`
  → `DIR` acceptance test.
  `python3 -m tests.test_stage4_floppy`
- **DOS boot**: the previous rule against committing proprietary system
  disks (TRSDOS 1.3 / LDOS 5.3 / NEWDOS/80 / DOSPLUS) is **deprecated** —
  they may now be committed for development and testing under the ROM and
  disk-image policy below. Disassemblies and format docs were used as
  behavioural references only. `tests/test_model3_preserved_dos.py` boots all
  four committed images through the real ROM and WD1793 and exercises `DIR`;
  `COPY` is outside the curated acceptance set.

## Model I (1977) extension

**Stage M1-1 (Model I machine layer + ROM boot, Level I and Level II): COMPLETE.**

- `model1/bus.py` — Model I memory map: ROM 0x0000-0x2FFF (4 K Level I or
  12 K Level II), VRAM 0x3C00-0x3FFF (1 K), keyboard rows 0x3800-0x3BFF
  (all rows OR-ed, not one-hot like the Model III; empty sockets read
  0xFF), interrupt latch 0x37E0-0x37E3 (memory-mapped, **active high**;
  read returns status AND acks the timer bit; WRITE = drive/side select,
  not a mask; M1_TIMER_BIT 0x80, M1_DISK_BIT 0x40), printer 0x37E8,
  cassette select 0x37E4, FDC 0x37EC-0x37EF (floating 0xFF unless an EI
  is fitted). The emulator-only interrupt mask is port 0xE0.
- `model1/video.py` — the Model I video byte decode: 64-glyph character
  ROM indexed by bits 5-0 with bits 6-7 selecting two 64-glyph halves.
  Level II stores letters at 0x01-0x1A (bit 6 cleared); Level I stores
  plain ASCII 0x40-0x5F; both decode identically. 0x80-0xBF = 2x3 block
  graphics; 0xC0-0xFF is another copy (bit 6 undecoded on real hardware)
  [C per xtrs `trs_screen_write_char`, settled 2026-11-27].
- `model1/keyboard.py` — Model I matrix (same rows as the Model III
  except row 7 = LSHIFT only, plus `[ \ ] ^ _` at row 3 bits 3-7); both
  shift keys at (7,0).
- `model1/machine.py` — 1.774080 MHz, 29568 T/frame (60 Hz), timer
  interrupt every 44352 T (40 Hz). `type_line` uses 3-frame key holds
  (the Level II KBDDRV scan at 0x03E3 is change-detect with debounce;
  2-frame holds drop keystrokes).
- `model1/cassette.py` — the cassette port 0xFF hardware: OUT bit 3 =
  screen-mode latch / bit 2 = motor / bits 1-0 = data; IN =
  `(modesel?0x7F:0x3F)|flipflop`. Write pulses are captured as T-stamped
  events, input comes from a scripted transition timeline. Verified
  cycle-exact against the Level II ROM source (CTPULS 227 T half-pulses).
- `tests/test_model1_cassette.py` — the real ROMs' own CSAVE/CLOAD:
  Level II round trip (CSAVE captured → decoded: 255×00 leader, A5 sync,
  D3D3D3 header, filename char, program image byte-identical to RAM →
  re-injected as tape → CLOAD → LIST shows the program) and the Level I
  250-baud round trip (128×00 leader, A5 sync, big-endian `4200`/end
  addresses, verbatim program image, zero-sum checksum → CLOAD → LIST).
  All pass. `python3 -m tests.test_model1_cassette`
- `tests/test_model1_boot.py` — boots the **real Level I and Level II
  ROMs** to READY on both, types `PRINT 9` and gets ` 9`, checks the
  Level II banner strings, keyboard OR-decode, interrupt-latch semantics,
  and BREAK at READY (Level I reprints READY, Level II re-prompts with
  `>`; both abandon a partial line). All pass.
  `python3 -m tests.test_model1_boot`

**Stage M1-3 (Expansion Interface): COMPLETE, including preserved TRSDOS 2.3
boot.**

- `model1/fdc.py` — WD1771 Type I-IV commands at memory `0x37EC-0x37EF`:
  restore/seek/step, read/write sector, read address, read/write track,
  force interrupt; drive select at `0x37E0-3`, INTRQ → latch bit `0x40`,
  and 1 MHz FDC timing driven from CPU T-states in `Model1.step()`.
- `model1/disk.py` — synthetic JV1 and DMK images (read/write, interleave,
  IDAM pointers, CRC checking). JV1/DMK loaders are format-aware;
  proprietary disk images may be committed under the ROM and disk-image
  policy (see the main README).
- `model1/ei.py` — TR1602-style RS-232 at ports `0xE8-0xEB` (TX/RX FIFOs,
  baud/line control) and Tic-Toc-80/MSM5832 BCD clock at `0x37DC-0x37DF`.
- `Model1(rom, ei=True)`, `bus.attach_expansion_interface()` and
  `bus.mount_disk()` fit the EI. The default machine remains diskless, so
  all M1-1/M1-2 behaviour is unchanged.
- `tests/test_model1_ei.py` — diskless float checks, FDC seek/read/write/
  interrupt checks, JV1/DMK images, Read Address interleave, UART loopback
  and clock register checks. All pass; the full existing suite still passes.
- **TRSDOS 2.3 boot**: `tests/test_model1_trsdos.py` boots the committed
  preserved system disk end to end through the stock 12K Level II ROM and EI,
  reaching `DOS READY` and running `DIR`. No separate EI boot ROM is needed in
  this path. The same test pins the WD1771 command-dependent bit-2 law:
  TRACK ZERO for Type I/IV, LOST DATA for Type II/III; the previous
  always-on TRACK ZERO bit made TRSDOS abort with `DISK ERROR`.

**Stage M1-4 (video pixels, cassette-aux sound, golden timing log): COMPLETE;
golden timing externally cross-checked against trs80gp 2.5.8.**

- `model1/font_data.py` — the stock Model I CG bitmap (xtrs CG 1, MCM6674-
  derived with arrows) with the original copyright notice retained.
- `model1/video.py` — `cg_index()` models the Z30 gate that reconstructs the
  unstored VRAM bit 6 from bits 7/5 on every write; `framebuffer()` renders
  the 128×48 logical squot grid (0x80–0xBF / 0xC0–0xFF aliases) and
  `physical_framebuffer()` renders the 384×192 dot raster from the CG font.
  `screen_text()` is unchanged, so M1-1/M1-3 boot assertions still pass.
- `model1/cassette.py` — with the cassette motor OFF, port 0xFF data bits
  drive the 1-bit DAC ("game sound"): level table `{0:127, 1:254, 2:0,
  3:127}` at 11,025 Hz, with T-stamped `sound_events` and 8-bit `sound_pcm`.
  A motor-on edge switches back to tape; M1-2 pulse capture is untouched.
- `tools/timing_log.py` + `tests/golden/model1_timing.json` — deterministic
  boot → `READY` → `PRINT 9` → `9` → `READY` log for both real ROMs, with
  key matrix events and port/sound events stamped in machine T-states.
  `--verify` reproduces the golden bit-for-bit. External trs80gp 2.5.8 bus
  traces match the boot/READY and `PRINT 9` instruction streams cycle-for-
  cycle; see `docs/trs80-model-1/trs80gp-comparison.md` and
  `tools/compare_trs80gp_trace.py`. A targeted `tools/r_register_probe.py`
  also settled R-register increments against trs80gp 2.5.8.
- `tests/test_model1_polish.py` — CG gate/glyph checks, semigraphics and
  physical raster checks (including the 3×4-dot squot), DAC law/PCM timing
  and motor-on switch checks, and the golden-log verification. All pass.

**Stage 5 (polish): COMPLETE for cassette containers, MODSEL, save states
and host-key coverage; external trs80gp timing cross-check complete.**

- `media/cassette_media.py` — shared, machine-independent CAS/WAV layer. It
  converts captured `out_events` ↔ edge timelines ↔ CAS byte streams ↔ mono
  8-bit PCM WAV, for Level I 250, Level II/Model III 500 and Model III 1500
  baud. `CassetteFormat` builds synthetic Level I / Level II / Model III
  files; `load_cas()` fingerprints leaders/sync words and `load_wav()`
  recovers both the edge list and CAS bytes. No proprietary tape image is
  shipped. `media/wav_to_transitions()` produces machine-ready
  `in_transitions` for either cassette port.
- `tests/test_stage5_media.py` — host-side round trips in all four dialects
  (CAS → pulses → WAV → pulses → CAS byte-for-byte) plus four ROM-driven
  end-to-end checks: Model I Level I/II and Model III 500/1500 CSAVE → WAV →
  CLOAD → LIST. `python3 -m tests.test_stage5_media`
- `state.py` — explicit versioned snapshots in a strict JSON/base64 document
  with a fixed magic header. CPU scalars (including WZ/MEMPTR) use a key
  whitelist; machine clock, RAM/VRAM, keyboard, cassette, interrupt latches,
  MODSEL and idle FDC registers are included. The ROM is stored only as a
  SHA-256 digest, mounted media is verified by content hash as well as path,
  unknown fields and type tags are rejected, and in-flight FDC commands are
  refused. All four machines expose `save_state()` / `load_state()`, plus
  `state.save_file()` / `state.load_file()`. Loading never executes pickle
  payloads (`tests/test_save_state_security.py`).
- `machine/video.py` / `model1/video.py` — `screen_text_32()` renders the
  latched 32-column MODSEL view by doubling characters; `screen_text()` is
  deliberately unchanged so every earlier acceptance assertion still holds.
- `machine/keyboard.py` / `model1/keyboard.py` — `typing_key()` maps host
  characters to matrix key + SHIFT for lowercase letters and all supported
  shifted punctuation. Both `type_line()` implementations use it; uppercase
  timing/pulses are unchanged, so the golden timing log still matches.
  `tests/test_stage5_polish.py` covers keys, MODSEL and save states.

**Stage 6 (host frontends): COMPLETE — one controller drives all four models.**

- `ui/frontend.py` — a Tk-free `FrontendController` that owns all machine
  interaction: cold-boot to READY/prompt, live frame stepping, key
  press/release through the real matrix/serial + SHIFT tables, CAS/WAV import
  with motor-triggered delivery, CSAVE capture and CAS/WAV export,
  save-state save/load, and host-side printer capture and cassette-aux sound
  capture/export where the selected machine supports them. Keeping it
  Tk-free means the whole frontend can be acceptance-tested headlessly.
- `ui/keymap.py` — maps Tk `keysym`/`char` pairs to matrix key + SHIFT. Physical
  Shift is deliberately ignored: the typed character's case (and punctuation
  such as `!` vs `1`) drives the ROM shift tables, avoiding the uppercase-with-
  SHIFT matrix error. Escape = BREAK, Home/Clear = CLEAR; arrows, F1-F3,
  CONTROL and CAPS are matrix keys. [S]
- `ui/render.py` — PPM conversion for the Model I 384×192 dot raster (loaded
  into `tkinter.PhotoImage`), cell/geometry helpers for the Model III/4 64×16
  and 80×24 text grids, MODSEL's 32-column layout, and the Model II 80×24 /
  40×24 VRAM grid with reverse video. No proprietary font data is copied into
  the frontend.
- `ui/tk_frontend.py` — the Tk app: live display, status bar, View-menu line
  printer and sound-monitor panels (text save / 8-bit WAV export), plus menus
  for reset, CAS/WAV load, CSAVE capture/export, save states and zoom. Run it with
  `python3 -m ui.tk_frontend --model m3`,
  `python3 -m ui.tk_frontend --model m4`,
  `python3 -m ui.tk_frontend --model m2`, or
  `python3 -m ui.tk_frontend --model m1 --level level2` (`--level level1`,
  `--ei`, `--fdc`, `--rom`, `--disk`, `--scale` and `--no-boot` are also
  available). Model 4 starts in the 64×16 compatibility grid and switches to
  80×24 when software sets OPREG bit 2. Model II boots the clean-room synthetic
  ROM/disk pair by default; `--rom` and `--disk` select other media.
- `ui/curses_frontend.py` — a text frontend over the same controller, for
  terminals without Tk. It renders `screen_text()` plus a status/key-help
  line; printable keys use the ROM shift tables and arrows/F1-F3/CLEAR/BREAK
  use curses key codes. Run it with
  `python3 -m ui.curses_frontend --model m3` (or `m4`, `m2`, `m1`, `--fdc`,
  `--rom`, `--disk`). F10 or Ctrl-C quits.
- `tests/test_stage6_frontend.py` — headless acceptance: key-map/rendering
  helpers, plus real-ROM boots, host typing, CSAVE → CAS/WAV → CLOAD → LIST for
  Models I and III, MODSEL views, save-state round trips, and printer/sound
  capture with WAV export.
  `python3 -m tests.test_stage6_frontend`
- `tests/test_model2_frontend.py` and `tests/test_curses_frontend.py` — shared
  controller checks for Model II 80×24/40×24 rendering and serial key codes,
  plus curses key mapping, terminal grid rendering and Model 4 80×24 text.
  `python3 -m tests.test_model2_frontend`
  `python3 -m tests.test_curses_frontend`

Documentation navigation: milestone matrix in `docs/STATUS.md`; ROM sources
and behavioural oracles in `resources/`; ROM hashes and provenance in
`roms/README.md`; synthetic and preserved disk inventories in
`disks/README.md`; archived TRSDOS 1.3 conversion sources in
`ia-trsdos13/README.md`; asset licensing/policy in `NOTICE`; and test commands
in `tests/README.md`.

### Z80 core bugfixes of note

1. **`LD (nn),HL` dropped the high byte** (Stage 1): the whole 16-bit value
   went to one `bus.write()` call, which masks to 8 bits. Corrupted every
   ROM pointer built with that opcode (BUFPNT at 0x40A7 got 0x00E8 instead
   of 0x42E8, stalling boot at `Memory Size`). Fixed with two byte writes.
2. **`CCF` did not complement carry** (2026-11-27 review): it copied the
   old carry instead of inverting it. The ROM's CHRGTR tail
   (`cp '0' / ccf / inc a / dec a / ret` at 0x1D8B) relies on the
   complement to classify a numeric character, so every expression
   evaluation (`PRINT 9`) ended in `?SN Error`. Root cause traced with a
   single-step trace to EVAL/FRMPRN at 0x252C-0x2335.
3. **`DAA` subtract branch** (2026-11-27 review): carry came from
   `c_in` only (should include the *original* A > 0x99) and H used
   `lo > 9` (should be `h_in and lo <= 5`). Now matches the openMSX
   reference table across all 2048 (A, N/H/C) combinations.
4. **`ADD HL,rp` preserved N** (2026-11-27 review): the real Z80 clears
   N. Matters to BASIC's FIN *10 chain (`ADD HL,HL` / `ADD HL,DE`).

Each fix has a regression check in `tests/test_z80_core.py`.

### Known issues / next

- ZEXDOC/ZEXALL: **historical full clean pass**. Both external suites reached
  `Tests complete` and warm boot after 5,764,169,474 instructions with zero
  CRC `ERROR` lines. The binaries are not committed (GPL-2.0), so this exact
  count is an observed historical result rather than something the repository
  can rerun by itself; `tools/zex_runner.py --save/--load` uses strict
  JSON/base64 checkpoints for long runs and now fails loudly on any `ERROR` or
  missing success marker.
- R-register timing is settled: targeted trs80gp 2.5.8 readback probes show
  +1 per opcode-byte fetch, +2 for DD/FD/CB/ED-prefixed instructions and
  LDIR iterations. `tools/r_register_probe.py` reproduces the check, and
  `tests/test_z80_core.py` locks it down. The old +2/instruction model and
  the swapped ED 47/4F/57/5F opcode mapping are gone.
- `BIT` X/Y is settled: register forms use the operand byte, memory forms use
  WZ/MEMPTR bits 13/11. `tools/bit_flags_probe.py` matches trs80gp 2.5.8 on
  64 cases; INI/IND and OUTI/OUTD undocumented flags are settled too.
- Model III video wait states are cycle-driven: the Z80 core reports each
  memory M-cycle's WAIT-sample T-state and the bus holds VRAM accesses until
  BLANK*, fitted against trs80gp 2.5.8 (`tests/test_video_timing.py`). The
  character-generator blank-line gate is pinned to the traced WAIT behaviour
  rather than separately suppressed; Model I has no video wait states, and
  Model II timing is intentionally coarse.
- Model I: BREAK verified as a plain matrix key (6, bit 2; no NMI path)
  and at READY through the real ROMs (Level I reprints `READY`, Level II
  re-prompts with `>`; both abandon a partial line). Cassette unit select
  0x37E4 is recorded (unit-2 hardware unmodelled), and 0xC0-0xFF video
  aliasing is settled: another copy of 0x80-0xBF per xtrs
  `trs_screen_write_char` [C]. Cassette port M1-2 complete: Level II and
  Level I CSAVE→CLOAD round trips both verified. M1-4 pixel renderer and
  cassette-aux sound are in place, and Stage 5 adds `.cas`/`.wav`
  import/export for both cassette dialects.

Next: the curated milestones are complete. Model I boots preserved TRSDOS
2.3; Model III boots preserved TRSDOS 1.3, LDOS 5.3.1, NEWDOS/80 2.0 and
DOSPLUS 3.5; Model 4 boots TRSDOS 6 / LS-DOS 6.3 and both CP/M 3 and
Montezuma CP/M 2.2, with on-disk `.COM` execution verified. The WD1773 uses a
registered step/settle/commit profile distinct from the FD1793; flux-level
precomp remains intentionally unmodelled. Model II v2 boots preserved TRSDOS
2.0b to `TRSDOS READY`; its interrupt/CRT timing is functional rather than
cycle-exact. The Tk frontend in `ui/` supports all four machines, including
optional line-printer and cassette-aux sound panels, and
`ui/curses_frontend.py` provides the same machine control in a terminal when
Tk is unavailable.

## ROM and disk-image policy

The original rule prohibiting ROM and disk images in this repository is
superseded, with one clear rule: preserved images may be committed here **only
as checksummed development references** for boot, regression and acceptance
testing. They are not covered by the MIT license for original source code, and
this project makes no legal claim that they are freely redistributable.
Unless informed otherwise, the maintainers treat these discontinued images as
presumed abandonware for this limited use. Rights holders who object should
open a repository issue; the file will be removed promptly.

Sources and hashes are pinned in `roms/README.md`, `disks/README.md`,
`ia-trsdos13/README.md` and `NOTICE`; the preserved files are named explicitly
there, and unnamed new images are not covered by this policy. Clean-room
synthetic ROMs and disks are original MIT-covered assets and remain the
preferred portable alternative; preserved originals are not needed to build or
run the emulator.
