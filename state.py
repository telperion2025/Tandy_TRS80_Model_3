"""Versioned, strict save states for Model I, II, III and 4 machines.

Only architectural / machine state is serialized.  The ROM is identified by
a SHA-256 digest (never copied into a snapshot), attached disk media must be
mounted again by the caller with matching content, and an in-flight FDC
command makes saving an error rather than silently producing an unresumable
file.

Snapshots are plain JSON wrapped in a fixed magic header.  Bytes and
bytearrays are base64-tagged values; tuples, sets and dicts have explicit
type tags so their shape survives the round trip.  ``load_file()`` never uses
``pickle`` or ``eval`` and rejects unknown fields, unknown type tags, and
implausibly large documents before touching the target machine.  Snapshot
files are data, not executable code, but they are still machine-specific and
should only be loaded from sources you trust.

Snapshots are deliberately *not* a substitute for the ZEX runner's
instruction-level checkpoints: they capture the whole machine (clock,
keyboard, cassette, interrupt latches, MODSEL) at a convenient host moment.

Confidence: [S] on the chosen schema; the individual fields are [C] from the
existing port/timing acceptance suites.
"""
from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import json
import math
import os

STATE_VERSION = 2
MAGIC = b"TRS80STATE2\n"
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_NESTING = 64
MAX_ITEMS = 1_000_000
MAX_STRING_CHARS = 4 * 1024 * 1024
MAX_INT_BITS = 1024

CPU_KEYS = (
    "a", "f", "b", "c", "d", "e", "h", "l",
    "a_", "f_", "b_", "c_", "d_", "e_", "h_", "l_",
    "ix", "iy", "sp", "pc", "i", "r", "im", "wz",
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
PERIPHERAL_DENY = {"bus", "drives", "_pending", "_done"}
REQUIRED_KEYS = frozenset({
    "version", "kind", "cpu", "clock", "rom_sha256", "ram", "vram", "bus",
    "keyboard", "cassette", "printer_output", "fdc", "fdc_drives",
    "fdc_media_sha256", "dma", "pio_a", "ctc",
})
OPTIONAL_KEYS = frozenset({
    "memory", "vram_pages", "bank_ram", "crtc_regs",
})
_TAG = "__trs80__"
_SKIP = object()


# ---------------------------------------------------------------------------
# Strict JSON document codec
# ---------------------------------------------------------------------------
def _encode(value, depth: int = 0):
    """Convert plain snapshot data to JSON-safe values with type tags."""
    if depth > MAX_NESTING:
        raise ValueError("save-state nesting is too deep")
    if value is None or isinstance(value, (bool, int, float, str)):
        if isinstance(value, float) and not math.isfinite(value):
            raise ValueError("save state contains a non-finite float")
        if isinstance(value, int) and not isinstance(value, bool) \
                and value.bit_length() > MAX_INT_BITS:
            raise ValueError("save state contains an oversized integer")
        if isinstance(value, str) and len(value) > MAX_STRING_CHARS:
            raise ValueError("save state contains an oversized string")
        return value
    if isinstance(value, bytes):
        return {_TAG: "bytes", "data": base64.b64encode(value).decode("ascii")}
    if isinstance(value, bytearray):
        return {_TAG: "bytearray",
                "data": base64.b64encode(bytes(value)).decode("ascii")}
    if isinstance(value, (tuple, list)):
        if len(value) > MAX_ITEMS:
            raise ValueError("save state contains an oversized sequence")
        tag = "tuple" if isinstance(value, tuple) else "list"
        return {_TAG: tag, "items": [_encode(item, depth + 1) for item in value]}
    if isinstance(value, set):
        if len(value) > MAX_ITEMS:
            raise ValueError("save state contains an oversized set")
        return {_TAG: "set",
                "items": [_encode(item, depth + 1) for item in value]}
    if isinstance(value, dict):
        if len(value) > MAX_ITEMS:
            raise ValueError("save state contains an oversized mapping")
        return {_TAG: "dict", "items": [
            [_encode(key, depth + 1), _encode(item, depth + 1)]
            for key, item in value.items()
        ]}
    raise TypeError(f"save state contains unsupported type {type(value).__name__}")


def _decode(value, depth: int = 0):
    """Rebuild plain snapshot data, accepting only the tagged type set."""
    if depth > MAX_NESTING:
        raise ValueError("save-state nesting is too deep")
    if value is None or type(value) in (bool, int, float, str):
        if type(value) is float and not math.isfinite(value):
            raise ValueError("save state contains a non-finite float")
        if type(value) is int and value.bit_length() > MAX_INT_BITS:
            raise ValueError("save state contains an oversized integer")
        if type(value) is str and len(value) > MAX_STRING_CHARS:
            raise ValueError("save state contains an oversized string")
        return value
    if isinstance(value, list):
        if len(value) > MAX_ITEMS:
            raise ValueError("save state contains an oversized sequence")
        return [_decode(item, depth + 1) for item in value]
    if not isinstance(value, dict):
        raise ValueError("save state contains an unsupported JSON value")
    tag = value.get(_TAG)
    if tag in ("bytes", "bytearray"):
        if set(value) != {_TAG, "data"} or not isinstance(value["data"], str):
            raise ValueError("malformed byte value in save state")
        try:
            raw = base64.b64decode(value["data"].encode("ascii"), validate=True)
        except (UnicodeEncodeError, binascii.Error) as exc:
            raise ValueError("invalid base64 in save state") from exc
        return raw if tag == "bytes" else bytearray(raw)
    if tag in ("tuple", "list", "set"):
        if set(value) != {_TAG, "items"} or not isinstance(value["items"], list):
            raise ValueError("malformed sequence value in save state")
        items = [_decode(item, depth + 1) for item in value["items"]]
        if len(items) > MAX_ITEMS:
            raise ValueError("save state contains an oversized sequence")
        if tag == "tuple":
            return tuple(items)
        if tag == "set":
            try:
                return set(items)
            except TypeError as exc:
                raise ValueError("unhashable set member in save state") from exc
        return items
    if tag == "dict":
        if set(value) != {_TAG, "items"} or not isinstance(value["items"], list):
            raise ValueError("malformed mapping value in save state")
        if len(value["items"]) > MAX_ITEMS:
            raise ValueError("save state contains an oversized mapping")
        result = {}
        for pair in value["items"]:
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError("malformed mapping entry in save state")
            key = _decode(pair[0], depth + 1)
            item = _decode(pair[1], depth + 1)
            try:
                result[key] = item
            except TypeError as exc:
                raise ValueError("unhashable mapping key in save state") from exc
        return result
    raise ValueError("unknown type tag in save state")


def encode_document(snapshot: dict) -> bytes:
    """Encode a snapshot as a versioned, strict JSON document."""
    if not isinstance(snapshot, dict):
        raise TypeError("snapshot must be a dict")
    body = json.dumps(_encode(snapshot), separators=(",", ":"),
                      sort_keys=True).encode("utf-8")
    if len(MAGIC) + len(body) > MAX_FILE_BYTES:
        raise ValueError("save state is too large")
    return MAGIC + body


def decode_document(data: bytes) -> dict:
    """Decode and schema-check a snapshot document without executing it."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("save state must be bytes")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("save state file is too large")
    if not bytes(data).startswith(MAGIC):
        raise ValueError("not a TRS-80 save-state document")
    try:
        document = json.loads(bytes(data)[len(MAGIC):].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("malformed save-state JSON") from exc
    snapshot = _decode(document)
    if not isinstance(snapshot, dict):
        raise ValueError("save-state root is not a mapping")
    return snapshot


# ---------------------------------------------------------------------------
# Plain-data capture helpers
# ---------------------------------------------------------------------------
def _clone(value):
    """Plain-data deep copy, or ``_SKIP`` for callbacks/live objects."""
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


def _media_digest(drive) -> str | None:
    """Content fingerprint for mounted media, including sector metadata."""
    if drive is None:
        return None
    digest = hashlib.sha256()
    digest.update(bytes((1 if drive.write_protected else 0,)))
    sectors = list(getattr(drive, "sectors", []))
    digest.update(len(sectors).to_bytes(8, "little"))
    for sector in sectors:
        fields = (sector.track, sector.sector, sector.side, sector.dam,
                  sector.density, sector.length_code,
                  1 if sector.crc_error else 0, sector.index,
                  sector.dmk_track, sector.dmk_data_offset, sector.dmk_step)
        for field in fields:
            digest.update(int(field).to_bytes(8, "little", signed=True))
        data = bytes(sector.data)
        digest.update(len(data).to_bytes(8, "little"))
        digest.update(data)
    return digest.hexdigest()


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------
def _require_dict(value, label: str) -> dict:
    if not isinstance(value, dict):
        raise ValueError(f"save-state {label} is not a mapping")
    return value


def _require_keys(saved, expected, label: str) -> None:
    saved_keys, expected_keys = set(saved), set(expected)
    if saved_keys != expected_keys:
        missing = sorted(expected_keys - saved_keys)
        extra = sorted(saved_keys - expected_keys)
        raise ValueError(f"save-state {label} fields do not match "
                         f"(missing={missing}, unexpected={extra})")


def _reject_unknown_keys(saved, allowed, label: str) -> None:
    extra = sorted(set(saved) - set(allowed))
    if extra:
        raise ValueError(f"save-state {label} has unexpected fields: {extra}")


def _require_scalars(block, label: str) -> None:
    for key, value in block.items():
        if not isinstance(value, (bool, int, float)):
            raise ValueError(f"save-state {label} field {key} is not numeric")


def _require_bytes(value, label: str) -> bytes:
    if not isinstance(value, (bytes, bytearray)):
        raise ValueError(f"save-state {label} is not bytes")
    return bytes(value)


def _require_hex_digest(value, label: str) -> str:
    if not isinstance(value, str) or len(value) != 64:
        raise ValueError(f"save-state {label} is not a SHA-256 digest")
    try:
        int(value, 16)
    except ValueError as exc:
        raise ValueError(f"save-state {label} is not a SHA-256 digest") from exc
    return value


def _target_keys(target) -> set[str]:
    return {key for key in vars(target)
            if key not in PERIPHERAL_DENY
            and not (key.startswith("__") and key.endswith("__"))}


def _check_plain_block(saved, target, label: str) -> dict:
    block = _require_dict(saved, label)
    _require_keys(block, _target_keys(target), label)
    return block


# ---------------------------------------------------------------------------
# Public snapshot API
# ---------------------------------------------------------------------------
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
        "clock": {key: getattr(machine, key)
                  for key in CLOCK_KEYS if hasattr(machine, key)},
        "rom_sha256": hashlib.sha256(bytes(bus.rom)).hexdigest(),
        "ram": bytes(bus.ram),
        "vram": bytes(bus.vram),
        "bus": {key: getattr(bus, key) for key in BUS_SCALARS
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
            getattr(drive, "path", None) for drive in fdc.drives
        ],
        "fdc_media_sha256": [] if fdc is None else [
            _media_digest(drive) for drive in fdc.drives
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
    """Restore a strictly validated snapshot from the same machine/ROM."""
    snapshot = _require_dict(snapshot, "root")
    _reject_unknown_keys(snapshot, REQUIRED_KEYS | OPTIONAL_KEYS, "root")
    missing = REQUIRED_KEYS - set(snapshot)
    if missing:
        raise ValueError(f"save state is missing fields: {sorted(missing)}")
    if snapshot["version"] != STATE_VERSION:
        raise ValueError(f"unsupported save-state version: {snapshot['version']}")
    if snapshot["kind"] != type(machine).__name__:
        raise ValueError("save state belongs to a different machine")
    bus = machine.bus
    digest = hashlib.sha256(bytes(bus.rom)).hexdigest()
    if digest != _require_hex_digest(snapshot["rom_sha256"], "ROM digest"):
        raise ValueError("save state was captured with a different ROM")

    cpu = _require_dict(snapshot["cpu"], "CPU")
    _require_keys(cpu, CPU_KEYS, "CPU")
    _require_scalars(cpu, "CPU")
    clock = _require_dict(snapshot["clock"], "clock")
    _require_keys(clock, [key for key in CLOCK_KEYS if hasattr(machine, key)],
                  "clock")
    _require_scalars(clock, "clock")
    bus_state = _require_dict(snapshot["bus"], "bus")
    _require_keys(bus_state, [key for key in BUS_SCALARS if hasattr(bus, key)],
                  "bus")
    _require_scalars(bus_state, "bus")
    ram = _require_bytes(snapshot["ram"], "RAM")
    vram = _require_bytes(snapshot["vram"], "VRAM")
    if "memory" in snapshot:
        memory = _require_bytes(snapshot["memory"], "memory")
        if not hasattr(bus, "memory") or len(memory) != len(bus.memory):
            raise ValueError("save state memory size does not match")
    elif len(ram) != len(bus.ram):
        raise ValueError("save state RAM size does not match")
    if "vram_pages" in snapshot:
        pages = snapshot["vram_pages"]
        if not isinstance(pages, list) or not hasattr(bus, "vram_pages") \
                or len(pages) != len(bus.vram_pages):
            raise ValueError("save state VRAM layout does not match")
        for page in pages:
            _require_bytes(page, "VRAM page")
    elif len(vram) != len(bus.vram):
        raise ValueError("save state VRAM size does not match")
    if "bank_ram" in snapshot:
        bank = _require_bytes(snapshot["bank_ram"], "bank RAM")
        if getattr(bus, "bank_ram", None) is None or len(bank) != len(bus.bank_ram):
            raise ValueError("save state bank layout does not match")
    if "crtc_regs" in snapshot:
        regs = _require_dict(snapshot["crtc_regs"], "CRTC registers")
        if not hasattr(bus, "crtc_regs") or set(regs) != set(bus.crtc_regs):
            raise ValueError("save state CRTC layout does not match")

    for key, value in cpu.items():
        setattr(machine.cpu, key, value)
    for key, value in clock.items():
        setattr(machine, key, copy.deepcopy(value))
    if "memory" in snapshot:
        bus.memory[:] = snapshot["memory"]
    else:
        bus.ram[:] = ram
    for key, value in bus_state.items():
        setattr(bus, key, copy.deepcopy(value))
    if "vram_pages" in snapshot:
        for page, saved in zip(bus.vram_pages, snapshot["vram_pages"]):
            page[:] = saved
        bus.vram = bus.vram_pages[bus.video_page]
    else:
        bus.vram[:] = vram
    if "bank_ram" in snapshot:
        bus.bank_ram[:] = snapshot["bank_ram"]
    if "crtc_regs" in snapshot:
        bus.crtc_regs.clear()
        bus.crtc_regs.update(snapshot["crtc_regs"])
    # FAST and OPREG are restored as plain latches above; recompute the
    # derived raster/decode state so a FAST snapshot keeps 256-T lines and a
    # map-2 snapshot keeps the selected VRAM page.  [C]
    if hasattr(bus, "_sync_video_timing"):
        bus._sync_video_timing()
    if hasattr(bus, "_sync_video_page"):
        bus._sync_video_page()

    keyboard = _check_plain_block(snapshot["keyboard"], machine.keyboard,
                                  "keyboard")
    cassette = snapshot["cassette"]
    if cassette is not None:
        if getattr(bus, "cassette", None) is None:
            raise ValueError("save state cassette configuration does not match")
        cassette = _check_plain_block(cassette, bus.cassette, "cassette")
    for key, value in keyboard.items():
        setattr(machine.keyboard, key, copy.deepcopy(value))
    if cassette is not None:
        for key, value in cassette.items():
            setattr(bus.cassette, key, copy.deepcopy(value))
    if hasattr(bus, "printer_output"):
        output = snapshot["printer_output"]
        if not isinstance(output, list):
            raise ValueError("save-state printer output is not a list")
        bus.printer_output[:] = list(output)

    fdc = getattr(bus, "fdc", None)
    saved_fdc = snapshot["fdc"]
    if (fdc is None) != (saved_fdc is None):
        raise ValueError("save state FDC configuration does not match")
    paths, digests = snapshot["fdc_drives"], snapshot["fdc_media_sha256"]
    if not isinstance(paths, list) or not isinstance(digests, list):
        raise ValueError("save-state media lists are malformed")
    if fdc is None:
        if paths or digests:
            raise ValueError("save state media lists do not match a diskless bus")
    else:
        if len(paths) != len(fdc.drives) or len(digests) != len(fdc.drives):
            raise ValueError("save-state media lists do not match the FDC")
        mounted_paths = [getattr(drive, "path", None) for drive in fdc.drives]
        mounted_digests = [_media_digest(drive) for drive in fdc.drives]
        required_digests = [
            None if item is None else _require_hex_digest(item, "media digest")
            for item in digests
        ]
        if mounted_paths != paths or mounted_digests != required_digests:
            raise ValueError("mount the same disk media before restoring")
        saved_fdc = _check_plain_block(saved_fdc, fdc, "FDC")
        for key, value in saved_fdc.items():
            setattr(fdc, key, copy.deepcopy(value))

    for label, attr in (("DMA", "dma"), ("FDC PIO", "pio_a")):
        if label == "DMA":
            saved_block = snapshot["dma"]
        else:
            if "pio_a" not in snapshot:
                continue
            saved_block = snapshot["pio_a"]
        target = getattr(bus, attr, None)
        if saved_block is None:
            if target is not None:
                raise ValueError(f"save state {label} configuration does not match")
            continue
        if target is None:
            raise ValueError(f"save state {label} configuration does not match")
        block = _check_plain_block(saved_block, target, label)
        for key, value in block.items():
            setattr(target, key, copy.deepcopy(value))

    if "ctc" in snapshot:
        ctc = getattr(bus, "ctc", None)
        saved_ctc = snapshot["ctc"]
        if (ctc is None) != (saved_ctc is None):
            raise ValueError("save state CTC configuration does not match")
        if ctc is not None:
            ctc.restore(copy.deepcopy(saved_ctc))


def save_file(machine, path: str | os.PathLike[str]) -> dict:
    """Capture state, write a strict JSON document, and return the snapshot."""
    snapshot = capture(machine)
    with open(path, "wb") as fh:
        fh.write(encode_document(snapshot))
    return snapshot


def load_file(machine, path: str | os.PathLike[str]) -> None:
    """Load a snapshot written by :func:`save_file`."""
    with open(path, "rb") as fh:
        data = fh.read()
    restore(machine, decode_document(data))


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
