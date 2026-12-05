# Architecture

Isobar is a single Python package (`src/isobar`) with no service, database or network dependency. Input is a term sheet and a quote, output is a result row with an error bound. The same code path serves one bond and millions of bonds.

## Modules

| Module | Responsibility |
|---|---|
| `dates.py` | Vectorized integer-day arithmetic (days from civil, month addition with clamping, weekday). |
| `daycount.py` | Seven day-count conventions as day counts and year fractions. |
| `calendars.py` | Holiday calendars loaded from JSON, five business-day conventions, business-day advance. |
| `termsheet.py` | Pydantic models for `TermSheet`, `Quote` and `PricingRequest`, with validation. |
| `adapters.py` | JSONL and CSV row parsing with column aliases and typed errors that name the row and field. |
| `compile.py` | Schedule compiler. `build_skeleton` creates cached date skeletons, `build_block` creates padded matrices. |
| `detmath.py` | `exp`, `log` and `log1p` built from exactly rounded IEEE-754 operations. |
| `jets.py` | Second-order forward-mode automatic differentiation. |
| `certify.py` | Compensated summation and the a-priori error bound. |
| `curve.py` | Discount curve with log-linear interpolation of discount factors. |
| `kernel.py` | Pure pricing functions from a block and a yield or spread. |
| `solve.py` | Vectorized Newton solver with bracket and bisection fallback. |
| `engine.py` | `price_requests`: quotes, solving, sensitivities, options, results. |
| `batch.py` | Chunked process-parallel pricing of files and request lists, including a streaming path with bounded memory. |
| `receipt.py` | Receipt hash and the single-page HTML receipt. |
| `elasticity.py` | Demand-elasticity estimator (statistical, separate from certified output). |
| `oracle.py` | Arbitrary-precision reference pricer used by verification. |
| `synth.py` | Seeded generator of varied bonds. |
| `verify.py` | Verification checks behind `isobar verify`. |
| `bench.py` | Benchmark harness. |
| `explain.py` | Schedule tables, per-exercise option yields, day-count and calendar tables for the dashboard and scripts. |
| `web/server.py` | HTTP server: routing, static files, Host check, size limit, security headers. |
| `web/api.py` | API handlers that call the engine: price, schedule, batch, verify, benchmark, elasticity, samples, documents. |
| `web/jobs.py` | Background jobs with progress for long work. |
| `web/static/` | The single-page application: `index.html`, `css/app.css`, `js/` (shell, charts, pages). |
| `cli.py`, `demo.py`, `__main__.py` | Command-line interface and the sample workload. |

## Component diagram

```mermaid
flowchart LR
    F[JSONL or CSV file] --> A[adapters.RowParser]
    A --> R[PricingRequest]
    R --> C[compile.build_skeleton<br/>cached by SkeletonKey]
    C --> B[compile.build_block<br/>padded W x R matrices]
    B --> S[solve.solve_yield / solve_spread]
    B --> K[kernel.dirty_from_yield / dirty_from_curve]
    S --> K
    K --> E[engine.Results]
    E --> O[JSONL or CSV output]
    E --> H[receipt hash and HTML]
    D[detmath, jets, certify] --> K
    D --> S
```

## Dashboard

```mermaid
flowchart LR
    B[Browser: single-page app] -->|JSON over HTTP| S[web.server]
    S --> A[web.api]
    A --> E[engine, compile, solve, kernel]
    A --> X[explain]
    A --> V[verify, oracle, bench, elasticity]
    A --> J[web.jobs: background jobs]
    J --> P[batch.stream_file: process pool]
    A --> D[docs, bench results, sample data]
```

The browser holds no pricing logic. A page sends a term sheet and a quote, and the server returns the record, the cash-flow ladder, the schedule, option yields, the chart points and the receipt. Long work returns a job id that the page polls every 250 to 500 ms for progress and the final result.

## Batch data flow

```mermaid
sequenceDiagram
    participant Main as batch.price_file
    participant Pool as ProcessPoolExecutor
    participant W as run_chunk (worker)
    Main->>Main: read lines, split into chunks of 4096
    Main->>Pool: map(run_chunk, jobs)
    Pool->>W: ChunkJob(parser, lines, first_row, curve)
    W->>W: parse rows, build skeletons, build block
    W->>W: solve, price, aggregate options
    W-->>Pool: Results (arrays and messages)
    Pool-->>Main: results in submission order
    Main->>Main: Results.concat, digest
```

## Key structures

| Structure | Where | Contents |
|---|---|---|
| `SkeletonKey` | `compile.py` | Hashable tuple of everything that fixes dates and the principal profile. |
| `Skeleton` | `compile.py` | Grid, accrual and payment dates, year fractions, principal profile, prefix sums, ICMA reference periods. Independent of coupon rate, face and settlement. |
| `RowSpec` | `compile.py` | A skeleton plus coupon, redemption, settlement date and an optional option-exercise scenario. |
| `Block` | `compile.py` | Matrices of shape (W, R): `amt`, `x`, `pay`, plus per-row vectors. W is the longest bond in the block. Padding is exact zero. |
| `PriceResult` | `kernel.py` | Present value, first and second derivative and error bound. |
| `Results` | `engine.py` | Columnar results, one entry per input row, with a status and a message per row. |

## Design points

**Two-level compilation.** Date generation is the slowest step in Python. A skeleton depends only on conventions and dates, so bonds that share them share one skeleton (`lru_cache` on `build_skeleton`). Coupon rate, face and redemption are applied later by vectorized arithmetic.

**Rows are independent.** Every operation on a block is elementwise across rows, or a fixed-order loop over cash-flow columns. A bond's output therefore does not depend on its batch mates, on the padded width, or on the chunk size. Tests I6 and I14 check this by comparing bytes.

**Exact padding.** Padded cells hold zero amounts. Adding an exact zero does not change a Neumaier sum, so the padded width has no effect. The error bound counts only non-zero terms for the same reason.

**Errors are data.** Invalid rows, unpriceable rows and solver failures become result rows with a status and a message. A bad row never stops a batch.

**Verification code lives in the package.** `oracle.py`, `synth.py` and `verify.py` ship with the engine so that `isobar verify` works in the runtime image. QuantLib is used only by tests and by the optional benchmark baseline. The engine does not import it.

## Process model

`batch.price_lines` splits input into fixed-size chunks and sends each chunk to a worker process. Workers parse, compile and price their own chunk and return arrays. The parent joins the results in input order. With one worker the same chunks are processed in the parent process. `batch.stream_file`, which the `batch` command uses, does the same without holding all rows: it reads lines lazily, keeps at most three chunks per worker in flight and writes each chunk as it completes (D-11).

## Known limitations

- Isobar is a library and a command-line tool. It has no network interface.
- Calendars are data files supplied by the user. No national holiday calendar is shipped (see D-06 in `DECISIONS.md`).
- Option exercise dates must be coupon dates (D-07).
- Floating-rate coupons are not supported.
