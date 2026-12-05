# Bugs and issues

Status values: Open, Fixed, Won't fix, Reference limit. Each fixed bug names the test that now covers it.

## Fixed bugs

| ID | Found | Component | Description | Root cause | Fix | Covered by |
|---|---|---|---|---|---|---|
| B-01 | 2026-12-05 | `adapters._rate` | A list given as a rate raised an unhandled `TypeError`. | The function called `float()` on any non-string value without checking the type. | Reject values that are not `int` or `float` with an `InputError` that names the row and field. | `tests/stress/test_fuzz_input.py` |
| B-02 | 2026-12-05 | `adapters._convert_string` | The text `NaN` in an integer field raised `ValueError`, and `inf` would raise `OverflowError`. | `float("NaN")` is valid, and `int(nan)` fails. The number parser did not check for finite values. | `_to_float` and `_rate` reject non-finite numbers with an `InputError`. `allow_inf_nan=False` is set on the pydantic models. | `tests/stress/test_fuzz_input.py` |
| B-03 | 2026-12-05 | `compile.generate_grid` | Forward-generated schedules with a final stub contained a date after maturity, so building the skeleton failed with "generated coupon dates are not strictly increasing". | The forward date sequence ends with the first date at or after maturity. When that date was past maturity, it was kept as an interior coupon date. | Always drop the last element of the forward sequence, which is either maturity itself or the overshoot. | `tests/conformance/test_schedule_parity.py` |
| B-04 | 2026-12-05 | `certify.price_error_bound` | The reported error bound for a bond changed in its last bits depending on which other bonds were in the batch. Prices were identical. | The `n * u^2 * sum` term used the padded matrix width as the number of terms. | Count the non-zero terms of each bond. | `tests/invariants/test_determinism.py` |
| B-05 | 2026-12-05 | `compile.build_skeleton` | The error bound was violated for 36 of 2,097 sampled bonds, with an error up to 4.5 times the bound. | Cumulative accrual year fractions were built with a plain `cumsum`, which adds one rounding error per period. The error model assumed a fixed number of rounding errors per exponent. | Prefix sums use Neumaier compensation (`_cumsum_compensated`). | `tests/oracle/test_error_bound.py` |
| B-06 | 2026-12-05 | `kernel.dirty_from_yield`, `certify` | The error bound was violated for 5 of 7,200 comparisons at yields from 20% to 300%, with an error up to 1.7 times the bound. | The exponent of the first flow is a difference of two year fractions of order one. Its absolute error stays near one rounding of 0.5 when settlement is close to the coupon date, but the bound scaled only with the exponent. | Added `EXPONENT_OFFSET_ERROR` to the exponent scale and widened `K_TERM` to 12 and `K_ARG` to 32 to leave at least a factor of two over the largest measured ratio. | `tests/oracle/test_error_bound.py` |
| B-07 | 2026-12-05 | `compile._fill_group` | The error bound was violated for a long monthly bond settled near maturity (error 1.35 times the bound at a yield of 220%). | The exponent of a late flow is a difference of two prefix sums of year fractions. Both were about 21 for a 21-year monthly bond, so each carried about 2e-15 of absolute error, which is large against a result near 1.8. Compensated summation reduced each error but did not remove the cancellation. | Prefix sums are stored as a compensated pair (high part and correction), and the exponent uses the differences of both parts. The worst measured error dropped from 1.35 times the bound to 0.18 times. | `tests/oracle/test_error_bound.py` |
| B-08 | 2026-12-05 | `verify._bound_chunk` | A 2,000,000-comparison run stopped with `StopIteration` after several minutes. | The harness built the oracle for every random bond. When the last payment date was moved before the random settlement date, the bond had no remaining flows and the oracle had nothing to price. | The oracle is built only for rows that the engine reports as priceable. | `scripts/run_bound_validation.py` |

B-01 and B-02 were found by the 100,000-document fuzz test in its first run. B-03 was found through the conformance matrix. B-04 was found by the batch-composition test (I14). B-05 and B-06 were found by comparing the engine with the arbitrary-precision oracle before the thresholds in the tests were chosen. B-07 and B-08 were found by the large oracle run, which is why that run exists: the first 6,000 comparisons were clean and the first violation appeared after about 20,000. The first version of the matrix generator counted schedule errors as skipped comparisons, which hid B-03 behind a low comparison count. The generator now counts any schedule error on a valid input as a failure.

## Reference limits

| ID | Description | Effect |
|---|---|---|
| R-01 | QuantLib accepts dates from 1901 to 2199 only. | Parity tests use dates between 1901-01-01 and 2198-12-31. Isobar itself has no such limit. |
| R-02 | For 30/360 day counts combined with business-day adjusted payment dates, QuantLib discount steps near the 31st and the end of February are not a function of the date pairs alone. | Isobar matches QuantLib to 1e-9 on at least 95% of random bonds in this configuration and within 0.5 per 100 on all sampled bonds. Exact parity holds for every other combination. See D-08. |
| R-03 | The end-of-month rule in QuantLib uses the last business day. Isobar uses the last calendar day and then applies the business-day convention. | The conformance matrix compares end-of-month schedules on the null calendar only. |

## Open issues

None recorded.
