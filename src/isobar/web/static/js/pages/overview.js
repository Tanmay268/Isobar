// Overview: what Isobar is, shown with a live result, and where to find every feature.

import { api, getMeta } from "../api.js";
import { boundGauge, lineChart } from "../charts.js";
import { fmt, h } from "../dom.js";
import { defs, sheet } from "../ui.js";

const FEATURES = [
  ["/price", "Price a bond", "Enter any term sheet and a quote. See the price, cash flows, schedule, sensitivities, option yields and the certificate."],
  ["/batch", "Batch", "Price a file or thousands of generated bonds. See the distributions, rejected rows with reasons and the output digest."],
  ["/verify", "Verify", "Run the invariant checks and watch the error bound tested against a 120-bit reference."],
  ["/bench", "Benchmarks", "Measured speed of each stage, worker scaling and single-bond latency."],
  ["/elasticity", "Elasticity", "Estimate demand elasticity from price and quantity data, with a bootstrap interval."],
  ["/conventions", "Conventions", "Compare day counts and see how business-day rules move a date on a calendar."],
  ["/docs", "Documents", "Architecture, formulas, data formats, the test strategy and the bugs found."],
];

export default async function render(root) {
  const meta = await getMeta();
  const sample = meta.presets.find((p) => p.id === "callable") || meta.presets[0];

  const figure = h("div", { class: "figure" }, h("p", { class: "muted", style: "margin:0.5rem 0" }, "Pricing the sample bond"));
  const hero = h(
    "div",
    { class: "hero" },
    h(
      "div",
      {},
      h("h1", {}, "Bond prices you can check"),
      h("p", {}, "Isobar prices a bond from its terms and a market quote, then states the largest numerical error that price can carry. The same input gives the same answer on any machine, with any number of workers."),
      h("div", { class: "actions" }, h("a", { class: "btn", href: "#/price" }, "Price a bond"), h("a", { class: "btn secondary", href: "#/verify" }, "Run the checks")),
    ),
    figure,
  );

  const features = sheet(
    "Everything the engine does",
    "Each page runs the real engine on this machine. Nothing here is a mock-up.",
    h("ul", { class: "feature-list" }, FEATURES.map(([path, name, text]) => h("li", {}, h("a", { href: "#" + path }, h("strong", {}, name), h("span", {}, text))))),
  );

  const evidence = h("div", {});
  const facts = sheet(
    "This installation",
    null,
    defs([
      { label: "Engine version", value: meta.version },
      { label: "Python and NumPy", value: `${meta.python}, ${meta.numpy}` },
      { label: "Logical CPUs", value: String(meta.cpus) },
      { label: "Platform", value: meta.platform },
      { label: "Day counts", value: String(meta.day_counts.length) },
      { label: "Holiday calendars", value: meta.calendars.join(", ") },
    ]),
  );

  root.append(hero, features, evidence, facts);

  api
    .post("/api/price", { termsheet: sample.termsheet, quote: sample.quote })
    .then((out) => {
      const r = out.record;
      figure.replaceChildren(
        h("p", { class: "chart-title" }, `${sample.termsheet.id}: clean price ${fmt.fixed(r.clean_price, 4)}, yield ${fmt.pct(r.yield, 3)}`),
        lineChart({
          series: [{ name: "Dirty price at each yield", points: out.chart }],
          markers: [{ x: r.yield, y: r.dirty_price, label: "quoted" }],
          xLabel: "Yield",
          yLabel: "Dirty price",
          xFormat: (v) => (v * 100).toFixed(1) + "%",
          yFormat: (v) => v.toFixed(0),
          hoverX: (v) => (v * 100).toFixed(3) + "%",
          hoverY: (v) => v.toFixed(4),
          height: 230,
          label: "Price against yield for the sample bond",
        }),
        h("p", { class: "chart-note" }, "The guaranteed numerical error of this price, magnified:"),
        boundGauge(r.dirty_price, r.error_bound_dirty),
      );
    })
    .catch((err) => figure.replaceChildren(h("div", { class: "note err" }, err.message)));

  api
    .get("/api/reports")
    .then((rep) => {
      const b = rep.bound_validation;
      const s = rep.stress;
      if (!b && !s) return;
      evidence.replaceChildren(
        sheet(
          "What has been checked",
          "Measured results stored with the project. The Verify page reruns smaller versions of them here.",
          defs([
            b ? { label: "Error bound against a 120-bit reference", value: `${fmt.int(b.compared)} comparisons, ${b.violations} violations`, hint: "Random bonds at yields from -30% to 300%." } : { label: "x", value: undefined },
            b ? { label: "Largest error as a share of its bound", value: fmt.pct(b.max_error_over_bound, 1), hint: "Below 100% means the bound held with room to spare." } : { label: "x", value: undefined },
            s ? { label: "Stress run", value: `${fmt.int(s.bonds)} bonds in ${fmt.n(s.price_seconds, 1)} s, ${s.peak_memory_parent_mb} MB peak`, hint: "Streamed from a 500 MB file with 8 workers." } : { label: "x", value: undefined },
          ]),
        ),
      );
    })
    .catch(() => {});
}
