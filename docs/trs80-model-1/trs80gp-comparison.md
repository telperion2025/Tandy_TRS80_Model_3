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

## What this does and does not settle

The trace validates instruction timing for the real Level II ROM boot and the
`PRINT 9` path: there is no cycle drift against trs80gp in that path.

It does **not** exercise the two documented CPU approximations:

- `LD A,R` never appears in this trace, so the `+2` R-register increment is
  not observable here.
- no `BIT` instruction appears, so `BIT n,(HL)` X/Y flags are not observable
  here either.

Model III video wait states are likewise untouched by this Model I trace and
remain a flat `+6` T penalty. Those three items still need targeted tests;
this comparison does not justify changing them.
