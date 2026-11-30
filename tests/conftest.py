"""Shared pytest guard for the script-style acceptance suites.

The historical suites report through a module-level ``FAILURES`` list and a
``check()`` helper.  The helpers now also raise immediately, but this fixture
keeps the guard honest for any older test that still appends directly without
calling ``check()``.  It makes ``python3 -m pytest -q tests`` equivalent to the
canonical gate for test-module failure detection only; it does not run the
separate Model 4 acceptance gate.
"""
from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def _no_silent_failures(request):
    failures = getattr(request.module, "FAILURES", None)
    if failures is not None:
        failures.clear()
    yield
    if failures:
        pytest.fail("; ".join(str(item) for item in failures))
