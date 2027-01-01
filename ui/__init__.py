# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Host frontends for the TRS-80 Model I / Model III emulators.

The Tkinter desktop frontend lives in :mod:`ui.tk_frontend`; the model-facing
logic in :mod:`ui.frontend` is deliberately Tk-free so it can be exercised by
acceptance tests without opening a window.
"""
from .frontend import FrontendController  # noqa: F401
from .keymap import key_for_event, keysym_to_trs  # noqa: F401
from .render import bits_to_ppm, model3_cell_rects  # noqa: F401

__all__ = [
    "FrontendController",
    "key_for_event",
    "keysym_to_trs",
    "bits_to_ppm",
    "model3_cell_rects",
]
