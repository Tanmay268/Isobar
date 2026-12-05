"""Day-count conventions.

All functions are vectorized over int64 day-number arrays. A convention yields
a day count and a year fraction for a date interval.
"""

from __future__ import annotations

from enum import Enum

import numpy as np
from numpy.typing import ArrayLike, NDArray

from isobar.dates import I64, as_i64, civil_from_days, days_from_civil, days_in_month, days_in_year

F64 = NDArray[np.float64]


class DayCount(str, Enum):
    """Supported day-count conventions."""

    THIRTY_360_US = "30/360US"
    THIRTY_360_BOND = "30/360BB"
    THIRTY_E_360 = "30E/360"
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_ACT_ICMA = "ACT/ACT ICMA"


# Accepted spellings, normalized to the enum. Keys are upper case with spaces removed.
_ALIASES: dict[str, DayCount] = {
    "30/360": DayCount.THIRTY_360_BOND,
    "30/360US": DayCount.THIRTY_360_US,
    "30/360NASD": DayCount.THIRTY_360_US,
    "30/360BB": DayCount.THIRTY_360_BOND,
    "30/360BONDBASIS": DayCount.THIRTY_360_BOND,
    "30/360ISMA": DayCount.THIRTY_360_BOND,
    "30E/360": DayCount.THIRTY_E_360,
    "30/360E": DayCount.THIRTY_E_360,
    "30/360EUROPEAN": DayCount.THIRTY_E_360,
    "ACT/360": DayCount.ACT_360,
    "ACTUAL/360": DayCount.ACT_360,
    "ACT/365F": DayCount.ACT_365F,
    "ACT/365": DayCount.ACT_365F,
    "ACT/365FIXED": DayCount.ACT_365F,
    "ACTUAL/365": DayCount.ACT_365F,
    "ACT/ACTISDA": DayCount.ACT_ACT_ISDA,
    "ACT/ACT": DayCount.ACT_ACT_ISDA,
    "ACTUAL/ACTUAL": DayCount.ACT_ACT_ISDA,
    "ACT/ACTICMA": DayCount.ACT_ACT_ICMA,
    "ACT/ACTISMA": DayCount.ACT_ACT_ICMA,
    "ACT/ACTBOND": DayCount.ACT_ACT_ICMA,
}


def parse_day_count(text: str) -> DayCount:
    """Parse a day-count name. Raises ValueError for unknown names."""
    key = text.upper().replace(" ", "")
    try:
        return _ALIASES[key]
    except KeyError as exc:
        raise ValueError(f"unknown day count: {text!r}") from exc


def _thirty_360_days(
    d1: ArrayLike, d2: ArrayLike, variant: DayCount
) -> I64:
    y1, m1, dd1 = civil_from_days(d1)
    y2, m2, dd2 = civil_from_days(d2)
    dd1 = dd1.copy()
    dd2 = dd2.copy()
    if variant is DayCount.THIRTY_360_US:
        last_feb1 = (m1 == 2) & (dd1 == days_in_month(y1, m1))
        last_feb2 = (m2 == 2) & (dd2 == days_in_month(y2, m2))
        dd2 = np.where(last_feb1 & last_feb2, 30, dd2)
        dd1 = np.where(last_feb1, 30, dd1)
        dd2 = np.where((dd2 == 31) & (dd1 >= 30), 30, dd2)
        dd1 = np.where(dd1 == 31, 30, dd1)
    elif variant is DayCount.THIRTY_360_BOND:
        dd1 = np.where(dd1 == 31, 30, dd1)
        dd2 = np.where((dd2 == 31) & (dd1 == 30), 30, dd2)
    else:  # 30E/360
        dd1 = np.where(dd1 == 31, 30, dd1)
        dd2 = np.where(dd2 == 31, 30, dd2)
    result: I64 = 360 * (y2 - y1) + 30 * (m2 - m1) + (dd2 - dd1)
    return result


def day_count(dc: DayCount, d1: ArrayLike, d2: ArrayLike) -> I64:
    """Return the number of days between d1 and d2 under the convention."""
    if dc in (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BOND, DayCount.THIRTY_E_360):
        return _thirty_360_days(d1, d2, dc)
    result: I64 = as_i64(d2) - as_i64(d1)
    return result


def _act_act_isda(d1: ArrayLike, d2: ArrayLike) -> F64:
    a = as_i64(d1)
    b = as_i64(d2)
    swap = a > b
    lo = np.where(swap, b, a)
    hi = np.where(swap, a, b)
    y1, _, _ = civil_from_days(lo)
    y2, _, _ = civil_from_days(hi)
    same = y1 == y2
    dib1 = days_in_year(y1).astype(np.float64)
    dib2 = days_in_year(y2).astype(np.float64)
    start_next = days_from_civil(y1 + 1, 1, 1)
    start_last = days_from_civil(y2, 1, 1)
    same_year = (hi - lo) / dib1
    multi = (y2 - y1 - 1).astype(np.float64) + (start_next - lo) / dib1 + (hi - start_last) / dib2
    frac: F64 = np.where(same, same_year, multi)
    return np.where(swap, -frac, frac)


def year_fraction(
    dc: DayCount,
    d1: ArrayLike,
    d2: ArrayLike,
    ref_start: ArrayLike | None = None,
    ref_end: ArrayLike | None = None,
    freq: ArrayLike | None = None,
) -> F64:
    """Return the year fraction between d1 and d2.

    ACT/ACT ICMA needs the reference period (ref_start, ref_end) and the number
    of periods per year (freq). Other conventions ignore these arguments.
    """
    if dc is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(d1, d2)
    if dc is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or freq is None:
            raise ValueError("ACT/ACT ICMA requires ref_start, ref_end and freq")
        days = (as_i64(d2) - as_i64(d1)).astype(np.float64)
        ref_days = (as_i64(ref_end) - as_i64(ref_start)).astype(np.float64)
        result_icma: F64 = days / (np.asarray(freq, dtype=np.float64) * ref_days)
        return result_icma
    days_i = day_count(dc, d1, d2).astype(np.float64)
    if dc is DayCount.ACT_365F:
        result365: F64 = days_i / 365.0
        return result365
    result360: F64 = days_i / 360.0
    return result360
