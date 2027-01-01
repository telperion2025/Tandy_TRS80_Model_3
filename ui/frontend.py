# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Tk-free controller shared by the TRS-80 frontend and its acceptance tests.

The GUI only owns key events and drawing.  Everything that touches a machine
-- booting, typing, cassette import/export, save states and frame stepping --
lives here so the frontend can be tested headlessly.
"""
from __future__ import annotations

import os
from pathlib import Path

from machine.model3 import Model3, load_rom as load_model3_rom
from machine.model4 import Model4, load_rom as load_model4_rom
from media import (
    MODEL1_CPU_HZ, MODEL3_CPU_HZ, WavData, cas_to_edges, edges_to_cas,
    edges_to_wav, load_cas, out_events_to_edges, save_cas, wav_to_edges,
    wav_to_transitions,
)
from model1.machine import Model1, load_rom as load_model1_rom
from model2.disk import load_image as load_model2_disk
from model2.machine import Model2, load_rom as load_model2_rom
from model2.synthetic import BOOT_ROM as MODEL2_SYNTHETIC_ROM
from model2.synthetic import make_synthetic_boot_disk
from state import load_file, save_file

from .keymap import MATRICES, char_to_trs, normalise_model

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_ROMS = {
    (2, None): ROOT / "roms" / "model2-synthetic.rom.b64",
    (3, None): ROOT / "roms" / "model3.rom.b64",
    (4, None): ROOT / "roms" / "model4.rom.b64",
    (1, "level1"): ROOT / "roms" / "model1_level1.rom.b64",
    (1, "level2"): ROOT / "roms" / "model1_level2.rom.b64",
}
FORMAT_BIT_RATES = {
    "level1": 250, "level2": 500, "m3-slow": 500, "m3-fast": 1500,
}
DEFAULT_LEVELS = frozenset({"level1", "level2"})


class FrontendController:
    """Drive one Model I, Model III or Model 4 machine from a host frontend."""

    def __init__(self, model: int | str = 3, level: str = "level2", *,
                 rom_path: str | os.PathLike[str] | None = None,
                 disk_path: str | os.PathLike[str] | None = None,
                 ei: bool = False, fdc: bool = False,
                 ram_size: int | None = None, bit_rate: int | None = None,
                 boot: bool = True):
        self.model = normalise_model(model)
        self.level = level.lower() if self.model == 1 else None
        if self.model == 1 and self.level not in DEFAULT_LEVELS:
            raise ValueError("Model I level must be 'level1' or 'level2'")
        self.ei = bool(ei)
        self.fdc = bool(fdc)
        self.ram_size = ram_size
        self.rom_path = (Path(rom_path) if rom_path is not None
                         else DEFAULT_ROMS[(self.model, self.level)])
        self.disk_path = Path(disk_path) if disk_path is not None else None
        # M4-1 boots in the Model III-compatible 2 MHz clock; FAST mode is a
        # later stage, so tape timing stays on the Model III constant.
        self.cpu_hz = (4_000_000 if self.model == 2 else
                       MODEL1_CPU_HZ if self.model == 1 else MODEL3_CPU_HZ)
        self.bit_rate = bit_rate or self._default_bit_rate()
        self._hold_frames = 3 if self.model == 1 else 2
        self._gap_frames = 2
        self._pressed: set[str] = set()
        self._shift_users: set[str] = set()
        self._shift_owned = False
        self._pending_tape: WavData | None = None
        self.tape_armed = False
        self.tape_running = False
        self.machine = self.new_machine(boot=boot)

    # -------------------------------------------------------------- machine
    def _default_bit_rate(self) -> int:
        if self.model == 1:
            return 250 if self.level == "level1" else 500
        return 1500          # Model III boots in 1500-baud (fast) tape mode

    def new_machine(self, *, boot: bool = True):
        """Construct (and optionally boot) a fresh machine."""
        if self.model == 2:
            rom = (load_model2_rom(str(self.rom_path)) if self.rom_path.exists()
                   else MODEL2_SYNTHETIC_ROM)
            machine = Model2(rom, fdc=True)
            image = (load_model2_disk(str(self.disk_path))
                     if self.disk_path is not None
                     else make_synthetic_boot_disk())
            machine.mount_disk(0, image)
        elif self.model == 3:
            machine = Model3(load_model3_rom(str(self.rom_path)),
                             fdc=self.fdc)
        elif self.model == 4:
            machine = Model4(load_model4_rom(str(self.rom_path)),
                             fdc=self.fdc)
        else:
            kwargs = {"ei": self.ei}
            if self.ram_size is not None:
                kwargs["ram_size"] = self.ram_size
            machine = Model1(load_model1_rom(str(self.rom_path)), **kwargs)
        self.machine = machine
        self._pressed.clear()
        self._shift_users.clear()
        self._shift_owned = False
        self._pending_tape = None
        self.tape_armed = self.tape_running = False
        if boot:
            self.boot_to_ready()
        return machine

    def boot_to_ready(self) -> None:
        """Walk the ROM's cold-start prompts to the BASIC READY prompt."""
        if self.model == 2:
            # The Model II BIOS lives on disk; there is no BASIC prompt.  The
            # clean-room bootstrap prints its banner and halts at a synthetic
            # directory listing.
            self._wait_for("MODEL 2 SYNTHETIC DISK")
            return
        if self.model in (3, 4):
            # The Model 4 ROM spells the first prompt "Cass ?" rather than
            # the Model III's "Cass?"; accept both spellings here.
            if self.model == 4:
                self._wait_for_any(("Cass?", "Cass ?"))
            else:
                self._wait_for("Cass?")
            self.tap("ENTER")
            self._wait_for("Memory Size?")
            self.tap("ENTER")
        elif self.level == "level2":
            self._wait_for("MEM SIZE?")
            self.tap("ENTER")
        self._wait_for("READY")
        if self.model in (3, 4):
            # ROM timing now includes real video wait states: READY is painted
            # a frame before the following '>' command prompt.  One extra
            # frame lands the controller on the same visible state the
            # original no-wait scheduler exposed immediately.  [C]
            self.machine.run_frames(1)

    def _wait_for_any(self, texts, limit: int = 800) -> None:
        for _ in range(limit):
            screen = self.machine.video.screen_text()
            if any(text in screen for text in texts):
                return
            self.machine.run_frames(1)
        raise RuntimeError(f"ROM did not reach any of {texts!r}")

    def _wait_for(self, text: str, limit: int = 800) -> None:
        if text in self.machine.video.screen_text():
            return
        for _ in range(limit):
            self.machine.run_frames(1)
            if text in self.machine.video.screen_text():
                return
        raise RuntimeError(f"ROM did not reach {text!r} within {limit} frames")

    def run_frames(self, frames: int = 1) -> None:
        """Raw frame stepping (does not deliver queued cassette media)."""
        self.machine.run_frames(frames)

    def advance(self, frames: int = 1) -> None:
        """Frame stepping used by the GUI: also arms queued cassette media."""
        for _ in range(frames):
            self.machine.run_frames(1)
            self._deliver_pending_tape()

    # -------------------------------------------------------------- keyboard
    @property
    def keyboard(self):
        return self.machine.keyboard

    def key_for_char(self, ch: str) -> tuple[str, bool | str] | None:
        return char_to_trs(ch, self.model)

    def press_key(self, name: str, modifier: bool | str = False) -> bool:
        """Press a matrix key (auto-repeat safe).

        Models I/III/4 take a SHIFT boolean.  The Model II keyboard is serial,
        so its second argument is a table name (``'SHIFT'``, ``'CONTROL'``,
        ...) or ``False`` for the historical CAPS-family default.
        """
        name = name.upper()
        names = MATRICES[self.model]
        if self.model == 2:
            if name not in names or name in self._pressed:
                return False
            self.keyboard.press(name, modifier)
            self._pressed.add(name)
            return True
        shift = bool(modifier)
        if shift and "LSHIFT" not in names:
            shift = False
        if name not in names or name in self._pressed:
            return False
        if shift:
            self._shift_users.add(name)
            if not self._shift_owned:
                self.keyboard.press("LSHIFT")
                self._shift_owned = True
        self.keyboard.press(name)
        self._pressed.add(name)
        return True

    def release_key(self, name: str, modifier: bool | str = False) -> bool:
        name = name.upper()
        if name not in self._pressed:
            return False
        if self.model == 2:
            self.keyboard.release(name, modifier)
            self._pressed.discard(name)
            return True
        self.keyboard.release(name)
        self._pressed.discard(name)
        if modifier:
            self._shift_users.discard(name)
        if self._shift_owned and not self._shift_users:
            self.keyboard.release("LSHIFT")
            self._shift_owned = False
        return True

    def tap(self, name: str, modifier: bool | str = False, *,
            hold: int | None = None, gap: int | None = None) -> None:
        self.press_key(name, modifier)
        self.machine.run_frames(self._hold_frames if hold is None else hold)
        self.release_key(name, modifier)
        self.machine.run_frames(self._gap_frames if gap is None else gap)

    def type_text(self, text: str) -> None:
        """Type a host string through the real ROM keyboard scanner."""
        for ch in text:
            mapped = self.key_for_char(ch)
            if mapped is None:
                continue
            name, modifier = mapped
            self.tap(name, modifier)
        self.tap("ENTER")

    # -------------------------------------------------------------- display
    def screen_text(self) -> str:
        bus = self.machine.bus
        if self.model == 4 and getattr(bus, "width_80", False):
            from .render import model4_screen_text
            return model4_screen_text(bus)
        return self.machine.video.screen_text()

    def screen_text_32(self) -> str:
        if self.model == 2:
            return self.machine.video.screen_text_40()
        return self.machine.video.screen_text_32()

    @property
    def modsel(self) -> bool:
        bus = self.machine.bus
        return bool(getattr(bus, "modsel", False) or
                    getattr(getattr(bus, "cassette", None), "modesel", False))

    def model1_ppm(self, scale: int = 2) -> bytes | None:
        """Raw PPM pixels for the Model I physical raster; None on Model III."""
        if self.model != 1:
            return None
        from .render import bits_to_ppm
        return bits_to_ppm(self.machine.video.physical_framebuffer(), scale)

    def status(self) -> str:
        cas = getattr(self.machine.bus, "cassette", None)
        motor = "ON" if getattr(cas, "motor", False) else "off"
        tape = ("running" if self.tape_running else
                "armed" if self.tape_armed else "empty")
        model = {1: "Model I", 2: "Model II", 3: "Model III",
                 4: "Model 4"}[self.model]
        if self.model == 2:
            bus = self.machine.bus
            mode = 40 if getattr(bus, "columns_80", True) is False else 80
            fdc = "fdc" if bus.fdc is not None else "diskless"
            return (f"{model}  T={self.machine._t:,}  {mode}x24  "
                    f"ROM={'on' if bus.rom_enabled else 'off'}  {fdc}")
        if self.model == 1:
            model += f" {self.level.replace('level', 'Level ')}"
        return (f"{model}  T={self.machine._t:,}  motor {motor}  "
                f"tape {tape}  {self.bit_rate} baud  MODSEL={int(self.modsel)}")

    # ------------------------------------------------------ printer & sound
    def printer_output(self) -> tuple[int, ...]:
        """Bytes written to the line-printer port / memory alias."""
        return tuple(getattr(self.machine.bus, "printer_output", ()))

    def printer_text(self) -> str:
        """Render captured printer bytes; CR/LF become newlines."""
        out = []
        data = self.printer_output()
        i = 0
        while i < len(data):
            b = data[i]
            if b == 13 and i + 1 < len(data) and data[i + 1] == 10:
                i += 1              # collapse CR/LF into one newline
                continue
            if b in (10, 13):
                out.append("\n")
            elif 0x20 <= b <= 0x7E:
                out.append(chr(b))
            else:
                out.append(f"<{b:02X}>")
            i += 1
        return "".join(out)

    def clear_printer(self) -> None:
        if hasattr(self.machine.bus, "printer_output"):
            self.machine.bus.printer_output.clear()

    def save_printer_text(self, path: str | os.PathLike[str]) -> None:
        Path(path).write_text(self.printer_text(), encoding="utf-8")

    def sound_events(self) -> list[tuple[int, int]]:
        """Cassette-aux DAC transitions (T-state, level); empty on Model II."""
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            return []
        if hasattr(cas, "flush_sound"):
            cas.flush_sound(self.machine._t)
        return list(getattr(cas, "sound_events", ()))

    def sound_level(self) -> int:
        return int(getattr(getattr(self.machine.bus, "cassette", None),
                           "sound_level", 0))

    def sound_sample_count(self) -> int:
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            return 0
        if hasattr(cas, "flush_sound"):
            cas.flush_sound(self.machine._t)
        return len(getattr(cas, "sound_pcm", ()))

    def clear_sound(self) -> None:
        """Reset the sound capture without disturbing cassette tape state."""
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None or not hasattr(cas, "sound_events"):
            return
        cas.sound_events.clear()
        cas.sound_pcm.clear()
        cas.sound_level = 0
        cas._sound_armed = False
        cas._sound_flushed_t = max(self.machine._t,
                                   getattr(cas, "_sound_flushed_t", 0))
        cas._sound_roundoff = 0.0

    def export_sound_wav(self, path: str | os.PathLike[str]) -> None:
        """Write the captured cassette-aux PCM as 8-bit unsigned mono WAV."""
        import wave
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            raise ValueError("no cassette-aux sound on this model")
        if hasattr(cas, "flush_sound"):
            cas.flush_sound(self.machine._t)
        pcm = bytes(getattr(cas, "sound_pcm", ()))
        if not pcm:
            raise ValueError("no cassette-aux sound captured")
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(1)
            wav.setframerate(getattr(cas, "sample_rate", 11_025))
            wav.writeframes(pcm)

    # -------------------------------------------------------------- cassette
    def _reset_cassette_input(self) -> None:
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            return
        cas.in_pos = 0
        cas.flipflop = False
        cas.writing = False
        for attr in ("lastnonzero", "pending_rise", "pending_fall"):
            if hasattr(cas, attr):
                setattr(cas, attr, False if attr.startswith("pending") else 0)

    def arm_edges(self, edges, bit_rate: int | None = None) -> WavData:
        """Queue an edge timeline; it is installed once CLOAD starts motor."""
        if bit_rate is not None:
            self.bit_rate = bit_rate
        wav = WavData(list(edges), bit_rate=self.bit_rate)
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            raise ValueError("Model II has no cassette port")
        self._pending_tape = wav
        self.tape_armed = True
        self.tape_running = False
        self._reset_cassette_input()
        cas.in_transitions = []
        return wav

    def _deliver_pending_tape(self) -> None:
        if self._pending_tape is None or self.tape_running:
            return
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None or not getattr(cas, "motor", False):
            return
        # M4-1 uses the Model III-compatible cassette dialect and clock; the
        # media layer gains a distinct Model 4 profile with FAST timing.
        media_model = 3 if self.model == 4 else self.model
        transitions = wav_to_transitions(
            self._pending_tape, model=media_model,
            bit_rate=self._pending_tape.bit_rate,
            cpu_hz=self.cpu_hz, t0=self.machine._t + 50_000)
        cas.in_transitions = transitions
        self._reset_cassette_input()
        self.tape_running = True

    def load_cas(self, path: str | os.PathLike[str],
                 bit_rate: int | None = None):
        """Load a CAS file, fingerprinting its dialect when rate is omitted."""
        if getattr(self.machine.bus, "cassette", None) is None:
            raise ValueError("Model II has no cassette port")
        cas = load_cas(path)
        rate = bit_rate or FORMAT_BIT_RATES.get(cas.format, self.bit_rate)
        self.arm_edges(cas_to_edges(cas.data, bit_rate=rate), rate)
        return cas, rate

    def load_wav(self, path: str | os.PathLike[str],
                 bit_rate: int | None = None) -> WavData:
        """Load a mono 8-bit PCM WAV as cassette input."""
        if getattr(self.machine.bus, "cassette", None) is None:
            raise ValueError("Model II has no cassette port")
        rate = bit_rate or self.bit_rate
        raw = Path(path).read_bytes()
        decoded = wav_to_edges(raw, cpu_hz=self.cpu_hz, bit_rate=rate)
        self.arm_edges(decoded.edges, rate)
        return decoded

    def clear_tape(self) -> None:
        self._pending_tape = None
        self.tape_armed = self.tape_running = False
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is not None:
            cas.in_transitions = []
        self._reset_cassette_input()

    def capture_csave(self, line: str | None = None, *, seconds: int = 15):
        """Record one CSAVE via the real ROM and return its edge timeline."""
        if line is None:
            line = "CSAVE" if self.level == "level1" else 'CSAVE "T"'
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            raise ValueError("Model II has no cassette port")
        cas.out_events.clear()
        self.type_text(line)
        started = False
        for _ in range(60 * seconds):
            self.advance(1)
            if getattr(cas, "motor", False):
                started = True
            elif started:
                break
        return out_events_to_edges(cas.out_events)

    def export_wav(self, path: str | os.PathLike[str]) -> None:
        """Write captured CSAVE pulses to WAV (edge cadence fixes the rate)."""
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            raise ValueError("Model II has no cassette port")
        edges = out_events_to_edges(cas.out_events)
        if not edges:
            raise ValueError("no captured CSAVE pulses to export")
        edges_to_wav(edges, cpu_hz=self.cpu_hz, path=path)

    def export_cas(self, path: str | os.PathLike[str], *,
                   bit_rate: int | None = None):
        cas = getattr(self.machine.bus, "cassette", None)
        if cas is None:
            raise ValueError("Model II has no cassette port")
        edges = out_events_to_edges(cas.out_events)
        if not edges:
            raise ValueError("no captured CSAVE pulses to export")
        rate = bit_rate or self.bit_rate
        image = edges_to_cas(edges, bit_rate=rate)
        save_cas(image, path)
        return image

    # --------------------------------------------------------------- states
    def save_state(self, path: str | os.PathLike[str]) -> None:
        save_file(self.machine, path)

    def load_state(self, path: str | os.PathLike[str]) -> None:
        load_file(self.machine, path)
        self._pressed.clear()
        self._shift_users.clear()
        self._shift_owned = False
