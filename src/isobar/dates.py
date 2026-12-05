"""Vectorized integer-day date arithmetic.

Dates are stored as int64 day numbers counted from 1970-01-01 (day 0). The
conversions use the days-from-civil algorithm, which is exact for the proleptic
Gregorian calendar and needs only integer arithmetic.
"""

from __future__ import annotations

import datetime as _dt
from typing import Any

import numpy as np
from numpy.typing import ArrayLike, NDArray

I64 = NDArray[np.int64]

_EPOCH_ORDINAL = _dt.date(1970, 1, 1).toordinal()

# Cumulative days before each month in a non-leap year, index 1..12.
_DAYS_IN_MONTH = np.array([0, 31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31], dtype=np.int64)


def as_i64(x: ArrayLike) -> I64:
    """Convert input to an int64 array without changing its shape."""
    return np.asarray(x, dtype=np.int64)


def days_from_civil(y: ArrayLike, m: ArrayLike, d: ArrayLike) -> I64:
    """Convert (year, month, day) to day numbers since 1970-01-01."""
    yy = as_i64(y)
    mm = as_i64(m)
    dd = as_i64(d)
    yy = yy - (mm <= 2)
    era = np.floor_divide(yy, 400)
    yoe = yy - era * 400
    mp = (mm + 9) % 12
    doy = (153 * mp + 2) // 5 + dd - 1
    doe = yoe * 365 + yoe // 4 - yoe // 100 + doy
    result: I64 = era * 146097 + doe - 719468
    return result


def civil_from_days(z: ArrayLike) -> tuple[I64, I64, I64]:
    """Convert day numbers to (year, month, day) arrays."""
    zz = as_i64(z) + 719468
    era = np.floor_divide(zz, 146097)
    doe = zz - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    y = yoe + era * 400
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    d = doy - (153 * mp + 2) // 5 + 1
    m = np.where(mp < 10, mp + 3, mp - 9)
    y = y + (m <= 2)
    return y, m, d


def is_leap(y: ArrayLike) -> NDArray[np.bool_]:
    """Return True where the year is a leap year."""
    yy = as_i64(y)
    result: NDArray[np.bool_] = (yy % 4 == 0) & ((yy % 100 != 0) | (yy % 400 == 0))
    return result


def days_in_month(y: ArrayLike, m: ArrayLike) -> I64:
    """Return the number of days in each (year, month)."""
    mm = as_i64(m)
    base = _DAYS_IN_MONTH[mm]
    result: I64 = base + ((mm == 2) & is_leap(y)).astype(np.int64)
    return result


def days_in_year(y: ArrayLike) -> I64:
    """Return 366 for leap years and 365 otherwise."""
    result: I64 = 365 + is_leap(y).astype(np.int64)
    return result


def weekday(z: ArrayLike) -> I64:
    """Return the weekday of each day number, Monday = 0 and Sunday = 6."""
    # 1970-01-01 was a Thursday (weekday 3).
    result: I64 = (as_i64(z) + 3) % 7
    return result


def add_months(z: ArrayLike, n: ArrayLike) -> I64:
    """Add n calendar months, clamping the day to the end of the target month."""
    y, m, d = civil_from_days(z)
    total = y * 12 + (m - 1) + as_i64(n)
    y2 = np.floor_divide(total, 12)
    m2 = total - y2 * 12 + 1
    d2 = np.minimum(d, days_in_month(y2, m2))
    return days_from_civil(y2, m2, d2)


def end_of_month(z: ArrayLike) -> I64:
    """Return the last day of the month containing each date."""
    y, m, _ = civil_from_days(z)
    return days_from_civil(y, m, days_in_month(y, m))


def is_end_of_month(z: ArrayLike) -> NDArray[np.bool_]:
    """Return True where the date is the last day of its month."""
    y, m, d = civil_from_days(z)
    result: NDArray[np.bool_] = d == days_in_month(y, m)
    return result


def date_to_days(d: _dt.date) -> int:
    """Convert a datetime.date to a day number (scalar, for I/O boundaries)."""
    return d.toordinal() - _EPOCH_ORDINAL


def days_to_date(z: int | np.integer[Any]) -> _dt.date:
    """Convert a scalar day number to a datetime.date (for I/O boundaries)."""
    return _dt.date.fromordinal(int(z) + _EPOCH_ORDINAL)


def iso_to_days(s: str) -> int:
    """Parse an ISO date string (YYYY-MM-DD) into a day number."""
    return date_to_days(_dt.date.fromisoformat(s))


def days_to_iso(z: int | np.integer[Any]) -> str:
    """Format a day number as YYYY-MM-DD."""
    return days_to_date(z).isoformat()
