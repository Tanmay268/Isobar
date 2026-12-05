# Tech stack

Versions below are the ones pinned in `requirements.lock`. The lock file is the source of truth.

## Runtime dependencies

| Component | Choice | Purpose | Alternatives considered |
|---|---|---|---|
| Language | Python 3.12 | Implementation language | Rust and C++ (faster, but Python was selected for the project) |
| Numerics | NumPy | Vectorized pricing across many bonds | Numba (JIT adds toolchain risk), pure Python (too slow) |
| Validation | pydantic v2 | Typed term-sheet models and JSON Schema generation | Hand-written validators, jsonschema |
| JSON | orjson | Fast parsing and canonical serialization for hashing | stdlib json |
| Reference math | mpmath | Arbitrary-precision oracle used by `isobar verify` | decimal (no transcendental functions) |
| CLI | argparse | Command-line interface | click, typer (extra dependencies) |
| Hashing | hashlib (SHA-256) | Receipt hashes | None |
| Parallelism | concurrent.futures.ProcessPoolExecutor | Batch pricing across processes, with a bounded window of chunks in flight | Threads (GIL), Dask or Ray (unneeded) |

## Development dependencies

| Component | Purpose |
|---|---|
| pytest, pytest-cov | Test runner and coverage |
| hypothesis | Property-based tests |
| QuantLib (Python bindings) | Independent reference for day counts, schedules and bond prices. Used in tests only. The engine does not import it. |
| ruff | Linting and import ordering |
| mypy | Static type checking in strict mode |

## Platform

| Item | Choice |
|---|---|
| Container | Docker, multi-stage build, base image pinned by digest |
| Dependency lock | `requirements.lock` generated with `uv pip compile --generate-hashes` |
| Task runner | Makefile |
| CI | GitHub Actions |

## Numerical approach

The pricing path uses only IEEE-754 addition, subtraction, multiplication, division, `floor`, `rint`, `frexp` and `ldexp`. These operations are correctly rounded on every supported platform. The engine implements its own `exp` and `log1p` in `src/isobar/detmath.py` from these operations. The reason is recorded in `DECISIONS.md` (D-03).
