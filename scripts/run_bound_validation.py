"""Run the large error-bound validation and write bench/bound_validation.json.

Usage: python scripts/run_bound_validation.py [comparisons] [workers] [seed]
"""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from pathlib import Path

import numpy as np

from isobar import __version__
from isobar.certify import EXPONENT_OFFSET_ERROR, K_ARG, K_TERM
from isobar.verify import validate_bound


def main() -> None:
    comparisons = int(sys.argv[1]) if len(sys.argv) > 1 else 2_000_000
    workers = int(sys.argv[2]) if len(sys.argv) > 2 else max(1, (os.cpu_count() or 2) - 2)
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 2026
    t0 = time.perf_counter()
    rep = validate_bound(comparisons, seed=seed, workers=workers)
    out = {
        "engine_version": __version__,
        "requested_comparisons": comparisons,
        "compared": rep.compared,
        "violations": rep.violations,
        "max_error_over_bound": rep.max_ratio,
        "p99_error_over_bound": rep.p99_ratio,
        "median_error_over_bound": rep.median_ratio,
        "constants": {"K_TERM": K_TERM, "K_ARG": K_ARG, "EXPONENT_OFFSET_ERROR": EXPONENT_OFFSET_ERROR},
        "yield_bands": [[-0.3, 0.0], [0.0, 0.2], [0.2, 3.0]],
        "seed": seed,
        "workers": workers,
        "seconds": round(time.perf_counter() - t0, 1),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "platform": platform.platform(),
    }
    Path("bench").mkdir(exist_ok=True)
    Path("bench/bound_validation.json").write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
