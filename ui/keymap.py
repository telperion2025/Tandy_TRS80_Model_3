# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Pure key mapping for the Tkinter frontends.

Tk hands us a ``keysym`` and (usually) a Unicode ``char``.  The emulator's
keyboard objects want a matrix key name plus whether SHIFT is held.  Keeping
this translation Tk-free makes it testable without a display.

Physical Shift keys are intentionally *not* forwarded as matrix SHIFT: the
Tk ``char`` already tells us whether the user typed ``A`` or ``a`` (and
``!`` vs ``1``), which matches the ROM shift tables more reliably than
tracking modifier state.  [S]
"""
from __future__ import annotations

from machine.keyboard import KEY_MATRIX as KEY_MATRIX3
from machine.keyboard import SHIFTED_KEY as SHIFTED_KEY3
from machine.keyboard import typing_key as typing_key3
from model1.keyboard import KEY_MATRIX as KEY_MATRIX1
from model1.keyboard import KEYBOARD_SHIFTED as SHIFTED_KEY1
from model1.keyboard import typing_key as typing_key1
from model2.keyboard import KEY_ALIASES as MODEL2_ALIASES
from model2.keyboard import KEY_MATRIX as MODEL2_MATRIX
from model2.keyboard import typing_key as typing_key2

# The Model 4 uses the Model III keyboard matrix in compatibility mode and
# for native BASIC; the 4P's extra keys are a later frontend concern.  The
# Model II keyboard is serial, so its "matrix" is just the known code names.
MATRICES = {
    1: KEY_MATRIX1, 3: KEY_MATRIX3, 4: KEY_MATRIX3,
    2: frozenset(MODEL2_MATRIX) | frozenset(MODEL2_ALIASES),
}
SHIFT_TABLES = {1: SHIFTED_KEY1, 3: SHIFTED_KEY3, 4: SHIFTED_KEY3, 2: {}}
TYPING = {1: typing_key1, 3: typing_key3, 4: typing_key3, 2: typing_key2}

# Keysyms that never produce a character we should send to the TRS-80.
MODIFIER_KEYSYMS = frozenset({
    "Shift_L", "Shift_R", "Meta_L", "Meta_R", "Alt_L", "Alt_R",
    "ISO_Level3_Shift", "Num_Lock", "Scroll_Lock",
})

# Physical key -> TRS-80 matrix key.  BREAK is Escape because the Model I
# BREAK key is a plain matrix key, not a reset line.  CLEAR maps to Home /
# Clear since modern keyboards no longer have a dedicated CLEAR key.  [S]
SPECIAL_KEYS = {
    "Return": "ENTER", "KP_Enter": "ENTER",
    "Escape": "BREAK",
    "Home": "CLEAR", "Clear": "CLEAR",
    "Up": "UP", "Down": "DOWN", "Left": "LEFT", "Right": "RIGHT",
    "F1": "F1", "F2": "F2", "F3": "F3",
    "Control_L": "CONTROL", "Control_R": "CONTROL",
    "Caps_Lock": "CAPS",
}

# The Model II has its own ESC/BACKSPACE/TAB keys and only F1/F2, so its
# special-key names come from the serial keyboard matrix rather than the
# Model I/III switch matrix.
SPECIAL_KEYS_MODEL2 = {
    "Return": "ENTER", "KP_Enter": "ENTER",
    "Escape": "ESC", "BackSpace": "BACKSPACE", "Tab": "TAB",
    "Up": "UP", "Down": "DOWN", "Left": "LEFT", "Right": "RIGHT",
    "F1": "F1", "F2": "F2",
    "Control_L": "CONTROL", "Control_R": "CONTROL",
    "Caps_Lock": "CAPS",
}

# Fallback for keysyms whose ``event.char`` is empty on some platforms.
KEYSYM_CHARS = {
    "space": " ",
    "exclam": "!", "quotedbl": '"', "numbersign": "#", "dollar": "$",
    "percent": "%", "ampersand": "&", "apostrophe": "'",
    "parenleft": "(", "parenright": ")", "asterisk": "*", "plus": "+",
    "comma": ",", "minus": "-", "period": ".", "slash": "/",
    "colon": ":", "semicolon": ";", "less": "<", "equal": "=",
    "greater": ">", "question": "?", "at": "@",
    "bracketleft": "[", "backslash": "\\", "bracketright": "]",
    "asciicircum": "^", "underscore": "_", "grave": "`",
    "braceleft": "{", "bar": "|", "braceright": "}", "asciitilde": "~",
}


def normalise_model(model: int | str) -> int:
    """Accept ``1/2/3/4`` and ``'m1'``/``'m2'``/``'m3'``/``'m4'`` spellings."""
    text = str(model).lower()
    if text in ("1", "m1", "model1"):
        return 1
    if text in ("2", "m2", "model2", "model ii"):
        return 2
    if text in ("3", "m3", "model3"):
        return 3
    if text in ("4", "m4", "model4", "model iv"):
        return 4
    raise ValueError(f"unknown TRS-80 model: {model!r}")


def char_to_trs(ch: str, model: int | str) -> tuple[str, bool | str] | None:
    """Host character -> ``(matrix key, shift held)``, or None if unmapped."""
    number = normalise_model(model)
    if ch == " ":
        return "SPACE", False
    if len(ch) != 1 or ord(ch) < 0x20 or ord(ch) > 0x7E:
        return None
    key, shift = TYPING[number](ch)
    if key not in MATRICES[number]:
        return None
    return key, shift


def keysym_to_trs(keysym: str, model: int | str,
                  char: str = "") -> tuple[str, bool | str] | None:
    """Tk keysym (and optional char) -> ``(matrix key, shift held)``."""
    number = normalise_model(model)
    specials = SPECIAL_KEYS_MODEL2 if number == 2 else SPECIAL_KEYS
    special = specials.get(keysym)
    if special is not None:
        return (special, False) if special in MATRICES[number] else None
    if keysym.startswith("KP_") and len(keysym) == 4 and keysym[3].isdigit():
        return keysym[3], False
    if keysym in MODIFIER_KEYSYMS or keysym.startswith("Alt"):
        return None
    if len(char) == 1 and ord(char) >= 0x20:
        return char_to_trs(char, number)
    if len(keysym) == 1 and ord(keysym) >= 0x20:
        return char_to_trs(keysym, number)
    fallback = KEYSYM_CHARS.get(keysym)
    return None if fallback is None else char_to_trs(fallback, number)


# Descriptive alias used by callers that already have a char.
key_for_event = keysym_to_trs
