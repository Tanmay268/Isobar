// Price a bond: a form on the left, everything the engine returns on the right.

import { api, getMeta } from "../api.js";
import { boundGauge, barList, columnChart, lineChart } from "../charts.js";
import { busyButton, clear, copyText, download, errorNote, fmt, h, toast } from "../dom.js";
import { checkbox, defs, field, input, num, pageHead, select, sheet, tabs, tag, segmented } from "../ui.js";

const COUPON_TYPES = [
  { value: "fixed", label: "Fixed rate" },
  { value: "zero", label: "Zero coupon" },
  { value: "step_up", label: "Step-up" },
];
const QUOTE_KINDS = [
  { value: "yield", label: "Yield (%)" },
  { value: "clean_price", label: "Clean price" },
  { value: "dirty_price", label: "Dirty price" },
  { value: "spread", label: "Z-spread over a curve (%)" },
];

const pctIn = (v) => (v === null || v === undefined ? "" : String(Number((v * 100).toPrecision(12))));

/** An editable list of rows with two inputs each. */
function rowsEditor(title, hint, labels, types, placeholders) {
  const list = h("div", { class: "rows-editor" });
  const add = (a = "", b = "") => {
    const first = input(types[0], a, { "aria-label": `${title}, ${labels[0]}`, placeholder: placeholders[0] });
    const second = input(types[1], b, { "aria-label": `${title}, ${labels[1]}`, placeholder: placeholders[1], step: "any" });
    const remove = h("button", { type: "button", class: "ghost small", "aria-label": `Remove this ${title.toLowerCase()} row`, onClick: () => row.remove() }, "Remove");
    const row = h("div", { class: "row" }, first, second, remove);
    list.append(row);
  };
  const root = h("div", { class: "field wide" }, h("div", { class: "label" }, title), hint ? h("div", { class: "hint" }, hint) : null, list, h("div", {}, h("button", { type: "button", class: "secondary small", onClick: () => add() }, "Add a row")));
  root.read = () => [...list.children].map((r) => [r.children[0].value, r.children[1].value]).filter((p) => p[0] || p[1]);
  root.set = (rows) => {
    clear(list);
    for (const r of rows) add(r[0], r[1]);
  };
  return root;
}

export default async function render(root) {
  const meta = await getMeta();
  const ctl = {};

  // ----- form controls -----
  ctl.preset = select([{ value: "", label: "Choose an example" }, ...meta.presets.map((p) => ({ value: p.id, label: p.name }))], "");
  ctl.id = input("text", "", { placeholder: "optional label" });
  ctl.coupon_type = select(COUPON_TYPES, "fixed");
  ctl.coupon_rate = input("number", "", { step: "any", min: 0, inputmode: "decimal" });
  ctl.frequency = select(meta.frequencies.map((f) => ({ value: String(f), label: `${f} per year` })), "2");
  ctl.day_count = select(meta.day_counts, "ACT/ACT ISDA");
  ctl.bdc = select(meta.conventions.map((c) => ({ value: c, label: c.replaceAll("_", " ") })), "modified_following");
  ctl.calendar = select(meta.calendars, "weekends");
  ctl.issue_date = input("date", "");
  ctl.maturity_date = input("date", "");
  ctl.redemption = input("number", "100", { step: "any", min: 0 });
  ctl.first_coupon_date = input("date", "");
  ctl.next_to_last_date = input("date", "");
  ctl.stub = select([{ value: "short", label: "Short" }, { value: "long", label: "Long" }], "short");
  ctl.direction = select([{ value: "backward", label: "Backward from maturity" }, { value: "forward", label: "Forward from issue" }], "backward");
  ctl.end_of_month = checkbox("End-of-month rule", false);
  ctl.accrual_adjusted = checkbox("Adjust accrual dates too", false);
  ctl.ex_coupon_days = input("number", "0", { min: 0, max: 60, step: 1 });
  ctl.settlement_lag = input("number", "0", { min: 0, max: 10, step: 1 });
  ctl.steps = rowsEditor("Coupon steps", "The rate (%) that applies to periods starting on or after the date.", ["From date", "Rate (%)"], ["date", "number"], ["", "6.0"]);
  ctl.amortization = rowsEditor("Amortization", "Share of the original principal (%) repaid on a coupon date.", ["Date", "Share (%)"], ["date", "number"], ["", "20"]);
  ctl.calls = rowsEditor("Call dates", "The issuer may redeem on a coupon date at this price per 100.", ["Date", "Price"], ["date", "number"], ["", "101"]);
  ctl.puts = rowsEditor("Put dates", "The holder may sell back on a coupon date at this price per 100.", ["Date", "Price"], ["date", "number"], ["", "100"]);
  ctl.date_kind = segmented([{ value: "settlement_date", label: "Settlement date" }, { value: "trade_date", label: "Trade date" }], "settlement_date", () => syncQuote(), "Date type");
  ctl.date = input("date", "");
  ctl.quote_kind = select(QUOTE_KINDS, "yield");
  ctl.quote_value = input("number", "", { step: "any", inputmode: "decimal" });
  ctl.curve_mode = select([{ value: "none", label: "No curve" }, { value: "sample", label: "Sample curve" }, { value: "paste", label: "Paste or upload a curve" }], "none");
  ctl.curve_text = h("textarea", { rows: 6, placeholder: "# as_of=2026-03-02\ndate,zero_rate\n2027-03-02,0.0421" });
  ctl.curve_asof = input("date", "");
  ctl.json = h("textarea", { rows: 12, spellcheck: false });

  const fieldEls = {};
  const f = (key, label, hint, opts) => (fieldEls[key] = field(label, ctl[key], hint, opts));

  const couponField = f("coupon_rate", "Coupon rate (%)", "Annual rate, for example 7.25");
  const redemptionField = f("redemption", "Redemption (% of principal)", "Paid at maturity");
  const bondFields = h(
    "div",
    { class: "grid" },
    f("id", "Label", null, { wide: true }),
    f("coupon_type", "Coupon type"),
    couponField,
    f("frequency", "Payments"),
    f("day_count", "Day count", "How time between dates is measured"),
    f("bdc", "Business-day rule", "Where a payment on a holiday moves"),
    f("calendar", "Holiday calendar"),
    f("issue_date", "Issue date"),
    f("maturity_date", "Maturity date"),
    redemptionField,
  );
  const dateFields = h(
    "div",
    { class: "grid" },
    f("first_coupon_date", "First coupon date", "Leave empty for a regular schedule"),
    f("next_to_last_date", "Last regular coupon date", "Set it to create a last stub"),
    f("stub", "Stub length"),
    f("direction", "Generate dates"),
    f("ex_coupon_days", "Ex-coupon days", "Days before a payment when the coupon no longer transfers"),
    f("settlement_lag", "Settlement lag (days)", "Used with a trade date"),
    h("div", { class: "wide" }, ctl.end_of_month, ctl.accrual_adjusted),
  );
  const schedules = h("div", { class: "grid" }, ctl.steps, ctl.amortization, ctl.calls, ctl.puts);
  const dateField = f("date", "Date");
  const quoteValueField = f("quote_value", "Value");
  const quoteFields = h("div", { class: "grid" }, h("div", { class: "field wide" }, h("div", { class: "label" }, "Date type"), ctl.date_kind), dateField, f("quote_kind", "Quote"), quoteValueField);
  const curveUpload = h("input", { type: "file", accept: ".csv,.txt", "aria-label": "Upload a curve file" });
  curveUpload.addEventListener("change", async () => {
    const file = curveUpload.files[0];
    if (file) ctl.curve_text.value = await file.text();
  });
  const curveBox = h("div", { class: "grid" }, f("curve_mode", "Discount curve", "Needed for a spread quote. With a curve, every result also shows the Z-spread.", { wide: true }), h("div", { class: "wide", id: "curve-paste" }, ctl.curve_text, curveUpload), f("curve_asof", "As-of date", "Only if the file has no # as_of= line"));

  // ----- behaviour -----
  function syncQuote() {
    const kind = ctl.quote_kind.value;
    fieldEls.quote_value.querySelector("label").textContent = { yield: "Yield (%)", clean_price: "Clean price per 100", dirty_price: "Dirty price per 100", spread: "Z-spread (%)" }[kind];
    fieldEls.date.querySelector("label").textContent = ctl.date_kind.value() === "trade_date" ? "Trade date" : "Settlement date";
  }
  function syncCoupon() {
    const t = ctl.coupon_type.value;
    couponField.hidden = t === "zero";
    ctl.coupon_rate.required = t !== "zero";
    fieldEls.coupon_rate.querySelector("label").textContent = t === "step_up" ? "Starting coupon rate (%)" : "Coupon rate (%)";
  }
  function syncCurve() {
    const mode = ctl.curve_mode.value;
    curveBox.querySelector("#curve-paste").hidden = mode !== "paste";
    fieldEls.curve_asof.hidden = mode === "none";
    if (mode === "sample") api.get("/api/samples/curve").then((t) => (ctl.curve_text.value = t));
  }
  ctl.quote_kind.addEventListener("change", syncQuote);
  ctl.coupon_type.addEventListener("change", syncCoupon);
  ctl.curve_mode.addEventListener("change", syncCurve);

  function fill(preset) {
    const t = preset.termsheet;
    const q = preset.quote;
    ctl.id.value = t.id || "";
    ctl.coupon_type.value = t.coupon_type || "fixed";
    ctl.coupon_rate.value = pctIn(t.coupon_rate ?? 0);
    ctl.frequency.value = String(t.frequency ?? 2);
    ctl.day_count.value = t.day_count;
    ctl.bdc.value = t.bdc || "modified_following";
    ctl.calendar.value = t.calendar || "weekends";
    ctl.issue_date.value = t.issue_date || "";
    ctl.maturity_date.value = t.maturity_date || "";
    ctl.redemption.value = t.redemption ?? 100;
    ctl.first_coupon_date.value = t.first_coupon_date || "";
    ctl.next_to_last_date.value = t.next_to_last_date || "";
    ctl.stub.value = t.stub || "short";
    ctl.direction.value = t.direction || "backward";
    ctl.end_of_month.input.checked = !!t.end_of_month;
    ctl.accrual_adjusted.input.checked = !!t.accrual_adjusted;
    ctl.ex_coupon_days.value = t.ex_coupon_days ?? 0;
    ctl.settlement_lag.value = t.settlement_lag ?? 0;
    ctl.steps.set((t.coupon_steps || []).map((x) => [x.from_date, pctIn(x.rate)]));
    ctl.amortization.set((t.amortization || []).map((x) => [x.date, pctIn(x.fraction)]));
    ctl.calls.set((t.calls || []).map((x) => [x.date, x.price]));
    ctl.puts.set((t.puts || []).map((x) => [x.date, x.price]));
    const dateKind = q.trade_date ? "trade_date" : "settlement_date";
    ctl.date_kind.set(dateKind);
    ctl.date.value = q.trade_date || q.settlement_date || "";
    const kind = ["yield", "clean_price", "dirty_price", "spread"].find((k) => q[k] !== undefined) || "yield";
    ctl.quote_kind.value = kind;
    ctl.quote_value.value = kind === "yield" || kind === "spread" ? pctIn(q[kind]) : q[kind];
    ctl.curve_mode.value = "none";
    syncCoupon();
    syncQuote();
    syncCurve();
  }

  function collect() {
    const bad = (name, msg) => Object.assign(new Error(msg), { field: name });
    const ts = {};
    const text = (k) => ctl[k].value.trim();
    if (text("id")) ts.id = text("id");
    ts.coupon_type = ctl.coupon_type.value;
    if (ts.coupon_type !== "zero") {
      const r = num(ctl.coupon_rate, "coupon_rate");
      if (r === null) throw bad("coupon_rate", "Enter the coupon rate.");
      ts.coupon_rate = r / 100;
    }
    ts.frequency = Number(ctl.frequency.value);
    ts.day_count = ctl.day_count.value;
    ts.bdc = ctl.bdc.value;
    ts.calendar = ctl.calendar.value;
    for (const k of ["issue_date", "maturity_date"]) {
      if (!text(k)) throw bad(k, "Choose a date.");
      ts[k] = text(k);
    }
    const red = num(ctl.redemption, "redemption");
    if (red !== null) ts.redemption = red;
    for (const k of ["first_coupon_date", "next_to_last_date"]) if (text(k)) ts[k] = text(k);
    ts.stub = ctl.stub.value;
    ts.direction = ctl.direction.value;
    ts.end_of_month = ctl.end_of_month.input.checked;
    ts.accrual_adjusted = ctl.accrual_adjusted.input.checked;
    ts.ex_coupon_days = Number(ctl.ex_coupon_days.value || 0);
    ts.settlement_lag = Number(ctl.settlement_lag.value || 0);
    const pair = (rows, a, b, scale) => rows.map(([x, y]) => ({ [a]: x, [b]: Number(y) / scale }));
    if (ts.coupon_type === "step_up") ts.coupon_steps = pair(ctl.steps.read(), "from_date", "rate", 100);
    if (ctl.amortization.read().length) ts.amortization = pair(ctl.amortization.read(), "date", "fraction", 100);
    if (ctl.calls.read().length) ts.calls = pair(ctl.calls.read(), "date", "price", 1);
    if (ctl.puts.read().length) ts.puts = pair(ctl.puts.read(), "date", "price", 1);
    const q = {};
    if (!ctl.date.value) throw bad("date", "Choose a date.");
    q[ctl.date_kind.value()] = ctl.date.value;
    const v = num(ctl.quote_value, "quote_value");
    if (v === null) throw bad("quote_value", "Enter a value.");
    const kind = ctl.quote_kind.value;
    q[kind] = kind === "yield" || kind === "spread" ? v / 100 : v;
    const body = { termsheet: ts, quote: q };
    if (ctl.curve_mode.value !== "none") {
      body.curve = { text: ctl.curve_text.value, as_of: ctl.curve_asof.value || null };
    }
    return body;
  }

  const results = h("div", { id: "price-results" }, h("div", { class: "empty" }, "Choose an example or fill in a bond, then press Price."));

  async function price(userAction = true) {
    for (const el of Object.values(fieldEls)) el.setError("");
    let body;
    try {
      body = collect();
    } catch (err) {
      showError(err);
      return;
    }
    try {
      const out = await api.post("/api/price", body);
      showResults(out, body);
      ctl.json.value = JSON.stringify(body, null, 2);
      // On narrow screens the results sit below the form, so bring them into view after a request.
      if (userAction && window.matchMedia("(max-width: 1100px)").matches) results.scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      showError(err);
    }
  }

  const fieldMap = { coupon_rate: "coupon_rate", frequency: "frequency", day_count: "day_count", issue_date: "issue_date", maturity_date: "maturity_date", first_coupon_date: "first_coupon_date", next_to_last_date: "next_to_last_date", redemption: "redemption", settlement_date: "date", trade_date: "date", yield: "quote_value", clean_price: "quote_value", dirty_price: "quote_value", spread: "quote_value", ex_coupon_days: "ex_coupon_days", settlement_lag: "settlement_lag", calendar: "calendar", bdc: "bdc", stub: "stub", direction: "direction", id: "id", date: "date", quote_value: "quote_value" };

  function showError(err) {
    const key = fieldMap[(err.field || "").split(".").pop()] || fieldMap[(err.field || "").split(".")[0]];
    if (key && fieldEls[key]) {
      fieldEls[key].setError(err.message);
      fieldEls[key].scrollIntoView({ block: "center", behavior: "smooth" });
    }
    clear(results).append(errorNote(new Error(err.field ? `${err.message} (field: ${err.field})` : err.message)));
  }

  function showResults(out, body) {
    clear(results).append(resultsView(out, body));
  }

  ctl.preset.addEventListener("change", async () => {
    const p = meta.presets.find((x) => x.id === ctl.preset.value);
    if (!p) return;
    fill(p);
    await price();
  });

  const form = h(
    "form",
    { onSubmit: (e) => { e.preventDefault(); price(true); } },
    sheet(
      "Bond",
      null,
      field("Start from an example", ctl.preset, "Each example switches on different features of the engine."),
      h("div", { class: "mt" }, bondFields),
      h("details", { class: "mt" }, h("summary", {}, "Dates, stubs and settlement"), h("div", { class: "mt" }, dateFields)),
      h("details", { class: "mt", id: "sched-details" }, h("summary", {}, "Step-ups, amortization and options"), h("div", { class: "mt" }, schedules)),
    ),
    sheet("Market quote", "Give a yield and the engine returns the price. Give a price and it solves the yield.", quoteFields),
    sheet("Discount curve", null, curveBox, h("p", { class: "hint" }, "Optional.")),
    h("div", { class: "actions" }, h("button", { type: "submit" }, "Price this bond"), h("button", { type: "button", class: "secondary", onClick: () => copyText(JSON.stringify(collectSafe(), null, 2), "Request copied") }, "Copy request")),
    h("details", { class: "mt" }, h("summary", {}, "Advanced: edit the request as JSON"), h("div", { class: "mt" }, ctl.json, h("div", { class: "actions mt" }, h("button", { type: "button", class: "secondary small", onClick: applyJson }, "Load JSON into the form")))),
  );

  function collectSafe() {
    try {
      return collect();
    } catch {
      return {};
    }
  }

  function applyJson() {
    try {
      const body = JSON.parse(ctl.json.value);
      fill({ termsheet: body.termsheet, quote: body.quote });
      price();
    } catch (err) {
      toast("That JSON could not be read: " + err.message, "err");
    }
  }

  root.append(
    pageHead("Price a bond", "Enter a bond and a quote. The engine compiles the schedule, solves what is missing and returns the price with its guaranteed error."),
    h("div", { class: "split" }, h("div", { class: "sticky" }, form), results),
  );

  fill(meta.presets.find((p) => p.id === "callable") || meta.presets[0]);
  ctl.preset.value = "callable";
  await price(false);
}

// ---------------------------------------------------------------------------------------------

function resultsView(out, body) {
  const rec = out.record;
  const t = tabs(
    [
      { id: "summary", label: "Summary", render: () => summaryTab(out) },
      { id: "flows", label: "Cash flows", render: () => flowsTab(out) },
      { id: "schedule", label: "Schedule", render: () => scheduleTab(out) },
      { id: "sens", label: "Sensitivity", render: () => sensitivityTab(out) },
      { id: "options", label: "Options", hidden: !out.options.length, render: () => optionsTab(out) },
      { id: "curve", label: "Curve", hidden: !out.curve, render: () => curveTab(out) },
      { id: "cert", label: "Certificate", render: () => certificateTab(out, body) },
      { id: "json", label: "JSON", render: () => jsonTab(out, body) },
    ],
    "summary",
  );
  return h("div", {}, h("section", { class: "sheet" }, t.root), rec.status === "ok" ? null : errorNote(new Error(rec.message)));
}

function summaryTab(out) {
  const r = out.record;
  const moved = out.schedule.filter((p) => p.moved_days !== 0).length;
  const solved = r.solver_iterations > 0;
  const outFraction = r.outstanding_fraction;
  const readout = h(
    "div",
    { class: "readout" },
    h("div", {}, h("div", { class: "caption" }, "Clean price per 100" + (outFraction < 1 ? " of outstanding principal" : "")), h("div", { class: "big" }, fmt.fixed(r.clean_price, 6)), h("div", { class: "caption" }, `Yield ${fmt.pct(r.yield, 6)}, compounded ${out.request.termsheet.frequency} times a year`)),
    h("div", {}, h("div", { class: "caption" }, "Guaranteed numerical error of the dirty price"), boundGauge(r.dirty_price, r.error_bound_dirty)),
  );
  const items = [
    { label: "Dirty price", value: fmt.fixed(r.dirty_price, 8), hint: "Clean price plus accrued interest: what the buyer pays." },
    { label: "Accrued interest", value: fmt.fixed(r.accrued_interest, 8), hint: "Interest earned since the last coupon date." },
    { label: "Modified duration", value: fmt.fixed(r.modified_duration, 6), hint: "Percentage price change for a one percentage point move in yield." },
    { label: "Convexity", value: fmt.fixed(r.convexity, 6), hint: "How the duration itself changes as the yield moves." },
    { label: "DV01 per 100", value: fmt.fixed(r.dv01, 8), hint: "Price change for one basis point of yield." },
    { label: "Price-yield elasticity", value: fmt.fixed(r.price_yield_elasticity, 6), hint: "Percentage price change per percentage change in the yield itself." },
    { label: "Outstanding principal", value: fmt.pct(outFraction, 2), hint: "Share of the original principal still unpaid at settlement." },
    { label: "Settlement date", value: r.settlement_date },
    r.z_spread !== null ? { label: "Z-spread", value: fmt.bp(r.z_spread, 4), hint: "Constant spread over the curve that reproduces the price." } : { label: "Z-spread", value: undefined },
    r.yield_to_worst !== null ? { label: "Yield to worst", value: `${fmt.pct(r.yield_to_worst, 6)} on ${r.yield_to_worst_date}`, hint: "The lowest yield over maturity and every call date." } : { label: "Yield to worst", value: undefined },
    r.yield_to_best !== null ? { label: "Yield to best", value: `${fmt.pct(r.yield_to_best, 6)} on ${r.yield_to_best_date}`, hint: "The highest yield over maturity and every put date." } : { label: "Yield to best", value: undefined },
  ];
  const steps = h(
    "ol",
    { class: "steps" },
    h("li", {}, h("strong", {}, "Built the schedule. "), `${out.schedule.length} coupon periods, ${out.ladder.length} payments remain after settlement` + (moved ? `, ${moved} payment dates moved by the business-day rule.` : ".")),
    h("li", {}, h("strong", {}, solved ? "Solved the yield. " : "Used your yield. "), solved ? `Newton's method with an exact derivative needed ${r.solver_iterations} steps and ended ${fmt.sci(Math.abs(r.solver_residual), 1)} from the quoted price.` : "No solving was needed."),
    h("li", {}, h("strong", {}, "Discounted every remaining cash flow. "), "The present values add up to the dirty price (see Cash flows)."),
    h("li", {}, h("strong", {}, "Differentiated the same calculation. "), "Duration and convexity come from exact derivatives, not from re-pricing."),
    h("li", {}, h("strong", {}, "Bounded the error and sealed the result. "), `The error bound is ${fmt.sci(r.error_bound_dirty, 2)}. The input and output are hashed into the certificate.`),
  );
  return h("div", {}, readout, defs(items), h("h3", { class: "mt" }, "How this price was reached"), steps);
}

function flowsTab(out) {
  const rows = out.ladder;
  const total = rows.reduce((a, r) => a + r.present_value, 0);
  const fraction = out.record.outstanding_fraction;
  const chart = columnChart({
    labels: rows.map((r) => r.date.slice(0, 7)),
    series: [
      { name: "Cash flow", values: rows.map((r) => r.amount) },
      { name: "Present value", values: rows.map((r) => r.present_value), cls: "alt" },
    ],
    yLabel: "Per 100 of original face",
    yFormat: (v) => v.toFixed(v < 10 ? 1 : 0),
    label: "Cash flows and their present values",
  });
  const table = h(
    "div",
    { class: "table-wrap mt" },
    h(
      "table",
      {},
      h("thead", {}, h("tr", {}, ["Payment date", "Amount", "Periods from settlement", "Discount factor", "Present value"].map((c, i) => h("th", { class: i ? "num" : "", scope: "col" }, c)))),
      h(
        "tbody",
        {},
        rows.map((r) => h("tr", {}, h("td", {}, r.date), h("td", { class: "num" }, fmt.fixed(r.amount, 6)), h("td", { class: "num" }, fmt.fixed(r.periods, 6)), h("td", { class: "num" }, fmt.fixed(r.discount_factor, 10)), h("td", { class: "num" }, fmt.fixed(r.present_value, 6)))),
        h("tr", { class: "total" }, h("td", {}, "Total"), h("td", { class: "num" }, fmt.fixed(rows.reduce((a, r) => a + r.amount, 0), 6)), h("td", {}), h("td", {}), h("td", { class: "num" }, fmt.fixed(total, 6))),
      ),
    ),
  );
  return h(
    "div",
    {},
    h("p", { class: "muted" }, "Each remaining payment is discounted by (1 + y/f) raised to minus the number of coupon periods from settlement. Amounts are per 100 of the original face."),
    chart,
    h("div", { class: "note ok mt" }, `The present values add up to ${fmt.fixed(total, 8)}. The dirty price ${fmt.fixed(out.record.dirty_price, 8)} times the outstanding fraction ${fmt.fixed(fraction, 4)} is ${fmt.fixed(out.record.dirty_price * fraction, 8)}.`),
    table,
  );
}

function scheduleTab(out) {
  const moved = out.schedule.filter((p) => p.moved_days !== 0).length;
  const hasEx = out.schedule.some((p) => p.ex_coupon_date);
  const cols = ["Period", "Accrual start", "Accrual end", "Scheduled", "Payment", "Moved", ...(hasEx ? ["Ex-coupon"] : []), "Year fraction", "Rate", "Coupon", "Principal", "Outstanding"];
  return h(
    "div",
    {},
    h("p", { class: "muted" }, moved ? `${moved} of ${out.schedule.length} payment dates fall on a non-business day and are moved. They are highlighted. The accrual still runs to the scheduled date unless you asked to adjust accrual dates.` : "Every payment date is a business day, so no date moves."),
    h(
      "div",
      { class: "table-wrap" },
      h(
        "table",
        {},
        h("thead", {}, h("tr", {}, cols.map((c, i) => h("th", { class: i === 0 || i > (hasEx ? 6 : 5) ? "num" : "", scope: "col" }, c)))),
        h(
          "tbody",
          {},
          out.schedule.map((p) =>
            h(
              "tr",
              { class: p.moved_days ? "moved" : "" },
              h("td", { class: "num" }, p.period),
              h("td", {}, p.accrual_start),
              h("td", {}, p.accrual_end),
              h("td", {}, p.scheduled_date),
              h("td", {}, p.payment_date),
              h("td", {}, p.moved_days ? tag(`${p.moved_days > 0 ? "+" : ""}${p.moved_days} days`, "warn") : "no"),
              hasEx ? h("td", {}, p.ex_coupon_date || "") : null,
              h("td", { class: "num" }, fmt.fixed(p.year_fraction, 6)),
              h("td", { class: "num" }, fmt.pct(p.rate, 3)),
              h("td", { class: "num" }, fmt.fixed(p.coupon, 6)),
              h("td", { class: "num" }, fmt.fixed(p.principal, 4)),
              h("td", { class: "num" }, fmt.pct(p.outstanding_start, 1)),
            ),
          ),
        ),
      ),
    ),
  );
}

function sensitivityTab(out) {
  const r = out.record;
  const y0 = r.yield;
  const p0 = r.dirty_price;
  const D = r.modified_duration;
  const C = r.convexity;
  const exact = out.chart;
  const first = exact.map(([y]) => [y, p0 * (1 - D * (y - y0))]);
  const second = exact.map(([y]) => [y, p0 * (1 - D * (y - y0) + 0.5 * C * (y - y0) ** 2)]);
  const chart = lineChart({
    series: [
      { name: "Exact price", points: exact },
      { name: "Duration only", points: first, color: "var(--amber)", dash: "5 4", width: 1.6 },
      { name: "Duration and convexity", points: second, color: "var(--green)", dash: "2 3", width: 1.8 },
    ],
    markers: [{ x: y0, y: p0, label: "quoted" }],
    xLabel: "Yield",
    yLabel: "Dirty price",
    xFormat: (v) => (v * 100).toFixed(1) + "%",
    yFormat: (v) => v.toFixed(1),
    hoverX: (v) => (v * 100).toFixed(3) + "%",
    hoverY: (v) => v.toFixed(5),
    label: "Dirty price against yield, with duration and convexity approximations",
  });
  const shock = h("input", { type: "range", min: -300, max: 300, step: 5, value: 100, "aria-label": "Yield shock in basis points" });
  const out2 = h("div", {});
  const interp = (y) => {
    for (let i = 1; i < exact.length; i++) {
      if (exact[i][0] >= y) {
        const [x0, a] = exact[i - 1];
        const [x1, b] = exact[i];
        return a + ((b - a) * (y - x0)) / (x1 - x0);
      }
    }
    return exact[exact.length - 1][1];
  };
  const update = () => {
    const bp = Number(shock.value);
    const dy = bp / 1e4;
    const ex = interp(y0 + dy);
    const a1 = p0 * (1 - D * dy);
    const a2 = a1 + p0 * 0.5 * C * dy * dy;
    out2.replaceChildren(
      defs([
        { label: "Yield shock", value: `${bp > 0 ? "+" : ""}${bp} bp` },
        { label: "Exact price", value: fmt.fixed(ex, 5) },
        { label: "Duration only", value: `${fmt.fixed(a1, 5)} (error ${fmt.fixed(a1 - ex, 5)})` },
        { label: "Duration and convexity", value: `${fmt.fixed(a2, 5)} (error ${fmt.fixed(a2 - ex, 5)})` },
      ]),
    );
  };
  shock.addEventListener("input", update);
  update();
  return h(
    "div",
    {},
    h("p", { class: "muted" }, "The curve is the engine's price at many yields. The two dashed lines use only the duration and the convexity the engine reported, which come from exact derivatives of the same calculation. Move the slider to see how well they predict a yield shock."),
    chart,
    h("div", { class: "field mt" }, h("label", { for: shock.id || (shock.id = "shock") }, "Shock the yield by basis points"), shock),
    out2,
  );
}

function optionsTab(out) {
  const rows = out.options.filter((o) => o.yield !== null);
  const calls = rows.filter((o) => o.kind !== "put");
  const puts = rows.filter((o) => o.kind !== "call");
  const worst = calls.length > 1 ? calls.reduce((a, b) => (b.yield < a.yield ? b : a)) : null;
  const best = out.options.some((o) => o.kind === "put") ? puts.reduce((a, b) => (b.yield > a.yield ? b : a)) : null;
  const label = { maturity: "To maturity", call: "To call", put: "To put" };
  const items = out.options.map((o) => ({ label: `${label[o.kind]} on ${o.date}`, note: o.kind === "maturity" ? `redeemed at ${fmt.n(o.price, 2)}` : `exercise price ${fmt.n(o.price, 2)}`, value: o.yield === null ? 0 : o.yield * 100, cls: o === worst ? "warn" : o === best ? "alt" : "" }));
  return h(
    "div",
    {},
    h("p", { class: "muted" }, "For each exercise date the engine truncates the cash flows there, pays the exercise price, and solves the yield that reproduces the market price. The lowest of these (including maturity) is the yield to worst for a callable bond. For a puttable bond the highest is the yield to best."),
    barList({ items, format: (v) => v.toFixed(4) + "%" }),
    h("div", { class: "table-wrap mt" }, h("table", {}, h("thead", {}, h("tr", {}, ["Scenario", "Date", "Exercise price", "Yield"].map((c, i) => h("th", { class: i > 1 ? "num" : "", scope: "col" }, c)))), h("tbody", {}, out.options.map((o) => h("tr", {}, h("td", {}, label[o.kind], o === worst ? " " : "", o === worst ? tag("worst", "warn") : o === best ? tag("best", "ok") : null), h("td", {}, o.date), h("td", { class: "num" }, fmt.n(o.price, 2)), h("td", { class: "num" }, o.yield === null ? "no solution" : fmt.pct(o.yield, 6))))))),
  );
}

function curveTab(out) {
  const c = out.curve;
  return h(
    "div",
    {},
    h("p", { class: "muted" }, `Discount factors are interpolated linearly in their logarithm. The Z-spread is the constant amount added to every zero rate so that the curve reproduces this bond's price: ${fmt.bp(out.record.z_spread, 4)}.`),
    lineChart({
      series: [{ name: "Zero rate", points: c.t.map((t, i) => [t, c.zero[i] * 100]) }],
      xLabel: "Years from as-of date",
      yLabel: "Zero rate (%)",
      yFormat: (v) => v.toFixed(2),
      label: "Zero-rate curve",
    }),
    h("div", { class: "table-wrap mt" }, h("table", {}, h("thead", {}, h("tr", {}, ["Years", "Zero rate", "Discount factor"].map((x) => h("th", { class: "num", scope: "col" }, x)))), h("tbody", {}, c.t.map((t, i) => h("tr", {}, h("td", { class: "num" }, fmt.fixed(t, 4)), h("td", { class: "num" }, fmt.pct(c.zero[i], 4)), h("td", { class: "num" }, fmt.fixed(c.df[i], 8))))))),
  );
}

function certificateTab(out, body) {
  const r = out.record;
  const name = (body.termsheet.id || "bond").replace(/[^A-Za-z0-9_-]+/g, "_");
  const frame = h("iframe", { class: "receipt-frame", title: "Receipt preview", sandbox: "", srcdoc: out.receipt_html, style: "width:100%;height:36rem;border:1px solid var(--line);border-radius:4px;background:#fff" });
  return h(
    "div",
    {},
    h("p", {}, `The numerical error of the dirty price is at most ${fmt.sci(r.error_bound_dirty, 3)} per 100, and of the clean price at most ${fmt.sci(r.error_bound_clean, 3)}. This bound is checked against a 120-bit reference on millions of random bonds (see Verify).`),
    h("div", { class: "label" }, "Receipt hash"),
    h("p", {}, h("code", { style: "overflow-wrap:anywhere" }, out.receipt_hash)),
    h("p", { class: "hint" }, "SHA-256 of the canonical input, the engine version and the output. The same bond priced on any machine, with any number of workers, gives the same hash."),
    h("div", { class: "actions" }, h("button", { type: "button", onClick: () => download(`isobar_receipt_${name}.html`, out.receipt_html, "text/html") }, "Download receipt (HTML)"), h("button", { type: "button", class: "secondary", onClick: () => download(`isobar_result_${name}.json`, JSON.stringify({ request: out.request, result: out.record, receipt_hash: out.receipt_hash }, null, 2), "application/json") }, "Download result (JSON)"), h("button", { type: "button", class: "secondary", onClick: () => copyText(out.receipt_hash, "Hash copied") }, "Copy hash")),
    h("h3", { class: "mt" }, "Receipt preview"),
    frame,
  );
}

function jsonTab(out, body) {
  return h("div", {}, h("h3", {}, "Request sent"), h("pre", { class: "prose" }, JSON.stringify(body, null, 2)), h("h3", {}, "Result"), h("pre", { class: "prose" }, JSON.stringify(out.record, null, 2)));
}

export { busyButton };
