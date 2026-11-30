"""Versioned, strict save states for Model I, II, III and 4 machines.

Only architectural / machine state is serialized.  The ROM is identified by
a SHA-256 digest (never copied into a snapshot), attached disk media must be
mounted again by the caller with matching content, and an in-flight FDC
command makes saving an error rather than silently producing an unresumable
file.

Snapshots are plain JSON wrapped in a fixed magic header.  Bytes and
bytearrays are base64-tagged values; tuples, sets and dicts have explicit
type tags so their shape survives the round trip.  ``load_file()`` never uses
``pickle`` or ``eval``.  Documents are fully decoded and schema-checked into
plain local values **before** the target machine is touched, so a rejected
document cannot leave a half-restored machine behind.  Snapshot files are
data, not executable code, but they are machine-specific and should only be
loaded from sources you trust.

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
import stat
import tempfile
from datetime import datetime

STATE_VERSION = 4
MAGIC = b"TRS80STATE4\n"
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_NESTING = 64
MAX_ITEMS = 1_000_000
MAX_STRING_CHARS = 4 * 1024 * 1024
MAX_INT_BITS = 1024
MAX_SCALAR_INT = 1 << 40
MAX_SCALAR_FLOAT = 1e15

# Architectural widths.  The generic bounds above keep documents safe, but a
# 16-bit PC or an 8-bit latch should never carry a 2^35 value just because it
# fits the generic integer cap.
CPU_16_KEYS = frozenset({"ix", "iy", "sp", "pc", "wz"})
CPU_8_KEYS = frozenset({
    "a", "f", "b", "c", "d", "e", "h", "l",
    "a_", "f_", "b_", "c_", "d_", "e_", "h_", "l_",
    "i", "r", "_pfx",
})
CPU_IM_MAX = 2
# The core only ever writes 0, 5, 6 or 7 extra T-states for taken branches and
# repeat instructions; a larger value would inject bogus timing after resume.
CPU_EXTRA_MAX = 7

# Model II ``port_out`` records both the full 16-bit port word and its low-byte
# alias, so port-map keys are 16-bit even though port values stay bytes.
PORT_KEY_MAX = 0xFFFF
BUS_8_KEYS = frozenset({
    "irq_latch", "irq_status", "irq_mask", "nmi_mask",
    "cas_in_level", "cas_in_bit500", "cas_in_bit1500", "cas_out",
    "printer_status", "drvsel", "opreg", "crtc_select", "bank",
    "keyboard_code", "crtc_address", "interrupt_vector",
})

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

# Shared Model III/4 latches first, then the Model II port/bank/video latches.
# Validation derives the required subset from the target bus, so each machine
# only accepts the fields it actually owns.
BUS_SCALARS = (
    "irq_latch", "irq_status", "irq_mask", "nmi_mask", "nmi_pending",
    "motor_timeout", "front_panel_reset", "diswait", "enextio",
    "enaltset", "modsel", "cas_motor", "cas_select", "cas_in_level",
    "cas_in_bit500", "cas_in_bit1500", "cas_out", "printer_status",
    "rtc_pending", "drvsel", "_fdc_acc", "t",
    "opreg", "crtc_select", "sounder", "fast",
    "rom_enabled", "vram_enabled", "video_on", "rtc_enabled",
    "columns_80", "bank", "keyboard_irq", "keyboard_code", "fdc_irq",
    "dma_irq", "interrupt_vector", "crtc_address",
)

FDC_SKIP = {"bus", "drives", "_pending", "_done"}
PERIPHERAL_DENY = {"bus", "drives", "_pending", "_done"}
REQUIRED_KEYS = frozenset({
    "version", "kind", "cpu", "clock", "rom_sha256", "ram", "vram", "bus",
    "keyboard", "cassette", "printer_output", "fdc", "fdc_drives",
    "fdc_media_sha256", "dma", "pio_a", "ctc",
})
OPTIONAL_KEYS = frozenset({
    "memory", "vram_pages", "bank_ram", "crtc_regs", "bus_ports",
    "ei_uart", "ei_clock",
})
_TAG = "__trs80__"
_SKIP = object()
_HEX = frozenset("0123456789abcdef")


# ---------------------------------------------------------------------------
# Strict JSON document codec
# ---------------------------------------------------------------------------
def _no_duplicate_keys(pairs):
    """Reject duplicate JSON object members instead of silently collapsing."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate key in save-state JSON: {key}")
        result[key] = value
    return result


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
            if key in result:
                raise ValueError("duplicate mapped key in save state")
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
    """Decode a document's magic, JSON and type tags without executing it.

    Machine-schema validation happens in :func:`restore`, after decoding and
    before any target state is changed.
    """
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("save state must be bytes")
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("save state file is too large")
    if not bytes(data).startswith(MAGIC):
        raise ValueError("not a TRS-80 save-state document")
    try:
        document = json.loads(bytes(data)[len(MAGIC):].decode("utf-8"),
                              object_pairs_hook=_no_duplicate_keys)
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


def _plain(obj, skip: frozenset[str] = frozenset()) -> dict:
    """Copy only plain-data attributes (never callbacks or live objects)."""
    state = {}
    for key, value in vars(obj).items():
        if key in skip:
            continue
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


def _validate_scalar(value, reference, label: str,
                     nonnegative: bool = False) -> None:
    """Require the same scalar kind as a live field, with safe bounds.

    Peripheral internals legitimately use ``-1`` (for example an FDC with no
    selected drive), so signed integers are allowed by default.  Architectural
    registers/ports are validated with ``nonnegative=True`` by ``restore()``.
    """
    if value is None and reference is None:
        return
    expected = type(value) if reference is None else type(reference)
    if expected is bool:
        if type(value) is not bool:
            raise ValueError(f"save-state {label} must be boolean")
        return
    if expected is float:
        if type(value) is not float or not math.isfinite(value) \
                or abs(value) > MAX_SCALAR_FLOAT:
            raise ValueError(f"save-state {label} is not a finite float")
        return
    if expected is str:
        if type(value) is not str:
            raise ValueError(f"save-state {label} must be a string")
        return
    if expected in (bytes, bytearray):
        if type(value) is not expected:
            raise ValueError(f"save-state {label} must be {expected.__name__}")
        return
    lower = 0 if nonnegative else -MAX_SCALAR_INT
    if expected is not int or type(value) is not int \
            or not lower <= value <= MAX_SCALAR_INT:
        raise ValueError(f"save-state {label} is not a bounded int")


def _validate_int_range(value, label: str, low: int, high: int) -> None:
    """Enforce an architectural width after the generic scalar shape check."""
    if type(value) is not int or not low <= value <= high:
        raise ValueError(f"save-state {label} is outside {low}..{high}")


def _validate_untyped(value, label: str, depth: int = 0) -> None:
    """Validate a plain value when an empty container gives no type hint."""
    if depth > MAX_NESTING:
        raise ValueError("save-state nesting is too deep")
    if isinstance(value, (list, tuple, set)):
        if len(value) > MAX_ITEMS:
            raise ValueError(f"save-state {label} container is too large")
        for index, item in enumerate(value):
            _validate_untyped(item, f"{label}[{index}]", depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > MAX_ITEMS:
            raise ValueError(f"save-state {label} mapping is too large")
        for key, item in value.items():
            _validate_untyped(key, f"{label} key", depth + 1)
            _validate_untyped(item, f"{label}[{key}]", depth + 1)
        return
    _validate_scalar(value, value, label)
    if isinstance(value, str) and len(value) > MAX_STRING_CHARS:
        raise ValueError(f"save-state {label} string is too long")
    if isinstance(value, (bytes, bytearray)) and len(value) > MAX_FILE_BYTES:
        raise ValueError(f"save-state {label} byte value is too large")


def _validate_like(value, reference, label: str, depth: int = 0) -> None:
    """Validate ``value`` against the plain-data shape of ``reference``."""
    if depth > MAX_NESTING:
        raise ValueError("save-state nesting is too deep")
    if reference is None:
        # A currently-empty optional field may legitimately become a plain
        # value in a snapshot (e.g. an FDC write buffer).  Still enforce the
        # safe plain-data subset.
        if value is not None:
            _validate_untyped(value, label, depth + 1)
        return
    if isinstance(reference, (bool, int, float)):
        _validate_scalar(value, reference, label)
        return
    if type(value) is not type(reference):
        raise ValueError(f"save-state {label} has the wrong type")
    if isinstance(value, str):
        if len(value) > MAX_STRING_CHARS:
            raise ValueError(f"save-state {label} string is too long")
        return
    if isinstance(value, (bytes, bytearray)):
        if len(value) > MAX_FILE_BYTES:
            raise ValueError(f"save-state {label} byte value is too large")
        return
    if isinstance(value, (list, tuple, set)):
        if len(value) > MAX_ITEMS:
            raise ValueError(f"save-state {label} container is too large")
        ordered = isinstance(reference, (list, tuple)) and \
            isinstance(value, (list, tuple))
        for index, item in enumerate(value):
            if ordered and index < len(reference):
                _validate_like(item, reference[index],
                               f"{label}[{index}]", depth + 1)
            else:
                # Sets and grown/shrunk dynamic lists have no exact peer; the
                # safe plain-data subset still applies.
                _validate_untyped(item, f"{label}[{index}]", depth + 1)
        return
    if isinstance(value, dict):
        if len(value) > MAX_ITEMS:
            raise ValueError(f"save-state {label} mapping is too large")
        for key, item in value.items():
            _validate_untyped(key, f"{label} key", depth + 1)
            if key in reference:
                _validate_like(item, reference[key],
                               f"{label}[{key}]", depth + 1)
            else:
                _validate_untyped(item, f"{label}[{key}]", depth + 1)
        return
    raise ValueError(f"save-state {label} contains an unsupported value")


def _target_keys(target, skip: frozenset[str] = frozenset()) -> set[str]:
    return {key for key in vars(target)
            if key not in PERIPHERAL_DENY and key not in skip
            and not (key.startswith("__") and key.endswith("__"))}


def _validate_block(saved, target, label: str,
                    skip: frozenset[str] = frozenset()) -> dict:
    block = _require_dict(saved, label)
    # Skipped fields may still be serialized with special encoding (for
    # example the EI clock's host timestamp).  Ignore them here so the caller
    # can decode them separately and still get an exact architectural match.
    filtered = {key: value for key, value in block.items() if key not in skip}
    _require_keys(filtered, _target_keys(target, skip), label)
    for key, value in filtered.items():
        _validate_like(value, getattr(target, key), f"{label}.{key}")
    return filtered


def _require_bytes(value, label: str) -> bytes:
    if not isinstance(value, (bytes, bytearray)):
        raise ValueError(f"save-state {label} is not bytes")
    return bytes(value)


def _require_hex_digest(value, label: str) -> str:
    if not isinstance(value, str) or len(value) != 64 \
            or any(char not in _HEX for char in value.lower()):
        raise ValueError(f"save-state {label} is not a SHA-256 digest")
    return value


def _expected_optional_keys(bus) -> set[str]:
    """Optional blocks whose presence is determined by the target hardware."""
    expected = set()
    if hasattr(bus, "memory"):
        expected.add("memory")
    if hasattr(bus, "vram_pages"):
        expected.add("vram_pages")
    if getattr(bus, "bank_ram", None) is not None:
        expected.add("bank_ram")
    if hasattr(bus, "crtc_regs"):
        expected.add("crtc_regs")
    if hasattr(bus, "ports"):
        expected.add("bus_ports")
    if getattr(bus, "uart", None) is not None:
        expected.add("ei_uart")
    if getattr(bus, "clock", None) is not None:
        expected.add("ei_clock")
    return expected


def _validate_datetime(value, label: str) -> datetime:
    """Parse a host timestamp without accepting arbitrary objects."""
    if not isinstance(value, str) or len(value) > 64:
        raise ValueError(f"save-state {label} timestamp is invalid")
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"save-state {label} timestamp is invalid") from exc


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
        # Model II has no cassette port; the key is always present but its
        # value is None, so all machines share one schema.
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
        "dma": None if getattr(bus, "dma", None) is None else {
            key: value for key, value in _plain(bus.dma).items()
            if key != "bus"
        },
        "pio_a": None if getattr(bus, "pio_a", None) is None else {
            key: value for key, value in _plain(bus.pio_a).items()
            if key != "bus"
        },
        "ctc": None if getattr(bus, "ctc", None) is None
        else bus.ctc.snapshot(),
    }
    # Machine-specific additions are optional so the shared schema stays
    # readable by every model.
    if hasattr(bus, "memory"):
        snapshot["memory"] = bytes(bus.memory)
    if hasattr(bus, "vram_pages"):
        snapshot["vram_pages"] = [bytes(page) for page in bus.vram_pages]
    if getattr(bus, "bank_ram", None) is not None:
        snapshot["bank_ram"] = bytes(bus.bank_ram)
    if hasattr(bus, "crtc_regs"):
        snapshot["crtc_regs"] = dict(bus.crtc_regs)
    if hasattr(bus, "ports"):
        snapshot["bus_ports"] = dict(bus.ports)
    if getattr(bus, "uart", None) is not None:
        snapshot["ei_uart"] = _plain(bus.uart)
    if getattr(bus, "clock", None) is not None:
        # ``_now`` drives future BCD re-encoding, so it must travel with the
        # registers or the next timer tick would resurrect the old clock.
        clock_state = _plain(bus.clock)
        clock_state["_now"] = bus.clock._now.isoformat()
        snapshot["ei_clock"] = clock_state
    return snapshot


def restore(machine, snapshot: dict) -> None:
    """Restore a strictly validated snapshot without partial mutation.

    Every field is decoded, type-checked and cross-checked against the live
    machine before the first attribute is written.  A malformed or stale
    document therefore raises ``ValueError`` with the machine unchanged.
    """
    snapshot = _require_dict(snapshot, "root")
    _reject_unknown_keys(snapshot, REQUIRED_KEYS | OPTIONAL_KEYS, "root")
    missing = REQUIRED_KEYS - set(snapshot)
    if missing:
        raise ValueError(f"save state is missing fields: {sorted(missing)}")
    if type(snapshot["version"]) is not int \
            or snapshot["version"] != STATE_VERSION:
        raise ValueError(f"unsupported save-state version: {snapshot['version']}")
    if snapshot["kind"] != type(machine).__name__:
        raise ValueError("save state belongs to a different machine")
    bus = machine.bus
    digest = hashlib.sha256(bytes(bus.rom)).hexdigest()
    if digest != _require_hex_digest(snapshot["rom_sha256"], "ROM digest"):
        raise ValueError("save state was captured with a different ROM")
    expected_optionals = _expected_optional_keys(bus)
    present_optionals = set(OPTIONAL_KEYS) & set(snapshot)
    if present_optionals != expected_optionals:
        raise ValueError(
            "save-state optional hardware blocks do not match "
            f"(missing={sorted(expected_optionals - present_optionals)}, "
            f"unexpected={sorted(present_optionals - expected_optionals)})")

    # ---- validate everything before touching the machine -----------------
    cpu = _require_dict(snapshot["cpu"], "CPU")
    _require_keys(cpu, CPU_KEYS, "CPU")
    for key, value in cpu.items():
        _validate_scalar(value, getattr(machine.cpu, key), f"CPU.{key}",
                         nonnegative=True)
        label = f"CPU.{key}"
        if key in CPU_16_KEYS:
            _validate_int_range(value, label, 0, 0xFFFF)
        elif key in CPU_8_KEYS:
            _validate_int_range(value, label, 0, 0xFF)
        elif key == "im":
            _validate_int_range(value, label, 0, CPU_IM_MAX)
        elif key == "_last_ts_extra":
            _validate_int_range(value, label, 0, CPU_EXTRA_MAX)

    clock = _require_dict(snapshot["clock"], "clock")
    clock_keys = [key for key in CLOCK_KEYS if hasattr(machine, key)]
    _require_keys(clock, clock_keys, "clock")
    for key, value in clock.items():
        _validate_scalar(value, getattr(machine, key), f"clock.{key}",
                         nonnegative=True)

    bus_state = _require_dict(snapshot["bus"], "bus")
    bus_keys = [key for key in BUS_SCALARS if hasattr(bus, key)]
    _require_keys(bus_state, bus_keys, "bus")
    for key, value in bus_state.items():
        label = f"bus.{key}"
        _validate_scalar(value, getattr(bus, key), label, nonnegative=True)
        if key in BUS_8_KEYS:
            _validate_int_range(value, label, 0, 0xFF)

    bus_ports = None
    if "bus_ports" in snapshot:
        target_ports = getattr(bus, "ports", None)
        if not isinstance(target_ports, dict):
            raise ValueError("save state port-map configuration does not match")
        bus_ports = _require_dict(snapshot["bus_ports"], "port map")
        if len(bus_ports) > MAX_ITEMS:
            raise ValueError("save-state port map is too large")
        # Ports are written lazily by firmware, so the snapshot's key set need
        # not match a freshly constructed bus.  Validate the shape instead.
        ref_key = next(iter(target_ports), 0)
        ref_value = next(iter(target_ports.values()), 0)
        for key, value in bus_ports.items():
            _validate_scalar(key, ref_key, "port map key",
                             nonnegative=True)
            _validate_int_range(key, "port map key", 0, PORT_KEY_MAX)
            _validate_scalar(value, ref_value, f"port map[{key}]",
                             nonnegative=True)
            _validate_int_range(value, f"port map[{key}]", 0, 0xFF)

    ram = _require_bytes(snapshot["ram"], "RAM")
    vram = _require_bytes(snapshot["vram"], "VRAM")
    if len(ram) != len(bus.ram):
        raise ValueError("save state RAM size does not match")
    if len(vram) != len(bus.vram):
        raise ValueError("save state VRAM size does not match")
    memory = None
    if "memory" in snapshot:
        memory = _require_bytes(snapshot["memory"], "memory")
        if not hasattr(bus, "memory") or len(memory) != len(bus.memory):
            raise ValueError("save state memory size does not match")
    elif len(ram) != len(bus.ram):
        raise ValueError("save state RAM size does not match")

    pages = None
    if "vram_pages" in snapshot:
        pages = snapshot["vram_pages"]
        if not isinstance(pages, list) or not hasattr(bus, "vram_pages") \
                or len(pages) != len(bus.vram_pages):
            raise ValueError("save state VRAM layout does not match")
        for index, page in enumerate(pages):
            page_bytes = _require_bytes(page, f"VRAM page {index}")
            if len(page_bytes) != len(bus.vram_pages[index]):
                raise ValueError(f"save state VRAM page {index} size does not match")
    elif len(vram) != len(bus.vram):
        raise ValueError("save state VRAM size does not match")

    bank = None
    if "bank_ram" in snapshot:
        bank = _require_bytes(snapshot["bank_ram"], "bank RAM")
        if getattr(bus, "bank_ram", None) is None or len(bank) != len(bus.bank_ram):
            raise ValueError("save state bank layout does not match")

    crtc_regs = None
    if "crtc_regs" in snapshot:
        crtc_regs = _require_dict(snapshot["crtc_regs"], "CRTC registers")
        if not hasattr(bus, "crtc_regs"):
            raise ValueError("save state CRTC layout does not match")
        if len(crtc_regs) > MAX_ITEMS:
            raise ValueError("save-state CRTC register map is too large")
        ref_key = next(iter(bus.crtc_regs), 0)
        ref_value = next(iter(bus.crtc_regs.values()), 0)
        for key, value in crtc_regs.items():
            _validate_scalar(key, ref_key, "CRTC register index",
                             nonnegative=True)
            _validate_int_range(key, "CRTC register index", 0, 0xFF)
            _validate_scalar(value, ref_value, f"CRTC register {key}",
                             nonnegative=True)
            _validate_int_range(value, f"CRTC register {key}", 0, 0xFF)

    keyboard = _validate_block(snapshot["keyboard"], machine.keyboard,
                               "keyboard")

    cassette = snapshot["cassette"]
    target_cassette = getattr(bus, "cassette", None)
    if (cassette is None) != (target_cassette is None):
        raise ValueError("save state cassette configuration does not match")
    if cassette is not None:
        cassette = _validate_block(cassette, target_cassette, "cassette")

    output = snapshot["printer_output"]
    if not isinstance(output, list) or any(
            type(byte) is not int or not 0 <= byte <= 0xFF for byte in output):
        raise ValueError("save-state printer output is not a list of bytes")
    if not hasattr(bus, "printer_output") and output:
        raise ValueError("save state printer output does not match the machine")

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
        if any(path is not None and type(path) is not str for path in paths):
            raise ValueError("save-state media path is not a string")
        mounted_paths = [getattr(drive, "path", None) for drive in fdc.drives]
        required_digests = [
            None if item is None else _require_hex_digest(item, "media digest")
            for item in digests
        ]
        if mounted_paths != paths or \
                [_media_digest(drive) for drive in fdc.drives] != required_digests:
            raise ValueError("mount the same disk media before restoring")
        saved_fdc = _validate_block(saved_fdc, fdc, "FDC")

    peripheral_blocks = []
    for label, attr, key in (("DMA", "dma", "dma"),
                             ("FDC PIO", "pio_a", "pio_a")):
        saved_block = snapshot[key]
        target = getattr(bus, attr, None)
        if saved_block is None:
            if target is not None:
                raise ValueError(
                    f"save state {label} configuration does not match")
            continue
        if target is None:
            raise ValueError(f"save state {label} configuration does not match")
        peripheral_blocks.append(
            (label, target, _validate_block(saved_block, target, label)))

    ei_uart = ei_clock = ei_clock_now = None
    if "ei_uart" in snapshot:
        if getattr(bus, "uart", None) is None:
            raise ValueError("save state UART configuration does not match")
        ei_uart = _validate_block(snapshot["ei_uart"], bus.uart, "EI UART")
    if "ei_clock" in snapshot:
        if getattr(bus, "clock", None) is None:
            raise ValueError("save state clock configuration does not match")
        saved_clock = _require_dict(snapshot["ei_clock"], "EI clock")
        if "_now" not in saved_clock:
            raise ValueError("save-state EI clock timestamp is missing")
        ei_clock = _validate_block(saved_clock, bus.clock, "EI clock",
                                   skip=frozenset({"_now"}))
        ei_clock_now = _validate_datetime(saved_clock["_now"], "EI clock")

    saved_ctc = snapshot["ctc"]
    ctc = getattr(bus, "ctc", None)
    if (ctc is None) != (saved_ctc is None):
        raise ValueError("save state CTC configuration does not match")
    if ctc is not None:
        validator = getattr(ctc, "validate_snapshot", None)
        if validator is None:
            raise ValueError("save state CTC cannot be validated")
        validator(saved_ctc)

    # ---- commit the validated plan ---------------------------------------
    for key, value in cpu.items():
        setattr(machine.cpu, key, value)
    for key, value in clock.items():
        setattr(machine, key, copy.deepcopy(value))
    if memory is not None:
        bus.memory[:] = memory
    else:
        bus.ram[:] = ram
    for key, value in bus_state.items():
        setattr(bus, key, copy.deepcopy(value))
    if bus_ports is not None:
        bus.ports.clear()
        bus.ports.update(copy.deepcopy(bus_ports))
    if pages is not None:
        for page, saved in zip(bus.vram_pages, pages):
            page[:] = saved
        bus.vram = bus.vram_pages[bus.video_page]
    else:
        bus.vram[:] = vram
    if bank is not None:
        bus.bank_ram[:] = bank
    if crtc_regs is not None:
        bus.crtc_regs.clear()
        bus.crtc_regs.update(copy.deepcopy(crtc_regs))
    # FAST/OPREG and the Model II bank/video latches are restored as plain
    # values above; recompute derived raster/decode state so a FAST snapshot
    # keeps 256-T lines and a banked snapshot keeps the selected VRAM page. [C]
    if hasattr(bus, "_sync_video_timing"):
        bus._sync_video_timing()
    if hasattr(bus, "_sync_video_page"):
        bus._sync_video_page()

    for key, value in keyboard.items():
        setattr(machine.keyboard, key, copy.deepcopy(value))
    if cassette is not None:
        for key, value in cassette.items():
            setattr(bus.cassette, key, copy.deepcopy(value))
    if hasattr(bus, "printer_output"):
        bus.printer_output[:] = list(output)

    if fdc is not None:
        for key, value in saved_fdc.items():
            setattr(fdc, key, copy.deepcopy(value))
    for label, target, block in peripheral_blocks:
        for key, value in block.items():
            setattr(target, key, copy.deepcopy(value))
    if ei_uart is not None:
        for key, value in ei_uart.items():
            setattr(bus.uart, key, copy.deepcopy(value))
    if ei_clock is not None:
        if ei_clock_now is not None:
            bus.clock._now = ei_clock_now
        for key, value in ei_clock.items():
            setattr(bus.clock, key, copy.deepcopy(value))
    if ctc is not None:
        ctc.restore(copy.deepcopy(saved_ctc))


def save_file(machine, path: str | os.PathLike[str]) -> dict:
    """Capture state, atomically write a strict document, return the snapshot.

    Encoding happens before any file is opened, and the destination is only
    replaced after the temporary file is complete.  A write failure therefore
    leaves the previous snapshot intact instead of truncating it.
    """
    snapshot = capture(machine)
    raw = encode_document(snapshot)
    # Resolve symlinks so replacing the destination updates the file a link
    # points at, matching the previous ``open(path, 'wb')`` behaviour.
    target = os.path.realpath(os.fspath(path))
    directory = os.path.dirname(target) or "."
    try:
        existing_mode = stat.S_IMODE(os.stat(target).st_mode)
    except FileNotFoundError:
        existing_mode = None
    fd, temporary = tempfile.mkstemp(prefix=".trs80state-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
            fh.flush()
            os.fsync(fh.fileno())
        if existing_mode is not None:
            os.chmod(temporary, existing_mode)
        os.replace(temporary, target)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise
    return snapshot


def load_file(machine, path: str | os.PathLike[str]) -> None:
    """Load a snapshot written by :func:`save_file`."""
    try:
        if os.stat(path).st_size > MAX_FILE_BYTES:
            raise ValueError("save state file is too large")
        with open(path, "rb") as fh:
            # A FIFO/device can report size 0 while streaming unlimited data;
            # read one byte past the cap so decode never buffers more than the
            # documented maximum.
            data = fh.read(MAX_FILE_BYTES + 1)
    except OSError as exc:
        raise ValueError(f"cannot read save state: {exc}") from exc
    if len(data) > MAX_FILE_BYTES:
        raise ValueError("save state file is too large")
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
