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
- Provenance: obtained from public archives of the TRS-80 software library committed purely for the purposes of development of the emulator. Unless
informed otherwise, they are presumed to be abandonware (see the ROM and
disk-image policy in the main README). The two independent copies compared (trs80-62.zip `model3.rom`, kiwisincebirth/TRS-80-ROMS `test-roms/Model3-RevC-2EF8.bin`) are byte-identical.

Load at `0x0000`; the bytes at `0x37E8`/`0x37E9` load into ROM space but are never readable as ROM on real hardware.

## Model I ROMs

### model1_level1.rom

The Tandy TRS-80 Model I **Level I BASIC ROM**, 4,096 bytes, loaded at
`0x0000` (the whole ROM space on a stock 4 K machine). Stored as
`model1_level1.rom.b64`.

```sh
base64 -d roms/model1_level1.rom.b64 > roms/model1_level1.rom
```

| Hash | Value |
|---|---|
| md5 | `1136f64e2c249848f956343862742e1e` |

### model1_level2.rom

The Tandy TRS-80 Model I **Level II BASIC ROM (v1.3, 1982)**, 12,288 bytes:
ROM A (8 K) + ROM B (4 K), loaded at `0x0000`-`0x2FFF`. Stored as
`model1_level2.rom.b64`.

```sh
base64 -d roms/model1_level2.rom.b64 > roms/model1_level2.rom
```

| Hash | Value |
|---|---|
| md5 | `6f0ac8179fa01cc44720da319ce12a92` |

Provenance (both): sourced from the RetroStack/TRS-80-Model-I-System-ROMs
Option 2x64 pack (`rom_a_L1.bin`; `rom_a_L2_v13.bin` + `rom_b_L2_v13.bin`).
Boot strings verified in-binary ("R/S L2 BASIC" banner, "MEM SIZE?" prompt,
"READY"). As with the Model III ROM, these images are committed purely for the
purposes of development and are presumed to be abandonware unless
informed otherwise (see the ROM and disk-image policy in the main README).

Level I notes: video stores letters as plain ASCII 0x40-0x5F (Level II
stores them at 0x01-0x1A with bit 6 cleared); the emulator's two-half
character-ROM decode handles both identically. Level I error messages are
"WHAT?"/"SORRY", not "?SN ERROR".

## Model II boot ROMs

Both files are 2,048-byte clean-room boot straps assembled from this project's
own sources (`model2/bootrom.py` for the handoff ROM, `model2/synthetic.py` for
the synthetic ROM); no Tandy ROM bytes are used. They are base64 text and
decode to a raw 2K plug-in boot ROM.

| File | SHA-256 (decoded) | Purpose |
|---|---|---|
| `model2-handoff.rom.b64` | `d3d8c7eb9441bf0c5876615a316ac03cb41d3c4e0bb142bece54a2cff5ae3762` | Hands off to BIOS-on-disk for preserved TRSDOS 2.0b validation |
| `model2-synthetic.rom.b64` | `8fc093a2222e9313522675a31b866f7916de46440c8214ab34a9ec93316aec11` | Boots the committed synthetic disk end to end |

`tests/test_model2_handoff.py` pins the committed handoff ROM's SHA-256 (and
checks it matches `TRSDOS_HANDOFF_ROM`) and exercises its boot handoff;
`tests/test_model2_boot.py` checks the synthetic ROM's size and boot path but
does **not** verify its hash. Rights/policy notes for the preserved ROMs above
and below apply only to those preserved images, not to these clean-room files,
which are MIT-covered original assets.

## model4.rom

The standard Tandy TRS-80 Model 4 **ROM v1** image, 14,336 bytes
(8K + 4K + 2K), loaded at `0x0000`. Stored as `model4.rom.b64`.

| Hash | Value |
|---|---|
| md5 | `0e4c4b1638a23fd26796816cf2f83961` |
| sha256 | `89ab093f1b4234b8265122ecd4f45d7cda5c1a0b26ec929bce32c1756e826133` |
| crc32 | `1a92d54d` |

Per-chip sums, excluding the two printer-status alias bytes at
`0x37E8`/`0x37E9`, match Tandy's official v1 combination: `9639` / `407C` /
`1591`. The raw 2K sum including those `0xFF` aliases is `178F`.

Provenance: `apuder/TRS-80` public archive `var/rom/model4.rom`; the CRC32
matches the Model 4 ROM independently identified by `lkesteloot/trs80`
`MODEL4.md`. Committed purely for the purposes of development and presumed
to be abandonware unless informed otherwise (see the ROM and disk-image
policy in the main README).

## model4-synthetic.rom

A clean-room 14,336-byte Model 4 ROM assembled from the byte-level source in
`machine/model4_synthetic.py`. It boots an 80×24 monitor with `DIR` and `B`
commands; `B` reads track 0 sector 1 from a mounted synthetic disk through the
WD1793 and jumps to it. No Tandy ROM bytes, BASIC, DOS or CP/M code are used.

```sh
python3 tools/make_synthetic_model4.py
base64 -d roms/model4-synthetic.rom.b64 > roms/model4-synthetic.rom
```

`tests/test_model4.py synthrom` verifies the committed ROM, the disk bootstrap
and the two commands through `FrontendController`.
