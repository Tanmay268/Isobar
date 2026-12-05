"""Demand elasticity estimator tests."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from isobar.elasticity import (
    estimate_demand_elasticity,
    load_demand_csv,
    synthetic_demand,
)
from isobar.errors import InputError


def test_recovers_known_elasticity_with_outliers() -> None:
    p, q = synthetic_demand(400, elasticity=-1.7, seed=3)
    res = estimate_demand_elasticity(p, q, n_bootstrap=500, seed=1)
    assert res.ci_low < -1.7 < res.ci_high
    assert abs(res.elasticity + 1.7) < 0.35
    assert res.kind == "statistical estimate"


def test_robust_to_gross_outliers_compared_with_ols() -> None:
    p, q = synthetic_demand(300, elasticity=-2.0, seed=8, outlier_fraction=0.0)
    q = q.copy()
    q[:5] *= 500.0  # five gross outliers
    robust = estimate_demand_elasticity(p, q, n_bootstrap=50).elasticity
    ols = float(np.polyfit(np.log(p), np.log(q), 1)[0])
    assert abs(robust + 2.0) < abs(ols + 2.0)


def test_confidence_interval_coverage_near_nominal() -> None:
    covered = 0
    sims = 300
    for s in range(sims):
        p, q = synthetic_demand(200, elasticity=-1.2, seed=1000 + s)
        r = estimate_demand_elasticity(p, q, n_bootstrap=300, seed=s)
        covered += r.ci_low <= -1.2 <= r.ci_high
    assert 0.90 <= covered / sims <= 0.995, covered / sims


def test_same_seed_same_answer() -> None:
    p, q = synthetic_demand(100, -1.0, 5)
    a = estimate_demand_elasticity(p, q, n_bootstrap=200, seed=9)
    b = estimate_demand_elasticity(p, q, n_bootstrap=200, seed=9)
    assert a == b


@pytest.mark.parametrize(
    "p,q,needle",
    [
        (np.ones(10), np.arange(1.0, 11.0), "all prices are equal"),
        (np.arange(1.0, 11.0), -np.arange(1.0, 11.0), "positive"),
        (np.arange(1.0, 4.0), np.arange(1.0, 4.0), "at least"),
        (np.array([1.0] * 9 + [np.nan]), np.ones(10), "finite"),
    ],
)
def test_bad_input_raises_typed_errors(p: np.ndarray, q: np.ndarray, needle: str) -> None:
    with pytest.raises(InputError, match=needle):
        estimate_demand_elasticity(p, q, n_bootstrap=10)


def test_load_demand_csv(tmp_path: Path) -> None:
    f = tmp_path / "d.csv"
    f.write_text("Px;Qty\n100;10\n101;9.5\n99;10.5\n")
    p, q = load_demand_csv(f)
    assert p.tolist() == [100.0, 101.0, 99.0] and q[0] == 10.0
    f.write_text("a,b\n1,2\n")
    with pytest.raises(InputError):
        load_demand_csv(f)
