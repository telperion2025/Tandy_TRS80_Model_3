#!/usr/bin/env python3
# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Curses frontend for the Model I / III / 4 emulators.

This is a text-only companion to ``ui.tk_frontend.py``: all machine work
still lives in :class:`ui.frontend.FrontendController`.  The terminal draws
``screen_text()`` (64x16, 80x24 or the Model I text view), a status line and a
one-line key map.  Printable characters use the same ROM shift tables as Tk;
arrows, F1-F3, CLEAR, BREAK and ENTER use curses key codes.  F10 or Ctrl-C
quits.  [S]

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
from .keymap import char_to_trs, normalise_model

HELP = "F10/Ctrl-C quit | Enter ENTER | Esc BREAK | Home CLEAR | arrows/F1-F3"


def curses_key_to_trs(key: int, model: int | str) -> tuple[str, bool] | None:
    """Map a curses ``getch()`` result to a matrix key and SHIFT state."""
    import curses

    specials = {
        curses.KEY_ENTER: "ENTER", 10: "ENTER", 13: "ENTER",
        curses.KEY_HOME: "CLEAR",
        curses.KEY_UP: "UP", curses.KEY_DOWN: "DOWN",
        curses.KEY_LEFT: "LEFT", curses.KEY_RIGHT: "RIGHT",
        curses.KEY_F1: "F1", curses.KEY_F2: "F2", curses.KEY_F3: "F3",
        27: "BREAK", curses.KEY_BACKSPACE: "BREAK", 8: "BREAK", 127: "BREAK",
    }
    name = specials.get(key)
    if name is not None:
        number = normalise_model(model)
        from .keymap import MATRICES
        return (name, False) if name in MATRICES[number] else None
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
    status = (controller.status() + '  |  ' + HELP)[:width].ljust(width)
    lines.append(status)
    if rows > 1:
        lines.append(HELP[:width].ljust(width))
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
