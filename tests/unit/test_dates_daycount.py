"""Unit tests for integer dates and day counts, compared with datetime and QuantLib."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
import QuantLib as ql

from isobar import dates as D
from isobar.daycount import DayCount, day_count, parse_day_count, year_fraction

RNG = np.random.default_rng(12345)

# Day numbers covering 1901-01-01 to 2198-12-31 (inside the QuantLib supported range).
LO = D.date_to_days(dt.date(1901, 1, 1))
HI = D.date_to_days(dt.date(2198, 12, 31))


def _ql_date(z: int) -> ql.Date:
    d = D.days_to_date(z)
    return ql.Date(d.day, d.month, d.year)


def test_roundtrip_against_datetime() -> None:
    z = RNG.integers(LO, HI, size=50_000)
    y, m, d = D.civil_from_days(z)
    for zi, yi, mi, di in zip(z[:2000], y[:2000], m[:2000], d[:2000], strict=True):
        ref = D.days_to_date(int(zi))
        assert (ref.year, ref.month, ref.day) == (yi, mi, di)
    back = D.days_from_civil(y, m, d)
    assert np.array_equal(back, z)


def test_weekday_matches_datetime() -> None:
    z = RNG.integers(LO, HI, size=5000)
    got = D.weekday(z)
    want = np.array([D.days_to_date(int(v)).weekday() for v in z])
    assert np.array_equal(got, want)


def test_add_months_month_end_clamp() -> None:
    jan31 = D.iso_to_days("2024-01-31")
    assert D.days_to_iso(int(D.add_months(jan31, 1))) == "2024-02-29"
    assert D.days_to_iso(int(D.add_months(jan31, 13))) == "2025-02-28"
    assert D.days_to_iso(int(D.add_months(jan31, -2))) == "2023-11-30"


def test_leap_years() -> None:
    assert bool(D.is_leap(2000)) and not bool(D.is_leap(1900)) and bool(D.is_leap(2024))
    assert int(D.days_in_month(2023, 2)) == 28 and int(D.days_in_month(2024, 2)) == 29


QL_COUNTERS = {
    DayCount.THIRTY_360_US: ql.Thirty360(ql.Thirty360.USA),
    DayCount.THIRTY_360_BOND: ql.Thirty360(ql.Thirty360.BondBasis),
    DayCount.THIRTY_E_360: ql.Thirty360(ql.Thirty360.European),
    DayCount.ACT_360: ql.Actual360(),
    DayCount.ACT_365F: ql.Actual365Fixed(),
    DayCount.ACT_ACT_ISDA: ql.ActualActual(ql.ActualActual.ISDA),
}


def _random_pairs(n: int) -> tuple[np.ndarray, np.ndarray]:
    a = RNG.integers(LO, HI, size=n)
    # Bias half of the pairs to be close together so month-end rules are exercised.
    near = a + RNG.integers(-800, 800, size=n)
    b = np.where(RNG.random(n) < 0.5, near, RNG.integers(LO, HI, size=n))
    return a, np.clip(b, LO, HI)


def _month_end_pairs(n: int) -> tuple[np.ndarray, np.ndarray]:
    y = RNG.integers(1950, 2100, size=n)
    m = RNG.integers(1, 13, size=n)
    a = D.days_from_civil(y, m, D.days_in_month(y, m) - RNG.integers(0, 3, size=n))
    y2 = y + RNG.integers(0, 3, size=n)
    m2 = RNG.integers(1, 13, size=n)
    b = D.days_from_civil(y2, m2, D.days_in_month(y2, m2) - RNG.integers(0, 3, size=n))
    return a, b


def _check_parity(dc: DayCount, a: np.ndarray, b: np.ndarray) -> None:
    counter = QL_COUNTERS[dc]
    got_yf = year_fraction(dc, a, b)
    got_days = day_count(dc, a, b)
    for i in range(len(a)):
        d1, d2 = _ql_date(int(a[i])), _ql_date(int(b[i]))
        assert got_days[i] == counter.dayCount(d1, d2), (dc, d1, d2)
        assert abs(got_yf[i] - counter.yearFraction(d1, d2)) < 1e-14, (dc, d1, d2)


@pytest.mark.parametrize("dc", list(QL_COUNTERS))
def test_day_count_parity_with_quantlib(dc: DayCount) -> None:
    a, b = _random_pairs(20_000)
    _check_parity(dc, a, b)
    a, b = _month_end_pairs(20_000)
    _check_parity(dc, a, b)


@pytest.mark.slow
@pytest.mark.parametrize("dc", list(QL_COUNTERS))
def test_day_count_parity_with_quantlib_one_million(dc: DayCount) -> None:
    a, b = _random_pairs(500_000)
    _check_parity(dc, a, b)
    a, b = _month_end_pairs(500_000)
    _check_parity(dc, a, b)


def test_act_act_icma_regular_period_is_one_over_freq() -> None:
    start = D.iso_to_days("2024-01-15")
    end = D.iso_to_days("2024-07-15")
    yf = year_fraction(DayCount.ACT_ACT_ICMA, start, end, start, end, 2)
    assert float(yf) == pytest.approx(0.5, abs=1e-15)


def test_act_act_icma_parity_with_quantlib_reference_period() -> None:
    counter = ql.ActualActual(
        ql.ActualActual.ISMA,
        ql.Schedule(
            ql.Date(15, 1, 2020),
            ql.Date(15, 1, 2040),
            ql.Period(ql.Semiannual),
            ql.NullCalendar(),
            ql.Unadjusted,
            ql.Unadjusted,
            ql.DateGeneration.Backward,
            False,
        ),
    )
    starts = D.date_to_days(dt.date(2024, 1, 15))
    ends = D.date_to_days(dt.date(2024, 7, 15))
    for offset in (0, 1, 30, 100, 181):
        d1 = starts + offset
        d2 = ends
        want = counter.yearFraction(_ql_date(d1), _ql_date(d2), _ql_date(starts), _ql_date(ends))
        got = float(year_fraction(DayCount.ACT_ACT_ICMA, d1, d2, starts, ends, 2))
        assert got == pytest.approx(want, abs=1e-15)


def test_parse_day_count_aliases() -> None:
    assert parse_day_count("ACT/ACT") is DayCount.ACT_ACT_ISDA
    assert parse_day_count("act / 365 fixed") is DayCount.ACT_365F
    assert parse_day_count("30/360") is DayCount.THIRTY_360_BOND
    with pytest.raises(ValueError):
        parse_day_count("ACT/999")


def test_known_edge_cases() -> None:
    feb28 = D.iso_to_days("2023-02-28")
    mar31 = D.iso_to_days("2023-03-31")
    assert int(day_count(DayCount.THIRTY_E_360, feb28, mar31)) == 32
    leap_start = D.iso_to_days("2023-12-31")
    leap_end = D.iso_to_days("2024-12-31")
    assert float(year_fraction(DayCount.ACT_ACT_ISDA, leap_start, leap_end)) == pytest.approx(
        1 / 365 + 365 / 366, abs=1e-15
    )
