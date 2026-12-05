# Task tracker

Last updated: 2026-12-05.

## Done

- Phase 0: repository scaffold, virtual environment, base documents.
- Phase 1: integer date arithmetic and day counts. One million random date pairs per convention (six conventions) match QuantLib.
- Phase 2: calendars, business-day conventions and business-day advance. Match QuantLib on a custom holiday set.
- Phase 3: term sheet models, validation and input adapters. 100,000 fuzzed documents produce no unhandled exception.

## In progress

- Phase 4: schedule compiler.

## Pending

- Phase 5: deterministic math, certification, pricing kernel.
- Phase 6: solver and derivatives.
- Phase 7: callable and puttable bonds.
- Phase 8: oracle and error-bound validation.
- Phase 9: batch pricing and receipts.
- Phase 10: demand-elasticity estimator.
- Phase 11: CLI and HTML receipt.
- Phase 12: benchmarks.
- Phase 13: hardening.
- Phase 14: Docker, CI, final documentation.

## Blocked

- Docker image build and run. Docker Desktop was not running at the start of the session. A start was requested and the daemon status is rechecked in Phase 14.

## Open questions

- Format of the evaluator's input files is unknown. The adapters accept flexible column names to reduce the risk.
- The meaning of "price elasticity of demand" is not defined by the challenge. See `PROJECT_OVERVIEW.md`.
