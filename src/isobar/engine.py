"""Pricing engine: from validated requests to results.

`price_requests` is a pure function of its inputs. It compiles schedules, solves for yield or
spread where the quote is a price, prices with error bounds, computes sensitivities and, for
callable and puttable bonds, the yield-to-worst and yield-to-best.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from numpy.typing import NDArray

from isobar import __version__
from isobar.compile import (
    STATUS_NO_CURVE,
    STATUS_OK,
    STATUS_TEXT,
    Block,
    RowSpec,
    build_block,
    resolve_settlement,
    row_spec,
)
from isobar.curve import Curve
from isobar.dates import I64, date_to_days, days_to_iso
from isobar.errors import InputError, PricingError, ScheduleError
from isobar.kernel import clean_from_dirty, dirty_from_curve, dirty_from_yield, quote, sensitivities
from isobar.solve import SOLVED, STATUS_NAMES, solve_spread, solve_yield
from isobar.termsheet import PricingRequest

F64 = NDArray[np.float64]

ROW_OK = 0
ROW_INPUT_ERROR = 1
ROW_NOT_PRICEABLE = 2

KIND_YIELD, KIND_CLEAN, KIND_DIRTY, KIND_SPREAD = 0, 1, 2, 3
_KIND_CODE = {
    "yield": KIND_YIELD,
    "clean_price": KIND_CLEAN,
    "dirty_price": KIND_DIRTY,
    "spread": KIND_SPREAD,
}

FLOAT_COLUMNS = (
    "clean",
    "dirty",
    "accrued",
    "yield_",
    "outstanding",
    "bound_dirty",
    "bound_clean",
    "duration",
    "convexity",
    "dv01",
    "elasticity",
    "z_spread",
    "ytw",
    "ytb",
    "residual",
)
INT_COLUMNS = ("settle", "ytw_date", "ytb_date", "iterations")
BOOL_COLUMNS = ("has_z", "has_ytw", "has_ytb")


@dataclass
class Results:
    """Columnar results, one entry per input row. Numeric fields are 0 where status is not ok."""

    n: int
    status: NDArray[np.int8]
    solver_status: NDArray[np.int8]
    message: list[str]
    cols: dict[str, NDArray[Any]] = field(default_factory=dict)
    ids: list[str] = field(default_factory=list)
    rows: NDArray[np.int64] = field(default_factory=lambda: np.zeros(0, dtype=np.int64))

    @staticmethod
    def empty(n: int) -> Results:
        cols: dict[str, NDArray[Any]] = {}
        for name in FLOAT_COLUMNS:
            cols[name] = np.zeros(n)
        for name in INT_COLUMNS:
            cols[name] = np.zeros(n, dtype=np.int64)
        for name in BOOL_COLUMNS:
            cols[name] = np.zeros(n, dtype=bool)
        return Results(
            n,
            np.zeros(n, dtype=np.int8),
            np.zeros(n, dtype=np.int8),
            [""] * n,
            cols,
            [""] * n,
            np.arange(1, n + 1, dtype=np.int64),
        )

    @staticmethod
    def concat(parts: Sequence[Results]) -> Results:
        """Join results in order. The output does not depend on how the input was chunked."""
        n = sum(p.n for p in parts)
        out = Results.empty(n)
        out.status = np.concatenate([p.status for p in parts]) if parts else out.status
        out.solver_status = np.concatenate([p.solver_status for p in parts]) if parts else out.solver_status
        out.message = [m for p in parts for m in p.message]
        out.ids = [i for p in parts for i in p.ids]
        out.rows = np.concatenate([p.rows for p in parts]) if parts else out.rows
        for name in out.cols:
            out.cols[name] = np.concatenate([p.cols[name] for p in parts])
        return out

    def digest(self) -> str:
        """SHA-256 over the engine version and every output column, independent of chunking."""
        acc = DigestAccumulator()
        acc.update(self)
        return acc.hexdigest()


class DigestAccumulator:
    """Computes `Results.digest` incrementally, so large runs need not hold all results.

    One hash runs per column over the bytes of that column in row order. Hashing a column in
    pieces gives the same value as hashing it whole, so the digest does not depend on how the rows
    were split into chunks.
    """

    def __init__(self) -> None:
        self._status = hashlib.sha256()
        self._solver = hashlib.sha256()
        self._cols = {name: hashlib.sha256() for name in (*FLOAT_COLUMNS, *INT_COLUMNS, *BOOL_COLUMNS)}
        self._messages = hashlib.sha256()

    def update(self, res: Results) -> None:
        self._status.update(res.status.tobytes())
        self._solver.update(res.solver_status.tobytes())
        for name, h in self._cols.items():
            h.update(res.cols[name].tobytes())
        for m in res.message:
            self._messages.update(m.encode() + b"\x00")

    def hexdigest(self) -> str:
        final = hashlib.sha256()
        final.update(__version__.encode() + b"|")
        final.update(self._status.digest())
        final.update(self._solver.digest())
        for h in self._cols.values():
            final.update(h.digest())
        final.update(self._messages.digest())
        return final.hexdigest()


def _set(res: Results, pos: NDArray[np.int64], **arrays: NDArray[Any]) -> None:
    for name, values in arrays.items():
        res.cols[name][pos] = values


def _aggregate_options(
    bond: NDArray[np.int64], y: F64, date: I64, pick_max: bool
) -> tuple[NDArray[np.int64], F64, I64]:
    """For each bond return the minimum (or maximum) yield and the date it occurs on.

    Ties are broken by the earliest date, so the result is deterministic.
    """
    key = -y if pick_max else y
    order = np.lexsort((date, key, bond))
    b, yy, dd = bond[order], y[order], date[order]
    first = np.flatnonzero(np.r_[True, b[1:] != b[:-1]])
    return b[first], yy[first], dd[first]


def price_requests(requests: Sequence[PricingRequest | InputError], curve: Curve | None = None) -> Results:
    """Price a list of requests. Invalid rows are reported in the results, not raised."""
    n = len(requests)
    res = Results.empty(n)
    positions: list[int] = []
    specs: list[RowSpec] = []
    kinds: list[int] = []
    values: list[float] = []
    reqs: list[PricingRequest] = []

    for i, item in enumerate(requests):
        if isinstance(item, InputError):
            res.status[i] = ROW_INPUT_ERROR
            res.message[i] = str(item)
            continue
        ts, q = item.termsheet, item.quote
        try:
            settle = resolve_settlement(
                ts,
                None if q.settlement_date is None else date_to_days(q.settlement_date),
                None if q.trade_date is None else date_to_days(q.trade_date),
            )
            spec = row_spec(ts, settle)
        except (ScheduleError, PricingError, ValueError) as exc:
            res.status[i] = ROW_INPUT_ERROR
            res.message[i] = str(exc)
            continue
        res.ids[i] = ts.id
        positions.append(i)
        specs.append(spec)
        reqs.append(item)
        kinds.append(_KIND_CODE[q.kind])
        raw = {
            "yield": q.yield_,
            "clean_price": q.clean_price,
            "dirty_price": q.dirty_price,
            "spread": q.spread,
        }[q.kind]
        assert raw is not None
        values.append(raw)

    if not specs:
        return res
    pos = np.array(positions, dtype=np.int64)
    kind = np.array(kinds, dtype=np.int64)
    val = np.array(values)
    block = build_block(specs)
    m = block.rows

    if curve is None:
        block.status[(kind == KIND_SPREAD) & (block.status == STATUS_OK)] = STATUS_NO_CURVE
    live = block.status == STATUS_OK
    for r in np.flatnonzero(~live):
        res.status[pos[r]] = ROW_NOT_PRICEABLE
        res.message[pos[r]] = STATUS_TEXT[int(block.status[r])]

    # Present value (per 100 of original face) that the yield must reproduce.
    target = np.zeros(m)
    y = np.zeros(m)
    y[kind == KIND_YIELD] = val[kind == KIND_YIELD]
    sp_rows = np.flatnonzero(live & (kind == KIND_SPREAD))
    if sp_rows.size:
        assert curve is not None
        target[sp_rows] = dirty_from_curve(block.take(sp_rows), curve, val[sp_rows]).dirty
    cl = live & (kind == KIND_CLEAN)
    target[cl] = (val[cl] + block.ai[cl]) * block.outstanding[cl]
    dr = live & (kind == KIND_DIRTY)
    target[dr] = val[dr] * block.outstanding[dr]

    solver_status = np.zeros(m, dtype=np.int8)
    iterations = np.zeros(m, dtype=np.int32)
    residual = np.zeros(m)
    need = np.flatnonzero(live & (kind != KIND_YIELD))
    if need.size:
        sol = solve_yield(block.take(need), target[need])
        y[need] = sol.value
        solver_status[need] = sol.status
        iterations[need] = sol.iterations
        residual[need] = sol.residual
        for r in need[sol.status != SOLVED]:
            live[r] = False
            res.status[pos[r]] = ROW_NOT_PRICEABLE
            res.message[pos[r]] = f"solver: {STATUS_NAMES[int(solver_status[r])]}"

    rows = np.flatnonzero(live)
    if rows.size == 0:
        return res
    sub = block.take(rows)
    yy = y[rows]
    price = dirty_from_yield(sub, yy, order=2)
    dirty_q = quote(price.dirty, sub)
    clean, bound_clean = clean_from_dirty(dirty_q, sub.ai, quote(price.bound, sub))
    duration, convexity, dv01, elasticity = sensitivities(price, yy)
    p = pos[rows]
    res.status[p] = ROW_OK
    res.solver_status[p] = solver_status[rows]
    _set(
        res,
        p,
        clean=clean,
        dirty=dirty_q,
        accrued=sub.ai,
        yield_=yy,
        outstanding=sub.outstanding,
        bound_dirty=quote(price.bound, sub),
        bound_clean=bound_clean,
        duration=duration,
        convexity=convexity,
        dv01=dv01 / sub.outstanding,
        elasticity=elasticity,
        residual=residual[rows],
        iterations=iterations[rows],
        settle=sub.settle,
    )

    if curve is not None:
        zs = np.zeros(rows.size)
        is_sp = kind[rows] == KIND_SPREAD
        zs[is_sp] = val[rows][is_sp]
        others = np.flatnonzero(~is_sp)
        if others.size:
            zsol = solve_spread(sub.take(others), curve, price.dirty[others])
            zs[others] = zsol.value
            has = np.ones(rows.size, dtype=bool)
            has[others] = zsol.status == SOLVED
        else:
            has = np.ones(rows.size, dtype=bool)
        _set(res, p, z_spread=np.where(has, zs, 0.0), has_z=has)

    _price_options(res, p, rows, specs, reqs, yy, price.dirty)
    return res


def _price_options(
    res: Results,
    p: NDArray[np.int64],
    rows: NDArray[np.int64],
    specs: list[RowSpec],
    reqs: list[PricingRequest],
    ytm: F64,
    pv: F64,
) -> None:
    """Yield-to-worst for callable bonds and yield-to-best for puttable bonds."""
    opt_specs: list[RowSpec] = []
    owner: list[int] = []  # index into rows
    is_put: list[bool] = []
    exercise_date: list[int] = []
    for k, r in enumerate(rows):
        spec, req = specs[int(r)], reqs[int(r)]
        skel = spec.skel
        for j, call in zip(skel.call_idx, req.termsheet.calls, strict=True):
            opt_specs.append(row_spec(req.termsheet, spec.settle, j, call.price))
            owner.append(k)
            is_put.append(False)
            exercise_date.append(int(skel.pay[j]))
        for j, put in zip(skel.put_idx, req.termsheet.puts, strict=True):
            opt_specs.append(row_spec(req.termsheet, spec.settle, j, put.price))
            owner.append(k)
            is_put.append(True)
            exercise_date.append(int(skel.pay[j]))
    if not opt_specs:
        return
    block = build_block(opt_specs)
    owner_a = np.array(owner, dtype=np.int64)
    put_a = np.array(is_put, dtype=bool)
    date_a = np.array(exercise_date, dtype=np.int64)
    sol = solve_yield(block, pv[owner_a])
    valid = sol.status == SOLVED
    maturity = np.array([int(specs[int(r)].skel.pay[-1]) for r in rows], dtype=np.int64)

    for want_put, name, pick_max in ((False, "ytw", False), (True, "ytb", True)):
        sel = valid & (put_a == want_put)
        if not sel.any():
            continue
        owners_with = np.unique(owner_a[sel])
        bond = np.concatenate([owner_a[sel], owners_with])
        yy = np.concatenate([sol.value[sel], ytm[owners_with]])
        dd = np.concatenate([date_a[sel], maturity[owners_with]])
        b, best, when = _aggregate_options(bond, yy, dd, pick_max)
        res.cols[name][p[b]] = best
        res.cols[f"{name}_date"][p[b]] = when
        res.cols[f"has_{name}"][p[b]] = True


def results_to_records(res: Results) -> list[dict[str, Any]]:
    """Convert results to JSON-ready dictionaries. Failed rows carry no numbers, never NaN."""
    out: list[dict[str, Any]] = []
    c = res.cols
    for i in range(res.n):
        rec: dict[str, Any] = {
            "id": res.ids[i],
            "row": int(res.rows[i]),
            "status": "ok" if res.status[i] == ROW_OK else "error",
            "message": res.message[i],
        }
        if res.status[i] == ROW_OK:
            rec.update(
                settlement_date=days_to_iso(int(c["settle"][i])),
                clean_price=float(c["clean"][i]),
                dirty_price=float(c["dirty"][i]),
                accrued_interest=float(c["accrued"][i]),
                **{"yield": float(c["yield_"][i])},
                outstanding_fraction=float(c["outstanding"][i]),
                modified_duration=float(c["duration"][i]),
                convexity=float(c["convexity"][i]),
                dv01=float(c["dv01"][i]),
                price_yield_elasticity=float(c["elasticity"][i]),
                error_bound_dirty=float(c["bound_dirty"][i]),
                error_bound_clean=float(c["bound_clean"][i]),
                z_spread=float(c["z_spread"][i]) if c["has_z"][i] else None,
                yield_to_worst=float(c["ytw"][i]) if c["has_ytw"][i] else None,
                yield_to_worst_date=days_to_iso(int(c["ytw_date"][i])) if c["has_ytw"][i] else None,
                yield_to_best=float(c["ytb"][i]) if c["has_ytb"][i] else None,
                yield_to_best_date=days_to_iso(int(c["ytb_date"][i])) if c["has_ytb"][i] else None,
                solver_iterations=int(c["iterations"][i]),
                solver_residual=float(c["residual"][i]),
            )
        out.append(rec)
    return out


__all__ = ["Block", "Results", "price_requests", "results_to_records"]
