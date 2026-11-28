# Synthetic boot disks

Lawful, clean-room boot media for Model III Stage 4 acceptance tests. These
files contain **no TRSDOS, LDOS, NEWDOS, DOSPLUS, or proprietary boot-ROM
bytes**. The boot program is assembled from source in `machine/minidos.py`.

| File | Container | Density | Bootable via the real Rev C ROM |
| --- | --- | --- | --- |
| `minidos-jv3.dsk` | JV3 (2901 header block) | MFM / double | Yes |
| `minidos-dmk.dsk` | DMK (raw track blocks) | MFM / double | Yes |

Both files use the generic `.dsk` extension on purpose. `machine.disk.load_image`
identifies the container from the bytes, not the filename. Both put the same
256-byte `MINIDOS` boot sector in track 0, sector 1; the ROM selects drive 0
in MFM (`OUT (0xF4),0x81`), restores, waits for index pulses, copies the
sector to `0x4300` with `INI`, and jumps to it. The boot program prints a
banner, prompts, and answers `DIR`.

## Regenerate

```
python3 tools/make_synthetic_disks.py
```

The generator rebuilds both images from `machine.minidos.BOOT_SECTOR` and
verifies their fingerprints and boot sector before writing them.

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

## Proprietary disk images

The previous rule against committing proprietary system disk images is
deprecated. TRSDOS / LDOS / NEWDOS / DOSPLUS images may be committed to
`disks/` purely for the purposes of development and testing; unless informed
otherwise they are presumed to be abandonware (see the ROM and disk-image
policy in the main README). The files currently in this directory remain
clean-room synthetic media.
