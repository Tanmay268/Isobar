"""Invariants I1, I5, I7, I10 on random bonds."""

from __future__ import annotations

import numpy as np

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.compile import build_block, row_spec
from isobar.daycount import DayCount
from isobar.errors import ScheduleError
from isobar.kernel import dirty_from_yield, sensitivities
from isobar.solve import NO_SOLUTION, SOLVED, solve_yield
from tests.oracle.test_quantlib_price_parity import _random_sheet

RNG = np.random.default_rng(31)


def _random_block(n: int) -> tuple[object, np.ndarray]:
    specs = []
    ys = []
    while len(specs) < n:
        ts = _random_sheet(RNG, list(DayCount)[:-1], calendar="weekends")
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        try:
            specs.append(row_spec(ts, int(RNG.integers(lo, hi))))
        except ScheduleError:
            continue
        ys.append(float(RNG.uniform(-0.005, 0.25)))
    return build_block(specs), np.array(ys)


def test_round_trip_and_residual_i1_i10() -> None:
    block, y = _random_block(3000)
    pv = dirty_from_yield(block, y).dirty
    sol = solve_yield(block, pv)
    assert (sol.status == SOLVED).all()
    assert np.max(np.abs(sol.residual) / pv) < 1e-13
    back = dirty_from_yield(block, sol.value).dirty
    assert np.max(np.abs(back - pv) / pv) < 1e-12
    # The recovered yield equals the input yield up to the flatness of the price curve.
    assert np.max(np.abs(sol.value - y)) < 1e-9


def test_price_decreases_with_yield_i5() -> None:
    block, y = _random_block(500)
    p1 = dirty_from_yield(block, y).dirty
    p2 = dirty_from_yield(block, y + 1e-4).dirty
    assert (p2 < p1).all()


def test_unreachable_target_reports_no_solution() -> None:
    import datetime as dt

    from isobar.termsheet import TermSheet

    ts = TermSheet(
        coupon_rate=0.05,
        frequency=1,
        day_count=DayCount.ACT_365F,
        bdc=B.UNADJUSTED,
        calendar="none",
        issue_date=dt.date(2025, 1, 1),
        maturity_date=dt.date(2026, 1, 1),
    )
    block = build_block([row_spec(ts, D.iso_to_days("2025-01-01"))] * 3)
    # A one-year bond cannot be worth more than about 4x its face at the lowest yield tried.
    sol = solve_yield(block, np.array([1e6, 1e9, 1e12]))
    assert (sol.status == NO_SOLUTION).all()
    # A target of zero is below any price: the yield bracket fails instead of looping.
    sol = solve_yield(block, np.array([1e-300, 1e-300, 1e-300]))
    assert (sol.status != SOLVED).all()


def test_reachable_extreme_targets_are_solved_or_flagged() -> None:
    block, y = _random_block(60)
    pv = dirty_from_yield(block, y).dirty
    sol = solve_yield(block, pv * 1e12)
    solved = sol.status == SOLVED
    assert np.all(np.abs(sol.residual[solved]) <= 1e-12 * pv[solved] * 1e12)
    assert set(np.unique(sol.status)) <= {SOLVED, NO_SOLUTION}


def test_iteration_counts_are_small() -> None:
    block, y = _random_block(2000)
    pv = dirty_from_yield(block, y).dirty
    sol = solve_yield(block, pv)
    assert sol.iterations.mean() < 8 and sol.iterations.max() < 40


def test_jet_derivatives_match_closed_form_i7() -> None:
    block, y = _random_block(500)
    res = dirty_from_yield(block, y, order=2)
    f = block.freq
    # Closed form: P = sum a * (1 + y/f)^(-x); dP/dy = sum a * (-x/f) * (1+y/f)^(-x-1); etc.
    base = 1.0 + y / f
    pw = block.amt * base ** (-block.x)
    d1 = (pw * (-block.x / (f * base))).sum(axis=0)
    d2 = (pw * (block.x * (block.x + 1.0) / (f * f * base * base))).sum(axis=0)
    assert np.max(np.abs(res.d1 - d1) / np.abs(d1)) < 1e-11
    assert np.max(np.abs(res.d2 - d2) / np.abs(d2)) < 1e-11
    dur, conv, dv01, ela = sensitivities(res, y)
    assert (dur > 0).all() and (conv > 0).all() and (dv01 > 0).all()
    assert np.allclose(ela, -dur * y, rtol=1e-12, atol=1e-15)


def test_derivatives_match_high_precision_difference_i7() -> None:
    from mpmath import mp, mpf

    mp.prec = 120
    block, y = _random_block(40)
    res = dirty_from_yield(block, y, order=1)
    for j in range(40):
        f = mpf(float(block.freq[j]))

        def price(yv: mp.mpf, jj: int = j, ff: mp.mpf = f) -> mp.mpf:
            total = mpf(0)
            for i in range(block.width):
                a = float(block.amt[i, jj])
                if a:
                    total += mpf(a) * (1 + yv / ff) ** (-mpf(float(block.x[i, jj])))
            return total

        h = mpf("1e-12")
        num = (price(mpf(float(y[j])) + h) - price(mpf(float(y[j])) - h)) / (2 * h)
        assert abs(float(num) - float(res.d1[j])) < 1e-9 * abs(float(num))
