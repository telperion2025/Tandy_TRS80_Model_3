#!/usr/bin/env python3
"""Model I Expansion Interface tests: WD1771, JV1/DMK, RS-232 and clock.

These are register-level hardware tests using synthetic disk images; no
proprietary TRSDOS image is shipped or required.  The diskless base machine
must still look exactly as it did before M1-3: no EI means the FDC window
floats high and all EI I/O ports float high.

Usage:
    python3 -m tests.test_model1_ei
"""
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from model1 import Model1                                  # noqa: E402
from model1.bus import Model1Bus                           # noqa: E402
from model1.disk import (DMKImage, JV1_INTERLEAVE, crc16,    # noqa: E402
                         make_dmk, make_jv1)
from model1.ei import TicToc80Clock                        # noqa: E402

ROM = bytes(0x3000)
FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def new_bus(ei=False, **kwargs):
    bus = Model1Bus(ROM)
    if ei:
        bus.attach_expansion_interface(**kwargs)
    return bus


def select_drive(bus, drive=0):
    bus.write(0x37E0, 1 << drive)


def seek(bus, track):
    """Seek by writing the target to the FDC data register."""
    bus.write(0x37EF, track)
    bus.write(0x37EC, 0x10)       # Type I seek, 6 ms, no verify
    bus.fdc.tick(6_001)


def read_sector(bus, track, sector):
    bus.write(0x37ED, track)
    bus.write(0x37EE, sector)
    bus.write(0x37EC, 0x80)       # read sector, FB, single density
    bus.fdc.tick(1_001)
    status = bus.fdc.status()     # DRQ before the first data-register read
    return status, [bus.read(0x37EF) for _ in range(256)]


def write_sector(bus, track, sector, payload):
    bus.write(0x37ED, track)
    bus.write(0x37EE, sector)
    bus.write(0x37EC, 0xA0)       # write sector, FB, single density
    bus.fdc.tick(1_001)
    for byte in payload:
        bus.write(0x37EF, byte)
    bus.fdc.tick(64)


def test_diskless_default():
    print("diskless base machine:")
    m = Model1(ROM)
    bus = m.bus
    check("no EI peripherals", bus.fdc is None and bus.uart is None and
          bus.clock is None)
    check("FDC window floats high",
          all(bus.read(addr) == 0xFF for addr in range(0x37EC, 0x37F0)),
          " ".join(hex(bus.read(a)) for a in range(0x37EC, 0x37F0)))
    check("UART ports float high",
          all(bus.port_in(port) == 0xFF for port in range(0xE8, 0xEC)))
    m.run_frames(1)
    check("stepping keeps it diskless", bus.fdc is None)


def test_fdc_status_and_seek():
    print("FDC status/seek:")
    bus = new_bus(ei=True, uart=False, clock=False)
    select_drive(bus)
    status = bus.read(0x37EC)
    check("EI with no disk reports NOT READY", status & 0x80 == 0x80,
          hex(status))

    img = make_jv1({(17, 3): bytes([0xA5]) * 256}, tracks=40)
    bus.mount_disk(0, img)
    select_drive(bus)
    status = bus.read(0x37EC)
    check("mounted drive is ready", status & 0x80 == 0, hex(status))
    check("mount_disk attached EI", bus.fdc is not None)

    seek(bus, 17)
    check("track register follows seek", bus.fdc.track == 17 and
          bus.fdc._physical[0] == 17,
          f"reg={bus.fdc.track} head={bus.fdc._physical[0]}")
    check("INTRQ reaches EI latch", bool(bus.irq_latch & bus.DISK_BIT),
          hex(bus.irq_latch))
    status = bus.read(0x37EC)
    check("TRKZERO clear after seek", status & 0x04 == 0, hex(status))
    check("status read acknowledges INTRQ",
          bus.irq_latch & bus.DISK_BIT == 0, hex(bus.irq_latch))


def test_jv1_read_write():
    print("JV1 read/write:")
    payload = bytes(range(256))
    img = make_jv1({(1, 2): payload}, tracks=40)
    bus = new_bus(ei=True, uart=False, clock=False)
    bus.mount_disk(0, img)
    select_drive(bus)
    seek(bus, 1)

    status, data = read_sector(bus, 1, 2)
    check("JV1 sector data", bytes(data) == payload,
          f"{bytes(data[:4]).hex()}...")
    check("DRQ set while reading", status & 0x02 == 0x02, hex(status))
    bus.fdc.tick(64)
    check("INTRQ after last byte", bool(bus.irq_latch & bus.DISK_BIT),
          hex(bus.irq_latch))

    new_data = bytes((i * 3) & 0xFF for i in range(256))
    write_sector(bus, 1, 2, new_data)
    check("JV1 sector write", bytes(img.find(1, 2).data) == new_data,
          bytes(img.find(1, 2).data[:4]).hex())

    # Track 17 uses DAM FA; the 1771 reports it in status bits 6-5.
    seek(bus, 17)
    bus.write(0x37ED, 17)
    bus.write(0x37EE, 3)
    bus.write(0x37EC, 0x84)       # read with head load
    bus.fdc.tick(31_001)
    status = bus.fdc.status()
    check("directory DAM reported as FA", status & 0x60 == 0x20, hex(status))
    for _ in range(256):
        bus.read(0x37EF)
    bus.fdc.tick(64)


def test_read_address_interleave():
    print("Read Address / JV1 interleave:")
    img = make_jv1({}, tracks=18)
    img.sectors = [s for s in img.sectors if s.index == 3]
    bus = new_bus(ei=True, uart=False, clock=False)
    bus.mount_disk(0, img)
    select_drive(bus)

    bus.write(0x37ED, 0)
    bus.write(0x37EC, 0xC0)       # Read Address
    bus.fdc.tick(1_001)
    fields = [bus.read(0x37EF) for _ in range(6)]
    check("JV1 physical sector 3 reports interleave ID",
          fields[2] == JV1_INTERLEAVE[3],
          f"got {fields[2]}, expected {JV1_INTERLEAVE[3]}")
    check("Read Address CRC valid",
          crc16([0xFE] + fields, seed=0xFFFF) == 0, bytes(fields).hex())
    bus.fdc.tick(64)


def test_dmk_image():
    print("DMK image / read:")
    payload = bytes((i ^ 0x5A) for i in range(256))
    img = make_dmk({(1, 0, 2): payload}, tracks=40)
    raw = img.to_bytes()
    check("DMK track length includes IDAM table",
          len(raw) == 16 + 40 * img.track_len,
          f"{len(raw)} bytes")
    sec = img.find(1, 2)
    check("DMK sector parsed", sec is not None and sec.side == 0 and
          bytes(sec.data) == payload)
    check("DMK CRCs valid", sec is not None and not sec.crc_error)

    bus = new_bus(ei=True, uart=False, clock=False)
    bus.mount_disk(0, img)
    select_drive(bus)
    seek(bus, 1)
    _, data = read_sector(bus, 1, 2)
    check("DMK sector read", bytes(data) == payload,
          bytes(data[:4]).hex())
    bus.fdc.tick(64)              # let the read command retire

    bus.write(0x37EC, 0xC0)       # Read Address from current track
    bus.fdc.tick(1_001)
    fields = [bus.read(0x37EF) for _ in range(6)]
    check("DMK Read Address fields", fields[:4] == [1, 0, 2, 1],
          bytes(fields[:4]).hex())
    check("DMK Read Address CRC",
          crc16([0xFE] + fields, seed=0xFFFF) == 0, bytes(fields).hex())
    bus.fdc.tick(64)

    # A bytearray slice used to be edited instead of the backing track
    # block, so a DMK sector write vanished on serialisation.
    rewrite = bytes((i ^ 0xA5) for i in range(256))
    img.write_sector(sec, rewrite, 0xFB)
    again = DMKImage(img.to_bytes())
    check("DMK sector write survives to_bytes",
          again.find(1, 2) is not None and
          bytes(again.find(1, 2).data) == rewrite)


def test_uart():
    print("RS-232 UART:")
    bus = new_bus(ei=True, uart=True, clock=False)
    check("default modem bits", bus.port_in(0xE8) == 0xE0,
          hex(bus.port_in(0xE8)))
    check("default line control", bus.uart.control & 0x04 == 0x04,
          hex(bus.uart.control))
    bus.uart.feed_rx(b'AB')
    status = bus.port_in(0xEA)
    check("RX full status", status & 0x80 == 0x80, hex(status))
    check("RX bytes", bus.port_in(0xEB) == ord('A') and
          bus.port_in(0xEB) == ord('B'))
    bus.port_out(0xE9, 0x77)      # high nibble TX / low nibble RX
    check("baud registers", bus.uart.baud_rx == 7 and bus.uart.baud_tx == 7,
          f"tx={bus.uart.baud_tx} rx={bus.uart.baud_rx}")
    bus.port_out(0xEB, ord('Z'))
    check("TX loopback", bus.uart.drain_tx() == b'Z')
    bus.port_out(0xE8, 0x00)      # master reset
    check("master reset clears RX/TX",
          bus.uart.rx == [] and bus.uart.tx == [])


def test_clock():
    print("MSM5832 clock:")
    bus = new_bus(ei=True, uart=False, clock=False)
    bus.clock = TicToc80Clock(datetime(2026, 11, 28, 14, 35, 42))
    clock = bus.clock
    check("seconds BCD", clock.registers[:2] == [2, 4],
          str(clock.registers[:2]))
    bus.write(0x37DD, 2)          # minutes units register
    check("register select/read", bus.read(0x37DC) == 5,
          hex(bus.read(0x37DC)))
    clock.advance(1)
    check("clock advances", clock.registers[0] == 3, str(clock.registers[:2]))
    bus.write(0x37DE, 0x50)       # load mode
    bus.write(0x37DC, 7)
    check("register load", bus.read(0x37DC) == 7, hex(bus.read(0x37DC)))


def test_machine_ei_timing():
    print("Model1(ei=True) timing:")
    m = Model1(ROM, ei=True, uart=False, clock=False)
    check("EI installed by constructor",
          m.bus.fdc is not None and m.bus.uart is None and
          m.bus.clock is None)
    m.run_frames(1)
    check("FDC clock advances from CPU T-states", m.bus.fdc.cycles > 0,
          str(m.bus.fdc.cycles))
    m.bus.mount_disk(0, make_jv1({}, tracks=40))
    check("mount after construction works", m.bus.fdc.drives[0] is not None)


def main():
    for test in (test_diskless_default, test_fdc_status_and_seek,
                 test_jv1_read_write, test_read_address_interleave,
                 test_dmk_image, test_uart, test_clock,
                 test_machine_ei_timing):
        test()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print(f"  {failure}")
        return 1
    print("\nALL MODEL I EI TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
