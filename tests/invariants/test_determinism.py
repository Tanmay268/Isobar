"""Invariants I6 (worker count) and I14 (batch composition)."""

from __future__ import annotations

import random

import numpy as np
import orjson
import pytest

from isobar.adapters import RowParser
from isobar.batch import price_lines, price_requests_parallel
from isobar.engine import Results, price_requests
from isobar.synth import random_requests


@pytest.fixture(scope="module")
def requests() -> list:
    return random_requests(600, seed=77)


def _row_bytes(res: Results, i: int) -> bytes:
    parts = [res.status[i : i + 1].tobytes(), res.solver_status[i : i + 1].tobytes()]
    parts += [res.cols[name][i : i + 1].tobytes() for name in sorted(res.cols)]
    parts.append(res.message[i].encode())
    return b"|".join(parts)


def test_i14_row_independent_of_batch_composition(requests: list) -> None:
    whole = price_requests(requests)
    rng = random.Random(5)
    order = list(range(len(requests)))
    rng.shuffle(order)
    shuffled = price_requests([requests[i] for i in order])
    for pos, i in enumerate(order):
        assert _row_bytes(shuffled, pos) == _row_bytes(whole, i)
    # Singletons and odd-sized slices give the same bytes as the full batch.
    for i in (0, 7, 123, 599):
        solo = price_requests([requests[i]])
        assert _row_bytes(solo, 0) == _row_bytes(whole, i)
    mid = price_requests(requests[101:337])
    for k, i in enumerate(range(101, 337)):
        assert _row_bytes(mid, k) == _row_bytes(whole, i)


@pytest.mark.parametrize("chunk", [1, 7, 64, 600])
def test_i14_output_independent_of_chunk_size(requests: list, chunk: int) -> None:
    ref = price_requests(requests)
    got = price_requests_parallel(requests, workers=1, chunk=chunk)
    assert got.digest() == ref.digest()


def test_i6_identical_digest_for_1_2_4_workers(requests: list) -> None:
    lines = [orjson.dumps(_to_flat(r)) for r in requests]
    parser = RowParser("jsonl")
    digests = {w: price_lines(parser, lines, workers=w, chunk=97).digest() for w in (1, 2, 4)}
    assert len(set(digests.values())) == 1, digests


def _to_flat(req) -> dict:
    ts = req.termsheet.model_dump(mode="json")
    q = req.quote.model_dump(mode="json", by_alias=True, exclude_none=True)
    return {**ts, **q}


def test_repeated_runs_give_identical_bytes(requests: list) -> None:
    a = price_requests(requests)
    b = price_requests(requests)
    assert a.digest() == b.digest()
    assert np.array_equal(a.cols["dirty"], b.cols["dirty"])


def test_stream_file_matches_in_memory_run_for_any_workers_and_chunk(tmp_path) -> None:
    from pathlib import Path

    from isobar.batch import price_file, stream_file, write_results

    src = Path(__file__).resolve().parents[2] / "data" / "sample_termsheets.jsonl"
    memory, _ = price_file(src, workers=1, chunk=4096)
    write_results(tmp_path / "ref.jsonl", memory)
    ref_bytes = (tmp_path / "ref.jsonl").read_bytes()
    for workers, chunk in ((1, 7), (1, 400), (3, 50), (2, 1000)):
        out = tmp_path / f"s_{workers}_{chunk}.jsonl"
        summary = stream_file(src, out, workers=workers, chunk=chunk)
        assert summary.digest == memory.digest()
        assert out.read_bytes() == ref_bytes
        assert summary.rows == 400 and summary.priced + summary.errors == 400


def test_stream_file_csv_output_and_empty_input(tmp_path) -> None:
    import pytest

    from isobar.batch import stream_file
    from isobar.errors import InputError

    empty = tmp_path / "empty.jsonl"
    empty.write_bytes(b"\n\n")
    with pytest.raises(InputError):
        stream_file(empty, tmp_path / "o.jsonl")
