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

- **JV1/JV3/DMK disk image formats** — spec pages live on trs-80.com (image-format documentation) and in the trs80gp/MAME docs; to be pinned here once the exact format pages are chosen [TBD].
- **Model III software library** (DOS images, games, utilities): ([CP/M Archives Model III index](http://cpmarchives.classiccmp.org/trs80/Software/Model%20III/))

## Reference emulators (behaviour oracles only; we write our own)

- **trs80gp (George Phillips)** — the accuracy reference for Model I/III/4 timing and disk protection handling.
- **trs80.github.io / xtrs (Tim Mann)** — long-maintained Model III emulator, plus his TRS-80 documentation pages for cassette format and Model III hardware notes.

## Z80 core validation

- ZEXDOC/ZEXALL instruction exercisers (classic Z80 diagnostics).
- Undocumented-behaviour test suites (X/Y flags, CB/ED edge cases) as used by other emulator cores [TBD: pick a specific suite].

## Priority order for the open design-spec blockers

1. Technical Reference Manual (1981) — I/O ports 0xF0/0xF1/0xFE/0xFF, interrupt latch, keyboard/BREAK detail.
2. ROM disassembly hub — bootstrap and cassette driver entry points.
3. Diagnostic ROM — machine bring-up once Stages 1–2 land.
