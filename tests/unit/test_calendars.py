"""Calendar and business-day convention tests, compared with QuantLib."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest
import QuantLib as ql

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.calendars import Calendar, calendar_from_dict, load_calendar

RNG = np.random.default_rng(777)
LO = D.date_to_days(dt.date(2000, 1, 1))
HI = D.date_to_days(dt.date(2060, 12, 31))

QL_BDC = {
    B.FOLLOWING: ql.Following,
    B.MODIFIED_FOLLOWING: ql.ModifiedFollowing,
    B.PRECEDING: ql.Preceding,
    B.MODIFIED_PRECEDING: ql.ModifiedPreceding,
    B.UNADJUSTED: ql.Unadjusted,
}


def _ql_date(z: int) -> ql.Date:
    d = D.days_to_date(z)
    return ql.Date(d.day, d.month, d.year)


def _custom_calendars() -> tuple[Calendar, ql.Calendar]:
    # Dense holiday set, including clusters, so that rolls cross month boundaries.
    holidays = sorted({int(v) for v in RNG.integers(LO, HI, size=1500)})
    cluster = D.iso_to_days("2030-03-28")
    holidays += [cluster, cluster + 1, cluster + 2, cluster + 3]
    holidays = sorted(set(holidays))
    cal = Calendar("custom", frozenset({5, 6}), np.array(holidays, dtype=np.int64))
    qcal = ql.BespokeCalendar("custom")
    qcal.addWeekend(ql.Saturday)
    qcal.addWeekend(ql.Sunday)
    for h in holidays:
        qcal.addHoliday(_ql_date(h))
    return cal, qcal


@pytest.mark.parametrize("bdc", list(B))
def test_adjust_matches_quantlib(bdc: B) -> None:
    cal, qcal = _custom_calendars()
    z = RNG.integers(LO, HI - 60, size=20_000)
    got = cal.adjust(z, bdc)
    for i in range(0, len(z), 1):
        want = qcal.adjust(_ql_date(int(z[i])), QL_BDC[bdc])
        assert _ql_date(int(got[i])) == want, (bdc, D.days_to_iso(int(z[i])))


def test_month_end_modified_following_crosses_back() -> None:
    cal = Calendar("t", frozenset({5, 6}), np.array([], dtype=np.int64))
    # 2025-05-31 is a Saturday. Following would give June 2, so modified following gives May 30.
    sat = D.iso_to_days("2025-05-31")
    assert D.days_to_iso(int(cal.adjust(sat, B.MODIFIED_FOLLOWING))) == "2025-05-30"
    assert D.days_to_iso(int(cal.adjust(sat, B.FOLLOWING))) == "2025-06-02"


def test_business_day_advance_matches_quantlib() -> None:
    cal, qcal = _custom_calendars()
    z = RNG.integers(LO, HI - 60, size=3000)
    for n in (0, 1, 2, 3, -1, -2):
        got = cal.add_business_days(z, n)
        for i in range(len(z)):
            start = _ql_date(int(z[i]))
            if n == 0:
                want = start
            else:
                want = qcal.advance(start, n, ql.Days)
            if n == 0:
                # Engine returns the date unchanged for n = 0, matching a zero-day advance.
                assert _ql_date(int(got[i])) == want
            else:
                assert _ql_date(int(got[i])) == want, (n, D.days_to_iso(int(z[i])))


def test_load_shipped_calendars() -> None:
    weekends = load_calendar("weekends")
    assert bool(weekends.is_business_day(D.iso_to_days("2025-06-02")))  # Monday
    assert not bool(weekends.is_business_day(D.iso_to_days("2025-06-01")))  # Sunday
    none = load_calendar("none")
    assert bool(none.is_business_day(D.iso_to_days("2025-06-01")))
    sample = load_calendar("sample_holidays")
    assert not bool(sample.is_business_day(D.iso_to_days("2025-12-25")))


def test_unknown_calendar_raises() -> None:
    with pytest.raises(ValueError):
        load_calendar("does_not_exist")


def test_calendar_from_dict_rejects_bad_weekday() -> None:
    with pytest.raises(ValueError):
        calendar_from_dict({"weekend": ["FUNDAY"], "holidays": []})


def test_all_holiday_calendar_raises_instead_of_looping() -> None:
    days = np.arange(D.iso_to_days("2025-01-01"), D.iso_to_days("2025-03-31"), dtype=np.int64)
    cal = Calendar("closed", frozenset(), days)
    with pytest.raises(ValueError):
        cal.following(D.iso_to_days("2025-01-10"))
