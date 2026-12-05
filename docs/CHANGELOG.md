# Changelog

Dates use YYYY-MM-DD. Newest entries first.

## Unreleased

### 2026-12-06

- Added the dashboard: `isobar serve`, `isobar.web` (server, API, jobs, static front end), `isobar.explain`, `make ui`, tests and `scripts/ui_check.py`.
- Added `batch.stream_file` progress reporting, `curve.parse_curve_text`, `elasticity.estimate_with_samples` and histogram data in the verification check.
- Model-level validation errors now name their field.
- Worker pools use the spawn start method on every platform (B-11).
- Updated the cross-platform digest in the testing strategy after the digest definition changed (D-11).

### 2026-12-05

- Added `dates.py`, `daycount.py` (seven day-count conventions), `calendars.py`, `errors.py`, `termsheet.py` and `adapters.py`.
- Added calendar data files `weekends.json`, `none.json` and `sample_holidays.json`.
- Added unit tests for dates, day counts, calendars, term sheets and adapters, and a 100,000-document fuzz test.
- Fixed B-01 and B-02 (see `BUGS_AND_ISSUES.md`).
- Added `compile.py` (two-level schedule compiler), `detmath.py`, `jets.py`, `certify.py`, `curve.py`, `kernel.py`.
- Added the schedule conformance matrix generator and QuantLib parity tests for prices and instruments.
- Fixed B-03 (forward schedule overshoot).
- Added `solve.py`, `engine.py`, `batch.py`, `oracle.py`, `synth.py`, `verify.py`, `elasticity.py`, `receipt.py`, `bench.py`, `demo.py` and `cli.py`.
- Added the Dockerfile, `requirements.lock`, `requirements-dev.lock` and the Makefile.
- Fixed B-04 to B-08 (error bound and harness defects found by the invariant tests and the oracle).
- Added streaming batch pricing with an incremental digest, property-based tests, CLI tests, the skeleton cache limit and the stress script.
- Recorded measured results: `bench/results.md`, `bench/bound_validation.json`, `bench/stress_1m.json`.
- Fixed B-09 and B-10.
- Set the error bound constants to K_TERM 8, K_ARG 16 and EXPONENT_OFFSET_ERROR 4 after measuring the error ratio on 600,000 comparisons.
- Added repository scaffold, `pyproject.toml`, lint and type-check configuration.
- Added base documents: project overview, requirements, tech stack, decisions, implementation plan, task tracker.
