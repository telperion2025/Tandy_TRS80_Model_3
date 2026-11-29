# TRS-80 Model III — Curated Resources

Source collection for the from-scratch TRS-80 Model III emulator. Companions to this file: `docs/trs80-model-3/design-spec.md` (the design specification).

## Official manuals

- **Model III Service Manual (1980, Radio Shack)** — theory of operation, schematics, board layouts, troubleshooting: ([archive.org](https://archive.org/details/model-3-service-manual-1980-radio-shack), alternate scan: [archive.org](https://archive.org/details/RadioShackTRS80ModelIIIServiceManual))
- **Model III Technical Reference Manual (1981, Tandy)** — the key document for our open I/O-port/interrupt questions; full djvu text is available online: ([archive.org details](https://archive.org/details/Model_III_Technical_Reference_Manual_1981_Tandy), [full text stream](https://archive.org/stream/Model_III_Technical_Reference_Manual_1981_Tandy/Model_III_Technical_Reference_Manual_1981_Tandy_djvu.txt))
- **trs-80.com service-manual hub** — curated, OCR'd PDFs incl. Model III Technical Reference, diagnostics manual (Model 3-4-4P, 1983), VDG troubleshooting, Graphics Upgrade Kit manual: ([trs-80.com](https://www.trs-80.com/sub-publications-manuals-service.htm))
- **Sams Computerfacts TRS-80 Model III (1985)** — schematic folds and voltage charts: ([archive.org](https://archive.org/details/Sams_Computerfacts_TRS-80_Model_III_1985_Howard_Sams))

## ROM and firmware

- **trs-80.com ROM hub** — ROM versions, checksums, full disassemblies, known ROM bugs; the reference for validating whichever ROM dump we boot: ([trs-80.com](https://www.trs-80.com/main-internal-rom-related.htm))
- **kiwisincebirth/TRS-80-ROMS** — documented, buildable source for the official Model I/III ROMs (useful as an oracle; we still boot a genuine binary ROM): ([GitHub](https://github.com/kiwisincebirth/TRS-80-ROMS))
- **misterblack1/trs80-diagnosticrom** — community diagnostic boot ROM for Model I/II/III; ideal acceptance-test cartridge once the core boots: ([GitHub](https://github.com/misterblack1/trs80-diagnosticrom))

## Disk and tape formats

- **trs-80.com DSK/DMK disk-image utilities page (Ira Goldklang's TRS-80 Revived Site)** — the entry point for disk-image tooling and format documentation, curated 2026-11-28: ([trs-80.com](https://www.trs-80.com/main-emulation-disk-utilities.htm)). Covers import/export of files to/from images, format converters, hex/ASCII viewers, error checkers, and PDRIVE determination for NEWDOS/80.
- **Format identification law (from the same page)**: `.DSK` is a GENERIC extension that may contain JV1, JV3, or DMK data — our disk-image loader must fingerprint the file rather than trust the extension. Preservation levels: JV1 = plain sector data (Model I, nothing for copy protection); JV3 = sector data + sector-ID info incl. mixed FM/MFM within a track (still not copy-protection-safe); DMK = the only one of the three with enough low-level detail (inter-sector info) for copy-protected disks. This directly governs the Stage 4 FDC design and the TRSDOS 1.3 / LDOS 5.3 / NEWDOS/80 acceptance targets.
- **TRS-80 Tool** (highlighted on that page) — the cross-check oracle for our own image parsers: `info`/`info --json` identifies image format + DOS (TRSDOS 1.x–2.8, LDOS 5.x, LS-DOS 6.3, NEWDOS/80, DOSPLUS, VTOS, CP/M variants, Xenix tar, UCSD Pascal), `dir`/`extract` with damaged-sector recovery, `sectors --bad --contents` damage maps, DMK-to-WAV cassette conversion, BASIC tokenise/detokenise, and CMD/SYS disassembly. Also useful for sourcing and validating boot images.
- **JV1/JV3/DMK binary format specs** — [Tim Mann's DSK/JV1/JV3 spec](https://tim-mann.org/trs80/dskspec.html) for the 2901-header JV3 law (density/DAM/side/size flags, tight data packing, writeprot byte) and [Dave Keil's TRS-80 disk notes](http://www.classiccmp.org/cpmarchives/trs80/mirrors/www.discover-net.net/~dmkeil/trs80/trsdoc.htm) for DMK track headers/IDAM pointers; xtrs and trs80gp docs carry the same definitions. `machine/disk.py` fingerprints these formats before parsing.
### trs-80.com site map (full catalog crawl 2026-11-28)

A polite link-catalog crawl of www.trs-80.com (Ira Goldklang's TRS-80 Revived Site; 9,454 URLs seen, 555 HTML pages, zero errors; images were recorded but not fetched). Findings, for scoping future documentation pulls:

- **Content profile:** 555 HTML pages, of which ~325 are the `sub-disassem-dos-*` DOS disassembly archive (LDOS 5.3.1 M1/M3, NEWDOS/80 2.0 M1/M3, DOSPlus 3.5 M1/M3, TRSDOS 1.3/2.3/6.x, LS-DOS 6.3.1, MicroDOS, VTOS — one page per module/driver/.CMD). 109 pages reference Model 3. Key Model III/disk pages: `sub-rom-checksums-model-3.htm`, `sub-tips-model-3.htm`, `sub-reference-disk-boot.htm`, `sub-reference-disk-copy-protection.htm`, the `main-emulation-*` hubs, and the `sub-zaps-dos-*` pages (incl. TRSDOS 1.3 and NEWDOS/80 official/unofficial M3 zaps).
- **No direct binary links:** zero `.zip/.dsk/.dmk/.cas/.pdf` URLs anywhere in the crawled HTML. The site serves software through its PHP search/download pages (query-string URLs, outside a static crawl), so a plain mirror gets documentation and screenshots only — not ROM/DOS disk images. Boot images for the acceptance targets remain best sourced from the CP/M Archives link below and validated with TRS-80 Tool.
- A filtered mirror (Model III + disk/emulation/FDC sections, disassembly bulk excluded) selects **49 of the 555 pages** — the practical documentation pull for this project. Crawler: local stdlib scripts (`trs80-revived-site-scraper.py`, `mirror_filtered.py`), resumable via a JSON manifest.

- **Model III software library** (DOS images, games, utilities): ([CP/M Archives Model III index](http://cpmarchives.classiccmp.org/trs80/Software/Model%20III/))

## Reference emulators (behaviour oracles only; we write our own)

- **trs80gp (George Phillips)** — the accuracy reference for Model I/III/4 timing and disk protection handling.
- **trs80.github.io / xtrs (Tim Mann)** — long-maintained Model III emulator, plus his TRS-80 documentation pages for cassette format and Model III hardware notes.

## Z80 core validation

- ZEXDOC/ZEXALL instruction exercisers (classic Z80 diagnostics).
- Undocumented behaviour is covered by ZEXDOC/ZEXALL plus targeted X/Y, R,
  BIT and INI/OUTI regressions in `tests/test_z80_core.py` and the external
  trs80gp probes in `tools/`; no further suite is pending.

## Design-spec blockers (closed)

The original blockers are documented in
`docs/trs80-model-3/reference-data.md`: TRM I/O ports, interrupt latch and
keyboard detail, ROM disassembly entry points, and cassette timing. Stage 0–6
acceptance and the preserved-DOS suites close the remaining list.
