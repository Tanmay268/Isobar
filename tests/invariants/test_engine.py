"""Engine-level invariants: quote consistency, options (I15), additivity (I11)."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.daycount import DayCount
from isobar.engine import ROW_OK, price_requests
from isobar.errors import InputError
from isobar.termsheet import OptionExercise, PricingRequest, Quote, TermSheet


def sheet(**kw: object) -> TermSheet:
    base: dict[str, object] = {
        "coupon_rate": 0.07,
        "frequency": 2,
        "day_count": DayCount.THIRTY_360_BOND,
        "bdc": B.UNADJUSTED,
        "calendar": "none",
        "issue_date": dt.date(2023, 1, 15),
        "maturity_date": dt.date(2033, 1, 15),
    }
    base.update(kw)
    return TermSheet(**base)  # type: ignore[arg-type]


def req(ts: TermSheet, settle: str = "2025-04-02", **quote: float) -> PricingRequest:
    return PricingRequest(termsheet=ts, quote=Quote(settlement_date=dt.date.fromisoformat(settle), **quote))


def test_clean_dirty_yield_quotes_agree_i2() -> None:
    ts = sheet()
    base = price_requests([req(ts, **{"yield": 0.065})])
    assert base.status[0] == ROW_OK
    c = base.cols
    assert c["clean"][0] + c["accrued"][0] == pytest.approx(c["dirty"][0], abs=1e-12)
    by_clean = price_requests([req(ts, clean_price=float(c["clean"][0]))])
    by_dirty = price_requests([req(ts, dirty_price=float(c["dirty"][0]))])
    assert by_clean.cols["yield_"][0] == pytest.approx(0.065, abs=1e-12)
    assert by_dirty.cols["yield_"][0] == pytest.approx(0.065, abs=1e-12)


def test_par_bond_on_coupon_date_i4() -> None:
    ts = sheet()
    out = price_requests([req(ts, "2025-07-15", **{"yield": 0.07})])
    assert out.cols["clean"][0] == pytest.approx(100.0, abs=1e-9)
    assert out.cols["accrued"][0] == 0.0


def test_portfolio_additivity_i11() -> None:
    sheets = [
        sheet(coupon_rate=r, maturity_date=dt.date(2030 + k, 1, 15)) for k, r in enumerate((0.05, 0.06, 0.08))
    ]
    face = (10.0, 2.5, 7.0)
    together = price_requests([req(s, **{"yield": 0.06}) for s in sheets])
    total = sum(f * together.cols["dirty"][i] / 100 for i, f in enumerate(face))
    parts = 0.0
    for i, s in enumerate(sheets):
        one = price_requests([req(s, **{"yield": 0.06})])
        parts += face[i] * one.cols["dirty"][0] / 100
    assert total == parts  # exact: bond results do not depend on batch mates


def test_callable_yield_to_worst_i15() -> None:
    ts = sheet(
        calls=[
            OptionExercise(date=dt.date(2028, 1, 15), price=100.0),
            OptionExercise(date=dt.date(2030, 1, 15), price=100.0),
        ]
    )
    # Price above par: calls are the worst case, the earliest call has the lowest yield.
    out = price_requests([req(ts, clean_price=108.0)])
    c = out.cols
    assert out.status[0] == ROW_OK and c["has_ytw"][0]
    assert c["ytw"][0] <= c["yield_"][0] + 1e-15
    assert D.days_to_iso(int(c["ytw_date"][0])) == "2028-01-15"
    # Price below par: maturity is the worst case.
    low = price_requests([req(ts, clean_price=92.0)])
    assert low.cols["ytw"][0] == pytest.approx(low.cols["yield_"][0], abs=1e-15)
    assert D.days_to_iso(int(low.cols["ytw_date"][0])) == "2033-01-15"


def test_worst_flips_between_call_and_maturity_as_price_moves() -> None:
    ts = sheet(calls=[OptionExercise(date=dt.date(2029, 1, 15), price=100.0)])
    dates = {}
    for px in (85.0, 95.0, 100.5, 105.0, 115.0):
        out = price_requests([req(ts, clean_price=px)])
        dates[px] = D.days_to_iso(int(out.cols["ytw_date"][0]))
    assert dates[85.0] == "2033-01-15" and dates[115.0] == "2029-01-15"


def test_puttable_yield_to_best() -> None:
    ts = sheet(puts=[OptionExercise(date=dt.date(2028, 1, 15), price=100.0)])
    out = price_requests([req(ts, clean_price=90.0)])
    c = out.cols
    assert c["has_ytb"][0] and not c["has_ytw"][0]
    assert c["ytb"][0] >= c["yield_"][0]
    assert D.days_to_iso(int(c["ytb_date"][0])) == "2028-01-15"


def test_high_exercise_price_never_binds_ytw() -> None:
    ts = sheet(calls=[OptionExercise(date=dt.date(2028, 1, 15), price=1000.0)])
    out = price_requests([req(ts, clean_price=100.0)])
    assert out.cols["ytw"][0] == out.cols["yield_"][0]


def test_invalid_rows_do_not_poison_the_batch() -> None:
    good = req(sheet(), **{"yield": 0.06})
    matured = req(sheet(), "2034-01-15", **{"yield": 0.06})
    bad = InputError("broken row", 3)
    out = price_requests([good, matured, bad, good])
    assert list(out.status) == [0, 2, 1, 0]
    assert out.cols["dirty"][0] == out.cols["dirty"][3]
    assert "maturity" in out.message[1] and out.message[2].startswith("row 3")
    assert np.isfinite(out.cols["dirty"]).all()


def test_spread_quote_without_curve_is_an_error_not_a_crash() -> None:
    out = price_requests([req(sheet(), spread=0.01)])
    assert out.status[0] == 2 and "curve" in out.message[0]


def test_unreachable_price_gives_solver_failure_message() -> None:
    out = price_requests([req(sheet(maturity_date=dt.date(2026, 1, 15)), clean_price=1e9)])
    assert out.status[0] == 2 and out.message[0].startswith("solver:")


def test_trade_date_settles_after_business_day_lag() -> None:
    ts = sheet(calendar="weekends", settlement_lag=2, bdc=B.FOLLOWING)
    friday = dt.date(2025, 4, 4)
    by_trade = price_requests(
        [PricingRequest(termsheet=ts, quote=Quote(trade_date=friday, **{"yield": 0.065}))]
    )
    assert by_trade.status[0] == ROW_OK
    assert D.days_to_iso(int(by_trade.cols["settle"][0])) == "2025-04-08"  # Friday plus two business days
    direct = price_requests([req(ts, "2025-04-08", **{"yield": 0.065})])
    assert by_trade.cols["dirty"][0] == direct.cols["dirty"][0]
