# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model I cassette port 0xFF: the 1977 bit-banged tape interface.

Port law [C per xtrs trs_io.c `trs_io_out` / `trs_io_in`, Model I branch,
cross-read against trs_cassette.c]:

  OUT 0xFF
    bit 3   screen-mode select latch (64/32-char) -- value just latched;
            the video is always 64 chars in v1, we record it only
    bit 2   cassette MOTOR on/off (the remote relay)
    bits 1-0 cassette output DATA level

  IN 0xFF
    value = (modesel ? 0x7F : 0x3F) | flipflop_bit
    bit 7   the zero-crossing-detector FLIPFLOP: set once a transition has
            arrived from the input tape and not yet been reset
    bit 6   echoes the screen-mode latch
    bits 0-5 read 0x3F (they are the mode pattern in xtrs' expression --
    i.e. bit 6 = modesel, bits 5-0 = 1)

Flipflop law [C per xtrs trs_cassette.c]:
  * motor-on (bit 2 rising) resets the read side (flipflop, position);
  * an OUT with UNCHANGED data level while motor on is the ROM's read
    loop resetting the flipflop (xtrs: `trs_cassette_out` in READ state
    does `cassette_flipflop = 0`); an OUT with a CHANGED data level is a
    WRITE transition, recorded with its T-state stamp (xtrs:
    `transition_out` -- edge-triggered, repeated equal levels do not
    retrigger);
  * IN delivers scripted input transitions up to the current T and sets
    the flipflop when one has arrived.

Timestamping: the Z80 core executes a whole instruction per step, so a
port write is stamped by the machine with the T count at the END of the
instruction that performed it (machine.step drains Cassette.pending).
An IN is served with the T count at the START of its instruction.  Both
are accurate to one instruction (~10-20 T); the ROM's own tape loops
tolerate far more slop than that (they poll with timeout loops), so this
is exact enough to decode real ROM pulse trains.  [S -- approximation
documented, verified empirically in tests/test_model1_cassette.py]

Cassette-aux sound [C per xtrs trs_cassette.c `trs_cassette_out`]: with the
motor OFF, the same two data bits drive a 1-bit DAC instead of the tape
relay.  xtrs calls this "game sound" and samples it at 11,025 Hz with the
levels {0:127, 1:254, 2:0, 3:127}.  We emit 8-bit unsigned PCM through
``sound_pcm``, with ``sound_events`` recording the level transitions; a
motor-on edge stops the sound just as it switches the port to tape.
"""

CPU_HZ = 1_774_080
DEFAULT_SAMPLE_RATE = 11_025
PCM_LEVELS = (127, 254, 0, 127)


class Cassette:
    """Cassette port state + event capture for the Model I."""

    def __init__(self):
        # --- OUT 0xFF latches ------------------------------------------------
        self.modesel = 0          # bit 3: screen-mode select latch
        self.motor = False        # bit 2: remote relay
        self.last_data = 0        # bits 1-0: last data level written
        self.writing = False      # a data transition occurred since motor-on

        # --- write side: captured transitions -------------------------------
        # (t, data) pairs -- data is the raw bits-1-0 level AFTER the edge
        # (the transition itself is what matters; delta between consecutive
        # stamps is the half-pulse width).
        self.out_events = []

        # --- read side: scripted input tape ----------------------------------
        # Sorted [(t, level), ...]; each entry is one transition of the
        # zero-crossing detector at T-state t.
        self.in_transitions = []
        self.in_pos = 0
        self.flipflop = False

        # Raw OUT values awaiting a T stamp (machine drains per step).
        self.pending = []

        # --- sound side: port 0xFF data bits with the motor OFF --------------
        self.sample_rate = DEFAULT_SAMPLE_RATE
        self.sound_level = 0          # last bits-1-0 DAC level
        self.sound_events = []        # (t, level) transitions, like out_events
        self.sound_pcm = bytearray()  # 8-bit unsigned samples at sample_rate
        self._sound_flushed_t = 0     # T through which PCM has been emitted
        self._sound_roundoff = 0.0    # xtrs-style fractional-sample carry
        self._sound_armed = False     # first motor-off write arms the DAC

    # ------------------------------------------------------------- OUT side
    def out(self, value: int) -> None:
        """Bus side: queue a raw OUT 0xFF value for T stamping."""
        self.pending.append(value & 0xFF)

    def stamp(self, t: int) -> None:
        """Machine side: apply queued OUTs at T-state t (end of instruction)."""
        if not self.pending:
            return
        for value in self.pending:
            self._out_at(t, value)
        self.pending.clear()

    # ------------------------------------------------------------ sound side
    @staticmethod
    def pcm_level(data: int) -> int:
        """1-bit DAC levels from the Model I technical manual (via xtrs)."""
        return PCM_LEVELS[data & 0x03]

    def _sound_emit_until(self, t: int) -> None:
        """Append PCM for the current level up to T-state t."""
        delta = t - self._sound_flushed_t
        if delta <= 0:
            return
        period_us = 1_000_000.0 / self.sample_rate
        us = delta * 1_000_000.0 / CPU_HZ - self._sound_roundoff
        n = int(us / period_us + 0.5)
        if n <= 0:
            return
        self.sound_pcm.extend(bytes([self.pcm_level(self.sound_level)]) * n)
        self._sound_roundoff = n * period_us - us
        self._sound_flushed_t = t

    def _sound_set_level(self, t: int, data: int) -> None:
        """Motor-off data write: edge-triggered sound transition [C]."""
        data &= 0x03
        self._sound_emit_until(t)
        if not self._sound_armed:
            # Power-on writes data 0 as part of cassette initialisation;
            # that is not an audible transient (xtrs only retriggers on a
            # change after the first motor-off data write).
            self._sound_armed = True
            self.sound_level = data
            return
        if data != self.sound_level:
            self.sound_events.append((t, data))
            self.sound_level = data

    def _sound_stop(self, t: int) -> None:
        """Motor-on edge: flush the DAC tail, then idle at level 0 [C]."""
        self._sound_emit_until(t)
        self.sound_level = 0
        self._sound_armed = False

    def flush_sound(self, t: int) -> None:
        """Public flush for the current T (used by trace/test harnesses)."""
        self._sound_emit_until(t)

    def _out_at(self, t: int, value: int) -> None:
        # Screen-mode latch updates unconditionally (xtrs calls
        # trs_screen_expanded() even with the motor off).  [C]
        self.modesel = (value >> 3) & 1

        motor = bool((value >> 2) & 1)
        data = value & 0x03

        if motor and not self.motor:
            # Motor-on edge stops the sound DAC and switches the port to
            # tape (xtrs trs_cassette_out only enters SOUND with motor off).
            self._sound_stop(t)
            # Motor-on edge: reset the read side (xtrs trs_cassette_motor:
            # flipflop = 0, cassette_value = 0).  The tape POSITION is not
            # rewound -- a real cassette does not rewind when the motor
            # stops and restarts; only the flipflop state clears.  [C]
            self.motor = True
            self.writing = False
            self.flipflop = False
            self.last_data = 0         # xtrs resets cassette_value to 0
        elif not motor and self.motor:
            self.motor = False
            self.writing = False
            self._sound_set_level(t, data)
            return

        if not self.motor:
            # Motor off: the data bits are a 1-bit DAC, not tape.  This is
            # the cassette-aux "game sound" path (many Model I games use
            # it); repeated equal levels are not retriggered.  [C per xtrs]
            self._sound_set_level(t, data)
            return                     # motor off: data bits are sound, not tape

        if data != self.last_data:
            # Level change while motor on: a WRITE half-pulse (edge-triggered;
            # repeated equal levels do not retrigger).  [C per xtrs
            # transition_out guard `value != cassette_value`]
            self.out_events.append((t, data))
            self.last_data = data
            self.writing = True
        else:
            # Unchanged level while motor on: the ROM's read loop resetting
            # the flipflop (xtrs: OUT during READ state clears it).  [C]
            self.flipflop = False

    # -------------------------------------------------------------- IN side
    def in_ff(self, t: int) -> int:
        """Return the IN 0xFF byte at T-state t."""
        if self.motor and not self.writing:
            # Deliver scripted transitions that have arrived by now; each
            # sets the flipflop until the ROM's next reset-OUT. [C per xtrs
            # trs_cassette_update + trs_cassette_in returning cassette_flipflop]
            while (self.in_pos < len(self.in_transitions)
                   and self.in_transitions[self.in_pos][0] <= t):
                self.in_pos += 1
                self.flipflop = True
        return (0x7F if self.modesel else 0x3F) | (0x80 if self.flipflop else 0x00)

    # -------------------------------------------------------------- helpers
    def half_pulses(self):
        """[(t, delta_t), ...] -- write-side transition times and the gap to
        the previous transition (the half-pulse width at 0xFF write rate)."""
        out = []
        for i, (t, _data) in enumerate(self.out_events):
            delta = t - self.out_events[i - 1][0] if i else None
            out.append((t, delta))
        return out
