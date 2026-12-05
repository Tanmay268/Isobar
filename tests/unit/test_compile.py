"""Schedule compiler behaviour tests."""

from __future__ import annotations

import datetime as dt

import numpy as np
import pytest

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.compile import (
    STATUS_BEFORE_ISSUE,
    STATUS_MATURED,
    STATUS_OK,
    build_block,
    build_skeleton,
    compile_term_sheet,
    generate_grid,
    row_spec,
    skeleton_key,
)
from isobar.daycount import DayCount
from isobar.errors import ScheduleError
from isobar.termsheet import Amortization, Direction, OptionExercise, StubRule, TermSheet


def make(**kw: object) -> TermSheet:
    base: dict[str, object] = {
        "coupon_rate": 0.06,
        "frequency": 2,
        "day_count": DayCount.THIRTY_360_BOND,
        "bdc": B.UNADJUSTED,
        "calendar": "none",
        "issue_date": dt.date(2024, 3, 10),
        "maturity_date": dt.date(2029, 1, 15),
    }
    base.update(kw)
    return TermSheet(**base)  # type: ignore[arg-type]


def iso(days: list[int]) -> list[str]:
    return [D.days_to_iso(d) for d in days]


def test_short_first_stub_backward() -> None:
    grid, first_stub, last_stub = generate_grid(skeleton_key(make()))
    assert iso(grid)[:3] == ["2024-03-10", "2024-07-15", "2025-01-15"]
    assert first_stub and not last_stub


def test_long_first_stub_drops_earliest_regular_date() -> None:
    grid, _, _ = generate_grid(skeleton_key(make(stub=StubRule.LONG)))
    assert iso(grid)[:2] == ["2024-03-10", "2025-01-15"]


def test_implicit_long_equals_explicit_first_coupon() -> None:
    implicit, _, _ = generate_grid(skeleton_key(make(stub=StubRule.LONG)))
    explicit, _, _ = generate_grid(skeleton_key(make(first_coupon_date=dt.date(2025, 1, 15))))
    assert implicit == explicit


def test_forward_generation_leaves_last_stub() -> None:
    ts = make(direction=Direction.FORWARD, maturity_date=dt.date(2029, 1, 15))
    grid, first_stub, last_stub = generate_grid(skeleton_key(ts))
    assert iso(grid)[-3:] == ["2028-03-10", "2028-09-10", "2029-01-15"]
    assert last_stub and not first_stub


def test_first_coupon_off_grid_is_rejected() -> None:
    with pytest.raises(ScheduleError):
        build_skeleton(skeleton_key(make(first_coupon_date=dt.date(2024, 9, 1))))


def test_amortization_date_must_be_coupon_date() -> None:
    ts = make(amortization=[Amortization(date=dt.date(2026, 2, 2), fraction=0.1)])
    with pytest.raises(ScheduleError):
        compile_term_sheet(ts)


def test_option_date_must_be_coupon_date() -> None:
    ts = make(calls=[OptionExercise(date=dt.date(2026, 2, 2), price=100)])
    with pytest.raises(ScheduleError):
        compile_term_sheet(ts)


def test_skeleton_is_cached_by_key() -> None:
    a = compile_term_sheet(make(coupon_rate=0.05))
    b = compile_term_sheet(make(coupon_rate=0.09))
    assert a is b  # the coupon rate is not part of the skeleton


def test_principal_conservation_with_amortization() -> None:
    ts = make(
        amortization=[
            Amortization(date=dt.date(2025, 1, 15), fraction=0.25),
            Amortization(date=dt.date(2026, 1, 15), fraction=0.25),
        ]
    )
    sk = compile_term_sheet(ts)
    assert float(sk.prin_par.sum()) == pytest.approx(1.0, abs=1e-15)
    assert float(sk.out_start[0]) == 1.0 and float(sk.out_after[-1]) == 0.0


def test_pay_dates_follow_business_day_rule() -> None:
    ts = make(bdc=B.FOLLOWING, calendar="weekends", maturity_date=dt.date(2029, 1, 14))
    sk = compile_term_sheet(ts)
    assert all(D.weekday(int(p)) < 5 for p in sk.pay)


def test_block_status_codes() -> None:
    ts = make()
    issue = D.date_to_days(ts.issue_date)
    mat = D.date_to_days(ts.maturity_date)
    block = build_block([row_spec(ts, issue - 5), row_spec(ts, mat), row_spec(ts, issue + 40)])
    assert list(block.status) == [STATUS_BEFORE_ISSUE, STATUS_MATURED, STATUS_OK]
    assert float(block.amt[:, 0].sum()) == 0.0


def test_accrued_zero_on_coupon_date_and_full_before_next() -> None:
    ts = make(issue_date=dt.date(2024, 1, 15), maturity_date=dt.date(2029, 1, 15))
    coupon_date = D.iso_to_days("2025-01-15")
    block = build_block([row_spec(ts, coupon_date), row_spec(ts, coupon_date - 1)])
    assert float(block.ai[0]) == 0.0
    assert 2.9 < float(block.ai[1]) < 3.0  # almost the full 3.0 semi-annual coupon


def test_ex_coupon_accrued_is_negative() -> None:
    ts = make(issue_date=dt.date(2024, 1, 15), maturity_date=dt.date(2029, 1, 15), ex_coupon_days=7)
    block = build_block([row_spec(ts, D.iso_to_days("2025-01-10"))])
    assert float(block.ai[0]) < 0.0


def test_result_independent_of_batch_composition_and_padding() -> None:
    a = make()
    b = make(maturity_date=dt.date(2054, 1, 15), frequency=12)
    settle = D.iso_to_days("2025-06-01")
    solo = build_block([row_spec(a, settle)])
    both = build_block([row_spec(b, settle), row_spec(a, settle)])
    n = solo.amt.shape[0]
    assert np.array_equal(solo.amt[:, 0], both.amt[:n, 1])
    assert np.array_equal(solo.x[:, 0], both.x[:n, 1])
    assert not both.amt[n:, 1].any()
