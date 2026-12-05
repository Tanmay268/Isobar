"""Invariants I3, I12 and I13 on random bonds from the generator."""

from __future__ import annotations

import numpy as np

from isobar.compile import build_block, compile_term_sheet, row_spec
from isobar.dates import date_to_days
from isobar.synth import random_term_sheet
from isobar.termsheet import CouponType


def _sheets(n: int, seed: int):
    rng = np.random.default_rng(seed)
    return [random_term_sheet(rng, options=False) for _ in range(n)]


def test_i13_dates_strictly_increase_and_cover_issue_to_maturity() -> None:
    for ts in _sheets(600, seed=41):
        sk = compile_term_sheet(ts)
        assert (np.diff(sk.grid) > 0).all()
        assert (np.diff(sk.pay) > 0).all()
        assert int(sk.grid[0]) == date_to_days(ts.issue_date)
        assert int(sk.grid[-1]) == date_to_days(ts.maturity_date)
        assert (sk.acc_end > sk.acc_start).all()


def test_i3_principal_flows_sum_to_face() -> None:
    for ts in _sheets(600, seed=42):
        sk = compile_term_sheet(ts)
        assert abs(float(sk.prin_par.sum()) - 1.0) < 1e-12
        assert (sk.out_start[1:] <= sk.out_start[:-1]).all()


def test_i12_accrued_zero_on_coupon_date_and_nondecreasing_inside_a_period() -> None:
    checked = 0
    for ts in _sheets(400, seed=43):
        if ts.coupon_type is CouponType.ZERO or ts.ex_coupon_days or ts.accrual_adjusted:
            continue
        sk = compile_term_sheet(ts)
        if sk.n < 3:
            continue
        i = sk.n // 2
        start, end = int(sk.acc_start[i]), int(sk.acc_end[i])
        days = list(range(start, end))
        if len(days) < 3:
            continue
        # Settlement inside period i must see period i as the current one: the previous payment
        # date is on or before the start (equal unless the payment date was moved).
        days = [d for d in days if int(sk.pay[i - 1]) <= d < int(sk.pay[i])]
        if len(days) < 3:
            continue
        block = build_block([row_spec(ts, d) for d in days])
        ai = block.ai
        assert (np.diff(ai) >= -1e-12).all(), (ts.day_count, ts.frequency)
        assert ai[0] >= -1e-12
        if int(sk.pay[i - 1]) == start:
            assert abs(float(ai[0])) < 1e-12  # settling on the coupon date accrues nothing
        checked += 1
    assert checked > 100
