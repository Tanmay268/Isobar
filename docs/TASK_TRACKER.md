# Task tracker

Last updated: 2026-12-05.

## Done

- Phase 0: repository scaffold, virtual environment, base documents.
- Phase 1: integer date arithmetic and day counts. One million random date pairs per convention (six conventions) match QuantLib.
- Phase 2: calendars, business-day conventions and business-day advance. Match QuantLib on a custom holiday set.
- Phase 3: term sheet models, validation and input adapters. 100,000 fuzzed documents produce no unhandled exception.
- Phase 4: schedule compiler. 11,887 schedule comparisons with QuantLib, no failures.
- Phase 5: deterministic `exp` and `log1p`, certification, jets, curve, pricing kernel. Prices, accrued interest and clean prices match QuantLib to 1e-9 for fixed, zero-coupon, step-up and amortizing bonds, ex-coupon periods, stubs and all seven day counts, with the known difference R-02.
- Phase 6: yield and Z-spread solver. Round trip, residual and iteration-count tests pass.
- Phase 7: callable and puttable bonds with yield-to-worst and yield-to-best.
- Phase 8 (code): arbitrary-precision oracle, seeded bond generator, error-bound validation harness. 600,000 comparisons without a violation. The two-million run is in progress.
- Phase 9: chunked process-parallel batch pricing. Identical digests for 1, 2 and 4 workers and for any chunk size.
- Phase 10: demand-elasticity estimator with bootstrap interval.
- Phase 11: command-line interface and HTML receipt.
- Phase 13 (partial): `ruff` and `mypy --strict` are clean.
- Phase 14 (partial): Dockerfile (runtime and test targets, base image pinned by digest, hash-locked dependencies) and Makefile. The runtime image builds.

## In progress

- Phase 8: two-million comparison validation run.
- Phase 12: benchmarks.

## Pending

- Container run of the sample workload and of the test suite, timed on a quiet machine.
- GitHub Actions workflow.
- Remaining documents: architecture, system design, API, schema, testing strategy, guidelines.
- README and SUBMISSION.

## Blocked

- None.

## Open questions

- Format of the evaluator's input files is unknown. The adapters accept flexible column names to reduce the risk.
- The meaning of "price elasticity of demand" is not defined by the challenge. See `PROJECT_OVERVIEW.md`.
