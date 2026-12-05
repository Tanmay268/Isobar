# System design

This document describes the algorithms and conventions the engine implements. Module names refer to `src/isobar`. Related documents: `ARCHITECTURE.md` for structure, `DECISIONS.md` for the reasoning behind conventions.

## 1. Schedule generation

`compile.generate_grid` produces the unadjusted coupon grid from a `SkeletonKey`. Steps are `12 / frequency` months. Each regular date is computed from an anchor as `add_months(anchor, k * step)`, not from the previous date, so a month-end clamp does not drift.

| Case | Rule |
|---|---|
| Backward (default) | Generate from maturity until a date at or before issue. If that date is not the issue date, issue becomes the start of a short first period. With `stub = long`, the earliest regular date is dropped so the first period is long. |
| Forward | Generate from issue until a date at or after maturity. A shorter final period is a short last stub. With `stub = long` the last regular date is dropped. |
| `first_coupon_date` | Regular dates are generated backward from maturity and the given date must be on that grid. The first period runs from issue to it. |
| `next_to_last_date` only | Regular dates are generated backward from the given date, then maturity is appended (the QuantLib approach, decision D-10). |
| Both dates | Regular dates run forward from the first coupon date and must reach the next-to-last date exactly. |
| `end_of_month` | If the anchor is the last day of its month, every generated date is moved to the last day of its month. |
| Zero coupon | One period from issue to maturity. |

Payment dates are the grid dates adjusted by the business-day convention and calendar. Accrual dates are the unadjusted grid dates, unless `accrual_adjusted` is set, in which case accrual and payment dates are both the adjusted dates. Adjusted dates must stay strictly increasing, otherwise `ScheduleError` is raised.

Amortization and option dates must be coupon dates before maturity. The compiler stores the outstanding fraction at the start and after each period, and the principal paid at each period end.

## 2. Day counts

`daycount.year_fraction` supports 30/360 US (NASD, with the end-of-February rules), 30/360 Bond Basis, 30E/360, ACT/360, ACT/365F, ACT/ACT ISDA and ACT/ACT ICMA. All are tested against QuantLib on one million random date pairs each, except ICMA, which is tested through bond prices and accrued interest.

ACT/ACT ICMA measures time in coupon periods. A regular period counts as 1. A short stub counts as its days over the days of the notional regular period. A stub up to two periods long is split at the notional date. For each period the compiler stores `split`, `ref_a` and `ref_b` so that the fraction between any two dates inside it is `max(0, min(q, split) - p) / ref_a + max(0, q - max(p, split)) / ref_b`.

## 3. Pricing from a yield

The yield `y` is compounded at the coupon frequency `f`. The dirty price per 100 of original face is the sum over remaining flows of `amount_i * (1 + y/f) ** -x_i`. The engine computes each term as `exp(-x_i * log1p(y/f))`, which needs one `log1p` per bond and one `exp` per flow.

**Remaining flows.** A flow is paid to the buyer if its payment date is after the settlement date. Inside the ex-coupon window (settlement on or after the payment date minus `ex_coupon_days`) the coupon is not paid, but principal due on that date still is.

**Exponent.** For flow `i`, with `k` the first remaining period, decision D-08 defines `x_i = f * (A + B_i + C_i)`:

- `A` is the accrual year fraction of period `k` minus the signed year fraction from its accrual start to settlement.
- `B_i` is the sum of the accrual year fractions of the periods after `k` up to and including the period before `i`.
- `C_i` is the year fraction from the accrual start of period `i` to its payment date, minus the accrual year fraction of period `i`. It is zero when the payment date is the accrual end.

Zero-coupon bonds and a principal-only first flow use the direct year fraction from settlement to the payment date. Under ACT/ACT ICMA the exponent is counted in coupon periods and `C_i` is not used. If the first remaining coupon is in its ex-coupon window and no principal is due on that date, `k` moves to the next period.

`B_i` is a difference of prefix sums. Each prefix sum is stored as a compensated pair (high part, low correction) so that the difference stays accurate when both parts are large (bug B-07).

**Accrued interest.** Accrued interest is `100 * rate_k * yf(accrual_start_k, min(settlement, accrual_end_k))` per 100 of outstanding principal. Inside the ex-coupon window it is negative: minus `rate_k` times the year fraction from settlement to the accrual end.

**Quoting.** Prices are quoted per 100 of the principal outstanding at settlement (D-09). The kernel works per 100 of the original face and `kernel.quote` divides by the outstanding fraction. Clean price is dirty price minus accrued interest.

## 4. Pricing from a curve

`curve.Curve` stores knots `(t, ln DF)` with `t = days since as_of / 365`. Between knots `ln DF` is linear, beyond the last knot the last forward rate continues. The dirty price with a continuously compounded parallel spread `s` is the sum over flows of `amount_i * exp(lnDF(pay_i) - lnDF(settle) - s * tau_i)`, with `tau_i = (pay_i - settle) / 365`. This matches QuantLib's `DiscountCurve` with `LogLinear` interpolation and a `ZeroSpreadedTermStructure` to 1e-9 in the tests.

## 5. Solving

`solve.solve_decreasing` finds `v` with `price(v) = target` for a strictly decreasing price function. It keeps a bracket per row, takes a Newton step with the exact derivative, and falls back to bisection when the step leaves the bracket or is not finite. Each row ends with one status: `solved`, `no_solution` (target above the price at the lower bound), `bracket_failure` (target below the price at the upper bound), `max_iterations` or `not_priceable`. Yield brackets are `y / f` in `[-0.5, 1000]`. Spread brackets are `[-1, 10]`. The relative price tolerance is `2e-14` and the iteration limit is 100.

Newton iterations use first-order jets. Rows that have converged leave the active set, which does not change the arithmetic for the remaining rows.

## 6. Sensitivities

The kernel runs on `jets.Jet` objects, which carry the value and its first and second derivative with respect to the yield. With the dirty price `P`:

| Quantity | Definition |
|---|---|
| Modified duration | `-P' / P` |
| Convexity | `P'' / P` |
| DV01 | `-P' * 1e-4`, per 100 of outstanding principal |
| Price-yield elasticity | `P' * y / P` |

The tests compare the jet derivatives with the closed form and with a 120-bit central difference.

## 7. Callable and puttable bonds

For each exercise date the compiler marks the period index. The engine builds an extra row with cash flows truncated at that period, replacing the principal of the last period by the amortization due plus the outstanding principal times the exercise price. It solves the yield that reproduces the market dirty price. For a callable bond the yield-to-worst is the minimum of the yield to maturity and the yields to each call date. For a puttable bond the yield-to-best is the maximum of the yield to maturity and the yields to each put date. Ties are broken by the earliest date.

## 8. Error bound

Each price carries a bound on its numerical error. For terms `t_j` with exponent arguments `a_j` the bound is

`(sum_j |t_j| * (K_TERM + K_ARG * (|a_j| + EXPONENT_OFFSET_ERROR * |r|)) + 2 * |S| + n * u * sum_j |t_j|) * u * 1.000001`

with `u = 2^-53`, `r = log1p(y/f)`, `S` the computed sum and `n` the number of non-zero terms. `K_TERM = 8`, `K_ARG = 16` and `EXPONENT_OFFSET_ERROR = 4` are in `certify.py`. The first part covers rounding in each term, the second the compensated sum. `EXPONENT_OFFSET_ERROR` covers the absolute error of the exponent, which does not shrink when the exponent is small.

The bound is validated, not proven. `verify.validate_bound` compares the engine with the oracle on random bonds across yields from -30% to 300%. Results are in `TESTING_STRATEGY.md`.

## 9. Determinism

The pricing path uses addition, subtraction, multiplication, division, `rint`, `frexp`, `ldexp`, comparison and `where`. These are exactly rounded or exact on every platform. `detmath.exp` reduces its argument by multiples of ln 2 and evaluates a degree-13 Taylor polynomial with Horner's rule. `detmath.log1p` uses Goldberg's formulation on top of `detmath.log`, which uses `frexp` and an atanh series. Measured accuracy against mpmath is 1.1 ULP for `exp` and 3.1 ULP for `log1p`.

Sums over cash-flow columns use `certify.neumaier_sum`, a loop in fixed column order. Sums elsewhere that could depend on array shape use `certify.sequential_sum`. NumPy's own `sum` is not used on the pricing path because it may change its summation order with the array shape.

## 10. Performance and scaling

Measured rates are in `bench/results.md`. The main costs are `exp` (about 17 ns per element, nine times faster than a first version after cache blocking), the Neumaier loop over columns, and Python-level date generation for new skeletons.

Expected bottlenecks at ten times the load and the planned responses:

| Bottleneck | Response |
|---|---|
| Date generation for many distinct structures | Move `generate_grid` to a compiled helper behind the same interface. |
| Memory for padded matrices | Bucket bonds by number of cash flows before building blocks. |
| `exp` cost per flow | Share discount factors between bonds with identical dates and the same curve. |
| Input parsing | Switch the input format to a binary columnar format. |
| One machine | Shard by `SkeletonKey` hash. Output order is restored by row number. |

## 11. Known limitations

- QuantLib parity is exact except for 30/360 day counts with business-day adjusted payment dates (R-02 in `BUGS_AND_ISSUES.md`).
- Settlement before the issue date is rejected.
- ACT/ACT ICMA stubs longer than two periods are rejected.
- Demand elasticity depends on the sample and is reported with an interval, not as a certified value. The estimator uses NumPy reductions and `np.median`, so it is repeatable for a pinned NumPy version but is outside the cross-platform determinism guarantee, which covers prices, sensitivities, error bounds and solver output.
