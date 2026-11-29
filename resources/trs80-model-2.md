# TRS-80 Model II — Curated Resources

Companion to `docs/trs80-model-2/design-spec.md` and
`docs/trs80-model-2/port-tables.md`. Sources below were used for Stage M2-0
curation. ROM/system-disk preservation policy is the same as for Models
I/III/4: checksum-verified, base64-wrapped, private to this repo.

## Primary hardware documentation

- **TRS-80 Model II Technical Reference Manual (1980, Radio Shack)** — CPU,
  FDC/printer and video/keyboard board theory, port tables, memory decode and
  boot diagnostics. Searchable OCR derived from the pski archive:
  [PDF](https://raw.githubusercontent.com/pski/model2archive/master/Hardware/Model_II_Technical_Reference_Manual.pdf)
  (local OCR: `m2_ocr_cpu.txt`, `m2_ocr_fdc.txt`, `m2_ocr_video.txt`,
  `m2_ocr_memory.txt`, `m2_ocr_keyboard.txt`, `m2_ocr_sys.txt` in the OpenCode
  temp dir).
- **TRSDOS-II Disk Operating System Reference Manual** — TRSDOS II 4.x
  behaviour, display readback/reverse-video semantics and file formats:
  [PDF](https://raw.githubusercontent.com/pski/model2archive/master/Hardware/Model_II_Disk_Operating_System_Reference_Manual.pdf).

## Boot ROM and firmware reconstruction

- **Eric Smith's TRS-80 Model II boot-ROM reconstruction** —
  [trs80m2boot.zip](https://electrickery.nl/comp/trs80m2/trs80m2boot.zip)
  (`boot_v1.asm`, `boot_v3.asm`, `boot_v5.asm`, `m2.inc`; local copy in
  `trs80m2boot/`). Resolves ROM size, low-memory RAM test, CRTC init, 26×128
  track-0 read into `0x0E00`, `BOOT`/`DIAG` signatures and jump to `0x1004`.
- **Eric Smith's CPU ROM symbols/disassembly** —
  [m2_cpu_roms.zip](https://electrickery.nl/comp/trs80m2/m2_cpu_roms.zip)
  (`M2_symbols.asm`, `bootRomDiffs.txt`; local copy in `m2_cpu_roms/`).
  Resolves `0xEF` drive/side/density bits and ROM revision checksums.
- **Electrickery TRS-80 Model II hardware notes** —
  [page](https://electrickery.nl/comp/trs80m2). Memory paging, disk format,
  keyboard codes and chip set.

## Emulator oracles

- **trs80gp 2.5.8** — behavioural oracle for Model II boot/timing;
  [product page](https://48k.ca/trs80gp.html), local binary at
  `trs80gp-src/mac/trs80gp.app/Contents/MacOS/trs80gp`. The bundled docs warn
  that Model II timing/screen effects are not fully perfected, so cycle-level
  fitting should remain coarse in v1.
- **pski/model2archive** — preservation archive containing manuals, ROMs and
  disk images: [GitHub](https://github.com/pski/model2archive).

## Community references

- **trs-80.com Model II specifications** —
  [page](https://www.trs-80.com/sub-models-model2.htm). Confirms 2K boot ROM,
  CPU/video/storage overview.
- **Wikipedia / HandWiki hardware write-ups** — used only as low-confidence
  secondary background; superseded by the TRM for all port/memory facts.

## Still to curate

- Full keyboard code map (TRM figure is not OCR-usable).
- Character-generator font table and reverse-video range.
- Exact DMK/IMD density/length flags for mixed-density track 0.
- TRSDOS II 4.x and CP/M 2.2 system-disk images, checksum-verified.
