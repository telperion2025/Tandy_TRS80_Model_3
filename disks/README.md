# Boot disks: synthetic and preserved

The `minidos-*` and `model4-synthetic` files are lawful, clean-room boot media
for Model III/4 acceptance tests. They contain **no TRSDOS, LDOS, NEWDOS,
DOSPLUS, or proprietary boot-ROM bytes**; the boot programs are assembled from
source in `machine/minidos.py` and `machine/model4_synthetic.py`. The preserved
images lower in this file are development-only references under `NOTICE`.

| File | Container | Density | Bootable via the real Rev C ROM |
| --- | --- | --- | --- |
| `minidos-jv3.dsk` | JV3 (2901 header block) | MFM / double | Yes |
| `minidos-dmk.dsk` | DMK (raw track blocks) | MFM / double | Yes |
| `model4-synthetic.dsk` | JV3 (2901 header block) | MFM / double | Yes, or with the synthetic Model 4 ROM |

All three files use the generic `.dsk` extension on purpose.
`machine.disk.load_image` identifies the container from the bytes, not the
filename. The two Model III images put the same 256-byte `MINIDOS` boot sector
in track 0, sector 1; the ROM selects drive 0
in MFM (`OUT (0xF4),0x81`), restores, waits for index pulses, copies the
sector to `0x4300` with `INI`, and jumps to it. The boot program prints a
banner, prompts, and answers `DIR`.

## Regenerate

```
python3 tools/make_synthetic_disks.py
python3 tools/make_synthetic_model4.py
```

The Model III generator rebuilds both MINIDOS images from
`machine.minidos.BOOT_SECTOR`. The Model 4 generator writes
`roms/model4-synthetic.rom.b64` and `disks/model4-synthetic.dsk` from
`machine.model4_synthetic`; neither uses preserved ROM or DOS code. Both
generators verify their fingerprints and boot sectors before writing.

## Mount from Python

```python
from machine import Model3, load_rom
from machine.disk import load_image

m = Model3(load_rom('roms/model3.rom.b64'), fdc=True)
m.bus.mount_disk(0, load_image('disks/minidos-jv3.dsk'))
# or: load_image('disks/minidos-dmk.dsk')
m.run_frames(8)
print(m.video.screen_text())
```

`tests/test_stage4_floppy.py::test_committed_synthetic_boot_disks` boots both
committed files and checks the banner and `DIR` response.

## Preserved system disk images

TRSDOS / LDOS / NEWDOS / DOSPLUS / CP/M images in `disks/` are committed only
as checksummed development references for boot and regression testing. They
are not covered by the MIT license for original source code and are not
offered for redistribution; see `NOTICE` and the main README for the single
repository policy and the takedown contact. The `minidos-*` files above remain
clean-room synthetic media.

### Preserved Model 4 system disks

These development references were curated for the Model 4 stages. Their
boot sectors were checked with `machine.disk.load_image`: both DOS disks
begin `3e 86 d3 84` (`LD A,86H; OUT (84H),A`), which maps out the ROM and
selects map 2 / 80-column video. The CP/M 3 disk boots through its `0x8100`
bootstrap without touching port `0x84`; Montezuma CP/M 2.2 selects OPREG
`0x8E` (map 2, 80 columns and inverse video) before printing its banner.

| File | SHA-256 | MD5 | Source |
|---|---|---|---|
| `trsdos-6.02.01-ar-set1.dmk` | `d9ec1ff08d61bbe186af176b01c4d906558b1d41bf3bca3396401a8174ff5c54` | `9c44a80771790062d52988ddf856ca74` | trs-80.com `td4v621b.zip`, Set 1 “Best Image” |
| `lsdos-6.03.01-1h-set1.dmk` | `803dcda15e6b21348f469060412a48482fd9a08d7f6eff30f7828c358a172ceb` | `6383bc6d805efc4c9fe588cf50b78d5b` | trs-80.com `ld631h4o.zip`, Set 1 “Best Image” |
| `cpm-plus-3.0-model4-1.dsk` | `d2139c9e7e6785bdc992e23e3c5c7c5520fc2d73a5b4ccea0f9078e09f16580b` | `dd63108bf3ab5b7aac7b1ab7e8fcca0e` | TRS-80 Archives `cpmpls3.zip`, `DRCPM-1.DSK` |
| `cpm-2.2-montezuma-model4.dmk` | `a4b190f382011795dad9bd6c9800f7414859833d936663339d867fc748b12317` | `ce8360444399668a254b7c9eb7a368df` | TRS-80 4P archives `cpmb222.zip`, `CPMb222.dsk` |

`model4-synthetic.dsk` is the portable Model 4 alternative. Its 256-byte boot
sector builds a clean 80-column disk monitor, answers `DIR`, and is loaded by
the clean-room ROM's `B` command or by the preserved Model 4 ROM's normal disk
boot path. The preserved images above are development references only.

### Preserved Model I system disks

The stock Level II ROM bootstrap reads this image through the WD1771 and
reaches `DOS READY`; no separate EI boot ROM is needed for this path.
`tests/test_model1_trsdos.py` pins the fingerprint and checks a harmless `DIR`.

| File | SHA-256 | MD5 | Source |
|---|---|---|---|
| `trsdos-2.3-model1.dmk` | `85c8c26559500367143a329f266e6b59389b924887dc9bfe8c64ba359342fb45` | `80fcafdf96ffd3a489c25ec74f047350` | cpmarchives classiccmp mirror `trsdos23.zip`, inner `TRSDOS23.DSK`; ZIP SHA-256 `8bc19037cfa80a64861f8fb55a2d5045fb694230845b8a6f9cf7b6a2c762c24e` |

### Preserved Model III system disks

These development references boot through the real Rev C ROM and WD1793 with
`fdc.index_period = 10_000` / `index_width = 500` for time-compressed rotation.
`tests/test_model3_preserved_dos.py` pins all fingerprints, checks each native
prompt and exercises `DIR`.

| File | SHA-256 | MD5 | Source |
|---|---|---|---|
| `trsdos-1.3-model3.dmk` | `e3b191b45852e802b38d9140f291254c223d0154f6e8af71a47ee42ad16e1fa4` | `b4562adaf3c47ba543e8e970460fda69` | Archive.org preserved TRSDOS 1.3 DMK |
| `ldos-5.3.1-model3.dmk` | `779149f68124713f479c5c95f3bed5a28475fbdddddb507a268c66113c8c51d8` | `aeae498ed050621242fea0c978e6478f` | trs-80.com `ld3531m3.zip`, “Best Image”; ZIP SHA-256 `a5e576ded65f1f6c87915eff55b0e8191a224aab9f21dacf52986a31207b0481` |
| `newdos80-2.0-model3.dmk` | `902fbbc2795ee1953d818fbf7b962d0176b0b0acef87479ed98820279376dc9f` | `6ae81e202849056bd499b84eddd3b7ff` | cpmarchives NEWDOS/80 2.0 archive, inner `ND80-M3.DSK` (DMK container); ZIP SHA-256 `29414c40856ab925ad5bf8fe729bc52edaf6fae831f511986b86514adaf67e76` |
| `dosplus-3.5-model3.dmk` | `93c5af2841fae5b9c3bc612a5528691a4fc396b5a3d8cd9d1ee842f1dc1fa336` | `549d1850e63bf13f940680b2672c0114` | trs-80.com `dsp3350n.zip`, “Best Image”; ZIP SHA-256 `1f0c26b6a0e5a2a3ff2906689a9b7b61ee64520bb0eb287a341bde0b558451a7` |

### Preserved Model II system disk (not committed)

`tests/test_model2_handoff.py` can boot a local TRSDOS 2.0b DMK through the
Model II BIOS handoff when `MODEL2_TRSDOS_DISK` is set. The validated copy has
SHA-256 `c41e626f79acbb77e18a93a92407619d09f263bac8682cfbf365404c23f2dde6`;
it is deliberately **not** stored here. The committed
`roms/model2-handoff.rom.b64` and synthetic disks are clean-room equivalents,
so the default suite remains self-contained.

All preserved images in these tables are development references only, under
the single repository policy in `NOTICE` and the main README.
