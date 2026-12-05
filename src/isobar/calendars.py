"""Holiday calendars and business-day conventions.

Calendars are data. A calendar file is a JSON document with a weekend list and
a list of holiday dates. The engine ships no national holiday calendar (see
DECISIONS.md, D-06), so callers supply their own files.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from pathlib import Path

import numpy as np
import orjson
from numpy.typing import ArrayLike, NDArray

from isobar.dates import I64, as_i64, civil_from_days, iso_to_days, weekday

_MAX_ROLL_DAYS = 40

_WEEKDAY_NAMES = {"MON": 0, "TUE": 1, "WED": 2, "THU": 3, "FRI": 4, "SAT": 5, "SUN": 6}


class BusinessDayConvention(str, Enum):
    """Rules for moving a date that falls on a non-business day."""

    FOLLOWING = "following"
    MODIFIED_FOLLOWING = "modified_following"
    PRECEDING = "preceding"
    MODIFIED_PRECEDING = "modified_preceding"
    UNADJUSTED = "unadjusted"


def default_calendar_dir() -> Path:
    """Return the directory searched for calendar files."""
    override = os.environ.get("ISOBAR_CALENDAR_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parents[2] / "data" / "calendars"


@dataclass(frozen=True)
class Calendar:
    """A set of weekend weekdays and holiday dates."""

    name: str
    weekend: frozenset[int]
    holidays: I64  # sorted unique day numbers

    def is_business_day(self, z: ArrayLike) -> NDArray[np.bool_]:
        """Return True where the date is neither a weekend day nor a holiday."""
        zz = as_i64(z)
        wk = weekday(zz)
        weekend_mask = np.zeros(zz.shape, dtype=bool)
        for w in self.weekend:
            weekend_mask |= wk == w
        if self.holidays.size == 0:
            return ~weekend_mask
        idx = np.searchsorted(self.holidays, zz)
        idx_c = np.minimum(idx, self.holidays.size - 1)
        holiday_mask = self.holidays[idx_c] == zz
        result: NDArray[np.bool_] = ~(weekend_mask | holiday_mask)
        return result

    def _roll(self, z: ArrayLike, step: int) -> I64:
        cur = as_i64(z).copy()
        for _ in range(_MAX_ROLL_DAYS):
            bad = ~self.is_business_day(cur)
            if not bad.any():
                return cur
            cur = cur + step * bad.astype(np.int64)
        raise ValueError(f"calendar {self.name!r} has no business day within {_MAX_ROLL_DAYS} days")

    def following(self, z: ArrayLike) -> I64:
        """Move each date forward to the next business day (unchanged if already one)."""
        return self._roll(z, 1)

    def preceding(self, z: ArrayLike) -> I64:
        """Move each date back to the previous business day (unchanged if already one)."""
        return self._roll(z, -1)

    def adjust(self, z: ArrayLike, bdc: BusinessDayConvention) -> I64:
        """Apply a business-day convention."""
        zz = as_i64(z)
        if bdc is BusinessDayConvention.UNADJUSTED:
            return zz.copy()
        if bdc is BusinessDayConvention.FOLLOWING:
            return self.following(zz)
        if bdc is BusinessDayConvention.PRECEDING:
            return self.preceding(zz)
        _, m0, _ = civil_from_days(zz)
        if bdc is BusinessDayConvention.MODIFIED_FOLLOWING:
            first, second = self.following(zz), self.preceding(zz)
        else:
            first, second = self.preceding(zz), self.following(zz)
        _, m1, _ = civil_from_days(first)
        result: I64 = np.where(m1 != m0, second, first)
        return result

    def add_business_days(self, z: ArrayLike, n: int) -> I64:
        """Advance by n business days (n may be negative). n = 0 returns the date unchanged."""
        cur = as_i64(z).copy()
        step = 1 if n >= 0 else -1
        for _ in range(abs(n)):
            cur = self._roll(cur + step, step)
        return cur


def _parse_weekend(items: list[str]) -> frozenset[int]:
    out = set()
    for item in items:
        key = item.strip().upper()[:3]
        if key not in _WEEKDAY_NAMES:
            raise ValueError(f"unknown weekday name: {item!r}")
        out.add(_WEEKDAY_NAMES[key])
    return frozenset(out)


def calendar_from_dict(data: dict[str, object], default_name: str = "inline") -> Calendar:
    """Build a Calendar from a parsed JSON document."""
    name = str(data.get("name", default_name))
    weekend_raw = data.get("weekend", ["SAT", "SUN"])
    holidays_raw = data.get("holidays", [])
    if not isinstance(weekend_raw, list) or not isinstance(holidays_raw, list):
        raise ValueError("calendar 'weekend' and 'holidays' must be lists")
    weekend = _parse_weekend([str(w) for w in weekend_raw])
    days = np.array(sorted({iso_to_days(str(h)) for h in holidays_raw}), dtype=np.int64)
    return Calendar(name=name, weekend=weekend, holidays=days)


@lru_cache(maxsize=64)
def load_calendar(name: str, directory: str | None = None) -> Calendar:
    """Load a calendar by name from the calendar directory."""
    base = Path(directory) if directory else default_calendar_dir()
    path = base / f"{name.lower()}.json"
    if not path.is_file():
        raise ValueError(f"calendar {name!r} not found at {path}")
    parsed = orjson.loads(path.read_bytes())
    if not isinstance(parsed, dict):
        raise ValueError(f"calendar file {path} must contain a JSON object")
    return calendar_from_dict(parsed, default_name=name)
