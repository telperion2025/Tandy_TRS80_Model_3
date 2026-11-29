"""Versioned, explicit save states for Model I, III and 4 machines.

Only architectural / machine state is serialized.  The ROM is identified by
a SHA-256 digest (never copied into a snapshot), attached disk media must be
mounted again by the caller on restore, and an in-flight FDC command makes
saving an error rather than silently producing an unresumable file.  All
values are plain ints/bools/strings/bytes/bytearrays/lists/tuples/sets/dicts
so ``pickle`` stays deterministic; no CPU opcode tables or bound-method
callbacks are included.  Only load snapshots from a trusted source.

Snapshots are deliberately *not* a substitute for the ZEX runner's
instruction-level checkpoints: they capture the whole machine (clock,
keyboard, cassette, interrupt latches, MODSEL) at a convenient host moment.

Confidence: [S] on the chosen schema; the individual fields are [C] from the
existing port/timing acceptance suites.
"""
from __future__ import annotations

import copy
import hashlib
import os
import pickle

STATE_VERSION = 1

CPU_KEYS = (
    "a", "f", "b", "c", "d", "e", "h", "l",
    "a_", "f_", "b_", "c_", "d_", "e_", "h_", "l_",
    "ix", "iy", "sp", "pc", "i", "r", "im",
    "iff1", "iff2", "int_line", "nmi_line", "halted",
    "_pfx", "_disp_used", "_ei_pending", "_ei_waited",
    "_and_h", "_last_ts_extra",
)

CLOCK_KEYS = ("_t", "_next_timer", "_next_rtc", "_vram_waits",
              "_nmi_level", "_kbirq_level")

BUS_SCALARS = (
    "irq_latch", "irq_status", "irq_mask", "nmi_mask", "nmi_pending",
    "motor_timeout", "front_panel_reset", "diswait", "enextio",
    "enaltset", "modsel", "cas_motor", "cas_select", "cas_in_level",
    "cas_in_bit500", "cas_in_bit1500", "cas_out", "printer_status",
    "rtc_pending", "drvsel", "_fdc_acc", "t",
    "opreg", "crtc_select", "sounder", "fast",
)

FDC_SKIP = {"bus", "drives", "_pending", "_done"}
_SKIP = object()


def _clone(value):
    """Plain-data deep copy, or ``_SKIP`` for callbacks/live objects.

    Tuples/sets/dicts matter here: cassette event logs are ``(t, level)``
    tuples, the keyboard tracks held keys in a set, and the FDC keeps sector
    ranges as tuples.  Bytearrays must stay bytearrays so later ``extend()``
    calls still work after a restore.  [S]
    """
    if isinstance(value, (int, float, bool, str, bytes, type(None))):
        return value
    if isinstance(value, bytearray):
        return bytearray(value)
    if isinstance(value, tuple):
        clone = tuple(_clone(item) for item in value)
        return _SKIP if any(item is _SKIP for item in clone) else clone
    if isinstance(value, list):
        clone = [_clone(item) for item in value]
        return _SKIP if any(item is _SKIP for item in clone) else clone
    if isinstance(value, set):
        clone = {_clone(item) for item in value}
        return _SKIP if any(item is _SKIP for item in clone) else clone
    if isinstance(value, dict) and all(_clone(key) is not _SKIP
                                       and _clone(item) is not _SKIP
                                       for key, item in value.items()):
        return {_clone(key): _clone(item) for key, item in value.items()}
    return _SKIP


def _plain(obj) -> dict:
    """Copy only plain-data attributes (never callbacks or live objects)."""
    state = {}
    for key, value in vars(obj).items():
        clone = _clone(value)
        if clone is not _SKIP:
            state[key] = clone
    return state


def capture(machine) -> dict:
    """Return a versioned snapshot of ``machine``'s current state."""
    bus = machine.bus
    fdc = getattr(bus, "fdc", None)
    if fdc is not None and (getattr(fdc, "_pending", None) is not None or
                            getattr(fdc, "_done", None) is not None):
        raise ValueError("cannot save state with an in-flight FDC command")
    snapshot = {
        "version": STATE_VERSION,
        "kind": type(machine).__name__,
        "cpu": {key: getattr(machine.cpu, key) for key in CPU_KEYS},
        "clock": {key: copy.deepcopy(getattr(machine, key))
                  for key in CLOCK_KEYS if hasattr(machine, key)},
        "rom_sha256": hashlib.sha256(bytes(bus.rom)).hexdigest(),
        "ram": bytes(bus.ram),
        "vram": bytes(bus.vram),
        "bus": {key: copy.deepcopy(getattr(bus, key)) for key in BUS_SCALARS
                if hasattr(bus, key)},
        "keyboard": _plain(machine.keyboard),
        # Model II has no cassette port; keep the block optional so its save
        # states use the same shared format as Models I/III/4.
        "cassette": None if getattr(bus, "cassette", None) is None
        else _plain(bus.cassette),
        "printer_output": list(getattr(bus, "printer_output", [])),
        "fdc": None if fdc is None else {
            key: value for key, value in _plain(fdc).items()
            if key not in FDC_SKIP
        },
        "fdc_drives": [] if fdc is None else [
            None if drive is None else getattr(drive, "path", None)
            for drive in fdc.drives
        ],
        # Model II DMA state is optional so Model I/III/4 snapshots stay
        # readable.  The bus reference is never serialized.
        "dma": None if getattr(bus, "dma", None) is None else {
            key: value for key, value in _plain(bus.dma).items()
            if key != "bus"
        },
        # Model II FDC PIO state is optional too.  Its bus back-reference is
        # never serialized.
        "pio_a": None if getattr(bus, "pio_a", None) is None else {
            key: value for key, value in _plain(bus.pio_a).items()
            if key != "bus"
        },
        # Model II CTC state is optional so non-Model-II snapshots stay
        # readable.
        "ctc": None if getattr(bus, "ctc", None) is None
        else bus.ctc.snapshot(),
    }
    # Model 4 additions are optional so Model I/III snapshots stay readable.
    if hasattr(bus, "memory"):
        snapshot["memory"] = bytes(bus.memory)
    if hasattr(bus, "vram_pages"):
        snapshot["vram_pages"] = [bytes(page) for page in bus.vram_pages]
    if getattr(bus, "bank_ram", None) is not None:
        snapshot["bank_ram"] = bytes(bus.bank_ram)
    if hasattr(bus, "crtc_regs"):
        snapshot["crtc_regs"] = dict(bus.crtc_regs)
    return snapshot


def restore(machine, snapshot: dict) -> None:
    """Restore a snapshot captured from the same machine/ROM combination."""
    if snapshot.get("version") != STATE_VERSION:
        raise ValueError(f"unsupported save-state version: {snapshot.get('version')}")
    if snapshot.get("kind") != type(machine).__name__:
        raise ValueError("save state belongs to a different machine")
    bus = machine.bus
    digest = hashlib.sha256(bytes(bus.rom)).hexdigest()
    if digest != snapshot.get("rom_sha256"):
        raise ValueError("save state was captured with a different ROM")
    for key, value in snapshot["cpu"].items():
        setattr(machine.cpu, key, value)
    for key, value in snapshot["clock"].items():
        setattr(machine, key, copy.deepcopy(value))
    if "memory" in snapshot and hasattr(bus, "memory"):
        if len(snapshot["memory"]) != len(bus.memory):
            raise ValueError("save state RAM size does not match")
        bus.memory[:] = snapshot["memory"]
    else:
        bus.ram[:] = snapshot["ram"]
    for key, value in snapshot["bus"].items():
        setattr(bus, key, copy.deepcopy(value))
    if "vram_pages" in snapshot:
        pages = snapshot["vram_pages"]
        if not hasattr(bus, "vram_pages") or len(pages) != len(bus.vram_pages):
            raise ValueError("save state VRAM layout does not match")
        for page, saved in zip(bus.vram_pages, pages):
            page[:] = saved
        bus.vram = bus.vram_pages[bus.video_page]
    else:
        bus.vram[:] = snapshot["vram"]
    if "bank_ram" in snapshot:
        bank = getattr(bus, "bank_ram", None)
        if bank is None or len(snapshot["bank_ram"]) != len(bank):
            raise ValueError("save state bank layout does not match")
        bank[:] = snapshot["bank_ram"]
    if "crtc_regs" in snapshot and hasattr(bus, "crtc_regs"):
        bus.crtc_regs.clear()
        bus.crtc_regs.update(snapshot["crtc_regs"])
    # FAST and OPREG are restored as plain latches above; recompute the
    # derived raster/decode state so a FAST snapshot keeps 256-T lines and a
    # map-2 snapshot keeps the selected VRAM page.  [C]
    if hasattr(bus, "_sync_video_timing"):
        bus._sync_video_timing()
    if hasattr(bus, "_sync_video_page"):
        bus._sync_video_page()
    for obj_key, saved in (("keyboard", snapshot["keyboard"]),
                           ("cassette", snapshot["cassette"])):
        if saved is None:
            continue
        target = (machine.keyboard if obj_key == "keyboard"
                  else getattr(bus, "cassette", None))
        if target is None:
            raise ValueError("save state cassette configuration does not match")
        for key, value in saved.items():
            setattr(target, key, copy.deepcopy(value))
    if hasattr(bus, "printer_output"):
        bus.printer_output[:] = list(snapshot["printer_output"])
    fdc = getattr(bus, "fdc", None)
    saved_fdc = snapshot["fdc"]
    if (fdc is None) != (saved_fdc is None):
        raise ValueError("save state FDC configuration does not match")
    if fdc is not None:
        mounted = [None if drive is None else getattr(drive, "path", None)
                   for drive in fdc.drives]
        if mounted != snapshot["fdc_drives"]:
            raise ValueError("mount the same disk media before restoring")
        for key, value in saved_fdc.items():
            setattr(fdc, key, copy.deepcopy(value))
    if "dma" in snapshot:
        dma = getattr(bus, "dma", None)
        saved_dma = snapshot["dma"]
        if (dma is None) != (saved_dma is None):
            raise ValueError("save state DMA configuration does not match")
        if dma is not None:
            for key, value in saved_dma.items():
                setattr(dma, key, copy.deepcopy(value))
    if "pio_a" in snapshot:
        pio = getattr(bus, "pio_a", None)
        saved_pio = snapshot["pio_a"]
        if (pio is None) != (saved_pio is None):
            raise ValueError("save state FDC PIO configuration does not match")
        if pio is not None:
            for key, value in saved_pio.items():
                setattr(pio, key, copy.deepcopy(value))
    if "ctc" in snapshot:
        ctc = getattr(bus, "ctc", None)
        saved_ctc = snapshot["ctc"]
        if (ctc is None) != (saved_ctc is None):
            raise ValueError("save state CTC configuration does not match")
        if ctc is not None:
            ctc.restore(copy.deepcopy(saved_ctc))


def save_file(machine, path: str | os.PathLike[str]) -> dict:
    """Capture state, write it to ``path`` and return the snapshot."""
    snapshot = capture(machine)
    with open(path, "wb") as fh:
        pickle.dump(snapshot, fh, protocol=4)
    return snapshot


def load_file(machine, path: str | os.PathLike[str]) -> None:
    """Load a snapshot written by :func:`save_file`."""
    with open(path, "rb") as fh:
        restore(machine, pickle.load(fh))


def attach(machine_class):
    """Add ``save_state()`` / ``load_state()`` to a machine class."""
    def save_state(self):
        return capture(self)

    def load_state(self, snapshot):
        restore(self, snapshot)

    if not hasattr(machine_class, "save_state"):
        machine_class.save_state = save_state
    if not hasattr(machine_class, "load_state"):
        machine_class.load_state = load_state
    return machine_class
