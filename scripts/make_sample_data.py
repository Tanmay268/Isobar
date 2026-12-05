"""Write the sample data files in data/. Deterministic: the same seed gives the same files."""

from __future__ import annotations

from pathlib import Path

import orjson

from isobar.elasticity import synthetic_demand
from isobar.synth import random_requests

DATA = Path(__file__).resolve().parents[1] / "data"


def main() -> None:
    reqs = random_requests(400, seed=20261205)
    lines = []
    for r in reqs:
        doc = {
            **r.termsheet.model_dump(mode="json", exclude_defaults=True),
            **r.quote.model_dump(mode="json", by_alias=True, exclude_none=True),
        }
        doc["day_count"] = r.termsheet.day_count.value
        doc["id"] = f"S{len(lines) + 1:04d}"
        lines.append(orjson.dumps(doc, option=orjson.OPT_SORT_KEYS).decode())
    (DATA / "sample_termsheets.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    price, qty = synthetic_demand(240, elasticity=-1.4, seed=7)
    rows = ["price,quantity"] + [f"{p:.4f},{q:.2f}" for p, q in zip(price, qty, strict=True)]
    (DATA / "sample_demand.csv").write_text("\n".join(rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
