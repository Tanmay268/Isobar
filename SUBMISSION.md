# Submission

**Submission header:** Problem 1, High-Precision Bond Pricing Engine  
**Candidate name:** Tanmay Kaushik  
**Institution and roll identifier:** Vellore Institute of Technology, Vellore | 23BKT0004  
**GitHub repository link:** https://github.com/Tanmay268/Isobar  
**Target commit hash:** 08bcab2

## 1. Problem definition

Price bonds deterministically and fast from term sheets and market data, handling day counts, business-day rules, stubs, ex-coupon periods, amortization, options and curves. The brief does not define "price elasticity of demand", so Isobar reports three labeled quantities: exact price-yield elasticity, duration, convexity and DV01 from the pricing function, and a statistical demand elasticity with a bootstrap interval.

## 2. Solution approach and use case

1. The user supplies a term sheet (JSON or CSV, flexible column names) and a quote: yield, clean or dirty price, or spread over a curve.
2. Isobar compiles the schedule from conventions held as data, solves for yield or spread when the quote is a price, and prices.
3. It returns prices, accrued interest, yield, sensitivities, yield-to-worst or best for options, an error bound and a receipt hash. `isobar price` also writes an HTML receipt.
4. `isobar batch` prices files in parallel with identical output for any worker count.

Trade-offs: float64 with a validated error bound instead of decimals (much faster); own `exp` and `log1p` instead of NumPy's (identical results on every platform, slower); Python with vectorization across bonds (the chosen stack); QuantLib only in tests.

## 3. User interface design

A local dashboard (`make ui`) has eight pages covering every feature: pricing with schedule, cash flows, sensitivities, option yields and certificate; batch results with distributions, rejected rows and a determinism check; verification; benchmarks; elasticity; day-count and calendar tools; documents. It calls the same engine over a JSON API, loads nothing from the internet and works from phones to desktops. A command line and a one-page HTML receipt remain.

## 4. Architecture and technical approach

Dirty price is the sum of `amount_i * (1 + y/f)^(-x_i)`, computed as `exp(-x_i * log1p(y/f))`. The exponent follows QuantLib's rule (decision D-08). Compilation has two levels: a date skeleton cached by conventions and dates, then vectorized amounts. Bonds are rows of padded matrices summed with compensated summation in fixed order. Derivatives use second-order forward jets. Yield uses Newton with the exact derivative, a bracket and bisection. A process pool works on fixed-size chunks.

## 5. Invariants, concurrency and edge cases

Fifteen invariants are tested, including yield round trip, clean plus accrued equals dirty, monotonic price, identical output for 1, 2 and 4 workers and any chunk size, a bond priced alone equals the same bond in a batch byte for byte, derivatives against closed form and 120-bit differences, error bound never exceeded, and yield-to-worst ordering. Edge cases: leap years, month ends, short and long stubs, settlement on a coupon date, inside an ex-coupon window or after an adjusted last payment, yields from -30% to 300%, unreachable prices, and 100,000 fuzzed documents with no unhandled error.

## 6. Benchmarks

Container on an AMD Ryzen 7 7735U (16 logical CPUs, Docker Desktop), one process unless stated; full tables in `bench/results.md`.

| Measure | Result |
|---|---|
| Reprice, cached schedules, with error bound | 110,151 bonds/s |
| End to end, warm cache | 24,182 bonds/s |
| JSON file, 1 / 8 workers | 4,976 / 14,685 bonds/s |
| 1,000,000 bonds streamed, 8 workers | 58.6 s, 208 MB peak |
| Single bond latency p50 / p99 | 913 / 3,904 us |

The error bound adds 1.55x to a price-only reprice. Against a naive Python loop the kernel is 3.3x faster. Error bound against a 120-bit oracle: 1,999,974 comparisons, no violation, worst error 35% of the bound.

## 7. Trade-offs and scalability limits

At ten times the load the first limits are Python date generation for distinct structures, padded-matrix memory and `exp` cost. Responses: a compiled date helper behind the same interface, bucketing by cash-flow count, shared discount factors, and sharding by structure hash. 30/360 with adjusted payment dates matches QuantLib on at least 95% of bonds, not all (R-02).

## 8. AI assistance audit log

Tools: Claude Code (Claude Sonnet 5.5) wrote the code, tests and documents under the candidate's direction. QuantLib and mpmath served as independent references.

Flawed output and fixes:
1. **Error model.** The first bound used a fixed number of rounding errors per exponent. The oracle exposed violations: prefix sums of year fractions lost accuracy when subtracted (B-05, B-07), and the absolute error of the first exponent was missed (B-06). Fix: compensated pairs and an absolute-error term.
2. **Hidden failure.** The first conformance harness counted schedule errors as skips, which hid a forward-schedule bug (B-03).
3. **Convention.** The first discount exponent used the direct year fraction from settlement. QuantLib disagreed for 30/360. I extracted its per-flow exponents from truncated legs and re-derived the rule (D-08).
