#!/usr/bin/env python3
"""Focused regressions for ZEX checkpoint resume evidence and schema checks."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from state import decode_document, encode_document            # noqa: E402
from tools import zex_runner as runner                       # noqa: E402
from z80 import Z80                                          # noqa: E402


def _binary(messages):
    """Tiny CP/M image: BDOS print each '$'-terminated string, then warm boot."""
    code_size = 8 * len(messages) + 3
    addresses = []
    pos = 0x0100 + code_size
    for text in messages:
        addresses.append(pos)
        pos += len(text) + 1
    code = bytearray()
    for text, addr in zip(messages, addresses):
        code.extend((0x0E, 0x09,                       # LD C,9
                     0x11, addr & 0xFF, addr >> 8,    # LD DE,msg
                     0xCD, 0x05, 0x00))                # CALL 0005 (BDOS)
    code.extend((0xC3, 0x00, 0x00))                    # JP 0000 (warm boot)
    return bytes(code) + b"".join(text.encode() + b"$" for text in messages)


def test_checkpoint_version_bumped():
    assert runner.CHECKPOINT_VERSION >= 2


def test_prior_error_survives_resume(tmp_path, capsys):
    binary = tmp_path / "zex.com"
    binary.write_bytes(_binary(["ERROR prior chunk failed", "Z80 SUCCEEDED"]))
    checkpoint = tmp_path / "zex.checkpoint"

    # Stop just after the ERROR string was printed by BDOS, before the
    # success string or the warm boot.
    assert runner.run(str(binary), max_steps=4, save=str(checkpoint)) == 1
    document = decode_document(checkpoint.read_bytes())
    assert document["version"] == runner.CHECKPOINT_VERSION
    assert any("ERROR" in line for line in document["failures"]), document

    # The resumed chunk prints Z80 SUCCEEDED, but the earlier ERROR must
    # still make the whole run fail.
    assert runner.run(str(binary), load=str(checkpoint)) == 1
    output = capsys.readouterr().out
    assert "Z80 SUCCEEDED" in output
    assert "resumed with 1 prior failure line(s)" in output
    assert "[ZEX FAIL]" in output
    assert "[ZEX PASS]" not in output


def test_failure_survives_multiple_checkpoints(tmp_path, capsys):
    binary = tmp_path / "zex.com"
    binary.write_bytes(_binary(["ERROR prior chunk failed", "Z80 SUCCEEDED"]))
    first, second = tmp_path / "first.cp", tmp_path / "second.cp"
    assert runner.run(str(binary), max_steps=4, save=str(first)) == 1
    assert runner.run(str(binary), max_steps=6,
                      load=str(first), save=str(second)) == 1
    assert any("ERROR" in line
               for line in decode_document(second.read_bytes())["failures"])
    assert runner.run(str(binary), load=str(second)) == 1
    output = capsys.readouterr().out
    assert "Z80 SUCCEEDED" in output and "[ZEX FAIL]" in output


def test_clean_checkpoint_still_passes(tmp_path, capsys):
    binary = tmp_path / "zex.com"
    binary.write_bytes(_binary(["Z80 SUCCEEDED"]))
    checkpoint = tmp_path / "zex.checkpoint"
    assert runner.run(str(binary), max_steps=3, save=str(checkpoint)) == 1
    assert decode_document(checkpoint.read_bytes())["failures"] == []
    assert runner.run(str(binary), load=str(checkpoint)) == 0
    assert "[ZEX PASS]" in capsys.readouterr().out


@pytest.mark.parametrize("field, value, message", [
    ("unexpected", 1, "fields"),
    ("cpu-a-float", 1.5, "CPU scalar"),
    ("cpu-a-string", "1", "CPU scalar"),
    ("cpu-halted-int", 1, "CPU scalar"),
    ("steps-bool", True, "step count"),
])
def test_tampered_checkpoint_is_rejected(tmp_path, field, value, message):
    cpu, bus = Z80(), runner.CpmBus()
    path = tmp_path / "zex.checkpoint"
    runner._save_checkpoint(str(path), cpu, bus, 10, ["ERROR prior failure"])
    document = decode_document(path.read_bytes())
    if field == "unexpected":
        document[field] = value
    elif field.startswith("cpu-"):
        key = "a" if field == "cpu-a-float" or field == "cpu-a-string" \
            else "halted"
        document["cpu"][key] = value
    else:
        document["steps"] = value
    path.write_bytes(encode_document(document))
    with pytest.raises(ValueError, match=message):
        runner._load_checkpoint(str(path), cpu, bus)


def test_missing_failure_evidence_field_is_rejected(tmp_path):
    cpu, bus = Z80(), runner.CpmBus()
    path = tmp_path / "zex.checkpoint"
    runner._save_checkpoint(str(path), cpu, bus, 10, ["ERROR prior failure"])
    document = decode_document(path.read_bytes())
    del document["failures"]
    path.write_bytes(encode_document(document))
    with pytest.raises(ValueError, match="fields"):
        runner._load_checkpoint(str(path), cpu, bus)
