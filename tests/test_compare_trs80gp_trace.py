#!/usr/bin/env python3
"""Focused regressions for trs80gp trace comparison guards."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools import compare_trs80gp_trace as compare             # noqa: E402


def _write_trace(tmp_path, name, seq):
    path = tmp_path / name
    path.write_text("".join(f"{t} @{pc:04X} NOP\n" for t, pc in seq))
    return str(path)


def _input_pair(anchor_ref_t, anchor_local_t, after=250):
    """Two aligned traces with one keyboard-handler anchor and 250 matches."""
    def build(anchor_t, pc_after_anchor):
        seq = [(anchor_t - 100_000 + i * 10, 0x0100) for i in range(100)]
        seq.extend((anchor_t + i * 10,
                    compare.KBD_HANDLER if i == 0 else pc_after_anchor)
                   for i in range(after))
        return seq
    return build(anchor_ref_t, 0x0100), build(anchor_local_t, 0x0100)


def _install_local(monkeypatch, boot, typed):
    monkeypatch.setattr(compare, "capture_local",
                        lambda typing: (boot, {}) if not typing else (typed, {}))


def test_valid_traces_still_match(tmp_path, monkeypatch, capsys):
    boot = [(i * 10, 0x0100) for i in range(300)]
    ref_input, ours_input = _input_pair(1_800_000, 1_500_000)
    boot_path = _write_trace(tmp_path, "boot.trace", boot)
    input_path = _write_trace(tmp_path, "input.trace", ref_input)
    _install_local(monkeypatch, boot, ours_input)

    assert compare.main([boot_path, input_path]) == 0
    out = capsys.readouterr().out
    assert "RESULT: MATCH" in out
    assert "keyboard-handler anchors: trs80gp=1 local=1" in out
    assert "250 instructions matched" in out


def test_empty_anchor_comparison_fails(tmp_path, monkeypatch, capsys):
    boot = [(i * 10, 0x0100) for i in range(300)]
    ref_input = [(1_800_000 + i * 10, 0x0100) for i in range(300)]
    ours_input = [(1_500_000 + i * 10, 0x0100) for i in range(300)]
    boot_path = _write_trace(tmp_path, "boot.trace", boot)
    input_path = _write_trace(tmp_path, "input.trace", ref_input)
    _install_local(monkeypatch, boot, ours_input)

    assert compare.main([boot_path, input_path]) != 0
    out = capsys.readouterr().out
    assert "no keyboard-handler anchors" in out
    assert "RESULT: DIVERGENCE" in out


def test_truncated_reference_fails(tmp_path, monkeypatch, capsys):
    ref_input, ours_input = _input_pair(1_800_000, 1_500_000)
    ours_boot = [(i * 10, 0x0100) for i in range(1000)]
    boot_path = _write_trace(tmp_path, "boot.trace", [(0, 0x0100)] * 20)
    input_path = _write_trace(tmp_path, "input.trace", ref_input)
    _install_local(monkeypatch, ours_boot, ours_input)

    assert compare.main([boot_path, input_path]) != 0
    out = capsys.readouterr().out
    assert "minimum 200" in out and "truncated" in out
    assert "RESULT: DIVERGENCE" in out


def test_reference_must_cover_local_fraction(tmp_path, monkeypatch, capsys):
    ref_input, ours_input = _input_pair(1_800_000, 1_500_000)
    ours_boot = [(i * 10, 0x0100) for i in range(1000)]
    boot_path = _write_trace(tmp_path, "boot.trace",
                             [(i * 10, 0x0100) for i in range(200)])
    input_path = _write_trace(tmp_path, "input.trace", ref_input)
    _install_local(monkeypatch, ours_boot, ours_input)

    assert compare.main([boot_path, input_path]) != 0
    assert "reference trace is truncated" in capsys.readouterr().out


def test_load_reference_warns_and_rejects_malformed(tmp_path, capsys):
    path = tmp_path / "trace"
    path.write_text("trs80gp bus trace\n" +
                    "".join(f"{i * 10} @0100 NOP\n" for i in range(20)))
    assert compare.load_reference(str(path)) == [
        (i * 10, 0x0100) for i in range(20)
    ]
    assert "ignored 1 non-trace line(s)" in capsys.readouterr().err

    path.write_text("junk\nmore junk\n0 @0100 NOP\n")
    with pytest.raises(ValueError, match="ignored lines"):
        compare.load_reference(str(path))


def test_empty_block_comparison_rejected():
    with pytest.raises(ValueError, match="empty block comparison"):
        compare.block_match([(0, 0x0100)], 0, [(0, 0x0100)], 0, limit=0)
    with pytest.raises(ValueError, match="empty block comparison"):
        compare.block_match([], 0, [(0, 0x0100)], 0)
