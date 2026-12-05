"""Request handlers for the dashboard. Each function takes parsed JSON and returns JSON-ready data.

The handlers call the same engine, compiler, solver and verification code as the command line. No
pricing logic lives in the dashboard.
"""

from __future__ import annotations

import csv
import io
import os
import platform
import time
from array import array
from collections import Counter
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import numpy as np
import orjson

from isobar import __version__
from isobar.adapters import RowParser, known_columns
from isobar.batch import CSV_COLUMNS, stream_file
from isobar.bench import SEED, make_pool, make_requests, run_benchmarks
from isobar.calendars import BusinessDayConvention
from isobar.curve import Curve, parse_curve_text
from isobar.daycount import DayCount
from isobar.elasticity import estimate_with_samples, load_demand_text, synthetic_demand
from isobar.errors import InputError, IsobarError, PricingError
from isobar.explain import calendar_table, daycount_table, list_calendars, option_yields, schedule_table
from isobar.receipt import build_receipt, canonical_input, render_html
from isobar.synth import random_requests
from isobar.termsheet import ALLOWED_FREQUENCIES, PricingRequest
from isobar.verify import (
    CheckResult,
    check_batch_independence,
    check_bound,
    check_determinism,
    check_identities,
)
from isobar.web.jobs import Job, JobManager

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "data"
DOCS = ROOT / "docs"
BENCH = ROOT / "bench"

MAX_VIEW_ROWS = 50_000
MAX_GENERATE_PORTFOLIO = 200_000
MAX_GENERATE_DIVERSE = 2_000
MAX_BOUND_COMPARISONS = 3_000_000
SAMPLE_FILES = {"termsheets.jsonl": "sample_termsheets.jsonl", "bonds.csv": "sample_bonds.csv"}
TABLE_COLUMNS = (
    "row",
    "id",
    "status",
    "message",
    "settlement_date",
    "clean_price",
    "dirty_price",
    "accrued_interest",
    "yield",
    "modified_duration",
    "convexity",
    "dv01",
    "error_bound_dirty",
    "z_spread",
    "yield_to_worst",
    "yield_to_best",
)


class ApiError(Exception):
    """An error the dashboard can show: an HTTP status, a message and optionally a form field."""

    def __init__(self, status: int, message: str, field: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.message = message
        self.field = field


def _wrap(err: IsobarError) -> ApiError:
    field = getattr(err, "field", "")
    return ApiError(422, getattr(err, "message", str(err)), field)


# --- metadata and samples ------------------------------------------------------------------------


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def presets() -> list[dict[str, Any]]:
    """Ready-made bonds that show the main features. Each one prices without error."""
    base = {"frequency": 2, "day_count": "ACT/ACT ISDA", "calendar": "weekends"}
    settle = {"settlement_date": "2026-03-04"}
    sample = orjson.loads(_read(DATA / "sample_bond.json"))
    sample_quote = {k: sample.pop(k) for k in ("settlement_date", "clean_price")}
    return [
        {
            "id": "plain",
            "name": "Plain ten-year bond",
            "about": "A fixed 7% semi-annual bond priced from a yield.",
            "termsheet": {
                **base,
                "id": "PLAIN-10Y",
                "coupon_rate": 0.07,
                "issue_date": "2024-01-15",
                "maturity_date": "2034-01-15",
            },
            "quote": {**settle, "yield": 0.065},
        },
        {
            "id": "callable",
            "name": "Callable, long first coupon, ex-coupon window",
            "about": "A holiday calendar, an explicit first coupon date, a seven-day ex-coupon window and two "
            "call dates. Priced from a clean price, so the engine solves the yield and the yield to worst.",
            "termsheet": sample,
            "quote": sample_quote,
        },
        {
            "id": "puttable",
            "name": "Puttable bond",
            "about": "The holder may sell the bond back at par on two dates. Shows the yield to best.",
            "termsheet": {
                **base,
                "id": "PUT-8Y",
                "coupon_rate": 0.052,
                "issue_date": "2025-02-10",
                "maturity_date": "2033-02-10",
                "puts": [{"date": "2029-02-10", "price": 100.0}, {"date": "2031-02-10", "price": 100.0}],
            },
            "quote": {**settle, "clean_price": 94.5},
        },
        {
            "id": "zero",
            "name": "Zero-coupon bond",
            "about": "One payment at maturity. The yield compounds at the stated frequency.",
            "termsheet": {
                "id": "ZERO-5Y",
                "coupon_type": "zero",
                "frequency": 2,
                "day_count": "ACT/365F",
                "calendar": "none",
                "bdc": "unadjusted",
                "issue_date": "2025-06-01",
                "maturity_date": "2030-06-01",
            },
            "quote": {**settle, "yield": 0.058},
        },
        {
            "id": "stepup",
            "name": "Step-up coupon",
            "about": "The coupon rises on two dates. Each accrual period uses the rate in force at its start.",
            "termsheet": {
                **base,
                "id": "STEP-UP",
                "coupon_type": "step_up",
                "coupon_rate": 0.04,
                "issue_date": "2024-03-01",
                "maturity_date": "2031-03-01",
                "coupon_steps": [
                    {"from_date": "2026-03-01", "rate": 0.055},
                    {"from_date": "2028-03-01", "rate": 0.07},
                ],
            },
            "quote": {**settle, "yield": 0.06},
        },
        {
            "id": "amortizing",
            "name": "Amortizing bond",
            "about": "Principal is repaid in three steps. Prices are quoted per 100 of the principal still outstanding.",
            "termsheet": {
                **base,
                "id": "AMORT",
                "coupon_rate": 0.075,
                "issue_date": "2024-01-15",
                "maturity_date": "2032-01-15",
                "amortization": [
                    {"date": "2028-01-15", "fraction": 0.2},
                    {"date": "2029-01-15", "fraction": 0.2},
                    {"date": "2030-01-15", "fraction": 0.2},
                ],
            },
            "quote": {**settle, "yield": 0.07},
        },
        {
            "id": "monthly",
            "name": "Monthly coupons on a holiday calendar",
            "about": "ACT/360 with modified-following dates. Several payment dates move, which the Schedule tab marks.",
            "termsheet": {
                "id": "MONTHLY",
                "frequency": 12,
                "day_count": "ACT/360",
                "calendar": "sample_holidays",
                "bdc": "modified_following",
                "coupon_rate": 0.0825,
                "issue_date": "2025-01-31",
                "maturity_date": "2028-01-31",
                "end_of_month": True,
            },
            "quote": {**settle, "yield": 0.079},
        },
    ]


def meta() -> dict[str, Any]:
    """Facts about the engine and the choices the forms offer."""
    return {
        "version": __version__,
        "python": platform.python_version(),
        "numpy": np.__version__,
        "platform": platform.platform(),
        "cpus": os.cpu_count() or 1,
        "day_counts": [d.value for d in DayCount],
        "conventions": [b.value for b in BusinessDayConvention],
        "frequencies": list(ALLOWED_FREQUENCIES),
        "calendars": list_calendars(),
        "presets": presets(),
        "column_names": list(known_columns()),
        "samples": [
            {"id": "termsheets.jsonl", "name": "400 sample bonds (JSONL)", "rows": 400},
            {"id": "bonds.csv", "name": "12 bonds with different column names (CSV)", "rows": 12},
        ],
    }


def sample_text(name: str) -> str:
    """Text of a bundled sample file."""
    files = {
        "curve": "sample_curve.csv",
        "demand": "sample_demand.csv",
        "termsheets.jsonl": "sample_termsheets.jsonl",
        "bonds.csv": "sample_bonds.csv",
    }
    if name not in files:
        raise ApiError(404, f"unknown sample {name!r}")
    return _read(DATA / files[name])


# --- single bond ---------------------------------------------------------------------------------


def _curve(body: dict[str, Any]) -> Curve | None:
    spec = body.get("curve")
    if not spec:
        return None
    try:
        return parse_curve_text(
            str(spec.get("text", "")), spec.get("as_of") or None, bool(body.get("percent"))
        )
    except InputError as err:
        raise ApiError(422, err.message, "curve") from err


def _request(body: dict[str, Any], need_quote: bool = True) -> PricingRequest:
    ts, q = body.get("termsheet"), body.get("quote")
    if not isinstance(ts, dict):
        raise ApiError(400, "send the term sheet as an object under 'termsheet'")
    if q is None and not need_quote:
        q = {"settlement_date": ts.get("issue_date"), "yield": 0.05}
    if not isinstance(q, dict):
        raise ApiError(400, "send the quote as an object under 'quote'")
    try:
        return RowParser("jsonl", percent=bool(body.get("percent"))).parse(
            orjson.dumps({"termsheet": ts, "quote": q}), 0
        )
    except InputError as err:
        raise _wrap(err) from err


def price(body: dict[str, Any]) -> dict[str, Any]:
    """Price one bond and return everything the Price page shows."""
    req = _request(body)
    curve = _curve(body)
    try:
        rc = build_receipt(req, curve)
        options = option_yields(req, curve)
        schedule = schedule_table(req.termsheet)
    except IsobarError as err:
        raise _wrap(err) from err
    curve_json = None
    if curve is not None:
        t = curve.t[1:]
        curve_json = {
            "as_of": curve.as_of,
            "t": t.tolist(),
            "zero": (-curve.ln_df[1:] / t).tolist(),
            "df": np.exp(curve.ln_df[1:]).tolist(),
        }
    return {
        "record": rc.record,
        "receipt_hash": rc.hash,
        "ladder": rc.ladder,
        "chart": [[a, b] for a, b in rc.curve_points],
        "schedule": schedule,
        "options": options,
        "curve": curve_json,
        "request": orjson.loads(canonical_input(req)),
        "receipt_html": render_html(rc),
    }


def schedule(body: dict[str, Any]) -> dict[str, Any]:
    """Compile a term sheet and return its schedule without pricing it."""
    req = _request(body, need_quote=False)
    try:
        return {"schedule": schedule_table(req.termsheet)}
    except IsobarError as err:
        raise _wrap(err) from err


def daycount(body: dict[str, Any]) -> dict[str, Any]:
    """Days and year fractions between two dates under every convention."""
    try:
        rows = daycount_table(
            str(body.get("start", "")),
            str(body.get("end", "")),
            body.get("ref_start") or None,
            body.get("ref_end") or None,
            int(body["frequency"]) if body.get("frequency") else None,
        )
    except ValueError as exc:
        raise ApiError(422, f"dates must be YYYY-MM-DD ({exc})") from exc
    return {"rows": rows}


def calendar(body: dict[str, Any]) -> dict[str, Any]:
    """How each business-day convention moves a date on a calendar."""
    try:
        return calendar_table(
            str(body.get("calendar", "")), str(body.get("date", "")), body.get("holidays") or []
        )
    except InputError as err:
        raise _wrap(err) from err
    except ValueError as exc:
        raise ApiError(422, f"dates must be YYYY-MM-DD ({exc})") from exc


# --- batches -------------------------------------------------------------------------------------


def _clamp(value: Any, low: int, high: int, default: int) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _write_generated(path: Path, n: int, seed: int, mode: str) -> None:
    if mode == "diverse":
        reqs = random_requests(n, seed)
    else:
        reqs = make_requests(make_pool(min(300, max(10, n // 20)), SEED + seed), n, SEED + seed + 1)
    with path.open("wb") as fh:
        for r in reqs:
            doc = {
                **r.termsheet.model_dump(mode="json"),
                **r.quote.model_dump(mode="json", by_alias=True, exclude_none=True),
            }
            fh.write(orjson.dumps(doc))
            fh.write(b"\n")


def _count_rows(path: Path) -> int:
    with path.open("rb") as fh:
        n = sum(1 for line in fh if line.strip())
    return max(0, n - (1 if path.suffix == ".csv" else 0))


def batch_start(body: dict[str, Any], jobs: JobManager, log: Any = None) -> dict[str, Any]:
    """Create a batch job from an uploaded file, a sample or generated bonds."""
    source = body.get("source")
    workers = _clamp(body.get("workers"), 1, os.cpu_count() or 1, 1)
    chunk = _clamp(body.get("chunk"), 1, 100_000, 4096)
    percent = bool(body.get("percent"))
    date_format = (body.get("date_format") or None) if isinstance(body.get("date_format"), str) else None
    curve = _curve(body)
    job = jobs.create("batch")
    assert job.workdir is not None
    wd = Path(job.workdir.name)
    if source == "sample":
        name = str(body.get("sample", "termsheets.jsonl"))
        if name not in SAMPLE_FILES:
            raise ApiError(404, f"unknown sample {name!r}")
        src = wd / ("input" + Path(name).suffix)
        src.write_text(sample_text(name), encoding="utf-8")
        label = name
    elif source == "upload":
        text = body.get("content")
        name = str(body.get("filename") or "upload.jsonl")
        suffix = Path(name).suffix.lower()
        if not isinstance(text, str) or not text.strip():
            raise ApiError(400, "the uploaded file is empty")
        if suffix not in {".jsonl", ".ndjson", ".json", ".csv", ".tsv", ".txt"}:
            raise ApiError(400, f"unsupported file type {suffix!r}; use .jsonl or .csv")
        src = wd / ("input" + suffix)
        src.write_text(text, encoding="utf-8")
        label = name
    elif source == "generate":
        mode = "diverse" if body.get("mode") == "diverse" else "portfolio"
        cap = MAX_GENERATE_DIVERSE if mode == "diverse" else MAX_GENERATE_PORTFOLIO
        n = _clamp(body.get("n"), 1, cap, 1000)
        seed = _clamp(body.get("seed"), 0, 10**9, 1)
        src = wd / "input.jsonl"
        label = f"{n:,} generated bonds ({mode}, seed {seed})"
        # Generation can take a while for the diverse mix, so it runs inside the job.
        gen = (n, seed, mode)
    else:
        raise ApiError(400, "source must be 'sample', 'upload' or 'generate'")
    job.input_path = src
    job.output_path = wd / "results.jsonl"

    def work(j: Job) -> None:
        if source == "generate":
            j.message = "generating bonds"
            _write_generated(src, *gen)
        j.total = _count_rows(src)
        j.message = "pricing"
        t0 = time.perf_counter()
        summary = stream_file(
            src,
            j.output_path or src,
            curve,
            workers,
            chunk,
            percent,
            date_format,
            progress=lambda rows: setattr(j, "done", rows),
        )
        seconds = time.perf_counter() - t0
        j.message = "summarising"
        stats, rows = _summarize(j.output_path or src)
        j.rows = rows
        j.result = {
            "label": label,
            "rows": summary.rows,
            "priced": summary.priced,
            "errors": summary.errors,
            "seconds": seconds,
            "rows_per_second": summary.rows / seconds if seconds else 0.0,
            "workers": workers,
            "chunk": chunk,
            "digest": summary.digest,
            "ignored_columns": summary.ignored_columns,
            "view_rows": len(rows),
            "truncated": summary.rows > len(rows),
            "stats": stats,
        }

    jobs.run(job, work, log)
    return {"job": job.id}


_METRICS = (
    "yield",
    "clean_price",
    "dirty_price",
    "accrued_interest",
    "modified_duration",
    "convexity",
    "dv01",
    "error_bound_dirty",
    "solver_iterations",
)


def _histogram(values: array[float], log10: bool = False, bins: int = 30) -> dict[str, Any] | None:
    """Histogram over the 1st to 99th percentile so a few extreme values do not flatten it."""
    if not len(values):
        return None
    arr = np.frombuffer(values, dtype=np.float64)
    if log10:
        arr = np.log10(np.maximum(arr, 1e-300))
    lo, hi = (
        (float(arr.min()), float(arr.max()))
        if len(arr) < 50
        else (float(np.quantile(arr, 0.01)), float(np.quantile(arr, 0.99)))
    )
    if lo == hi:
        lo, hi = float(arr.min()), float(arr.max())
    if lo == hi:
        hi = lo + 1.0
    inside = arr[(arr >= lo) & (arr <= hi)]
    counts, edges = np.histogram(inside, bins=bins, range=(lo, hi))
    return {
        "counts": counts.tolist(),
        "edges": edges.tolist(),
        "min": float(arr.min()),
        "max": float(arr.max()),
        "median": float(np.median(arr)),
        "p05": float(np.quantile(arr, 0.05)),
        "p95": float(np.quantile(arr, 0.95)),
        "outside": int(len(arr) - len(inside)),
        "log10": log10,
    }


def _summarize(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    columns = {m: array("d") for m in _METRICS}
    errors: Counter[str] = Counter()
    rows: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    with path.open("rb") as fh:
        for line in fh:
            rec = orjson.loads(line)
            if len(rows) < MAX_VIEW_ROWS:
                rows.append(rec)
            if rec["status"] != "ok":
                counts["error"] += 1
                errors[rec["message"].split(":", 1)[-1].strip()[:140] or "unknown"] += 1
                continue
            counts["ok"] += 1
            for m in _METRICS:
                columns[m].append(float(rec[m]))
            counts["ytw"] += rec.get("yield_to_worst") is not None
            counts["ytb"] += rec.get("yield_to_best") is not None
            counts["z"] += rec.get("z_spread") is not None
            counts["solved"] += rec["solver_iterations"] > 0
    stride = max(1, len(columns["yield"]) // 1500)
    scatter = [
        [columns["yield"][i], columns["clean_price"][i], columns["modified_duration"][i]]
        for i in range(0, len(columns["yield"]), stride)
    ]
    stats = {
        "histograms": {m: _histogram(columns[m], log10=(m == "error_bound_dirty")) for m in _METRICS},
        "scatter": scatter,
        "error_reasons": [{"reason": r, "count": c} for r, c in errors.most_common(12)],
        "with_yield_to_worst": counts["ytw"],
        "with_yield_to_best": counts["ytb"],
        "with_z_spread": counts["z"],
        "solved_from_price": counts["solved"],
    }
    return stats, rows


def job_status(job: Job | None) -> dict[str, Any]:
    """Public state of a job, or a 404."""
    if job is None:
        raise ApiError(404, "unknown or expired job")
    return job.public()


def batch_rows(job: Job | None, query: dict[str, str]) -> dict[str, Any]:
    """One page of batch results with sorting and filtering."""
    if job is None or job.kind != "batch":
        raise ApiError(404, "unknown or expired job")
    rows = job.rows
    status = query.get("status", "all")
    if status in ("ok", "error"):
        rows = [r for r in rows if r["status"] == status]
    text = query.get("q", "").strip().lower()
    if text:
        rows = [
            r
            for r in rows
            if text in str(r.get("id", "")).lower() or text in str(r.get("message", "")).lower()
        ]
    sort = query.get("sort", "row")
    if sort in TABLE_COLUMNS:
        rows = sorted(
            rows,
            key=lambda r: (r.get(sort) is None, r.get(sort) if r.get(sort) is not None else 0),
            reverse=query.get("dir") == "desc",
        )
    offset = _clamp(query.get("offset"), 0, 10**9, 0)
    limit = _clamp(query.get("limit"), 1, 200, 50)
    page = [{k: r.get(k) for k in TABLE_COLUMNS} for r in rows[offset : offset + limit]]
    return {
        "total": len(rows),
        "offset": offset,
        "limit": limit,
        "columns": list(TABLE_COLUMNS),
        "rows": page,
    }


def batch_download(job: Job | None, fmt: str) -> tuple[Iterator[bytes], str, str]:
    """Stream the full result file as JSONL or CSV."""
    if job is None or job.kind != "batch" or job.output_path is None or not job.output_path.exists():
        raise ApiError(404, "unknown or expired job")
    path = job.output_path
    if fmt == "jsonl":

        def jsonl() -> Iterator[bytes]:
            with path.open("rb") as fh:
                while chunk := fh.read(1 << 20):
                    yield chunk

        return jsonl(), "application/x-ndjson", "isobar_results.jsonl"

    def csv_rows() -> Iterator[bytes]:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        with path.open("rb") as fh:
            for i, line in enumerate(fh, 1):
                rec = orjson.loads(line)
                writer.writerow(["" if rec.get(c) is None else rec.get(c) for c in CSV_COLUMNS])
                if i % 2000 == 0:
                    yield buf.getvalue().encode()
                    buf.seek(0)
                    buf.truncate()
        yield buf.getvalue().encode()

    return csv_rows(), "text/csv; charset=utf-8", "isobar_results.csv"


def determinism_start(body: dict[str, Any], jobs: JobManager, log: Any = None) -> dict[str, Any]:
    """Price the same file with several worker counts and chunk sizes and compare the digests."""
    src_job = jobs.get(str(body["job"])) if body.get("job") else None
    job = jobs.create("determinism")
    assert job.workdir is not None
    if src_job is not None and src_job.input_path is not None and src_job.input_path.exists():
        src = src_job.input_path
    else:
        src = Path(job.workdir.name) / "input.jsonl"
        src.write_text(sample_text("termsheets.jsonl"), encoding="utf-8")
    cpus = os.cpu_count() or 1
    plan = [(1, 4096), (2, 4096), (4, 4096), (1, 37), (2, 500)]
    plan = [(w, c) for w, c in plan if w <= cpus]
    job.total = len(plan)

    def work(j: Job) -> None:
        runs = []
        for w, c in plan:
            t0 = time.perf_counter()
            summary = stream_file(src, Path(j.workdir.name) / "out.jsonl", workers=w, chunk=c)  # type: ignore[union-attr]
            runs.append(
                {
                    "workers": w,
                    "chunk": c,
                    "rows": summary.rows,
                    "digest": summary.digest,
                    "seconds": time.perf_counter() - t0,
                }
            )
            j.done = len(runs)
            j.result = {"runs": runs, "identical": len({r["digest"] for r in runs}) == 1, "finished": False}
        j.result["finished"] = True

    jobs.run(job, work, log)
    return {"job": job.id}


# --- verification, benchmarks ----------------------------------------------------------------------


def _check_json(r: CheckResult) -> dict[str, Any]:
    return {
        "name": r.name,
        "passed": r.passed,
        "detail": r.detail,
        "seconds": round(r.seconds, 2),
        "data": r.data,
    }


def verify_start(body: dict[str, Any], jobs: JobManager, log: Any = None) -> dict[str, Any]:
    """Run the self-verification checks one by one so the page can show progress."""
    deep = bool(body.get("deep"))
    workers = _clamp(body.get("workers"), 1, os.cpu_count() or 1, 1)
    comparisons = _clamp(body.get("comparisons"), 600, MAX_BOUND_COMPARISONS, 600_000 if deep else 6000)
    names = [
        "determinism across worker counts (I6)",
        "batch composition independence (I14)",
        "accounting identities and solver round trip (I1, I2, I5)",
        "error bound against the oracle (I8)",
    ]
    job = jobs.create("verify")
    job.total = len(names)
    job.result = {"names": names, "checks": [], "deep": deep, "workers": workers, "comparisons": comparisons}
    runners: list[Callable[[], CheckResult]] = [
        lambda: check_determinism(6000 if deep else 1200, (1, 2, 4)),
        lambda: check_batch_independence(1500 if deep else 300),
        lambda: check_identities(8000 if deep else 1500),
        lambda: check_bound(comparisons, workers),
    ]

    def work(j: Job) -> None:
        for i, run in enumerate(runners):
            j.message = names[i]
            j.result["checks"].append(_check_json(run()))
            j.done = i + 1

    jobs.run(job, work, log)
    return {"job": job.id}


def bench_start(body: dict[str, Any], jobs: JobManager, log: Any = None) -> dict[str, Any]:
    """Run the benchmark and return its Markdown report."""
    quick = body.get("quick", True) is not False
    workers = _clamp(body.get("workers"), 1, os.cpu_count() or 1, 1)
    job = jobs.create("bench")
    job.message = "measuring"

    def work(j: Job) -> None:
        j.result = {"markdown": run_benchmarks(quick=quick, workers=workers), "quick": quick}

    jobs.run(job, work, log)
    return {"job": job.id}


def reports() -> dict[str, Any]:
    """Results that were measured earlier and stored in the repository."""

    def read(name: str) -> str | None:
        p = BENCH / name
        return _read(p) if p.is_file() else None

    bound = read("bound_validation.json")
    stress = read("stress_1m.json")
    return {
        "bound_validation": orjson.loads(bound) if bound else None,
        "stress": orjson.loads(stress) if stress else None,
        "benchmark_markdown": read("results.md"),
        "conformance_markdown": read("conformance_matrix.md"),
    }


# --- demand elasticity -----------------------------------------------------------------------------


def elasticity(body: dict[str, Any]) -> dict[str, Any]:
    """Estimate demand elasticity from CSV text or from generated data."""
    n_boot = _clamp(body.get("bootstrap"), 50, 5000, 1000)
    seed = _clamp(body.get("seed"), 0, 10**9, 0)
    try:
        confidence = float(body.get("confidence", 0.95))
    except (TypeError, ValueError) as exc:
        raise ApiError(422, "confidence must be a number between 0.5 and 0.999", "confidence") from exc
    if not 0.5 <= confidence <= 0.999:
        raise ApiError(422, "confidence must be between 0.5 and 0.999", "confidence")
    truth = None
    try:
        if body.get("source") == "generate":
            truth = float(body.get("true_elasticity", -1.4))
            price_arr, qty = synthetic_demand(
                _clamp(body.get("n"), 20, 20000, 240),
                truth,
                _clamp(body.get("data_seed"), 0, 10**9, 7),
                float(body.get("noise", 0.15)),
                float(body.get("outliers", 0.03)),
            )
        else:
            price_arr, qty = load_demand_text(str(body.get("csv", "")))
        result, boots = estimate_with_samples(price_arr, qty, n_boot, confidence, seed)
    except InputError as err:
        raise _wrap(err) from err
    except ValueError as exc:
        raise ApiError(422, str(exc)) from exc
    lp, lq = np.log(price_arr), np.log(qty)
    intercept = float(np.median(lq - result.elasticity * lp))
    stride = max(1, len(price_arr) // 1500)
    counts, edges = np.histogram(boots, bins=30)
    return {
        "estimate": {
            "elasticity": result.elasticity,
            "ci_low": result.ci_low,
            "ci_high": result.ci_high,
            "confidence": result.confidence,
            "samples": result.n_samples,
            "bootstrap": result.n_bootstrap,
            "seed": result.seed,
            "method": result.method,
            "kind": result.kind,
        },
        "true_elasticity": truth,
        "points": [[float(price_arr[i]), float(qty[i])] for i in range(0, len(price_arr), stride)],
        "fit": {"intercept": intercept, "slope": result.elasticity},
        "price_range": [float(price_arr.min()), float(price_arr.max())],
        "histogram": {"counts": counts.tolist(), "edges": edges.tolist()},
    }


# --- documents ---------------------------------------------------------------------------------------


def docs_list() -> dict[str, Any]:
    """Names and titles of the project documents."""
    items = []
    for p in [ROOT / "README.md", *sorted(DOCS.glob("*.md"))]:
        if p.is_file():
            first = next((ln[2:].strip() for ln in _read(p).splitlines() if ln.startswith("# ")), p.stem)
            items.append({"name": p.stem, "title": first})
    return {"docs": items}


def doc(name: str) -> dict[str, Any]:
    """Markdown of one project document. Only known names are served."""
    allowed = {item["name"]: item for item in docs_list()["docs"]}
    if name not in allowed:
        raise ApiError(404, f"unknown document {name!r}")
    path = ROOT / "README.md" if name == "README" else DOCS / f"{name}.md"
    return {"name": name, "title": allowed[name]["title"], "markdown": _read(path)}


__all__ = ["ApiError", "PricingError"]
