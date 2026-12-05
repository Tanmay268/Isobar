# Bugs and issues

Status values: Open, Fixed, Won't fix, Reference limit. Each fixed bug names the test that now covers it.

## Fixed bugs

| ID | Found | Component | Description | Root cause | Fix | Covered by |
|---|---|---|---|---|---|---|
| B-01 | 2026-12-05 | `adapters._rate` | A list given as a rate raised an unhandled `TypeError`. | The function called `float()` on any non-string value without checking the type. | Reject values that are not `int` or `float` with an `InputError` that names the row and field. | `tests/stress/test_fuzz_input.py` |
| B-02 | 2026-12-05 | `adapters._convert_string` | The text `NaN` in an integer field raised `ValueError`, and `inf` would raise `OverflowError`. | `float("NaN")` is valid, and `int(nan)` fails. The number parser did not check for finite values. | `_to_float` and `_rate` reject non-finite numbers with an `InputError`. `allow_inf_nan=False` is set on the pydantic models. | `tests/stress/test_fuzz_input.py` |

Both bugs were found by the 100,000-document fuzz test in the first run of that test.

## Reference limits

| ID | Description | Effect |
|---|---|---|
| R-01 | QuantLib accepts dates from 1901 to 2199 only. | Parity tests use dates between 1901-01-01 and 2198-12-31. Isobar itself has no such limit. |

## Open issues

None recorded.
