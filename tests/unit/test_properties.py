"""Property-based tests (hypothesis) for dates, day counts, calendars and the solver."""

from __future__ import annotations

import datetime as dt

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.calendars import Calendar
from isobar.compile import build_block, row_spec
from isobar.daycount import DayCount, day_count, year_fraction
from isobar.kernel import dirty_from_yield
from isobar.solve import SOLVED, solve_yield
from isobar.termsheet import TermSheet

dates = st.dates(min_value=dt.date(1901, 1, 1), max_value=dt.date(2198, 12, 31))
day_counts = st.sampled_from(list(DayCount)[:-1])  # all but ICMA, which needs reference periods


@given(dates)
def test_civil_round_trip(d: dt.date) -> None:
    z = D.date_to_days(d)
    y, m, dd = D.civil_from_days(z)
    assert (int(y), int(m), int(dd)) == (d.year, d.month, d.day)
    assert int(D.days_from_civil(y, m, dd)) == z


@given(dates, st.integers(min_value=-600, max_value=600))
def test_add_months_lands_in_the_right_month_with_clamped_day(d: dt.date, n: int) -> None:
    z = D.date_to_days(d)
    out = D.days_to_date(int(D.add_months(z, n)))
    total = d.year * 12 + (d.month - 1) + n
    assert (out.year, out.month) == (total // 12, total % 12 + 1) or not (out.year >= 1)
    assert out.day == min(d.day, _dim(out.year, out.month))


def _dim(y: int, m: int) -> int:
    import calendar

    return calendar.monthrange(y, m)[1]


@given(dates, dates, dates)
def test_isda_year_fraction_is_additive(a: dt.date, b: dt.date, c: dt.date) -> None:
    za, zb, zc = (D.date_to_days(x) for x in (a, b, c))
    lhs = float(year_fraction(DayCount.ACT_ACT_ISDA, za, zc))
    rhs = float(year_fraction(DayCount.ACT_ACT_ISDA, za, zb)) + float(
        year_fraction(DayCount.ACT_ACT_ISDA, zb, zc)
    )
    assert abs(lhs - rhs) < 1e-12


@given(dates, dates, day_counts)
def test_day_count_is_antisymmetric_for_actual_conventions(a: dt.date, b: dt.date, dc: DayCount) -> None:
    za, zb = D.date_to_days(a), D.date_to_days(b)
    if dc in (DayCount.ACT_360, DayCount.ACT_365F, DayCount.ACT_ACT_ISDA):
        assert float(year_fraction(dc, za, zb)) == -float(year_fraction(dc, zb, za))
    assert int(day_count(dc, za, za)) == 0


@given(
    st.lists(st.dates(min_value=dt.date(2020, 1, 1), max_value=dt.date(2030, 12, 31)), max_size=40),
    st.dates(min_value=dt.date(2019, 1, 1), max_value=dt.date(2031, 6, 1)),
    st.sampled_from(list(B)),
)
def test_adjusted_date_is_a_business_day_and_moves_the_right_way(
    holidays: list[dt.date], d: dt.date, bdc: B
) -> None:
    hol = np.array(sorted({D.date_to_days(h) for h in holidays}), dtype=np.int64)
    cal = Calendar("t", frozenset({5, 6}), hol)
    z = D.date_to_days(d)
    out = int(cal.adjust(z, bdc))
    if bdc is B.UNADJUSTED:
        assert out == z
        return
    assert bool(cal.is_business_day(out))
    if bdc is B.FOLLOWING:
        assert out >= z
    if bdc is B.PRECEDING:
        assert out <= z
    if bdc in (B.MODIFIED_FOLLOWING, B.MODIFIED_PRECEDING):
        assert D.days_to_date(out).month == d.month or not bool(cal.is_business_day(z)) or out == z


@settings(deadline=None, max_examples=60)
@given(
    st.floats(min_value=-0.2, max_value=1.0),
    st.floats(min_value=0.0, max_value=0.15),
    st.sampled_from([1, 2, 4, 12]),
    st.integers(min_value=1, max_value=25),
)
def test_solver_recovers_any_yield(y: float, coupon: float, freq: int, years: int) -> None:
    ts = TermSheet(
        coupon_rate=coupon,
        frequency=freq,
        day_count=DayCount.ACT_365F,
        bdc=B.UNADJUSTED,
        calendar="none",
        issue_date=dt.date(2024, 1, 15),
        maturity_date=dt.date(2025 + years, 1, 15),  # always after the 2025-03-01 settlement date
    )
    block = build_block([row_spec(ts, D.iso_to_days("2025-03-01"))])
    pv = dirty_from_yield(block, np.array([y])).dirty
    sol = solve_yield(block, pv)
    assert sol.status[0] == SOLVED
    assert abs(sol.value[0] - y) < 1e-8 * max(1.0, abs(y))
