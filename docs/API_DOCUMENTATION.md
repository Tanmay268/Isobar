# Interfaces

Isobar has a command-line interface and a Python API. It has no HTTP API. Input and output formats are in `DATABASE_SCHEMA.md`.

## Command line

Run with `python -m isobar <command>` or, after installation, `isobar <command>`. In the container the entry point is the same.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Success. |
| 1 | An engine error (for example a pricing failure for a single bond) or a failed verification check. |
| 2 | Invalid input or a missing file. The message names the row and field where known. |

### `price`

Prices one bond.

```text
isobar price FILE [--settle DATE | --trade DATE] [--yield Y | --clean P | --dirty P | --spread S]
                  [--curve FILE] [--as-of DATE] [--rates-percent] [--html PATH] [--json]
```

`FILE` is a JSON term sheet, with or without a quote. Command-line quote options replace the quote in the file.

```bash
python -m isobar price data/sample_bond.json --html out/receipt.html
python -m isobar price data/sample_bond.json --yield 0.0650 --settle 2026-03-04 --json
```

### `batch`

Prices a JSONL or CSV file and writes JSONL or CSV, chosen by the extension of `--out`.

| Option | Default | Meaning |
|---|---|---|
| `--out PATH` | required | Output file. Parent directories are created. |
| `--workers N` | 1 | Worker processes. The output is identical for every value. |
| `--chunk N` | 4096 | Rows per chunk. The output does not depend on it. |
| `--date-format F` | ISO | `strptime` format for dates in the input. |
| `--rates-percent` | off | Read rates as percentages. |
| `--curve FILE`, `--as-of DATE` | none | Discount curve for spread quotes and Z-spread output. |

The command prints row counts, rows per second and the SHA-256 digest of the output arrays.

### `verify`

Runs the self-verification checks and exits with 1 if any fails. `--deep` runs larger checks. `--workers N` sets the processes for the oracle comparison. `--bound-comparisons N` overrides the number of oracle comparisons. The quick run covers determinism across worker counts (I6), batch independence (I14), accounting identities and solver round trip (I1, I2, I5) and the error bound against the oracle (I8).

### `bench`

Measures throughput by stage, end-to-end rates with a warm and a cold schedule cache, worker scaling, single-bond latency percentiles, the cost of certification and the baselines. `--quick` uses small sizes. `--out PATH` writes the Markdown report.

### `elasticity`

```text
isobar elasticity FILE [--bootstrap N] [--seed S] [--confidence C]
```

Estimates demand elasticity from a price and quantity CSV and prints the estimate with its bootstrap interval. The output is labeled as a statistical estimate.

### `schema`

Prints the JSON Schema of the term sheet and quote, with the accepted column names. `--out PATH` writes it to a file.

### `demo`

Runs the sample workload used by `make run`: verification, one receipt, a batch of `data/sample_termsheets.jsonl` with one and several workers, an elasticity estimate and a quick benchmark. Output files go to `--out-dir`.

### `serve`

```text
isobar serve [--host 127.0.0.1] [--port 8765] [--open]
```

Starts the dashboard. In a container use `--host 0.0.0.0` and publish the port: `docker run --rm -p 8765:8765 isobar serve --host 0.0.0.0`. With the default host the server answers only requests addressed to localhost.

## Dashboard HTTP API

All bodies are JSON. Errors have the form `{"error": {"message": "...", "field": "..."}}` with status 400 (malformed request), 404, 413 (body above 64 MB, set with `ISOBAR_MAX_BODY_MB`), 421 (wrong Host) or 422 (invalid input, `field` names the form field).

| Method and path | Purpose |
|---|---|
| `GET /api/meta` | Engine version, platform, choices for the forms, ready-made example bonds. |
| `POST /api/price` | Price one bond. Returns the record, receipt hash, cash-flow ladder, schedule, option yields, chart points, curve and receipt HTML. |
| `POST /api/schedule` | Compile a term sheet and return its schedule. |
| `POST /api/daycount` | Days and year fractions between two dates under every convention. |
| `POST /api/calendar` | How each business-day rule moves a date, and the days around it. |
| `POST /api/batch` | Start a batch job from a sample, generated bonds or uploaded text. Returns a job id. |
| `GET /api/jobs/{id}` | Status, progress and result of a job. |
| `GET /api/jobs/{id}/rows` | One page of batch results. Query: `offset`, `limit` (at most 200), `sort`, `dir`, `status`, `q`. |
| `GET /api/jobs/{id}/download?format=csv\|jsonl` | The full batch output. |
| `POST /api/determinism` | Price a file with several worker counts and chunk sizes and compare the digests. |
| `POST /api/verify` | Start the verification checks as a job. |
| `POST /api/bench` | Start a quick benchmark as a job. |
| `POST /api/elasticity` | Estimate demand elasticity from generated data or CSV text. |
| `GET /api/reports` | Stored results: bound validation, stress run, benchmark, conformance matrix. |
| `GET /api/docs`, `GET /api/docs/{name}` | The project documents. Only known names are served. |
| `GET /api/samples/{name}` | Bundled sample files: `curve`, `demand`, `termsheets.jsonl`, `bonds.csv`. |

Job results are kept in memory for the last 12 jobs.

## Python API

### Pricing

```python
from isobar.adapters import RowParser
from isobar.engine import price_requests, results_to_records
from isobar.termsheet import PricingRequest, Quote, TermSheet

ts = TermSheet(coupon_rate=0.07, frequency=2, day_count="ACT/ACT ISDA",
               issue_date="2024-01-15", maturity_date="2034-01-15")
req = PricingRequest(termsheet=ts, quote=Quote(settlement_date="2025-04-02", **{"yield": 0.065}))
results = price_requests([req])
record = results_to_records(results)[0]
```

| Function | Signature | Notes |
|---|---|---|
| `engine.price_requests` | `(requests, curve=None) -> Results` | Accepts `PricingRequest` and `InputError` items. Never raises for a bad row. |
| `engine.results_to_records` | `(results) -> list[dict]` | JSON-ready records. The `row` field counts non-empty input lines, including the CSV header. |
| `batch.stream_file` | `(path, out_path, curve, workers, chunk, percent, date_format) -> BatchSummary` | Bounded memory. Writes JSONL or CSV in input order and returns counts and the digest. |
| `batch.price_file` | `(path, curve, workers, chunk, percent, date_format) -> (Results, ignored_columns)` | |
| `batch.price_lines` | `(parser, lines, first_row, curve, workers, chunk) -> Results` | |
| `receipt.build_receipt` | `(request, curve=None) -> Receipt` | Raises `PricingError` if the row cannot be priced. |
| `receipt.render_html` | `(receipt) -> str` | One self-contained page. |
| `elasticity.estimate_demand_elasticity` | `(price, quantity, n_bootstrap, confidence, seed) -> ElasticityResult` | |
| `verify.validate_bound` | `(n_comparisons, seed, workers, per_bond, chunk_bonds) -> BoundReport` | |

### Results

`Results` holds one entry per input row: `status` (0 ok, 1 invalid input, 2 not priceable), `solver_status`, `message`, `ids` and a dictionary `cols` of NumPy arrays. `Results.digest()` returns a SHA-256 over the engine version and every column. Two runs over the same input give the same digest on any machine and for any worker count or chunk size.

### Errors

| Exception | Raised when |
|---|---|
| `InputError` | Input is invalid. Has `row` and `field`. |
| `ScheduleError` | A valid term sheet cannot produce a consistent schedule. |
| `PricingError` | A single-bond request cannot be priced. |

## Row statuses

| Status | Message examples |
|---|---|
| `ok` | |
| `error`, input | `row 12, field 'frequency': frequency must be one of (1, 2, 4, 6, 12), got 5` |
| `error`, schedule | `first_coupon_date is not on the regular coupon grid generated from maturity` |
| `error`, pricing | `settlement is on or after the maturity payment date`, `settlement is before the issue date`, `a spread quote needs a discount curve`, `solver: no_solution` |
