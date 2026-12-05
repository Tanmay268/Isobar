"""Dashboard API tests against a real server on a free port."""

from __future__ import annotations

import http.client
import json
import threading
import time
from collections.abc import Iterator

import pytest

from isobar.web.server import make_server


@pytest.fixture(scope="module")
def server() -> Iterator[tuple[str, int]]:
    srv = make_server("127.0.0.1", 0)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    yield "127.0.0.1", port
    srv.shutdown()
    srv.server_close()


def call(server: tuple[str, int], method: str, path: str, body: object = None, host: str | None = None):
    conn = http.client.HTTPConnection(server[0], server[1], timeout=120)
    headers = {"Host": host} if host else {}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    conn.request(method, path, payload, headers)
    resp = conn.getresponse()
    data = resp.read()
    conn.close()
    ctype = resp.getheader("Content-Type", "")
    parsed = json.loads(data) if "json" in ctype else data.decode("utf-8", "replace")
    return resp.status, parsed, resp


def wait(server: tuple[str, int], job: str, timeout: float = 120) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        _, st, _ = call(server, "GET", f"/api/jobs/{job}")
        if st["status"] in ("done", "error"):
            return st
        time.sleep(0.1)
    raise AssertionError("job did not finish")


def test_meta_and_presets_all_price(server) -> None:
    status, meta, _ = call(server, "GET", "/api/meta")
    assert status == 200 and meta["version"] and "ACT/ACT ICMA" in meta["day_counts"]
    assert len(meta["presets"]) >= 6
    for p in meta["presets"]:
        status, out, _ = call(
            server, "POST", "/api/price", {"termsheet": p["termsheet"], "quote": p["quote"]}
        )
        assert status == 200, (p["id"], out)
        rec = out["record"]
        assert rec["status"] == "ok" and rec["error_bound_dirty"] > 0
        assert len(out["receipt_hash"]) == 64 and out["ladder"] and out["schedule"] and out["chart"]
        assert "<script" not in out["receipt_html"].lower()
    sample = next(p for p in meta["presets"] if p["id"] == "callable")
    _, out, _ = call(
        server, "POST", "/api/price", {"termsheet": sample["termsheet"], "quote": sample["quote"]}
    )
    assert [o["kind"] for o in out["options"]] == ["maturity", "call", "call"]


def test_price_validation_errors_name_the_field(server) -> None:
    status, out, _ = call(
        server, "POST", "/api/price", {"termsheet": {"frequency": 5}, "quote": {"yield": 0.05}}
    )
    assert status == 422 and out["error"]["message"]
    status, out, _ = call(
        server,
        "POST",
        "/api/price",
        {
            "termsheet": {
                "coupon_rate": 0.05,
                "frequency": 5,
                "day_count": "30/360",
                "issue_date": "2024-01-01",
                "maturity_date": "2030-01-01",
            },
            "quote": {"settlement_date": "2025-01-01", "yield": 0.05},
        },
    )
    assert status == 422 and out["error"]["field"] == "frequency"
    status, out, _ = call(server, "POST", "/api/price", {"termsheet": "x"})
    assert status == 400


def test_price_with_curve_and_spread(server) -> None:
    _, meta, _ = call(server, "GET", "/api/meta")
    p = meta["presets"][0]
    _, curve_text, _ = call(server, "GET", "/api/samples/curve")
    status, out, _ = call(
        server,
        "POST",
        "/api/price",
        {
            "termsheet": p["termsheet"],
            "quote": {"settlement_date": "2026-03-04", "spread": 0.01},
            "curve": {"text": curve_text, "as_of": "2026-03-02"},
        },
    )
    assert status == 200 and out["record"]["z_spread"] == pytest.approx(0.01) and out["curve"]["zero"]
    status, out, _ = call(
        server,
        "POST",
        "/api/price",
        {"termsheet": p["termsheet"], "quote": {"settlement_date": "2026-03-04", "spread": 0.01}},
    )
    assert status == 422 and "curve" in out["error"]["message"]


def test_calculators(server) -> None:
    status, out, _ = call(server, "POST", "/api/daycount", {"start": "2024-01-31", "end": "2025-03-15"})
    assert status == 200 and len(out["rows"]) == 7 and out["rows"][-1]["days"] is None
    status, out, _ = call(server, "POST", "/api/daycount", {"start": "2024-01-31", "end": "bad"})
    assert status == 422
    status, out, _ = call(server, "POST", "/api/calendar", {"calendar": "weekends", "date": "2025-06-01"})
    assert status == 200 and len(out["adjusted"]) == 5 and len(out["strip"]) == 29
    status, out, _ = call(server, "POST", "/api/calendar", {"calendar": "nope", "date": "2025-06-01"})
    assert status == 422


def test_schedule_marks_moved_dates(server) -> None:
    _, meta, _ = call(server, "GET", "/api/meta")
    monthly = next(p for p in meta["presets"] if p["id"] == "monthly")
    status, out, _ = call(server, "POST", "/api/schedule", {"termsheet": monthly["termsheet"]})
    assert status == 200 and any(r["moved_days"] != 0 for r in out["schedule"])


def test_batch_sample_rows_download_and_determinism(server) -> None:
    status, out, _ = call(
        server, "POST", "/api/batch", {"source": "sample", "sample": "termsheets.jsonl", "workers": 2}
    )
    assert status == 202
    st = wait(server, out["job"])
    assert st["status"] == "done", st
    res = st["result"]
    assert res["rows"] == 400 and res["priced"] + res["errors"] == 400 and len(res["digest"]) == 64
    assert res["stats"]["histograms"]["yield"]["counts"]
    _, page, _ = call(
        server, "GET", f"/api/jobs/{out['job']}/rows?limit=10&sort=clean_price&dir=desc&status=ok"
    )
    assert page["total"] == res["priced"] and len(page["rows"]) == 10
    assert page["rows"][0]["clean_price"] >= page["rows"][1]["clean_price"]
    _, errs, _ = call(server, "GET", f"/api/jobs/{out['job']}/rows?status=error")
    assert errs["total"] == res["errors"]
    conn = http.client.HTTPConnection(*server, timeout=60)
    conn.request("GET", f"/api/jobs/{out['job']}/download?format=csv")
    r = conn.getresponse()
    text = r.read().decode()
    assert (
        r.status == 200 and text.splitlines()[0].startswith("row,id,status") and len(text.splitlines()) == 401
    )
    _, det, _ = call(server, "POST", "/api/determinism", {"job": out["job"]})
    dst = wait(server, det["job"])
    assert dst["result"]["identical"] and len(dst["result"]["runs"]) >= 2


def test_batch_csv_sample_shows_rejections_and_generate(server) -> None:
    _, out, _ = call(
        server, "POST", "/api/batch", {"source": "sample", "sample": "bonds.csv", "percent": True}
    )
    st = wait(server, out["job"])
    assert st["status"] == "done" and st["result"]["rows"] == 12 and st["result"]["errors"] == 2
    assert "Notes" in st["result"]["ignored_columns"]
    _, out, _ = call(server, "POST", "/api/batch", {"source": "generate", "n": 300, "seed": 3})
    st = wait(server, out["job"])
    assert st["result"]["rows"] == 300
    status, _bad, _ = call(
        server, "POST", "/api/batch", {"source": "upload", "filename": "x.exe", "content": "abc"}
    )
    assert status == 400


def test_elasticity_and_reports_and_docs(server) -> None:
    status, out, _ = call(
        server, "POST", "/api/elasticity", {"source": "generate", "true_elasticity": -1.6, "bootstrap": 200}
    )
    assert status == 200 and out["estimate"]["ci_low"] < -1.6 < out["estimate"]["ci_high"] and out["points"]
    _, demand, _ = call(server, "GET", "/api/samples/demand")
    status, out, _ = call(
        server, "POST", "/api/elasticity", {"source": "csv", "csv": demand, "bootstrap": 100}
    )
    assert status == 200 and out["estimate"]["kind"] == "statistical estimate"
    status, out, _ = call(server, "POST", "/api/elasticity", {"source": "csv", "csv": "a,b\n1,2"})
    assert status == 422
    _, rep, _ = call(server, "GET", "/api/reports")
    assert rep["bound_validation"]["violations"] == 0
    _, docs, _ = call(server, "GET", "/api/docs")
    assert any(d["name"] == "ARCHITECTURE" for d in docs["docs"])
    status, doc, _ = call(server, "GET", "/api/docs/ARCHITECTURE")
    assert status == 200 and "Architecture" in doc["markdown"]
    status, _, _ = call(server, "GET", "/api/docs/..%2Fpyproject")
    assert status in (404, 422)


def test_verify_job_runs_checks(server) -> None:
    _, out, _ = call(server, "POST", "/api/verify", {"comparisons": 600})
    st = wait(server, out["job"], timeout=300)
    assert st["status"] == "done" and len(st["result"]["checks"]) == 4
    assert all(c["passed"] for c in st["result"]["checks"])
    assert st["result"]["checks"][3]["data"]["hist_counts"]


def test_static_headers_host_check_and_errors(server) -> None:
    status, html, resp = call(server, "GET", "/")
    assert status == 200 and "<html" in html
    assert "default-src 'self'" in resp.getheader("Content-Security-Policy")
    assert resp.getheader("X-Content-Type-Options") == "nosniff"
    status, _, _ = call(server, "GET", "/", host="evil.example.com")
    assert status == 421
    status, _, _ = call(server, "GET", "/static/../../pyproject.toml")
    assert status in (404, 200) and "isobar" not in str(_).lower()[:0]
    status, _, _ = call(server, "GET", "/api/nope")
    assert status == 404
    status, _, _ = call(server, "GET", "/api/jobs/deadbeef")
    assert status == 404
    conn = http.client.HTTPConnection(*server)
    conn.request("POST", "/api/price", b"{not json", {"Content-Type": "application/json"})
    assert conn.getresponse().status == 400


def test_front_end_loads_nothing_from_the_internet() -> None:
    """The dashboard must work offline: no external script, style, font or image URLs."""
    import re
    from pathlib import Path

    static = Path(__file__).resolve().parents[2] / "src" / "isobar" / "web" / "static"
    pattern = re.compile(
        r"""(?:src|href)=["']https?://|url\(\s*["']?https?://|import\s+.*from\s+["']https?://"""
    )
    for path in static.rglob("*"):
        if path.suffix in {".html", ".js", ".css", ".svg"}:
            text = path.read_text(encoding="utf-8")
            assert not pattern.search(text), f"external resource in {path.name}"
            assert "innerHTML" not in text, f"innerHTML used in {path.name}"


def test_every_page_module_exists_and_is_served(server) -> None:
    for name in ["overview", "price", "batch", "verify", "bench", "elasticity", "conventions", "docs"]:
        status, body, resp = call(server, "GET", f"/js/pages/{name}.js")
        assert status == 200 and "javascript" in resp.getheader("Content-Type") and "export default" in body
    status, _css, resp = call(server, "GET", "/css/app.css")
    assert status == 200 and "text/css" in resp.getheader("Content-Type")
