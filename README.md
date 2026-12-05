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

The run takes about {{DEMO_SECONDS}} seconds after the image is built. It prints the results of five steps and writes `out/receipt.html`, `out/sample_results.jsonl` and `out/bench_quick.md`.

### Expected output

```text
{{DEMO_OUTPUT}}
```

Timings and throughput depend on the machine.

### Without Docker

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"      # Windows: .venv/Scripts/python.exe
python -m isobar demo
```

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

Other commands: `verify`, `bench`, `elasticity`, `schema`. The Python API is described in `docs/API_DOCUMENTATION.md`.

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
tests/                        unit, invariant, oracle, conformance and stress tests
data/                         sample bond, term sheets, curve, demand data, calendars, JSON Schema
bench/                        benchmark and validation results
scripts/                      sample data and validation scripts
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

- Calendars are data files. Only `weekends`, `none` and a fictional `sample_holidays` file are shipped, so real holiday calendars must be supplied.
- Option exercise dates must be coupon dates. Floating-rate bonds are not supported.
- 30/360 day counts with business-day adjusted payment dates match QuantLib on at least 95% of random bonds, not all (R-02).
- The demand-elasticity output is a statistical estimate with a confidence interval. It is separate from the error-bounded prices.
- The GitHub Actions workflow in `.github/workflows/ci.yml` has not been run from this environment.
