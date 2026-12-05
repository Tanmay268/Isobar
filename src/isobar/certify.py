"""Compensated summation and a-priori error bounds.

Every price carries a bound on its numerical error. The bound is built from
three parts: the rounding error of each discounted term, the error of the
compensated sum, and the error of the day-count exponents. The constants K_TERM
and K_ARG come from a rounding-error analysis and are validated by tests that
compare the engine with an arbitrary-precision oracle (see
docs/TESTING_STRATEGY.md and docs/DECISIONS.md, D-04).
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

F64 = NDArray[np.float64]

U = 2.0**-53  # unit roundoff of IEEE-754 binary64

# Relative error of one discounted term, in units of U, independent of the exponent size.
# It covers: the amount (a few multiplications), exp (about 1.1 ULP measured), the product with
# the amount, and the year fraction used for the exponent.
K_TERM = 8.0
# Relative error of the exponent argument, in units of U. It covers the year fraction (division
# and multiplication), y / f, log1p (about 3.1 ULP measured) and the product x * r. The error of
# exp(arg) grows with |arg| because arg is amplified by the exponential.
K_ARG = 16.0

# The exponent of a flow is a sum and difference of year fractions of order one (the first period
# minus the accrued part, plus whole periods). Its absolute error does not shrink when the result is
# small, for example when settlement is just before a coupon date. This offset, in periods, is added
# to |arg| / |r| so that the bound covers that absolute error.
EXPONENT_OFFSET_ERROR = 4.0

SAFETY = 1.000001


def neumaier_sum(terms: F64) -> F64:
    """Sum along axis 0 with Neumaier compensated summation, in fixed column order.

    `terms` has shape (W, R). Padding rows of exact zeros do not change the result,
    so the sum for one bond does not depend on the width W of the batch.
    """
    s = np.zeros(terms.shape[1:], dtype=np.float64)
    c = np.zeros_like(s)
    for j in range(terms.shape[0]):
        x = terms[j]
        t = s + x
        big_s = np.abs(s) >= np.abs(x)
        c = c + np.where(big_s, (s - t) + x, (x - t) + s)
        s = t
    result: F64 = s + c
    return result


def sequential_sum(terms: F64) -> F64:
    """Plain left-to-right sum along axis 0. Used only for bounds, where rounding is covered."""
    s = np.zeros(terms.shape[1:], dtype=np.float64)
    for j in range(terms.shape[0]):
        s = s + terms[j]
    return s


def price_error_bound(terms: F64, args: F64, total: F64) -> F64:
    """Return a bound on |computed - exact| for a sum of discounted terms.

    `terms` are the computed discounted terms, `args` the exponent arguments used in exp, and
    `total` the computed sum. All have the shapes returned by the kernel.
    """
    abs_terms = np.abs(terms)
    weighted = abs_terms * (K_TERM + K_ARG * np.abs(args))
    # Count only the terms that are present, so the bound does not depend on batch padding.
    n = np.count_nonzero(terms, axis=0)
    per_term = U * sequential_sum(weighted)
    summation = 2.0 * U * np.abs(total) + n * U * U * sequential_sum(abs_terms)
    bound: F64 = (per_term + summation) * SAFETY
    return bound
