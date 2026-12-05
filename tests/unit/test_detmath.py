"""Accuracy of the deterministic exp and log1p, measured against mpmath."""

from __future__ import annotations

import numpy as np
import pytest
from mpmath import mp, mpf

from isobar import detmath

mp.prec = 200
RNG = np.random.default_rng(99)


def _ulp_error(got: float, want: "mp.mpf") -> float:
    ulp = np.spacing(np.float64(abs(float(want))))
    return float(abs(mpf(got) - want) / mpf(float(ulp)))


def _max_ulp_exp(xs: np.ndarray) -> float:
    got = detmath.exp(xs)
    return max(_ulp_error(float(g), mp.exp(mpf(float(x)))) for g, x in zip(got, xs, strict=True))


def _max_ulp_log1p(zs: np.ndarray) -> float:
    got = detmath.log1p(zs)
    return max(_ulp_error(float(g), mp.log1p(mpf(float(z)))) for g, z in zip(got, zs, strict=True))


def test_exp_accuracy_typical_range() -> None:
    xs = RNG.uniform(-60, 5, size=20_000)
    assert _max_ulp_exp(xs) < 2.0


def test_exp_accuracy_wide_range() -> None:
    xs = RNG.uniform(-700, 700, size=5_000)
    assert _max_ulp_exp(xs) < 2.0


def test_exp_small_arguments() -> None:
    xs = RNG.uniform(-1e-3, 1e-3, size=5_000)
    assert _max_ulp_exp(xs) < 2.0


def test_exp_exact_points() -> None:
    assert float(detmath.exp(0.0)) == 1.0
    assert float(detmath.exp(-800.0)) < 1e-300
    assert np.isfinite(detmath.exp(1000.0))


def test_log1p_accuracy_domain_of_pricing() -> None:
    zs = RNG.uniform(-0.5, 2.0, size=20_000)
    assert _max_ulp_log1p(zs) < 4.0


def test_log1p_tiny_and_large() -> None:
    assert _max_ulp_log1p(RNG.uniform(-1e-9, 1e-9, size=3000)) < 4.0
    assert _max_ulp_log1p(10 ** RNG.uniform(0, 6, size=3000)) < 4.0


def test_log1p_zero() -> None:
    assert float(detmath.log1p(0.0)) == 0.0


def test_results_independent_of_array_shape_and_position() -> None:
    xs = RNG.uniform(-30, 3, size=1000)
    a = detmath.exp(xs)
    b = np.concatenate([detmath.exp(xs[:333]), detmath.exp(xs[333:])])
    c = detmath.exp(xs[::-1])[::-1]
    assert a.tobytes() == b.tobytes() == c.tobytes()


@pytest.mark.parametrize("n", [1, 2, 3, 7, 8, 9, 15, 16, 17, 31, 33])
def test_no_simd_tail_effect(n: int) -> None:
    base = RNG.uniform(-30, 3, size=64)
    full = detmath.exp(base)
    part = detmath.exp(base[:n])
    assert full[:n].tobytes() == part.tobytes()
