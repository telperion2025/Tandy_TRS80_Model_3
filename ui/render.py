"""Tk-free raster helpers shared by the TRS-80 frontends.

Model I already has a 384x192 dot framebuffer in ``model1.video``; we only
need to turn its 0/1 rows into a PPM image Tk can display.  Model III has no
dot framebuffer yet, so the Tk app draws its 64x16 cell grid directly.  The
geometry helpers here keep that drawing logic simple and testable.

All graphics codes are derived from ``machine.video.graphics_rows()``; the
Model III font itself is drawn by Tk's monospace text renderer, so no
proprietary font data is copied into the frontend.  [S]
"""
from __future__ import annotations

from machine.video import SCREEN_COLS, SCREEN_ROWS, graphics_rows

MODEL3_WIDTH = SCREEN_COLS * 10          # 640
MODEL3_HEIGHT = SCREEN_ROWS * 15         # 240
MODEL3_CELL_H = 15


def bits_to_ppm(rows, scale: int = 1, *,
                foreground: tuple[int, int, int] = (0, 0, 0),
                background: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    """0/1 scanline rows -> raw 24-bit PPM bytes (Tk ``PhotoImage`` format)."""
    if scale < 1:
        raise ValueError("scale must be >= 1")
    matrix = [list(row) for row in rows]
    if not matrix:
        return b""
    width = len(matrix[0])
    if any(len(row) != width for row in matrix):
        raise ValueError("all PPM rows must have the same width")
    head = f"P6\n{width * scale} {len(matrix) * scale}\n255\n".encode("ascii")
    fg = bytes(foreground)
    bg = bytes(background)
    out = bytearray(head)
    for row in matrix:
        line = bytearray()
        for bit in row:
            line.extend(fg if bit else bg)
        wide = bytes(line) * scale
        for _ in range(scale):
            out.extend(wide)
    return bytes(out)


def decode_cell(code: int) -> tuple[str, object]:
    """Classify one TRS-80 display byte.

    Returns ``('text', str)``, ``('block', '')``, ``('graphics', rows)`` or
    ``('blank', '')``.  Codes 0x80-0xFF are graphics cells; 0x80 is simply
    the all-clear pattern and 0xC0-0xFF alias 0x80-0xBF.  [C]
    """
    if 0x20 <= code < 0x7F:
        return "text", chr(code)
    if 0x01 <= code <= 0x1F:
        return "block", ""
    if code >= 0x80:
        return "graphics", graphics_rows(code)
    return "blank", ""


def model3_layout(modsel: bool = False) -> tuple[int, int, int, int]:
    """Return ``(cols, cell_w, cell_h, total_w)`` for the current mode."""
    cols = SCREEN_COLS // 2 if modsel else SCREEN_COLS
    cell_w = MODEL3_WIDTH // cols
    return cols, cell_w, MODEL3_CELL_H, MODEL3_WIDTH


def model3_cell_rects(row: int, col: int, code: int, cell_w: int,
                      cell_h: int) -> list[tuple[int, int, int, int]]:
    """Lit 2x3 squot rectangles for one graphics cell, in canvas pixels."""
    kind, payload = decode_cell(code)
    if kind != "graphics":
        return []
    sq_w = cell_w // 2
    sq_h = cell_h // 3
    rects = []
    for gy, pair in enumerate(payload):
        for gx, lit in enumerate(pair):
            if lit:
                rects.append((col * cell_w + gx * sq_w,
                              row * cell_h + gy * sq_h,
                              sq_w, sq_h))
    return rects
