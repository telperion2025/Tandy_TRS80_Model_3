# Milestone status matrix

This is the concise companion to the detailed design specs. A milestone is
called complete only for the curated scope and evidence listed here; broader
hardware fidelity is explicitly out of scope.

| Machine / milestone | Status | Evidence |
| --- | --- | --- |
| Z80 core (Stage 0) | Complete | `tests/test_z80_core.py` (pytest-collected), ZEXDOC/ZEXALL historical full pass via `tools/zex_runner.py` |
| Model III boot + BASIC (Stage 1) | Complete | real Rev C ROM to `READY`; `tests/test_stage1_boot.py` |
| Model III cassette (Stage 2) | Complete | 500/1500 baud CSAVE → CLOAD → LIST; `tests/test_stage2_cassette.py` |
| Model III BASIC regressions (Stage 3) | Complete | `tests/test_stage3_basic.py` |
| Model III floppy (Stage 4) | Complete | WD1793, synthetic MINIDOS boot; `tests/test_stage4_floppy.py` |
| Model III polish (Stage 5) | Complete | CAS/WAV, MODSEL, save states; `tests/test_stage5_media.py`, `tests/test_stage5_polish.py` |
| Model I (M1-1 … M1-4) | Complete for base machine + optional EI | real Level I/II ROMs, TRSDOS 2.3 boot + `DIR`; `tests/test_model1_*.py` |
| Model II (M2-1/M2-2 v2 scope) | Complete for curated scope | synthetic ROM/disk handoff, DMA/CTC/FDC/keyboard/video checks; preserved TRSDOS 2.0b opt-in via `MODEL2_TRSDOS_DISK` |
| Model 4 compatibility (M4-1) | Complete | preserved Model 4 ROM to `READY`; `tools/run_m4_acceptance.py all` |
| Model 4 native mode (M4-2) | Complete | FAST clock, 80×24, MODSEL; `tests/test_model4.py` |
| Model 4 DOS/CP/M (M4-3/M4-4) | Complete for curated disks | TRSDOS 6 / LS-DOS 6.3, CP/M 3 `DIR`/`DATE.COM`, Montezuma CP/M 2.2; `tests/test_model4.py` |
| Frontends (Stage 6) | Complete | one `FrontendController`, Tk and curses frontends; `tests/test_stage6_frontend.py`, `tests/test_model2_frontend.py`, `tests/test_curses_frontend.py` |
| Save states | Complete | strict JSON/base64 documents, WZ/MEMPTR, content-hashed media; `tests/test_save_state_security.py` |

Run everything with:

```sh
python3 tools/run_all_tests.py
MODEL2_TRSDOS_DISK=/path/to/trsdos-2.0b.dmk python3 tools/run_all_tests.py
python3 -m pytest -q tests   # collection subset only; does not run the M4 gate
```

See the main README for scope exclusions and `NOTICE` for preserved-asset
provenance.
