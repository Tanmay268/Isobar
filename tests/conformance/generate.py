"""Schedule conformance matrix: Isobar schedules compared with QuantLib.

Run `python -m tests.conformance.generate` to rewrite tests/conformance/matrix.md.
"""

from __future__ import annotations

import datetime as dt
import itertools
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import QuantLib as ql

from isobar import dates as D
from isobar.calendars import BusinessDayConvention as B
from isobar.compile import SkeletonKey, build_skeleton, generate_grid
from isobar.daycount import DayCount
from isobar.errors import ScheduleError
from isobar.termsheet import Direction, StubRule

QL_BDC = {
    B.FOLLOWING: ql.Following,
    B.MODIFIED_FOLLOWING: ql.ModifiedFollowing,
    B.PRECEDING: ql.Preceding,
    B.MODIFIED_PRECEDING: ql.ModifiedPreceding,
    B.UNADJUSTED: ql.Unadjusted,
}
QL_CAL = {"none": ql.NullCalendar, "weekends": ql.WeekendsOnly}

CASES = ("backward_short", "backward_long_explicit", "forward_short", "first_coupon", "next_to_last")


def qdate(z: int) -> ql.Date:
    d = D.days_to_date(z)
    return ql.Date(d.day, d.month, d.year)


def zdate(d: ql.Date) -> int:
    return D.date_to_days(dt.date(d.year(), int(d.month()), d.dayOfMonth()))


@dataclass
class Row:
    freq: int
    bdc: str
    eom: bool
    calendar: str
    case: str
    total: int = 0
    passed: int = 0
    skipped: int = 0


def make_key(
    freq: int,
    bdc: B,
    eom: bool,
    cal: str,
    issue: int,
    maturity: int,
    case: str,
    first: int | None = None,
    ntl: int | None = None,
) -> SkeletonKey:
    direction = Direction.FORWARD if case == "forward_short" else Direction.BACKWARD
    return SkeletonKey(
        freq,
        DayCount.THIRTY_360_BOND,
        bdc,
        cal,
        issue,
        maturity,
        first,
        ntl,
        StubRule.SHORT,
        direction,
        eom,
        False,
        0,
        False,
        (),
        (),
        (),
    )


def ql_dates(
    freq: int,
    bdc: B,
    eom: bool,
    cal: str,
    issue: int,
    maturity: int,
    case: str,
    first: int | None,
    ntl: int | None,
    adjusted: bool,
) -> list[int]:
    rule = ql.DateGeneration.Forward if case == "forward_short" else ql.DateGeneration.Backward
    conv = QL_BDC[bdc] if adjusted else ql.Unadjusted
    sched = ql.Schedule(
        qdate(issue),
        qdate(maturity),
        ql.Period(12 // freq, ql.Months),
        QL_CAL[cal](),
        conv,
        conv,
        rule,
        eom,
        qdate(first) if first else ql.Date(),
        qdate(ntl) if ntl else ql.Date(),
    )
    return [zdate(d) for d in sched]


def run_cell(freq: int, bdc: B, eom: bool, cal: str, case: str, rng: np.random.Generator, trials: int) -> Row:
    row = Row(freq, bdc.value, eom, cal, case)
    if eom and cal != "none":
        # QuantLib applies the end-of-month rule to the last business day. Isobar applies it to the
        # last calendar day and then adjusts. The two agree only on the null calendar.
        row.skipped = trials
        return row
    for _ in range(trials):
        issue = int(rng.integers(D.iso_to_days("2010-01-01"), D.iso_to_days("2035-12-31")))
        years = int(rng.integers(1, 12))
        maturity = int(D.add_months(issue, 12 * years + int(rng.integers(0, 12))))
        if eom and rng.random() < 0.6:
            maturity = int(D.end_of_month(maturity))
        if D.days_to_iso(maturity) <= D.days_to_iso(issue):
            continue
        first = ntl = None
        try:
            base = generate_grid(make_key(freq, bdc, eom, cal, issue, maturity, "backward_short"))[0]
            if case == "backward_long_explicit" and len(base) > 3:
                first = base[2]
            elif case == "first_coupon" and len(base) > 3:
                first = base[1]
            elif case == "next_to_last":
                fwd = generate_grid(make_key(freq, bdc, eom, cal, issue, maturity, "forward_short"))[0]
                if len(fwd) > 3:
                    ntl = fwd[-2]
            elif case in ("backward_long_explicit", "first_coupon", "next_to_last"):
                row.skipped += 1
                continue
            if case == "backward_long_explicit" and first is None:
                row.skipped += 1
                continue
            key = make_key(freq, bdc, eom, cal, issue, maturity, case, first, ntl)
            mine = generate_grid(key)[0]
            sk = build_skeleton(key)
        except ScheduleError:
            # A schedule error on a valid input is a failure, never a skip.
            row.total += 1
            continue
        want_grid = ql_dates(freq, bdc, eom, cal, issue, maturity, case, first, ntl, adjusted=False)
        want_pay = ql_dates(freq, bdc, eom, cal, issue, maturity, case, first, ntl, adjusted=True)
        row.total += 1
        if mine == want_grid and sk.pay.tolist() == want_pay[1:]:
            row.passed += 1
    return row


def run_matrix(trials: int = 40, seed: int = 2026) -> list[Row]:
    rng = np.random.default_rng(seed)
    rows = []
    for freq, bdc, eom, cal, case in itertools.product(
        (1, 2, 4, 12), list(B), (False, True), ("none", "weekends"), CASES
    ):
        rows.append(run_cell(freq, bdc, eom, cal, case, rng, trials))
    return rows


def render(rows: list[Row]) -> str:
    by_case: dict[str, list[Row]] = defaultdict(list)
    for r in rows:
        by_case[r.case].append(r)
    lines = [
        "# Schedule conformance matrix",
        "",
        "Generated by `python -m tests.conformance.generate`. Each cell compares the unadjusted coupon",
        "grid and the adjusted payment dates of Isobar with a QuantLib `Schedule` built with the same",
        "inputs. Cells with `eom = true` on the weekends calendar are not compared (see below).",
        "",
        "| Case | Compared | Passed | Failed | Not compared |",
        "|---|---|---|---|---|",
    ]
    for case in CASES:
        rs = by_case[case]
        total = sum(r.total for r in rs)
        passed = sum(r.passed for r in rs)
        skipped = sum(r.skipped for r in rs)
        lines.append(f"| {case} | {total} | {passed} | {total - passed} | {skipped} |")
    all_total = sum(r.total for r in rows)
    all_pass = sum(r.passed for r in rows)
    lines += [
        "",
        f"Total compared: {all_total}. Passed: {all_pass}. Failed: {all_total - all_pass}.",
        "",
        "## Failing cells",
        "",
    ]
    failing = [r for r in rows if r.total != r.passed]
    if not failing:
        lines.append("None.")
    else:
        lines += [
            "| Frequency | Business-day rule | EOM | Calendar | Case | Failed / compared |",
            "|---|---|---|---|---|---|",
        ]
        for r in failing:
            lines.append(
                f"| {r.freq} | {r.bdc} | {r.eom} | {r.calendar} | {r.case} | "
                f"{r.total - r.passed} / {r.total} |"
            )
    lines += [
        "",
        "## Known differences from QuantLib",
        "",
        "- End-of-month rule: QuantLib uses the last business day of the month. Isobar uses the last",
        "  calendar day and then applies the business-day convention. These agree on the null calendar.",
        "  Cells that use the end-of-month rule on a calendar with weekends are listed as not compared.",
        "",
    ]
    return "\n".join(lines)


if __name__ == "__main__":
    out = Path(__file__).with_name("matrix.md")
    rows_ = run_matrix()
    out.write_text(render(rows_), encoding="utf-8")
    print(out)
    sys.exit(0 if all(r.total == r.passed for r in rows_) else 1)
