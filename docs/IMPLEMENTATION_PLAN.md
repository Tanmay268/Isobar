# Implementation plan

Phases are ordered by dependency. A phase is complete when its exit check passes. Progress is tracked in `TASK_TRACKER.md`.

| Phase | Work | Exit check |
|---|---|---|
| 0 | Repository scaffold, dependency pinning, base documents | Test runner executes in the virtual environment |
| 1 | Integer date arithmetic and day-count functions | No mismatch against QuantLib on 1,000,000 random date pairs |
| 2 | Calendars, business-day conventions, settlement lag | Matches QuantLib `Calendar.adjust` on a custom holiday set |
| 3 | Term-sheet models, validation, input adapters | 100,000 fuzzed documents produce no unhandled exception |
| 4 | Schedule compiler with stubs, ex-coupon, step-up, amortization, options | Schedule dates match QuantLib across the conformance matrix |
| 5 | Deterministic math, certification, pricing kernel | Price matches QuantLib within 1e-9 |
| 6 | Yield and spread solver, forward-mode derivatives | Round trip and derivative tests pass |
| 7 | Callable and puttable yield functions | Invariant I15 passes |
| 8 | Oracle and error-bound validation | Zero bound violations across at least 2,000,000 samples |
| 9 | Chunked batch pricing and receipt hashing | Identical hash for 1, 2, 4 and 8 workers |
| 10 | Demand-elasticity estimator | Bootstrap interval coverage close to 95% on synthetic data |
| 11 | CLI and HTML receipt | `isobar verify` passes from a clean checkout |
| 12 | Benchmarks | `bench/results.md` contains measured results and the environment |
| 13 | Hardening: fuzz, stress, lint, type check | `ruff` and `mypy --strict` are clean |
| 14 | Docker, Makefile, CI, README, SUBMISSION | Clean clone runs `make run` in under 3 minutes |

## Git workflow

Each phase ends with one commit to `main` and a push to the remote. Documentation updates (`TASK_TRACKER.md`, `CHANGELOG.md`) are included in the same commit as the code they describe.
