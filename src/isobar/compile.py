"""Schedule compiler.

Level 1 turns the conventions and dates of a term sheet into a `Skeleton`: dated
periods, accrual fractions and the principal profile. Skeletons are cached by a
hashable key, so bonds that share conventions and dates share one skeleton.

Level 2 (`build_block`) combines skeletons with per-bond amounts (coupon rate, face,
redemption), a settlement date and exercise scenarios into padded NumPy blocks that the
pricing kernel consumes.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass, field
from functools import lru_cache
from typing import NamedTuple

import numpy as np
from numpy.typing import NDArray

from isobar.calendars import BusinessDayConvention, Calendar, load_calendar
from isobar.dates import (
    I64,
    add_months,
    date_to_days,
    end_of_month,
    is_end_of_month,
)
from isobar.daycount import DayCount, year_fraction
from isobar.errors import PricingError, ScheduleError
from isobar.termsheet import CouponType, Direction, StubRule, TermSheet

F64 = NDArray[np.float64]

# Maximum number of cached skeletons per process. A skeleton for a 30-year monthly bond is about
# 40 KB, so the default of 20,000 bounds the cache at under 1 GB in the worst case and at a few
# tens of MB for typical semi-annual bonds. Override with ISOBAR_SKELETON_CACHE.
_CACHE_SIZE = int(os.environ.get("ISOBAR_SKELETON_CACHE", "20000"))

STATUS_OK = 0
STATUS_MATURED = 1  # settlement on or after the last payment date
STATUS_BEFORE_ISSUE = 2  # settlement before the issue date
STATUS_EXERCISE_PAST = 3  # option exercise date is not after settlement
STATUS_NO_CURVE = 4  # a spread quote was given but no curve was supplied

STATUS_TEXT = {
    STATUS_OK: "ok",
    STATUS_MATURED: "settlement is on or after the maturity payment date",
    STATUS_BEFORE_ISSUE: "settlement is before the issue date",
    STATUS_EXERCISE_PAST: "option exercise date is not after settlement",
    STATUS_NO_CURVE: "a spread quote needs a discount curve",
}


class SkeletonKey(NamedTuple):
    """Everything that determines the dates and principal profile of a bond."""

    frequency: int
    day_count: DayCount
    bdc: BusinessDayConvention
    calendar: str
    issue: int
    maturity: int
    first_coupon: int | None
    next_to_last: int | None
    stub: StubRule
    direction: Direction
    end_of_month: bool
    accrual_adjusted: bool
    ex_coupon_days: int
    zero: bool
    amortization: tuple[tuple[int, float], ...]
    calls: tuple[int, ...]
    puts: tuple[int, ...]


def skeleton_key(ts: TermSheet) -> SkeletonKey:
    """Build the cache key for a term sheet."""
    return SkeletonKey(
        ts.frequency,
        ts.day_count,
        ts.bdc,
        ts.calendar,
        date_to_days(ts.issue_date),
        date_to_days(ts.maturity_date),
        None if ts.first_coupon_date is None else date_to_days(ts.first_coupon_date),
        None if ts.next_to_last_date is None else date_to_days(ts.next_to_last_date),
        ts.stub,
        ts.direction,
        ts.end_of_month,
        ts.accrual_adjusted,
        ts.ex_coupon_days,
        ts.coupon_type is CouponType.ZERO,
        tuple((date_to_days(a.date), a.fraction) for a in ts.amortization),
        tuple(date_to_days(c.date) for c in ts.calls),
        tuple(date_to_days(p.date) for p in ts.puts),
    )


@dataclass(eq=False)
class Skeleton:
    """Dated structure of one bond, independent of coupon rate, face and settlement."""

    n: int
    freq: int
    day_count: DayCount
    grid: I64  # n + 1 unadjusted coupon-grid dates, grid[0] is the issue date
    acc_start: I64
    acc_end: I64
    pay: I64
    ex_date: I64
    yf: F64  # full-period accrual year fraction
    out_start: F64  # outstanding fraction of face at the start of each period
    out_after: F64  # outstanding fraction after the principal paid at the period end
    prin_par: F64  # principal paid at each period end at par, as a fraction of face
    cf: F64  # out_start * yf, the coupon amount per unit of face and unit rate
    # ACT/ACT ICMA helpers (zeros for other conventions)
    split: I64
    ref_a: F64
    ref_b: F64
    phi_full: F64
    cum_phi: F64
    cum_phi_lo: F64
    # Non-ICMA conventions: cumulative accrual year fraction as a compensated pair, and for each
    # period the year fraction from its accrual start to its payment date minus its accrual year
    # fraction. The second is zero when the payment date equals the accrual end.
    cum_acc: F64 = field(default_factory=lambda: np.zeros(0))
    cum_acc_lo: F64 = field(default_factory=lambda: np.zeros(0))
    pay_shift: F64 = field(default_factory=lambda: np.zeros(0))
    is_zero: bool = False
    call_idx: tuple[int, ...] = field(default_factory=tuple)
    put_idx: tuple[int, ...] = field(default_factory=tuple)


def _cumsum_pair(values: F64) -> tuple[F64, F64]:
    """Prefix sums as a compensated pair (high part, low correction), true sum = high + low.

    A difference of two prefix sums can be much smaller than either, so rounding each one to a
    single double would leave a large relative error in the result. Keeping the Neumaier
    correction separate makes `(hi[i] - hi[k]) + (lo[i] - lo[k])` accurate to about one rounding of
    the difference itself, however many periods lie before it.
    """
    hi = np.empty_like(values)
    lo = np.empty_like(values)
    s = 0.0
    c = 0.0
    for i, v in enumerate(values.tolist()):
        t = s + v
        c += (s - t) + v if abs(s) >= abs(v) else (v - t) + s
        s = t
        hi[i] = s
        lo[i] = c
    return hi, lo


# --- date grid -------------------------------------------------------------------------------


def _shift(anchor: int, periods: int, step: int, eom: bool) -> int:
    d = int(add_months(anchor, periods * step))
    return int(end_of_month(d)) if eom else d


def _backward_sequence(maturity: int, issue: int, step: int, eom: bool, stop: int) -> list[int]:
    """Grid dates going back from maturity (inclusive) until a date <= stop is reached.

    The returned list is descending and ends with the first date that is <= stop.
    """
    seq = [maturity]
    k = 1
    while True:
        d = _shift(maturity, -k, step, eom)
        seq.append(d)
        if d <= stop:
            return seq
        k += 1
        if k > 5000:
            raise ScheduleError("too many coupon periods between issue and maturity")


def _forward_sequence(anchor: int, step: int, eom: bool, stop: int) -> list[int]:
    """Grid dates going forward from anchor (exclusive) until a date >= stop is reached."""
    seq: list[int] = []
    k = 1
    while True:
        d = _shift(anchor, k, step, eom)
        seq.append(d)
        if d >= stop:
            return seq
        k += 1
        if k > 5000:
            raise ScheduleError("too many coupon periods between issue and maturity")


def generate_grid(key: SkeletonKey) -> tuple[list[int], bool, bool]:
    """Generate the unadjusted coupon grid. Returns (dates, first_is_stub, last_is_stub)."""
    issue, maturity = key.issue, key.maturity
    step = 12 // key.frequency
    if key.zero:
        return [issue, maturity], False, False
    eom_m = key.end_of_month and bool(is_end_of_month(maturity))
    eom_i = key.end_of_month and bool(is_end_of_month(issue))

    if key.next_to_last is not None:
        return _grid_with_next_to_last(key, step, eom_i)
    if key.first_coupon is not None:
        first = key.first_coupon
        seq = _backward_sequence(maturity, issue, step, eom_m, stop=first)
        if seq[-1] != first:
            raise ScheduleError("first_coupon_date is not on the regular coupon grid generated from maturity")
        asc = sorted(seq)
        prev = _shift(maturity, -len(seq), step, eom_m)
        return [issue, *asc], prev != issue, False

    if key.direction is Direction.BACKWARD:
        seq = _backward_sequence(maturity, issue, step, eom_m, stop=issue)
        boundary = seq[-1]
        interior = sorted(seq[:-1])
        regular = boundary == issue
        if not regular and key.stub is StubRule.LONG and len(interior) >= 2:
            interior = interior[1:]
        return [issue, *interior], not regular, False

    seq = _forward_sequence(issue, step, eom_i, stop=maturity)
    regular = seq[-1] == maturity
    interior = seq[:-1]  # the last element is maturity itself or the first date past it
    if not regular and key.stub is StubRule.LONG and interior:
        interior = interior[:-1]
    return [issue, *interior, maturity], False, not regular


def _grid_with_next_to_last(key: SkeletonKey, step: int, eom_i: bool) -> tuple[list[int], bool, bool]:
    """Grid when the last regular coupon date before maturity is given.

    Without a first coupon date the regular dates are generated backward from the
    next-to-last date (the same approach as QuantLib), and any stub is at the start. With a
    first coupon date they are generated forward from it, and the grid must be aligned.
    """
    issue, maturity = key.issue, key.maturity
    nxt = key.next_to_last
    assert nxt is not None
    eom_n = key.end_of_month and bool(is_end_of_month(nxt))
    last_stub = _shift(nxt, 1, step, eom_n) != maturity

    if key.first_coupon is None:
        seq = _backward_sequence(nxt, issue, step, eom_n, stop=issue)
        regular = seq[-1] == issue
        interior = sorted(seq[:-1])
        if not regular and key.stub is StubRule.LONG and len(interior) >= 2:
            interior = interior[1:]
        return [issue, *interior, maturity], not regular, last_stub

    first = key.first_coupon
    eom_f = key.end_of_month and bool(is_end_of_month(first))
    mid: list[int] = []
    if first != nxt:
        fwd = _forward_sequence(first, step, eom_f, stop=nxt)
        if fwd[-1] != nxt:
            raise ScheduleError(
                "next_to_last_date is not on the regular coupon grid generated from first_coupon_date"
            )
        mid = fwd[:-1]
    dates = [issue, first, *mid]
    if nxt != first:
        dates.append(nxt)
    dates.append(maturity)
    first_stub = _shift(first, -1, step, eom_f) != issue
    return dates, first_stub, last_stub


# --- ACT/ACT ICMA reference periods ---------------------------------------------------------


def icma_phi(p: I64, q: I64, split: I64, ref_a: F64, ref_b: F64) -> F64:
    """Fraction of a coupon period (in periods) between dates p <= q inside one accrual period."""
    first = np.maximum(0, np.minimum(q, split) - p) / ref_a
    second = np.maximum(0, q - np.maximum(p, split)) / ref_b
    result: F64 = first + second
    return result


def _icma_refs(a: int, b: int, step: int, eom: bool, stub_kind: str) -> tuple[int, float, float]:
    """Return (split, ref_a_days, ref_b_days) for one accrual period [a, b].

    stub_kind is "regular", "first" (notional periods counted back from b) or "last"
    (notional periods counted forward from a).
    """
    if stub_kind == "regular":
        return a, 1.0, float(b - a)
    if stub_kind == "first":
        e1 = _shift(b, -1, step, eom)
        if a >= e1:
            return a, 1.0, float(b - e1)
        e2 = _shift(b, -2, step, eom)
        if a >= e2:
            return e1, float(e1 - e2), float(b - e1)
    else:
        e1 = _shift(a, 1, step, eom)
        if b <= e1:
            return a, 1.0, float(e1 - a)
        e2 = _shift(a, 2, step, eom)
        if b <= e2:
            return e1, float(e1 - a), float(e2 - e1)
    raise ScheduleError("stub period is longer than two regular periods, unsupported for ICMA")


# --- skeleton construction --------------------------------------------------------------------


@lru_cache(maxsize=_CACHE_SIZE)
def build_skeleton(key: SkeletonKey) -> Skeleton:
    """Level-1 compilation. Results are cached by key."""
    cal: Calendar = load_calendar(key.calendar)
    step = 12 // key.frequency
    grid_list, first_stub, last_stub = generate_grid(key)
    grid = np.array(grid_list, dtype=np.int64)
    n = len(grid) - 1
    if n < 1 or np.any(np.diff(grid) <= 0):
        raise ScheduleError("generated coupon dates are not strictly increasing")

    if key.accrual_adjusted:
        adj = cal.adjust(grid, key.bdc)
        acc_start, acc_end = adj[:-1], adj[1:]
        pay = acc_end.copy()
    else:
        acc_start, acc_end = grid[:-1].copy(), grid[1:].copy()
        pay = cal.adjust(grid[1:], key.bdc)
    if np.any(np.diff(pay) <= 0) or np.any(acc_end <= acc_start):
        raise ScheduleError("business-day adjustment made coupon dates collide")

    freq = key.frequency
    split = acc_start.copy()
    ref_a = np.ones(n)
    ref_b = np.ones(n)
    phi_full = np.zeros(n)
    cum_phi = np.zeros(n)
    cum_phi_lo = np.zeros(n)
    if key.day_count is DayCount.ACT_ACT_ICMA:
        eom_end = key.end_of_month and bool(is_end_of_month(grid[-1]))
        for i in range(n):
            kind = "regular"
            if i == 0 and first_stub:
                kind = "first"
            elif i == n - 1 and last_stub:
                kind = "last"
            eom = eom_end if kind != "last" else key.end_of_month and bool(is_end_of_month(grid[i]))
            s_, ra_, rb_ = _icma_refs(int(acc_start[i]), int(acc_end[i]), step, eom, kind)
            split[i], ref_a[i], ref_b[i] = s_, ra_, rb_
        phi_full = icma_phi(acc_start, acc_end, split, ref_a, ref_b)
        cum_phi, cum_phi_lo = _cumsum_pair(phi_full)
        yf = phi_full / freq
    else:
        yf = year_fraction(key.day_count, acc_start, acc_end)
    if key.day_count is DayCount.ACT_ACT_ICMA:
        cum_acc = np.zeros(n)
        cum_acc_lo = np.zeros(n)
        pay_shift = np.zeros(n)
    else:
        cum_acc, cum_acc_lo = _cumsum_pair(yf)
        pay_shift = year_fraction(key.day_count, acc_start, pay) - yf

    out_start = np.ones(n)
    prin_par = np.zeros(n)
    amort_by_date = dict(key.amortization)
    grid_ends = grid[1:]
    used = 0
    for i in range(n - 1):
        frac = amort_by_date.get(int(grid_ends[i]), 0.0)
        if frac:
            used += 1
        prin_par[i] = frac
        out_start[i + 1] = out_start[i] - frac
    if used != len(amort_by_date):
        raise ScheduleError("every amortization date must be a coupon date before maturity")
    prin_par[n - 1] = out_start[n - 1]
    out_after = out_start - prin_par

    def _indexes(dates: tuple[int, ...], label: str) -> tuple[int, ...]:
        out = []
        for d in dates:
            hits = np.nonzero(grid_ends[: n - 1] == d)[0]
            if hits.size != 1:
                raise ScheduleError(f"{label} date {d} must be a coupon date before maturity")
            out.append(int(hits[0]))
        return tuple(out)

    return Skeleton(
        n=n,
        freq=freq,
        day_count=key.day_count,
        grid=grid,
        acc_start=acc_start,
        acc_end=acc_end,
        pay=pay,
        ex_date=pay - key.ex_coupon_days,
        yf=yf,
        out_start=out_start,
        out_after=out_after,
        prin_par=prin_par,
        cf=out_start * yf,
        split=split,
        ref_a=ref_a,
        ref_b=ref_b,
        phi_full=phi_full,
        cum_phi=cum_phi,
        cum_phi_lo=cum_phi_lo,
        cum_acc=cum_acc,
        cum_acc_lo=cum_acc_lo,
        pay_shift=pay_shift,
        is_zero=key.zero,
        call_idx=_indexes(key.calls, "call"),
        put_idx=_indexes(key.puts, "put"),
    )


def compile_term_sheet(ts: TermSheet) -> Skeleton:
    """Level-1 compilation for a term sheet."""
    return build_skeleton(skeleton_key(ts))


# --- settlement --------------------------------------------------------------------------------


def resolve_settlement(ts: TermSheet, settlement: int | None, trade: int | None) -> int:
    """Return the settlement day number from a settlement date or a trade date plus lag."""
    if settlement is not None:
        return settlement
    if trade is None:
        raise PricingError("a settlement date or a trade date is required")
    cal = load_calendar(ts.calendar)
    return int(cal.add_business_days(trade, ts.settlement_lag))


# --- level 2: blocks ---------------------------------------------------------------------------


@dataclass
class RowSpec:
    """One pricing row: a skeleton, amounts, a settlement date and an exercise scenario."""

    skel: Skeleton
    face: float
    rate: float
    steps: tuple[tuple[int, float], ...]  # (from_day, rate) for step-up bonds
    redemption: float
    settle: int
    trunc: int = -1  # period index of an option exercise, or -1 for redemption at maturity
    exercise_price: float = 0.0  # percent of outstanding face


@dataclass
class Block:
    """Padded arrays for R rows and up to W cash flows. Matrices have shape (W, R)."""

    amt: F64
    x: F64  # exponent in coupon periods: discount factor = (1 + y/f) ** -x
    pay: I64
    ai: F64  # accrued interest per 100 of outstanding principal at settlement
    outstanding: F64  # outstanding fraction of the original face at settlement
    freq: F64
    settle: I64
    face: F64
    status: NDArray[np.int8]

    @property
    def rows(self) -> int:
        return int(self.amt.shape[1])

    def take(self, idx: I64) -> Block:
        """Return a block with only the selected rows (columns of the matrices)."""
        return Block(
            amt=self.amt[:, idx],
            x=self.x[:, idx],
            pay=self.pay[:, idx],
            ai=self.ai[idx],
            outstanding=self.outstanding[idx],
            freq=self.freq[idx],
            settle=self.settle[idx],
            face=self.face[idx],
            status=self.status[idx],
        )

    @property
    def width(self) -> int:
        return int(self.amt.shape[0])


def _rate_matrix(group: Sequence[RowSpec], n: int, skel: Skeleton) -> F64:
    """Coupon rate for each period (n) and row (m). Handles step-up bonds."""
    m = len(group)
    rates = np.empty((n, m))
    for j, spec in enumerate(group):
        if spec.steps:
            from_days = np.array([s[0] for s in spec.steps], dtype=np.int64)
            step_rates = np.array([s[1] for s in spec.steps])
            idx = np.searchsorted(from_days, skel.grid[:-1], side="right") - 1
            rates[:, j] = np.where(idx >= 0, step_rates[np.maximum(idx, 0)], spec.rate)
        else:
            rates[:, j] = spec.rate
    return rates


def _accrual_fraction(skel: Skeleton, k: I64, p: I64, q: I64) -> F64:
    """Year fraction of [p, q] inside the accrual period with index k (arrays of length m)."""
    if skel.day_count is DayCount.ACT_ACT_ICMA:
        phi = icma_phi(p, q, skel.split[k], skel.ref_a[k], skel.ref_b[k])
        result: F64 = phi / skel.freq
        return result
    return year_fraction(skel.day_count, p, q)


def _fill_group(block: Block, skel: Skeleton, group: Sequence[RowSpec], idx: I64) -> None:
    n = skel.n
    m = len(group)
    settle = np.array([s.settle for s in group], dtype=np.int64)
    face = np.array([s.face for s in group])
    red = np.array([s.redemption for s in group])
    trunc = np.array([s.trunc for s in group], dtype=np.int64)
    price = np.array([s.exercise_price for s in group])

    status = np.zeros(m, dtype=np.int8)
    status[settle < skel.grid[0]] = STATUS_BEFORE_ISSUE
    status[settle >= skel.pay[-1]] = STATUS_MATURED
    has_trunc = trunc >= 0
    exercise_pay = skel.pay[np.maximum(trunc, 0)]
    status[has_trunc & (status == STATUS_OK) & (settle >= exercise_pay)] = STATUS_EXERCISE_PAST

    rates = _rate_matrix(group, n, skel)
    coupon = face[None, :] * rates * skel.cf[:, None]
    prin = face[None, :] * skel.prin_par[:, None]
    prin[n - 1, :] = prin[n - 1, :] * (red / 100.0)

    if has_trunc.any():
        rows = np.nonzero(has_trunc)[0]
        j = trunc[rows]
        prin[j, rows] = face[rows] * (skel.prin_par[j] + skel.out_after[j] * price[rows] / 100.0)
        after = np.arange(n)[:, None] > trunc[None, :]
        beyond = after & has_trunc[None, :]
        coupon = np.where(beyond, 0.0, coupon)
        prin = np.where(beyond, 0.0, prin)

    remaining = skel.pay[:, None] > settle[None, :]
    coupon_in = settle[None, :] < skel.ex_date[:, None]
    amt = np.where(remaining, np.where(coupon_in, coupon, 0.0) + prin, 0.0)
    amt[:, status != STATUS_OK] = 0.0

    k = np.minimum(np.searchsorted(skel.pay, settle, side="right"), n - 1).astype(np.int64)
    cols = np.arange(m)
    in_ex = settle >= skel.ex_date[k]
    # Inside the ex-coupon window the coupon of period k is not paid to the buyer. When no
    # principal is paid at the same date, the first discounted flow is the coupon of period k + 1.
    shift = in_ex & (skel.prin_par[k] == 0.0) & (k < n - 1)
    kk = np.where(shift, k + 1, k)
    start_kk, end_kk = skel.acc_start[kk], skel.acc_end[kk]
    p_kk = np.minimum(np.maximum(settle, start_kk), end_kk)
    if skel.day_count is DayCount.ACT_ACT_ICMA:
        phi_rem = icma_phi(p_kk, end_kk, skel.split[kk], skel.ref_a[kk], skel.ref_b[kk])
        between = (skel.cum_phi[:, None] - skel.cum_phi[kk][None, :]) + (
            skel.cum_phi_lo[:, None] - skel.cum_phi_lo[kk][None, :]
        )
        x = phi_rem[None, :] + between
    else:
        # Exponent of flow i: whole accrual periods from the first flow's period to i, plus the
        # year fraction from the accrual start of i to its payment date, minus the part of the
        # first period that has already accrued (signed). This is the street convention and the
        # one QuantLib uses. Zero-coupon bonds and principal-only first flows use the direct year
        # fraction from settlement.
        direct_mask = (in_ex & ~shift) | skel.is_zero
        pay_shift = np.zeros(n) if skel.is_zero else skel.pay_shift
        base = skel.yf[kk] - year_fraction(skel.day_count, start_kk, settle)
        if direct_mask.any():
            direct = year_fraction(skel.day_count, settle, skel.pay[k])
            base = np.where(direct_mask, direct - pay_shift[kk], base)
        between = (skel.cum_acc[:, None] - skel.cum_acc[kk][None, :]) + (
            skel.cum_acc_lo[:, None] - skel.cum_acc_lo[kk][None, :]
        )
        x = skel.freq * ((base[None, :] + between) + pay_shift[:, None])

    rate_k = rates[k, cols]
    start_k, end_k = skel.acc_start[k], skel.acc_end[k]
    p_acc = np.minimum(np.maximum(settle, start_k), end_k)
    accrued_frac = _accrual_fraction(skel, k, start_k, p_acc)
    ex_frac = _accrual_fraction(skel, k, settle, np.maximum(settle, end_k))
    frac = np.where(in_ex, -ex_frac, accrued_frac)
    # Accrued interest per 100 of the principal outstanding at settlement, the QuantLib and
    # market quoting convention for amortizing bonds.
    ai = face * rate_k * frac
    ai = np.where(status == STATUS_OK, ai, 0.0)

    block.amt[:n, idx] = amt
    block.x[:n, idx] = np.where(status[None, :] == STATUS_OK, x, 0.0)
    block.pay[:n, idx] = skel.pay[:, None]
    block.pay[n:, idx] = skel.pay[-1]
    block.ai[idx] = ai
    block.outstanding[idx] = np.where(status == STATUS_OK, skel.out_start[k], 1.0)
    block.freq[idx] = float(skel.freq)
    block.settle[idx] = settle
    block.face[idx] = face
    block.status[idx] = status


def build_block(specs: Sequence[RowSpec]) -> Block:
    """Assemble a Block from row specifications. Rows are grouped by shared skeleton."""
    r = len(specs)
    if r == 0:
        raise PricingError("cannot build a block from zero rows")
    width = max(s.skel.n for s in specs)
    block = Block(
        amt=np.zeros((width, r)),
        x=np.zeros((width, r)),
        pay=np.zeros((width, r), dtype=np.int64),
        ai=np.zeros(r),
        outstanding=np.ones(r),
        freq=np.ones(r),
        settle=np.zeros(r, dtype=np.int64),
        face=np.ones(r),
        status=np.zeros(r, dtype=np.int8),
    )
    groups: dict[int, list[int]] = {}
    skels: dict[int, Skeleton] = {}
    for i, s in enumerate(specs):
        key = id(s.skel)
        groups.setdefault(key, []).append(i)
        skels[key] = s.skel
    for key, rows in groups.items():
        idx = np.array(rows, dtype=np.int64)
        _fill_group(block, skels[key], [specs[i] for i in rows], idx)
    return block


def row_spec(ts: TermSheet, settle: int, trunc: int = -1, exercise_price: float = 0.0) -> RowSpec:
    """Build a RowSpec for a term sheet. Prices are per 100 of face, so the face is fixed at 100."""
    steps = tuple((date_to_days(s.from_date), s.rate) for s in ts.coupon_steps)
    return RowSpec(
        skel=compile_term_sheet(ts),
        face=100.0,
        rate=ts.coupon_rate,
        steps=steps,
        redemption=ts.redemption,
        settle=settle,
        trunc=trunc,
        exercise_price=exercise_price,
    )
