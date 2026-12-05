# Isobar

Isobar is a bond pricing engine. It takes a term sheet and a market quote (a yield, a clean or dirty price, or a spread over a discount curve) and returns clean price, accrued interest, dirty price, yield, duration, convexity, DV01, price-yield elasticity, and for callable and puttable bonds the yield-to-worst and yield-to-best. Every price carries a bound on its numerical error.

The engine is written for three properties:

- **Convention accuracy.** Day counts, business-day rules, stubs, ex-coupon periods, amortization and step-up coupons match QuantLib to 1e-9, with one documented exception (see `docs/BUGS_AND_ISSUES.md`, R-02).
- **Determinism.** The same input gives the same output bytes on any worker count, any batch composition, and on Windows and Linux. The output digest is printed by `isobar batch`.
- **Checked error.** The reported bound is compared against a 120-bit reference on millions of random bonds (`docs/TESTING_STRATEGY.md`).

This repository is the submission for Problem 1 (High-Precision Bond Pricing Engine) of the Yubi Engineering Campus Challenge. See `SUBMISSION.md` for the write-up.

## Run it

One command builds the container and runs the sample workload:

```bash
make run
```

Without `make`:

```bash
docker build --target runtime -t isobar .
docker run --rm -v "$PWD/out:/out" isobar
```

The run takes about a minute after the image is built. It prints the results of five steps and writes `out/receipt.html`, `out/sample_results.jsonl` and `out/bench_quick.md`.

### Expected output

```text
== 1. Verification ==
PASS  determinism across worker counts (I6): 1200 bonds, workers [1, 2, 4], digest 008c819f7d640e66
PASS  batch composition independence (I14): 43 bonds compared alone and in a batch of 300, 0 differences
PASS  accounting identities and solver round trip (I1, I2, I5): max |clean+accrued-dirty| 1.4e-14, monotone True, max yield round-trip error 5.9e-14
PASS  error bound against the oracle (I8): 6000 comparisons, 0 violations, error/bound max 0.240, p99 0.143, median 0.021

== 2. One bond, price receipt ==
SAMPLE-LONG-FIRST-STUB: clean 104.350000, yield 6.569320%, yield to worst 6.090818% on 2029-08-16, Z-spread 162.38 bp
error bound 2.18e-13, receipt hash fceede43a2549181
written /out/receipt.html

== 3. Batch of sample term sheets ==
workers 1: 400 rows, 398 priced, 2 rejected, 356 rows/s, digest 188023611434fb89
workers 8: 400 rows, 398 priced, 2 rejected, 268 rows/s, digest 188023611434fb89
identical output for all worker counts: True
written /out/sample_results.jsonl

== 4. Demand elasticity (statistical estimate) ==
elasticity -1.349, 95% interval [-1.787, -0.919] from 240 samples

== 5. Benchmark (quick) ==
| Reprice at new yields, price and error bound (cached schedules) | 63,680 [34,909, 78,552] |
| Reprice, price only, no error bound | 169,678 [163,061, 171,496] |
| Reprice with duration and convexity (order-2 jets) | 59,600 [40,396, 63,439] |
| 1 | 5,048 [4,582, 5,515] | 1.00x | `ed1273fa04cd4901` |
| p50 | p95 | p99 | p99.9 |
written /out/bench_quick.md

To explore every feature in a browser, run: make ui   (then open http://localhost:8765)

Total time 68.4 s. All checks passed.
```

Timings and throughput depend on the machine.

### Without Docker

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"      # Windows: .venv/Scripts/python.exe
python -m isobar demo
```

## Explore it in a browser

The dashboard shows every feature with live results. It runs the same engine as the command line.

```bash
make ui                                   # container, then open http://localhost:8765
python -m isobar serve --open             # local Python
docker run --rm -p 8765:8765 isobar serve --host 0.0.0.0
```

![Overview with a live price-yield curve and the error-bound gauge](docs/images/dashboard-overview.png)

| Page | What you can do |
|---|---|
| Overview | See the sample bond priced live, with its price-yield curve and the guaranteed numerical error. |
| Price a bond | Enter any term sheet or load an example. See the price, a five-step account of how it was reached, cash flows, the schedule with moved dates marked, a sensitivity slider, yields to call and put, the discount curve and the certificate with a receipt you can download. |
| Batch | Price a sample file, generated bonds or your own upload. See distributions, rejected rows with reasons, a sortable and filterable table, downloads and a check that worker count does not change the output. |
| Verify | Run the self-checks live and see the error bound tested against a 120-bit reference, plus the stored large run and the QuantLib schedule matrix. |
| Benchmarks | Read the stored measurements or run a quick benchmark on your machine. |
| Elasticity | Estimate demand elasticity with a bootstrap interval from generated or uploaded data. |
| Conventions | Compare day counts and see how business-day rules move a date on a calendar. |
| Documents | Read the project documents in place. |

![Price page with the five-step account and the error-bound gauge](docs/images/dashboard-price.png)

![Batch distributions](docs/images/dashboard-batch.png)

The pages are responsive. On a phone the navigation moves to a bottom bar and charts redraw at the screen width.

![Price results on a phone](docs/images/dashboard-mobile.png)

The server listens on localhost by default and loads nothing from the internet. The pages and the HTTP API are described in `docs/API_DOCUMENTATION.md`.

## Use it

Price one bond and write a receipt:

```bash
python -m isobar price data/sample_bond.json --html out/receipt.html
python -m isobar price data/sample_bond.json --yield 0.065 --settle 2026-03-04 --json
python -m isobar price data/sample_bond.json --curve data/sample_curve.csv     # adds the Z-spread
```

Price a file of bonds (JSONL or CSV, flexible column names):

```bash
python -m isobar batch data/sample_termsheets.jsonl --out out/results.jsonl --workers 4
python -m isobar batch bonds.csv --out out/results.csv --rates-percent --date-format %d/%m/%Y
```

Other commands: `verify`, `bench`, `elasticity`, `schema`, `serve`. The Python API is described in `docs/API_DOCUMENTATION.md`.

A term sheet is a JSON object. A minimal one:

```json
{
  "id": "EXAMPLE",
  "coupon_rate": 0.07,
  "frequency": 2,
  "day_count": "ACT/ACT ISDA",
  "issue_date": "2024-01-15",
  "maturity_date": "2034-01-15",
  "settlement_date": "2025-04-02",
  "yield": 0.065
}
```

All fields and rules are in `docs/DATABASE_SCHEMA.md`.

## Test it

```bash
make test                      # the test suite in the container
python -m pytest -m "not slow" # locally
python -m isobar verify        # self-check: determinism, identities, error bound
```

The test strategy, the mapping from invariants to tests and the validation results are in `docs/TESTING_STRATEGY.md`.

## How it works

```mermaid
flowchart LR
    F[JSONL or CSV] --> A[adapters]
    A --> C[compile<br/>cached date skeletons]
    C --> B[padded blocks]
    B --> S[solver]
    B --> K[kernel<br/>jets and error bound]
    S --> K
    K --> R[results, receipt]
```

- Conventions are data in the term sheet. The compiler turns them into a dated cash-flow skeleton that is cached by conventions and dates.
- Blocks hold many bonds as padded matrices. All arithmetic is elementwise across bonds or a fixed-order loop over cash-flow columns, so a bond's result does not depend on its batch mates.
- `exp` and `log1p` are built from exactly rounded IEEE-754 operations (`src/isobar/detmath.py`), which is what makes results identical across platforms.
- Sensitivities come from second-order forward-mode derivatives through the same kernel.
- Each price carries an a-priori error bound, validated against an arbitrary-precision oracle.

More detail: `docs/ARCHITECTURE.md` and `docs/SYSTEM_DESIGN.md`.

## Repository layout

```text
Dockerfile, Makefile          container build and tasks
requirements.lock             hash-pinned runtime dependencies
requirements-dev.lock         hash-pinned development dependencies
src/isobar/                   the engine
src/isobar/web/               the dashboard: server, API, jobs and the static front end
tests/                        unit, invariant, oracle, conformance and stress tests
data/                         sample bond, term sheets, curve, demand data, calendars, JSON Schema
bench/                        benchmark and validation results
scripts/                      sample data, validation, stress and browser-check scripts
docs/                         project documentation
```

## Documentation

| Document | Content |
|---|---|
| `docs/PROJECT_OVERVIEW.md` | Problem, scope and the interpretation of price elasticity. |
| `docs/REQUIREMENTS.md` | Requirement IDs, invariants and their status. |
| `docs/ARCHITECTURE.md`, `docs/SYSTEM_DESIGN.md` | Modules, data flow, algorithms and conventions. |
| `docs/DATABASE_SCHEMA.md` | Input, calendar, curve and output formats. |
| `docs/API_DOCUMENTATION.md` | Command line and Python API. |
| `docs/TECH_STACK.md`, `docs/DECISIONS.md` | Technology choices and design decisions. |
| `docs/TESTING_STRATEGY.md`, `docs/BUGS_AND_ISSUES.md` | Verification and the defects found. |
| `docs/DEVELOPMENT_GUIDELINES.md` | Setup, rules for the pricing path, workflow. |
| `docs/IMPLEMENTATION_PLAN.md`, `docs/TASK_TRACKER.md`, `docs/CHANGELOG.md` | Plan, progress and history. |

## Limitations

- Throughput is modest for Python: about 110,000 bonds/s for repricing with cached schedules and 15,000 bonds/s from JSON files (`bench/results.md`). Parsing and block building dominate.
- Calendars are data files. Only `weekends`, `none` and a fictional `sample_holidays` file are shipped, so real holiday calendars must be supplied.
- Option exercise dates must be coupon dates. Floating-rate bonds are not supported.
- 30/360 day counts with business-day adjusted payment dates match QuantLib on at least 95% of random bonds, not all (R-02).
- The demand-elasticity output is a statistical estimate with a confidence interval. It is separate from the error-bounded prices.
- The dashboard uses Python's threading HTTP server. It is meant for one local user or a few reviewers, not for the public internet, and keeps only the last 12 job results in memory.
- The GitHub Actions workflow in `.github/workflows/ci.yml` has not been run from this environment.
