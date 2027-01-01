# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Model III cassette ports: 500-baud BASIC and the 1500-baud system load.

Port law [C per xtrs trs_io.c `trs_io_out`/`trs_io_in`, Model III branch,
cross-read against trs_cassette.c and the Stage 1 port tables]:

  OUT 0xEC-0xEF  mode latch ("MOD OUT"): bit 1 = cassette motor (the
                 remote relay), bit 2 = 64/32-char mode, bit 3 = alternate
                 char set, bit 6 = clock speed.  The bus decodes this
                 latch; the cassette only cares about the motor bit.
  OUT 0xFC-0xFF  cassette DATA (bits 1-0 of the written value)
  IN  0xFF       (mode latch & 0x7E) | cassette_in(), where
                 cassette_in() = flipflop in bit 7 (the 500-baud
                 zero-crossing detector output) and bit 0 = "last
                 non-zero input level was HIGH" (the 1500-baud
                 zero-crossing state, xtrs `cassette_lastnonzero == 1`).

  Cassette interrupt latch (port 0xE0 status bits, ACTIVE LOW here --
                 note the sense differs from the Model I):
                 bit 0 = cassette RISE (M3_CASSRISE_BIT 0x01),
                 bit 1 = cassette FALL (M3_CASSFALL_BIT 0x02).
                 xtrs sets each bit only when the mask enables it
                 (`interrupt_latch = (latch & ~bit) | (mask & bit)`), and
                 IN 0xFF acknowledges both (trs_cassette_in calls
                 trs_cassette_clear_interrupts).  The FAST (1500-baud)
                 read is interrupt-driven: SYNCR (0x32DA) writes mask
                 0x01 and the RST 38H dispatch vector routes bit 0 to
                 RCASIN (0x3365, E=1) and bit 1 to FCASIN (0x3369,
                 E=0), whose CASINT reads IN 0xFF bit 0 and compares
                 against the expected edge -- so the 1500-baud read
                 NEEDS the scheduler to deliver transitions between
                 instructions (unlike the Model I's polled 500-baud
                 loop, where delivery at IN time was sufficient).

Flipflop/data-transition semantics are the same shared xtrs engine as
the Model I (see model1/cassette.py): motor-on resets the flipflop, an
unchanged-level OUT while motor on is the ROM read loop resetting the
flipflop, a changed level is a WRITE half-pulse, and scripted input
transitions [(t, level), ...] drive the read side (level 1 = rising
crossing, 2 = falling).

T-stamping is identical to the Model I: OUTs are queued during the
instruction and stamped by the machine with the end-of-instruction T
count; INs are served with the instruction-start T.  The ROM's tape
loops are poll-based and tolerate far more slop.  [S -- approximation
documented, verified empirically in tests/test_stage2_cassette.py]

Cassette-aux sound [S -- same 1-bit DAC law as the Model I]: with the motor
OFF, data bits 1-0 drive the aux line instead of the tape relay.  We capture
transitions in ``sound_events`` and 11,025 Hz 8-bit PCM in ``sound_pcm`` so
the frontend's sound panel can monitor/export it; a motor-on edge stops the
DAC just as it switches the port to tape.
"""

CPU_HZ = 2_027_500
DEFAULT_SAMPLE_RATE = 11_025
PCM_LEVELS = (127, 254, 0, 127)


class Cassette3:
    """Model III cassette port state + event capture."""

    # Active-low interrupt-latch bits (port 0xE0 status, xtrs naming).
    CASSRISE_BIT = 0x01
    CASSFALL_BIT = 0x02

    def __init__(self):
        # --- write side -------------------------------------------------------
        self.motor = False         # from the 0xEC mode-latch bit 1
        self.last_data = 0         # bits 1-0 of the last data write
        self.writing = False       # a data transition since motor-on
        self.out_events = []       # (t, data) WRITE half-pulses
        self.pending = []          # raw OUT values awaiting a T stamp

        # --- read side --------------------------------------------------------
        self.in_transitions = []   # sorted [(t, level)] scripted tape
        self.in_pos = 0
        self.flipflop = False      # 500-baud detector output (bit 7)
        self.lastnonzero = 0       # 1500-baud state (level of last crossing)
        self.pending_rise = False  # delivered-but-unlatched rise hit
        self.pending_fall = False

        # --- sound side: data bits with the motor OFF -------------------------
        self.sample_rate = DEFAULT_SAMPLE_RATE
        self.sound_level = 0
        self.sound_events = []        # (t, level) DAC transitions
        self.sound_pcm = bytearray()  # 8-bit unsigned samples at sample_rate
        self._sound_flushed_t = 0
        self._sound_roundoff = 0.0
        self._sound_armed = False

    # ------------------------------------------------------------- OUT side
    def out(self, value: int) -> None:
        """Queue a raw OUT 0xFC-0xFF value for T stamping."""
        self.pending.append(value & 0xFF)

    def stamp(self, t: int) -> None:
        """Machine side: apply queued OUTs at T-state t."""
        if not self.pending:
            return
        for value in self.pending:
            self._out_at(t, value & 0x03)
        self.pending.clear()

    def motor_set(self, on: bool, t: int = 0) -> None:
        """Called by the bus when the 0xEC mode latch is written."""
        if on and not self.motor:
            # Motor-on edge: stop the cassette-aux DAC and reset the read
            # side (xtrs trs_cassette_motor).
            self._sound_stop(t)
            self.motor = True
            self.writing = False
            self.flipflop = False
            self.last_data = 0
        elif not on and self.motor:
            self.motor = False
            self.writing = False

    # ------------------------------------------------------------ sound side
    @staticmethod
    def pcm_level(data: int) -> int:
        """Same 1-bit DAC law as the Model I's cassette-aux line."""
        return PCM_LEVELS[data & 0x03]

    def _sound_emit_until(self, t: int) -> None:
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
        data &= 0x03
        self._sound_emit_until(t)
        if not self._sound_armed:
            self._sound_armed = True
            self.sound_level = data
            return
        if data != self.sound_level:
            self.sound_events.append((t, data))
            self.sound_level = data

    def _sound_stop(self, t: int) -> None:
        self._sound_emit_until(t)
        self.sound_level = 0
        self._sound_armed = False

    def flush_sound(self, t: int) -> None:
        """Public flush for the current T (sound panel / WAV export)."""
        self._sound_emit_until(t)

    def _out_at(self, t: int, data: int) -> None:
        if not self.motor:
            self._sound_set_level(t, data)
            return                   # motor off: data bits drive the DAC
        if data != self.last_data:
            # Level change while motor on: a WRITE half-pulse (edge-triggered
            # per xtrs transition_out).  [C]
            self.out_events.append((t, data))
            self.last_data = data
            self.writing = True
        else:
            # Unchanged level while motor on: the ROM read loop resetting
            # the flipflop (xtrs: OUT during READ clears it).  [C]
            self.flipflop = False

    # -------------------------------------------------------------- IN side
    def update(self, t: int) -> None:
        """Scheduler tick (Model3.step): deliver scripted transitions
        that have arrived by T-state t.  Each sets the flipflop, the
        1500-baud state and a sticky rise/fall hit; the bus folds the
        hits into the interrupt latch (masked) and the ROM's IN 0xFF
        acknowledges the latch bits."""
        self.pending_rise = self.pending_fall = False
        if self.motor and not self.writing:
            while (self.in_pos < len(self.in_transitions)
                   and self.in_transitions[self.in_pos][0] <= t):
                _, level = self.in_transitions[self.in_pos]
                self.in_pos += 1
                self.flipflop = True
                self.lastnonzero = level
                if level == 1:
                    self.pending_rise = True
                else:
                    self.pending_fall = True

    def in_ff(self) -> tuple:
        """Serve IN 0xFF: read the current flipflop / 1500-baud state.
        (Transitions are delivered by update(); the bus acknowledges the
        cassette latch bits before calling this, per xtrs
        trs_cassette_in.)"""
        return (self.flipflop, 1 if self.lastnonzero == 1 else 0)

    # -------------------------------------------------------------- helpers
    def half_pulses(self):
        """[(t, delta_t), ...] -- write-side transitions and gaps."""
        out = []
        for i, (t, _data) in enumerate(self.out_events):
            delta = t - self.out_events[i - 1][0] if i else None
            out.append((t, delta))
        return out
