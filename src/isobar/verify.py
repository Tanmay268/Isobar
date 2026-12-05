"""Self-verification: the checks behind `isobar verify`.

Each check returns a CheckResult. The checks cover determinism, batch independence, the solver
round trip, accounting identities and the error bound against the arbitrary-precision oracle.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from multiprocessing import get_context
from typing import Any

import numpy as np
import orjson

from isobar.adapters import RowParser
from isobar.batch import price_lines
from isobar.compile import STATUS_OK, build_block, row_spec
from isobar.dates import date_to_days
from isobar.engine import ROW_OK, price_requests
from isobar.kernel import dirty_from_yield, quote
from isobar.oracle import prepare
from isobar.synth import random_requests, random_term_sheet
from isobar.termsheet import PricingRequest

# Worker processes are started with spawn on every platform. Forking a multi-threaded process, as the
# dashboard server is, can deadlock, and spawn keeps Windows and Linux behaviour identical.
SPAWN = get_context("spawn")


@dataclass
class CheckResult:
    """Outcome of one verification check."""

    name: str
    passed: bool
    detail: str
    seconds: float = 0.0
    data: dict[str, Any] = field(default_factory=dict)


@dataclass
class BoundReport:
    """Result of comparing engine prices with the oracle."""

    compared: int = 0
    violations: int = 0
    max_ratio: float = 0.0
    p99_ratio: float = 0.0
    median_ratio: float = 0.0
    ratios: list[float] = field(default_factory=list, repr=False)
    hist_counts: list[int] = field(default_factory=list)
    hist_edges: list[float] = field(default_factory=list)


YIELD_BANDS = ((-0.3, 0.0), (0.0, 0.2), (0.2, 3.0))


def _bound_chunk(args: tuple[int, int, int]) -> tuple[int, int, np.ndarray]:
    """Worker: compare engine and oracle for n bonds, `per_bond` yields each."""
    n, seed, per_bond = args
    rng = np.random.default_rng(seed + 10_000)
    sheets = [random_term_sheet(rng, options=False) for _ in range(n)]
    settle = [
        int(rng.integers(date_to_days(ts.issue_date), date_to_days(ts.maturity_date) - 1)) for ts in sheets
    ]
    block = build_block([row_spec(ts, s) for ts, s in zip(sheets, settle, strict=True)])
    # Rows with no remaining cash flow (for example, settlement after an adjusted last payment
    # date) are not priceable. The oracle is built only for priceable rows.
    prepared = {
        i: prepare(ts, s)
        for i, (ts, s) in enumerate(zip(sheets, settle, strict=True))
        if block.status[i] == STATUS_OK
    }
    ratios: list[float] = []
    violations = 0
    for k in range(per_bond):
        lo, hi = YIELD_BANDS[k % len(YIELD_BANDS)]
        y = rng.uniform(lo, hi, size=n)
        res = dirty_from_yield(block, y)
        dirty = quote(res.dirty, block)
        bound = quote(res.bound, block)
        for i in prepared:
            truth = float(prepared[i].dirty(float(y[i])))
            err = abs(float(dirty[i]) - truth)
            violations += err > bound[i]
            ratios.append(err / float(bound[i]) if bound[i] > 0 else 0.0)
    return len(ratios), int(violations), np.array(ratios)


def validate_bound(
    n_comparisons: int, seed: int = 1, workers: int = 1, per_bond: int = 6, chunk_bonds: int = 250
) -> BoundReport:
    """Compare engine prices with the oracle on about n_comparisons random (bond, yield) pairs."""
    bonds = max(1, n_comparisons // per_bond)
    jobs = [
        (min(chunk_bonds, bonds - s), seed * 1_000_003 + s, per_bond) for s in range(0, bonds, chunk_bonds)
    ]
    if workers <= 1:
        results = [_bound_chunk(j) for j in jobs]
    else:
        with ProcessPoolExecutor(max_workers=workers, mp_context=SPAWN) as pool:
            results = list(pool.map(_bound_chunk, jobs))
    ratios = np.concatenate([r[2] for r in results]) if results else np.zeros(0)
    report = BoundReport(compared=sum(r[0] for r in results), violations=sum(r[1] for r in results))
    if ratios.size:
        report.max_ratio = float(ratios.max())
        report.p99_ratio = float(np.quantile(ratios, 0.99))
        report.median_ratio = float(np.median(ratios))
        counts, edges = np.histogram(np.minimum(ratios, 1.2), bins=24, range=(0.0, 1.2))
        report.hist_counts = [int(c) for c in counts]
        report.hist_edges = [float(e) for e in edges]
    return report


def _flat(req: PricingRequest) -> dict[str, object]:
    ts = req.termsheet.model_dump(mode="json")
    q = req.quote.model_dump(mode="json", by_alias=True, exclude_none=True)
    return {**ts, **q}


def check_determinism(n: int = 1200, workers: tuple[int, ...] = (1, 2, 4)) -> CheckResult:
    """The output digest must be identical for every worker count."""
    t0 = time.perf_counter()
    lines = [orjson.dumps(_flat(r)) for r in random_requests(n, seed=2026)]
    digests = {w: price_lines(RowParser("jsonl"), lines, workers=w, chunk=211).digest() for w in workers}
    same = len(set(digests.values())) == 1
    detail = f"{n} bonds, workers {list(workers)}, digest {next(iter(digests.values()))[:16]}"
    return CheckResult(
        "determinism across worker counts (I6)",
        same,
        detail,
        time.perf_counter() - t0,
        {"digests": {str(w): d for w, d in digests.items()}},
    )


def check_batch_independence(n: int = 300) -> CheckResult:
    """A bond priced alone must give the same bytes as the same bond inside a batch."""
    t0 = time.perf_counter()
    reqs = random_requests(n, seed=99)
    whole = price_requests(reqs)
    bad = 0
    for i in range(0, n, 7):
        solo = price_requests([reqs[i]])
        for name in whole.cols:
            if whole.cols[name][i : i + 1].tobytes() != solo.cols[name][0:1].tobytes():
                bad += 1
    return CheckResult(
        "batch composition independence (I14)",
        bad == 0,
        f"{len(range(0, n, 7))} bonds compared alone and in a batch of {n}, {bad} differences",
        time.perf_counter() - t0,
    )


def check_identities(n: int = 1500) -> CheckResult:
    """Clean + accrued = dirty (I2), price falls as yield rises (I5), solver round trip (I1)."""
    t0 = time.perf_counter()
    reqs = [r for r in random_requests(n, seed=5, options=False) if r.quote.yield_ is not None]
    res = price_requests(reqs)
    ok = res.status == ROW_OK
    c = res.cols
    i2 = float(np.max(np.abs(c["clean"][ok] + c["accrued"][ok] - c["dirty"][ok])))
    specs = [row_spec(r.termsheet, r.quote.settlement_day) for r in reqs]
    block = build_block(specs)
    y = np.array([float(r.quote.yield_ or 0.0) for r in reqs])
    live = block.status == STATUS_OK
    p1 = dirty_from_yield(block, y).dirty
    p2 = dirty_from_yield(block, y + 1e-4).dirty
    i5 = bool(np.all(p2[live] < p1[live]))
    back = [
        PricingRequest(
            termsheet=r.termsheet,
            quote=r.quote.model_copy(update={"yield_": None, "clean_price": float(c["clean"][i])}),
        )
        for i, r in enumerate(reqs)
        if ok[i]
    ]
    again = price_requests(back)
    ys = c["yield_"][ok]
    i1 = float(np.max(np.abs(again.cols["yield_"][again.status == ROW_OK] - ys[again.status == ROW_OK])))
    passed = i2 < 1e-12 and i5 and i1 < 1e-9
    return CheckResult(
        "accounting identities and solver round trip (I1, I2, I5)",
        passed,
        f"max |clean+accrued-dirty| {i2:.1e}, monotone {i5}, max yield round-trip error {i1:.1e}",
        time.perf_counter() - t0,
    )


def check_bound(comparisons: int, workers: int = 1) -> CheckResult:
    """The reported error bound must never be smaller than the error against the oracle."""
    t0 = time.perf_counter()
    rep = validate_bound(comparisons, seed=1, workers=workers)
    passed = rep.violations == 0 and rep.compared > 0
    detail = (
        f"{rep.compared} comparisons, {rep.violations} violations, error/bound max "
        f"{rep.max_ratio:.3f}, p99 {rep.p99_ratio:.3f}, median {rep.median_ratio:.3f}"
    )
    data = {
        "compared": rep.compared,
        "violations": rep.violations,
        "max_ratio": rep.max_ratio,
        "p99_ratio": rep.p99_ratio,
        "median_ratio": rep.median_ratio,
        "hist_counts": rep.hist_counts,
        "hist_edges": rep.hist_edges,
    }
    return CheckResult("error bound against the oracle (I8)", passed, detail, time.perf_counter() - t0, data)


def run_checks(
    quick: bool = True, workers: int = 1, bound_comparisons: int | None = None
) -> list[CheckResult]:
    """Run all checks. `quick` keeps the total under about a minute."""
    n_bound = bound_comparisons if bound_comparisons is not None else (6000 if quick else 600_000)
    checks: list[Callable[[], CheckResult]] = [
        lambda: check_determinism(1200 if quick else 6000, (1, 2, 4)),
        lambda: check_batch_independence(300 if quick else 1500),
        lambda: check_identities(1500 if quick else 8000),
        lambda: check_bound(n_bound, workers),
    ]
    return [c() for c in checks]
