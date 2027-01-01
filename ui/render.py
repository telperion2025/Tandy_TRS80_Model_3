# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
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

# Model 4 native text mode: 80x24 cells in a 640x192 raster. The 64x16
# compatibility mode reuses the Model III grid above. [C/S]
MODEL4_80_COLS = 80
MODEL4_80_ROWS = 24
MODEL4_WIDTH = MODEL4_80_COLS * 8        # 640
MODEL4_HEIGHT = MODEL4_80_ROWS * 8       # 192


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


def decode_cell(code: int, inverse: bool = False) -> tuple[str, object]:
    """Classify one TRS-80 display byte.

    Returns ``('text', str)``, ``('block', '')``, ``('graphics', rows)`` or
    ``('blank', '')``.  Codes 0x80-0xFF are graphics cells; 0x80 is simply
    the all-clear pattern and 0xC0-0xFF alias 0x80-0xBF.  On the Model 4
    with OPREG INVERSE set, bit 7 selects inverse text instead, so 0xC0-0xFE
    decode as the visible ASCII characters 0x40-0x7E.  [C]
    """
    if inverse and code >= 0xC0:
        char = code & 0x7F
        if 0x20 <= char < 0x7F:
            return "text", chr(char)
        return "blank", ""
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


def model2_layout(columns_80: bool = True) -> tuple[int, int, int, int]:
    """Return ``(cols, cell_w, cell_h, total_w)`` for Model II text.

    Both 80x24 and 40x24 modes use the 640x192 pixel raster; 40-column cells
    are twice as wide.  [C per TRM video module]
    """
    cols = MODEL4_80_COLS if columns_80 else MODEL4_80_COLS // 2
    return cols, MODEL4_WIDTH // cols, 8, MODEL4_WIDTH


def model4_layout(width_80: bool = True,
                  modsel: bool = False) -> tuple[int, int, int, int]:
    """Return ``(cols, cell_w, cell_h, total_w)`` for a Model 4 mode.

    80-column mode uses 8x8 cells; 40 columns doubles their width.  Calling
    with ``width_80=False`` simply returns the Model III 64/32-column grid.
    """
    if not width_80:
        return model3_layout(modsel)
    cols = MODEL4_80_COLS // 2 if modsel else MODEL4_80_COLS
    return cols, MODEL4_WIDTH // cols, 8, MODEL4_WIDTH


def model4_vram_bytes(bus) -> bytes:
    """Visible VRAM bytes for the current Model 4 memory map.

    Maps 0/1 expose one 1K page at ``0x3C00`` (selected by OPREG bit 7);
    map 2 exposes both 1K pages contiguously at ``0xF800``.  Native 80-column
    software (TRSDOS 6 / LS-DOS 6) keeps drawing from both pages even when it
    later switches to map 3, so ``width_80`` selects the full 2K view too.
    ``bus.vram`` remains the active single page for the Model III draw path.
    """
    if hasattr(bus, "vram_pages") and (
            getattr(bus, "map_sel", 0) == 2 or
            getattr(bus, "width_80", False)):
        return b"".join(bytes(page) for page in bus.vram_pages)
    return bytes(getattr(bus, "vram", b""))


def model4_screen_text(bus) -> str:
    """Non-empty 80x24 text lines from the active Model 4 VRAM pages.

    Graphics and inverse-control bytes render as spaces, matching the
    Model III text-view convention and keeping assertions readable.  [S]
    """
    data = model4_vram_bytes(bus)
    inverse = bool(getattr(bus, "inverse_video", False))
    lines = []
    for row in range(MODEL4_80_ROWS):
        chars = []
        for col in range(MODEL4_80_COLS):
            pos = row * MODEL4_80_COLS + col
            if pos >= len(data):
                break
            kind, payload = decode_cell(data[pos], inverse=inverse)
            chars.append(payload if kind == "text" else " ")
        lines.append("".join(chars).rstrip())
    while lines and not lines[-1]:
        lines.pop()
    return "\n".join(lines)
