"""Chunked, process-parallel batch pricing.

The input is split into chunks of fixed size. Each chunk is parsed, compiled and priced
independently, and the results are joined in input order. A bond's result depends only on its own
data, so the output is identical for any worker count and any chunk size (invariants I6 and I14).

Two entry points exist. `price_file` and `price_lines` return all results in memory. `stream_file`
reads the input lazily, writes records as chunks complete and keeps memory bounded, so it can price
files that are larger than memory.
"""

from __future__ import annotations

import csv
from collections import deque
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import Future, ProcessPoolExecutor
from dataclasses import dataclass, field
from multiprocessing import get_context
from pathlib import Path
from types import TracebackType
from typing import IO

import numpy as np
import orjson

from isobar.adapters import RowParser, make_parser, read_data_lines
from isobar.curve import Curve
from isobar.engine import ROW_OK, DigestAccumulator, Results, price_requests, results_to_records
from isobar.errors import InputError
from isobar.termsheet import PricingRequest

# Worker processes are started with spawn on every platform. Forking a multi-threaded process, as the
# dashboard server is, can deadlock, and spawn keeps Windows and Linux behaviour identical.
SPAWN = get_context("spawn")

DEFAULT_CHUNK = 4096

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
    res = price_requests(items, job.curve)
    res.rows = job.first_row + np.arange(res.n, dtype=np.int64)
    return res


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
    with ProcessPoolExecutor(max_workers=workers, mp_context=SPAWN) as pool:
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
    with ProcessPoolExecutor(max_workers=workers, mp_context=SPAWN) as pool:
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


# --- output writers ---------------------------------------------------------------------------


class RecordWriter:
    """Writes result records to a JSONL or CSV file, chosen by the file extension."""

    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._csv = path.suffix.lower() == ".csv"
        self._path = path
        self._fh: IO[bytes] | IO[str] | None = None
        self._writer: csv.writer | None = None  # type: ignore[valid-type]

    def __enter__(self) -> RecordWriter:
        if self._csv:
            text = self._path.open("w", encoding="utf-8", newline="")
            self._fh = text
            self._writer = csv.writer(text, lineterminator="\n")
            self._writer.writerow(CSV_COLUMNS)
        else:
            self._fh = self._path.open("wb")
        return self

    def write(self, res: Results) -> None:
        records = results_to_records(res)
        if self._writer is not None:
            for rec in records:
                self._writer.writerow(["" if rec.get(c) is None else rec.get(c) for c in CSV_COLUMNS])
        else:
            assert self._fh is not None
            binary: IO[bytes] = self._fh  # type: ignore[assignment]
            for rec in records:
                binary.write(orjson.dumps(rec))
                binary.write(b"\n")

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        if self._fh is not None:
            self._fh.close()


def write_results(path: str | Path, res: Results) -> None:
    """Write in-memory results to a JSONL or CSV file."""
    with RecordWriter(Path(path)) as writer:
        writer.write(res)


# --- streaming -----------------------------------------------------------------------------------


@dataclass
class BatchSummary:
    """Counts and digest of a streamed run."""

    rows: int = 0
    priced: int = 0
    digest: str = ""
    ignored_columns: list[str] = field(default_factory=list)

    @property
    def errors(self) -> int:
        return self.rows - self.priced


def _data_lines(path: Path) -> Iterator[bytes]:
    """Yield non-empty lines of a file without loading it."""
    with path.open("rb") as fh:
        for line in fh:
            stripped = line.rstrip(b"\r\n")
            if stripped.strip():
                yield stripped


def _chunked(lines: Iterator[bytes], size: int) -> Iterator[list[bytes]]:
    block: list[bytes] = []
    for line in lines:
        block.append(line)
        if len(block) == size:
            yield block
            block = []
    if block:
        yield block


def stream_file(
    path: str | Path,
    out_path: str | Path,
    curve: Curve | None = None,
    workers: int = 1,
    chunk: int = DEFAULT_CHUNK,
    percent: bool = False,
    date_format: str | None = None,
    progress: Callable[[int], None] | None = None,
) -> BatchSummary:
    """Price a file and write the records as chunks complete, with bounded memory.

    At most `3 * workers` chunks are in flight. Records are written in input order. The digest
    equals `Results.digest()` of the same run held in memory. `progress` is called with the number
    of rows finished after each chunk.
    """
    src = Path(path)
    lines = _data_lines(src)
    first = next(lines, None)
    if first is None:
        raise InputError("input file is empty")
    parser, ignored, has_header = make_parser(src, first, percent, date_format)
    body: Iterator[bytes] = lines
    if not has_header:
        body = _prepend(first, lines)
    first_row = 2 if has_header else 1

    summary = BatchSummary(ignored_columns=ignored)
    acc = DigestAccumulator()

    def jobs() -> Iterator[ChunkJob]:
        row = first_row
        for block in _chunked(body, chunk):
            yield ChunkJob(parser, block, row, curve)
            row += len(block)

    with RecordWriter(Path(out_path)) as writer:

        def handle(res: Results) -> None:
            acc.update(res)
            writer.write(res)
            summary.rows += res.n
            summary.priced += int((res.status == ROW_OK).sum())
            if progress is not None:
                progress(summary.rows)

        if workers <= 1:
            for job in jobs():
                handle(run_chunk(job))
        else:
            window = 3 * workers
            pending: deque[Future[Results]] = deque()
            with ProcessPoolExecutor(max_workers=workers, mp_context=SPAWN) as pool:
                for job in jobs():
                    pending.append(pool.submit(run_chunk, job))
                    if len(pending) >= window:
                        handle(pending.popleft().result())
                while pending:
                    handle(pending.popleft().result())
    summary.digest = acc.hexdigest()
    return summary


def _prepend(first: bytes, rest: Iterator[bytes]) -> Iterator[bytes]:
    yield first
    yield from rest
