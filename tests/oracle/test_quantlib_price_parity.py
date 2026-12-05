"""Price, accrued interest and dirty price parity with QuantLib FixedRateBond."""

from __future__ import annotations

import numpy as np
import pytest

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.compile import build_block, row_spec
from isobar.daycount import DayCount
from isobar.errors import ScheduleError
from isobar.kernel import clean_from_dirty, dirty_from_yield, quote
from isobar.termsheet import Direction, StubRule, TermSheet
from tests.oracle.ql_ref import ql_prices

NON_ICMA = [dc for dc in DayCount if dc is not DayCount.ACT_ACT_ICMA]


def _random_sheet(rng: np.random.Generator, dcs: list[DayCount], **over: object) -> TermSheet:
    freq = int(rng.choice([1, 2, 4, 12]))
    issue = D.days_to_date(int(rng.integers(D.iso_to_days("2005-01-01"), D.iso_to_days("2030-01-01"))))
    years = int(rng.integers(1, 25))
    mat = D.days_to_date(int(D.add_months(D.date_to_days(issue), 12 * years + int(rng.integers(0, 12)))))
    fields = dict(
        coupon_rate=round(float(rng.uniform(0.0, 0.15)), 4),
        frequency=freq,
        day_count=dcs[int(rng.integers(0, len(dcs)))],
        bdc=list(B)[int(rng.integers(0, 5))],
        calendar=str(rng.choice(["none", "weekends"])),
        issue_date=issue,
        maturity_date=mat,
        direction=Direction.FORWARD if rng.random() < 0.3 else Direction.BACKWARD,
        redemption=float(rng.choice([100.0, 100.0, 102.5, 95.0])),
    )
    fields.update(over)
    return TermSheet(**fields)  # type: ignore[arg-type]


def _compare(ts: TermSheet, settle: int, y: float) -> None:
    block = build_block([row_spec(ts, settle)])
    res = dirty_from_yield(block, np.array([y]))
    dirty_q = quote(res.dirty, block)
    clean, _ = clean_from_dirty(dirty_q, block.ai, quote(res.bound, block))
    want_clean, want_ai, want_dirty = ql_prices(ts, settle, y)
    assert abs(float(block.ai[0]) - want_ai) < 1e-9, ("accrued", ts)
    assert abs(float(dirty_q[0]) - want_dirty) < 1e-9, ("dirty", float(dirty_q[0]), want_dirty, ts)
    assert abs(float(clean[0]) - want_clean) < 1e-9, ("clean", ts)


THIRTY_360 = (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BOND, DayCount.THIRTY_E_360)


@pytest.mark.parametrize("dc", NON_ICMA)
def test_fixed_bond_price_parity(dc: DayCount) -> None:
    """Exact parity. 30/360 variants use unadjusted payment dates (see the known difference below)."""
    rng = np.random.default_rng(1000 + list(DayCount).index(dc))
    over: dict[str, object] = {"bdc": B.UNADJUSTED} if dc in THIRTY_360 else {}
    done = 0
    while done < 300:
        ts = _random_sheet(rng, [dc], **over)
        lo = D.date_to_days(ts.issue_date)
        hi = D.date_to_days(ts.maturity_date) - 1
        settle = int(rng.integers(lo, hi))
        y = float(rng.uniform(-0.01, 0.2))
        try:
            _compare(ts, settle, y)
        except ScheduleError:
            continue
        done += 1


def test_30_360_with_adjusted_payment_dates_known_difference() -> None:
    """Known difference from QuantLib: 30/360 with business-day adjusted payment dates.

    QuantLib's discounting steps around the 31st and the end of February are not a function of
    the date pairs alone. Isobar defines the exponent of each flow as the whole accrual periods
    plus the year fraction from the accrual start to the payment date (docs/DECISIONS.md, D-08).
    The two agree to 1e-9 on most bonds. This test records the agreement rate and bounds the gap.
    """
    rng = np.random.default_rng(777)
    total = exact = 0
    worst = 0.0
    while total < 400:
        dc = THIRTY_360[int(rng.integers(0, 3))]
        ts = _random_sheet(rng, [dc], bdc=B.MODIFIED_FOLLOWING, calendar="weekends")
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        settle = int(rng.integers(lo, hi))
        y = float(rng.uniform(0.0, 0.12))
        try:
            block = build_block([row_spec(ts, settle)])
        except ScheduleError:
            continue
        mine = float(dirty_from_yield(block, np.array([y])).dirty[0])
        want = ql_prices(ts, settle, y)[2]
        total += 1
        gap = abs(mine - want)
        worst = max(worst, gap)
        exact += gap < 1e-9
    assert exact / total >= 0.95, (exact, total)
    assert worst < 0.5, worst


def test_parity_with_adjusted_accrual() -> None:
    rng = np.random.default_rng(42)
    done = 0
    while done < 200:
        ts = _random_sheet(rng, NON_ICMA, accrual_adjusted=True, bdc=B.MODIFIED_FOLLOWING)
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        try:
            _compare(ts, int(rng.integers(lo, hi)), float(rng.uniform(0.0, 0.12)))
        except ScheduleError:
            continue
        done += 1


def test_parity_with_ex_coupon_period() -> None:
    rng = np.random.default_rng(43)
    done = 0
    while done < 200:
        ts = _random_sheet(rng, NON_ICMA, ex_coupon_days=int(rng.integers(1, 15)),
                           calendar="none", bdc=B.UNADJUSTED)
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        try:
            _compare(ts, int(rng.integers(lo, hi)), float(rng.uniform(0.0, 0.12)))
        except ScheduleError:
            continue
        done += 1


def test_parity_long_first_stub_via_explicit_first_coupon() -> None:
    rng = np.random.default_rng(44)
    from isobar.compile import generate_grid, skeleton_key

    done = 0
    while done < 150:
        ts = _random_sheet(rng, NON_ICMA, direction=Direction.BACKWARD, stub=StubRule.SHORT)
        if ts.day_count in THIRTY_360:
            ts = ts.model_copy(update={"bdc": B.UNADJUSTED})
        grid = generate_grid(skeleton_key(ts))[0]
        if len(grid) < 5:
            continue
        ts2 = ts.model_copy(update={"first_coupon_date": D.days_to_date(grid[2])})
        lo, hi = D.date_to_days(ts.issue_date), D.date_to_days(ts.maturity_date) - 1
        try:
            _compare(ts2, int(rng.integers(lo, hi)), float(rng.uniform(0.0, 0.12)))
        except ScheduleError:
            continue
        done += 1
