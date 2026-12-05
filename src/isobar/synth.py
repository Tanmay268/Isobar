"""Seeded generator of varied bonds, used by verification, benchmarks and tests.

The generator covers every convention the engine supports. It uses NumPy's PCG64 generator, so a
seed gives the same bonds on every machine for a pinned NumPy version.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import numpy as np

from isobar import dates as D
from isobar.calendars import BusinessDayConvention
from isobar.compile import compile_term_sheet
from isobar.daycount import DayCount
from isobar.errors import ScheduleError
from isobar.termsheet import (
    Amortization,
    CouponStep,
    CouponType,
    Direction,
    OptionExercise,
    PricingRequest,
    Quote,
    StubRule,
    TermSheet,
)

_CALENDARS = ("none", "weekends", "sample_holidays")
_FREQS = (1, 2, 2, 2, 4, 4, 12)
_DAY_COUNTS = list(DayCount)
_BDCS = list(BusinessDayConvention)


def _date(z: int) -> dt.date:
    return D.days_to_date(z)


def random_term_sheet(
    rng: np.random.Generator,
    *,
    options: bool = True,
    exotic: bool = True,
    max_years: int = 30,
) -> TermSheet:
    """Return one valid random term sheet. Retries until the schedule compiles."""
    while True:
        try:
            # _draw compiles intermediate schedules too, so it belongs inside the try block.
            ts = _draw(rng, options, exotic, max_years)
            compile_term_sheet(ts)
        except ScheduleError:
            continue
        return ts


def _draw(rng: np.random.Generator, options: bool, exotic: bool, max_years: int) -> TermSheet:
    freq = int(_FREQS[int(rng.integers(0, len(_FREQS)))])
    issue = int(rng.integers(D.iso_to_days("2000-01-01"), D.iso_to_days("2040-01-01")))
    months = int(rng.integers(6, 12 * max_years + 1))
    maturity = int(D.add_months(issue, months))
    day_count = _DAY_COUNTS[int(rng.integers(0, len(_DAY_COUNTS)))]
    kind = rng.random()
    zero = exotic and kind < 0.06
    step_up = exotic and 0.06 <= kind < 0.16
    fields: dict[str, Any] = {
        "frequency": freq,
        "day_count": day_count,
        "bdc": _BDCS[int(rng.integers(0, len(_BDCS)))],
        "calendar": _CALENDARS[int(rng.integers(0, len(_CALENDARS)))],
        "issue_date": _date(issue),
        "maturity_date": _date(maturity),
        "end_of_month": bool(rng.random() < 0.15),
        "redemption": float(rng.choice([100.0] * 6 + [97.5, 102.0, 105.0])),
        "coupon_rate": round(float(rng.uniform(0.0, 0.14)), 5),
    }
    if exotic and rng.random() < 0.18:
        fields["direction"] = Direction.FORWARD
    if exotic and rng.random() < 0.15:
        fields["stub"] = StubRule.LONG
    if day_count is not DayCount.ACT_ACT_ICMA and rng.random() < 0.1:
        fields["accrual_adjusted"] = True
    if exotic and rng.random() < 0.12:
        fields["ex_coupon_days"] = int(rng.integers(1, 15))
    if zero:
        fields.update(coupon_type=CouponType.ZERO, coupon_rate=0.0)
        for k in ("end_of_month", "ex_coupon_days", "stub", "direction"):
            fields.pop(k, None)
        if day_count is DayCount.ACT_ACT_ICMA:
            fields["day_count"] = DayCount.ACT_ACT_ISDA
        fields["accrual_adjusted"] = False
        return TermSheet(**fields)
    base = TermSheet(**fields)
    skel = compile_term_sheet(base)
    grid = [int(g) for g in skel.grid]
    n = skel.n
    if step_up and n >= 4:
        picks = sorted({int(rng.integers(1, n - 1)) for _ in range(int(rng.integers(1, 4)))})
        rate = float(fields["coupon_rate"])
        steps = [
            CouponStep(from_date=_date(grid[i]), rate=round(min(rate + 0.005 * (j + 1), 0.2), 5))
            for j, i in enumerate(picks)
        ]
        fields.update(coupon_type=CouponType.STEP_UP, coupon_steps=steps)
    if exotic and rng.random() < 0.08 and n >= 5:
        picks = sorted({int(rng.integers(1, n - 1)) for _ in range(int(rng.integers(1, 4)))})
        frac = 0.8 / (len(picks) + 1)
        fields["amortization"] = [Amortization(date=_date(grid[i]), fraction=round(frac, 4)) for i in picks]
    if options and rng.random() < 0.1 and n >= 5:
        picks = sorted({int(rng.integers(1, n - 1)) for _ in range(int(rng.integers(1, 3)))})
        key = "calls" if rng.random() < 0.7 else "puts"
        fields[key] = [
            OptionExercise(date=_date(grid[i]), price=float(rng.choice([100.0, 101.0, 102.5]))) for i in picks
        ]
    return TermSheet(**fields)


def random_request(rng: np.random.Generator, **kw: Any) -> PricingRequest:
    """One random term sheet with a settlement date inside its life and a yield or price quote."""
    ts = random_term_sheet(rng, **kw)
    lo = D.date_to_days(ts.issue_date)
    hi = D.date_to_days(ts.maturity_date) - 1
    settle = _date(int(rng.integers(lo, hi)))
    pick = rng.random()
    if pick < 0.7:
        q = Quote(settlement_date=settle, **{"yield": round(float(rng.uniform(-0.005, 0.18)), 6)})
    elif pick < 0.9:
        q = Quote(settlement_date=settle, clean_price=round(float(rng.uniform(70.0, 125.0)), 4))
    else:
        q = Quote(settlement_date=settle, dirty_price=round(float(rng.uniform(70.0, 125.0)), 4))
    return PricingRequest(termsheet=ts, quote=q)


def random_requests(n: int, seed: int, **kw: Any) -> list[PricingRequest]:
    """Return n random requests for a seed."""
    rng = np.random.default_rng(seed)
    return [random_request(rng, **kw) for _ in range(n)]
