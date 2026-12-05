# Decisions

Each entry records the context, the decision, the alternatives and the reasoning. Dates use YYYY-MM-DD.

## D-01: Python as the implementation language

Date: 2026-12-05. Status: accepted.

Context: The project owner chose Python.

Decision: Implement the engine in Python 3.12 with NumPy and vectorize across bonds.

Alternatives: Rust or C++ would give higher throughput per core and finer control of floating-point behavior. Numba would speed up the inner loop but adds a JIT toolchain that is harder to pin.

Reasoning: Python keeps the code readable for reviewers and gives access to QuantLib and mpmath for verification. The throughput gap is addressed by vectorization, schedule caching and process parallelism, and is reported honestly in `bench/results.md`.

## D-02: Conventions are data

Date: 2026-12-05. Status: accepted.

Decision: Day count, business-day rule, calendar, frequency, stub rule and ex-coupon days are fields of the term sheet. The schedule compiler reads them. There is no per-instrument-type branching.

Alternatives: Classes per instrument type.

Reasoning: New conventions then need one new function and a test row. The compiler output can be tested across the whole convention space.

## D-03: Own exp and log1p instead of platform functions

Date: 2026-12-05. Status: accepted.

Context: NumPy 2.5 selects SIMD code paths for `exp` and `log` at runtime by CPU feature (the installed build reports an X86_V3 dispatch target). When a SIMD path is disabled, NumPy falls back to the platform math library. Math libraries differ by operating system and sometimes by CPU through function selection at load time. Either way the last bit of a result can differ between machines.

Decision: Implement `exp` and `log1p` in `src/isobar/detmath.py` using only addition, subtraction, multiplication, division, `rint`, `frexp` and `ldexp`. These operations are exactly rounded under IEEE-754, so results are identical on every machine. Each NumPy ufunc is a separate pass, so a multiply and an add cannot be fused into one FMA instruction.

Alternatives: Pin NumPy CPU features with `NPY_DISABLE_CPU_FEATURES` (does not remove the libm fallback). Use the `libm` crate (Rust only). Use Decimal (too slow).

Consequences: The functions are slower than `np.exp`. Accuracy is validated against mpmath, and the error bound constants in `certify.py` are derived from that validation.

## D-04: Error bound is empirically validated, not formally proven

Date: 2026-12-05. Status: accepted.

Decision: Each price carries a bound of the form (K_EXP + K_ARG * |arg|) * u * |term| summed over terms, plus compensated summation error. The constants are chosen from a rounding-error analysis and checked against the mpmath oracle on millions of random bonds.

Alternatives: Interval arithmetic with directed rounding gives a formal enclosure but is not available in NumPy and would cost more than it adds.

Consequences: The claim in documentation is "never violated in N trials", not "proven". See `TESTING_STRATEGY.md`.

## D-05: Two-level schedule compilation

Date: 2026-12-05. Status: accepted.

Decision: Level 1 produces a date skeleton (dates, accrual fractions, principal profile) keyed by a hash of conventions and dates. Level 2 produces amounts from coupon rate, face and redemption by vectorized arithmetic.

Reasoning: Date generation is the slowest part in Python. Many bonds share a skeleton and differ only in coupon rate.

## D-06: Calendar support limited to data files

Date: 2026-12-05. Status: accepted.

Decision: Holiday calendars are JSON files. The repository ships `weekends`, `none` and a clearly labeled `sample_holidays` file. No national holiday calendar is shipped, because no verified holiday source was available during development.

Alternatives: Generate national calendars from rules in code. Rejected because an unverified calendar can silently produce wrong dates.

## D-07: Option exercise dates must be coupon dates

Date: 2026-12-05. Status: accepted.

Decision: Call and put dates must equal a coupon date. The validator rejects other dates.

Reasoning: An exercise on a non-coupon date needs a convention for accrued interest on exercise, which differs by market. Restricting the input avoids a silent assumption.
