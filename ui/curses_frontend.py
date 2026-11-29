#!/usr/bin/env python3
"""Curses frontend for the Model I / II / III / 4 emulators.

This is a text-only companion to ``ui.tk_frontend.py``: all machine work
still lives in :class:`ui.frontend.FrontendController`.  The terminal draws
``screen_text()`` (64x16, 80x24 or the Model I text view), a status line and a
one-line key map.  Printable characters use the same ROM shift tables as Tk;
ENTER, arrows and the model's special keys (ESC/BACKSPACE/TAB/F1/F2 on Model
II, CLEAR/BREAK/F1-F3 on the other models) use curses key codes.  F10 or
Ctrl-C quits.  [S]

Usage:

    python3 -m ui.curses_frontend --model m3
    python3 -m ui.curses_frontend --model m2
    python3 -m ui.curses_frontend --model m4 --fdc
    python3 -m ui.curses_frontend --model m1 --level level1
"""
from __future__ import annotations

import argparse
import sys

from .frontend import FrontendController
from .keymap import (
    MATRICES, SPECIAL_KEYS, SPECIAL_KEYS_MODEL2, char_to_trs, normalise_model,
)

HELP = "F10/Ctrl-C quit | Enter ENTER | Esc BREAK | Home CLEAR | arrows/F1-F3"
MODEL2_HELP = ("F10/Ctrl-C quit | Enter ENTER | Esc ESC | "
               "Bksp BACKSPACE | Tab TAB | arrows/F1-F2")

# Curses reports special keys as integers, so translate them to the same host
# keysyms Tk uses and share ui.keymap's matrix names.  String entries are
# resolved against ``curses`` at call time; integers are portable fallbacks.
CURSES_KEYSYM_CODES = {
    "Return": ("KEY_ENTER", 10, 13),
    "Escape": (27,),
    "BackSpace": ("KEY_BACKSPACE", 8, 127),
    "Tab": ("KEY_TAB", 9),
    "Home": ("KEY_HOME",),
    "Up": ("KEY_UP",), "Down": ("KEY_DOWN",),
    "Left": ("KEY_LEFT",), "Right": ("KEY_RIGHT",),
    "F1": ("KEY_F1",), "F2": ("KEY_F2",), "F3": ("KEY_F3",),
}


def help_text(model: int | str) -> str:
    """Return the one-line key map for ``model``."""
    return MODEL2_HELP if normalise_model(model) == 2 else HELP


def curses_key_to_trs(key: int, model: int | str) -> tuple[str, bool] | None:
    """Map a curses ``getch()`` result to a matrix key and SHIFT state.

    Model II gets its own ESC/BACKSPACE/TAB/F1/F2 names from
    :data:`ui.keymap.SPECIAL_KEYS_MODEL2`; the other models keep the original
    BREAK/CLEAR/F1-F3 behaviour.
    """
    import curses

    number = normalise_model(model)
    keysym = None
    for symbol, codes in CURSES_KEYSYM_CODES.items():
        for code in codes:
            value = getattr(curses, code, None) if isinstance(code, str) else code
            if value is not None and value >= 0 and value == key:
                keysym = symbol
                break
        if keysym is not None:
            break
    if keysym is not None:
        specials = SPECIAL_KEYS_MODEL2 if number == 2 else SPECIAL_KEYS
        name = specials.get(keysym)
        if name is None and number != 2 and keysym == "BackSpace":
            # Curses has always treated BackSpace as BREAK.  Tk's model 1/3
            # table has no BackSpace row, so keep that legacy alias here.
            name = "BREAK"
        if name is not None:
            return (name, False) if name in MATRICES[number] else None
        return None
    if 0x20 <= key <= 0x7E:
        return char_to_trs(chr(key), model)
    return None


def render_lines(controller: FrontendController, rows: int,
                 cols: int) -> list[str]:
    """Build the terminal rows: screen, status line and key-map line."""
    if rows <= 0 or cols <= 0:
        return []
    width = cols - 1                    # curses cannot write the final cell
    screen_rows = max(0, rows - 2)
    lines = []
    for line in controller.screen_text().splitlines()[:screen_rows]:
        lines.append(line.replace('\t', ' ')[:width].ljust(width))
    while len(lines) < screen_rows:
        lines.append(' ' * width)
    help_line = help_text(controller.model)
    status = (controller.status() + '  |  ' + help_line)[:width].ljust(width)
    lines.append(status)
    if rows > 1:
        lines.append(help_line[:width].ljust(width))
    return lines


def run(controller: FrontendController, *, interval_ms: int = 20,
        frames: int = 1) -> int:
    """Run the curses event loop with ``frames`` emulated frames per tick."""
    import curses

    curses.set_escdelay(25)

    def main(stdscr) -> int:
        stdscr.nodelay(True)
        stdscr.timeout(max(1, interval_ms))
        try:
            curses.curs_set(0)
        except curses.error:
            pass
        quit_key = getattr(curses, 'KEY_F10', -2)
        while True:
            for _ in range(max(1, frames)):
                controller.advance(1)
            max_y, max_x = stdscr.getmaxyx()
            stdscr.erase()
            for y, line in enumerate(render_lines(controller, max_y, max_x)):
                if y >= max_y:
                    break
                stdscr.addnstr(y, 0, line, max(0, max_x - 1))
            stdscr.refresh()

            key = stdscr.getch()
            if key < 0:
                continue
            if key == 3 or key == quit_key:
                break
            mapped = curses_key_to_trs(key, controller.model)
            if mapped is not None:
                controller.tap(*mapped)
        return 0

    return curses.wrapper(main)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="m3",
                        choices=["m1", "m2", "m3", "m4"])
    parser.add_argument("--level", default="level2",
                        choices=["level1", "level2"],
                        help="Model I BASIC level (ignored for Models III/4)")
    parser.add_argument("--rom", help="override the bundled ROM path")
    parser.add_argument("--disk",
                        help="Model II: override the default synthetic boot disk")
    parser.add_argument("--ei", action="store_true",
                        help="Model I: attach the Expansion Interface")
    parser.add_argument("--fdc", action="store_true",
                        help="Model III/4: attach the WD1793")
    parser.add_argument("--interval", type=int, default=20,
                        help="terminal tick in milliseconds")
    parser.add_argument("--frames", type=int, default=1,
                        help="emulated frames per tick")
    parser.add_argument("--no-boot", action="store_true",
                        help="leave the machine at the first ROM prompt")
    args = parser.parse_args(argv)

    controller = FrontendController(
        model=normalise_model(args.model), level=args.level,
        rom_path=args.rom, disk_path=args.disk, ei=args.ei, fdc=args.fdc,
        boot=not args.no_boot)
    return run(controller, interval_ms=args.interval, frames=args.frames)


if __name__ == "__main__":
    sys.exit(main())
