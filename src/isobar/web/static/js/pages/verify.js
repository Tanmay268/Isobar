// Verify: run the self-checks live and see the larger results measured earlier.

import { api, getMeta, runJob } from "../api.js";
import { histogram } from "../charts.js";
import { clear, errorNote, fmt, h } from "../dom.js";
import { renderMarkdown } from "../md.js";
import { defs, field, input, note, pageHead, progress, select, sheet, table, tag } from "../ui.js";

const INVARIANTS = [
  ["I1", "The price at the solved yield equals the quoted price.", "Solver round trip"],
  ["I2", "Clean price plus accrued interest equals dirty price.", "Engine"],
  ["I3", "Principal flows add up to the face value.", "Schedule"],
  ["I4", "A bond whose coupon equals its yield prices at 100 on a coupon date.", "Engine"],
  ["I5", "Price falls when yield rises.", "Kernel"],
  ["I6", "Output is identical for any worker count.", "Determinism"],
  ["I7", "Derivatives match the closed form and a 120-bit difference.", "Sensitivities"],
  ["I8", "The measured error never exceeds the reported bound.", "Oracle"],
  ["I9", "Malformed input gives a typed error, never NaN.", "Fuzz test, 100,000 documents"],
  ["I10", "The solver residual is small, or a failure status is returned.", "Solver"],
  ["I11", "A portfolio's value equals the sum of its parts.", "Engine"],
  ["I12", "Accrued interest is zero on a coupon date and never decreases within a period.", "Schedule"],
  ["I13", "Schedule dates strictly increase and match QuantLib.", "11,887 comparisons"],
  ["I14", "A bond's result does not depend on which other bonds share its batch.", "Determinism"],
  ["I15", "Yield to worst is not above the yield to maturity or any call-date yield.", "Options"],
];

export default async function render(root) {
  const meta = await getMeta();
  const workers = select(Array.from({ length: meta.cpus }, (_, i) => String(i + 1)), String(Math.min(4, meta.cpus)));
  const comparisons = input("number", "6000", { min: 600, max: 3000000, step: 1000 });
  const quickBtn = h("button", { type: "button" }, "Run the checks");
  const deepBtn = h("button", { type: "button", class: "secondary" }, "Run a deeper check");
  const live = h("div", { "aria-live": "polite" });

  async function run(deep) {
    quickBtn.disabled = deepBtn.disabled = true;
    clear(live);
    const listEl = h("div", {});
    const bar = h("div", {});
    live.append(bar, listEl);
    try {
      await runJob("/api/verify", { deep, workers: Number(workers.value), comparisons: Number(comparisons.value) }, (st) => {
        const r = st.result;
        bar.replaceChildren(progress(st.done, st.total), h("p", { class: "hint" }, `${st.done} of ${st.total} checks finished, ${fmt.secs(st.seconds)} elapsed`));
        listEl.replaceChildren(sheet("Checks", null, ...(r.names || []).map((name, i) => checkRow(name, (r.checks || [])[i], i === (r.checks || []).length && st.status !== "done"))));
        if (st.status === "done") {
          const ok = r.checks.every((c) => c.passed);
          bar.replaceChildren(ok ? note("ok", `All ${r.checks.length} checks passed in ${fmt.secs(st.seconds)}.`) : note("err", "At least one check failed. The failing check shows its detail."));
        }
      });
    } catch (err) {
      live.append(errorNote(err));
    } finally {
      quickBtn.disabled = deepBtn.disabled = false;
    }
  }
  quickBtn.addEventListener("click", () => {
    comparisons.value = comparisons.value || "6000";
    run(false);
  });
  deepBtn.addEventListener("click", () => {
    comparisons.value = "600000";
    run(true);
  });

  root.append(
    pageHead("Verify", "These checks run against the engine on this machine. Each one tests a guarantee the engine makes, using a source that is independent of the code it checks."),
    sheet(
      "Run the self-checks",
      "The quick run takes under a minute. The deeper run compares 600,000 prices with the reference.",
      h("div", { class: "grid" }, field("Worker processes for the reference comparison", workers), field("Reference comparisons (quick run)", comparisons, "Each comparison prices one bond at one yield in 120-bit arithmetic")),
      h("div", { class: "actions mt" }, quickBtn, deepBtn),
    ),
    live,
    h("div", { id: "stored" }),
    sheet("The guarantees", "Fifteen invariants are tested. The checks above cover I1, I2, I5, I6, I8 and I14. The rest run in the test suite.", table([{ key: "0", label: "ID", render: (r) => r[0] }, { key: "1", label: "Property", cls: "wrap", render: (r) => r[1] }, { key: "2", label: "Tested by", cls: "wrap", render: (r) => r[2] }], INVARIANTS)),
  );

  const stored = root.querySelector("#stored");
  try {
    const rep = await api.get("/api/reports");
    stored.append(storedView(rep));
  } catch {
    /* stored results are optional */
  }
}

function checkRow(name, result, running) {
  const state = result ? (result.passed ? tag("Passed", "ok") : tag("Failed", "err")) : running ? tag("Running", "warn") : tag("Waiting");
  const extra = [];
  if (result && result.data) {
    const d = result.data;
    if (d.digests) {
      extra.push(table([{ key: "w", label: "Workers", num: true }, { key: "d", label: "Output digest", render: (x) => h("code", {}, x.d.slice(0, 32) + "...") }], Object.entries(d.digests).map(([w, dg]) => ({ w, d: dg }))));
    }
    if (d.hist_counts && d.hist_counts.length) {
      extra.push(h("p", { class: "chart-title mt" }, "Measured error as a share of the reported bound"), histogram({ counts: d.hist_counts, edges: d.hist_edges, xFormat: (v) => (v * 100).toFixed(0) + "%", xLabel: "Error divided by bound", yLabel: "Comparisons", bands: [{ from: 1, to: 1.2 }], vlines: [{ x: 1, label: "bound", color: "var(--red)" }], label: "Distribution of error over bound" }), h("p", { class: "chart-note" }, "Everything to the left of the red line is inside the guarantee. Nothing may fall to its right."));
    }
  }
  return h("div", { class: "check-row" }, h("div", {}, state), h("div", {}, h("strong", {}, name), result ? h("div", { class: "detail" }, result.detail) : null, ...extra), h("div", { class: "muted" }, result ? fmt.secs(result.seconds) : ""));
}

function storedView(rep) {
  const parts = [];
  const b = rep.bound_validation;
  if (b) {
    parts.push(
      sheet(
        "Error bound: the large run",
        "Measured earlier on a 12-process run, stored in bench/bound_validation.json.",
        defs([
          { label: "Comparisons with the 120-bit reference", value: fmt.int(b.compared) },
          { label: "Violations (error larger than the bound)", value: String(b.violations) },
          { label: "Largest error as a share of the bound", value: fmt.pct(b.max_error_over_bound, 1) },
          { label: "99th percentile of that share", value: fmt.pct(b.p99_error_over_bound, 1) },
          { label: "Median of that share", value: fmt.pct(b.median_error_over_bound, 2) },
          { label: "Yield bands tested", value: b.yield_bands.map((x) => `${x[0] * 100}% to ${x[1] * 100}%`).join(", ") },
          { label: "Run time", value: `${fmt.secs(b.seconds)} on ${b.workers} processes` },
          { label: "Constants", value: `K_TERM ${b.constants.K_TERM}, K_ARG ${b.constants.K_ARG}, offset ${b.constants.EXPONENT_OFFSET_ERROR}` },
        ]),
      ),
    );
  }
  if (rep.conformance_markdown) {
    parts.push(sheet("Schedule conformance against QuantLib", "Every coupon schedule the engine builds, compared with the reference library.", renderMarkdown(rep.conformance_markdown.replace(/^# .*\n/, ""))));
  }
  return h("div", {}, ...parts);
}
