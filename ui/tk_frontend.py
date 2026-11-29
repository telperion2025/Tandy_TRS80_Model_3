#!/usr/bin/env python3
"""Tkinter desktop frontend for the Model I / II / III / 4 emulators.

Run one of:

    python3 -m ui.tk_frontend --model m3
    python3 -m ui.tk_frontend --model m4
    python3 -m ui.tk_frontend --model m2
    python3 -m ui.tk_frontend --model m1 --level level2
    python3 -m ui.tk_frontend --model m1 --level level1
    python3 -m ui.tk_frontend --model m3 --fdc

Model I uses its real 384x192 dot raster.  Model III is drawn from the
64x16 character grid (with real 2x3 graphics squots and MODSEL latching),
because that machine has no separate pixel framebuffer in the core yet.
Model 4 starts in that same 64x16 compatibility grid and switches to the
80x24 cell renderer when OPREG bit 2 is set.  Model II uses its own 80x24 /
40x24 VRAM grid with a D7 reverse-video bit.

Host keys map through :mod:`ui.keymap`: letters/punctuation go through the
ROM shift tables, Escape is BREAK, Home/Clear is CLEAR, and the arrow keys,
F1-F3, CONTROL and CAPS are matrix keys.  [S]
"""
from __future__ import annotations

import argparse
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

from .frontend import FrontendController
from .keymap import MODIFIER_KEYSYMS, keysym_to_trs, normalise_model
from .render import (
    MODEL3_HEIGHT, MODEL3_WIDTH, MODEL4_HEIGHT, MODEL4_WIDTH,
    decode_cell, model2_layout, model3_cell_rects, model3_layout,
    model4_layout, model4_vram_bytes,
)

MODEL2_CASSETTE_NOTICE = "No cassette port on Model II"


def cassette_menu_enabled(model: int | str) -> bool:
    """Whether the Cassette menu should expose live commands.

    Model II has no cassette port, so its controller rejects every cassette
    action with ``ValueError``.  Show a disabled notice there instead of
    commands that would surface a traceback in the GUI.  [S]
    """
    return normalise_model(model) != 2


class TRS80App(tk.Tk):
    """One live TRS-80 window with menus, display and scripted-API parity."""

    def __init__(self, controller: FrontendController, *, scale: int = 1,
                 interval_ms: int = 20):
        super().__init__()
        self.controller = controller
        self.scale = max(1, scale)
        self.interval_ms = max(1, interval_ms)
        self._running = True
        self._photo: tk.PhotoImage | None = None
        self._printer_window = None
        self._sound_window = None
        self.title(self.controller.status().split("  ")[0])
        self._build_menu()
        self._build_widgets()
        self._bind_keys()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(0, self._tick)

    # ------------------------------------------------------------ widgets
    def _build_widgets(self) -> None:
        if self.controller.model == 1:
            width, height = 384 * self.scale, 192 * self.scale
        elif self.controller.model == 2:
            _, cell_w, _, _ = model2_layout(True)
            width = cell_w * 80 * self.scale
            height = MODEL4_HEIGHT * self.scale
        else:
            height = MODEL3_HEIGHT
            if (self.controller.model == 4 and
                    getattr(self.controller.machine.bus, "width_80", False)):
                height = MODEL4_HEIGHT
            width, height = MODEL3_WIDTH * self.scale, height * self.scale
        frame = tk.Frame(self, bg="#202020")
        frame.pack(fill=tk.BOTH, expand=True)
        self.canvas = tk.Canvas(frame, width=width, height=height,
                                bg="#ffffff", highlightthickness=0)
        self.canvas.pack(padx=8, pady=8)
        self.canvas.focus_set()
        self.status = tk.Label(self, anchor="w", font=("Menlo", 11))
        self.status.pack(fill=tk.X, padx=8, pady=(0, 8))

    def _build_menu(self) -> None:
        menubar = tk.Menu(self)

        machine = tk.Menu(menubar, tearoff=0)
        machine.add_command(label="Reset", command=self._reset)
        machine.add_separator()
        machine.add_command(label="Quit", command=self._on_close)
        menubar.add_cascade(label="Machine", menu=machine)

        tape = tk.Menu(menubar, tearoff=0)
        if cassette_menu_enabled(self.controller.model):
            tape.add_command(label="Load CAS...", command=self._load_cas)
            baud = tk.Menu(tape, tearoff=0)
            for rate in (250, 500, 1500):
                baud.add_command(label=f"Load WAV ({rate} baud)...",
                                 command=lambda r=rate: self._load_wav(r))
            tape.add_cascade(label="Load WAV as", menu=baud)
            tape.add_separator()
            tape.add_command(label="Capture CSAVE line...",
                             command=self._capture_csave)
            tape.add_command(label="Export captured CSAVE as WAV...",
                             command=self._export_wav)
            tape.add_command(label="Export captured CSAVE as CAS...",
                             command=self._export_cas)
            tape.add_command(label="Clear tape",
                             command=self.controller.clear_tape)
        else:
            tape.add_command(label=MODEL2_CASSETTE_NOTICE, state="disabled")
        menubar.add_cascade(label="Cassette", menu=tape)

        states = tk.Menu(menubar, tearoff=0)
        states.add_command(label="Save state...", command=self._save_state)
        states.add_command(label="Load state...", command=self._load_state)
        menubar.add_cascade(label="State", menu=states)

        view = tk.Menu(menubar, tearoff=0)
        self._zoom_var = tk.IntVar(self, value=self.scale)
        for zoom in (1, 2):
            view.add_radiobutton(label=f"Zoom {zoom}x", value=zoom,
                                 variable=self._zoom_var,
                                 command=lambda z=zoom: self._set_zoom(z))
        view.add_separator()
        view.add_command(label="Line printer...", command=self._open_printer)
        view.add_command(label="Sound monitor...", command=self._open_sound)
        view.add_separator()
        view.add_command(label="Show key map", command=self._show_keys)
        menubar.add_cascade(label="View", menu=view)

        self.config(menu=menubar)

    def _bind_keys(self) -> None:
        self.bind_all("<KeyPress>", self._key_press, add="+")
        self.bind_all("<KeyRelease>", self._key_release, add="+")

    # --------------------------------------------------------------- loop
    def _tick(self) -> None:
        if not self._running:
            return
        try:
            self.controller.advance(1)
            self._redraw()
            self.status.config(text=self.controller.status())
        except Exception as exc:                 # keep errors visible in GUI
            self._running = False
            messagebox.showerror("Emulator stopped", str(exc))
            return
        self.after(self.interval_ms, self._tick)

    def _redraw(self) -> None:
        self.canvas.delete("all")
        if self.controller.model == 1:
            data = self.controller.model1_ppm(self.scale)
            if data:
                self._photo = tk.PhotoImage(data=data)
                self.canvas.create_image(0, 0, anchor="nw", image=self._photo)
            return
        if self.controller.model == 2:
            self._draw_model2()
            return
        bus = self.controller.machine.bus
        width80 = (self.controller.model == 4 and
                   bool(getattr(bus, "width_80", False)))
        width = MODEL4_WIDTH if width80 else MODEL3_WIDTH
        height = MODEL4_HEIGHT if width80 else MODEL3_HEIGHT
        geometry = (width * self.scale, height * self.scale)
        if getattr(self, "_canvas_geometry", None) != geometry:
            self.canvas.config(width=geometry[0], height=geometry[1])
            self._canvas_geometry = geometry
        if width80:
            self._draw_model4()
            return
        self._draw_model3()

    def _draw_model4(self) -> None:
        bus = self.controller.machine.bus
        modsel = bool(getattr(bus, "modsel", False))
        inverse = bool(getattr(bus, "inverse_video", False))
        cols, cell_w, cell_h, _ = model4_layout(width_80=True, modsel=modsel)
        cell_w *= self.scale
        cell_h *= self.scale
        font = ("Menlo", max(8, cell_h - 2))
        vram = model4_vram_bytes(bus)
        stride = 80                     # 80-column VRAM rows are 80 bytes
        for row in range(24):
            base = row * stride
            for col in range(cols):
                code = vram[base + col] if base + col < len(vram) else 0x00
                kind, payload = decode_cell(code, inverse=inverse)
                x, y = col * cell_w, row * cell_h
                if kind == "graphics":
                    for rx, ry, rw, rh in model3_cell_rects(
                            row, col, code, cell_w, cell_h):
                        self.canvas.create_rectangle(
                            rx, ry, rx + rw, ry + rh, fill="black",
                            outline="black")
                elif kind == "text":
                    if inverse and code >= 0xC0:
                        self.canvas.create_rectangle(
                            x, y, x + cell_w, y + cell_h, fill="black",
                            outline="black")
                        fill = "white"
                    else:
                        fill = "black"
                    self.canvas.create_text(x + cell_w // 2, y + cell_h // 2,
                                            text=payload, font=font, fill=fill)
                elif kind == "block":
                    self.canvas.create_rectangle(x, y, x + cell_w, y + cell_h,
                                                 fill="black", outline="black")

    def _draw_model2(self) -> None:
        bus = self.controller.machine.bus
        columns_80 = bool(getattr(bus, "columns_80", True))
        cols, cell_w, cell_h, total_w = model2_layout(columns_80)
        cell_w *= self.scale
        cell_h *= self.scale
        geometry = (total_w * self.scale, MODEL4_HEIGHT * self.scale)
        if getattr(self, "_canvas_geometry", None) != geometry:
            self.canvas.config(width=geometry[0], height=geometry[1])
            self._canvas_geometry = geometry
        font = ("Menlo", max(8, cell_h - 2))
        for row in range(24):
            for col in range(cols):
                code = bus.vram[row * 80 + col]
                glyph = code & 0x7F
                text = (chr(glyph) if 0x20 <= glyph <= 0x7E else
                        '#' if 0x80 <= code <= 0x9E else ' ')
                reverse = bool(code & 0x80)
                x, y = col * cell_w, row * cell_h
                if reverse:
                    self.canvas.create_rectangle(
                        x, y, x + cell_w, y + cell_h,
                        fill="black", outline="black")
                self.canvas.create_text(x + cell_w // 2, y + cell_h // 2,
                                        text=text, font=font,
                                        fill="white" if reverse else "black")

    def _draw_model3(self) -> None:
        bus = self.controller.machine.bus
        modsel = bool(getattr(bus, "modsel", False))
        cols, cell_w, cell_h, _ = model3_layout(modsel)
        scale = self.scale
        cell_h *= scale
        cell_w *= scale
        font = ("Menlo", max(8, cell_h - 3))
        for row in range(16):
            for col in range(cols):
                code = bus.vram[row * 64 + col]
                kind, payload = decode_cell(code)
                x, y = col * cell_w, row * cell_h
                if kind == "graphics":
                    for rx, ry, rw, rh in model3_cell_rects(
                            row, col, code, cell_w, cell_h):
                        self.canvas.create_rectangle(
                            rx, ry, rx + rw, ry + rh, fill="black",
                            outline="black")
                elif kind == "text":
                    self.canvas.create_text(x + cell_w // 2, y + cell_h // 2,
                                            text=payload, font=font,
                                            fill="black")
                elif kind == "block":
                    self.canvas.create_rectangle(x, y, x + cell_w, y + cell_h,
                                                 fill="black", outline="black")

    # ------------------------------------------------------------ keyboard
    def _resolve(self, event) -> tuple[str, bool | str] | None:
        if event.keysym in MODIFIER_KEYSYMS:
            return None
        return keysym_to_trs(event.keysym, self.controller.model, event.char)

    def _key_press(self, event) -> str | None:
        mapped = self._resolve(event)
        if mapped is None:
            return None
        self.controller.press_key(*mapped)
        return "break"

    def _key_release(self, event) -> str | None:
        mapped = self._resolve(event)
        if mapped is None:
            return None
        self.controller.release_key(*mapped)
        return "break"

    # --------------------------------------------------------------- menus
    def _reset(self) -> None:
        try:
            self.controller.new_machine(boot=True)
        except Exception as exc:
            messagebox.showerror("Reset failed", str(exc))

    def _load_cas(self) -> None:
        path = filedialog.askopenfilename(
            title="Load CAS cassette", filetypes=[("CAS files", "*.cas"),
                                                 ("All files", "*")])
        if path:
            self._report(self.controller.load_cas(path))

    def _load_wav(self, rate: int) -> None:
        path = filedialog.askopenfilename(
            title=f"Load {rate}-baud WAV", filetypes=[("WAV files", "*.wav"),
                                                     ("All files", "*")])
        if path:
            self.controller.load_wav(path, bit_rate=rate)

    def _capture_csave(self) -> None:
        default = ("CSAVE" if self.controller.level == "level1"
                   else 'CSAVE "T"')
        line = simpledialog.askstring("Capture CSAVE",
                                      "BASIC line to run:", initialvalue=default)
        if line is None:
            return
        try:
            edges = self.controller.capture_csave(line)
            messagebox.showinfo("Capture CSAVE",
                                f"Captured {len(edges)} tape edges.")
        except Exception as exc:
            messagebox.showerror("Capture failed", str(exc))

    def _export_wav(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Export captured CSAVE as WAV",
            defaultextension=".wav", filetypes=[("WAV files", "*.wav")])
        if path:
            self._report(self.controller.export_wav(path))

    def _export_cas(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Export captured CSAVE as CAS",
            defaultextension=".cas", filetypes=[("CAS files", "*.cas")])
        if path:
            self._report(self.controller.export_cas(path))

    def _save_state(self) -> None:
        path = filedialog.asksaveasfilename(
            title="Save machine state", defaultextension=".state",
            filetypes=[("State files", "*.state"), ("All files", "*")])
        if path:
            self._report(self.controller.save_state(path))

    def _load_state(self) -> None:
        path = filedialog.askopenfilename(
            title="Load machine state", filetypes=[("State files", "*.state"),
                                                 ("All files", "*")])
        if path:
            self._report(self.controller.load_state(path))

    @staticmethod
    def _report(result) -> None:
        if isinstance(result, tuple) and len(result) == 2:
            messagebox.showinfo("Cassette loaded",
                                f"Format: {result[0].format} "
                                f"({result[1]} baud). Type CLOAD.")

    def _open_printer(self) -> None:
        if self._printer_window is not None and \
                self._printer_window.winfo_exists():
            self._printer_window.lift()
            return
        self._printer_window = PrinterWindow(self)

    def _open_sound(self) -> None:
        if self._sound_window is not None and self._sound_window.winfo_exists():
            self._sound_window.lift()
            return
        self._sound_window = SoundWindow(self)

    def _show_keys(self) -> None:
        messagebox.showinfo(
            "TRS-80 key map",
            "Letters/punctuation: type normally (ROM shift tables applied)\n"
            "ENTER: Return/Enter     BREAK: Escape     CLEAR: Home\n"
            "Arrows, F1-F3, CONTROL, CAPS: matching keys\n"
            "Physical Shift is ignored; use the character's case instead.")

    def _set_zoom(self, zoom: int) -> None:
        if zoom != self.scale:
            messagebox.showinfo("Zoom", "Restart the frontend with --scale "
                                f"{zoom} to resize the display.")

    def _on_close(self) -> None:
        self._running = False
        self.destroy()


class PrinterWindow(tk.Toplevel):
    """Live view of bytes written to the line-printer port / alias."""

    def __init__(self, app: TRS80App):
        super().__init__(app)
        self.app = app
        self.title("Line printer output")
        self.geometry("520x260")
        self._last = None
        self._alive = True

        body = tk.Frame(self)
        body.pack(fill=tk.BOTH, expand=True, padx=6, pady=6)
        self.text = tk.Text(body, wrap="none", height=12, state="disabled")
        scroll = tk.Scrollbar(body, command=self.text.yview)
        self.text.config(yscrollcommand=scroll.set)
        self.text.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        scroll.pack(side=tk.RIGHT, fill=tk.Y)

        buttons = tk.Frame(self)
        buttons.pack(fill=tk.X, padx=6, pady=(0, 6))
        tk.Button(buttons, text="Refresh", command=self._refresh).pack(
            side=tk.LEFT)
        tk.Button(buttons, text="Save as...", command=self._save).pack(
            side=tk.LEFT)
        tk.Button(buttons, text="Clear", command=self._clear).pack(
            side=tk.LEFT)
        tk.Button(buttons, text="Close", command=self._close).pack(
            side=tk.RIGHT)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._refresh()
        self.after(250, self._poll)

    def _refresh(self) -> None:
        text = self.app.controller.printer_text()
        if text == self._last:
            return
        self._last = text
        self.text.config(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", text)
        self.text.config(state="disabled")

    def _poll(self) -> None:
        if not self._alive:
            return
        self._refresh()
        self.after(250, self._poll)

    def _save(self) -> None:
        path = filedialog.asksaveasfilename(
            master=self, title="Save printer output", defaultextension=".txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*")])
        if path:
            self.app.controller.save_printer_text(path)

    def _clear(self) -> None:
        self.app.controller.clear_printer()
        self._last = None
        self._refresh()

    def _close(self) -> None:
        self._alive = False
        self.app._printer_window = None
        self.destroy()


class SoundWindow(tk.Toplevel):
    """Oscilloscope-style monitor for the cassette-aux 1-bit DAC."""

    # The DAC levels are 127/254/0/127; draw 1 high, 2 low, 0/3 centred.
    _LEVEL_FRACTION = {0: 0.5, 1: 1.0, 2: 0.0, 3: 0.5}

    def __init__(self, app: TRS80App):
        super().__init__(app)
        self.app = app
        self.title("Cassette-aux sound monitor")
        self.geometry("560x190")
        self._alive = True

        self.summary = tk.Label(self, anchor="w", font=("Menlo", 11))
        self.summary.pack(fill=tk.X, padx=8, pady=(8, 2))
        self.canvas = tk.Canvas(self, height=120, bg="#101010",
                                highlightthickness=0)
        self.canvas.pack(fill=tk.BOTH, expand=True, padx=8, pady=2)

        buttons = tk.Frame(self)
        buttons.pack(fill=tk.X, padx=8, pady=(2, 8))
        tk.Button(buttons, text="Refresh", command=self._refresh).pack(
            side=tk.LEFT)
        tk.Button(buttons, text="Export WAV...", command=self._export).pack(
            side=tk.LEFT)
        tk.Button(buttons, text="Clear", command=self._clear).pack(
            side=tk.LEFT)
        tk.Button(buttons, text="Close", command=self._close).pack(
            side=tk.RIGHT)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self._refresh()
        self.after(250, self._poll)

    def _refresh(self) -> None:
        events = self.app.controller.sound_events()
        samples = self.app.controller.sound_sample_count()
        level = self.app.controller.sound_level()
        self.summary.config(text=(
            f"{len(events)} transitions, {samples} PCM samples, "
            f"level {level}, current DAC {self.app.controller.sound_level()}"))
        canvas = self.canvas
        canvas.delete("all")
        width = max(canvas.winfo_width(), 100)
        height = max(canvas.winfo_height(), 40)

        def point(t, level):
            if not events:
                x = width / 2
            else:
                span = max(t1 - t0, 1)
                x = 8 + (width - 16) * (t - t0) / span
            frac = self._LEVEL_FRACTION.get(level & 3, 0.5)
            return x, height - 8 - frac * (height - 16)

        if not events:
            canvas.create_line(8, height / 2, width - 8, height / 2,
                               fill="#4cd964")
            return
        t0 = events[0][0]
        t1 = max(events[-1][0], self.app.controller.machine._t)
        pts = [point(t0, events[0][1])]
        for t, value in events[1:]:
            px, _ = pts[-1]
            pts.append((px, point(t, value)[1]))
            pts.append(point(t, value))
        pts.append(point(t1, events[-1][1]))
        canvas.create_line(pts, fill="#4cd964", width=2)

    def _poll(self) -> None:
        if not self._alive:
            return
        self._refresh()
        self.after(250, self._poll)

    def _export(self) -> None:
        path = filedialog.asksaveasfilename(
            master=self, title="Export cassette-aux sound",
            defaultextension=".wav", filetypes=[("WAV files", "*.wav")])
        if not path:
            return
        try:
            self.app.controller.export_sound_wav(path)
        except Exception as exc:
            messagebox.showerror("Sound export failed", str(exc))

    def _clear(self) -> None:
        self.app.controller.clear_sound()
        self._refresh()

    def _close(self) -> None:
        self._alive = False
        self.app._sound_window = None
        self.destroy()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default="m3",
                        choices=["m1", "m2", "m3", "m4"])
    parser.add_argument("--level", default="level2",
                        choices=["level1", "level2"],
                        help="Model I BASIC level (ignored for Models III/4)")
    parser.add_argument("--rom", help="override the bundled ROM path")
    parser.add_argument("--disk",
                        help="Model II: override the default synthetic boot disk")
    parser.add_argument("--ei", action="store_true",
                        help="Model I: attach the Expansion Interface")
    parser.add_argument("--fdc", action="store_true",
                        help="Model III/4: attach the WD1793")
    parser.add_argument("--scale", type=int, default=None,
                        help="display scale (Model I defaults to 2)")
    parser.add_argument("--interval", type=int, default=20,
                        help="GUI tick in milliseconds")
    parser.add_argument("--no-boot", action="store_true",
                        help="leave the machine at the first ROM prompt")
    args = parser.parse_args(argv)
    controller = FrontendController(
        model=normalise_model(args.model), level=args.level,
        rom_path=args.rom, disk_path=args.disk, ei=args.ei, fdc=args.fdc,
        boot=not args.no_boot)
    scale = (2 if args.model == "m1" else 1) if args.scale is None \
        else args.scale
    app = TRS80App(controller, scale=scale, interval_ms=args.interval)
    app.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
