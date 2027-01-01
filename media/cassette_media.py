# Copyright (c) 2026 Andrew Christison. MIT licence, see LICENSE.
"""Host-side CAS/WAV cassette containers for both TRS-80 models.

This module is deliberately independent of the machine classes.  It converts
between three representations:

* cassette **edge timelines** captured from ``Cassette.out_events`` /
  ``Cassette3.out_events`` as ``(tstate, data_level)`` pairs;
* binary CAS files (zero/0x55 leader plus the tested FM or start-framed byte
  format from ``docs/trs80-model-3/reference-data.md``);
* mono PCM WAV files (a square-wave recording of the same edge timeline).

The byte-level laws are the ones asserted by the existing ROM-driven
acceptance tests:

* 250/500 baud: every byte is eight MSB-first FM bits, each bit having a
  clock pulse and, for a 1, a second pulse after ``PAIR_GAP``; the next bit's
  clock follows after ``BIT_GAP``.  Tap leaders are all-zero bytes.
* 1500 baud: a 256-byte 0x55 pilot, a 0x7F marker, then payload bytes as
  ``0`` (fall) + eight MSB-first data bits (rises).  A short fall→rise gap
  is a 1, a long one is a 0.  [C]

WAV uses only mono 8-bit PCM so the standard-library :mod:`wave` module is
enough.  The WAV rate is a host audio rate; cassette timings remain in the
machine's T-state clock domain and are rescaled on import.  No proprietary
cassette image is shipped -- fixtures are built from synthetic programs or
captured from this emulator's own CSAVE.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import io
import os
import wave

DEFAULT_WAV_RATE = 44_100
DEFAULT_WAV_AMPLITUDE = 100       # 8-bit PCM: keep within 0x80 +/- 127

MODEL1_CPU_HZ = 1_774_080
MODEL3_CPU_HZ = 2_027_500

CAS_SYNC = 0xA5
CAS_D3 = 0xD3
CAS_7F = 0x7F
CAS_PILOT = 0x55
LEVEL1_LEADER = 128
LEVEL2_LEADER = 255
M3_SLOW_LEADER = 83
M3_FAST_PILOT = 256

# (clock→data gap, data/clock→next-clock gap, decoder threshold) in T-states.
# Values are taken from the ROM pulse measurements documented in
# tests/test_model1_cassette.py and tests/test_stage2_cassette.py.
SLOW_TIMING = {
    # Measured from real-ROM CSAVE captures (dominant clock gaps): Level I
    # has ~3412 T clock→data and ~6775 T bit cells; Level II / Model III slow
    # has ~1780 T and ~3570 T.  Using the measured cell time matters for CAS
    # *import*: the ROM's CLOAD loop is tolerant of jitter but not of a
    # systematically short bit cell.  [C]
    250: (3412, 6775, 5000),       # Model I Level I
    500: (1780, 3570, 2600),       # Model I Level II / Model III slow
}
FAST_PAIR_GAP = 378                # 1 bit: fall→rise < 600 T
FAST_BIT_GAP = 1135                # 0 bit: fall→rise >= 600 T
FAST_THRESHOLD = 600
FAST_CELL = FAST_PAIR_GAP + FAST_BIT_GAP + 100

Edge = tuple[int, int]             # (T-state, 1=rise/pulse, 2=fall, 0=idle)


@dataclass
class CASFile:
    """A parsed or constructed CAS byte stream."""

    data: bytes
    format: str = "unknown"        # level1, level2, m3-slow, m3-fast


@dataclass
class WavData:
    """Decoded WAV metadata plus its raw edge timeline."""

    edges: list[Edge] = field(default_factory=list)
    sample_rate: int = DEFAULT_WAV_RATE
    amplitude: int = DEFAULT_WAV_AMPLITUDE
    bit_rate: int = 500

    @property
    def pulses(self) -> list[Edge]:
        """Backwards-friendly name: the timeline *is* the edge list."""
        return self.edges


@dataclass
class WavFile:
    """A mono PCM WAV plus the CAS stream recovered from it."""

    wav: bytes
    cas: CASFile
    bit_rate: int = 500


class CassetteFormat:
    """Byte-stream builders for the four tested cassette dialects."""

    @staticmethod
    def level1(program: bytes, start: int, end: int | None = None) -> CASFile:
        """128 zero leader, A5, BE start/end, body, zero-sum checksum."""
        if end is None:
            end = start + len(program) - 1
        header = bytes((CAS_SYNC, (start >> 8) & 0xFF, start & 0xFF,
                        (end >> 8) & 0xFF, end & 0xFF))
        checksum = (-sum(header[1:] + program)) & 0xFF
        return CASFile(bytes(LEVEL1_LEADER) + header + program +
                       bytes((checksum,)), "level1")

    @staticmethod
    def level2(filename: str, program: bytes) -> CASFile:
        """Zero leader, A5, D3 D3 D3, first filename char, BASIC image."""
        name = filename.upper().encode("ascii")[:1]
        return CASFile(
            bytes(LEVEL2_LEADER) + bytes((CAS_SYNC, CAS_D3, CAS_D3, CAS_D3)) +
            name + program, "level2")

    @staticmethod
    def model3(filename: str, program: bytes, *, fast: bool = False) -> CASFile:
        """Model III slow (A5 + D3 header) or fast (0x55 pilot + 7F)."""
        name = filename.upper().encode("ascii")[:1]
        if fast:
            return CASFile(bytes([CAS_PILOT] * M3_FAST_PILOT) +
                           bytes((CAS_7F,)) + name + program, "m3-fast")
        return CASFile(bytes(M3_SLOW_LEADER) +
                       bytes((CAS_SYNC, CAS_D3, CAS_D3, CAS_D3)) +
                       name + program, "m3-slow")


def cas_bytes(data: bytes, *, bit_rate: int = 500) -> bytes:
    """Wrap a raw byte stream in the leader/sync for ``bit_rate``."""
    if bit_rate == 1500:
        return bytes([CAS_PILOT] * M3_FAST_PILOT) + bytes((CAS_7F,)) + data
    if bit_rate == 500:
        return (bytes(LEVEL2_LEADER) +
                bytes((CAS_SYNC, CAS_D3, CAS_D3, CAS_D3)) + data)
    if bit_rate == 250:
        return bytes(LEVEL1_LEADER) + data
    raise ValueError(f"unsupported cassette bit rate: {bit_rate}")


def encode_cas(data: bytes, *, bit_rate: int = 500,
               path: str | os.PathLike[str] | None = None) -> bytes:
    """Serialize ``data`` as a CAS image, optionally writing ``path``."""
    raw = cas_bytes(data, bit_rate=bit_rate)
    if path is not None:
        with open(path, "wb") as fh:
            fh.write(raw)
    return raw


def load_cas(path: str | os.PathLike[str]) -> CASFile:
    """Read CAS bytes and identify the dialect from leader/sync words."""
    with open(path, "rb") as fh:
        data = fh.read()
    if not data:
        return CASFile(b"")
    if data[0] == CAS_PILOT and (len(data) < M3_FAST_PILOT or
                                 data[M3_FAST_PILOT - 1] == CAS_PILOT):
        fmt = "m3-fast"
    else:
        first = next((i for i, b in enumerate(data) if b), len(data))
        if data[first] == CAS_SYNC:
            if first == LEVEL1_LEADER:
                fmt = "level1"
            elif first == M3_SLOW_LEADER:
                fmt = "m3-slow"
            elif first == LEVEL2_LEADER:
                fmt = "level2" if data[first + 1:first + 4] == bytes(
                    (CAS_D3, CAS_D3, CAS_D3)) else "m3-slow"
            else:
                fmt = "level2"
        else:
            fmt = "unknown"
    return CASFile(data, fmt)


def save_cas(cas: CASFile | bytes, path: str | os.PathLike[str]) -> None:
    """Write CAS bytes to ``path``."""
    with open(path, "wb") as fh:
        fh.write(cas.data if isinstance(cas, CASFile) else cas)


def _pack_bits(bits: list[int]) -> bytes:
    out = bytearray()
    for i in range(0, len(bits) - 7, 8):
        value = 0
        for bit in bits[i:i + 8]:
            value = (value << 1) | bit
        out.append(value)
    return bytes(out)


def _slow_bits(data: bytes) -> list[tuple[int, int]]:
    """Byte stream -> FM edge gaps: (short pair gap, long bit gap)."""
    pair_gap, bit_gap, _ = SLOW_TIMING.get(500, SLOW_TIMING[500])
    del pair_gap, bit_gap
    bits: list[tuple[int, int]] = []
    for value in data:
        for shift in range(7, -1, -1):
            bits.append((True, (value >> shift) & 1))
    return bits


def _fast_payload(data: bytes) -> bytes:
    """Strip the 0x55 pilot + 0x7F marker from a fast CAS image."""
    if (len(data) >= M3_FAST_PILOT + 1 and
            data[:M3_FAST_PILOT] == bytes([CAS_PILOT] * M3_FAST_PILOT) and
            data[M3_FAST_PILOT] == CAS_7F):
        return data[M3_FAST_PILOT + 1:]
    return data


def _fast_bits(data: bytes) -> list[int]:
    """CAS payload -> 1500-baud bit stream (pilot + marker + 9-bit bytes)."""
    bits: list[int] = []
    for _ in range(M3_FAST_PILOT):
        for shift in range(7, -1, -1):
            bits.append((CAS_PILOT >> shift) & 1)
    for shift in range(7, -1, -1):
        bits.append((CAS_7F >> shift) & 1)
    for value in _fast_payload(data):
        bits.append(0)
        for shift in range(7, -1, -1):
            bits.append((value >> shift) & 1)
    return bits


def cas_to_edges(cas: CASFile | bytes, *, bit_rate: int = 500) -> list[Edge]:
    """CAS byte stream -> cassette edge timeline in machine T-states."""
    data = cas.data if isinstance(cas, CASFile) else cas
    edges: list[Edge] = []
    t = 0
    if bit_rate == 1500:
        for bit in _fast_bits(data):
            edges.append((t, 2))
            edges.append((t + (FAST_PAIR_GAP if bit else FAST_BIT_GAP), 1))
            t += FAST_CELL
        return edges
    if bit_rate not in SLOW_TIMING:
        raise ValueError(f"unsupported cassette bit rate: {bit_rate}")
    pair_gap, bit_gap, _ = SLOW_TIMING[bit_rate]
    for value in data:
        for shift in range(7, -1, -1):
            edges.append((t, 1))
            if (value >> shift) & 1:
                edges.append((t + pair_gap, 1))
            t += pair_gap + bit_gap if (value >> shift) & 1 else bit_gap
    return edges


def out_events_to_edges(events: list[Edge], *, normalize: bool = True
                        ) -> list[Edge]:
    """Capture ``(t, data)`` output events -> injection-ready edge timeline.

    The ROM's CSAVE emits a 1/2/0 triplet per pulse; only the leading ``1``
    carries information on the read side, and the existing CLOAD tests inject
    exactly those.  The fast format uses the full 2/1 sequence.
    """
    if not events:
        return []
    if any(d == 0 for _, d in events):
        # Slow CSAVE emits 1/2/0 triplets per pulse; the read side only
        # cares about the leading 1 transition (as in the ROM-driven tests).
        edges = [(t, 1) for (t, d) in events if d == 1]
    else:
        # The 1500-baud writer emits alternating 2 (fall) / 1 (rise) edges.
        edges = [(t, d) for (t, d) in events if d in (1, 2)]
    if normalize:
        t0 = edges[0][0]
        edges = [(t - t0, level) for t, level in edges]
    return edges


def edges_to_cas(edges: list[Edge], *, bit_rate: int = 500) -> CASFile:
    """Edge timeline -> CAS byte stream (inverse of :func:`cas_to_edges`)."""
    if not edges:
        return CASFile(b"")
    if bit_rate == 1500:
        bits: list[int] = []
        i = 0
        while i + 1 < len(edges):
            fall, rise = edges[i], edges[i + 1]
            if fall[1] == 2 and rise[1] == 1:
                bits.append(1 if rise[0] - fall[0] < FAST_THRESHOLD else 0)
                i += 2
            else:
                i += 1
        raw = _pack_bits(bits)
        pilot = raw[:M3_FAST_PILOT]
        rest = bits[(M3_FAST_PILOT + 1) * 8:]
        payload = bytearray()
        i = 0
        while i + 8 < len(rest) and rest[i] == 0:
            payload.append(_pack_bits(rest[i + 1:i + 9])[0])
            i += 9
        return CASFile(pilot + bytes((CAS_7F,)) + payload, "m3-fast")
    if bit_rate not in SLOW_TIMING:
        raise ValueError(f"unsupported cassette bit rate: {bit_rate}")
    threshold = SLOW_TIMING[bit_rate][2]
    pulses = [t for t, level in edges if level == 1]
    bits = []
    i = 0
    while i < len(pulses):
        if i + 1 < len(pulses) and pulses[i + 1] - pulses[i] < threshold:
            bits.append(1)
            i += 2
        else:
            bits.append(0)
            i += 1
    _, bit_gap, _ = SLOW_TIMING[bit_rate]
    leader = edges[0][0] // (8 * bit_gap)
    raw = bytes(leader) + _pack_bits(bits)
    fmt = "level1" if bit_rate == 250 else "level2"
    return CASFile(raw, fmt)


def edges_to_pcm(edges: list[Edge], *, cpu_hz: int, sample_rate: int,
                 amplitude: int, tail_samples: int = 0) -> bytes:
    """Render edges as 8-bit PCM samples; active high=1, low=2."""
    pcm = bytearray()
    last = 0x80
    end = 0
    next_high = True
    for when, level in edges:
        sample = int(round(when * sample_rate / cpu_hz))
        if sample > end:
            pcm.extend(bytes([last]) * (sample - end))
            end = sample
        if level == 2:
            last = 0x80 - amplitude
            next_high = True
        else:
            last = (0x80 + amplitude) if next_high else (0x80 - amplitude)
            next_high = not next_high
        pcm.append(last)
        end += 1
    pcm.extend(bytes([last]) * tail_samples)
    return bytes(pcm)


def pcm_to_edges(pcm: bytes, *, cpu_hz: int, sample_rate: int,
                 bit_rate: int) -> list[Edge]:
    """Recover edges from PCM; slow pulses are all reported as level 1."""
    centre = 0x80
    threshold = max(1, DEFAULT_WAV_AMPLITUDE // 4)
    state = centre
    edges: list[Edge] = []
    for i, byte in enumerate(pcm):
        if byte >= centre + threshold:
            level = 1
        elif byte <= centre - threshold:
            level = 2
        else:
            level = 0
        if level == 0 or level == state:
            continue
        state = level if level else centre
        t = int(round(i * cpu_hz / sample_rate))
        edges.append((t, 1 if bit_rate != 1500 else state))
    return edges


def edges_to_wav(edges: list[Edge], *, cpu_hz: int = MODEL1_CPU_HZ,
                 sample_rate: int = DEFAULT_WAV_RATE,
                 amplitude: int = DEFAULT_WAV_AMPLITUDE,
                 path: str | os.PathLike[str] | None = None) -> bytes:
    """Render a cassette edge timeline to mono 8-bit WAV bytes."""
    pcm = edges_to_pcm(edges, cpu_hz=cpu_hz, sample_rate=sample_rate,
                       amplitude=amplitude, tail_samples=sample_rate // 100)
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(1)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    data = out.getvalue()
    if path is not None:
        with open(path, "wb") as fh:
            fh.write(data)
    return data


def wav_to_edges(data: bytes, *, cpu_hz: int = MODEL1_CPU_HZ,
                 bit_rate: int = 500) -> WavData:
    """WAV bytes -> edge timeline in T-states."""
    with wave.open(io.BytesIO(data), "rb") as wav:
        if wav.getnchannels() != 1 or wav.getsampwidth() != 1:
            raise ValueError("cassette WAV must be mono 8-bit PCM")
        rate = wav.getframerate()
        pcm = wav.readframes(wav.getnframes())
    edges = pcm_to_edges(pcm, cpu_hz=cpu_hz, sample_rate=rate,
                         bit_rate=bit_rate)
    return WavData(edges, rate, DEFAULT_WAV_AMPLITUDE, bit_rate)


def pulses_to_wav(edges: list[Edge], **kwargs) -> bytes:
    """Compatibility alias for :func:`edges_to_wav`."""
    return edges_to_wav(edges, **kwargs)


def wav_bytes(wav_data: WavData, *, path: str | os.PathLike[str] | None = None
              ) -> bytes:
    """Serialize :class:`WavData` back to WAV bytes."""
    return edges_to_wav(wav_data.edges, cpu_hz=(
        MODEL1_CPU_HZ if wav_data.bit_rate != 1500 else MODEL3_CPU_HZ),
        sample_rate=wav_data.sample_rate, amplitude=wav_data.amplitude,
        path=path)


def encode_wav(cas: CASFile | bytes, *, bit_rate: int = 500,
               cpu_hz: int | None = None,
               sample_rate: int = DEFAULT_WAV_RATE,
               path: str | os.PathLike[str] | None = None) -> bytes:
    """CAS byte stream -> WAV bytes (optionally writing ``path``)."""
    if cpu_hz is None:
        cpu_hz = MODEL3_CPU_HZ if bit_rate == 1500 else MODEL1_CPU_HZ
    return edges_to_wav(cas_to_edges(cas, bit_rate=bit_rate), cpu_hz=cpu_hz,
                        sample_rate=sample_rate, path=path)


def load_wav(path: str | os.PathLike[str], *, cpu_hz: int | None = None,
             bit_rate: int = 500) -> WavFile:
    """Read a WAV, returning both its edge timeline and recovered CAS bytes."""
    if cpu_hz is None:
        cpu_hz = MODEL3_CPU_HZ if bit_rate == 1500 else MODEL1_CPU_HZ
    with open(path, "rb") as fh:
        wav = fh.read()
    decoded = wav_to_edges(wav, cpu_hz=cpu_hz, bit_rate=bit_rate)
    return WavFile(wav, edges_to_cas(decoded.edges, bit_rate=bit_rate),
                   bit_rate)


def save_wav(wav_data: WavData | bytes, path: str | os.PathLike[str]) -> None:
    """Write WAV bytes or a :class:`WavData` timeline to ``path``."""
    data = wav_bytes(wav_data) if isinstance(wav_data, WavData) else wav_data
    with open(path, "wb") as fh:
        fh.write(data)


def wav_to_transitions(wav_data: WavData | bytes, *, model: int = 1,
                       bit_rate: int = 500, cpu_hz: int | None = None,
                       t0: int = 0) -> list[Edge]:
    """WAV -> machine-specific ``in_transitions`` for a cassette port.

    ``model=1`` uses the Model I levels (1/0); ``model=3`` uses the Model III
    rise/fall levels (1/2).  ``t0`` is the T-state at which tape input starts
    (normally just after the ROM turns the motor on).
    """
    if model not in (1, 3):
        raise ValueError("model must be 1 or 3")
    if cpu_hz is None:
        cpu_hz = MODEL3_CPU_HZ if bit_rate == 1500 else MODEL1_CPU_HZ
    if isinstance(wav_data, WavData):
        edges = wav_data.edges
    else:
        edges = wav_to_edges(wav_data, cpu_hz=cpu_hz,
                             bit_rate=bit_rate).edges
    if model == 1 or bit_rate != 1500:
        return [(t0 + t, 1) for t, _ in edges]
    return [(t0 + t, level) for t, level in edges]
