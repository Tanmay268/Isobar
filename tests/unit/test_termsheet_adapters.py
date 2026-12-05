"""Term sheet validation and input adapter tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import orjson
import pytest

from isobar.adapters import (
    RowParser,
    load_requests,
    load_single,
    make_csv_parser,
    normalize_name,
)
from isobar.errors import InputError
from isobar.termsheet import TermSheet

BASE: dict[str, Any] = {
    "id": "T1",
    "coupon_rate": 0.07,
    "frequency": 2,
    "day_count": "30/360",
    "issue_date": "2024-01-15",
    "maturity_date": "2034-01-15",
}


def test_minimal_term_sheet_parses() -> None:
    ts = TermSheet(**BASE)
    assert ts.face == 100.0
    assert ts.calendar == "weekends"


@pytest.mark.parametrize(
    ("patch", "needle"),
    [
        ({"maturity_date": "2023-01-01"}, "after issue_date"),
        ({"frequency": 3}, "frequency"),
        ({"day_count": "ACT/999"}, "unknown day count"),
        ({"coupon_rate": 1.5}, "less than or equal to 1"),
        ({"face": -5}, "greater than 0"),
        ({"coupon_type": "zero", "coupon_rate": 0.05}, "zero-coupon"),
        ({"coupon_type": "step_up"}, "at least one coupon step"),
        ({"bogus_field": 1}, "Extra inputs"),
        ({"first_coupon_date": "2040-01-01"}, "strictly between"),
        ({"amortization": [{"date": "2030-01-15", "fraction": 1.0}]}, "less than 1"),
        ({"calls": [{"date": "2040-01-15", "price": 100}]}, "between issue_date"),
    ],
)
def test_invalid_term_sheets_are_rejected(patch: dict[str, Any], needle: str) -> None:
    with pytest.raises(ValueError, match=needle):
        TermSheet(**{**BASE, **patch})


def _parse(raw: dict[str, Any], percent: bool = False) -> Any:
    return RowParser("jsonl", percent=percent).parse(orjson.dumps(raw), 1)


def test_flat_jsonl_row_with_aliases() -> None:
    req = _parse(
        {
            "isin": "X",
            "coupon": 0.07,
            "freq": 2,
            "dcc": "ACT/365",
            "issue": "2024-01-15",
            "maturity": "2034-01-15",
            "settle": "2025-03-10",
            "ytm": 0.065,
        }
    )
    assert req.termsheet.id == "X"
    assert req.quote.yield_ == 0.065


def test_nested_form() -> None:
    req = _parse({"termsheet": BASE, "quote": {"settlement_date": "2025-03-10", "yield": 0.06}})
    assert req.quote.kind == "yield"


def test_percent_is_never_guessed() -> None:
    raw = {**BASE, "coupon_rate": 7.0, "settlement_date": "2025-03-10", "yield": 0.06}
    with pytest.raises(InputError, match="percentage"):
        _parse(raw)
    req = _parse({**raw, "yield": 6.5}, percent=True)
    assert req.termsheet.coupon_rate == pytest.approx(0.07)
    assert req.quote.yield_ == pytest.approx(0.065)


def test_trailing_percent_sign_is_explicit() -> None:
    req = _parse({**BASE, "coupon_rate": "7.25%", "settlement_date": "2025-03-10", "yield": "6%"})
    assert req.termsheet.coupon_rate == pytest.approx(0.0725)
    assert req.quote.yield_ == pytest.approx(0.06)


def test_quote_needs_exactly_one_price_quantity() -> None:
    with pytest.raises(InputError, match="exactly one of yield"):
        _parse({**BASE, "settlement_date": "2025-03-10"})
    with pytest.raises(InputError, match="exactly one of yield"):
        _parse({**BASE, "settlement_date": "2025-03-10", "yield": 0.06, "clean_price": 99})


def test_error_names_row_and_field() -> None:
    with pytest.raises(InputError) as info:
        RowParser("jsonl").parse(
            orjson.dumps({**BASE, "settlement_date": "2025-03-10", "yield": 0.06, "frequency": 5}), 17
        )
    assert info.value.row == 17
    assert info.value.field == "frequency"


def test_duplicate_alias_is_rejected() -> None:
    with pytest.raises(InputError, match="duplicates"):
        _parse({**BASE, "maturity": "2034-01-15", "settlement_date": "2025-03-10", "yield": 0.06})


def test_csv_aliases_and_schedules(tmp_path: Path) -> None:
    csv_text = (
        "ISIN,Coupon,Freq,Day Count,Issue,Maturity,Settle,YTM,Call Schedule,Notes\n"
        "A1,0.07,2,ACT/ACT,2024-01-15,2034-01-15,2025-03-10,0.065,2029-01-15:101;2031-01-15:100,x\n"
        "A2,0.07,2,ACT/ACT,2024-01-15,2034-01-15,2025-03-10,,,y\n"
    )
    path = tmp_path / "in.csv"
    path.write_text(csv_text)
    items, ignored = load_requests(path)
    assert ignored == ["Notes"]
    good, bad = items
    assert good.termsheet.calls[1].price == 100  # type: ignore[union-attr]
    assert isinstance(bad, InputError) and bad.row == 3


def test_csv_ambiguous_columns_rejected() -> None:
    with pytest.raises(InputError, match="both map to"):
        make_csv_parser("maturity,mat_date,issue")


def test_csv_date_format_and_semicolon_delimiter(tmp_path: Path) -> None:
    path = tmp_path / "d.csv"
    path.write_text(
        "isin;coupon;dcc;issue;maturity;settle;ytm\n"
        "B1;0,07;30/360;15/01/2024;15/01/2034;10/03/2025;0.06\n".replace("0,07", "0.07")
    )
    items, _ = load_requests(path, date_format="%d/%m/%Y")
    assert not isinstance(items[0], InputError)
    assert items[0].termsheet.maturity_date.year == 2034


def test_load_single_term_sheet_and_request(tmp_path: Path) -> None:
    p = tmp_path / "t.json"
    p.write_bytes(orjson.dumps(BASE))
    assert isinstance(load_single(p), TermSheet)
    p.write_bytes(orjson.dumps({**BASE, "settlement_date": "2025-03-10", "yield": 0.06}))
    assert not isinstance(load_single(p), TermSheet)


def test_normalize_name() -> None:
    assert normalize_name(" Day-Count (Conv) ") == "day_count_conv"
