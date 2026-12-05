# Data formats

Isobar has no database. It reads and writes files. This document describes every file format the engine uses, which takes the place of a database schema. Field names match `src/isobar/termsheet.py` and `src/isobar/engine.py`.

## Term sheet and quote (input)

Input rows are JSON objects (JSONL, one per line) or CSV rows. A row holds term-sheet fields and one quote. The JSON Schema generated from the models is written by `isobar schema --out`. Dates are ISO `YYYY-MM-DD` unless a date format is given.

### Term-sheet fields

| Field | Type | Default | Rule |
|---|---|---|---|
| `id` | string | empty | Free text, copied to the output. |
| `face` | number | 100 | Greater than 0. Prices are per 100 regardless of face. |
| `coupon_type` | `fixed`, `zero`, `step_up` | `fixed` | Zero-coupon bonds cannot have a rate, steps, amortization, options or ex-coupon days. |
| `coupon_rate` | number | 0 | Decimal, 0 to 1 (0.07 means 7%). |
| `coupon_steps` | list of `{from_date, rate}` | empty | Required for `step_up`, strictly increasing dates. The rate applies to periods starting on or after `from_date`. |
| `frequency` | integer | 2 | One of 1, 2, 4, 6, 12. Also the compounding frequency of the yield. |
| `day_count` | string | required | `30/360US`, `30/360BB`, `30E/360`, `ACT/360`, `ACT/365F`, `ACT/ACT ISDA`, `ACT/ACT ICMA`, plus aliases such as `30/360`, `ACT/365`, `ACT/ACT`. |
| `bdc` | string | `modified_following` | `following`, `modified_following`, `preceding`, `modified_preceding`, `unadjusted`. |
| `calendar` | string | `weekends` | Name of a file in the calendar directory. |
| `issue_date` | date | required | |
| `maturity_date` | date | required | After `issue_date`. |
| `first_coupon_date` | date | none | Between issue and maturity, on the backward grid from maturity. |
| `next_to_last_date` | date | none | Between issue and maturity. |
| `stub` | `short`, `long` | `short` | |
| `direction` | `backward`, `forward` | `backward` | |
| `end_of_month` | boolean | false | |
| `accrual_adjusted` | boolean | false | Not allowed with ACT/ACT ICMA. |
| `ex_coupon_days` | integer | 0 | 0 to 60 calendar days before the payment date. |
| `settlement_lag` | integer | 0 | 0 to 10 business days, used with `trade_date`. |
| `redemption` | number | 100 | Percent of outstanding face paid at maturity. |
| `amortization` | list of `{date, fraction}` | empty | Fraction of original face, each in (0, 1), total below 1. Dates must be coupon dates before maturity. |
| `calls` | list of `{date, price}` | empty | Price in percent of outstanding face. Dates must be coupon dates before maturity. |
| `puts` | list of `{date, price}` | empty | Same rules as `calls`. |

ACT/ACT ICMA also cannot be used for zero-coupon bonds.

### Quote fields

| Field | Type | Rule |
|---|---|---|
| `settlement_date` | date | Exactly one of `settlement_date` and `trade_date`. |
| `trade_date` | date | Settlement is the trade date plus `settlement_lag` business days. |
| `yield` | number | Decimal, greater than -1 and below 10. |
| `clean_price` | number | Per 100 of outstanding principal. |
| `dirty_price` | number | Per 100 of outstanding principal. |
| `spread` | number | Continuously compounded Z-spread, decimal. Needs a curve. |

Exactly one of `yield`, `clean_price`, `dirty_price`, `spread` is required.

### Column aliases

`adapters.py` maps these names (after lower-casing and replacing non-alphanumerics with `_`) to the fields above. Any other column in a CSV file is ignored and reported. Any other key in a JSON object is an error.

| Field | Accepted names |
|---|---|
| `id` | id, isin, bond_id, name, security, cusip, instrument, instrument_id |
| `coupon_rate` | coupon_rate, coupon, rate, coupon_pct, cpn, interest_rate |
| `frequency` | frequency, freq, coupon_frequency, payments_per_year, coupon_freq |
| `day_count` | day_count, daycount, dcc, day_count_convention, dcf, basis |
| `issue_date` | issue_date, issue, dated_date, datedate, start_date, issue_dt |
| `maturity_date` | maturity_date, maturity, mat_date, mat_dt, maturity_dt, mat |
| `settlement_date` | settlement_date, settle_date, settlement, settle, value_date |
| `yield` | yield, ytm, yield_to_maturity, y, yld, quoted_yield |
| `clean_price` | clean_price, clean, price, px_clean, quoted_price |
| `dirty_price` | dirty_price, dirty, full_price, px_dirty |

The full table is `adapters._ALIASES`. The name `price` means clean price. Two columns that map to the same field are an error.

### CSV conventions

- Rates (`coupon_rate`, `yield`, `spread`) are decimals. A value above 1 is rejected with a hint to pass `--rates-percent`. A trailing `%` on a cell always means percent.
- Schedules are written as `date:value;date:value`, for example `call_schedule = 2029-08-15:101;2031-08-15:100`.
- The delimiter (comma, semicolon, tab or pipe) is detected from the header.
- A record must fit on one line.

## Calendar file

Path: `data/calendars/<name>.json`. The directory can be changed with `ISOBAR_CALENDAR_DIR`.

| Field | Type | Meaning |
|---|---|---|
| `name` | string | Informational. |
| `weekend` | list of `MON` to `SUN` | Weekdays that are not business days. |
| `holidays` | list of dates | Additional non-business days. |

Shipped files: `weekends` (Saturday and Sunday), `none` (every day is a business day) and `sample_holidays` (a fictional list used by the sample data, not a market calendar).

## Curve file

CSV with a date column and exactly one of `discount_factor` or `zero_rate` (continuously compounded, ACT/365F). The as-of date comes from `--as-of` or from a line `# as_of=YYYY-MM-DD`. Pillar dates must be after the as-of date.

## Demand file

CSV with a price column and a quantity column (aliases in `elasticity._PRICE_NAMES` and `elasticity._QTY_NAMES`). Both must be positive.

## Result record (output)

One record per input row, as JSON lines or CSV. A failed row has `status = error`, a `message` and no numbers.

| Field | Type | Meaning |
|---|---|---|
| `id`, `row`, `status`, `message` | | Identifier, 1-based position among non-empty input lines (the CSV header is row 1), `ok` or `error`, reason for an error. |
| `settlement_date` | date | |
| `clean_price`, `dirty_price`, `accrued_interest` | number | Per 100 of outstanding principal. |
| `yield` | number | Decimal, compounded at the coupon frequency. |
| `outstanding_fraction` | number | Outstanding principal over original face at settlement. |
| `modified_duration`, `convexity` | number | |
| `dv01` | number | Price change for one basis point, per 100 of outstanding principal. |
| `price_yield_elasticity` | number | |
| `error_bound_dirty`, `error_bound_clean` | number | Bound on the numerical error of the price. |
| `z_spread` | number or null | Present when a curve is given. |
| `yield_to_worst`, `yield_to_worst_date` | number, date or null | Present for callable bonds. |
| `yield_to_best`, `yield_to_best_date` | number, date or null | Present for puttable bonds. |
| `solver_iterations`, `solver_residual` | number | Zero when the quote was a yield. |

## Validation report

`scripts/run_bound_validation.py` writes `bench/bound_validation.json` with the number of comparisons, violations, the error-to-bound ratio statistics, the constants used, the seed and the environment.
