"""Minimal Z80 CTC wiring for the Model II CPU board.

Only channel 3's keyboard path is needed for boot: the intelligent keyboard
clocks a byte into the video board and drives the CTC's channel 3 trigger
[C per MAME's ``trs80m2.cpp``].  Firmware loads the interrupt vector base with
an even write to channel 0, gives channel 3 a control word and time constant,
then handles one vectored interrupt per key.  The CTC has highest daisy-chain
priority, ahead of the DMA and the FDC board's PIO [C].
"""
from __future__ import annotations


class CTCChannel:
    """One channel's interrupt programming and pending state."""

    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.interrupt_enable = False
        self.time_constant = 0
        self.armed = False
        self.pending = False


class Z80CTC:
    """CTC interrupt-vector and keyboard-trigger model."""

    def __init__(self) -> None:
        self.channels = [CTCChannel() for _ in range(4)]
        self.vector_base = 0
        self.time_constant_next = [False] * 4

    @property
    def interrupt_pending(self) -> bool:
        """Channel 3 is the only implemented interrupt source."""
        return bool(self.channels[3].pending)

    def vector(self, channel: int) -> int:
        """Channel vector is the base plus two bytes per channel [C]."""
        return (self.vector_base + channel * 2) & 0xFF

    def write(self, channel: int, value: int) -> None:
        """Decode a CTC port write (ports ``0xF0`` through ``0xF3``)."""
        value &= 0xFF
        if self.time_constant_next[channel]:
            self.time_constant_next[channel] = False
            self.channels[channel].time_constant = value
            self.channels[channel].armed = True
            return

        if channel == 0 and not value & 0x01:
            # An even write to channel 0 loads the 8-bit vector base; bits 0-2
            # are ignored because channel vectors are two bytes apart [C].
            self.vector_base = value & 0xF8
            return

        if value & 0x80:
            ctc = self.channels[channel]
            ctc.interrupt_enable = bool(value & 0x01)
            ctc.pending = False
            if value & 0x02:
                self.time_constant_next[channel] = True
            # Without bit 1 the previous time constant stays loaded, as on a
            # real CTC; leave ``armed`` untouched.
            return

        # A time constant outside the control-word sequence also arms the
        # channel; firmware normally sends the control word first.
        self.channels[channel].time_constant = value
        self.channels[channel].armed = True

    def keyboard_trigger(self) -> None:
        """Latch the channel 3 trigger driven by the keyboard IRQ line."""
        ctc = self.channels[3]
        if ctc.interrupt_enable and ctc.armed:
            ctc.pending = True

    def acknowledge(self) -> int:
        """Return the channel 3 vector and clear its pending interrupt."""
        self.channels[3].pending = False
        return self.vector(3)

    @staticmethod
    def validate_snapshot(saved: dict) -> None:
        """Strictly validate a CTC snapshot before any live channel changes."""
        if not isinstance(saved, dict) or set(saved) != {
                "vector_base", "time_constant_next", "channels"}:
            raise ValueError("save-state CTC fields do not match")
        if type(saved["vector_base"]) is not int \
                or not 0 <= saved["vector_base"] <= 0xFF \
                or saved["vector_base"] & 7:
            raise ValueError("save-state CTC vector base is not an aligned byte")
        flags = saved["time_constant_next"]
        if not isinstance(flags, list) or len(flags) != 4 \
                or any(type(flag) is not bool for flag in flags):
            raise ValueError("save-state CTC time-constant flags are invalid")
        channels = saved["channels"]
        if not isinstance(channels, list) or len(channels) != 4:
            raise ValueError("save-state CTC channel count does not match")
        keys = {"interrupt_enable", "time_constant", "armed", "pending"}
        for index, channel in enumerate(channels):
            if not isinstance(channel, dict) or set(channel) != keys:
                raise ValueError(f"save-state CTC channel {index} fields do not match")
            if type(channel["interrupt_enable"]) is not bool \
                    or type(channel["armed"]) is not bool \
                    or type(channel["pending"]) is not bool:
                raise ValueError(f"save-state CTC channel {index} flags are invalid")
            if type(channel["time_constant"]) is not int \
                    or not 0 <= channel["time_constant"] <= 0xFF:
                raise ValueError(
                    f"save-state CTC channel {index} time constant is not a byte")

    def snapshot(self) -> dict:
        return {
            "vector_base": self.vector_base,
            "time_constant_next": list(self.time_constant_next),
            "channels": [
                {
                    "interrupt_enable": ch.interrupt_enable,
                    "time_constant": ch.time_constant,
                    "armed": ch.armed,
                    "pending": ch.pending,
                }
                for ch in self.channels
            ],
        }

    def restore(self, saved: dict) -> None:
        self.validate_snapshot(saved)
        self.vector_base = int(saved["vector_base"])
        self.time_constant_next = list(saved["time_constant_next"])
        for ch, values in zip(self.channels, saved["channels"]):
            ch.interrupt_enable = bool(values["interrupt_enable"])
            ch.time_constant = int(values["time_constant"])
            ch.armed = bool(values["armed"])
            ch.pending = bool(values["pending"])
