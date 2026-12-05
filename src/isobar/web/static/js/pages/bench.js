// Benchmarks: the stored full results and a live quick run.

import { api, getMeta, runJob } from "../api.js";
import { barList } from "../charts.js";
import { clear, errorNote, fmt, h } from "../dom.js";
import { renderMarkdown } from "../md.js";
import { field, note, pageHead, progress, select, sheet } from "../ui.js";

/** Turn a benchmark Markdown report into sections with bar charts for the rate tables. */
function benchView(markdown) {
  const out = h("div", {});
  const sections = markdown.split(/\n(?=## )/);
  for (const sec of sections) {
    const title = (sec.match(/^#{1,2} (.*)/) || [])[1] || "";
    if (/^Benchmark results$/.test(title)) continue;
    const lines = sec.split("\n");
    const body = lines.filter((l) => !/^#{1,2} /.test(l)).join("\n");
    const charts = [];
    const tableLines = lines.filter((l) => l.trim().startsWith("|"));
    if (tableLines.length > 2) {
      const cells = (l) => l.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
      const head = cells(tableLines[0]);
      const idx = head.findIndex((c) => /Bonds per second/i.test(c));
      if (idx > 0) {
        const items = tableLines.slice(2).map((l) => {
          const c = cells(l);
          const value = parseFloat((c[idx] || "").replace(/,/g, ""));
          return Number.isFinite(value) ? { label: c[0], value } : null;
        }).filter(Boolean);
        if (items.length) charts.push(barList({ items, format: (v) => fmt.int(v) }));
      }
    }
    out.append(sheet(title, null, ...charts, h("div", { class: "mt" }, renderMarkdown(body))));
  }
  return out;
}

export default async function render(root) {
  const meta = await getMeta();
  const workers = select(Array.from({ length: meta.cpus }, (_, i) => String(i + 1)), String(Math.min(4, meta.cpus)));
  const runBtn = h("button", { type: "button" }, "Run a quick benchmark here");
  const live = h("div", { "aria-live": "polite" });
  const storedBox = h("div", {});

  runBtn.addEventListener("click", async () => {
    runBtn.disabled = true;
    clear(live);
    const bar = h("div", {});
    live.append(bar);
    try {
      const final = await runJob("/api/bench", { quick: true, workers: Number(workers.value) }, (st) => {
        bar.replaceChildren(progress(0, 0), h("p", { class: "hint" }, `Measuring, ${fmt.secs(st.seconds)} elapsed. Keep other work idle for cleaner numbers.`));
      });
      clear(live).append(h("h2", { class: "mt" }, "Result on this machine"), benchView(final.result.markdown));
    } catch (err) {
      clear(live).append(errorNote(err));
    } finally {
      runBtn.disabled = false;
    }
  });

  root.append(
    pageHead("Benchmarks", "How fast each stage runs, how it scales across processes, and how long a single bond takes. Every figure is measured, with the environment stated."),
    sheet(
      "Measure on this machine",
      "A quick run takes about a minute. It is smaller than the stored full run, so expect wider intervals.",
      h("div", { class: "grid" }, field("Worker processes for the scaling test", workers)),
      h("div", { class: "actions mt" }, runBtn),
    ),
    live,
    h("h2", { class: "mt" }, "Stored full run"),
    storedBox,
  );

  try {
    const rep = await api.get("/api/reports");
    if (rep.benchmark_markdown) {
      storedBox.append(note("", "Measured earlier inside the Linux container. The environment is in the first table."), benchView(rep.benchmark_markdown));
      if (rep.stress) {
        const s = rep.stress;
        storedBox.append(sheet("Stress run", null, h("p", {}, `${fmt.int(s.bonds)} generated bonds (${fmt.n(s.input_mb, 0)} MB of JSON lines) were streamed through ${s.workers} worker processes in ${fmt.n(s.price_seconds, 1)} s, which is ${fmt.int(s.bonds_per_second)} bonds per second. The main process peaked at ${s.peak_memory_parent_mb} MB and the largest worker at ${s.peak_memory_largest_worker_mb} MB, so memory does not grow with the size of the file. ${s.errors} rows were rejected with a reason.`)));
      }
    } else {
      storedBox.append(h("div", { class: "empty" }, "No stored benchmark results were found."));
    }
  } catch (err) {
    storedBox.append(errorNote(err));
  }
}
