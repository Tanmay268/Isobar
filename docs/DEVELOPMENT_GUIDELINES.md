# Development guidelines

## Setup

The project targets Python 3.12. The commands below use `uv`, but any virtual environment works.

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ".[dev]"
```

On Windows the interpreter is `.venv/Scripts/python.exe`. `make` is not required: every Makefile target is a short command that can be run directly.

## Everyday commands

| Task | Command |
|---|---|
| Fast tests | `python -m pytest -m "not slow"` |
| All tests, including the long ones | `python -m pytest` |
| Lint | `python -m ruff check src tests scripts` |
| Format | `python -m ruff format src tests scripts` |
| Type check | `python -m mypy src` |
| Sample workload | `python -m isobar demo` |
| Container run | `make run` |
| Tests in a container | `make test` |

Long tests carry the `slow` marker. They include one million date pairs per day count against QuantLib and two million oracle comparisons.

## Rules for the pricing path

These rules keep results identical on every machine. Details are in `SYSTEM_DESIGN.md`, section 9, and `DECISIONS.md`, D-03.

1. Do not call `np.exp`, `np.log`, `np.power`, `np.sum` or `math.pow` in code that produces prices or sensitivities. Use `detmath` and `certify.neumaier_sum` or `certify.sequential_sum`.
2. Do not use `np.interp`, `np.polyval`, matrix products or any other routine whose internal order of operations is not fixed by the code you read.
3. Every operation on a block must be elementwise across rows. A reduction over rows is not allowed. A reduction over cash-flow columns must be a loop in fixed column order.
4. Padding must be exact zero and must not change any result. Do not use the padded width in a formula.
5. Do not iterate over a `set` or rely on dictionary order to decide a numeric result.
6. A new feature must come with a byte-level check: add it to `tests/invariants/test_determinism.py` if it changes what a row contains.

## Adding a convention

| Change | Where |
|---|---|
| New day count | Add a member to `DayCount`, a case in `day_count` and `year_fraction`, an alias in `_ALIASES`, a QuantLib counter in `tests/oracle/ql_ref.py`, and a case in `oracle.year_fraction`. |
| New business-day rule | Add a member to `BusinessDayConvention` and a branch in `Calendar.adjust`. Add it to the QuantLib table in `tests/unit/test_calendars.py`. |
| New calendar | Add a JSON file to `data/calendars`. No code change. |
| New schedule rule | Change `generate_grid` and add a case to `tests/conformance/generate.py`. |
| New input column name | Add it to `adapters._ALIASES`. |

## Dashboard

- Run it with `python -m isobar serve --open`. Static files are read on every request, so a reload shows front-end changes. Restart the server after changing Python code.
- The front end has no build step and no dependency. Do not add a CDN link, a web font or a package. The test `test_front_end_loads_nothing_from_the_internet` fails if one appears.
- Build DOM nodes with `h()` and `s()` in `static/js/dom.js`. Do not use `innerHTML`.
- Pricing logic belongs in the Python engine. A page may format and chart what the API returns and nothing more.
- Charts redraw at the width of their container (`fit` in `charts.js`) so text stays readable on phones.
- Check a UI change at 390 and 1280 pixels with `python scripts/ui_check.py` (needs `pip install playwright` and Edge or Chromium).

## Tests

Every change that affects a number needs a test that checks the number against an independent source: QuantLib for conventions, the mpmath oracle for numerical error, or a closed form. A tolerance must not be raised to make a test pass. If a comparison fails, find the cause and record it in `BUGS_AND_ISSUES.md`.

Property tests draw bonds from `isobar.synth`. Use a fixed seed so a failure can be reproduced.

## Style

- `ruff` and `mypy --strict` must pass. Line length is 110.
- Public functions have type hints and a one-line docstring that states what the function returns or does.
- Errors that a user can cause raise `InputError` with the row and field. Do not raise bare `ValueError` from user-facing code.
- Prefer small pure functions. Keep I/O in `adapters.py`, `batch.py`, `cli.py` and `receipt.py`.

## Git workflow

- One commit per phase or logical change, on `main`, pushed to the remote.
- Commit messages have a short subject line and a body that says what changed and why.
- Update `TASK_TRACKER.md` and `CHANGELOG.md` in the same commit as the code.
- Do not commit generated output (`out/`, `*.log`) or the virtual environment.
- Do not push commits after the submission deadline. The evaluated commit is the one recorded in `SUBMISSION.md`.

## Documentation

All documents follow the writing standards of the project: plain technical English, active voice, no em dashes, no decorative symbols, sentence-case headings, tables for structured data and Mermaid for diagrams. Document only what exists or is planned. Keep names, file paths and numbers consistent with the code and with the other documents.
