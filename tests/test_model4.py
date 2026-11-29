#!/usr/bin/env python3
"""Model 4 M4-1 acceptance: real-ROM boot, OPREG maps and clock latch.

The unchanged Model III suite is driven through ``tools/run_m4_acceptance``;
this file covers the hardware that is genuinely new in the Model 4.

Usage:
    python3 -m tests.test_model4          # everything
    python3 -m tests.test_model4 boot
    python3 -m tests.test_model4 opreg
"""
import hashlib
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from machine.disk import load_image          # noqa: E402
from machine.model4 import Model4, load_rom  # noqa: E402
from machine.model4_synthetic import (      # noqa: E402
    BOOT_ROM, MODEL4_BOOT_SECTOR,
)
from ui.frontend import FrontendController   # noqa: E402
from ui.keymap import normalise_model        # noqa: E402
from ui.render import (                      # noqa: E402
    MODEL4_HEIGHT, MODEL4_WIDTH, decode_cell, model4_layout,
    model4_screen_text, model4_vram_bytes,
)

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}")
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


def bare_machine(ram_size: int = 0x10000) -> Model4:
    return Model4(bytes(0x3800), ram_size=ram_size)


def test_real_rom_boot():
    print("real Model 4 ROM boot:")
    controller = FrontendController(model=4)
    screen = controller.screen_text()
    check("boots to READY", "READY" in screen, repr(screen[-80:]))
    check("shows the Model III-compatible banner",
          "Radio Shack Model III Basic" in screen)
    controller.type_text("PRINT 9")
    check("BASIC evaluates an expression", " 9\n" in controller.screen_text(),
          repr(controller.screen_text()[-60:]))
    check("status labels the machine",
          controller.status().startswith("Model 4"), controller.status())


def test_opreg_map_switching():
    print("OPREG memory maps:")
    m = bare_machine()
    bus = m.bus
    check("map 0 is the default", bus.map_sel == 0)
    bus.write(0x4000, 0x41)
    check("map 0 RAM is at 0x4000", bus.read(0x4000) == 0x41)
    check("Model III-relative ram view still works", bus.ram[0] == 0x41)
    bus.write(0x0000, 0x42)             # ROM window: write ignored
    check("map 0 ROM is read-only", bus.read(0x0000) == 0x00)

    bus.port_out(0x84, 0x01)            # map 1
    bus.write(0x0000, 0x43)
    check("map 1 exposes low RAM", bus.read(0x0000) == 0x43)
    bus.write(0x3C00, 0x44)
    check("map 1 keeps the 1K video page", bus.read(0x3C00) == 0x44)
    m.keyboard.rows[0] = 0xFF           # fake a row-0 key press
    check("map 1 keeps the keyboard window", bus.read(0x3B01) == 0xFF)
    m.keyboard.rows[0] = 0x00

    bus.port_out(0x84, 0x02)            # map 2
    bus.write(0xF123, 0x45)
    check("map 2 RAM runs to 0xF3FF", bus.read(0xF123) == 0x45)
    bus.write(0xF800, 0x46)
    bus.write(0xFF00, 0x47)
    check("map 2 has a contiguous 2K video window",
          bus.read(0xF800) == 0x46 and bus.read(0xFF00) == 0x47)

    bus.port_out(0x84, 0x03)            # map 3
    bus.write(0x3C00, 0x48)
    check("map 3 is all RAM", bus.read(0x3C00) == 0x48)


def test_opreg_bits_and_ports():
    print("OPREG bits, FAST mirror and CRTC:")
    m = bare_machine()
    bus = m.bus
    bus.port_out(0x85, 0x84)            # aliases of 0x84
    check("0x85 aliases OPREG", bus.opreg == 0x84)
    check("80-column bit decoded", bus.width_80)
    check("inverse bit clear for 0x84", not bus.inverse_video)
    bus.port_out(0x85, 0x8C)            # add the INVERSE bit
    check("inverse bit decoded", bus.inverse_video)
    check("page bit selects the active 1K page",
          bus.vram is bus.vram_pages[1])

    check("FAST starts clear", not m.fast_clock)
    check("FAST absent from 0xFF mirror", (bus.port_in(0xFF) & 0x40) == 0)
    bus.port_out(0xEC, 0x40)
    check("0xEC bit 6 sets FAST", m.fast_clock)
    check("FAST mirrored on 0xFF", (bus.port_in(0xFF) & 0x40) == 0x40)
    check("FAST switches the RTC period", m.rtc_period == 67584)
    check("FAST switches the frame length", m.frame_tstates == 81100)
    bus.port_out(0xEC, 0x00)
    check("clearing FAST restores compatibility timing",
          not m.fast_clock and m.rtc_period == 81100 and
          m.frame_tstates == 40550)

    bus.port_out(0x88, 0x0A)
    bus.port_out(0x89, 0x1F)
    check("CRTC register/data writes latch", bus.crtc_regs.get(0x0A) == 0x1F)
    bus.port_out(0x90, 0x01)
    check("sounder port latches", bus.sounder)


def test_128k_banking():
    print("128K page-copy commands:")
    m = bare_machine(0x20000)
    bus = m.bus
    bus.bank_ram[:0x8000] = bytes([0x5A]) * 0x8000
    bus.port_out(0x84, 0x60)            # ENPAGE+DESPAGE: lower half -> lower RAM
    check("upper-bank lower half copied into lower RAM",
          bus.memory[0] == 0x5A and bus.memory[0x7FFF] == 0x5A)
    check("bank copy leaves upper RAM untouched", bus.memory[0x8000] == 0x00)
    bus.bank_ram[0x8000:] = bytes([0xA5]) * 0x8000
    bus.port_out(0x84, 0x70)            # ENPAGE+SRCPAGE+DESPAGE
    check("upper-bank upper half copied into lower RAM",
          bus.memory[0] == 0xA5 and bus.memory[0x7FFF] == 0xA5)


def test_fast_clock_and_render_helpers():
    print("FAST clock and 80-column render helpers:")
    m = bare_machine()
    m.bus.port_out(0xEC, 0x40)
    t0 = m._t
    m.run_frames(1)
    check("FAST advances 81100 T per frame", m._t - t0 == 81100,
          str(m._t - t0))
    check("FAST RTC period is 60 Hz", m.rtc_period == 67584)
    m.bus.port_out(0xEC, 0x00)
    check("compatibility frame length restored after clear",
          m.frame_tstates == 40550)

    check("80x24 geometry", (MODEL4_WIDTH, MODEL4_HEIGHT) == (640, 192))
    check("80-column layout", model4_layout(True, False) == (80, 8, 8, 640))
    check("40-column MODSEL layout",
          model4_layout(True, True) == (40, 16, 8, 640))
    check("64-column fallback matches Model III",
          model4_layout(False, False) == (64, 10, 15, 640))
    check("inverse text decodes across 0x80-0xFE",
          decode_cell(0xC1, inverse=True) == ("text", "A") and
          decode_cell(0xD4, inverse=True) == ("text", "T") and
          decode_cell(0xB8, inverse=True) == ("text", "8"))
    check("inverse mode replaces semigraphics with text",
          decode_cell(0x81, inverse=True)[0] == "blank")

    m.bus.port_out(0x84, 0x02)          # map 2: both pages at 0xF800
    m.bus.write(0xF800, 0x5A)          # page 0, offset 0
    m.bus.write(0xFC00, 0xA5)          # page 1, offset 0
    data = model4_vram_bytes(m.bus)
    check("map 2 exposes both 1K pages", len(data) == 0x800 and
          data[0] == 0x5A and data[0x400] == 0xA5)


def test_preserved_dos_boot():
    print("preserved Model 4 DOS boot:")
    rom = load_rom(os.path.join(ROOT, "roms", "model4.rom.b64"))
    # LS-DOS bank-switches OPREG between maps 2 and 3 around the date/time
    # prompts, so the exact value depends on which side of that toggle the
    # 200-frame sample lands.  Both values have the ROM mapped out; pin the
    # accepted set rather than a transient value.  [C]
    cases = (
        ("trsdos-6.02.01-ar-set1.dmk", (0x86,), "TRSDOS Ready", None),
        ("lsdos-6.03.01-1h-set1.dmk", (0x86, 0x87), "LS-DOS Ready", "12:00:00"),
    )
    for name, opregs, ready, time_answer in cases:
        m = Model4(rom, fdc=True)
        m.bus.fdc.index_period = 10_000
        m.bus.fdc.index_width = 500
        m.mount_disk(0, load_image(os.path.join(ROOT, "disks", name)))
        for _ in range(200):
            m.run_frames(1)
        screen = model4_screen_text(m.bus)
        check(f"{name} reaches the date prompt",
              "Date MM/DD/YY" in screen, repr(screen[-100:]))
        check(f"{name} maps the ROM out via OPREG",
              m.bus.opreg in opregs and m.bus.map_sel != 0,
              hex(m.bus.opreg))

        m.type_line("01/01/80", settle_frames=2)
        for _ in range(250):
            m.run_frames(1)
        if time_answer:
            screen = model4_screen_text(m.bus)
            check(f"{name} asks for the time",
                  "Time HH:MM:SS" in screen, repr(screen[-100:]))
            m.type_line(time_answer, settle_frames=2)
            for _ in range(250):
                m.run_frames(1)
        screen = model4_screen_text(m.bus)
        check(f"{name} reaches its command prompt",
              ready in screen, repr(screen[-140:]))


def test_preserved_cpm_boot():
    print("preserved Model 4 CP/M 3 boot:")
    rom = load_rom(os.path.join(ROOT, "roms", "model4.rom.b64"))
    m = Model4(rom, fdc=True)
    m.bus.fdc.index_period = 10_000
    m.bus.fdc.index_width = 500
    m.mount_disk(0, load_image(
        os.path.join(ROOT, "disks", "cpm-plus-3.0-model4-1.dsk")))

    for _ in range(200):
        m.run_frames(1)
    screen = model4_screen_text(m.bus)
    check("CP/M reaches the date prompt",
          "ENTER DATE (MM/DD/YY)" in screen, repr(screen[-100:]))

    m.type_line("01/01/80", settle_frames=2)
    for _ in range(300):
        m.run_frames(1)
    screen = model4_screen_text(m.bus)
    check("CP/M reaches the time prompt",
          "ENTER TIME (HH:MM:SS)" in screen, repr(screen[-100:]))

    m.type_line("12:00:00", settle_frames=2)
    for _ in range(400):
        m.run_frames(1)
    screen = model4_screen_text(m.bus)
    check("CP/M reaches the A prompt", screen.strip().endswith("A>"),
          repr(screen[-100:]))
    check("CP/M runs in map 2 with 80-column video",
          m.bus.map_sel == 2 and m.bus.width_80, hex(m.bus.opreg))

    m.type_line("DIR", settle_frames=2)
    for _ in range(500):
        m.run_frames(1)
    screen = model4_screen_text(m.bus)
    check("CP/M can run a disk command",
          "COPYDISK COM" in screen and screen.strip().endswith("A>"),
          repr(screen[-160:]))

    # DATE is a real on-disk .COM program, not a CCP builtin.  Running it
    # proves that the preserved CP/M 3 CCP can load and execute a user
    # command through the inherited WD1793 and the 80-column map.
    m.type_line("DATE", settle_frames=2)
    for _ in range(500):
        m.run_frames(1)
    screen = model4_screen_text(m.bus)
    check("CP/M runs an on-disk .COM application",
          "a>date" in screen.lower() and "01/02/80" in screen
          and "12:00:" in screen and screen.strip().endswith("A>"),
          repr(screen[-160:]))


def test_preserved_montezuma_cpm_boot():
    print("preserved Model 4 Montezuma CP/M 2.2 boot:")
    rom = load_rom(os.path.join(ROOT, "roms", "model4.rom.b64"))
    disk_path = os.path.join(ROOT, "disks",
                             "cpm-2.2-montezuma-model4.dmk")
    with open(disk_path, "rb") as fh:
        digest = hashlib.sha256(fh.read()).hexdigest()
    check("Montezuma disk fingerprint",
          digest == "a4b190f382011795dad9bd6c9800f7414859833d936663339d867fc748b12317",
          digest)

    m = Model4(rom, fdc=True)
    m.bus.fdc.index_period = 10_000
    m.bus.fdc.index_width = 500
    m.mount_disk(0, load_image(disk_path))
    for _ in range(150):
        m.run_frames(1)
    screen = model4_screen_text(m.bus)
    check("Montezuma CP/M reaches the A prompt",
          "Montezuma Micro/JBO" in screen and screen.strip().endswith("A>"),
          repr(screen[-160:]))
    check("Montezuma inverse-video banner renders as text",
          "TRS-80 Model 4 64k CP/M vers 2.2" in screen,
          repr(screen[:120]))

    m.type_line("DIR", settle_frames=2)
    for _ in range(500):
        m.run_frames(1)
    screen = model4_screen_text(m.bus)
    check("Montezuma CP/M runs a disk command",
          "CONFIG   COM" in screen and "MBASIC   COM" in screen
          and screen.strip().endswith("A>"), repr(screen[-200:]))


def test_synthetic_rom_and_disk():
    print("clean-room Model 4 ROM and disk:")
    rom_path = os.path.join(ROOT, "roms", "model4-synthetic.rom.b64")
    disk_path = os.path.join(ROOT, "disks", "model4-synthetic.dsk")

    check("committed synthetic ROM matches the assembled source",
          load_rom(rom_path) == BOOT_ROM, rom_path)
    disk = load_image(disk_path)
    boot = disk.find(0, 1, density=1)
    check("committed synthetic disk boots the assembled sector",
          boot is not None and bytes(boot.data) == MODEL4_BOOT_SECTOR,
          disk_path)

    controller = FrontendController(model=4, rom_path=rom_path, boot=False)
    controller.run_frames(100)
    screen = controller.screen_text()
    check("synthetic ROM boots an 80-column monitor",
          "TRS-80 MODEL 4 SYNTHETIC ROM" in screen and
          controller.machine.bus.map_sel == 0 and
          controller.machine.bus.width_80, repr(screen[:120]))
    controller.type_text("DIR")
    controller.run_frames(200)
    check("synthetic ROM runs a keyboard command",
          "FILE1    COM" in controller.screen_text())

    controller = FrontendController(model=4, rom_path=rom_path, fdc=True,
                                    boot=False)
    controller.machine.mount_disk(0, load_image(disk_path))
    controller.run_frames(100)
    controller.type_text("B")
    controller.run_frames(300)
    screen = controller.screen_text()
    check("synthetic ROM boots the synthetic disk via the WD1793",
          "MODEL 4 SYNTHETIC DISK" in screen and screen.strip().endswith(">"),
          repr(screen[-120:]))


def test_state_roundtrip():
    print("Model 4 save states:")
    m = bare_machine()
    bus = m.bus
    bus.port_out(0x84, 0x81)            # map 1, video page 1
    bus.write(0x3C00, 0x11)
    bus.write(0x4000, 0x22)
    snapshot = m.save_state()

    bus.write(0x3C00, 0x33)
    bus.write(0x4000, 0x44)
    bus.port_out(0x84, 0x00)
    m.load_state(snapshot)

    check("OPREG restored", bus.opreg == 0x81)
    check("active video page restored",
          bus.vram is bus.vram_pages[1] and bus.vram[0] == 0x11)
    check("inactive page restored independently",
          bus.vram_pages[0][0] == 0x00)
    check("map 1 RAM restored", bus.memory[0x4000] == 0x22)


def test_frontend_key_mapping():
    print("frontend model mapping:")
    check("m4 normalises to 4", normalise_model("m4") == 4)
    controller = FrontendController(model=4, boot=False)
    check("m4 maps the lowercase A through SHIFT",
          controller.key_for_char("a") == ("A", True))
    check("m4 default ROM is the Model 4 dump",
          controller.rom_path.name == "model4.rom.b64")


TESTS = {
    "boot": test_real_rom_boot,
    "opreg": test_opreg_map_switching,
    "bits": test_opreg_bits_and_ports,
    "bank": test_128k_banking,
    "fast": test_fast_clock_and_render_helpers,
    "dos": test_preserved_dos_boot,
    "cpm": test_preserved_cpm_boot,
    "cpm22": test_preserved_montezuma_cpm_boot,
    "synthrom": test_synthetic_rom_and_disk,
    "state": test_state_roundtrip,
    "keys": test_frontend_key_mapping,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    names = list(TESTS) if not argv else argv
    unknown = [name for name in names if name not in TESTS]
    if unknown:
        print("unknown test(s): " + ", ".join(unknown))
        print("choose from: " + ", ".join(TESTS))
        return 2
    for name in names:
        TESTS[name]()
    if FAILURES:
        print("\nFAILURES:")
        for failure in FAILURES:
            print("  " + failure)
        return 1
    print("\nALL MODEL 4 M4-1 CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
