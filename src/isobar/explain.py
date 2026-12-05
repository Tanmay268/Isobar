"""Explanations of what the engine did: schedules, option yields, day counts and calendars.

These functions return plain dictionaries and lists for the dashboard and for scripts. They use the
same compiler and solver as pricing, so what they show is what the engine computed.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from isobar.calendars import BusinessDayConvention, Calendar, default_calendar_dir, load_calendar
from isobar.compile import (
    _rate_matrix,
    build_block,
    compile_term_sheet,
    resolve_settlement,
    row_spec,
)
from isobar.curve import Curve
from isobar.dates import date_to_days, days_to_iso, iso_to_days, weekday
from isobar.daycount import DayCount, day_count, year_fraction
from isobar.engine import ROW_OK, price_requests
from isobar.errors import InputError, PricingError
from isobar.solve import SOLVED, solve_yield
from isobar.termsheet import PricingRequest, TermSheet

WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def schedule_table(ts: TermSheet) -> list[dict[str, Any]]:
    """One row per coupon period: dates, the effect of the business-day rule, and the amounts.

    Amounts are per 100 of the original face before any redemption premium. `moved_days` is the
    number of calendar days between the scheduled coupon date and the payment date.
    """
    sk = compile_term_sheet(ts)
    spec = row_spec(ts, int(sk.grid[0]))
    rates = _rate_matrix([spec], sk.n, sk)[:, 0]
    rows: list[dict[str, Any]] = []
    for i in range(sk.n):
        coupon = 100.0 * float(rates[i]) * float(sk.cf[i])
        principal = 100.0 * float(sk.prin_par[i])
        if i == sk.n - 1:
            principal *= ts.redemption / 100.0
        rows.append(
            {
                "period": i + 1,
                "accrual_start": days_to_iso(int(sk.acc_start[i])),
                "accrual_end": days_to_iso(int(sk.acc_end[i])),
                "scheduled_date": days_to_iso(int(sk.grid[i + 1])),
                "payment_date": days_to_iso(int(sk.pay[i])),
                "moved_days": int(sk.pay[i] - sk.grid[i + 1]),
                "ex_coupon_date": days_to_iso(int(sk.ex_date[i])) if ts.ex_coupon_days else None,
                "year_fraction": float(sk.yf[i]),
                "rate": float(rates[i]),
                "coupon": coupon,
                "principal": principal,
                "outstanding_start": float(sk.out_start[i]),
                "length_days": int(sk.grid[i + 1] - sk.grid[i]),
            }
        )
    return rows


def option_yields(req: PricingRequest, curve: Curve | None = None) -> list[dict[str, Any]]:
    """Yield to maturity and to every call and put date for a bond that has exercise dates."""
    ts = req.termsheet
    if not ts.calls and not ts.puts:
        return []
    res = price_requests([req], curve)
    if res.status[0] != ROW_OK:
        raise PricingError(res.message[0])
    q = req.quote
    settle = resolve_settlement(
        ts,
        None if q.settlement_date is None else date_to_days(q.settlement_date),
        None if q.trade_date is None else date_to_days(q.trade_date),
    )
    sk = compile_term_sheet(ts)
    pv = float(res.cols["dirty"][0] * res.cols["outstanding"][0])
    specs = []
    meta: list[dict[str, Any]] = []
    for j, c in zip(sk.call_idx, ts.calls, strict=True):
        specs.append(row_spec(ts, settle, j, c.price))
        meta.append({"kind": "call", "date": days_to_iso(int(sk.pay[j])), "price": c.price})
    for j, p in zip(sk.put_idx, ts.puts, strict=True):
        specs.append(row_spec(ts, settle, j, p.price))
        meta.append({"kind": "put", "date": days_to_iso(int(sk.pay[j])), "price": p.price})
    block = build_block(specs)
    sol = solve_yield(block, np.full(len(specs), pv))
    out: list[dict[str, Any]] = [
        {
            "kind": "maturity",
            "date": days_to_iso(int(sk.pay[-1])),
            "price": ts.redemption,
            "yield": float(res.cols["yield_"][0]),
            "solved": True,
        }
    ]
    for m, y, st in zip(meta, sol.value, sol.status, strict=True):
        out.append({**m, "yield": float(y) if st == SOLVED else None, "solved": bool(st == SOLVED)})
    return out


def daycount_table(
    start: str,
    end: str,
    ref_start: str | None = None,
    ref_end: str | None = None,
    frequency: int | None = None,
) -> list[dict[str, Any]]:
    """Days and year fraction between two dates under every day-count convention.

    ACT/ACT ICMA needs a reference period and a frequency. It is listed as unavailable without them.
    """
    d1, d2 = iso_to_days(start), iso_to_days(end)
    rows: list[dict[str, Any]] = []
    for dc in DayCount:
        if dc is DayCount.ACT_ACT_ICMA:
            if ref_start and ref_end and frequency:
                yf = float(year_fraction(dc, d1, d2, iso_to_days(ref_start), iso_to_days(ref_end), frequency))
                rows.append({"day_count": dc.value, "days": d2 - d1, "year_fraction": yf, "note": ""})
            else:
                rows.append(
                    {
                        "day_count": dc.value,
                        "days": None,
                        "year_fraction": None,
                        "note": "needs a reference period and a frequency",
                    }
                )
            continue
        rows.append(
            {
                "day_count": dc.value,
                "days": int(day_count(dc, d1, d2)),
                "year_fraction": float(year_fraction(dc, d1, d2)),
                "note": "",
            }
        )
    return rows


def list_calendars() -> list[str]:
    """Names of the calendar files available to term sheets."""
    base = default_calendar_dir()
    return sorted(p.stem for p in base.glob("*.json")) if base.is_dir() else []


def calendar_table(name: str, date: str, extra_holidays: list[str] | None = None) -> dict[str, Any]:
    """How each business-day convention moves a date, and a strip of days around it."""
    try:
        base = load_calendar(name)
    except ValueError as exc:
        raise InputError(str(exc), 0, "calendar") from exc
    extra = sorted({iso_to_days(h) for h in (extra_holidays or [])})
    holidays = np.union1d(base.holidays, np.array(extra, dtype=np.int64)).astype(np.int64)
    cal = Calendar(base.name, base.weekend, holidays)
    z = iso_to_days(date)
    adjusted = []
    for bdc in BusinessDayConvention:
        out = int(cal.adjust(z, bdc))
        adjusted.append({"convention": bdc.value, "date": days_to_iso(out), "moved_days": out - z})
    strip = []
    for k in range(-7, 22):
        d = z + k
        wk = int(weekday(d))
        is_weekend = wk in cal.weekend
        is_holiday = bool(np.isin(d, cal.holidays))
        strip.append(
            {
                "date": days_to_iso(d),
                "weekday": WEEKDAYS[wk],
                "business_day": bool(cal.is_business_day(d)),
                "reason": "holiday" if is_holiday else ("weekend" if is_weekend else ""),
                "selected": k == 0,
            }
        )
    return {"calendar": name, "date": date, "adjusted": adjusted, "strip": strip}
