"""QuantLib parity for zero-coupon, step-up, amortizing and ACT/ACT ICMA bonds."""

from __future__ import annotations

import numpy as np
import pytest
import QuantLib as ql

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.compile import build_block, compile_term_sheet, row_spec
from isobar.daycount import DayCount
from isobar.errors import ScheduleError
from isobar.kernel import clean_from_dirty, dirty_from_yield, quote
from isobar.termsheet import Amortization, CouponStep, CouponType, Direction, TermSheet
from tests.oracle.ql_ref import QL_BDC, QL_CAL, qd, ql_daycounter, ql_schedule
from tests.oracle.test_quantlib_price_parity import NON_ICMA, _compare, _random_sheet

QL_FREQ = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}


def _price_via_ql_bond(ts: TermSheet, bond: ql.Bond, dc: ql.DayCounter, settle: int, y: float):
    sd = qd(settle)
    ql.Settings.instance().evaluationDate = sd
    clean = ql.BondFunctions.cleanPrice(bond, y, dc, ql.Compounded, QL_FREQ[ts.frequency], sd)
    acc = ql.BondFunctions.accruedAmount(bond, sd)
    return clean, acc, clean + acc


def _check(ts: TermSheet, settle: int, y: float, want: tuple[float, float, float]) -> None:
    block = build_block([row_spec(ts, settle)])
    res = dirty_from_yield(block, np.array([y]))
    dirty_q = quote(res.dirty, block)
    clean, _ = clean_from_dirty(dirty_q, block.ai, quote(res.bound, block))
    assert abs(float(block.ai[0]) - want[1]) < 1e-9, ("accrued", float(block.ai[0]), want[1])
    assert abs(float(dirty_q[0]) - want[2]) < 1e-9, ("dirty", float(dirty_q[0]), want[2])
    assert abs(float(clean[0]) - want[0]) < 1e-9


def test_zero_coupon_parity() -> None:
    rng = np.random.default_rng(5)
    done = 0
    while done < 200:
        base = _random_sheet(rng, NON_ICMA, calendar="weekends")
        ts = TermSheet(
            coupon_type=CouponType.ZERO,
            frequency=base.frequency,
            day_count=base.day_count,
            bdc=base.bdc,
            calendar=base.calendar,
            issue_date=base.issue_date,
            maturity_date=base.maturity_date,
            redemption=base.redemption,
        )
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        settle = int(rng.integers(lo, hi))
        y = float(rng.uniform(0.0, 0.15))
        dc = ql_daycounter(ts.day_count)
        bond = ql.ZeroCouponBond(
            0,
            QL_CAL[ts.calendar](),
            100.0,
            qd(D.date_to_days(ts.maturity_date)),
            QL_BDC[ts.bdc],
            ts.redemption,
            qd(D.date_to_days(ts.issue_date)),
        )
        _check(ts, settle, y, _price_via_ql_bond(ts, bond, dc, settle, y))
        done += 1


def test_step_up_parity() -> None:
    rng = np.random.default_rng(6)
    done = 0
    while done < 150:
        base = _random_sheet(rng, NON_ICMA, bdc=B.UNADJUSTED, calendar="none")
        grid = compile_term_sheet(base).grid
        if len(grid) < 6:
            continue
        step_dates = [grid[2], grid[4]]
        rates = [base.coupon_rate, base.coupon_rate + 0.01, base.coupon_rate + 0.025]
        ts = base.model_copy(
            update={
                "coupon_type": CouponType.STEP_UP,
                "coupon_steps": [
                    CouponStep(from_date=D.days_to_date(d), rate=r)
                    for d, r in zip(step_dates, rates[1:], strict=True)
                ],
            }
        )
        sk = compile_term_sheet(ts)
        per_period = []
        for i in range(sk.n):
            start = int(sk.grid[i])
            r = rates[0]
            for d, rr in zip(step_dates, rates[1:], strict=True):
                if start >= d:
                    r = rr
            per_period.append(r)
        sched = ql_schedule(ts)
        dc = ql_daycounter(ts.day_count, sched)
        bond = ql.FixedRateBond(
            0, 100.0, sched, per_period, dc, ql.Unadjusted, ts.redemption, qd(D.date_to_days(ts.issue_date))
        )
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        settle = int(rng.integers(lo, hi))
        y = float(rng.uniform(0.0, 0.12))
        _check(ts, settle, y, _price_via_ql_bond(ts, bond, dc, settle, y))
        done += 1


def test_amortizing_parity() -> None:
    rng = np.random.default_rng(8)
    done = 0
    while done < 120:
        base = _random_sheet(rng, NON_ICMA, bdc=B.UNADJUSTED, calendar="none", redemption=100.0)
        grid = compile_term_sheet(base).grid
        if len(grid) < 7:
            continue
        am = [
            Amortization(date=D.days_to_date(grid[2]), fraction=0.2),
            Amortization(date=D.days_to_date(grid[4]), fraction=0.3),
        ]
        ts = base.model_copy(update={"amortization": am})
        sk = compile_term_sheet(ts)
        notionals = [100.0 * float(v) for v in sk.out_start] + [0.0]
        sched = ql_schedule(ts)
        dc = ql_daycounter(ts.day_count, sched)
        bond = ql.AmortizingFixedRateBond(
            0, notionals, sched, [ts.coupon_rate], dc, ql.Unadjusted, qd(D.date_to_days(ts.issue_date))
        )
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        settle = int(rng.integers(lo, hi))
        y = float(rng.uniform(0.0, 0.12))
        _check(ts, settle, y, _price_via_ql_bond(ts, bond, dc, settle, y))
        done += 1


@pytest.mark.parametrize("direction", [Direction.BACKWARD, Direction.FORWARD])
def test_icma_parity_unadjusted(direction: Direction) -> None:
    rng = np.random.default_rng(9 + (direction is Direction.FORWARD))
    done = 0
    while done < 200:
        ts = _random_sheet(
            rng, [DayCount.ACT_ACT_ICMA], bdc=B.UNADJUSTED, calendar="none", direction=direction
        )
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        settle = int(rng.integers(lo, hi))
        y = float(rng.uniform(0.0, 0.12))
        try:
            _compare(ts, settle, y)
        except ScheduleError:
            continue
        done += 1
