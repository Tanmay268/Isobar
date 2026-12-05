// Demand elasticity: a statistical estimate with a bootstrap interval.

import { api } from "../api.js";
import { histogram, scatter } from "../charts.js";
import { clear, errorNote, fmt, h, readFileText } from "../dom.js";
import { defs, field, input, note, pageHead, segmented, sheet } from "../ui.js";

export default async function render(root) {
  let source = "generate";
  let csvText = "";
  const trueE = input("number", "-1.4", { step: "0.1" });
  const n = input("number", "240", { min: 20, max: 20000 });
  const noise = input("number", "0.15", { min: 0, step: "0.05" });
  const outliers = input("number", "0.03", { min: 0, max: 0.5, step: "0.01" });
  const dataSeed = input("number", "7", { min: 0 });
  const boot = input("number", "1000", { min: 50, max: 5000, step: 50 });
  const conf = input("number", "95", { min: 50, max: 99.9, step: "0.5" });
  const seed = input("number", "0", { min: 0 });
  const fileIn = h("input", { type: "file", accept: ".csv,.txt", "aria-label": "Choose a price and quantity file" });
  const paste = h("textarea", { rows: 6, placeholder: "price,quantity\n100.2,1010\n101.5,985", spellcheck: false });
  fileIn.addEventListener("change", async () => {
    if (fileIn.files[0]) csvText = await readFileText(fileIn.files[0]);
    paste.value = "";
  });
  const panes = {
    generate: h("div", { class: "grid" }, field("True elasticity", trueE, "The value the estimator should recover"), field("Observations", n), field("Noise", noise, "Standard deviation of log quantity"), field("Outlier share", outliers, "Rows with gross errors"), field("Data seed", dataSeed)),
    sample: h("div", {}, h("p", { class: "hint" }, "240 observations generated with a true elasticity of -1.4, a few outliers and log-normal noise.")),
    upload: h("div", { class: "grid" }, h("div", { class: "wide" }, fileIn), field("Or paste CSV", paste, "A price column and a quantity column. Names such as price, px, quantity, qty and volume work.", { wide: true })),
  };
  const sw = (v) => {
    source = v;
    for (const [k, el] of Object.entries(panes)) el.hidden = k !== v;
  };
  const seg = segmented([{ value: "generate", label: "Generate data" }, { value: "sample", label: "Sample file" }, { value: "upload", label: "Upload or paste" }], "generate", sw, "Data source");
  sw("generate");

  const runBtn = h("button", { type: "button" }, "Estimate");
  const out = h("div", { "aria-live": "polite" });

  runBtn.addEventListener("click", async () => {
    runBtn.disabled = true;
    clear(out).append(h("p", { class: "hint" }, "Estimating"));
    const body = { bootstrap: Number(boot.value), confidence: Number(conf.value) / 100, seed: Number(seed.value) };
    try {
      if (source === "generate") Object.assign(body, { source: "generate", true_elasticity: Number(trueE.value), n: Number(n.value), noise: Number(noise.value), outliers: Number(outliers.value), data_seed: Number(dataSeed.value) });
      else if (source === "sample") Object.assign(body, { source: "csv", csv: await api.get("/api/samples/demand") });
      else {
        const text = paste.value.trim() ? paste.value : csvText;
        if (!text) throw new Error("Choose a file or paste some rows first.");
        Object.assign(body, { source: "csv", csv: text });
      }
      show(await api.post("/api/elasticity", body), source);
    } catch (err) {
      clear(out).append(errorNote(err));
    } finally {
      runBtn.disabled = false;
    }
  });

  function show(res, src) {
    const e = res.estimate;
    const truth = res.true_elasticity;
    const lp = (p) => Math.log(p);
    const [pmin, pmax] = res.price_range;
    const lines = [{ name: `Fitted: ${fmt.fixed(e.elasticity, 3)}`, points: [[lp(pmin), res.fit.intercept + e.elasticity * lp(pmin)], [lp(pmax), res.fit.intercept + e.elasticity * lp(pmax)]], color: "var(--amber)" }];
    if (truth !== null && src === "generate") {
      const a = Math.log(1000) - truth * Math.log(100);
      lines.push({ name: `True: ${fmt.fixed(truth, 3)}`, points: [[lp(pmin), a + truth * lp(pmin)], [lp(pmax), a + truth * lp(pmax)]], color: "var(--green)", dash: "5 4" });
    }
    const vl = [{ x: e.elasticity, label: "estimate", color: "var(--amber)" }];
    if (truth !== null && src === "generate") vl.push({ x: truth, label: "true", color: "var(--green)" });
    const covered = truth !== null && src === "generate" ? truth >= e.ci_low && truth <= e.ci_high : null;
    clear(out).append(
      sheet(
        "Estimate",
        e.kind,
        h("div", { class: "readout" }, h("div", {}, h("div", { class: "caption" }, "Demand elasticity, d ln(quantity) / d ln(price)"), h("div", { class: "big" }, fmt.fixed(e.elasticity, 3)), h("div", { class: "caption" }, `${fmt.n(e.confidence * 100, 1)}% bootstrap interval ${fmt.fixed(e.ci_low, 3)} to ${fmt.fixed(e.ci_high, 3)}`)), h("div", {}, covered === null ? null : note(covered ? "ok" : "warn", covered ? `The true value ${fmt.fixed(truth, 3)} lies inside the interval.` : `The true value ${fmt.fixed(truth, 3)} lies outside the interval. That happens in about ${fmt.n((1 - e.confidence) * 100, 0)}% of runs.`), h("p", { class: "hint" }, `A value of ${fmt.fixed(e.elasticity, 2)} means a 1% price increase goes with about a ${fmt.fixed(Math.abs(e.elasticity), 2)}% ${e.elasticity < 0 ? "fall" : "rise"} in the quantity demanded.`))),
        defs([
          { label: "Observations", value: fmt.int(e.samples) },
          { label: "Bootstrap resamples", value: fmt.int(e.bootstrap) },
          { label: "Seed", value: String(e.seed) },
          { label: "Method", value: e.method },
        ]),
      ),
      sheet(
        "How the data looks",
        "Both axes are logarithmic, so the elasticity is the slope of the line.",
        scatter({ points: res.points.map((p) => [lp(p[0]), lp(p[1])]), lines, xLabel: "Price (log scale)", yLabel: "Quantity (log scale)", xFormat: (v) => Math.exp(v).toFixed(1), yFormat: (v) => Math.exp(v).toFixed(0), label: "Quantity against price on log axes" }),
      ),
      sheet(
        "How sure is the estimate",
        "The data is resampled many times. Each resample gives a slope; the spread of those slopes is the uncertainty.",
        histogram({ counts: res.histogram.counts, edges: res.histogram.edges, xFormat: (v) => v.toFixed(2), xLabel: "Elasticity from each resample", bands: [{ from: e.ci_low, to: e.ci_high }], vlines: vl, label: "Distribution of bootstrap elasticities" }),
        h("p", { class: "chart-note" }, "The shaded band is the confidence interval."),
      ),
      note("", "This is a statistical estimate. It depends on the sample and is reported with an interval. It is kept apart from the bond prices, which carry a guaranteed numerical error. The challenge text does not define price elasticity of demand, so Isobar also reports the exact price-yield elasticity of every bond on the Price page."),
    );
  }

  root.append(
    pageHead("Demand elasticity", "How strongly the quantity demanded responds to price. The estimate uses a robust regression of log quantity on log price and a bootstrap for its uncertainty."),
    sheet("Data", null, seg, h("div", { class: "mt" }, panes.generate, panes.sample, panes.upload)),
    sheet("Estimation settings", null, h("div", { class: "grid" }, field("Bootstrap resamples", boot), field("Confidence level (%)", conf), field("Bootstrap seed", seed, "The same seed gives the same interval"))),
    h("div", { class: "actions" }, runBtn),
    h("div", { class: "mt" }, out),
  );
}
