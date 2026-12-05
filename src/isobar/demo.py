"""The sample workload behind `make run`: verification, a receipt, a batch run and a benchmark."""

from __future__ import annotations

import time
from pathlib import Path

from isobar.adapters import load_single
from isobar.batch import price_file, write_results
from isobar.bench import run_benchmarks
from isobar.curve import load_curve
from isobar.elasticity import estimate_demand_elasticity, load_demand_csv
from isobar.engine import ROW_OK
from isobar.receipt import build_receipt, render_html
from isobar.termsheet import PricingRequest
from isobar.verify import run_checks

DATA = Path(__file__).resolve().parents[2] / "data"


def run_demo(out_dir: Path, workers: int) -> int:
    """Run the sample workload. Returns a process exit code."""
    t0 = time.perf_counter()
    out_dir.mkdir(parents=True, exist_ok=True)
    print("== 1. Verification ==")
    checks = run_checks(quick=True, workers=1)
    for c in checks:
        print(f"{'PASS' if c.passed else 'FAIL'}  {c.name}: {c.detail}")
    ok = all(c.passed for c in checks)

    print("\n== 2. One bond, price receipt ==")
    loaded = load_single(DATA / "sample_bond.json")
    assert isinstance(loaded, PricingRequest)
    receipt = build_receipt(loaded, load_curve(DATA / "sample_curve.csv"))
    rec = receipt.record
    (out_dir / "receipt.html").write_text(render_html(receipt), encoding="utf-8")
    print(
        f"{loaded.termsheet.id}: clean {rec['clean_price']:.6f}, yield {rec['yield'] * 100:.6f}%, "
        f"yield to worst {rec['yield_to_worst'] * 100:.6f}% on {rec['yield_to_worst_date']}, "
        f"Z-spread {rec['z_spread'] * 1e4:.2f} bp"
    )
    print(f"error bound {rec['error_bound_dirty']:.2e}, receipt hash {receipt.hash[:16]}")
    print(f"written {out_dir / 'receipt.html'}")

    print("\n== 3. Batch of sample term sheets ==")
    digests = {}
    for w in sorted({1, workers}):
        t1 = time.perf_counter()
        res, _ = price_file(DATA / "sample_termsheets.jsonl", workers=w, chunk=100)
        dt = time.perf_counter() - t1
        digests[w] = res.digest()
        priced = int((res.status == ROW_OK).sum())
        print(
            f"workers {w}: {res.n} rows, {priced} priced, {res.n - priced} rejected, "
            f"{res.n / dt:,.0f} rows/s, digest {digests[w][:16]}"
        )
    same = len(set(digests.values())) == 1
    print(f"identical output for all worker counts: {same}")
    ok = ok and same
    write_results(out_dir / "sample_results.jsonl", res)
    print(f"written {out_dir / 'sample_results.jsonl'}")

    print("\n== 4. Demand elasticity (statistical estimate) ==")
    price, qty = load_demand_csv(DATA / "sample_demand.csv")
    el = estimate_demand_elasticity(price, qty, n_bootstrap=500, seed=1)
    print(
        f"elasticity {el.elasticity:.3f}, 95% interval [{el.ci_low:.3f}, {el.ci_high:.3f}] "
        f"from {el.n_samples} samples"
    )

    print("\n== 5. Benchmark (quick) ==")
    text = run_benchmarks(quick=True, workers=workers)
    (out_dir / "bench_quick.md").write_text(text + "\n", encoding="utf-8")
    for line in text.splitlines():
        if line.startswith("| Reprice") or line.startswith("| 1 |") or line.startswith("| p50"):
            print(line)
    print(f"written {out_dir / 'bench_quick.md'}")

    print("\nTo explore every feature in a browser, run: make ui   (then open http://localhost:8765)")
    print(
        f"\nTotal time {time.perf_counter() - t0:.1f} s. {'All checks passed.' if ok else 'A check FAILED.'}"
    )
    return 0 if ok else 1


__all__ = ["run_demo"]
