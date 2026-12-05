"""Vectorized root finding for yield and spread.

The price is strictly decreasing in the yield and in the spread when all flows are positive, so
the root is unique. The solver uses Newton's method with the exact derivative from the jets,
safeguarded by a bracket and bisection, and reports a status for every row.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

from isobar import detmath
from isobar.certify import sequential_sum
from isobar.compile import STATUS_OK, Block
from isobar.curve import Curve
from isobar.kernel import dirty_from_curve, dirty_from_yield

F64 = NDArray[np.float64]
I64 = NDArray[np.int64]

SOLVED = 0
NO_SOLUTION = 1  # the target price is outside the range the model can produce
BRACKET_FAIL = 2
MAX_ITER = 3
NOT_PRICEABLE = 4  # the row has no remaining cash flows or is otherwise invalid

STATUS_NAMES = {
    SOLVED: "solved",
    NO_SOLUTION: "no_solution",
    BRACKET_FAIL: "bracket_failure",
    MAX_ITER: "max_iterations",
    NOT_PRICEABLE: "not_priceable",
}

Z_MIN = -0.5  # lowest yield / frequency considered
Z_MAX = 1000.0  # highest yield / frequency considered
SPREAD_MIN = -1.0
SPREAD_MAX = 10.0
TOLERANCE = 2e-14  # relative price tolerance
MAX_ITERATIONS = 100


@dataclass
class SolveResult:
    """Solution per row."""

    value: F64
    residual: F64
    iterations: NDArray[np.int32]
    status: NDArray[np.int8]


EvalFn = Callable[[I64, F64], tuple[F64, F64]]


def solve_decreasing(
    eval_fn: EvalFn,
    target: F64,
    lo: F64,
    hi: F64,
    guess: F64,
    active: NDArray[np.bool_],
    tol: float = TOLERANCE,
    max_iter: int = MAX_ITERATIONS,
) -> SolveResult:
    """Solve price(v) = target for a strictly decreasing price function, row by row.

    `eval_fn(idx, v)` returns the price and its derivative for the rows `idx` at values `v`.
    """
    n = target.size
    value = np.clip(guess, lo, hi)
    lo = lo.copy()
    hi = hi.copy()
    status = np.full(n, NOT_PRICEABLE, dtype=np.int8)
    iters = np.zeros(n, dtype=np.int32)
    resid = np.zeros(n)
    done = ~active
    status[active] = MAX_ITER

    idx = np.flatnonzero(active)
    if idx.size:
        p_lo, _ = eval_fn(idx, lo[idx])
        p_hi, _ = eval_fn(idx, hi[idx])
        too_high = p_lo < target[idx]
        too_low = p_hi > target[idx]
        status[idx[too_high]] = NO_SOLUTION
        status[idx[~too_high & too_low]] = BRACKET_FAIL
        done[idx[too_high | too_low]] = True

    for it in range(1, max_iter + 1):
        idx = np.flatnonzero(~done)
        if idx.size == 0:
            break
        p, dp = eval_fn(idx, value[idx])
        f = p - target[idx]
        above = f > 0.0
        lo[idx[above]] = value[idx[above]]
        hi[idx[~above]] = value[idx[~above]]
        converged = np.abs(f) <= tol * target[idx]
        c_idx = idx[converged]
        status[c_idx] = SOLVED
        resid[c_idx] = f[converged]
        iters[c_idx] = it
        done[c_idx] = True
        rest = ~converged
        r_idx = idx[rest]
        if r_idx.size == 0:
            continue
        with np.errstate(divide="ignore", invalid="ignore"):
            step = f[rest] / dp[rest]
        trial = value[r_idx] - step
        bad = ~np.isfinite(trial) | (trial <= lo[r_idx]) | (trial >= hi[r_idx])
        trial = np.where(bad, 0.5 * (lo[r_idx] + hi[r_idx]), trial)
        value[r_idx] = trial
        iters[r_idx] = it

    idx = np.flatnonzero(status == MAX_ITER)
    if idx.size:
        p, _ = eval_fn(idx, value[idx])
        resid[idx] = p - target[idx]
    return SolveResult(value, resid, iters, status)


def _yield_guess(block: Block, target: F64) -> F64:
    """Yield of a single cash flow at the amount-weighted mean exponent, as a starting point."""
    # Fixed-order sums: NumPy's own sum may change summation order with the array shape.
    total = sequential_sum(block.amt)
    mean_x = sequential_sum(block.amt * block.x)
    with np.errstate(divide="ignore", invalid="ignore"):
        x_bar = mean_x / total
        ratio = detmath.log(np.where(total > 0, total / np.maximum(target, 1e-300), 1.0))
        z = detmath.exp(ratio / np.where(x_bar > 1e-9, x_bar, 1.0)) - 1.0
    z = np.where(np.isfinite(z), z, 0.05)
    z = np.clip(z, -0.4, 5.0)
    result: F64 = z * block.freq
    return result


def solve_yield(block: Block, target_pv: F64) -> SolveResult:
    """Solve for the yield (compounded at the coupon frequency) matching a present value.

    `target_pv` is per 100 of the original face, the unit of the block's discounted sums.
    """
    freq = block.freq

    def eval_fn(idx: I64, y: F64) -> tuple[F64, F64]:
        sub = block if idx.size == block.rows else block.take(idx)
        res = dirty_from_yield(sub, y, order=1)
        assert res.d1 is not None
        return res.dirty, res.d1

    active = block.status == STATUS_OK
    return solve_decreasing(
        eval_fn, target_pv, Z_MIN * freq, Z_MAX * freq, _yield_guess(block, target_pv), active
    )


def solve_spread(block: Block, curve: Curve, target_pv: F64) -> SolveResult:
    """Solve for the continuously compounded parallel spread over a curve."""

    def eval_fn(idx: I64, s: F64) -> tuple[F64, F64]:
        sub = block if idx.size == block.rows else block.take(idx)
        res = dirty_from_curve(sub, curve, s, order=1)
        assert res.d1 is not None
        return res.dirty, res.d1

    n = block.rows
    active = block.status == STATUS_OK
    return solve_decreasing(
        eval_fn,
        target_pv,
        np.full(n, SPREAD_MIN),
        np.full(n, SPREAD_MAX),
        np.zeros(n),
        active,
    )
