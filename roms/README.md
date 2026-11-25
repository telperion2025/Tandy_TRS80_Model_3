# ROM images

## model3.rom

The standard Tandy TRS-80 Model III Level II ROM, **revision C (V3, 1981)**, 14,336 bytes.

Stored here as `model3.rom.b64` (base64). Decode to the binary once:

```sh
base64 -d roms/model3.rom.b64 > roms/model3.rom
```

Verify:

| Hash | Value |
|---|---|
| md5 | `ecd0a5a83fca19ea860fe565fad4b061` |
| sha256 | `beeb3741175a8b8706cc384d5b2534ebf32e383662864054e5a0ce4d861a43bb` |

Per-chip 16-bit sums (sum of bytes):

| ROM | Range | Tandy part | Checksum |
|---|---|---|---|
| A | 0x0000–0x1FFF | 8041364 | 9639 |
| B | 0x2000–0x2FFF | 8040332 | 407C |
| C | 0x3000–0x37FF | 8040316B | 2EF8 (Rev C) |

Notes:

- ROM A and B match Tandy's official checksums exactly; ROM C matches Rev C's 2EF8. trs-80.com's `2B91` for ROM C refers to an earlier revision, not the Rev C chip that circulated in machines and emulator distributions.
- Bytes `0x37E8`/`0x37E9` are not ROM: they alias the line-printer status port and read `0xFF 0xFF` in this dump. Loading code must overwrite address bytes `0x37E8`/`0x37E9` with the printer-status alias behaviour, not treat them as ROM.
- Provenance: obtained from public archives of the TRS-80 software library for use with the owner's own TRS-80 Model III hardware (owner of this private repo). The two independent copies compared (trs80-62.zip `model3.rom`, kiwisincebirth/TRS-80-ROMS `test-roms/Model3-RevC-2EF8.bin`) are byte-identical.

Load at `0x0000`; the bytes at `0x37E8`/`0x37E9` load into ROM space but are never readable as ROM on real hardware.
