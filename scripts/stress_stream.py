"""Stress the streaming batch path: generate N bonds, price them, report time and peak memory.

Usage: python scripts/stress_stream.py [bonds] [workers] [chunk] [directory]

The input file is generated in blocks, so the generator itself uses bounded memory. The workload
reuses 2,000 distinct structures with their own coupon, settlement date and yield (see
isobar.bench.make_requests), the same mix as the benchmark.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import orjson

from isobar import __version__
from isobar.batch import stream_file
from isobar.bench import SEED, _flat, make_pool, make_requests


def peak_memory_mb() -> tuple[float | None, float | None]:
    """Peak resident memory of this process and of its largest child, in MB (Linux and macOS)."""
    try:
        import resource
    except ImportError:
        return None, None
    scale = 1024.0 if sys.platform != "darwin" else 1024.0 * 1024.0
    own = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / scale
    child = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / scale
    return own, child


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 1_000_000
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else max(1, (os.cpu_count() or 2) - 1)
    chunk = int(sys.argv[3]) if len(sys.argv) > 3 else 4096
    directory = Path(sys.argv[4]) if len(sys.argv) > 4 else Path("out")
    directory.mkdir(parents=True, exist_ok=True)
    src = directory / f"stress_{n}.jsonl"
    dst = directory / f"stress_{n}_results.jsonl"

    t0 = time.perf_counter()
    pool = make_pool(2000, SEED)
    block = 50_000
    with src.open("wb") as fh:
        for start in range(0, n, block):
            for req in make_requests(pool, min(block, n - start), SEED + 1 + start):
                fh.write(_flat(req))
                fh.write(b"\n")
    gen_seconds = time.perf_counter() - t0
    size_mb = src.stat().st_size / 1e6

    t1 = time.perf_counter()
    summary = stream_file(src, dst, workers=workers, chunk=chunk)
    seconds = time.perf_counter() - t1
    own, child = peak_memory_mb()
    report = {
        "isobar_version": __version__,
        "bonds": summary.rows,
        "priced": summary.priced,
        "errors": summary.errors,
        "workers": workers,
        "chunk": chunk,
        "input_mb": round(size_mb, 1),
        "generate_seconds": round(gen_seconds, 1),
        "price_seconds": round(seconds, 1),
        "bonds_per_second": round(summary.rows / seconds),
        "peak_memory_parent_mb": None if own is None else round(own),
        "peak_memory_largest_worker_mb": None if child is None else round(child),
        "output_digest": summary.digest,
    }
    print(orjson.dumps(report, option=orjson.OPT_INDENT_2).decode())


if __name__ == "__main__":
    main()
