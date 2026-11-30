#!/usr/bin/env python3
"""ZEXDOC / ZEXALL runner for the Stage 0 Z80 core.

ZEXDOC and ZEXALL are the canonical Z80 conformance suites (by Frank Cringle,
derived from YY_corpus by Jan Louwerffs).  They are *CP/M command binaries*
that load at 0x0100 with SP set to the top of memory, print progress via
BDOS call 9 (DE -> '$'-terminated string, jump to 0x0005) and results term-
by-term, then finish with "Z80 SUCCEEDED" or "Z80 FAILED" followed by the
failing case.

Where to get them (GPL-2.0, published by Frank Cringle / YAZE-AG):
    https://github.com/agn453/ZEXALL
    (zexdoc.com, zexall.com -- plain CP/M binaries; mirrors are plentiful)

This harness fakes just enough CP/M for them to run:
  * the binary image is loaded at 0x0100 in a flat 64K RAM bus
  * PC = 0x0100, SP = 0x0000 (stack lives at the top of the 64K page)
  * a jump to 0x0005 (BDOS) prints the '$'-terminated string at DE (call 9)
    and performs a warm boot exit (call 0)
  * execution stops on HALT

Resume checkpoints use the same strict JSON/base64 document codec as save
states, so loading a checkpoint never executes pickle payloads.  Checkpoints
also carry the cumulative ZEX failure evidence (``ERROR`` / ``Z80 FAILED``
lines) seen so far; resuming re-injects it so a later success marker cannot
hide an earlier chunk's failure.  The runner exits 0 only when the captured
console output contains an explicit success marker, warm boots, and contains
no failure or CRC ``ERROR`` line.

IMPORTANT: a full pass in pure Python takes several minutes to an hour
(depending on machine); this is expected.  ZEXDOC checks only documented
behaviour; ZEXALL additionally tortures the undocumented DDCB/FDCB and
flag-copy corners that the Model III ROM and games rely on.

Usage:
    python3 tools/zex_runner.py path/to/zexdoc.com [max_instructions]
"""
from __future__ import annotations

import argparse
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from state import CPU_KEYS, decode_document, encode_document  # noqa: E402
from z80 import Z80, Bus  # noqa: E402

CHECKPOINT_VERSION = 2
CHECKPOINT_KIND = "zex-checkpoint"
CHECKPOINT_FIELDS = frozenset({
    "kind", "version", "cpu", "ram", "steps", "failures",
})
FAILURE_MARKERS = ("Z80 FAILED", "ERROR")
MAX_FAILURE_LINES = 1024
MAX_FAILURE_CHARS = 4096
# CPU scalars that are genuinely booleans in z80.core; every other CPU_KEYS
# field must be a plain integer.
_CPU_BOOL_KEYS = frozenset({
    "iff1", "iff2", "halted", "int_line", "nmi_line",
    "_ei_pending", "_ei_waited", "_disp_used", "_and_h",
})


class CpmBus(Bus):
    """Flat 64K RAM with a 0x0005 hook for the two BDOS calls ZEX uses."""

    def __init__(self, out=None):
        super().__init__()
        self.ram = bytearray(0x10000)
        self.out = out if out is not None else sys.stdout

    def read(self, addr):
        return self.ram[addr & 0xFFFF]

    def write(self, addr, value):
        self.ram[addr & 0xFFFF] = value & 0xFF

    def port_in(self, port):
        return 0xFF                    # ZEX never reads ports

    def port_out(self, port, value):
        pass


class _Tee:
    def __init__(self, *streams):
        self.streams = streams

    def write(self, text):
        for stream in self.streams:
            stream.write(text)
        return len(text)

    def flush(self):
        for stream in self.streams:
            flush = getattr(stream, "flush", None)
            if flush is not None:
                flush()


def _is_failure_line(line):
    """True for console lines that are explicit ZEX failure evidence."""
    return isinstance(line, str) and any(
        marker in line.upper() for marker in FAILURE_MARKERS
    )


def _failure_lines(text):
    """Extract cumulative failure evidence from console output."""
    return [line for line in text.splitlines() if _is_failure_line(line)]


def _check_failure_evidence(failures):
    """Validate the persisted failure evidence strictly."""
    if not isinstance(failures, list) or len(failures) > MAX_FAILURE_LINES:
        raise ValueError("ZEX checkpoint failure evidence is invalid")
    for line in failures:
        if not _is_failure_line(line) or len(line) > MAX_FAILURE_CHARS:
            raise ValueError("ZEX checkpoint failure evidence is invalid")
    return failures


def _load_checkpoint(path, cpu, bus, failures_out=None):
    """Restore a strictly decoded, schema-checked ZEX checkpoint.

    ``failures_out``, when supplied, receives the checkpoint's cumulative
    failure evidence so the caller can re-inject it into its console log.
    """
    with open(path, "rb") as fh:
        state = decode_document(fh.read())
    if not isinstance(state, dict) or set(state) != CHECKPOINT_FIELDS:
        raise ValueError("ZEX checkpoint fields do not match")
    if type(state["kind"]) is not str or state["kind"] != CHECKPOINT_KIND:
        raise ValueError("not a ZEX runner checkpoint")
    if type(state["version"]) is not int \
            or state["version"] != CHECKPOINT_VERSION:
        raise ValueError("unsupported ZEX checkpoint version")
    saved_cpu = state["cpu"]
    if not isinstance(saved_cpu, dict) or set(saved_cpu) != set(CPU_KEYS):
        raise ValueError("ZEX checkpoint CPU fields do not match")
    for key in CPU_KEYS:
        value = saved_cpu[key]
        expected = bool if key in _CPU_BOOL_KEYS else int
        if type(value) is not expected:
            raise ValueError(f"ZEX checkpoint CPU scalar {key} has the wrong type")
    ram = state["ram"]
    if not isinstance(ram, bytes) or len(ram) != len(bus.ram):
        raise ValueError("ZEX checkpoint RAM size does not match")
    steps = state["steps"]
    if type(steps) is not int or steps < 0:
        raise ValueError("ZEX checkpoint step count is invalid")
    failures = _check_failure_evidence(state["failures"])
    for key in CPU_KEYS:
        setattr(cpu, key, saved_cpu[key])
    bus.ram[:] = ram
    if failures_out is not None:
        failures_out.extend(failures)
    return steps


def _save_checkpoint(path, cpu, bus, steps, failures=()):
    """Write a checkpoint, carrying forward all failure lines seen so far."""
    if isinstance(failures, str):
        failures = [failures]
    evidence = list(dict.fromkeys(
        line for line in failures if _is_failure_line(line)
    ))
    _check_failure_evidence(evidence)
    state = {
        "kind": CHECKPOINT_KIND,
        "version": CHECKPOINT_VERSION,
        "cpu": {key: getattr(cpu, key) for key in CPU_KEYS},
        "ram": bytes(bus.ram),
        "steps": steps,
        "failures": evidence,
    }
    with open(path, "wb") as fh:
        fh.write(encode_document(state))


def _passes(text: str, prior_failures=()) -> bool:
    """Only an explicit, error-free ZEX completion is a pass."""
    upper = text.upper()
    succeeded = "Z80 SUCCEEDED" in upper or "TESTS COMPLETE" in upper
    failed = ("Z80 FAILED" in upper or "ERROR" in upper
              or any(_is_failure_line(line) for line in prior_failures))
    return succeeded and not failed


def run(path, max_steps=None, load=None, save=None):
    # Load the image at the standard CP/M TPA base and set up the machine.
    log = io.StringIO()
    bus = CpmBus(_Tee(sys.stdout, log))
    with open(path, "rb") as fh:
        image = fh.read()
    bus.ram[0x0100:0x0100 + len(image)] = image

    cpu = Z80(bus)
    cpu.pc = 0x0100
    cpu.sp = 0x0000          # first PUSH wraps to 0xFFFE/0xFFFF

    steps = 0
    prior_failures = []
    if load:
        # Resume from a checkpoint written by an earlier chunk.  A full
        # ZEX pass takes tens of minutes in pure Python, far beyond a
        # single shell timeout; chunked resume makes it practical. [S]
        steps = _load_checkpoint(load, cpu, bus, failures_out=prior_failures)
        if prior_failures:
            # Re-inject prior evidence: a later success marker must never
            # erase an ERROR / Z80 FAILED printed before the checkpoint.
            log.write("\n".join(prior_failures) + "\n")
            print("[resumed with %d prior failure line(s)]"
                  % len(prior_failures))
    while True:
        # BDOS hook: CP/M programs CALL 0x0005; we spot the PC *arriving*
        # there right after the CALL is executed and emulate the service.
        # CP/M warm boot: a jump to 0x0000 means the program is done
        # (the disc-system jump vector lives there in a real machine).
        if cpu.pc == 0x0000:
            print("\n[warm boot exit after %d instructions]" % steps)
            ok = _passes(log.getvalue(), prior_failures)
            print("[ZEX %s]" % ("PASS" if ok else "FAIL"))
            return 0 if ok else 1
        if cpu.pc == 0x0005:
            dma = cpu.get_de()          # BDOS function number is in C
            if cpu.c == 2:              # console output (single char in E)
                bus.out.write(chr(dma & 0xFF))
            elif cpu.c == 9:            # print '$'-terminated string at DE
                s = []
                a = dma
                while True:
                    ch = bus.read(a)
                    if ch == 0x24:      # '$'
                        break
                    s.append(chr(ch))
                    a = (a + 1) & 0xFFFF
                bus.out.write("".join(s))
            # Service complete: return to the caller, exactly as the real
            # BDOS would (the CALL to 0x0005 pushed its return address).
            # Read the stack via the bus rather than the core's private
            # pop helper: a harness should only use the public CPU surface.
            cpu.pc = bus.read(cpu.sp) | (bus.read((cpu.sp + 1) & 0xFFFF) << 8)
            cpu.sp = (cpu.sp + 2) & 0xFFFF
        if cpu.halted:
            print("\n[HALT after %d instructions]" % steps)
            ok = _passes(log.getvalue(), prior_failures)
            print("[ZEX %s]" % ("PASS" if ok else "FAIL"))
            return 0 if ok else 1
        cpu.step()
        steps += 1
        if max_steps and steps >= max_steps:
            print("\n[step limit %d reached]" % max_steps)
            if save:
                evidence = list(dict.fromkeys(
                    prior_failures + _failure_lines(log.getvalue())))
                _save_checkpoint(save, cpu, bus, steps, evidence)
                print("[checkpoint saved to %s]" % save)
                if evidence:
                    print("[checkpoint carries %d failure line(s)]"
                          % len(evidence))
            print("[ZEX INCOMPLETE]")
            return 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("max_steps", nargs="?", type=int, default=None)
    parser.add_argument("--save", default=None,
                        help="write a JSON/base64 resume checkpoint at the step limit")
    parser.add_argument("--load", default=None,
                        help="resume from a JSON/base64 checkpoint file")
    args = parser.parse_args(argv)
    try:
        return run(args.binary, args.max_steps, load=args.load, save=args.save)
    except (OSError, ValueError) as exc:
        print(f"zex_runner: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
