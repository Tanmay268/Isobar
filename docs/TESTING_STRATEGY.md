# Testing strategy

The tests check Isobar against sources that are independent of its own code: QuantLib for conventions, an arbitrary-precision oracle for numerical error, closed forms for derivatives and byte comparisons for determinism. A tolerance is never raised to make a test pass.

## Layers

| Layer | Location | What it checks |
|---|---|---|
| Unit | `tests/unit` | Dates, day counts, calendars, `detmath`, term sheets, adapters, compiler, elasticity, CLI. |
| Property | `tests/unit/test_properties.py` | Hypothesis tests: date round trips, month addition, additivity of ACT/ACT ISDA, antisymmetry of day counts, business-day adjustment, solver recovery of any yield. |
| Invariant | `tests/invariants` | Properties I1 to I15 on random bonds. |
| Oracle | `tests/oracle` | Prices, accrued interest and curve pricing against QuantLib. Numerical error against the mpmath oracle. |
| Conformance | `tests/conformance` | Schedules against QuantLib across a convention matrix. Writes `matrix.md`. |
| Stress | `tests/stress` | 100,000 fuzzed input documents. |
| Dashboard API | `tests/unit/test_web_api.py` | Every endpoint against a real server: all example bonds price, validation errors name the field, batch results and downloads, determinism job, verification job, security headers, Host check, offline guarantee, every page module is served. |
| Self-check | `isobar verify` | Determinism, batch independence, identities and the error bound, inside the runtime image. |

Tests marked `slow` (one million date pairs per day count, two million oracle comparisons) are excluded by `-m "not slow"`.

## Invariants

| ID | Test |
|---|---|
| I1 | `tests/invariants/test_solver_and_derivatives.py::test_round_trip_and_residual_i1_i10` |
| I2 | `tests/invariants/test_engine.py::test_clean_dirty_yield_quotes_agree_i2` |
| I3 | `tests/invariants/test_schedule_and_accrual.py::test_i3_principal_flows_sum_to_face` |
| I4 | `tests/invariants/test_engine.py::test_par_bond_on_coupon_date_i4` |
| I5 | `tests/invariants/test_solver_and_derivatives.py::test_price_decreases_with_yield_i5` |
| I6 | `tests/invariants/test_determinism.py::test_i6_identical_digest_for_1_2_4_workers` |
| I7 | `tests/invariants/test_solver_and_derivatives.py::test_jet_derivatives_match_closed_form_i7` and `test_derivatives_match_high_precision_difference_i7` |
| I8 | `tests/oracle/test_error_bound.py` |
| I9 | `tests/stress/test_fuzz_input.py` |
| I10 | `tests/invariants/test_solver_and_derivatives.py::test_round_trip_and_residual_i1_i10` and the unreachable-target tests |
| I11 | `tests/invariants/test_engine.py::test_portfolio_additivity_i11` |
| I12 | `tests/invariants/test_schedule_and_accrual.py::test_i12_accrued_zero_on_coupon_date_and_nondecreasing_inside_a_period` |
| I13 | `tests/invariants/test_schedule_and_accrual.py::test_i13_dates_strictly_increase_and_cover_issue_to_maturity` and `tests/conformance` |
| I14 | `tests/invariants/test_determinism.py::test_i14_row_independent_of_batch_composition` and `test_i14_output_independent_of_chunk_size` |
| I15 | `tests/invariants/test_engine.py::test_callable_yield_to_worst_i15` and related option tests |

## Reference sources

**QuantLib** (test dependency only, `tests/oracle/ql_ref.py`) gives day counts, schedules, bond prices and accrued interest, discount-curve prices with a zero spread, and amortizing, step-up, zero-coupon and ACT/ACT ICMA bonds.

| Comparison | Size | Result |
|---|---|---|
| Day counts, six conventions | one million date pairs each | no mismatch |
| Schedules, convention matrix | 11,887 schedules | no mismatch (`tests/conformance/matrix.md`) |
| Prices, accrued interest, clean prices | about 3,600 random bonds across instruments and conventions | within 1e-9 |
| 30/360 with adjusted payment dates | 400 random bonds | at least 95% within 1e-9, all within 0.5 (R-02) |
| Curve pricing with spread | 60 random bonds | within 1e-9 |

**The oracle** (`src/isobar/oracle.py`) recomputes the exponent, amounts and accrued interest with exact rational arithmetic and discounts in 120-bit mpmath arithmetic. It takes only the coupon dates and principal profile from the compiler. It does not use the NumPy day-count code.

## Error-bound validation

`verify.validate_bound` compares the engine with the oracle for random bonds from `synth.py` at yields drawn from three bands: -30% to 0, 0 to 20% and 20% to 300%. A comparison is a violation when the absolute error is larger than the reported bound.

| Item | Value |
|---|---|
| Comparisons | 1,999,974 |
| Violations | 0 |
| Largest error over bound | 0.352 |
| 99th percentile of error over bound | 0.145 |
| Median of error over bound | 0.020 |
| Constants | K_TERM 8, K_ARG 16, EXPONENT_OFFSET_ERROR 4 |
| Run time | 967 s on 12 worker processes |

The full report is `bench/bound_validation.json`. The bound is validated by measurement. It is not a formal proof (D-04).

Defects that this validation found are B-05 to B-09 in `BUGS_AND_ISSUES.md`. A 6,000-comparison run was clean, and the long-bond defect (B-07) appeared only in a 60,000-comparison run, so the large run is part of the method, not a formality.

## Stress run

`scripts/stress_stream.py` priced 1,000,000 generated bonds (500 MB of JSON lines) in 58.6 s with 8 worker processes. The parent process peaked at 208 MB and the largest worker at 199 MB, so memory does not grow with the input. 21 rows were rejected with a reason. The result is in `bench/stress_1m.json`.

## Determinism

| Check | Result |
|---|---|
| Same input, 1, 2 and 4 worker processes | identical digest |
| Same input, chunk sizes 1, 7, 64, 600 | identical digest |
| One bond alone, shuffled, and inside the full batch | identical bytes per row |
| Windows host against the Linux container, 400-bond sample file | identical digest `188023611434fb89` |

## Dashboard checks in a browser

`scripts/ui_check.py` drives the dashboard in a real browser (Playwright with Edge or Chromium; it is not in the lock files) at a desktop width and a phone width. It prices every example bond, opens every result tab, checks the receipt preview and download, triggers a validation error and checks it appears next to its field, runs a batch with sorting, filtering and the determinism check, uploads pasted rows, runs the verification checks, estimates elasticity, uses both calculators and opens the documents. It also fails on any console error other than the deliberate 422. The script passed against the dashboard served from the Linux container at widths of 1280 and 390 pixels, with no horizontal overflow on any page.

## Adversarial cases

| Area | Cases |
|---|---|
| Calendar | Leap years, month-end rolls with the end-of-month rule, payment dates moved across month ends, holidays on coupon dates. |
| Settlement | On a coupon date, inside an ex-coupon window, on the maturity date, after an adjusted last payment date, before issue. |
| Stubs | Short and long, first and last, explicit first coupon and next-to-last dates. |
| Numerics | Yields from -30% to 300%, 30-year monthly bonds, settlement one period before maturity. |
| Solver | Prices that no yield can reproduce, targets near zero. |
| Input | 100,000 mutated documents, random byte strings, NaN and infinity, rates that look like percentages, ambiguous CSV columns. |

## Running the tests

```bash
python -m pytest -m "not slow"     # about 2 minutes in the container, 171 tests
python -m pytest                    # adds the long runs
python -m isobar verify             # self-check
python -m isobar verify --deep --workers 8
make test                           # the same suite in the container
```

## Known gaps

- Option exercise dates off the coupon grid are rejected, so they are not tested against QuantLib.
- QuantLib callable-bond parity is not tested because QuantLib prices callable bonds with an interest-rate model, while Isobar computes yields to exercise dates. Yield-to-worst is tested through its defining properties (I15).
- The CI workflow has not been run on GitHub from this environment.
