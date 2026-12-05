"""Price receipts: a hash that binds input to output, and a single static HTML page.

The page has no scripts and no external resources. It shows the inputs, the results, the cash-flow
ladder, a price-yield chart drawn as inline SVG, and the error certificate with its hash.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from html import escape
from typing import Any

import numpy as np
import orjson

from isobar import __version__, detmath
from isobar.compile import build_block, row_spec
from isobar.curve import Curve
from isobar.dates import days_to_iso
from isobar.engine import ROW_OK, Results, price_requests, results_to_records
from isobar.errors import PricingError
from isobar.kernel import dirty_from_yield, quote
from isobar.termsheet import PricingRequest


def canonical_input(req: PricingRequest) -> bytes:
    """Canonical JSON of a request: sorted keys, ISO dates, no whitespace."""
    doc = {
        "termsheet": req.termsheet.model_dump(mode="json"),
        "quote": req.quote.model_dump(mode="json", by_alias=True, exclude_none=True),
    }
    return orjson.dumps(doc, option=orjson.OPT_SORT_KEYS)


def receipt_hash(req: PricingRequest, res: Results) -> str:
    """SHA-256 over the canonical input, the engine version and the output digest."""
    h = hashlib.sha256()
    h.update(canonical_input(req))
    h.update(b"|" + __version__.encode() + b"|")
    h.update(res.digest().encode())
    return h.hexdigest()


@dataclass
class Receipt:
    """Everything shown on the receipt page."""

    request: PricingRequest
    record: dict[str, Any]
    ladder: list[dict[str, Any]]
    curve_points: list[tuple[float, float]]
    hash: str


def build_receipt(req: PricingRequest, curve: Curve | None = None) -> Receipt:
    """Price one request and gather the data for a receipt."""
    res = price_requests([req], curve)
    if res.status[0] != ROW_OK:
        raise PricingError(res.message[0])
    record = results_to_records(res)[0]
    ts = req.termsheet
    settle = int(res.cols["settle"][0])
    y = float(res.cols["yield_"][0])
    block = build_block([row_spec(ts, settle)])
    r = detmath.log1p(np.array([y / ts.frequency]))[0]
    ladder = []
    for i in range(block.width):
        amt = float(block.amt[i, 0])
        if amt == 0.0:
            continue
        x = float(block.x[i, 0])
        df = float(detmath.exp(np.array([-x * r]))[0])
        ladder.append(
            {
                "date": days_to_iso(int(block.pay[i, 0])),
                "amount": amt,
                "periods": x,
                "discount_factor": df,
                "present_value": amt * df,
            }
        )
    grid = np.linspace(y - 0.03, y + 0.03, 41)
    grid = np.maximum(grid, -0.4 * ts.frequency + 1e-6)
    chart_block = build_block([row_spec(ts, settle)] * grid.size)
    prices = quote(dirty_from_yield(chart_block, grid).dirty, chart_block)
    points = [(float(a), float(b)) for a, b in zip(grid, prices, strict=True)]
    return Receipt(req, record, ladder, points, receipt_hash(req, res))


def _fmt(v: object, digits: int = 6) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float):
        return f"{v:.{digits}f}"
    return escape(str(v))


def _svg_chart(points: list[tuple[float, float]], y0: float, p0: float) -> str:
    w, h, pad_l, pad_b, pad_t, pad_r = 560, 260, 60, 36, 14, 14
    xs = [p[0] for p in points]
    ps = [p[1] for p in points]
    x_min, x_max = min(xs), max(xs)
    p_min, p_max = min(ps), max(ps)
    span = p_max - p_min or 1.0

    def sx(v: float) -> float:
        return pad_l + (v - x_min) / (x_max - x_min) * (w - pad_l - pad_r)

    def sy(v: float) -> float:
        return h - pad_b - (v - p_min) / span * (h - pad_b - pad_t)

    path = " ".join(f"{'M' if i == 0 else 'L'}{sx(a):.1f},{sy(b):.1f}" for i, (a, b) in enumerate(points))
    ticks_x = "".join(
        f'<text x="{sx(v):.1f}" y="{h - 12}" text-anchor="middle">{v * 100:.1f}%</text>'
        for v in np.linspace(x_min, x_max, 5)
    )
    ticks_y = "".join(
        f'<text x="{pad_l - 8}" y="{sy(v) + 4:.1f}" text-anchor="end">{v:.1f}</text>'
        for v in np.linspace(p_min, p_max, 5)
    )
    return (
        f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="Dirty price as a function of yield" '
        f'xmlns="http://www.w3.org/2000/svg" class="chart">'
        f'<rect x="{pad_l}" y="{pad_t}" width="{w - pad_l - pad_r}" height="{h - pad_b - pad_t}" '
        f'fill="none" stroke="#c9ced6"/>'
        f'<path d="{path}" fill="none" stroke="#1f4e8c" stroke-width="2"/>'
        f'<circle cx="{sx(y0):.1f}" cy="{sy(p0):.1f}" r="4.5" fill="#b3261e"/>'
        f'<g font-size="11" fill="#445">{ticks_x}{ticks_y}</g></svg>'
    )


def render_html(rc: Receipt) -> str:
    """Render the receipt as one self-contained HTML document."""
    ts = rc.request.termsheet
    q = rc.request.quote
    rec = rc.record
    y = float(rec["yield"])
    inputs = [
        ("Identifier", ts.id or "(none)"),
        ("Coupon type", ts.coupon_type.value),
        ("Coupon rate", f"{ts.coupon_rate * 100:.4f}%"),
        ("Frequency", f"{ts.frequency} per year"),
        ("Day count", ts.day_count.value),
        ("Business-day rule", ts.bdc.value),
        ("Calendar", ts.calendar),
        ("Issue date", ts.issue_date.isoformat()),
        ("Maturity date", ts.maturity_date.isoformat()),
        ("Settlement date", rec["settlement_date"]),
        ("Quote", f"{q.kind} = {_quote_value(rc)}"),
    ]
    results = [
        ("Clean price", _fmt(rec["clean_price"], 8)),
        ("Accrued interest", _fmt(rec["accrued_interest"], 8)),
        ("Dirty price", _fmt(rec["dirty_price"], 8)),
        ("Yield", f"{y * 100:.8f}%"),
        ("Modified duration", _fmt(rec["modified_duration"], 6)),
        ("Convexity", _fmt(rec["convexity"], 6)),
        ("DV01 per 100", _fmt(rec["dv01"], 8)),
        ("Price-yield elasticity", _fmt(rec["price_yield_elasticity"], 6)),
    ]
    if rec["z_spread"] is not None:
        results.append(("Z-spread", f"{rec['z_spread'] * 1e4:.4f} bp"))
    if rec["yield_to_worst"] is not None:
        results.append(
            ("Yield to worst", f"{rec['yield_to_worst'] * 100:.6f}% on {rec['yield_to_worst_date']}")
        )
    if rec["yield_to_best"] is not None:
        results.append(("Yield to best", f"{rec['yield_to_best'] * 100:.6f}% on {rec['yield_to_best_date']}"))
    rows_in = "".join(
        f"<tr><th scope='row'>{escape(a)}</th><td>{escape(str(b))}</td></tr>" for a, b in inputs
    )
    rows_out = "".join(
        f"<tr><th scope='row'>{escape(a)}</th><td class='num'>{b}</td></tr>" for a, b in results
    )
    ladder = "".join(
        f"<tr><td>{r['date']}</td><td class='num'>{r['amount']:.6f}</td><td class='num'>{r['periods']:.6f}</td>"
        f"<td class='num'>{r['discount_factor']:.10f}</td><td class='num'>{r['present_value']:.6f}</td></tr>"
        for r in rc.ladder
    )
    chart = _svg_chart(rc.curve_points, y, float(rec["dirty_price"]))
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Isobar price receipt {escape(ts.id)}</title>
<style>
body{{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#1b2430;margin:0;background:#f6f7f9}}
main{{max-width:900px;margin:0 auto;padding:24px 20px 48px}}
h1{{font-size:1.35rem;margin:0 0 4px}} h2{{font-size:1.05rem;margin:28px 0 8px}}
p.meta{{margin:0;color:#5a6472;font-size:.9rem}}
table{{border-collapse:collapse;width:100%;background:#fff;border:1px solid #d9dde3;font-size:.92rem}}
th,td{{padding:6px 10px;border-bottom:1px solid #e6e9ee;text-align:left;vertical-align:top}}
thead th{{background:#eef1f5}} th[scope=row]{{width:42%;font-weight:600;color:#33404f}}
td.num{{font-family:ui-monospace,Consolas,monospace;text-align:right;font-variant-numeric:tabular-nums}}
.grid{{display:grid;grid-template-columns:1fr 1fr;gap:20px}} @media(max-width:720px){{.grid{{grid-template-columns:1fr}}}}
.chart{{width:100%;height:auto;background:#fff;border:1px solid #d9dde3}}
code{{font-family:ui-monospace,Consolas,monospace;word-break:break-all}}
.cert{{background:#fff;border:1px solid #d9dde3;padding:12px 14px;font-size:.92rem}}
</style></head><body><main>
<h1>Price receipt</h1>
<p class="meta">Isobar {escape(__version__)}. Prices are per 100 of outstanding principal at settlement.</p>
<div class="grid">
<section><h2>Inputs</h2><table><tbody>{rows_in}</tbody></table></section>
<section><h2>Results</h2><table><tbody>{rows_out}</tbody></table></section>
</div>
<h2>Cash flows</h2>
<table><thead><tr><th>Payment date</th><th>Amount</th><th>Periods from settlement</th><th>Discount factor</th><th>Present value</th></tr></thead>
<tbody>{ladder}</tbody></table>
<h2>Dirty price against yield</h2>{chart}
<p class="meta">The red point is the quoted or solved yield. The curve spans three percentage points either side.</p>
<h2>Certificate</h2>
<div class="cert">
<p>The dirty price carries a bound on its numerical error of <strong>{rec["error_bound_dirty"]:.3e}</strong> per 100 (clean price: {rec["error_bound_clean"]:.3e}).
The bound is validated against an arbitrary-precision reference, see docs/TESTING_STRATEGY.md.</p>
<p>Receipt hash (SHA-256 of the canonical input, the engine version and the output digest):<br><code>{rc.hash}</code></p>
</div>
</main></body></html>
"""


def _quote_value(rc: Receipt) -> str:
    q = rc.request.quote
    value = {
        "yield": q.yield_,
        "clean_price": q.clean_price,
        "dirty_price": q.dirty_price,
        "spread": q.spread,
    }[q.kind]
    assert value is not None
    return f"{value * 100:.6f}%" if q.kind in ("yield", "spread") else f"{value:.6f}"


__all__ = ["Receipt", "build_receipt", "canonical_input", "receipt_hash", "render_html"]
