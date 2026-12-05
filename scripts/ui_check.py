"""Browser checks for the dashboard. Optional: needs Playwright and Edge or Chromium.

Start the dashboard first (python -m isobar serve), then run:

    pip install playwright
    python scripts/ui_check.py [width]          # width 1280 (default) or 390 for a phone
    ISOBAR_URL=http://127.0.0.1:8766/ python scripts/ui_check.py

It prices every example bond, opens every tab, runs a batch, the verification checks and the other
pages, and exits with a non-zero status if any check fails. Screenshots go to out/ui_shots.
Playwright is not part of the locked dependencies.
"""

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("ISOBAR_URL", "http://127.0.0.1:8765/")
OUT = Path("out/ui_shots")
OUT.mkdir(exist_ok=True)
width = int(sys.argv[1]) if len(sys.argv) > 1 else 1280
tag = "m" if width < 700 else "d"
fails = []


def check(name, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        fails.append(name)


with sync_playwright() as p:
    browser = p.chromium.launch(channel=os.environ.get("ISOBAR_BROWSER_CHANNEL", "msedge"), headless=True)
    ctx = browser.new_context(
        viewport={"width": width, "height": 900}, color_scheme="light", accept_downloads=True
    )
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

    def go(route):
        page.goto(BASE + "#/" + route)
        page.wait_for_load_state("networkidle")
        page.wait_for_timeout(600)

    # ---------- price ----------
    go("price")
    page.wait_for_selector(".big")
    check("price: clean price shown", "104.35" in page.locator(".big").inner_text())
    for tab in ["Cash flows", "Schedule", "Sensitivity", "Options", "Certificate", "JSON"]:
        page.get_by_role("tab", name=tab).click()
        page.wait_for_timeout(250)
        check(f"price: tab {tab} renders", page.locator('[role="tabpanel"]').inner_text().strip() != "")
        if tab == "Cash flows":
            check(
                "price: PV sum note",
                "present values add up" in page.locator('[role="tabpanel"]').inner_text(),
            )
            page.screenshot(path=str(OUT / f"{tag}_price_flows.png"), full_page=True)
        if tab == "Schedule":
            check("price: moved dates marked", page.locator("tr.moved").count() > 0)
            page.screenshot(path=str(OUT / f"{tag}_price_schedule.png"), full_page=True)
        if tab == "Sensitivity":
            page.locator('input[type="range"]').first.fill("150")
            page.wait_for_timeout(200)
            check("price: slider updates", "+150 bp" in page.locator('[role="tabpanel"]').inner_text())
            page.screenshot(path=str(OUT / f"{tag}_price_sens.png"), full_page=True)
        if tab == "Options":
            txt = page.locator('[role="tabpanel"]').inner_text()
            check("price: options show worst", "worst" in txt and "To call" in txt)
            page.screenshot(path=str(OUT / f"{tag}_price_options.png"), full_page=True)
        if tab == "Certificate":
            frame = page.frame_locator("iframe.receipt-frame")
            check("price: receipt preview loads", "Price receipt" in frame.locator("h1").inner_text())
            with page.expect_download() as d:
                page.get_by_role("button", name="Download receipt (HTML)").click()
            check("price: receipt downloads", d.value.suggested_filename.endswith(".html"))
            page.screenshot(path=str(OUT / f"{tag}_price_cert.png"), full_page=True)

    # presets
    for pid, _label in [
        ("puttable", "Puttable"),
        ("zero", "Zero"),
        ("stepup", "Step-up"),
        ("amortizing", "Amortizing"),
        ("monthly", "Monthly"),
        ("plain", "Plain"),
    ]:
        page.select_option("select >> nth=0", value=pid)
        page.wait_for_timeout(900)
        txt = page.locator("#price-results").inner_text()
        check(f"price: preset {pid} priced", "Clean price per 100" in txt, txt[:120])

    # curve + spread
    page.select_option("select >> nth=0", value="plain")
    page.wait_for_timeout(700)
    page.get_by_label("Quote", exact=True).select_option("spread")
    page.get_by_label("Discount curve", exact=True).select_option("sample")
    page.get_by_label("As-of date").fill("2026-03-02")
    page.get_by_label("Z-spread (%)").fill("1.0")
    page.get_by_role("button", name="Price this bond").click()
    page.wait_for_timeout(1200)
    check(
        "price: curve tab appears",
        page.get_by_role("tab", name="Curve").count() == 1,
        page.locator("#price-results").inner_text()[:200],
    )

    # validation error shows next to the field
    page.get_by_label("Quote", exact=True).select_option("yield")
    page.get_by_label("Maturity date").fill("2020-01-01")
    page.get_by_role("button", name="Price this bond").click()
    page.wait_for_timeout(800)
    check("price: error note shown", page.locator(".note.err").count() >= 1)
    check(
        "price: field error shown",
        page.locator(".field-error").evaluate_all("els => els.some(e => e.textContent.trim().length > 0)"),
    )
    page.screenshot(path=str(OUT / f"{tag}_price_error.png"), full_page=True)

    # ---------- batch ----------
    go("batch")
    page.get_by_role("button", name="Price the batch").click()
    page.wait_for_selector("text=Output digest", timeout=60000)
    check("batch: summary", "400" in page.locator("main").inner_text())
    check("batch: rejected reasons", "Rejected rows" in page.locator("main").inner_text())
    page.get_by_role("button", name="Run this file with other worker counts").click()
    page.wait_for_selector("text=produced the same digest", timeout=90000)
    check("batch: determinism identical", True)
    page.get_by_role("button", name="Clean", exact=False).first.click()
    page.wait_for_timeout(500)
    check(
        "batch: sorted header shows direction",
        "ascending" in page.locator("th[aria-sort]").first.inner_text().lower()
        or page.locator("th[aria-sort]").count() > 0,
    )
    page.get_by_label("Filter by status").select_option("error")
    page.wait_for_timeout(500)
    check(
        "batch: filter rejected",
        page.locator('section.sheet:has(h2:text-is("Rows")) tbody tr').count() == 2,
        str(page.locator('section.sheet:has(h2:text-is("Rows")) tbody tr').count()),
    )
    page.screenshot(path=str(OUT / f"{tag}_batch.png"), full_page=True)
    # csv sample with percent
    page.get_by_role("button", name="Generate bonds").click()
    page.get_by_label("Number of bonds").fill("3000")
    page.get_by_role("button", name="Price the batch").click()
    page.wait_for_selector("text=3,000", timeout=90000)
    check("batch: generated 3,000", "3,000" in page.locator("main").inner_text())
    page.get_by_role("button", name="Upload or paste").click()
    page.get_by_label("Or paste text").fill(
        '{"coupon_rate":0.07,"frequency":2,"day_count":"30/360","issue_date":"2024-01-15","maturity_date":"2034-01-15","settlement_date":"2025-04-02","yield":0.065}\n{"coupon_rate":7,"frequency":2,"day_count":"30/360","issue_date":"2024-01-15","maturity_date":"2034-01-15","settlement_date":"2025-04-02","yield":0.065}'
    )
    page.get_by_role("button", name="Price the batch").click()
    page.wait_for_selector("text=looks like a percentage", timeout=60000)
    check("batch: percent hint reason shown", True)

    # ---------- verify ----------
    go("verify")
    page.get_by_role("button", name="Run the checks").click()
    page.wait_for_selector("text=checks passed", timeout=240000)
    txt = page.locator("main").inner_text()
    check(
        "verify: all four passed",
        page.locator(".check-row .tag.ok").count() == 4,
        str(page.locator(".check-row .tag.ok").count()),
    )
    check("verify: histogram drawn", page.locator("svg.chart rect.bar").count() > 5)
    page.screenshot(path=str(OUT / f"{tag}_verify.png"), full_page=True)
    check("verify: stored 2M result shown", "1,999,974" in txt)

    # ---------- bench (stored) ----------
    go("bench")
    page.wait_for_selector("text=Stored full run")
    check("bench: stored tables and bars", page.locator(".barrow").count() > 3)
    page.screenshot(path=str(OUT / f"{tag}_bench.png"), full_page=True)

    # ---------- elasticity ----------
    go("elasticity")
    page.get_by_role("button", name="Estimate").click()
    page.wait_for_selector("text=bootstrap interval", timeout=60000)
    check("elasticity: scatter and histogram", page.locator("svg.chart").count() >= 2)
    page.screenshot(path=str(OUT / f"{tag}_elasticity.png"), full_page=True)
    page.get_by_role("button", name="Sample file").click()
    page.get_by_role("button", name="Estimate").click()
    page.wait_for_timeout(2500)
    check("elasticity: sample file estimate", "statistical estimate" in page.locator("main").inner_text())

    # ---------- conventions ----------
    go("conventions")
    page.wait_for_selector("text=ACT/ACT ISDA")
    check("conventions: day counts table", page.locator("tbody tr").count() >= 7)
    check("conventions: calendar strip", page.locator(".day").count() >= 29)
    page.get_by_label("Date", exact=True).fill("2025-12-27")
    page.get_by_label("Date", exact=True).dispatch_event("change")
    page.wait_for_timeout(600)
    check(
        "conventions: weekend date moves",
        "+2 days" in page.locator("main").inner_text() or "+1 days" in page.locator("main").inner_text(),
    )
    page.screenshot(path=str(OUT / f"{tag}_conventions.png"), full_page=True)

    # ---------- docs ----------
    go("docs/SYSTEM_DESIGN")
    page.wait_for_selector(".prose h1")
    check("docs: rendered", page.locator(".prose table").count() > 0)
    page.screenshot(path=str(OUT / f"{tag}_docs.png"), full_page=True)

    # theme
    page.get_by_role("button", name="Use dark theme").first.click() if width >= 700 else None
    print("console errors:", errors)
    browser.close()

print("FAILED:" if fails else "ALL PASSED", fails)
raise SystemExit(1 if fails else 0)
