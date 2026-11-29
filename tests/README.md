# Test and acceptance gates

Every `test_*.py` module is both a script and a pytest module. Its `check()`
helper prints a PASS/FAIL line **and raises on failure**, so a failing check
can no longer be hidden by collecting the module with pytest.

Canonical full gate:

```sh
python3 tools/run_all_tests.py
```

This runs every test module followed by `tools/run_m4_acceptance.py all`.
For a faster core loop, use `--no-m4-gate`; to run one module, use
`--only test_model4`. Set `PYTHONDONTWRITEBYTECODE=1` if you want to avoid
writing bytecode (the runner does this for you).

Pytest subset (**not** the equivalent gate):

```sh
python3 -m pytest -q tests
```

Pytest collects the script-style modules and their `check()` assertions, and
`tests/conftest.py` fails a test if older code appends to a module's `FAILURES`
list without calling `check()`. It does **not** run
`tools/run_m4_acceptance.py all`, so the Model 4 compatibility gate is only
covered by the canonical runner above.

Optional external oracles:

```sh
MODEL2_TRSDOS_DISK=/path/to/trsdos-2.0b.dmk python3 tools/run_all_tests.py
python3 tools/zex_runner.py /path/to/zexdoc.com
python3 tools/zex_runner.py /path/to/zexall.com 1000000 --save checkpoint.trs80
python3 tools/zex_runner.py /path/to/zexall.com --load checkpoint.trs80
```

ZEX runs now exit 0 only on an explicit error-free success marker and warm
boot; step-limit checkpoints exit 1 to make "incomplete" distinct from "pass".
