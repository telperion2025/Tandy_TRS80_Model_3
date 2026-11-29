#!/usr/bin/env python3
"""Stage M2-4 acceptance: keyboard codes, CTC, CRTC, RTC and video."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from model2.machine import Model2                        # noqa: E402
from model2.spec import (                                # noqa: E402
    PORT_CRTC_DATA, PORT_CTC_BASE, PORT_KEYBOARD_CRTC, PORT_RTC_CLEAR,
    PORT_STATUS_BANK, T_PER_RTC,
)
from model2.video import decode_cell_m2, is_reverse      # noqa: E402
from state import capture, restore                        # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"{'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")


def test_keyboard():
    print("Model II serial keyboard:")
    m = Model2(b'')
    check("CAPS-A code is confirmed 0xC1", m.keyboard.code_for('A') == 0xC1,
          hex(m.keyboard.code_for('A')))
    check("CAPS-1 code is confirmed 0xB1", m.keyboard.code_for('1') == 0xB1)
    check("CONTROL-1 code is confirmed 0xA1",
          m.keyboard.code_for('1', 'CONTROL') == 0xA1)

    m.keyboard.send_char('A')
    check("sent code latches in FC register", m.bus.keyboard_code == 0xC1)
    check("sent code raises keyboard IRQ", m.bus.keyboard_irq)
    check("FC read returns the code", m.bus.port_in(PORT_KEYBOARD_CRTC) == 0xC1)
    check("FC read clears keyboard IRQ", not m.bus.keyboard_irq)
    check("unknown key is rejected", not m.keyboard.send_char('{'))
    check("keyboard press injects a code", m.keyboard.code_for('Z') == 0xDA)

    # The keyboard IRQ is a CTC channel 3 trigger, not a direct CPU INT [C per
    # MAME's trs80m2.cpp].  Firmware loads the vector base with an even write
    # to channel 0; channel 3 acknowledges base + 3*2.
    m.bus.port_out(PORT_CTC_BASE, 0xA0)
    m.bus.port_out(PORT_CTC_BASE + 3, 0xC7)
    m.bus.port_out(PORT_CTC_BASE + 3, 0x01)
    m.keyboard.send_code(0xB0)
    m.step()
    check("keyboard IRQ triggers CTC channel 3", m.bus.ctc.interrupt_pending)
    check("CTC channel 3 vector", m.bus.port_in(0xFFFF) == 0xA6,
          hex(0xA6))
    check("CTC acknowledge clears keyboard INT",
          not m.bus.ctc.interrupt_pending)

    saved = capture(m)
    m.bus.ctc.vector_base = 0
    m.bus.ctc.channels[3].armed = False
    restore(m, saved)
    check("CTC state saved and restored",
          m.bus.ctc.vector_base == 0xA0 and m.bus.ctc.channels[3].armed)


def test_crtc_and_rtc():
    print("Model II CRTC and RTC:")
    m = Model2(b'')
    m.bus.port_out(PORT_KEYBOARD_CRTC, 0x0A)   # write CRTC address
    m.bus.port_out(PORT_CRTC_DATA, 0x2E)       # write CRTC register 10
    check("CRTC register write", m.bus.crtc_regs[0x0A] == 0x2E)
    m.bus.port_out(PORT_KEYBOARD_CRTC, 0x0A)
    check("CRTC register read", m.bus.port_in(PORT_CRTC_DATA) == 0x2E)

    m.bus.port_out(PORT_STATUS_BANK, 0x20)     # enable RTC interrupt
    check("RTC enable reads back in FF D5", m.bus.port_in(PORT_STATUS_BANK) & 0x20)
    m.run_tstates(T_PER_RTC + 1)
    check("30 Hz RTC raises pending", m.bus.rtc_pending)
    check("RTC enable drives CPU NMI", m._nmi_pending())
    m.bus.port_in(PORT_RTC_CLEAR)
    check("FE read clears RTC pending", not m.bus.rtc_pending)


def test_video_attributes():
    print("Model II video attributes:")
    check("ASCII glyph decodes", decode_cell_m2('A'.encode()[0]) == 'A')
    check("D7 is reverse video, not glyph data", is_reverse(0xC1))
    check("plain A is not reverse", not is_reverse(0x41))
    check("high-bit form mirrors low glyph", decode_cell_m2(128) == '┏')

    m = Model2(b'')
    m.bus.port_out(PORT_STATUS_BANK, 0x80)     # map VRAM, 80 columns
    base = m.video.display_origin
    m.bus.vram[base] = 0xC1                    # reverse 'A'
    m.bus.vram[base + 1] = 0x42                # plain 'B'
    check("80-column screen text", m.video.screen_text().splitlines()[0][:2] == 'AB')
    mask = m.video.reverse_mask()[0]
    check("reverse flag decoded", mask[0] and not mask[1])

    m.bus.port_out(PORT_STATUS_BANK, 0x90)     # map VRAM, 40 columns
    check("40-column mode selects 40 cells", m.video.columns == 40)
    check("40-column view is half-width",
          len(m.video.screen_text_40().splitlines()[0]) == 40)
    check("40-column text keeps the first cells",
          m.video.screen_text_40().splitlines()[0][:2] == 'AB')


TESTS = {
    "keyboard": test_keyboard,
    "crtc": test_crtc_and_rtc,
    "video": test_video_attributes,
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
    print("\nALL MODEL II INPUT CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
