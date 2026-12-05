"""Pricing kernel: pure functions from a Block and a yield or spread to prices.

Blocks are built with face 100, so a discounted sum is the present value per 100 of the original
face. `quote` converts it to the market convention: per 100 of the principal outstanding at
settlement (the two are equal unless the bond amortizes). Every function returns the value
together with an error bound.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from isobar import detmath, jets
from isobar.certify import EXPONENT_OFFSET_ERROR, SAFETY, U, neumaier_sum, price_error_bound
from isobar.compile import Block
from isobar.curve import Curve
from isobar.jets import Jet

F64 = NDArray[np.float64]


@dataclass
class PriceResult:
    """Dirty price with optional derivatives and an error bound, per 100 of face."""

    dirty: F64
    d1: F64 | None
    d2: F64 | None
    bound: F64


def _sum_jet(terms: Jet) -> Jet:
    d2 = None if terms.d2 is None else neumaier_sum(terms.d2)
    return Jet(neumaier_sum(terms.v), neumaier_sum(terms.d1), d2)


def dirty_from_yield(block: Block, y: F64, order: int = 0) -> PriceResult:
    """Dirty price from a yield compounded at the coupon frequency.

    order 0 computes the price only, order 1 adds dP/dy, order 2 adds d2P/dy2.
    """
    if order == 0:
        z = y / block.freq
        r = detmath.log1p(z)
        arg = r * (-block.x)
        terms = detmath.exp(arg) * block.amt
        total = neumaier_sum(terms)
        scale = np.abs(arg) + EXPONENT_OFFSET_ERROR * np.abs(r)
        return PriceResult(total, None, None, price_error_bound(terms, scale, total))
    yj = Jet.variable(y, order)
    rj = jets.log1p(yj / block.freq)
    arg_j = rj * (-block.x)
    terms_j = jets.exp(arg_j) * block.amt
    total_j = _sum_jet(terms_j)
    scale = np.abs(arg_j.v) + EXPONENT_OFFSET_ERROR * np.abs(rj.v)
    bound = price_error_bound(terms_j.v, scale, total_j.v)
    return PriceResult(total_j.v, total_j.d1, total_j.d2, bound)


def _curve_args(block: Block, curve: Curve) -> tuple[F64, F64]:
    """Return (ln DF ratio from settlement, time from settlement in years) for each flow."""
    ln_pay = curve.ln_df_at(block.pay)
    ln_settle = curve.ln_df_at(block.settle)
    tau = (block.pay - block.settle[None, :]) / 365.0
    return ln_pay - ln_settle[None, :], tau


def dirty_from_curve(block: Block, curve: Curve, spread: F64, order: int = 0) -> PriceResult:
    """Dirty price from a discount curve and a continuously compounded parallel spread."""
    ln_ratio, tau = _curve_args(block, curve)
    scale = np.abs(ln_ratio) + np.abs(curve.ln_df_at(block.settle))[None, :] + np.abs(tau * spread)
    if order == 0:
        arg = ln_ratio - tau * spread
        terms = detmath.exp(arg) * block.amt
        total = neumaier_sum(terms)
        return PriceResult(total, None, None, price_error_bound(terms, scale, total))
    sj = Jet.variable(spread, order)
    arg_j = (sj * (-tau)) + ln_ratio
    terms_j = jets.exp(arg_j) * block.amt
    total_j = _sum_jet(terms_j)
    return PriceResult(total_j.v, total_j.d1, total_j.d2, price_error_bound(terms_j.v, scale, total_j.v))


def quote(values: F64, block: Block) -> F64:
    """Convert a present value per 100 of original face to per 100 of outstanding principal."""
    result: F64 = values / block.outstanding
    return result


def clean_from_dirty(dirty: F64, ai: F64, dirty_bound: F64) -> tuple[F64, F64]:
    """Return (clean price, error bound). Accrued interest carries a few ULPs of error."""
    clean = dirty - ai
    bound = dirty_bound + U * (np.abs(dirty) + 10.0 * np.abs(ai)) * SAFETY
    return clean, bound


def sensitivities(res: PriceResult, y: F64) -> tuple[F64, F64, F64, F64]:
    """Modified duration, convexity, DV01 (per 100 face, per 1 bp) and price-yield elasticity.

    The derivative arrays in `res` are dP/dy and d2P/dy2 of the dirty price.
    """
    assert res.d1 is not None and res.d2 is not None
    duration = -res.d1 / res.dirty
    convexity = res.d2 / res.dirty
    dv01 = -res.d1 * 1e-4
    elasticity = res.d1 * y / res.dirty
    return duration, convexity, dv01, elasticity
