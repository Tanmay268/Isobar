# Changelog

Dates use YYYY-MM-DD. Newest entries first.

## Unreleased

### 2026-12-05

- Added `dates.py`, `daycount.py` (seven day-count conventions), `calendars.py`, `errors.py`, `termsheet.py` and `adapters.py`.
- Added calendar data files `weekends.json`, `none.json` and `sample_holidays.json`.
- Added unit tests for dates, day counts, calendars, term sheets and adapters, and a 100,000-document fuzz test.
- Fixed B-01 and B-02 (see `BUGS_AND_ISSUES.md`).
- Added `compile.py` (two-level schedule compiler), `detmath.py`, `jets.py`, `certify.py`, `curve.py`, `kernel.py`.
- Added the schedule conformance matrix generator and QuantLib parity tests for prices and instruments.
- Fixed B-03 (forward schedule overshoot).
- Added repository scaffold, `pyproject.toml`, lint and type-check configuration.
- Added base documents: project overview, requirements, tech stack, decisions, implementation plan, task tracker.
