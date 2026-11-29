#!/usr/bin/env python3
"""Stage M2-1 acceptance: Model II skeleton, bus law and scheduler.

This suite is additive and does not shim or alter the Model I/III/4 suites.
Usage:
    python3 -m tests.test_model2
    python3 -m tests.test_model2 memory
"""
import base64
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2 import Model2, load_rom             # noqa: E402
from model2.bus import Model2Bus                # noqa: E402
from model2.disk import (                       # noqa: E402
    IMD_HEADER, IMDImage, IMD_TERMINATOR, imd_size_code, imd_track_mode,
    load_image, make_model2_dmk, make_model2_imd,
)
from model2.spec import (                       # noqa: E402
    PORT_KEYBOARD_CRTC, PORT_RTC_CLEAR, PORT_ROM_ENABLE,
    PORT_STATUS_BANK, T_PER_FRAME,
)
from model2.synthetic import (                  # noqa: E402
    BOOT_ROM, MODEL2_BOOT_SECTOR, SYNTHETIC_BANNER,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def test_memory_law():
    print("Model II memory law:")
    bus = Model2Bus(b'\x3e\x5a', ram_size=0x100)
    check("boot strap reads from low memory", bus.read(0) == 0x3E,
          hex(bus.read(0)))
    bus.write(0, 0xFF)
    check("boot strap is read-only while enabled", bus.read(0) == 0x3E)
    check("unconnected ROM high half floats high", bus.read(0x800) == 0xFF)
    full = Model2Bus(b'')
    full.write(0x800, 0x5A)                # 0800-0FFF is RAM under the ROM
    check("RAM above 2K strap is writable with ROM enabled",
          full.read(0x800) == 0x5A)
    bus.port_out(PORT_ROM_ENABLE, 0)      # bank ROM out
    bus.write(0x80, 0xA5)
    check("low RAM writable once ROM is disabled", bus.read(0x80) == 0xA5)
    check("unmapped memory floats high", bus.read(0x200) == 0xFF)
    bus.write(0x10, 0x77)
    check("addresses wrap at 16 bits", bus.read(0x10010) == 0x77)

    full = Model2Bus(b'')
    full.port_out(PORT_ROM_ENABLE, 0)
    full.write(0xF800, 0x5A)
    check("upper RAM visible when VRAM banked out", full.read(0xF800) == 0x5A)
    full.port_out(PORT_STATUS_BANK, 0x80)  # D7 = map VRAM in
    check("VRAM overlay hides RAM", full.read(0xF800) == 0)
    full.write(0xF800, 0xA5)
    check("VRAM overlay writes the video array", full.vram[0] == 0xA5)


def test_ports():
    print("Model II ports:")
    bus = Model2Bus(b'')
    check("unmapped port floats high", bus.port_in(0x1234) == 0xFF)
    bus.port_out(0x1234, 0x5A)
    check("port write latches", bus.port_in(0x1234) == 0x5A)
    check("upper port byte ignored for decode", bus.port_in(0x34) == 0x5A)
    check("full port word preserved", 0x1234 in bus.ports)

    check("F9 reset enables ROM", bus.rom_enabled)
    check("FF reset latch is zero",
          (bus.bank, bus.vram_enabled, bus.video_on,
           bus.rtc_enabled, bus.columns_80) ==
          (0, False, True, False, True))
    bus.port_out(PORT_ROM_ENABLE, 0)
    check("F9 D0 clears ROM enable", not bus.rom_enabled)
    bus.port_out(PORT_STATUS_BANK, 0x80 | 0x20 | 0x01)
    check("FF D7 maps VRAM", bus.vram_enabled)
    check("FF D5 enables RTC", bus.rtc_enabled)
    check("FF D3-D0 stores bank", bus.bank == 1)
    check("FF read reports RTC and 80 columns",
          bus.port_in(PORT_STATUS_BANK) == 0x30)

    bus.keyboard_irq = True
    bus.keyboard_code = 0xC1
    check("FC read returns key code", bus.port_in(PORT_KEYBOARD_CRTC) == 0xC1)
    check("FC read clears keyboard IRQ", not bus.keyboard_irq)
    bus.rtc_pending = True
    bus.port_in(PORT_RTC_CLEAR)
    check("FE read clears RTC pending", not bus.rtc_pending)


def test_step_and_scheduler():
    print("Model II CPU and scheduler:")
    m = Model2(b'\x3e\x5a')                   # LD A,$5A
    check("one instruction T count", m.step() == 7, str(m._t))
    check("instruction side effect", m.cpu.a == 0x5A, hex(m.cpu.a))
    check("machine clock advanced", m._t == 7, str(m._t))
    m.run_tstates(100)
    check("run_tstates advances at least target", m._t >= 107, str(m._t))
    n = Model2(b'')
    n.run_frames(1)
    check("one frame advances the clock", n._t >= T_PER_FRAME, str(n._t))


def test_video_shape():
    print("Model II video skeleton:")
    m = Model2(b'')
    base = m.video.display_origin
    m.bus.vram[base] = ord('A')
    m.bus.vram[base + 80 + 79] = ord('Z')
    m.bus.vram[base + 81] = 150          # reverse-video forms glyph 0x16
    text = m.video.screen_text()
    rows = text.split('\n')
    check("24 rows", len(rows) == 24, str(len(rows)))
    check("80 columns per row", all(len(row) == 80 for row in rows))
    check("top-left cell decodes", rows[0][0] == 'A')
    check("row 1 last column decodes", rows[1][79] == 'Z')
    check("forms code decodes to its glyph", rows[1][1] == '━')
    check("40-column view is half-width",
          all(len(row) == 40 for row in m.video.screen_text_32().split('\n')))


def test_disk_flags():
    print("Model II disk density flags:")
    payloads = {(0, 1): b'\xA5' * 128, (1, 1): b'\x5A' * 256}
    dmk = make_model2_dmk(payloads)
    raw = dmk.to_bytes()
    track_len = int.from_bytes(raw[2:4], 'little')
    check("DMK header is single-sided with 0x2000 tracks",
          raw[4] == 0x10 and track_len == 0x2000,
          f"{raw[4]:02X}/{track_len:04X}")
    ptr0 = int.from_bytes(raw[16:18], 'little')
    ptr1 = int.from_bytes(raw[16 + track_len:18 + track_len], 'little')
    check("DMK track 0 IDAM is FM", not ptr0 & 0x8000)
    check("DMK track 1 IDAM is MFM", bool(ptr1 & 0x8000))
    check("DMK sector length codes follow the track",
          all(sec.length_code == (0 if sec.track == 0 else 1)
              for sec in dmk.sectors))

    imd = make_model2_imd(payloads)
    raw = imd.to_bytes()
    pos = raw.index(IMD_TERMINATOR) + 1
    mode0, _, _, count0, size0 = raw[pos:pos + 5]
    pos += 5 + count0 + 1 + 128           # map, record type, sector data
    mode1, _, _, _, size1 = raw[pos:pos + 5]
    check("IMD track 0 is FM mode with 128-byte sectors",
          (mode0, size0) == (imd_track_mode(0), imd_size_code(0)) == (0, 0),
          f"{mode0}/{size0}")
    check("IMD track 1 is MFM mode with 256-byte sectors",
          (mode1, size1) == (imd_track_mode(1), imd_size_code(1)) == (3, 1),
          f"{mode1}/{size1}")
    check("IMD sectors carry density and length",
          all(sec.density == (0 if sec.track == 0 else 1)
              and sec.length_code == (0 if sec.track == 0 else 1)
              for sec in imd.sectors))

    compressed = bytearray(IMD_HEADER + bytes([IMD_TERMINATOR]))
    compressed.extend((0, 0, 0, 1, 0, 1, 2, 0xFF, 0xA5))
    packed = IMDImage(bytes(compressed))
    check("IMD compressed run decodes",
          packed.sectors[0].data == b'\xA5' * 128)
    check("IMD compressed image is write-protected", packed.write_protected)

    with tempfile.NamedTemporaryFile(suffix='.imd', delete=False) as fh:
        fh.write(imd.to_bytes())
        path = fh.name
    try:
        loaded = load_image(path)
        check("load_image detects IMD by content",
              isinstance(loaded, IMDImage) and len(loaded.sectors) == 2)
    finally:
        os.unlink(path)

    boot = Model2(BOOT_ROM, fdc=True)
    boot.mount_disk(0, make_model2_imd({(0, 1): MODEL2_BOOT_SECTOR}))
    screen = ""
    for _ in range(10):
        boot.run_frames(1)
        screen = boot.video.screen_text()
        if SYNTHETIC_BANNER.decode() in screen:
            break
    check("IMD synthetic disk boots through the FDC",
          SYNTHETIC_BANNER.decode() in screen)


def test_load_rom():
    print("Model II ROM loader:")
    payload = bytes(range(64))
    with tempfile.NamedTemporaryFile(suffix='.b64', delete=False) as fh:
        fh.write(base64.b64encode(payload))
        path = fh.name
    try:
        check("base64 ROM decodes", load_rom(path) == payload)
    finally:
        os.unlink(path)


TESTS = {
    "memory": test_memory_law,
    "ports": test_ports,
    "step": test_step_and_scheduler,
    "video": test_video_shape,
    "disk": test_disk_flags,
    "rom": test_load_rom,
}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    names = argv or sorted(TESTS)
    for name in names:
        TESTS[name]()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print(f"  {failure}")
        return 1
    print("\nALL MODEL II SKELETON CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
