"""Benchmarks: throughput, latency, scaling, certification overhead and baselines.

Every number printed comes from a measurement made by this module. Workloads are seeded. Timings
use `time.perf_counter_ns`. Each measurement is repeated and reported as a median with a 95%
bootstrap confidence interval of the median.
"""

from __future__ import annotations

import datetime as dt
import math
import os
import platform
import time
from collections.abc import Callable

import numpy as np
import orjson

from isobar import __version__, detmath
from isobar.adapters import RowParser
from isobar.batch import price_lines
from isobar.certify import neumaier_sum
from isobar.compile import Block, build_block, row_spec
from isobar.dates import date_to_days
from isobar.engine import ROW_OK, price_requests
from isobar.kernel import dirty_from_yield
from isobar.synth import random_term_sheet
from isobar.termsheet import PricingRequest, Quote, TermSheet

SEED = 20261205


def _cpu_model() -> str:
    try:
        with open("/proc/cpuinfo", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or "unknown"


def _memory_gb() -> str:
    try:
        with open("/proc/meminfo", encoding="utf-8") as fh:
            kb = int(fh.readline().split()[1])
        return f"{kb / 1024 / 1024:.1f}"
    except (OSError, ValueError, IndexError):
        pass
    try:
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [
                ("length", ctypes.c_ulong),
                ("load", ctypes.c_ulong),
                ("total", ctypes.c_ulonglong),
                ("avail", ctypes.c_ulonglong),
                ("tpf", ctypes.c_ulonglong),
                ("apf", ctypes.c_ulonglong),
                ("tv", ctypes.c_ulonglong),
                ("av", ctypes.c_ulonglong),
                ("ext", ctypes.c_ulonglong),
            ]

        st = Status()
        st.length = ctypes.sizeof(Status)
        # windll exists only on Windows. Looking it up by name keeps type checking identical on
        # every platform.
        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return "unknown"
        windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return f"{st.total / 1024**3:.1f}"
    except (AttributeError, OSError):
        return "unknown"


def environment() -> list[tuple[str, str]]:
    """Describe the machine and software the numbers were measured on."""
    return [
        ("Isobar version", __version__),
        ("CPU", _cpu_model()),
        ("Logical CPUs", str(os.cpu_count())),
        ("Memory (GB)", _memory_gb()),
        ("OS", platform.platform()),
        ("Python", platform.python_version()),
        ("NumPy", np.__version__),
        ("Workload seed", str(SEED)),
    ]


def _median_ci(samples: list[float], seed: int = 1) -> tuple[float, float, float]:
    arr = np.array(samples)
    rng = np.random.default_rng(seed)
    meds = np.median(arr[rng.integers(0, arr.size, size=(1000, arr.size))], axis=1)
    return float(np.median(arr)), float(np.quantile(meds, 0.025)), float(np.quantile(meds, 0.975))


def _time_repeated(fn: Callable[[], object], repeats: int, warmup: int = 1) -> list[float]:
    for _ in range(warmup):
        fn()
    out = []
    for _ in range(repeats):
        t0 = time.perf_counter_ns()
        fn()
        out.append((time.perf_counter_ns() - t0) / 1e9)
    return out


def _fmt_rate(rates: list[float]) -> str:
    med, lo, hi = _median_ci(rates)
    return f"{med:,.0f} [{lo:,.0f}, {hi:,.0f}]"


# --- workload -----------------------------------------------------------------------------------


def make_pool(size: int, seed: int) -> list[TermSheet]:
    """A pool of distinct structures (issue, maturity and conventions)."""
    rng = np.random.default_rng(seed)
    return [random_term_sheet(rng, options=False, exotic=False, max_years=20) for _ in range(size)]


def make_requests(pool: list[TermSheet], n: int, seed: int) -> list[PricingRequest]:
    """n requests that reuse the pool structures with their own coupon, settlement and yield."""
    rng = np.random.default_rng(seed)
    picks = rng.integers(0, len(pool), size=n)
    coupons = np.round(rng.uniform(0.01, 0.12, size=n), 5)
    fracs = rng.random(n)
    yields = np.round(rng.uniform(0.0, 0.14, size=n), 6)
    out = []
    for i in range(n):
        base = pool[int(picks[i])]
        lo, hi = date_to_days(base.issue_date), date_to_days(base.maturity_date) - 1
        settle = dt.date.fromordinal(int(lo + fracs[i] * (hi - lo)) + 719163)
        ts = base.model_copy(update={"coupon_rate": float(coupons[i])})
        out.append(
            PricingRequest(termsheet=ts, quote=Quote(settlement_date=settle, **{"yield": float(yields[i])}))
        )
    return out


def _flat(req: PricingRequest) -> bytes:
    doc = {
        **req.termsheet.model_dump(mode="json"),
        **req.quote.model_dump(mode="json", by_alias=True, exclude_none=True),
    }
    return orjson.dumps(doc)


# --- baselines ----------------------------------------------------------------------------------


def _naive_python_price(block: Block, y: np.ndarray) -> float:
    """Reprice every bond of a block with plain Python loops and math.pow."""
    total = 0.0
    amt = block.amt.tolist()
    xs = block.x.tolist()
    for j in range(block.rows):
        base = 1.0 + float(y[j]) / float(block.freq[j])
        pv = 0.0
        for i in range(block.width):
            a = amt[i][j]
            if a:
                pv += a * math.pow(base, -xs[i][j])
        total += pv
    return total


def _price_only(block: Block, y: np.ndarray) -> np.ndarray:
    """The kernel without the error bound and jets, to measure certification overhead."""
    r = detmath.log1p(y / block.freq)
    terms = detmath.exp(r * (-block.x)) * block.amt
    return neumaier_sum(terms)


def _quantlib_rates(reqs: list[PricingRequest], n: int) -> tuple[float, float] | None:
    try:
        import QuantLib as ql
        from tests.oracle.ql_ref import qd, ql_fixed_bond
    except ImportError:
        return None
    from isobar.termsheet import CouponType

    subset = [
        r
        for r in reqs
        if r.termsheet.coupon_type is CouponType.FIXED and r.termsheet.day_count.value != "ACT/ACT ICMA"
    ][:n]
    freq_map = {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}
    t0 = time.perf_counter()
    bonds = []
    for r in subset:
        bonds.append((r, *ql_fixed_bond(r.termsheet)))
    build = time.perf_counter() - t0
    t1 = time.perf_counter()
    for r, bond, sched in bonds:
        from tests.oracle.ql_ref import ql_daycounter

        sd = qd(r.quote.settlement_day)
        ql.Settings.instance().evaluationDate = sd
        ql.BondFunctions.cleanPrice(
            bond,
            r.quote.yield_,
            ql_daycounter(r.termsheet.day_count, sched),
            ql.Compounded,
            freq_map[r.termsheet.frequency],
            sd,
        )
    price = time.perf_counter() - t1
    return len(subset) / (build + price), len(subset) / price


# --- the benchmark ------------------------------------------------------------------------------


def run_benchmarks(quick: bool = True, workers: int = 1) -> str:
    """Run all benchmarks and return a Markdown report."""
    repeats = 5 if quick else 10
    pool_size = 300 if quick else 1000
    n_e2e = 8_000 if quick else 50_000
    n_file = 20_000 if quick else 100_000
    lat_calls = 1_500 if quick else 5_000
    chunk = 4096
    lines: list[str] = ["# Benchmark results", ""]
    lines += ["## Environment", "", "| Item | Value |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in environment()]
    lines += [
        "",
        "Workload: bonds are drawn from a pool of "
        f"{pool_size} distinct structures (conventions, issue and maturity dates, up to 20 "
        "years, fixed-rate and zero-coupon and step-up), each with its own coupon, "
        "settlement date and yield. Prices are per 100 of face. Rates are bonds per second "
        "as median [95% CI of the median]. "
        f"Repeats per measurement: {repeats}.",
        "",
    ]

    pool = make_pool(pool_size, SEED)
    reqs = make_requests(pool, n_e2e, SEED + 1)

    # 1. Kernel reprice on cached blocks.
    specs = [row_spec(r.termsheet, r.quote.settlement_day) for r in reqs[:chunk]]
    block = build_block(specs)
    rng = np.random.default_rng(SEED + 2)
    ys = rng.uniform(0.0, 0.14, size=block.rows)
    t_build = _time_repeated(lambda: build_block(specs), max(3, repeats // 2))
    t_kernel = _time_repeated(lambda: dirty_from_yield(block, ys), repeats)
    t_price_only = _time_repeated(lambda: _price_only(block, ys), repeats)
    t_jets = _time_repeated(lambda: dirty_from_yield(block, ys, order=2), repeats)
    rate = lambda t: [block.rows / s for s in t]  # noqa: E731
    lines += [
        "## Throughput by stage (one process)",
        "",
        f"Block of {block.rows} bonds, up to {block.width} cash flows each.",
        "",
        "| Stage | Bonds per second |",
        "|---|---|",
        f"| Reprice at new yields, price and error bound (cached schedules) | {_fmt_rate(rate(t_kernel))} |",
        f"| Reprice, price only, no error bound | {_fmt_rate(rate(t_price_only))} |",
        f"| Reprice with duration and convexity (order-2 jets) | {_fmt_rate(rate(t_jets))} |",
        f"| Build the block from compiled schedules | {_fmt_rate(rate(t_build))} |",
        "",
    ]
    cert = np.median(t_kernel) / np.median(t_price_only)
    lines += [
        f"Cost of the error bound: the certified reprice takes {cert:.2f} times as long as a "
        "price-only reprice.",
        "",
    ]

    # 2. End to end from request objects.
    from isobar.compile import build_skeleton

    sample = reqs[: min(len(reqs), n_e2e)]
    price_requests(sample)  # warm the schedule cache
    warm = [len(sample) / s for s in _time_repeated(lambda: price_requests(sample), max(3, repeats // 2))]

    def cold() -> object:
        build_skeleton.cache_clear()
        return price_requests(sample)

    cold_rates = [len(sample) / s for s in _time_repeated(cold, max(3, repeats // 3))]
    lines += [
        "## End to end from parsed requests (one process)",
        "",
        f"{len(sample)} requests, solving nothing (yield quotes), computing price, accrued "
        "interest, duration, convexity, DV01 and the error bound.",
        "",
        "| Schedule cache | Bonds per second |",
        "|---|---|",
        f"| Warm | {_fmt_rate(warm)} |",
        f"| Cold (compile every structure) | {_fmt_rate(cold_rates)} |",
        "",
    ]

    # 3. File pipeline and worker scaling.
    file_reqs = make_requests(pool, n_file, SEED + 3)
    file_lines = [_flat(r) for r in file_reqs]
    parser = RowParser("jsonl")
    lines += [
        "## File pipeline and worker scaling",
        "",
        f"{len(file_lines)} JSON lines parsed, validated and priced.",
        "",
        "| Workers | Bonds per second | Speed-up | Output digest |",
        "|---|---|---|---|",
    ]
    counts = sorted({1, *(w for w in (2, 4, 8, 12) if w <= (os.cpu_count() or 1) and (not quick or w <= 4))})
    if workers > 1:
        counts = sorted({*counts, workers})
    base_rate = 0.0
    digests: set[str] = set()
    for w in counts:
        reps = max(2, repeats // 3)
        times, digest = [], ""
        for _ in range(reps):
            t0 = time.perf_counter()
            res = price_lines(parser, file_lines, workers=w, chunk=chunk)
            times.append(time.perf_counter() - t0)
            digest = res.digest()
        digests.add(digest)
        rates = [len(file_lines) / s for s in times]
        med = float(np.median(rates))
        base_rate = base_rate or med
        lines.append(f"| {w} | {_fmt_rate(rates)} | {med / base_rate:.2f}x | `{digest[:16]}` |")
    lines += ["", f"Distinct output digests across worker counts: {len(digests)} (must be 1).", ""]

    # 4. Latency of one bond.
    solo = reqs[:200]
    for r in solo:
        price_requests([r])
    lat = []
    for i in range(lat_calls):
        r = solo[i % len(solo)]
        t0 = time.perf_counter_ns()
        price_requests([r])
        lat.append((time.perf_counter_ns() - t0) / 1e3)
    q = np.quantile(lat, [0.5, 0.95, 0.99, 0.999])
    lines += [
        "## Latency of pricing one bond (warm schedule cache)",
        "",
        f"{lat_calls} calls of `price_requests` with one request, including Python overhead.",
        "",
        "| p50 | p95 | p99 | p99.9 |",
        "|---|---|---|---|",
        f"| {q[0]:.0f} us | {q[1]:.0f} us | {q[2]:.0f} us | {q[3]:.0f} us |",
        "",
    ]

    # 5. Baselines.
    lines += ["## Baselines", ""]
    small = build_block(specs[:512])
    ys_small = ys[:512]
    t_naive = _time_repeated(lambda: _naive_python_price(small, ys_small), max(3, repeats // 2))
    t_vec = _time_repeated(lambda: dirty_from_yield(small, ys_small), repeats)
    lines += [
        "| Method | Bonds per second | Notes |",
        "|---|---|---|",
        f"| Naive Python loops with `math.pow`, from compiled flows | {_fmt_rate([512 / s for s in t_naive])} | no error bound |",
        f"| Isobar kernel on the same block | {_fmt_rate([512 / s for s in t_vec])} | with error bound |",
    ]
    ql_rates = _quantlib_rates(reqs, 300 if quick else 2000)
    if ql_rates is None:
        lines.append(
            "| QuantLib loop | not available | QuantLib is a test dependency and was not importable |"
        )
    else:
        lines.append(
            f"| QuantLib: build the bond and price it | {ql_rates[0]:,.0f} | one measurement, includes building the schedule |"
        )
        lines.append(f"| QuantLib: price an existing bond object | {ql_rates[1]:,.0f} | one measurement |")
        lines.append(
            f"| Isobar end to end, cold cache | {_fmt_rate(cold_rates)} | comparable to building and pricing |"
        )
        lines.append(
            f"| Isobar end to end, warm cache | {_fmt_rate(warm)} | comparable to pricing an existing bond |"
        )
    lines.append("")
    ok = int((price_requests(sample[:1000]).status == ROW_OK).sum())
    lines.append(f"Sanity check: {ok} of {min(1000, len(sample))} sampled requests priced without error.")
    return "\n".join(lines)
