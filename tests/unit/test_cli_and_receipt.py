"""Command-line interface and receipt tests."""

from __future__ import annotations

import json
import re
from pathlib import Path

import orjson
import pytest

from isobar.cli import CSV_COLUMNS, main

DATA = Path(__file__).resolve().parents[2] / "data"


def test_price_prints_summary_and_writes_receipt(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    html = tmp_path / "sub" / "receipt.html"
    code = main(["price", str(DATA / "sample_bond.json"), "--html", str(html)])
    out = capsys.readouterr().out
    assert code == 0
    assert "clean price" in out and "receipt hash" in out
    text = html.read_text(encoding="utf-8")
    assert "<script" not in text.lower() and "http://" not in text.replace("http://www.w3.org/2000/svg", "")
    assert "<svg" in text and "Receipt hash" in text
    digest = re.search(r"<code>([0-9a-f]{64})</code>", text)
    assert digest and digest.group(1) in out


def test_price_receipt_hash_is_stable(capsys: pytest.CaptureFixture[str]) -> None:
    main(["price", str(DATA / "sample_bond.json"), "--json"])
    first = json.loads(capsys.readouterr().out)
    main(["price", str(DATA / "sample_bond.json"), "--json"])
    second = json.loads(capsys.readouterr().out)
    assert first["receipt_hash"] == second["receipt_hash"]
    assert first["yield_to_worst"] is not None and first["status"] == "ok"


def test_price_command_line_quote_overrides_file(capsys: pytest.CaptureFixture[str]) -> None:
    main(["price", str(DATA / "sample_bond.json"), "--yield", "0.05", "--json"])
    rec = json.loads(capsys.readouterr().out)
    assert rec["yield"] == pytest.approx(0.05)


def test_price_with_curve_reports_z_spread(capsys: pytest.CaptureFixture[str]) -> None:
    main(["price", str(DATA / "sample_bond.json"), "--curve", str(DATA / "sample_curve.csv"), "--json"])
    rec = json.loads(capsys.readouterr().out)
    assert rec["z_spread"] is not None


def test_price_missing_quote_is_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    f = tmp_path / "t.json"
    f.write_text(
        json.dumps(
            {
                "coupon_rate": 0.05,
                "day_count": "30/360",
                "issue_date": "2024-01-01",
                "maturity_date": "2030-01-01",
            }
        )
    )
    assert main(["price", str(f)]) == 2
    assert "input error" in capsys.readouterr().err


def test_missing_file_is_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["price", "does_not_exist.json", "--yield", "0.05"]) == 2
    assert "not found" in capsys.readouterr().err


def test_batch_jsonl_and_csv_outputs(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out_json = tmp_path / "a" / "r.jsonl"
    out_csv = tmp_path / "r.csv"
    assert (
        main(["batch", str(DATA / "sample_termsheets.jsonl"), "--out", str(out_json), "--chunk", "50"]) == 0
    )
    assert main(["batch", str(DATA / "sample_termsheets.jsonl"), "--out", str(out_csv)]) == 0
    text = capsys.readouterr().out
    assert "rows 400" in text and "output digest" in text
    records = [orjson.loads(line) for line in out_json.read_bytes().splitlines()]
    assert len(records) == 400
    assert {r["status"] for r in records} == {"ok", "error"}
    bad = [r for r in records if r["status"] == "error"]
    assert all(r["message"] and "clean_price" not in r for r in bad)
    header = out_csv.read_text(encoding="utf-8").splitlines()[0].split(",")
    assert tuple(header) == CSV_COLUMNS
    assert len(out_csv.read_text(encoding="utf-8").splitlines()) == 401
    assert (
        "NaN" not in out_csv.read_text(encoding="utf-8") and "nan" not in out_json.read_text("utf-8").lower()
    )


def test_batch_digest_independent_of_workers_and_chunk(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    digests = []
    for workers, chunk in ((1, 4096), (2, 37)):
        main(
            [
                "batch",
                str(DATA / "sample_termsheets.jsonl"),
                "--out",
                str(tmp_path / "o.jsonl"),
                "--workers",
                str(workers),
                "--chunk",
                str(chunk),
            ]
        )
        line = next(ln for ln in capsys.readouterr().out.splitlines() if ln.startswith("output digest"))
        digests.append(line)
    assert digests[0] == digests[1]


def test_batch_csv_input_with_aliases_and_percent(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    src = tmp_path / "in.csv"
    src.write_text(
        "ISIN,Coupon,Freq,DCC,Issue,Maturity,Settle,YTM,Remarks\n"
        "X1,7.0,2,30/360,2024-01-15,2034-01-15,2025-04-02,6.5,hello\n"
        "X2,7.0,2,30/360,2024-01-15,2034-01-15,2025-04-02,,missing quote\n"
    )
    out = tmp_path / "o.jsonl"
    assert main(["batch", str(src), "--out", str(out), "--rates-percent"]) == 0
    text = capsys.readouterr().out
    assert "priced 1, errors 1" in text and "ignored columns: Remarks" in text
    recs = [orjson.loads(line) for line in out.read_bytes().splitlines()]
    assert recs[0]["status"] == "ok" and recs[0]["yield"] == pytest.approx(0.065)
    assert recs[1]["status"] == "error" and recs[1]["row"] == 3


def test_batch_percent_values_without_flag_are_rejected_per_row(tmp_path: Path) -> None:
    src = tmp_path / "in.csv"
    src.write_text(
        "isin,coupon,day_count,issue,maturity,settle,ytm\nX,7.0,30/360,2024-01-15,2034-01-15,2025-04-02,0.065\n"
    )
    out = tmp_path / "o.jsonl"
    assert main(["batch", str(src), "--out", str(out)]) == 0
    rec = orjson.loads(out.read_bytes().splitlines()[0])
    assert rec["status"] == "error" and "percentage" in rec["message"]


def test_schema_and_elasticity_commands(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "schema.json"
    assert main(["schema", "--out", str(out)]) == 0
    schema = json.loads(out.read_text())
    assert "termsheet" in schema and "day_count" in schema["accepted_column_names"]
    capsys.readouterr()
    assert main(["elasticity", str(DATA / "sample_demand.csv"), "--bootstrap", "100"]) == 0
    text = capsys.readouterr().out
    assert "statistical estimate" in text and "interval" in text


def test_verify_quick_passes(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["verify", "--bound-comparisons", "600"]) == 0
    assert "all checks passed" in capsys.readouterr().out
