"""Curve pricing parity with a QuantLib discount curve and a zero spread."""

from __future__ import annotations

import datetime as dt

import numpy as np
import QuantLib as ql

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.curve import curve_from_points
from isobar.daycount import DayCount
from isobar.engine import ROW_OK, price_requests
from isobar.termsheet import PricingRequest, Quote, TermSheet
from tests.oracle.ql_ref import qd, ql_fixed_bond


def test_curve_pricing_matches_quantlib_with_spread() -> None:
    rng = np.random.default_rng(3)
    as_of = D.iso_to_days("2025-03-03")
    pillar_years = [0.5, 1, 2, 3, 5, 7, 10, 15]
    days = np.array([int(D.add_months(as_of, int(12 * t))) for t in pillar_years], dtype=np.int64)
    zeros = np.array([0.045, 0.046, 0.047, 0.048, 0.049, 0.0495, 0.05, 0.0505])
    curve = curve_from_points(as_of, days, zeros, "zero")
    ql_dates = [qd(as_of), *[qd(int(d)) for d in days]]
    t = (days - as_of) / 365.0
    dfs = [1.0, *np.exp(-zeros * t)]
    ql_curve = ql.DiscountCurve(ql_dates, dfs, ql.Actual365Fixed(), ql.NullCalendar())
    ql_curve.enableExtrapolation()
    for _ in range(60):
        years = int(rng.integers(2, 20))
        ts = TermSheet(
            coupon_rate=float(rng.uniform(0.02, 0.09)),
            frequency=int(rng.choice([1, 2, 4])),
            day_count=DayCount.ACT_ACT_ISDA,
            bdc=B.UNADJUSTED,
            calendar="none",
            issue_date=dt.date(2024, 9, 1),
            maturity_date=D.days_to_date(int(D.add_months(D.iso_to_days("2024-09-01"), 12 * years))),
        )
        spread = float(rng.uniform(-0.005, 0.03))
        settle = as_of + int(rng.integers(0, 60))
        out = price_requests(
            [
                PricingRequest(
                    termsheet=ts, quote=Quote(settlement_date=D.days_to_date(settle), spread=spread)
                )
            ],
            curve,
        )
        assert out.status[0] == ROW_OK
        bond, _ = ql_fixed_bond(ts)
        sd = qd(settle)
        ql.Settings.instance().evaluationDate = sd
        handle = ql.YieldTermStructureHandle(ql_curve)
        spreaded = ql.ZeroSpreadedTermStructure(
            handle, ql.QuoteHandle(ql.SimpleQuote(spread)), ql.Continuous, ql.NoFrequency
        )
        spreaded.enableExtrapolation()
        bond.setPricingEngine(ql.DiscountingBondEngine(ql.YieldTermStructureHandle(spreaded)))
        want_dirty = bond.dirtyPrice()
        assert abs(out.cols["dirty"][0] - want_dirty) < 1e-9, (out.cols["dirty"][0], want_dirty)
        # Z-spread round trip from the dirty price.
        back = price_requests(
            [
                PricingRequest(
                    termsheet=ts,
                    quote=Quote(
                        settlement_date=D.days_to_date(settle), dirty_price=float(out.cols["dirty"][0])
                    ),
                )
            ],
            curve,
        )
        assert abs(back.cols["z_spread"][0] - spread) < 1e-10
