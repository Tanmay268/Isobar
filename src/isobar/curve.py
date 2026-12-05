"""Discount curve with log-linear interpolation of discount factors.

Times are measured in years as (days since as_of) / 365 (ACT/365F). Beyond the last
knot the curve extends with a constant forward rate. All arithmetic uses separate
NumPy operations so results are identical on every platform.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from numpy.typing import ArrayLike, NDArray

from isobar import detmath
from isobar.adapters import normalize_name
from isobar.dates import I64, as_i64, iso_to_days
from isobar.errors import InputError

F64 = NDArray[np.float64]

_DATE_NAMES = ("date", "maturity", "maturity_date", "pillar", "pillar_date")
_DF_NAMES = ("discount_factor", "df", "discount", "dfs")
_ZERO_NAMES = ("zero_rate", "zero", "rate", "zero_rates", "spot_rate")


@dataclass(frozen=True)
class Curve:
    """Discount curve defined by knots (t, ln DF) with t[0] = 0 and ln DF[0] = 0."""

    as_of: int
    t: F64
    ln_df: F64

    def ln_df_at(self, days: ArrayLike) -> F64:
        """Natural log of the discount factor at each date."""
        tt = (as_i64(days) - self.as_of) / 365.0
        i = np.clip(np.searchsorted(self.t, tt, side="right") - 1, 0, self.t.size - 2)
        t0, t1 = self.t[i], self.t[i + 1]
        l0, l1 = self.ln_df[i], self.ln_df[i + 1]
        w = (tt - t0) / (t1 - t0)
        result: F64 = l0 + w * (l1 - l0)
        return result

    def discount_factor(self, days: ArrayLike) -> F64:
        """Discount factor at each date."""
        return detmath.exp(self.ln_df_at(days))


def curve_from_points(as_of: int, days: I64, values: F64, kind: str) -> Curve:
    """Build a curve from pillar dates and discount factors or continuous zero rates."""
    order = np.argsort(days, kind="stable")
    days, values = days[order], values[order]
    if days.size == 0 or np.any(np.diff(days) <= 0):
        raise InputError("curve dates must be unique", 0, "date")
    if days[0] <= as_of:
        raise InputError("curve pillar dates must be after the as-of date", 0, "date")
    t = (days - as_of) / 365.0
    if kind == "df":
        if np.any(values <= 0.0) or np.any(~np.isfinite(values)):
            raise InputError("discount factors must be positive and finite", 0, "discount_factor")
        ln_df = detmath.log(values)
    else:
        ln_df = -(values * t)
    return Curve(as_of, np.concatenate([[0.0], t]), np.concatenate([[0.0], ln_df]))


def load_curve(path: str | Path, as_of: str | None = None, percent: bool = False) -> Curve:
    """Read a curve from a CSV file. The as-of date comes from the argument or a `# as_of=` line."""
    return parse_curve_text(Path(path).read_text(encoding="utf-8-sig"), as_of, percent)


def parse_curve_text(text: str, as_of: str | None = None, percent: bool = False) -> Curve:
    """Parse curve CSV text. The as-of date comes from the argument or a `# as_of=` line."""
    lines = text.splitlines()
    as_of_text = as_of
    body: list[str] = []
    for ln in lines:
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            low = stripped.lstrip("# ").replace(" ", "")
            if low.lower().startswith("as_of=") and as_of_text is None:
                as_of_text = low.split("=", 1)[1]
            continue
        body.append(stripped)
    if as_of_text is None:
        raise InputError("the curve needs an as-of date: pass as_of or add a '# as_of=YYYY-MM-DD' line")
    if len(body) < 2:
        raise InputError("the curve file needs a header and at least one row")
    delimiter = max(",;\t|", key=body[0].count)
    header = [normalize_name(h) for h in next(csv.reader([body[0]], delimiter=delimiter))]
    date_col = next((i for i, h in enumerate(header) if h in _DATE_NAMES), None)
    df_col = next((i for i, h in enumerate(header) if h in _DF_NAMES), None)
    zero_col = next((i for i, h in enumerate(header) if h in _ZERO_NAMES), None)
    if date_col is None or (df_col is None) == (zero_col is None):
        raise InputError("the curve needs a date column and exactly one of discount_factor or zero_rate")
    days: list[int] = []
    vals: list[float] = []
    for n, row in enumerate(csv.reader(body[1:], delimiter=delimiter), start=2):
        try:
            days.append(iso_to_days(row[date_col].strip()))
            col = df_col if df_col is not None else zero_col
            assert col is not None
            text = row[col].strip()
            if text.endswith("%"):
                vals.append(float(text[:-1]) / 100.0)
            else:
                value = float(text)
                vals.append(value / 100.0 if (percent and df_col is None) else value)
        except (ValueError, IndexError) as exc:
            raise InputError(f"cannot read curve row: {exc}", n) from exc
    kind = "df" if df_col is not None else "zero"
    return curve_from_points(iso_to_days(as_of_text), np.array(days, dtype=np.int64), np.array(vals), kind)
