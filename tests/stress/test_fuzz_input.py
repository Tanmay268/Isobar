"""Fuzz the input layer: every malformed document must give a typed error, never a crash."""

from __future__ import annotations

import copy
import json
import math
import random
from typing import Any

import orjson
import pytest

from isobar.adapters import RowParser
from isobar.errors import InputError
from isobar.termsheet import PricingRequest

VALID: dict[str, Any] = {
    "id": "F1",
    "coupon_type": "step_up",
    "coupon_rate": 0.05,
    "coupon_steps": [{"from_date": "2028-01-15", "rate": 0.06}],
    "frequency": 2,
    "day_count": "ACT/ACT ISDA",
    "bdc": "following",
    "calendar": "weekends",
    "issue_date": "2024-01-15",
    "maturity_date": "2034-01-15",
    "amortization": [{"date": "2030-01-15", "fraction": 0.2}],
    "calls": [{"date": "2029-01-15", "price": 101}],
    "settlement_date": "2025-03-10",
    "yield": 0.06,
}

JUNK: list[Any] = [
    None,
    "",
    " ",
    "abc",
    "2025-13-45",
    "NaN",
    "inf",
    -1,
    0,
    1e308,
    -1e308,
    10**30,
    [],
    {},
    [1, 2],
    {"a": 1},
    True,
    False,
    "\u0000",
    "💥",
    1.5,
    "1e999",
    float("inf"),
]


def _mutate(rng: random.Random) -> dict[str, Any]:
    doc = copy.deepcopy(VALID)
    for _ in range(rng.randint(1, 4)):
        keys = list(doc)
        key = rng.choice(keys)
        action = rng.random()
        if action < 0.25:
            del doc[key]
        elif action < 0.8:
            doc[key] = rng.choice(JUNK)
        elif action < 0.9:
            doc[rng.choice(["zzz", "Yield", "FREQ", "x y"])] = rng.choice(JUNK)
        else:
            doc[key] = [rng.choice(JUNK) for _ in range(rng.randint(0, 3))]
    return doc


def _check(parser: RowParser, payload: bytes, row: int) -> int:
    try:
        req = parser.parse(payload, row)
    except InputError:
        return 0
    assert isinstance(req, PricingRequest)
    for value in (req.termsheet.coupon_rate, req.termsheet.face, req.termsheet.redemption):
        assert math.isfinite(value)
    return 1


@pytest.mark.slow
def test_fuzz_100k_documents_never_crash() -> None:
    rng = random.Random(20261205)
    parser = RowParser("jsonl")
    accepted = 0
    for i in range(100_000):
        doc = _mutate(rng)
        accepted += _check(parser, json.dumps(doc, default=str).encode(), i)
    # Sanity: the fuzzer must exercise both outcomes.
    assert 0 < accepted < 100_000


def test_fuzz_raw_garbage_lines() -> None:
    rng = random.Random(1)
    parser = RowParser("jsonl")
    for _ in range(5000):
        n = rng.randint(0, 60)
        payload = bytes(rng.randrange(256) for _ in range(n))
        _check(parser, payload, 1)


def test_valid_document_is_accepted() -> None:
    assert _check(RowParser("jsonl"), orjson.dumps(VALID), 1) == 1
