"""Input adapters for JSONL and CSV files.

The adapters are tolerant about column names and strict about meaning. They map
common column names to canonical field names, report the row and field of any
error, and never guess when a value is ambiguous (for example a rate that might
be a percentage). See docs/API_DOCUMENTATION.md for the accepted names.
"""

from __future__ import annotations

import csv
import datetime as dt
import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import orjson
from pydantic import ValidationError

from isobar.errors import InputError
from isobar.termsheet import QUOTE_FIELDS, PricingRequest, Quote, TermSheet

# Canonical name -> accepted aliases. Aliases are compared after normalization.
_ALIASES: dict[str, tuple[str, ...]] = {
    "id": ("id", "isin", "bond_id", "name", "security", "cusip", "instrument", "instrument_id"),
    "face": ("face", "face_value", "notional", "par", "par_value", "principal"),
    "coupon_type": ("coupon_type", "type", "bond_type"),
    "coupon_rate": ("coupon_rate", "coupon", "rate", "coupon_pct", "cpn", "interest_rate"),
    "coupon_steps": ("coupon_steps", "step_up", "steps", "step_coupons"),
    "frequency": ("frequency", "freq", "coupon_frequency", "payments_per_year", "coupon_freq"),
    "day_count": ("day_count", "daycount", "dcc", "day_count_convention", "dcf", "basis"),
    "bdc": ("bdc", "business_day_convention", "bus_day_conv", "roll_convention", "convention"),
    "calendar": ("calendar", "holiday_calendar", "cal"),
    "issue_date": ("issue_date", "issue", "dated_date", "datedate", "start_date", "issue_dt"),
    "maturity_date": ("maturity_date", "maturity", "mat_date", "mat_dt", "maturity_dt", "mat"),
    "first_coupon_date": ("first_coupon_date", "first_coupon", "first_cpn_date"),
    "next_to_last_date": ("next_to_last_date", "penultimate_date", "next_to_last", "last_regular"),
    "stub": ("stub", "stub_rule", "stub_type"),
    "direction": ("direction", "generation", "date_generation"),
    "end_of_month": ("end_of_month", "eom", "eom_rule"),
    "accrual_adjusted": ("accrual_adjusted", "adjust_accrual"),
    "ex_coupon_days": ("ex_coupon_days", "ex_days", "record_days", "ex_coupon", "ex_coupon_period"),
    "settlement_lag": ("settlement_lag", "settle_lag", "t_plus", "settlement_days"),
    "redemption": ("redemption", "redemption_price", "redemption_pct", "redeem"),
    "amortization": ("amortization", "amortisation", "amort", "amortization_schedule"),
    "calls": ("calls", "call_schedule", "call_dates", "callable"),
    "puts": ("puts", "put_schedule", "put_dates", "puttable"),
    "settlement_date": ("settlement_date", "settle_date", "settlement", "settle", "value_date"),
    "trade_date": ("trade_date", "trade_dt", "trade"),
    "yield": ("yield", "ytm", "yield_to_maturity", "y", "yld", "quoted_yield"),
    "clean_price": ("clean_price", "clean", "price", "px_clean", "quoted_price"),
    "dirty_price": ("dirty_price", "dirty", "full_price", "px_dirty"),
    "spread": ("spread", "z_spread", "zspread", "spread_over_curve"),
}

_LOOKUP: dict[str, str] = {}
for _canon, _names in _ALIASES.items():
    for _n in _names:
        _LOOKUP[_n] = _canon

_RATE_FIELDS = ("coupon_rate", "yield", "spread")
_BOOL_FIELDS = ("end_of_month", "accrual_adjusted")
_INT_FIELDS = ("frequency", "ex_coupon_days", "settlement_lag")
_FLOAT_FIELDS = ("face", "redemption", "clean_price", "dirty_price")
_SCHEDULE_FIELDS = {
    "coupon_steps": ("from_date", "rate"),
    "amortization": ("date", "fraction"),
    "calls": ("date", "price"),
    "puts": ("date", "price"),
}


_FIELD_WORDS = re.compile(r"[a-z_]+")
_KNOWN_FIELDS = frozenset(TermSheet.model_fields) | (frozenset(Quote.model_fields) - {"yield_"}) | {"yield"}


def _field_in_message(message: str) -> str:
    """Name the first field mentioned in a model-level error message, or an empty string."""
    for word in _FIELD_WORDS.findall(message):
        if word in _KNOWN_FIELDS:
            return str(word)
    return ""


def normalize_name(name: str) -> str:
    """Normalize a column or key name: lower case, runs of non-alphanumerics become '_'."""
    return re.sub(r"[^a-z0-9]+", "_", name.strip().lower()).strip("_")


def _to_bool(text: str, field: str, row: int) -> bool:
    low = text.strip().lower()
    if low in {"1", "true", "t", "yes", "y"}:
        return True
    if low in {"0", "false", "f", "no", "n"}:
        return False
    raise InputError(f"cannot read {text!r} as a boolean", row, field)


def _to_float(text: str, field: str, row: int) -> float:
    try:
        number = float(text.replace("_", ""))
    except ValueError as exc:
        raise InputError(f"cannot read {text!r} as a number", row, field) from exc
    if not math.isfinite(number):
        raise InputError(f"{text!r} is not a finite number", row, field)
    return number


def _rate(value: Any, field: str, row: int, percent: bool) -> float:
    """Convert a rate to a decimal. A trailing % always means percent. Otherwise use the option."""
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("%"):
            return _to_float(text[:-1], field, row) / 100.0
        number = _to_float(text, field, row)
    elif isinstance(value, bool) or not isinstance(value, int | float):
        raise InputError(f"expected a number, got {type(value).__name__}", row, field)
    else:
        number = float(value)
        if not math.isfinite(number):
            raise InputError("value is not a finite number", row, field)
    if percent:
        return number / 100.0
    if abs(number) > 1.0:
        raise InputError(
            f"value {number} is above 1, so it looks like a percentage; "
            "pass percent=True (CLI: --rates-percent) or write it as a decimal such as 0.075",
            row,
            field,
        )
    return number


def _parse_schedule(text: str, field: str, row: int, percent: bool) -> list[dict[str, Any]]:
    """Parse 'date:value;date:value' into a list of dictionaries."""
    keys = _SCHEDULE_FIELDS[field]
    out: list[dict[str, Any]] = []
    for part in text.split(";"):
        part = part.strip()
        if not part:
            continue
        if ":" not in part:
            raise InputError(f"expected 'date:value' in {part!r}", row, field)
        date_text, value_text = part.split(":", 1)
        value: float = (
            _rate(value_text, field, row, percent)
            if field == "coupon_steps"
            else _to_float(value_text, field, row)
        )
        out.append({keys[0]: date_text.strip(), keys[1]: value})
    return out


def _convert_date(text: str, field: str, row: int, date_format: str | None) -> str:
    if date_format is None:
        return text.strip()
    try:
        return dt.datetime.strptime(text.strip(), date_format).date().isoformat()
    except ValueError as exc:
        raise InputError(f"date {text!r} does not match format {date_format!r}", row, field) from exc


def _is_date_field(field: str) -> bool:
    return field.endswith("_date")


@dataclass(frozen=True)
class RowParser:
    """Parses one input row into a PricingRequest. Instances are picklable."""

    fmt: str  # "jsonl" or "csv"
    header: tuple[str, ...] = ()  # canonical name per CSV column, "" for ignored columns
    delimiter: str = ","
    percent: bool = False
    date_format: str | None = None

    def parse(self, line: bytes | str, row: int) -> PricingRequest:
        """Parse one line. Raises InputError with the row number on any problem."""
        raw = self._to_dict(line, row)
        return self._build(raw, row)

    # -- reading ---------------------------------------------------------------------------

    def _to_dict(self, line: bytes | str, row: int) -> dict[str, Any]:
        if self.fmt == "jsonl":
            try:
                obj = orjson.loads(line)
            except orjson.JSONDecodeError as exc:
                raise InputError(f"invalid JSON: {exc}", row) from exc
            if not isinstance(obj, dict):
                raise InputError("each JSONL line must be a JSON object", row)
            return self._normalize_keys(obj, row)
        text = line.decode("utf-8") if isinstance(line, bytes) else line
        cells = next(csv.reader([text], delimiter=self.delimiter))
        if len(cells) != len(self.header):
            raise InputError(f"expected {len(self.header)} columns, found {len(cells)}", row)
        out: dict[str, Any] = {}
        for name, cell in zip(self.header, cells, strict=True):
            if name and cell.strip() != "":
                out[name] = cell.strip()
        return out

    def _normalize_keys(self, obj: dict[str, Any], row: int) -> dict[str, Any]:
        if "termsheet" in obj:
            nested = obj["termsheet"]
            quote = obj.get("quote", {})
            if not isinstance(nested, dict) or not isinstance(quote, dict):
                raise InputError("'termsheet' and 'quote' must be objects", row)
            merged = {**nested, **quote}
        else:
            merged = obj
        out: dict[str, Any] = {}
        for key, value in merged.items():
            canon = _LOOKUP.get(normalize_name(str(key)))
            if canon is None:
                raise InputError(f"unknown field {key!r}", row, str(key))
            if canon in out:
                raise InputError(f"field {key!r} duplicates another column for {canon!r}", row, canon)
            out[canon] = value
        return out

    # -- conversion ------------------------------------------------------------------------

    def _build(self, raw: dict[str, Any], row: int) -> PricingRequest:
        data = self._convert(raw, row)
        term = {k: v for k, v in data.items() if k not in QUOTE_FIELDS}
        quote = {k: v for k, v in data.items() if k in QUOTE_FIELDS}
        try:
            return PricingRequest(termsheet=TermSheet(**term), quote=Quote(**quote))
        except ValidationError as exc:
            first = exc.errors()[0]
            loc = ".".join(str(p) for p in first["loc"]) or _field_in_message(first["msg"])
            raise InputError(first["msg"].removeprefix("Value error, "), row, loc) from exc
        except (TypeError, ValueError) as exc:
            raise InputError(str(exc), row) from exc

    def _convert(self, raw: dict[str, Any], row: int) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for field, value in raw.items():
            if value is None:
                continue
            out[field] = self._convert_field(field, value, row)
        return out

    def _convert_field(self, field: str, value: Any, row: int) -> Any:
        if field in _RATE_FIELDS:
            return _rate(value, field, row, self.percent)
        if _is_date_field(field) and isinstance(value, str):
            return _convert_date(value, field, row, self.date_format)
        if field in _SCHEDULE_FIELDS:
            return self._convert_schedule(field, value, row)
        if isinstance(value, str):
            return self._convert_string(field, value, row)
        return value

    def _convert_string(self, field: str, value: str, row: int) -> Any:
        if field in _BOOL_FIELDS:
            return _to_bool(value, field, row)
        if field in _INT_FIELDS:
            number = _to_float(value, field, row)
            if number != int(number):
                raise InputError(f"{value!r} is not a whole number", row, field)
            return int(number)
        if field in _FLOAT_FIELDS:
            return _to_float(value, field, row)
        return value

    def _convert_schedule(self, field: str, value: Any, row: int) -> Any:
        if isinstance(value, str):
            items = _parse_schedule(value, field, row, self.percent)
        elif isinstance(value, list):
            items = [dict(v) if isinstance(v, dict) else v for v in value]
        else:
            raise InputError("schedule must be a list or a 'date:value;...' string", row, field)
        date_key = _SCHEDULE_FIELDS[field][0]
        for item in items:
            if isinstance(item, dict):
                if date_key in item and isinstance(item[date_key], str):
                    item[date_key] = _convert_date(item[date_key], field, row, self.date_format)
                if field == "coupon_steps" and "rate" in item:
                    item["rate"] = _rate(item["rate"], field, row, self.percent)
        return items


def make_csv_parser(
    header_line: str, percent: bool = False, date_format: str | None = None
) -> tuple[RowParser, list[str]]:
    """Build a CSV RowParser from a header line. Returns the parser and ignored column names."""
    delimiter = max(",;\t|", key=header_line.count)
    names = next(csv.reader([header_line], delimiter=delimiter))
    canon_per_column: list[str] = []
    ignored: list[str] = []
    seen: dict[str, str] = {}
    for original in names:
        canon = _LOOKUP.get(normalize_name(original), "")
        if canon == "":
            ignored.append(original)
        elif canon in seen:
            raise InputError(f"columns {seen[canon]!r} and {original!r} both map to {canon!r}", 0, canon)
        else:
            seen[canon] = original
        canon_per_column.append(canon)
    parser = RowParser("csv", tuple(canon_per_column), delimiter, percent, date_format)
    return parser, ignored


def make_parser(
    path: str | Path,
    first_line: str | bytes,
    percent: bool = False,
    date_format: str | None = None,
) -> tuple[RowParser, list[str], bool]:
    """Choose a parser from the file extension. Returns (parser, ignored columns, has_header)."""
    suffix = Path(path).suffix.lower()
    if suffix in {".jsonl", ".ndjson", ".json"}:
        return RowParser("jsonl", percent=percent, date_format=date_format), [], False
    if suffix in {".csv", ".tsv", ".txt"}:
        text = first_line.decode("utf-8-sig") if isinstance(first_line, bytes) else first_line
        parser, ignored = make_csv_parser(text.rstrip("\r\n"), percent, date_format)
        return parser, ignored, True
    raise InputError(f"unsupported input file type {suffix!r}; use .jsonl or .csv")


def read_data_lines(path: str | Path) -> list[bytes]:
    """Read non-empty lines of a file as bytes."""
    lines = Path(path).read_bytes().splitlines()
    return [ln for ln in lines if ln.strip()]


def load_requests(
    path: str | Path,
    percent: bool = False,
    date_format: str | None = None,
) -> tuple[list[PricingRequest | InputError], list[str]]:
    """Parse a whole file. Bad rows are returned as InputError objects in place."""
    lines = read_data_lines(path)
    if not lines:
        raise InputError("input file is empty")
    parser, ignored, has_header = make_parser(path, lines[0], percent, date_format)
    body = lines[1:] if has_header else lines
    first_row = 2 if has_header else 1
    out: list[PricingRequest | InputError] = []
    for i, line in enumerate(body):
        try:
            out.append(parser.parse(line, first_row + i))
        except InputError as err:
            out.append(err)
    return out, ignored


def load_single(path: str | Path, percent: bool = False) -> TermSheet | PricingRequest:
    """Read one JSON document. Returns a PricingRequest when it holds a quote, else a TermSheet."""
    try:
        obj = orjson.loads(Path(path).read_bytes())
    except orjson.JSONDecodeError as exc:
        raise InputError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(obj, dict):
        raise InputError("the file must contain one JSON object")
    parser = RowParser("jsonl", percent=percent)
    raw = parser._normalize_keys(obj, 0)
    if QUOTE_FIELDS.intersection(raw):
        return parser.parse(orjson.dumps(obj), 0)
    data = parser._convert(raw, 0)
    try:
        return TermSheet(**data)
    except ValidationError as exc:
        first = exc.errors()[0]
        raise InputError(first["msg"], 0, ".".join(str(p) for p in first["loc"])) from exc


def known_columns() -> Sequence[str]:
    """Canonical field names, for documentation and the schema command."""
    return tuple(_ALIASES)
