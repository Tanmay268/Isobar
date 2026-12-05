"""Schedule parity with QuantLib across the convention matrix."""

from __future__ import annotations

from tests.conformance.generate import run_matrix


def test_schedule_matrix_has_no_failures() -> None:
    rows = run_matrix(trials=15)
    failing = [r for r in rows if r.total != r.passed]
    assert not failing, failing[:5]
    assert sum(r.total for r in rows) > 1500
