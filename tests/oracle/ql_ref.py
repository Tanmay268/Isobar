"""QuantLib reference prices for the same term sheets (test-only)."""

from __future__ import annotations

import QuantLib as ql

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.daycount import DayCount
from isobar.termsheet import CouponType, Direction, TermSheet

QL_BDC = {
    B.FOLLOWING: ql.Following,
    B.MODIFIED_FOLLOWING: ql.ModifiedFollowing,
    B.PRECEDING: ql.Preceding,
    B.MODIFIED_PRECEDING: ql.ModifiedPreceding,
    B.UNADJUSTED: ql.Unadjusted,
}
QL_CAL = {"none": ql.NullCalendar, "weekends": ql.WeekendsOnly}


def qd(z: int) -> ql.Date:
    d = D.days_to_date(z)
    return ql.Date(d.day, d.month, d.year)


def ql_daycounter(dc: DayCount, schedule: ql.Schedule | None = None) -> ql.DayCounter:
    table = {
        DayCount.THIRTY_360_US: ql.Thirty360(ql.Thirty360.USA),
        DayCount.THIRTY_360_BOND: ql.Thirty360(ql.Thirty360.BondBasis),
        DayCount.THIRTY_E_360: ql.Thirty360(ql.Thirty360.European),
        DayCount.ACT_360: ql.Actual360(),
        DayCount.ACT_365F: ql.Actual365Fixed(),
        DayCount.ACT_ACT_ISDA: ql.ActualActual(ql.ActualActual.ISDA),
    }
    if dc is DayCount.ACT_ACT_ICMA:
        assert schedule is not None
        return ql.ActualActual(ql.ActualActual.ISMA, schedule)
    return table[dc]


def ql_schedule(ts: TermSheet) -> ql.Schedule:
    cal = QL_CAL[ts.calendar]()
    conv = QL_BDC[ts.bdc] if ts.accrual_adjusted else ql.Unadjusted
    rule = ql.DateGeneration.Forward if ts.direction is Direction.FORWARD else ql.DateGeneration.Backward
    first = qd(D.date_to_days(ts.first_coupon_date)) if ts.first_coupon_date else ql.Date()
    ntl = qd(D.date_to_days(ts.next_to_last_date)) if ts.next_to_last_date else ql.Date()
    return ql.Schedule(
        qd(D.date_to_days(ts.issue_date)),
        qd(D.date_to_days(ts.maturity_date)),
        ql.Period(12 // ts.frequency, ql.Months),
        cal,
        conv,
        conv,
        rule,
        ts.end_of_month,
        first,
        ntl,
    )


def ql_fixed_bond(ts: TermSheet) -> tuple[ql.FixedRateBond, ql.Schedule]:
    assert ts.coupon_type is CouponType.FIXED
    sched = ql_schedule(ts)
    dc = ql_daycounter(ts.day_count, sched)
    pay_conv = ql.Unadjusted if ts.accrual_adjusted else QL_BDC[ts.bdc]
    ex = ql.Period(ts.ex_coupon_days, ql.Days) if ts.ex_coupon_days else ql.Period()
    bond = ql.FixedRateBond(
        0,
        100.0,
        sched,
        [ts.coupon_rate],
        dc,
        pay_conv,
        ts.redemption,
        qd(D.date_to_days(ts.issue_date)),
        QL_CAL[ts.calendar](),
        ex,
        ql.NullCalendar(),
        ql.Unadjusted,
        False,
    )
    return bond, sched


def ql_prices(ts: TermSheet, settle: int, y: float) -> tuple[float, float, float]:
    """Return (clean, accrued, dirty) from QuantLib for a yield compounded at the bond frequency."""
    bond, sched = ql_fixed_bond(ts)
    dc = ql_daycounter(ts.day_count, sched)
    sd = qd(settle)
    ql.Settings.instance().evaluationDate = sd
    freq = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}[ts.frequency]
    clean = ql.BondFunctions.cleanPrice(bond, y, dc, ql.Compounded, freq, sd)
    accrued = ql.BondFunctions.accruedAmount(bond, sd)
    return clean, accrued, clean + accrued
