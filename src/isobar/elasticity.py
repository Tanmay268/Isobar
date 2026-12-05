"""Demand elasticity: a statistical estimate, kept apart from the certified price outputs.

The model is ln(Q) = a + e * ln(P) + noise, where e is the elasticity of the quantity demanded
with respect to price. The estimate uses Huber regression (robust to outliers) and a percentile
bootstrap for the confidence interval. Results depend on the sample, so they are reported with an
interval and are never mixed with the error-bounded price outputs. The estimator uses NumPy
reductions, so it is repeatable for a pinned NumPy version but is outside the cross-platform
determinism guarantee of the pricing path.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from isobar import detmath
from isobar.adapters import normalize_name
from isobar.errors import InputError

F64 = NDArray[np.float64]

HUBER_C = 1.345
MIN_SAMPLES = 8

_PRICE_NAMES = ("price", "px", "p", "clean_price", "trade_price", "quote")
_QTY_NAMES = ("quantity", "qty", "volume", "size", "q", "units", "demand")


@dataclass(frozen=True)
class ElasticityResult:
    """A point estimate with a bootstrap confidence interval."""

    elasticity: float
    ci_low: float
    ci_high: float
    confidence: float
    n_samples: int
    n_bootstrap: int
    seed: int
    method: str = "huber regression of ln(quantity) on ln(price), percentile bootstrap"
    kind: str = "statistical estimate"


def _huber_slope(x: F64, y: F64, iterations: int = 40) -> F64:
    """Huber regression slope for each row of x and y (shape (B, n)), by reweighted least squares."""
    w = np.ones_like(x)
    slope = np.zeros(x.shape[0])
    for _ in range(iterations):
        sw = w.sum(axis=1, keepdims=True)
        mx = (w * x).sum(axis=1, keepdims=True) / sw
        my = (w * y).sum(axis=1, keepdims=True) / sw
        dx = x - mx
        sxx = (w * dx * dx).sum(axis=1)
        sxy = (w * dx * (y - my)).sum(axis=1)
        slope = np.where(sxx > 0, sxy / np.where(sxx > 0, sxx, 1.0), 0.0)
        resid = y - my - slope[:, None] * dx
        scale = 1.4826 * np.median(np.abs(resid), axis=1, keepdims=True)
        scale = np.where(scale > 1e-12, scale, 1e-12)
        ratio = np.abs(resid) / (HUBER_C * scale)
        w = np.where(ratio <= 1.0, 1.0, 1.0 / np.where(ratio > 0, ratio, 1.0))
    result: F64 = slope
    return result


def estimate_with_samples(
    price: F64,
    quantity: F64,
    n_bootstrap: int = 1000,
    confidence: float = 0.95,
    seed: int = 0,
) -> tuple[ElasticityResult, F64]:
    """Estimate d ln(Q) / d ln(P). Returns the result and the bootstrap slopes."""
    p = np.asarray(price, dtype=np.float64)
    q = np.asarray(quantity, dtype=np.float64)
    if p.shape != q.shape or p.ndim != 1:
        raise InputError("price and quantity must be one-dimensional arrays of equal length")
    if p.size < MIN_SAMPLES:
        raise InputError(f"at least {MIN_SAMPLES} observations are needed, got {p.size}")
    if not (np.isfinite(p).all() and np.isfinite(q).all()):
        raise InputError("price and quantity must be finite")
    if (p <= 0).any() or (q <= 0).any():
        raise InputError("price and quantity must be positive to take logarithms")
    x = detmath.log(p)
    y = detmath.log(q)
    if float(np.ptp(x)) == 0.0:
        raise InputError("all prices are equal, so the elasticity cannot be estimated")
    point = float(_huber_slope(x[None, :], y[None, :])[0])
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, p.size, size=(n_bootstrap, p.size))
    boots = _huber_slope(x[idx], y[idx])
    alpha = (1.0 - confidence) / 2.0
    lo, hi = np.quantile(boots, [alpha, 1.0 - alpha])
    result = ElasticityResult(point, float(lo), float(hi), confidence, int(p.size), n_bootstrap, seed)
    return result, boots


def estimate_demand_elasticity(
    price: F64,
    quantity: F64,
    n_bootstrap: int = 1000,
    confidence: float = 0.95,
    seed: int = 0,
) -> ElasticityResult:
    """Estimate d ln(Q) / d ln(P) with a bootstrap confidence interval."""
    return estimate_with_samples(price, quantity, n_bootstrap, confidence, seed)[0]


def synthetic_demand(
    n: int, elasticity: float, seed: int, noise: float = 0.15, outlier_fraction: float = 0.03
) -> tuple[F64, F64]:
    """Generate (price, quantity) with a known elasticity, log-normal noise and some outliers."""
    rng = np.random.default_rng(seed)
    price = 100.0 * np.exp(rng.normal(0.0, 0.05, size=n))
    log_q = np.log(1000.0) + elasticity * np.log(price / 100.0) + rng.normal(0.0, noise, size=n)
    out = rng.random(n) < outlier_fraction
    log_q = np.where(out, log_q + rng.normal(0.0, 2.0, size=n), log_q)
    return price, np.exp(log_q)


def load_demand_csv(path: str | Path) -> tuple[F64, F64]:
    """Read price and quantity columns from a CSV file with flexible column names."""
    return load_demand_text(Path(path).read_text(encoding="utf-8-sig"))


def load_demand_text(content: str) -> tuple[F64, F64]:
    """Read price and quantity columns from CSV text with flexible column names."""
    text = content.splitlines()
    rows = [ln for ln in text if ln.strip() and not ln.lstrip().startswith("#")]
    if len(rows) < 2:
        raise InputError("the demand file needs a header and at least one row")
    delimiter = max(",;\t|", key=rows[0].count)
    header = [normalize_name(h) for h in next(csv.reader([rows[0]], delimiter=delimiter))]
    pi = next((i for i, h in enumerate(header) if h in _PRICE_NAMES), None)
    qi = next((i for i, h in enumerate(header) if h in _QTY_NAMES), None)
    if pi is None or qi is None:
        raise InputError("the demand file needs a price column and a quantity column")
    prices: list[float] = []
    quantities: list[float] = []
    for n, row in enumerate(csv.reader(rows[1:], delimiter=delimiter), start=2):
        try:
            prices.append(float(row[pi]))
            quantities.append(float(row[qi]))
        except (ValueError, IndexError) as exc:
            raise InputError(f"cannot read price and quantity: {exc}", n) from exc
    return np.array(prices), np.array(quantities)
