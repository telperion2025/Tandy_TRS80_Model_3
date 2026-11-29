#!/usr/bin/env python3
"""Focused regression tests for the review fixes.

Covers the Model II curses special keys, the Model II Tk cassette menu and
IM0 interrupt vector acceptance.  The historical script-style ``check()``
format matches the rest of the suite.
"""
import curses
import os
import sys
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

try:
    import ui.tk_frontend as tk_frontend                 # noqa: E402
except ImportError:                                      # pragma: no cover
    tk_frontend = None       # headless CI without python-tk

from ui.curses_frontend import (                         # noqa: E402
    CURSES_KEYSYM_CODES, curses_key_to_trs, help_text,
)
from ui.keymap import MATRICES, SPECIAL_KEYS_MODEL2       # noqa: E402
from z80.core import Bus, Z80                            # noqa: E402

FAILURES = []


def check(name, cond, detail=""):
    if not cond:
        FAILURES.append(f"{name}: {detail}")
    print(f"  {'PASS' if cond else 'FAIL'}  {name} {detail}".rstrip())
    if not cond:
        raise AssertionError(f"{name}: {detail}")
    return bool(cond)


# ---------------------------------------------------------------------------
# 1. Curses Model II special keys
# ---------------------------------------------------------------------------
def _first_curses_code(keysym):
    for code in CURSES_KEYSYM_CODES[keysym]:
        value = getattr(curses, code, None) if isinstance(code, str) else code
        if value is not None and value >= 0:
            return value
    raise AssertionError(f"no usable curses code for {keysym}")


def test_curses_model2_keys():
    print("curses Model II special keys:")
    advertised = [sym for sym in SPECIAL_KEYS_MODEL2
                  if sym in CURSES_KEYSYM_CODES]
    check("Model II advertises ESC/BACKSPACE/TAB/F1/F2",
          {"Escape", "BackSpace", "Tab", "F1", "F2"} <= set(advertised),
          repr(sorted(advertised)))
    for keysym in advertised:
        name = SPECIAL_KEYS_MODEL2[keysym]
        code = _first_curses_code(keysym)
        check(f"{keysym} -> real matrix key {name}", name in MATRICES[2],
              f"curses code {code}")
        check(f"curses {keysym} maps to {name}",
              curses_key_to_trs(code, 2) == (name, False),
              repr(curses_key_to_trs(code, 2)))
    help_line = help_text(2)
    for token in ("ESC", "BACKSPACE", "TAB", "F1", "F2"):
        check(f"Model II help advertises {token}", token in help_line,
              repr(help_line))

    check("Model 3 Escape still maps to BREAK",
          curses_key_to_trs(27, 3) == ("BREAK", False))
    check("Model 3 BackSpace still maps to BREAK",
          curses_key_to_trs(8, 3) == ("BREAK", False))
    check("Model 3 Home still maps to CLEAR",
          curses_key_to_trs(curses.KEY_HOME, 3) == ("CLEAR", False))
    check("Model 3 F3 still maps to F3",
          curses_key_to_trs(curses.KEY_F3, 3) == ("F3", False))
    check("Model II does not advertise F3",
          curses_key_to_trs(curses.KEY_F3, 2) is None)


# ---------------------------------------------------------------------------
# 2. Tk cassette menu
# ---------------------------------------------------------------------------
class _FakeMenu:
    def __init__(self, master=None, **kwargs):
        self.master = master
        self.kwargs = kwargs
        self.entries = []

    def _add(self, kind, **kwargs):
        self.entries.append((kind, kwargs))
        return kwargs

    def add_command(self, **kwargs):
        return self._add("command", **kwargs)

    def add_cascade(self, **kwargs):
        return self._add("cascade", **kwargs)

    def add_separator(self, **kwargs):
        return self._add("separator", **kwargs)

    def add_radiobutton(self, **kwargs):
        return self._add("radiobutton", **kwargs)


def _cassette_entries(model):
    """Build the real _build_menu() with a recording stand-in for tk."""
    captured = {}
    app = object.__new__(tk_frontend.TRS80App)
    app.controller = SimpleNamespace(model=model, clear_tape=lambda: None)
    app.scale = 1
    app.config = lambda **kwargs: captured.update(kwargs)
    original = tk_frontend.tk
    tk_frontend.tk = SimpleNamespace(
        Menu=_FakeMenu, IntVar=lambda master, value=0: value)
    try:
        app._build_menu()
    finally:
        tk_frontend.tk = original
    menubar = captured["menu"]
    cassette = next(kwargs for kind, kwargs in menubar.entries
                    if kind == "cascade" and kwargs.get("label") == "Cassette")
    return cassette["menu"].entries


def test_tk_cassette_menu_model2():
    print("Tk cassette menu:")
    if tk_frontend is None:
        print("  SKIP  tkinter is not installed")
        return
    check("model 2 cassette commands disabled",
          not tk_frontend.cassette_menu_enabled(2))
    for model in (1, 3, 4):
        check(f"model {model} cassette commands unchanged",
              tk_frontend.cassette_menu_enabled(model))

    entries = _cassette_entries(2)
    labels = [kwargs.get("label") for _, kwargs in entries]
    check("model 2 shows only a disabled cassette notice",
          len(entries) == 1 and labels == [tk_frontend.MODEL2_CASSETTE_NOTICE]
          and entries[0][1].get("state") == "disabled",
          repr(entries))

    for model in (1, 3, 4):
        labels = [kwargs.get("label") for _, kwargs in _cassette_entries(model)]
        check(f"model {model} keeps live cassette commands",
              "Load CAS..." in labels and "Capture CSAVE line..." in labels
              and "Clear tape" in labels, repr(labels))


# ---------------------------------------------------------------------------
# 3. IM0 interrupt acceptance
# ---------------------------------------------------------------------------
def _load(cpu, addr, data):
    for offset, byte in enumerate(data):
        cpu.bus.write(addr + offset, byte)
    cpu.pc = addr


class _DeviceBus(Bus):
    def __init__(self, vector):
        super().__init__()
        self.im0_vector = vector


class _CallableDeviceBus(Bus):
    def __init__(self, vector):
        super().__init__()
        self.vector = vector

    def im0_vector(self):
        return self.vector


def _accept(cpu):
    cpu.sp = 0x9000
    cpu.iff1 = True
    _load(cpu, 0x8000, [0x00])
    cpu.int_line = True
    return cpu.step()


def test_im0_vector():
    print("IM0 interrupt vector:")
    check("unconnected bus supplies 0xFF", Z80()._im0_opcode(), 0xFF)

    cpu = Z80(_DeviceBus(0xCF))                       # RST 8
    cpu.im = 0
    ticks = _accept(cpu)
    check("IM0 uses the device RST vector", cpu.pc, 0x0008)
    check("IM0 timing unchanged at 13T", ticks, 13)
    check("IM0 pushes the return address",
          cpu.bus.read(0x8FFE) | (cpu.bus.read(0x8FFF) << 8), 0x8000)
    check("IM0 clears IFF1", not cpu.iff1, True)

    cpu = Z80(_CallableDeviceBus(0xD7))               # RST 10 via callable
    cpu.im = 0
    _accept(cpu)
    check("IM0 accepts a callable vector", cpu.pc, 0x0010)

    cpu = Z80()                                       # no device attribute
    cpu.im = 0
    _accept(cpu)
    check("IM0 default 0xFF is RST 7 -> 0038", cpu.pc, 0x0038)

    cpu = Z80(_DeviceBus(0xC7))                       # RST 0
    cpu.im = 0
    _accept(cpu)
    check("IM0 RST 0 vector", cpu.pc == 0x0000, 0x0000)

    cpu = Z80(_DeviceBus(0xCF))
    cpu.im = 1
    _accept(cpu)
    check("IM1 ignores the IM0 device byte and keeps 0038", cpu.pc, 0x0038)

    check("Bus.video_wait_states default unchanged",
          Bus().video_wait_states(0x3C00, False, 123) == 0, 0)


TESTS = {
    "curses_model2_keys": test_curses_model2_keys,
    "tk_cassette_menu": test_tk_cassette_menu_model2,
    "im0_vector": test_im0_vector,
}


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    names = argv or sorted(TESTS)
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
    print("\nALL REVIEW FIX CHECKS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
