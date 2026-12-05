"""Command-line interface: price, batch, verify, bench, elasticity, schema and demo."""

from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import orjson

from isobar import __version__
from isobar.adapters import RowParser, known_columns, load_single
from isobar.batch import price_file
from isobar.curve import Curve, load_curve
from isobar.elasticity import estimate_demand_elasticity, load_demand_csv
from isobar.engine import ROW_OK, Results, results_to_records
from isobar.errors import InputError, IsobarError
from isobar.receipt import build_receipt, render_html
from isobar.termsheet import PricingRequest, Quote, TermSheet

CSV_COLUMNS = (
    "row",
    "id",
    "status",
    "message",
    "settlement_date",
    "clean_price",
    "dirty_price",
    "accrued_interest",
    "yield",
    "outstanding_fraction",
    "modified_duration",
    "convexity",
    "dv01",
    "price_yield_elasticity",
    "error_bound_dirty",
    "error_bound_clean",
    "z_spread",
    "yield_to_worst",
    "yield_to_worst_date",
    "yield_to_best",
    "yield_to_best_date",
    "solver_iterations",
    "solver_residual",
)


def _add_common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--curve", help="discount curve CSV (columns: date and discount_factor or zero_rate)")
    p.add_argument("--as-of", help="as-of date of the curve (YYYY-MM-DD), if not in the file")
    p.add_argument(
        "--rates-percent", action="store_true", help="read coupon rates, yields and spreads as percentages"
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="isobar", description="Deterministic, error-certified bond pricing."
    )
    parser.add_argument("--version", action="version", version=f"isobar {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    pr = sub.add_parser("price", help="price one bond and optionally write an HTML receipt")
    pr.add_argument("file", help="JSON term sheet, with or without a quote")
    pr.add_argument("--settle", help="settlement date (YYYY-MM-DD)")
    pr.add_argument("--trade", help="trade date (YYYY-MM-DD), settlement follows the term-sheet lag")
    q = pr.add_mutually_exclusive_group()
    q.add_argument("--yield", dest="yield_", type=float, help="yield as a decimal, for example 0.065")
    q.add_argument("--clean", type=float, help="clean price per 100")
    q.add_argument("--dirty", type=float, help="dirty price per 100")
    q.add_argument("--spread", type=float, help="Z-spread as a decimal (needs --curve)")
    pr.add_argument("--html", help="write an HTML receipt to this path")
    pr.add_argument("--json", action="store_true", help="print the result as JSON")
    _add_common(pr)

    ba = sub.add_parser("batch", help="price a JSONL or CSV file")
    ba.add_argument("file")
    ba.add_argument("--out", required=True, help="output path, .jsonl or .csv")
    ba.add_argument("--workers", type=int, default=1)
    ba.add_argument("--chunk", type=int, default=4096)
    ba.add_argument("--date-format", help="strptime format for dates in the input, default ISO")
    _add_common(ba)

    ve = sub.add_parser("verify", help="run the self-verification checks")
    ve.add_argument("--deep", action="store_true", help="run the larger checks")
    ve.add_argument("--workers", type=int, default=1)
    ve.add_argument("--bound-comparisons", type=int, help="override the number of oracle comparisons")

    be = sub.add_parser("bench", help="measure throughput and latency")
    be.add_argument("--quick", action="store_true")
    be.add_argument("--workers", type=int, default=1)
    be.add_argument("--out", help="write the results as Markdown to this path")

    el = sub.add_parser("elasticity", help="estimate demand elasticity from price and quantity data")
    el.add_argument("file", help="CSV with price and quantity columns")
    el.add_argument("--bootstrap", type=int, default=1000)
    el.add_argument("--seed", type=int, default=0)
    el.add_argument("--confidence", type=float, default=0.95)

    sc = sub.add_parser("schema", help="print or write the JSON Schema of the input")
    sc.add_argument("--out")

    de = sub.add_parser("demo", help="run the sample workload end to end (used by `make run`)")
    de.add_argument("--workers", type=int, default=0, help="0 means automatic")
    de.add_argument("--out-dir", default="out")
    return parser


# --- helpers -------------------------------------------------------------------------------------


def _curve(args: argparse.Namespace) -> Curve | None:
    if not args.curve:
        return None
    return load_curve(args.curve, args.as_of, percent=args.rates_percent)


def _write_records(path: Path, res: Results) -> None:
    records = results_to_records(res)
    if path.suffix.lower() == ".csv":
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for rec in records:
            writer.writerow(["" if rec.get(c) is None else rec.get(c) for c in CSV_COLUMNS])
        path.write_text(buf.getvalue(), encoding="utf-8")
        return
    with path.open("wb") as fh:
        for rec in records:
            fh.write(orjson.dumps(rec))
            fh.write(b"\n")


def _ensure_parent(path: str | Path) -> Path:
    """Create the parent directory of an output path and return the path."""
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)
    return out


def _default_workers() -> int:
    return max(1, min(8, (os.cpu_count() or 2) - 1))


# --- commands ----------------------------------------------------------------------------------------


def cmd_price(args: argparse.Namespace) -> int:
    loaded = load_single(args.file, percent=args.rates_percent)
    quote_args = {
        k: v
        for k, v in (
            ("yield", args.yield_),
            ("clean_price", args.clean),
            ("dirty_price", args.dirty),
            ("spread", args.spread),
        )
        if v is not None
    }
    if isinstance(loaded, PricingRequest):
        base = loaded.quote.model_dump(by_alias=True, exclude_none=True)
        ts = loaded.termsheet
    else:
        base, ts = {}, loaded
    if quote_args:
        base = {k: v for k, v in base.items() if k not in ("yield", "clean_price", "dirty_price", "spread")}
        base.update(quote_args)
    if args.settle:
        base.pop("trade_date", None)
        base["settlement_date"] = args.settle
    if args.trade:
        base.pop("settlement_date", None)
        base["trade_date"] = args.trade
    if not base:
        raise InputError("give a quote (--yield, --clean, --dirty or --spread) and --settle")
    try:
        quote = Quote(**base)
    except ValueError as exc:
        raise InputError(str(exc)) from exc
    req = PricingRequest(termsheet=ts, quote=quote)
    receipt = build_receipt(req, _curve(args))
    if args.html:
        _ensure_parent(args.html).write_text(render_html(receipt), encoding="utf-8")
    if args.json:
        print(json.dumps({**receipt.record, "receipt_hash": receipt.hash}, indent=2))
    else:
        r = receipt.record
        print(f"clean price      {r['clean_price']:.8f}")
        print(f"accrued interest {r['accrued_interest']:.8f}")
        print(f"dirty price      {r['dirty_price']:.8f}")
        print(f"yield            {r['yield'] * 100:.8f}%")
        print(f"mod. duration    {r['modified_duration']:.6f}")
        print(f"convexity        {r['convexity']:.6f}")
        print(f"DV01 (per 100)   {r['dv01']:.8f}")
        print(f"error bound      {r['error_bound_dirty']:.3e} (dirty price)")
        print(f"receipt hash     {receipt.hash}")
        if args.html:
            print(f"receipt written  {args.html}")
    return 0


def cmd_batch(args: argparse.Namespace) -> int:
    t0 = time.perf_counter()
    res, ignored = price_file(
        args.file, _curve(args), args.workers, args.chunk, args.rates_percent, args.date_format
    )
    elapsed = time.perf_counter() - t0
    _write_records(_ensure_parent(args.out), res)
    ok = int((res.status == ROW_OK).sum())
    print(f"rows {res.n}, priced {ok}, errors {res.n - ok}")
    print(f"time {elapsed:.2f} s, {res.n / elapsed:,.0f} rows/s with {args.workers} worker(s)")
    print(f"output digest {res.digest()}")
    if ignored:
        print(f"ignored columns: {', '.join(ignored)}")
    print(f"written {args.out}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from isobar.verify import run_checks

    results = run_checks(quick=not args.deep, workers=args.workers, bound_comparisons=args.bound_comparisons)
    width = max(len(r.name) for r in results)
    for r in results:
        mark = "PASS" if r.passed else "FAIL"
        print(f"{mark}  {r.name.ljust(width)}  {r.detail}  [{r.seconds:.1f} s]")
    failed = [r for r in results if not r.passed]
    print("all checks passed" if not failed else f"{len(failed)} check(s) failed")
    return 1 if failed else 0


def cmd_bench(args: argparse.Namespace) -> int:
    from isobar.bench import run_benchmarks

    text = run_benchmarks(quick=args.quick, workers=args.workers)
    print(text)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
    return 0


def cmd_elasticity(args: argparse.Namespace) -> int:
    price, qty = load_demand_csv(args.file)
    r = estimate_demand_elasticity(price, qty, args.bootstrap, args.confidence, args.seed)
    print(f"{r.kind} ({r.method})")
    print(f"samples {r.n_samples}, bootstrap {r.n_bootstrap}, seed {r.seed}")
    print(f"demand elasticity {r.elasticity:.4f}")
    print(f"{r.confidence * 100:.0f}% interval [{r.ci_low:.4f}, {r.ci_high:.4f}]")
    return 0


def cmd_schema(args: argparse.Namespace) -> int:
    schema: dict[str, Any] = {
        "termsheet": TermSheet.model_json_schema(),
        "quote": Quote.model_json_schema(by_alias=True),
        "accepted_column_names": list(known_columns()),
    }
    text = json.dumps(schema, indent=2, sort_keys=True)
    if args.out:
        Path(args.out).write_text(text + "\n", encoding="utf-8")
        print(f"written {args.out}")
    else:
        print(text)
    return 0


def cmd_demo(args: argparse.Namespace) -> int:
    from isobar.demo import run_demo

    return run_demo(Path(args.out_dir), args.workers or _default_workers())


_COMMANDS = {
    "price": cmd_price,
    "batch": cmd_batch,
    "verify": cmd_verify,
    "bench": cmd_bench,
    "elasticity": cmd_elasticity,
    "schema": cmd_schema,
    "demo": cmd_demo,
}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return _COMMANDS[args.command](args)
    except InputError as err:
        print(f"input error: {err}", file=sys.stderr)
        return 2
    except IsobarError as err:
        print(f"error: {err}", file=sys.stderr)
        return 1
    except FileNotFoundError as err:
        print(f"file not found: {err.filename}", file=sys.stderr)
        return 2


__all__ = ["RowParser", "build_parser", "main"]
