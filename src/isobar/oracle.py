"""Arbitrary-precision reference pricer.

The oracle recomputes a bond price from the term sheet with exact rational arithmetic for dates,
year fractions and amounts, and mpmath for the discounting. It takes only the coupon dates and the
principal profile from the compiler (those are verified against QuantLib separately). Day counts
use their own implementation on `datetime.date`, so a shared mistake in the NumPy day-count code
would show up as a disagreement.
"""

from __future__ import annotations

import calendar as _cal
import datetime as dt
from dataclasses import dataclass
from fractions import Fraction

from mpmath import mp, mpf

from isobar import dates as D
from isobar.compile import compile_term_sheet
from isobar.daycount import DayCount
from isobar.termsheet import TermSheet

mp.prec = 120

_THIRTY = (DayCount.THIRTY_360_US, DayCount.THIRTY_360_BOND, DayCount.THIRTY_E_360)


def _d(z: int) -> dt.date:
    return D.days_to_date(int(z))


def _last_feb(d: dt.date) -> bool:
    return d.month == 2 and d.day == _cal.monthrange(d.year, 2)[1]


def _days_360(dc: DayCount, a: dt.date, b: dt.date) -> int:
    d1, d2 = a.day, b.day
    if dc is DayCount.THIRTY_360_US:
        if _last_feb(a) and _last_feb(b):
            d2 = 30
        if _last_feb(a):
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        if d1 == 31:
            d1 = 30
    elif dc is DayCount.THIRTY_360_BOND:
        if d1 == 31:
            d1 = 30
        if d2 == 31 and d1 == 30:
            d2 = 30
    else:
        d1 = 30 if d1 == 31 else d1
        d2 = 30 if d2 == 31 else d2
    return 360 * (b.year - a.year) + 30 * (b.month - a.month) + (d2 - d1)


def _isda(a: dt.date, b: dt.date) -> Fraction:
    if a > b:
        return -_isda(b, a)
    dib = lambda y: 366 if _cal.isleap(y) else 365  # noqa: E731
    if a.year == b.year:
        return Fraction((b - a).days, dib(a.year))
    first = Fraction((dt.date(a.year + 1, 1, 1) - a).days, dib(a.year))
    last = Fraction((b - dt.date(b.year, 1, 1)).days, dib(b.year))
    return first + (b.year - a.year - 1) + last


def year_fraction(dc: DayCount, a: dt.date, b: dt.date) -> Fraction:
    """Exact year fraction for the non-ICMA conventions."""
    if dc in _THIRTY:
        return Fraction(_days_360(dc, a, b), 360)
    if dc is DayCount.ACT_360:
        return Fraction((b - a).days, 360)
    if dc is DayCount.ACT_365F:
        return Fraction((b - a).days, 365)
    if dc is DayCount.ACT_ACT_ISDA:
        return _isda(a, b)
    raise ValueError("ICMA year fractions need reference periods")


@dataclass
class OracleBond:
    """Exact flows of one bond: amounts and exponents as mpmath numbers, plus accrued interest."""

    amounts: list[mpf]
    exponents: list[mpf]
    accrued: mpf
    outstanding: Fraction
    freq: int

    def dirty(self, y: float) -> mpf:
        """Dirty price per 100 of outstanding principal at a yield, in 120-bit arithmetic."""
        base = 1 + mpf(y) / self.freq
        total = mpf(0)
        for a, x in zip(self.amounts, self.exponents, strict=True):
            total += a * base ** (-x)
        return total / mpf(self.outstanding.numerator) * mpf(self.outstanding.denominator)

    def clean(self, y: float) -> mpf:
        return self.dirty(y) - self.accrued


def prepare(ts: TermSheet, settle: int) -> OracleBond:
    """Build the exact flows of a term sheet for a settlement date (no option scenarios)."""
    sk = compile_term_sheet(ts)
    n, f = sk.n, sk.freq
    dc = sk.day_count
    icma = dc is DayCount.ACT_ACT_ICMA
    st = _d(settle)
    acc_s = [_d(v) for v in sk.acc_start]
    acc_e = [_d(v) for v in sk.acc_end]
    pay = [_d(v) for v in sk.pay]
    ex = [_d(v) for v in sk.ex_date]
    out_start = [Fraction(float(v)) for v in sk.out_start]
    prin = [Fraction(float(v)) for v in sk.prin_par]
    rate0 = Fraction(ts.coupon_rate)
    steps = [(D.date_to_days(s.from_date), Fraction(s.rate)) for s in ts.coupon_steps]

    def rate_of(i: int) -> Fraction:
        r = rate0
        for from_day, rr in steps:
            if int(sk.grid[i]) >= from_day:
                r = rr
        return r

    if icma:
        split = [int(v) for v in sk.split]
        ref_a = [int(v) for v in sk.ref_a]
        ref_b = [int(v) for v in sk.ref_b]

        def phi(i: int, p: int, q: int) -> Fraction:
            first = max(0, min(q, split[i]) - p)
            second = max(0, q - max(p, split[i]))
            return Fraction(first, ref_a[i]) + Fraction(second, ref_b[i])

        yf = [phi(i, int(sk.acc_start[i]), int(sk.acc_end[i])) / f for i in range(n)]
    else:
        yf = [year_fraction(dc, acc_s[i], acc_e[i]) for i in range(n)]

    k = next(i for i in range(n) if pay[i] > st)
    in_ex = st >= ex[k]
    shift = in_ex and prin[k] == 0 and k < n - 1
    kk = k + 1 if shift else k

    if icma:
        pk = min(max(settle, int(sk.acc_start[kk])), int(sk.acc_end[kk]))
        first_x = phi(kk, pk, int(sk.acc_end[kk]))
        cum = [
            sum((phi(j, int(sk.acc_start[j]), int(sk.acc_end[j])) for j in range(i + 1)), Fraction(0))
            for i in range(n)
        ]
        exps = [first_x + cum[i] - cum[kk] for i in range(n)]
    else:
        cum_yf = [sum(yf[: i + 1], Fraction(0)) for i in range(n)]
        pay_shift = [year_fraction(dc, acc_s[i], pay[i]) - yf[i] for i in range(n)]
        if n == 1 and ts.coupon_type.value == "zero":
            pay_shift = [Fraction(0)]
        if ts.coupon_type.value == "zero" or (in_ex and not shift):
            base = year_fraction(dc, st, pay[k]) - pay_shift[kk]
        else:
            base = yf[kk] - year_fraction(dc, acc_s[kk], st)
        exps = [f * (base + cum_yf[i] - cum_yf[kk] + pay_shift[i]) for i in range(n)]

    amounts: list[mpf] = []
    exponents: list[mpf] = []
    for i in range(n):
        if pay[i] <= st:
            continue
        coupon = 100 * rate_of(i) * out_start[i] * yf[i] if st < ex[i] else Fraction(0)
        principal = 100 * prin[i]
        if i == n - 1:
            principal = principal * Fraction(ts.redemption) / 100
        flow = coupon + principal
        amounts.append(mpf(flow.numerator) / mpf(flow.denominator))
        e = exps[i]
        exponents.append(mpf(Fraction(e).numerator) / mpf(Fraction(e).denominator))

    # Accrued interest per 100 of outstanding principal.
    sk_start, sk_end = acc_s[k], acc_e[k]
    clamp = min(max(st, sk_start), sk_end)
    if icma:
        acc_frac = phi(k, int(sk.acc_start[k]), D.date_to_days(clamp)) / f
        ex_frac = phi(k, settle, max(settle, int(sk.acc_end[k]))) / f
    else:
        acc_frac = year_fraction(dc, sk_start, clamp)
        ex_frac = year_fraction(dc, st, max(st, sk_end))
    frac = -ex_frac if in_ex else acc_frac
    ai = 100 * rate_of(k) * frac
    return OracleBond(amounts, exponents, mpf(ai.numerator) / mpf(ai.denominator), out_start[k], f)
