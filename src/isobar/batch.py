"""Chunked, process-parallel batch pricing.

The input is split into chunks of fixed size. Each chunk is parsed, compiled and priced
independently, and the results are joined in input order. A bond's result depends only on its own
data, so the output is identical for any worker count and any chunk size (invariants I6 and I14).
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from isobar.adapters import RowParser, make_parser, read_data_lines
from isobar.curve import Curve
from isobar.engine import Results, price_requests
from isobar.errors import InputError
from isobar.termsheet import PricingRequest

DEFAULT_CHUNK = 4096


@dataclass(frozen=True)
class ChunkJob:
    """One unit of work: raw input lines with their row numbers."""

    parser: RowParser
    lines: Sequence[bytes]
    first_row: int
    curve: Curve | None


def run_chunk(job: ChunkJob) -> Results:
    """Parse and price one chunk. Bad rows become error rows in the results."""
    items: list[PricingRequest | InputError] = []
    for i, line in enumerate(job.lines):
        try:
            items.append(job.parser.parse(line, job.first_row + i))
        except InputError as err:
            items.append(err)
    return price_requests(items, job.curve)


def _jobs(
    parser: RowParser,
    lines: Sequence[bytes],
    first_row: int,
    curve: Curve | None,
    chunk: int,
) -> Iterator[ChunkJob]:
    for start in range(0, len(lines), chunk):
        yield ChunkJob(parser, lines[start : start + chunk], first_row + start, curve)


def price_lines(
    parser: RowParser,
    lines: Sequence[bytes],
    first_row: int = 1,
    curve: Curve | None = None,
    workers: int = 1,
    chunk: int = DEFAULT_CHUNK,
) -> Results:
    """Price raw input lines. `workers` > 1 uses a process pool. The output is identical."""
    jobs = list(_jobs(parser, lines, first_row, curve, chunk))
    if not jobs:
        return Results.empty(0)
    if workers <= 1 or len(jobs) == 1:
        return Results.concat([run_chunk(j) for j in jobs])
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return Results.concat(list(pool.map(run_chunk, jobs)))


def price_requests_parallel(
    requests: Sequence[PricingRequest],
    curve: Curve | None = None,
    workers: int = 1,
    chunk: int = DEFAULT_CHUNK,
) -> Results:
    """Price already-parsed requests in chunks (used by tests and benchmarks)."""
    parts = [requests[i : i + chunk] for i in range(0, len(requests), chunk)]
    if not parts:
        return Results.empty(0)
    if workers <= 1 or len(parts) == 1:
        return Results.concat([price_requests(p, curve) for p in parts])
    with ProcessPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(price_requests, p, curve) for p in parts]
        return Results.concat([f.result() for f in futures])


def price_file(
    path: str | Path,
    curve: Curve | None = None,
    workers: int = 1,
    chunk: int = DEFAULT_CHUNK,
    percent: bool = False,
    date_format: str | None = None,
) -> tuple[Results, list[str]]:
    """Price a JSONL or CSV file. Returns the results and the names of ignored CSV columns."""
    lines = read_data_lines(path)
    if not lines:
        raise InputError("input file is empty")
    parser, ignored, has_header = make_parser(path, lines[0], percent, date_format)
    body = lines[1:] if has_header else lines
    first_row = 2 if has_header else 1
    return price_lines(parser, body, first_row, curve, workers, chunk), ignored
