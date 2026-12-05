"""Invariant I8: the reported error bound is never smaller than the error against the oracle."""

from __future__ import annotations

import pytest

from isobar.verify import validate_bound


def test_bound_sound_on_random_bonds_across_yield_bands() -> None:
    report = validate_bound(3600, seed=11, workers=1, per_bond=6, chunk_bonds=150)
    assert report.compared > 3000
    assert report.violations == 0, report
    # The bound must be informative: the largest observed error uses a good share of it.
    assert report.max_ratio < 0.8
    assert report.median_ratio < 0.2


@pytest.mark.slow
def test_bound_sound_two_million_comparisons() -> None:
    import os

    report = validate_bound(2_000_000, seed=2026, workers=max(1, (os.cpu_count() or 2) - 1))
    assert report.compared >= 1_900_000
    assert report.violations == 0, report
