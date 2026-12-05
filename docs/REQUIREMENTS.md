# Requirements

Status values: Planned, In progress, Done, Deferred. The status column is updated when the matching code and tests are merged.

## Functional requirements

| ID | Requirement | Status |
|---|---|---|
| FR-01 | The engine accepts a term sheet as JSON and validates it. Invalid input returns a typed error that names the field. | Done |
| FR-02 | The engine supports these day counts: 30/360 US, 30/360 Bond Basis, 30E/360, ACT/360, ACT/365F, ACT/ACT ISDA, ACT/ACT ICMA. | Done |
| FR-03 | The engine supports business-day conventions Following, Modified Following, Preceding, Modified Preceding and Unadjusted, with holiday calendars loaded from JSON files. | Done |
| FR-04 | The engine generates cash-flow schedules for fixed-rate, zero-coupon, step-up and amortizing bonds, with short or long first and last stubs and an end-of-month rule. | Done |
| FR-05 | The engine computes clean price, accrued interest and dirty price from a yield, with ex-coupon handling. | Done |
| FR-06 | The engine computes prices from a discount curve, with an optional parallel spread. | Done |
| FR-07 | The engine solves yield from a clean or dirty price and solves Z-spread from a price and a curve. | Done |
| FR-08 | The engine reports modified duration, convexity, DV01 and price-yield elasticity computed by forward-mode differentiation. | Done |
| FR-09 | The engine supports call and put schedules and reports yield-to-worst for callable bonds and yield-to-best for puttable bonds. | Done |
| FR-10 | The engine estimates demand elasticity from price and quantity samples and reports a bootstrap confidence interval. | Done |
| FR-11 | Every price carries an error bound and a SHA-256 receipt hash. | Done |
| FR-12 | The engine prices batches in parallel. Output is identical for any worker count. | Done |
| FR-13 | The CLI provides `price`, `batch`, `verify`, `bench`, `elasticity` and `schema` commands. | Done |
| FR-14 | The CLI writes a single static HTML receipt for one bond. | Done |
| FR-16 | A local dashboard exposes every feature: pricing with schedule, cash flows, sensitivities, option yields, curve and certificate; batch pricing with distributions, rejected rows, results table and downloads; verification; benchmarks; elasticity; day-count and calendar tools; the project documents. | Done |
| FR-17 | The dashboard calls the same engine as the command line through a JSON API. It contains no pricing logic. | Done |
| FR-15 | Input adapters read JSONL and CSV files with flexible column names and report the row and field of any error. | Done |

## Non-functional requirements

| ID | Requirement | Status |
|---|---|---|
| NFR-01 | The same input produces the same output bytes on any worker count and on both Windows and Linux. | Done |
| NFR-02 | The reported error bound is never smaller than the measured error against the arbitrary-precision oracle. | Done |
| NFR-03 | Prices match QuantLib to within 1e-9 per 100 face on all supported conventions that QuantLib also supports, with the documented exception R-02. | Done |
| NFR-04 | `make run` or `docker run` builds and runs the sample workload in under 3 minutes. | Done |
| NFR-05 | All dependencies are pinned with hashes. | Done |
| NFR-06 | Source code passes `ruff` and `mypy --strict`. | Done |
| NFR-07 | Malformed input never raises an unhandled exception and never produces NaN or infinity in output. | Done |
| NFR-09 | The dashboard loads no external script, style, font or image, so it works offline. | Done |
| NFR-10 | The dashboard is usable from 360 px to wide desktop screens, has visible keyboard focus and respects reduced motion and the system colour scheme. | Done |
| NFR-08 | The engine does not call platform `exp`, `log` or `pow` in the pricing path. | Done |

## Invariants

The invariants are tested by `tests/invariants/`. See `TESTING_STRATEGY.md` for the test for each one.

| ID | Invariant |
|---|---|
| I1 | The price computed at the solved yield equals the target price within tolerance. |
| I2 | Clean price plus accrued interest equals dirty price. |
| I3 | Principal flows sum to the face value. |
| I4 | A bond with coupon equal to yield, priced on a coupon date, has a clean price of 100. |
| I5 | Price decreases as yield increases. |
| I6 | Output bytes are identical for 1, 2, 4 and 8 workers. |
| I7 | Automatic-differentiation sensitivities equal the closed-form derivatives. |
| I8 | The measured error against the oracle never exceeds the reported bound. |
| I9 | Malformed input produces a typed error, never NaN. |
| I10 | The solver residual is below tolerance or a failure status is returned. |
| I11 | The value of a portfolio equals the sum of its parts. |
| I12 | Accrued interest is zero on a coupon date and increases within a period. |
| I13 | Schedule dates strictly increase and match QuantLib on supported conventions. |
| I14 | A bond's output does not depend on which other bonds are in the same batch. |
| I15 | Yield-to-worst is not greater than the yield to maturity or any call-date yield. |

## Future enhancements

These items are not planned for the current release: floating-rate bonds, inflation-linked coupons, a service interface, and reading Parquet input.
