# Bugs and issues

Status values: Open, Fixed, Won't fix, Reference limit. Each fixed bug names the test that now covers it.

## Fixed bugs

| ID | Found | Component | Description | Root cause | Fix | Covered by |
|---|---|---|---|---|---|---|
| B-01 | 2026-12-05 | `adapters._rate` | A list given as a rate raised an unhandled `TypeError`. | The function called `float()` on any non-string value without checking the type. | Reject values that are not `int` or `float` with an `InputError` that names the row and field. | `tests/stress/test_fuzz_input.py` |
| B-02 | 2026-12-05 | `adapters._convert_string` | The text `NaN` in an integer field raised `ValueError`, and `inf` would raise `OverflowError`. | `float("NaN")` is valid, and `int(nan)` fails. The number parser did not check for finite values. | `_to_float` and `_rate` reject non-finite numbers with an `InputError`. `allow_inf_nan=False` is set on the pydantic models. | `tests/stress/test_fuzz_input.py` |
| B-03 | 2026-12-05 | `compile.generate_grid` | Forward-generated schedules with a final stub contained a date after maturity, so building the skeleton failed with "generated coupon dates are not strictly increasing". | The forward date sequence ends with the first date at or after maturity. When that date was past maturity, it was kept as an interior coupon date. | Always drop the last element of the forward sequence, which is either maturity itself or the overshoot. | `tests/conformance/test_schedule_parity.py` |

B-01 and B-02 were found by the 100,000-document fuzz test in its first run. B-03 was found through the conformance matrix. The first version of the matrix generator counted schedule errors as skipped comparisons, which hid B-03 behind a low comparison count. The generator now counts any schedule error on a valid input as a failure.

## Reference limits

| ID | Description | Effect |
|---|---|---|
| R-01 | QuantLib accepts dates from 1901 to 2199 only. | Parity tests use dates between 1901-01-01 and 2198-12-31. Isobar itself has no such limit. |
| R-02 | For 30/360 day counts combined with business-day adjusted payment dates, QuantLib discount steps near the 31st and the end of February are not a function of the date pairs alone. | Isobar matches QuantLib to 1e-9 on at least 95% of random bonds in this configuration and within 0.5 per 100 on all sampled bonds. Exact parity holds for every other combination. See D-08. |
| R-03 | The end-of-month rule in QuantLib uses the last business day. Isobar uses the last calendar day and then applies the business-day convention. | The conformance matrix compares end-of-month schedules on the null calendar only. |

## Open issues

None recorded.
