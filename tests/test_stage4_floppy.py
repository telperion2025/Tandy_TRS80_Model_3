#!/usr/bin/env python3
"""Model III Stage 4 floppy tests: WD1793, JV1/JV3/DMK, synthetic DOS boot.

Two kinds of evidence are used, both without proprietary media:

* register-level hardware tests against a synthetic JV3 disk (drive select,
  restore, track-zero/index status, sector read, DRQ/INTRQ/NMI);
* an end-to-end boot of the *real* Rev C ROM into a clean 256-byte boot
  sector built in ``machine/minidos.py``.  The ROM must detect the FDC,
  wait for index pulses, read track 0 sector 1 into 0x4300, vector its
  completion NMI through 0x4049 and jump to the loaded sector.  Typing DIR
  then exercises the synthetic command loop through the real keyboard
  matrix.  [C]

Usage:
    python3 -m tests.test_stage4_floppy
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from machine import Model3, load_rom                 # noqa: E402
from machine.bus import Model3Bus                   # noqa: E402
from machine.disk import JV1Image, JV3Image, DMKImage, load_image, make_jv3  # noqa: E402
from machine.fdc import DRQ, INDEX, TRKZERO         # noqa: E402
from machine.minidos import BOOT_SECTOR, make_minidos_disk  # noqa: E402
from model1.disk import make_dmk, make_jv1          # noqa: E402

ROM = load_rom(os.path.join(os.path.dirname(__file__), '..',
                            'roms', 'model3.rom.b64'))
EMPTY_ROM = bytes(0x3800)
FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def test_diskless_default():
    print("diskless default (unchanged):")
    m = Model3(ROM)
    check("no FDC fitted", m.bus.fdc is None)
    check("FDC ports float high",
          all(m.bus.port_in(p) == 0xFF for p in range(0xF0, 0xF4)),
          " ".join(hex(m.bus.port_in(p)) for p in range(0xF0, 0xF4)))
    m.run_frames(5)
    check("ROM still reaches Cass?", 'Cass?' in m.video.screen_text(),
          repr(m.video.screen_text()))


def test_image_fingerprinting():
    print("JV1/JV3/DMK fingerprinting (extension ignored):")
    images = {
        'jv1.dsk': (make_jv1({(1, 2): b'jv1' * 85}), JV1Image),
        'jv3.dsk': (make_jv3({(0, 1): b'jv3' * 85}), JV3Image),
        'dmk.dsk': (make_dmk({(1, 0, 2): b'dmk' * 85}), DMKImage),
    }
    with tempfile.TemporaryDirectory() as tmp:
        for name, (image, klass) in images.items():
            path = os.path.join(tmp, name)
            with open(path, 'wb') as f:
                f.write(image.to_bytes())
            loaded = load_image(path)
            check(f"{name} identified as {klass.__name__}",
                  type(loaded) is klass, type(loaded).__name__)


def test_jv3_writeback():
    print("JV3 write-back (including DAM):")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, 'writeback.dsk')
        with open(path, 'wb') as f:
            f.write(make_jv3({(0, 1): b'old' * 85}).to_bytes())
        image = load_image(path)
        sec = image.find(0, 1)
        check("JV3 sector found", sec is not None)
        image.write_sector(sec, b'new' * 85 + b'\0', 0xF8)
        again = load_image(path)
        written = again.find(0, 1)
        check("JV3 data persisted", bytes(written.data) == b'new' * 85 + b'\0',
              bytes(written.data)[:8].hex())
        check("JV3 deleted DAM persisted", written.dam == 0xF8,
              hex(written.dam))


def test_wd1793_registers_and_nmi():
    print("WD1793 register/command level:")
    bus = Model3Bus(EMPTY_ROM, fdc=True)
    bus.fdc.index_period = 10_000
    bus.fdc.index_width = 500
    payload = bytes((i * 7) & 0xFF for i in range(256))
    bus.mount_disk(0, make_jv3({(0, 1): payload, (0, 2): b'D' * 256}))

    bus.port_out(0xF4, 0x81)          # MFM, drive 0
    status = bus.port_in(0xF0)
    check("controller present and ready", status != 0xFF and
          status & 0x80 == 0, hex(status))

    bus.port_out(0xF0, 0x0B)          # Restore, 40 ms, verify
    bus.tick(150_000)                 # ~74k FDC cycles: 40 ms step + head load
    status = bus.fdc.status()
    check("restore reached track zero", status & TRKZERO and
          bus.fdc.track == 0 and not bus.fdc.busy, hex(status))

    index_seen = False
    for _ in range(200):
        if bus.fdc.status() & INDEX:
            index_seen = True
            break
        bus.tick(100)
    check("index pulses reported in Type I status", index_seen,
          hex(bus.fdc.status()))

    bus.port_out(0xE4, 0x80)          # enable FDC INTRQ -> NMI
    bus.port_out(0xF1, 0)             # track register
    bus.port_out(0xF2, 1)             # sector register
    bus.port_out(0xF0, 0x80)          # Read Sector (MFM)
    bus.tick(3_000)
    status = bus.port_in(0xF0)
    check("DRQ set before first data byte", bool(status & DRQ), hex(status))
    data = bytes(bus.port_in(0xF3) for _ in range(256))
    check("sector data read", data == payload, data[:8].hex())
    bus.tick(300)
    check("INTRQ after final byte", bus.fdc.intrq)
    check("E4 reads INTRQ active-low", bus.port_in(0xE4) & 0x80 == 0,
          hex(bus.port_in(0xE4)))
    check("NMI edge latched", bus.take_nmi() and not bus.take_nmi())
    bus.port_in(0xF0)                 # status read acknowledges INTRQ
    check("status read clears INTRQ", not bus.fdc.intrq and
          bus.port_in(0xE4) & 0x80 != 0, hex(bus.port_in(0xE4)))

    replacement = bytes((i * 3 + 1) & 0xFF for i in range(256))
    bus.port_out(0xF0, 0xA1)          # Write Deleted Sector (MFM bit in F4)
    bus.tick(3_000)
    check("write sector raises DRQ", bus.fdc.status() & DRQ,
          hex(bus.fdc.status()))
    for value in replacement:
        bus.port_out(0xF3, value)
    bus.tick(300)
    written = bus.fdc.get_drive().find(0, 1)
    check("WD1793 sector write", bytes(written.data) == replacement,
          bytes(written.data)[:8].hex())
    check("WD1793 deleted-DAM write", written.dam == 0xF8, hex(written.dam))
    check("INTRQ after write", bus.fdc.intrq)


def _format_stream(entries, density=1):
    """Build a logical WD179x Write Track stream (IDAM/CRC/DAM/data)."""
    from model1.disk import crc16
    stream = bytearray()
    for sector_id, payload, dam in entries:
        code = 1                       # IBM code 1 = 256 bytes
        fields = [0xFE, 0, 0, sector_id, code]
        crc = crc16(fields, density)
        stream.extend(fields)
        stream.extend((crc >> 8, crc & 0xFF))
        stream.append(dam)
        stream.extend(payload)
    return bytes(stream)


def test_wd1793_step_write_track_and_nmi():
    print("WD1793 Step / Write Track / NMI latch:")
    bus = Model3Bus(EMPTY_ROM, fdc=True)
    bus.fdc.index_period = 10_000
    bus.fdc.index_width = 500
    bus.mount_disk(0, make_jv3({}))
    bus.port_out(0xF4, 0x81)           # MFM, drive 0
    bus.port_out(0xF0, 0x0B)           # Restore
    bus.tick(150_000)
    bus.port_out(0xF0, 0x50)           # Step In, T=1, no head delay
    bus.tick(20_000)
    check("Step In updates track",
          bus.fdc.track == 1 and bus.fdc._physical[0] == 1,
          f"track={bus.fdc.track}")
    bus.port_out(0xF0, 0x60)           # Step Out, T=1
    bus.tick(20_000)
    bus.port_out(0xF0, 0x40)           # Step In, T=0 (direction only)
    bus.tick(20_000)
    bus.port_out(0xF0, 0x30)           # plain Step, T=1
    bus.tick(20_000)
    check("plain Step moves head with T",
          bus.fdc.track == 2 and bus.fdc._physical[0] == 2,
          f"track={bus.fdc.track}")

    bus.port_out(0xF0, 0x0B)           # Restore back to track 0
    bus.tick(150_000)
    bus.port_out(0xF1, 0)
    stream = _format_stream([(1, b'A' * 256, 0xFB),
                             (2, b'B' * 256, 0xF8)])
    bus.port_out(0xF0, 0xF0)           # Write Track (E flag = 15 ms delay)
    bus.tick(40_000)
    for value in stream:
        bus.port_out(0xF3, value)
    bus.port_out(0xF0, 0xD0)           # Force Interrupt commits the format
    image = bus.fdc.get_drive()
    first, second = image.find(0, 1), image.find(0, 2)
    check("Write Track installs sectors",
          first is not None and second is not None and
          bytes(first.data) == b'A' * 256 and bytes(second.data) == b'B' * 256)
    check("Write Track preserves density and DAM",
          first.density == 1 and second.dam == 0xF8,
          f"density={first.density} dam={hex(second.dam)}")
    check("Force Interrupt reports no spurious head bit",
          bus.fdc.status() & 0x20 == 0, hex(bus.fdc.status()))

    bus.motor_timeout = False
    bus.nmi_pending = True
    bus.port_out(0xE4, 0x00)
    check("E4 write clears stale NMI edge", not bus.nmi_pending)
    bus.fdc_motor_timeout()
    check("motor timeout source on E4", bus.port_in(0xE4) & 0x40 == 0,
          hex(bus.port_in(0xE4)))
    bus.port_out(0xE4, 0xC0)
    check("motor timeout latches NMI when enabled", bus.nmi_pending)
    bus.take_nmi()
    bus.motor_timeout = False
    bus.port_out(0xE4, 0xC0)
    check("E4 write re-latches only active sources", not bus.nmi_pending)


def test_fdc_without_media_and_lost_data():
    print("FDC without media / DRQ watchdog:")
    bus = Model3Bus(EMPTY_ROM, fdc=True)
    check("FDC present without media",
          bus.fdc is not None and not bus.fdc.has_media())
    check("no-media status NOT_READY", bus.port_in(0xF0) & 0x80,
          hex(bus.port_in(0xF0)))

    bus.mount_disk(0, make_jv3({(0, 1): b'L' * 256}))
    bus.port_out(0xF4, 0x81)
    bus.port_out(0xF0, 0x0B)
    bus.tick(150_000)
    bus.port_out(0xF1, 0)
    bus.port_out(0xF2, 1)
    bus.port_out(0xF0, 0x80)
    bus.tick(3_000)
    check("DRQ before first byte", bus.fdc.status() & DRQ,
          hex(bus.fdc.status()))
    bus.tick(3_000)                    # > 1024 FDC cycles unserviced
    check("unserviced DRQ sets LOST DATA", bus.fdc.status() & 0x04,
          hex(bus.fdc.status()))


def test_committed_synthetic_boot_disks():
    print("committed synthetic boot disks:")
    disk_dir = os.path.join(os.path.dirname(__file__), '..', 'disks')
    for name, klass in (('minidos-jv3.dsk', JV3Image),
                        ('minidos-dmk.dsk', DMKImage)):
        path = os.path.join(disk_dir, name)
        check(f"{name} present", os.path.exists(path), path)
        image = load_image(path)
        check(f"{name} fingerprinted as {klass.__name__}",
              type(image) is klass, type(image).__name__)
        boot = image.find(0, 1, density=1)
        check(f"{name} carries the clean boot sector",
              boot is not None and bytes(boot.data) == BOOT_SECTOR,
              "no boot sector" if boot is None else bytes(boot.data)[:8].hex())

        m = Model3(ROM, fdc=True)
        m.bus.fdc.index_period = 10_000
        m.bus.fdc.index_width = 500
        m.bus.mount_disk(0, image)
        m.run_frames(8)
        screen = m.video.screen_text()
        check(f"{name} boots to MINIDOS",
              'MINIDOS' in screen and 'SYNTHETIC DISK' in screen,
              repr(screen))
        m.type_line('DIR', settle_frames=1)
        m.run_frames(4)
        check(f"{name} answers DIR", 'DIR: SYNTH' in m.video.screen_text(),
              repr(m.video.screen_text()))


def test_real_rom_synthetic_dos_boot():
    print("real ROM -> synthetic DOS boot:")
    m = Model3(ROM, fdc=True)
    # Time-compress rotation only; command timings and port law are unchanged.
    m.bus.fdc.index_period = 10_000
    m.bus.fdc.index_width = 500
    m.bus.mount_disk(0, make_minidos_disk())
    m.run_frames(8)
    screen = m.video.screen_text()
    check("boot banner on screen", 'MINIDOS' in screen and
          'SYNTHETIC DISK' in screen, repr(screen))
    check("boot sector loaded at 0x4300",
          bytes(m.bus.ram[0x300:0x310]) == BOOT_SECTOR[:16])
    check("NMI vector rewound to RETN",
          bytes(m.bus.ram[0x49:0x4B]) == b'\xED\x45',
          bytes(m.bus.ram[0x49:0x4B]).hex())

    m.type_line('DIR', settle_frames=1)
    m.run_frames(4)
    screen = m.video.screen_text()
    check("DIR command accepted", 'DIR: SYNTH' in screen, repr(screen))
    check("prompt returns after DIR", screen.rstrip().endswith('>'),
          repr(screen))


def main():
    for test in (test_diskless_default, test_image_fingerprinting,
                 test_jv3_writeback, test_wd1793_registers_and_nmi,
                 test_wd1793_step_write_track_and_nmi,
                 test_fdc_without_media_and_lost_data,
                 test_committed_synthetic_boot_disks,
                 test_real_rom_synthetic_dos_boot):
        test()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print(f"  {failure}")
        return 1
    print("\nAll Stage 4 floppy checks passed.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
