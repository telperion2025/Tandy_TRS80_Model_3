# TRS-80 Model III — Port and Bit Reference

Extracted verbatim in substance from the *Model III Technical Reference Manual* (1981, Tandy, Cat. No. 26-2109), archive.org item `Model_III_Technical_Reference_Manual_1981_Tandy` (djvu full text). Page numbers per the manual. This file closes the [TBD] blockers in `design-spec.md` §3 and §7.

> **Stage 1 corrections** (verified against actual Rev C ROM behaviour on the
> emulator, 2026-11): see "Stage 1 hardware corrections" at the end —
> interrupt-status port 0xE0 reads are **active low**, and keyboard row reads
> return pressed keys as **set bits**. Those findings override the manual's
> wording where noted.

## Memory map (p. 14)

| Range | Contents | Size |
|---|---|---|
| `0x0000–0x1FFF` | ROM A (part 8041364) | 8K |
| `0x2000–0x2FFF` | ROM B (part 8040332) | 4K |
| `0x3000–0x37FF` | ROM C (part 8040316B) | 2K (minus the two deleted addresses below) |
| `0x37E8` | Line-printer status (read); memory-mapped alias of port `0xF8` | 2 bytes (`0x37E8`/`0x37E9` are deleted from the ROMC* strobe) |
| `0x3800–0x3BFF` | Keyboard (KYBD* strobe) | 1K |
| `0x3C00–0x3FFF` | Video RAM (VID* strobe) | 1K |
| `0x4000–0x7FFF` | RAM | 16K |
| `0x8000–0xBFFF` | RAM | 16K |
| `0xC000–0xFFFF` | RAM | 16K |

Total ROM = 14K (8K + 4K + 2K).

4K machines: only the first RAM row is populated (jumper U-T, N-P, GG-FF); 16K machines use jumpers S-T, R-P, EE-FF (p. 18).

## I/O ports (pp. 15, 20–22, 45, 59)

| Port | R/W | Name | Function |
|---|---|---|---|
| `0xE0` | R | RDINTSTATUS* | Interrupt status (see bits) |
| `0xE0` | W | WRINTMASKREG* | Interrupt mask (see bits) |
| `0xE4` | R | RDNMISTATUS* | Bit 7 FDC INT req (0=true), bit 6 Motor Time Out, bit 5 front-panel reset |
| `0xE4` | W | WRNMIMASKREG* | Bit 7 ENINTRQ (FDC interrupt → NMI), bit 6 ENDRQ (Motor Time Out → NMI) |
| `0xE8–0xEB` | R | RS232IN* | 0xE8 modem status; 0xEA UART status; 0xEB UART receive holding reg |
| `0xE8–0xEB` | W | RS232OUT* | 0xE8 UART master reset; 0xE9 baud-rate load; 0xEA UART/modem control; 0xEB transmit holding reg |
| `0xEC` | R | RTCIN* | Clear Real-Time-Clock interrupt |
| `0xEC` | W | MOD OUT | Machine-mode bits (see bits) |
| `0xF0–0xF3` | R | DISKIN* | 0xF0 status, 0xF1 track, 0xF2 sector, 0xF3 data |
| `0xF0–0xF3` | W | DISKOUT* | 0xF0 command, 0xF1 track, 0xF2 sector, 0xF3 data |
| `0xF4` | W | DRVSEL* | Drive/density control (see bits) |
| `0xF8` | R | LPIN* | Line-printer status: bit 7 BUSY, bit 6 OUTPAPER, bit 5 UNIT SELECT, bit 4 FAULT |
| `0xF8` | W | LPOUT* | Line-printer data byte |
| `0xFF` | R | CASIN* | Bit 7 = 500-baud cassette bit; bit 0 = 1500-baud cassette bit; bits 5–1 mirror DISWAIT/ENEXTIO/ENALTSET/MODSEL/CASMOTORON. **Reading 0xFF clears 1500-baud cassette interrupts** |
| `0xFF` | W | CASOUT* | Bit 1 = cassette output level; bit 0 = cassette output level |

Note: there is **no port 0xFE** on the Model III. Keyboard reads use memory address `0x3800–0x3BFF` only (an 8×8 matrix strobed by KYBD*; addresses feed the key rows, open-collector driven, CMOS received) (p. 17).

### Interrupt status (0xE0 read) — manual wording: 1 = interrupting (p. 21); see correction: actually active LOW

- Bit 6: RS-232 error int; bit 5: RS-232 receive; bit 4: RS-232 transmit; bit 3: I/O Bus int; bit 2: RTC int; bit 1: cassette 1500-baud falling-edge int; bit 0: cassette 1500-baud rising-edge int.

### Interrupt mask (0xE0 write)

- Bit 6 ENERRORINT, bit 5 ENRCVINT, bit 4 ENXMITINT (RS-232), bit 3 ENIOBUSINT, bit 2 ENRTC, bit 1 ENCASINTF (falling edge), bit 0 ENCASINTR (rising edge). **Only one cassette-edge latch enabled at a time** (p. 17).

### MOD OUT (0xEC write)

- Bit 5 DISWAIT (raw latch name; 0 = no video waits, 1 = waits enabled), bit 4 ENEXTIO (external I/O bus), bit 3 ENALTSET (alternate character set), bit 2 MODSEL (1 = 32-char mode, 0 = 64-char), bit 1 CASMOTORON (cassette motor relay). The name suggests "disable", but the TRM bit definition and trs80gp's Model III bus trace both make 1 the enabled state. [C]

### DRVSEL (0xF4 write)

- Bit 7 FM*/MFM density (0 = single), bit 6 WSGEN wait states, bit 5 write precompensation, bit 4 side select, bits 3–0 drive select 4/3/2/1.

## Real-Time Clock interrupt (p. 18)

VDRV is divided by 2 (LS74 U83) and latched: gives a **30 Hz (60 Hz machines) or 25 Hz (50 Hz machines)** maskable INT to the CPU. Latched; read status via the RDINTSTATUS*-strobed U84; cleared by strobing RTCIN* (read of 0xEC).

## NMI logic (p. 45)

NMI on the expansion/disk path only: programmed via port `0xE4` — bit 7 FDC interrupt request, bit 6 Motor Time Out. Status read back on 0xE4 (active low, 0 = true). Front-panel reset also reported (bit 5, 0 = true).

## Video (pp. 15–17)

- Master oscillator 10.1376 MHz; CHAIN 633.6 kHz; LATCH = SHIFT/8; 8 scan lines dot-active per character, **12 scan lines per character block**.
- HDRV 15.840 kHz, 80 characters per line (64 displayed, 16 blanked). Line count modulo 12; row counter modulo 22 (60 Hz) or 26 (50 Hz), jumper-selectable.
- Graphics: bit 7 set and bit 6 clear = graphics cell (2×3 blocks). ENALTSET gates the alternate (lowercase-ish) 128-character set vs standard 64.
- **Wait logic**: CPU is forced to WAIT on video-RAM access unless BLANK* (horizontal retrace, vertical retrace, or the last 4 scan lines of each character block). The raw port `0xEC` bit 5 latches the wait generator's enable (0 = disabled, 1 = enabled) despite the DISWAIT name. The emulator fits the horizontal/vertical retrace gates to trs80gp 2.5.8 bus traces; character-generator blank lines are not separately gated. This is the Model III's fix for Model I "hashing" and MUST be emulated for timing-sensitive software. [C]
- 32-char mode is MODSEL (port 0xEC bit 2) — character-width doubling, not a second video layout.

## Cassette (pp. 17–18)

- Two independent circuits: 500 baud and 1500 baud.
- 1500 baud: squarewave output varying **1320 Hz (data 01H) to 2680 Hz (data 02H)**; data 00H gives 0.4V, 01H gives 0.8V. Input: zero-crossing detector, 50 mV threshold, rising/falling-edge flip-flops feeding the two cassette interrupt latches (cleared by CASIN* i.e. reading 0xFF).
- 500 baud: 250 µs output pulse; Model I-compatible read circuitry (active filter + full-wave rectifier + 0.5 V fixed threshold comparator).

## Printer (p. 18)

Status lines fully buffered (LS244 U95); general-purpose 8-bit parallel port possible. Data latched LS273 U94, one-shot strobe.

## Stage 1 hardware corrections (verified against Rev C ROM, 2026-11)

Emulator-verified findings that correct or sharpen the manual text above.
Confidence marks: [C] = confirmed by ROM disassembly + emulator run; [S] =
strong inference, hardware confirmation pending.

1. **Interrupt status (0xE0 read) is ACTIVE LOW** [C]. The ROM's interrupt
   dispatcher POLL at `0x35C2` does `in a,(0E0h) / rra / jp nc,handler` —
   it dispatches on *clear* bits, and an idle (no-interrupt) machine reads
   `0xFF`. The manual's p. 21 "1 = interrupting" wording describes the
   latch inputs, not the buffered read-back. Emulator: bus returns
   `0xFF ^ (irq_status & 0x7F)`; the mask register stays active-high
   internally and INT = `bool(irq_status & irq_mask)`.

2. **Keyboard row reads: pressed = SET bit** [S]. The Model III reads the
   matrix through an inverting buffer, so a held key reads back as a set
   bit (idle rows read `0x00`, not `0xFF`). Proven end-to-end by the ROM
   scan/decode (KLOOP1 at `0x33BF`, change-detect via the per-row rollover
   table at `0x4036`, KEYDWN debounce+decode at `0x33F8`, key-code table at
   `0x3045+`) working against this polarity for every tested key.

3. **`0x37E8`/`0x37E9` read `0xFF` with no printer** [C]. They are the
   deleted-address printer aliases (port 0xF8); with no printer attached
   the lines float high. The rest of ROM C `0x37EA–0x37FF` reads as normal
   ROM bytes (the `Cass?` message lives at `0x37F6`), *not* as RAM.

4. **With no FDC fitted, `0xF0–0xF3` read `0xFF` (floating bus)** [C]. The
   cold-boot probe at `0x3492` (`in a,(F0h) / inc a / jp z,CASMSG`) then
   falls through to the `Cass?` prompt, exactly as a diskless machine.
   Stage 4 fits the WD1793 only when requested; see below.

## Stage 2 hardware corrections: cassette ports (verified 2026-11-27)

Findings from the working CSAVE→CLOAD round trip in this emulator
(`machine/cassette3.py`, `tests/test_stage2_cassette.py`), cross-read
against xtrs `trs_io.c` and the Rev C ROM source (kiwisincebirth
MDL3LEV2.Z80, byte-identical to our ROM). [C] throughout.

5. **CSAVE defaults to the FAST (1500-baud) writer** [C]. `CASDCB` at
   `0x4211` powers up as `$03`; `SWTC1` at `0x0253` picks the fast
   vector when it is non-zero. The old "CSAVE = 500 baud" assumption is
   only true if the baud flag is explicitly cleared.

6. **Fast write law** (BITOUT `0x3335` / BIT0 `0x333E`) [C]. Each bit =
   one data-2 then data-1 pair on port 0xFF (0xFC-0xFF all decode), MSB
   first: a 1-bit uses delays `DE=$1217` (measured 2→1 gap 378-381 T),
   a 0-bit `DE=$2B2F` (≈765 T). Each payload byte is prefixed by a 0
   START bit (DATAW `0x32BA`). Header (SYNCW `0x329B`): 256 × `0x55`
   pilot then the `0x7F` fast marker, WITHOUT start bits — **the A5
   sync is only the SLOW 500-baud format's marker** (SYNCW loads `$A5`
   and jumps to EXITH without writing it; the fast CLOAD search FDSYNC
   looks for `0x7F`).

7. **Cassette port read-back** (IN 0xFF) [C]. `(mode latch & 0x7E) |
   flipflop<<7 | 1500-state bit 0`, where bit 0 is the zero-crossing
   state (xtrs `cassette_lastnonzero == 1`). The mode mirror means the
   motor bit (0x02) reads back — idle with the motor on reads 0x02.

8. **The 1500-baud read is INTERRUPT-driven** [C]. SYNCR `0x32DA` writes
   mask `0x01` (cassette rise, latch bit 0); the RST 38H dispatch routes
   the active-low status bit to RCASIN `0x3365` (E=1) / FCASIN `0x3369`
   (E=0), whose CASINT reads IN 0xFF bit 0, compares against the
   expected edge, and unwinds SEEK (`0x3350`) with the pulse width in
   C. Consequence for emulators: tape transitions must be delivered by
   the scheduler between instructions (not lazily at IN time as the
   Model I's polled 500-baud read allows).

9. **Keyboard SHIFT table (regression fix)** [C]. Empirically recovered
   from the Rev C ROM: `"` is **SHIFT+2** (not SHIFT+@ — SHIFT+@ is a
   backtick), `'` is SHIFT+7, `*` SHIFT+:, `+` SHIFT+;, `?` SHIFT+/,
   `` ` `` SHIFT+@. `machine/model3.py` KEYBOARD_SHIFTED corrected
   accordingly; the old two-entry guess typed a backtick for `"` and
   CSAVE answered `?SN Error`.

## Stage 2 hardware corrections: the SLOW 500-baud format (verified 2026-11-27)

10. **The boot `Cass?` prompt sets the baud rate** [C]. CPRMPT `0x37B5`:
    at the prompt, ENTER or 'H' selects High speed (1500), **'L' selects
    Low speed (500)** -- `CASDCB` at `0x4211` is written there, not by
    any BASIC statement. Our earlier fast-format captures all used the
    ENTER path, which is why they were 1500 baud.

11. **The slow write law is the Model I's** [C]. WSYNC `0x325E` writes a
    leader of **83** × 0x00 (not 255 -- `ld b,83`) and then a REAL 0xA5
    sync byte (unlike the fast format, where SYNCW never writes the A5).
    WDATA `0x3241` per byte: 8 bits MSB first, NO start bit; one CTPULS
    `0x31A5` per 0 bit (data 1 → 2 → 0, half-pulses ~189-203 T at the
    `ld b,$0D` delay), two back-to-back per 1 bit (pair gap ~1632 T);
    the 0-bit inter-bit delay is BYT2's `ld b,$9A` (~3669-3778 T).
    Measured cycle-exact in this emulator.

12. **The slow read is the Model I's polled CTBIT** [C]. CTBIT `0x3220`:
    poll IN 0xFF bit 7 (the flipflop -- no interrupts involved), delay
    `b=$6E`, CTSTAT (constant-level OUT 0 resets the flipflop), delay
    `b=$98`, IN again: a second pulse in the window = 1. Consequence:
    the scheduler-driven transition delivery that the 1500-baud read
    requires also serves the polled 500-baud read unchanged -- the same
    Cassette3 object handles both. Verified with the full CSAVE → decode
    → CLOAD round trip at 500 baud (`tests/test_stage2_cassette.py slow`).

## Stage 4 hardware corrections: FDC and NMI (verified 2026-11-28)

Findings from the real Rev C ROM boot into a synthetic JV3 disk
(`machine/fdc.py`, `machine/disk.py`, `machine/minidos.py`,
`tests/test_stage4_floppy.py`). [C] = confirmed by ROM disassembly plus
emulator run; [S] = strong inference from the WD1793 data sheet/format docs.

13. **Disk hardware is opt-in** [C]. `Model3(rom, fdc=True)` or
    `mount_disk(drive, image)` fits the controller. With no controller the
    FDC window floats high as above; the Stage 1/2/3 boot path is unchanged.

14. **FDC clock and status law** [C/S]. The 1 MHz FDC clock is advanced by
    `tstates / 2.0275` from `Model3.step()`. Type I status bit 2 is TRACK
    ZERO and bit 1 is INDEX; for Type II/III bit 2 is LOST DATA and bit 1 is
    DRQ. The post-boot read checks `status & 0x1C == 0` precisely because
    those meanings change.

15. **INTRQ → NMI is a one-shot edge** [C]. Writing `0xE4` bit 7 enables the
    FDC source; a low-to-high INTRQ edge latches `nmi_pending`, which the
    scheduler consumes before the next instruction. Reading `0xF0`
    acknowledges INTRQ, so `0xE4` bit 7 then reads 1 again (active low).
    Writing `0xE4` first clears any stale pending edge, then re-latches one
    only if an enabled source is still asserted. Bit 6 enables the FDC
    motor-timeout source; the FDC watchdog now drives it and reports it on
    the active-low `0xE4` read.

16. **Boot-sector law** [C]. The ROM selects drive 0/MFM with `0xF4 = 0x81`,
    issues Restore (`0x0B`), waits five index pulses, sets the `0x4049`
    vector to `JP 0x3502`, enables the NMI with `0xE4 = 0x80`, sets sector
    register 1 and issues `0x80` Read Sector. The two `INI`s per loop at
    `0x34F7` need the Z80 `C` register (core bug fixed in Stage 4). The
    completion handler rewinds `0x4049` to `RETN`, reads `0xF0` to ack, then
    jumps to `0x4300`.

17. **JV3 is the native double-density container** [S]. `.DSK` alone is not
    a format: JV1, JV3 and DMK are distinguished by their bytes. JV3 has
    2901 three-byte headers (`track`, `sector`, `flags`) and a writeprot
    byte at `0x8703`; flag bits give density (`0x80`), DAM (`0x60`), side
    (`0x10`), CRC error (`0x08`) and IBM size code (`0x03`). Data blocks are
    packed after `0x8704` in physical sector order and may end after the
    last used sector. Formatting rebuilds the file (offsets shift), and the
    fingerprint validates every header instead of a sparse sample.
    Preserved DOS images are committed as development references under
    `NOTICE` and `disks/README.md`; the synthetic boot path does not need
    them.

18. **Command bits and byte-time watchdog** [C per WD1793 data sheet]. Type II
    decodes `m` (multiple records), `S`/`C` (side compare) and `E` (15 ms
    settle); Type III uses `E` only, and Type IV bit 3 is the immediate-
    interrupt flag, not the Type I head-load bit. A Write Track stream is
    committed when Force Interrupt terminates it. DRQ must be serviced
    within 1024 FDC cycles or LOST DATA is latched. Type I INDEX is gated on
    a spinning motor, and an FM `0xFA` sector reports deleted DAM.

19. **INI/IND and OUTI/OUTD flags** [C]. The boot loader's `INI` pair at
    `0x34F7` needs `C` as the port low byte; its undocumented flags are now
    `N = bit 7` of the transferred byte and `PV = parity((sum & 7) ^ B)`,
    with S/Z/Y/X from decremented B. This replaces the earlier always-N
    approximation and keeps the real-ROM boot path intact.

20. **Two committed bootable containers** [C]. `disks/minidos-jv3.dsk` and
    `disks/minidos-dmk.dsk` carry the same clean boot sector in double
    density; the DMK IDAM pointers set bit 15 for MFM. Both boot through the
    real ROM. DMK `format_track()`/`write_sector()` now write through a
    memoryview so the bytes survive `to_bytes()` (bytearray slices were
    copies, so earlier generated DMK files reloaded with zero sectors).
