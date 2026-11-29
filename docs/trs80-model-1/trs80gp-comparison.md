# trs80gp golden-bus-trace comparison (2026-11-28)

External oracle: **trs80gp 2.5.8** (macOS universal binary from `48k.ca`).

## Method

Two Level II bus traces were captured in batch mode:

```sh
# boot/idle trace (no keyboard input)
trs80gp -batch -m1 -dx -trace -id 60 -ix

# typed trace: boot to READY, then PRINT 9 + ENTER
trs80gp -batch -m1 -dx -trace -id 60 -i 'PRINT 9\r' -id 60 -ix
```

`-dx` is mandatory here: without it trs80gp inserts a TRS-DOS boot disk and
the WD1771 status window at `0x37EC` changes the boot branch. The repository
models a diskless Model I, so that configuration is not comparable.

Each bus-trace line has the T-state at instruction start, the PC, and the
disassembly. Only the `(T, PC)` pairs are needed for the comparison, because
both machines execute the same ROM bytes. The local instruction trace was
produced with the same `tools.timing_log` helpers used for the deterministic
golden file; `tools/compare_trs80gp_trace.py` reproduces the whole check from
the two trace files:

```sh
python3 -m tools.compare_trs80gp_trace BOOT_TRACE INPUT_TRACE
```

## Results

- **Boot/idle path**: 227,651 consecutive instructions match trs80gp exactly
  in both PC sequence and T-state, from reset through T=1,799,993. This covers
  the internal golden milestone `ready` at T=1,433,764 and the whole ROM
  initialisation/READY loop.
- **Typed sequence**: the trace contains eight entries into the Level II
  keyboard-character handler at `0x05E3` (the seven characters of `PRINT 9`
  plus ENTER). Each aligned block matches in PC sequence and relative
  T-states for 180–183 instructions (`P`, `R`, `I`, `N`, `T`, SPACE, `9`) and
  682 instructions after ENTER. No T-state mismatch was found in any aligned
  block. Absolute T-states differ because `-i` injects all keys back-to-back
  while the golden harness holds each matrix key for three frames and gaps
  two frames; the comparison therefore uses relative deltas per block.
- The local golden milestones are unchanged: `ready` T=1,433,764, `print9`
  T=2,587,046, `print9_ready` T=2,635,230 (Level II).

## Targeted R-register probe

The bus trace contains no `LD A,R`, so the old `+2 per instruction` R
approximation was checked separately with `tools/r_register_probe.py`:

```sh
python3 -m tools.r_register_probe /path/to/trs80gp
```

A 12 KB test ROM writes 0 to R (`LD R,A`), runs a sequence, reads R back
(`LD A,R`), and exits with the value in BC through trs80gp's port `0x47`
batch hook. The same bytes run through this repository's core, so every
case has an exact reference.

Results (including the two opcode-byte fetches of the `ED 5F` readback):

- plain instructions: **+1 per instruction**;
- `DD`/`FD`/`CB`/`ED` prefixes and `DDCB`/`FDCB`: **+2**
  (prefix byte + opcode byte);
- `LDIR` and friends: **+2 per iteration** (the two opcode bytes are
  re-fetched each time).

That disproved the `+2 per instruction` approximation. `z80/core.py` now
bumps R once per opcode-byte (M1) fetch, and block-repeat handlers extend
that per iteration. The probe also confirmed the `ED 47/4F/57/5F` mapping
(`LD I,A` / `LD R,A` / `LD A,I` / `LD A,R`), which was wrong in the core.
`tests/test_z80_core.py` locks both behaviours down.

## BIT X/Y probe

`tools/bit_flags_probe.py` runs 64 tiny ROM programs through trs80gp and the
local core: each sets WZ with a known instruction, executes BIT, pushes AF,
pops BC, and exits with F in BC via the port 0x47 hook. All 64 cases match:

- register BIT (`BIT n,r`) copies X/Y from the operand byte's bits 5/3;
- `BIT n,(HL)` copies them from **WZ/MEMPTR bits 13/11**, not the tested byte
  — `LD A,(nn)`, `LD (nn),A`, `LD A,(BC)`, `LD (BC),A`, `ADD/ADC/SBC HL` all
  update WZ as expected;
- `BIT n,(IX+d)`/`BIT n,(IY+d)` set WZ to the effective address first;
- conditional/unconditional `JP`, `CALL`, `JR`, `RET`, `RST` and repeating
  `LDI`/`CPI` variants set WZ to the destination (`PC+1` for repeats);
- trs80gp leaves WZ **unchanged** for non-repeating `LDI`/`CPI` families and
  for every IN/OUT form. Published real-silicon MEMPTR tables differ here,
  but BIT readback is the authority for this emulator.

## What remains open

The bus trace validates instruction timing for the real Level II ROM boot and
the `PRINT 9` path: there is no cycle drift against trs80gp in that path.

Model III video wait states are untouched by these Model I traces; they are
now cycle-driven in the Model III bus and tested by `tests/test_video_timing.py`.
HALT dwell and interrupt/NMI acceptance are now covered by targeted R
increment regressions in `tests/test_z80_core.py`; they are locally certified
though not re-run against a trs80gp readback probe.
