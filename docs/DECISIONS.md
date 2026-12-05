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

Consequences: The cache holds at most 20,000 skeletons per process, which bounds memory at about 1 GB in the worst case (30-year monthly bonds, 40 KB each). The limit can be changed with the environment variable `ISOBAR_SKELETON_CACHE`.

## D-06: Calendar support limited to data files

Date: 2026-12-05. Status: accepted.

Decision: Holiday calendars are JSON files. The repository ships `weekends`, `none` and a clearly labeled `sample_holidays` file. No national holiday calendar is shipped, because no verified holiday source was available during development.

Alternatives: Generate national calendars from rules in code. Rejected because an unverified calendar can silently produce wrong dates.

## D-07: Option exercise dates must be coupon dates

Date: 2026-12-05. Status: accepted.

Decision: Call and put dates must equal a coupon date. The validator rejects other dates.

Reasoning: An exercise on a non-coupon date needs a convention for accrued interest on exercise, which differs by market. Restricting the input avoids a silent assumption.

## D-08: Discount exponent of each cash flow

Date: 2026-12-05. Status: accepted.

Context: A coupon bond is discounted as the sum of amount times (1 + y/f) raised to minus x, where x counts coupon periods from settlement. The challenge does not specify how x is measured when payment dates are moved by a business-day convention.

Decision: For flow i, x is f times the sum of three parts: the full accrual period of the first remaining coupon minus the part already accrued (a signed year fraction from the accrual start to settlement), the accrual year fractions of all periods between the first coupon and period i, and the year fraction from the accrual start of period i to its payment date minus the accrual year fraction of period i. The last part is zero when the payment date equals the accrual end. Zero-coupon bonds use the direct year fraction from settlement to maturity. Under ACT/ACT ICMA, x is counted in coupon periods from the reference periods and ignores payment-date shifts.

Alternatives: Chain the year fraction between successive payment dates. This matched QuantLib on 93% of 13,112 sampled flows, against 97% for the chosen rule, and fully matched 378 of about 400 bonds against 392.

Consequences: Parity with QuantLib is exact (1e-9) whenever payment dates equal accrual dates. For the 30/360 variants combined with adjusted payment dates, QuantLib's steps near the 31st and the end of February cannot be reproduced from the date pairs alone. The difference is recorded as R-02 in `BUGS_AND_ISSUES.md` and measured by `test_30_360_with_adjusted_payment_dates_known_difference`.

## D-09: Prices are quoted per 100 of outstanding principal

Date: 2026-12-05. Status: accepted.

Decision: Clean price, dirty price and accrued interest are quoted per 100 of the principal outstanding at settlement. The outstanding fraction of the original face is reported next to them. The kernel computes present values per 100 of the original face, and `kernel.quote` converts.

Reasoning: This is the market convention for amortizing bonds and the one QuantLib uses. It makes no difference for bonds that do not amortize.

## D-12: Dashboard as a local web application over the same engine

Date: 2026-12-06. Status: accepted.

Context: Reviewers should be able to see every feature and result without reading a terminal. The project already guarantees one pricing engine, identical output on every platform, pinned dependencies and a one-command run.

Decision: A standard-library HTTP server (`isobar.web.server`) serves a single-page application and a JSON API. The API functions in `isobar.web.api` call the same engine, compiler, solver, oracle and benchmark code as the command line. Long work (batches, verification, benchmarks) runs as background jobs that the page polls. The front end is plain JavaScript modules, CSS and hand-written SVG charts in `src/isobar/web/static`, with no build step and no external resource. The server binds to 127.0.0.1 by default.

Alternatives: FastAPI with uvicorn (adds about ten hash-locked dependencies for no capability this use needs). A React or Vue front end with a bundler (needs Node in the build, a second lockfile and a larger attack surface). Streamlit or Dash (heavy dependencies and less control of the layout). Re-implementing pricing in JavaScript for instant feedback (would create a second engine and weaken the determinism and error-bound guarantees).

Consequences: The pinned Python dependencies are unchanged. The dashboard works offline and inside the container. Each request runs the engine on the server, so figures shown are real. The threading server is adequate for one local user or a few reviewers and is not meant for the public internet. Job results are kept in memory (the last 12 jobs) and are lost when the server stops.

## D-11: Streaming batch with an incremental digest

Date: 2026-12-05. Status: accepted.

Context: `price_file` reads the whole input and keeps every result in memory. A file of ten million bonds would need several gigabytes.

Decision: `batch.stream_file` reads the input lazily, keeps at most three chunks per worker in flight, and writes records in input order as chunks complete. `engine.DigestAccumulator` computes the output digest with one SHA-256 stream per result column. Hashing a column in pieces equals hashing it whole, so the digest is identical to `Results.digest()` and does not depend on the chunk size.

Alternatives: Hash each chunk and combine the chunk hashes. This is simpler but makes the digest depend on the chunk size, which breaks invariant I14.

Consequences: `isobar batch` uses the streaming path. `price_file` and `price_lines` remain for API use and tests. The `row` field counts non-empty input lines, including the CSV header.

## D-10: Explicit next-to-last date generates the schedule backward from that date

Date: 2026-12-05. Status: accepted.

Decision: When a next-to-last coupon date is given without a first coupon date, regular dates are generated backward from it, the same approach as QuantLib. With both dates given, regular dates are generated forward from the first coupon date and the grid must be aligned.

Reasoning: The two approaches differ only when a month-end clamp is involved (for example 31 December with monthly coupons). Matching QuantLib removed the only failing cell in the conformance matrix.
