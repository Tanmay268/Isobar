// Batch: price a file or generated bonds and explore every result.

import { api, getMeta, runJob } from "../api.js";
import { barList, histogram, scatter } from "../charts.js";
import { clear, copyText, debounce, errorNote, fmt, h, readFileText, toast } from "../dom.js";
import { checkbox, defs, field, input, note, pageHead, progress, segmented, select, sheet, table, tag } from "../ui.js";

const COLUMNS = [
  { key: "row", label: "Row", num: true },
  { key: "id", label: "ID" },
  { key: "status", label: "Status", render: (r) => tag(r.status, r.status === "ok" ? "ok" : "err") },
  { key: "message", label: "Reason", cls: "wrap", sortable: false },
  { key: "settlement_date", label: "Settlement" },
  { key: "clean_price", label: "Clean", num: true, format: (v) => fmt.fixed(v, 4) },
  { key: "dirty_price", label: "Dirty", num: true, format: (v) => fmt.fixed(v, 4) },
  { key: "accrued_interest", label: "Accrued", num: true, format: (v) => fmt.fixed(v, 4) },
  { key: "yield", label: "Yield", num: true, format: (v) => fmt.pct(v, 4) },
  { key: "modified_duration", label: "Duration", num: true, format: (v) => fmt.fixed(v, 3) },
  { key: "convexity", label: "Convexity", num: true, format: (v) => fmt.fixed(v, 2) },
  { key: "dv01", label: "DV01", num: true, format: (v) => fmt.fixed(v, 5) },
  { key: "error_bound_dirty", label: "Error bound", num: true, format: (v) => fmt.sci(v, 2) },
  { key: "z_spread", label: "Z-spread", num: true, format: (v) => (v === null ? "" : fmt.bp(v, 1)) },
  { key: "yield_to_worst", label: "Yield to worst", num: true, format: (v) => (v === null ? "" : fmt.pct(v, 4)) },
  { key: "yield_to_best", label: "Yield to best", num: true, format: (v) => (v === null ? "" : fmt.pct(v, 4)) },
];

export default async function render(root) {
  const meta = await getMeta();
  let source = "sample";
  let uploaded = { name: "", text: "" };

  // ----- controls -----
  const sampleSel = select(meta.samples.map((s) => ({ value: s.id, label: s.name })), meta.samples[0].id);
  const sampleNote = h("p", { class: "hint" });
  const syncSample = () => {
    sampleNote.textContent = sampleSel.value === "bonds.csv" ? "Uses column names such as ISIN, Coupon, DCC and YTM with rates written as percentages, and includes two rows that are rejected on purpose. Turn on 'Rates are percentages'." : "400 bonds of every kind: fixed, zero-coupon, step-up, amortizing, callable, puttable, with ex-coupon windows and several calendars. Two rows have prices that no yield can match, and are rejected.";
  };
  sampleSel.addEventListener("change", () => {
    syncSample();
    if (sampleSel.value === "bonds.csv") pct.input.checked = true;
  });
  const genN = input("number", "20000", { min: 1, max: 200000, step: 1000 });
  const genMode = select([{ value: "portfolio", label: "Portfolio (fast, up to 200,000)" }, { value: "diverse", label: "Diverse, with options and amortization (up to 2,000)" }], "portfolio");
  const genSeed = input("number", "1", { min: 0 });
  const fileIn = h("input", { type: "file", accept: ".jsonl,.ndjson,.json,.csv,.tsv,.txt", "aria-label": "Choose a bond file" });
  const paste = h("textarea", { rows: 6, placeholder: "Paste JSON lines or CSV here", spellcheck: false });
  const fileLabel = h("span", { class: "hint" }, "No file chosen.");
  fileIn.addEventListener("change", async () => {
    const f = fileIn.files[0];
    if (!f) return;
    uploaded = { name: f.name, text: await readFileText(f) };
    paste.value = "";
    fileLabel.textContent = `${f.name}, ${fmt.int(uploaded.text.length / 1024)} KB`;
  });
  const workers = input("range", String(Math.min(4, meta.cpus)), { min: 1, max: meta.cpus, step: 1 });
  const workersOut = h("span", { class: "mono" }, workers.value);
  workers.addEventListener("input", () => (workersOut.textContent = workers.value));
  const chunk = input("number", "4096", { min: 1, max: 100000 });
  const pct = checkbox("Rates are percentages", false);
  const dateFmt = input("text", "", { placeholder: "%d/%m/%Y (empty means YYYY-MM-DD)" });
  const curveSel = select([{ value: "none", label: "No curve" }, { value: "sample", label: "Sample curve" }], "none");

  const panes = {
    sample: h("div", { class: "grid" }, field("Sample file", sampleSel, null, { wide: true }), h("div", { class: "wide" }, sampleNote)),
    generate: h("div", { class: "grid" }, field("Number of bonds", genN), field("Seed", genSeed, "The same seed gives the same bonds"), field("Mix", genMode, null, { wide: true })),
    upload: h("div", { class: "grid" }, h("div", { class: "wide" }, fileIn, h("div", {}, fileLabel)), field("Or paste text", paste, "JSON lines or CSV. Column names are flexible; see the list below.", { wide: true })),
  };
  const switchSource = (v) => {
    source = v;
    for (const [k, el] of Object.entries(panes)) el.hidden = k !== v;
  };
  const sourceSeg = segmented([{ value: "sample", label: "Sample files" }, { value: "generate", label: "Generate bonds" }, { value: "upload", label: "Upload or paste" }], "sample", switchSource, "Data source");
  switchSource("sample");
  syncSample();

  const runBtn = h("button", { type: "button" }, "Price the batch");
  const status = h("div", { "aria-live": "polite" });
  const output = h("div", {});

  const columnsHelp = h("details", { class: "mt" }, h("summary", {}, "Accepted column names"), h("p", { class: "hint mt" }, "Columns are matched after lower-casing and replacing punctuation with underscores. Many synonyms work, for example ISIN or name for the label, YTM or yield for the yield, DCC or basis for the day count, price for the clean price. A value above 1 in a rate column is rejected with a hint, never guessed. Unknown CSV columns are ignored and reported. The full list of fields:"), h("p", {}, h("code", {}, meta.column_names.join(", "))));

  const controls = sheet(
    "Data",
    "Choose the bonds to price.",
    sourceSeg,
    h("div", { class: "mt" }, panes.sample, panes.generate, panes.upload),
    columnsHelp,
  );
  const options = sheet(
    "Options",
    null,
    h("div", { class: "grid" }, field("Worker processes", h("div", { class: "actions" }, workers, workersOut), "The output is identical for every value. Try several.", { wide: true }), field("Rows per chunk", chunk), field("Discount curve", curveSel, "Adds a Z-spread to every row"), field("Date format", dateFmt, "Only if dates are not YYYY-MM-DD", { wide: true }), h("div", { class: "wide" }, pct)),
  );

  async function run() {
    clear(status);
    clear(output);
    const body = { source, workers: Number(workers.value), chunk: Number(chunk.value) || 4096, percent: pct.input.checked, date_format: dateFmt.value.trim() || null };
    if (source === "sample") body.sample = sampleSel.value;
    if (source === "generate") Object.assign(body, { n: Number(genN.value), seed: Number(genSeed.value), mode: genMode.value });
    if (source === "upload") {
      const text = paste.value.trim() ? paste.value : uploaded.text;
      const name = paste.value.trim() ? (paste.value.trim().startsWith("{") ? "pasted.jsonl" : "pasted.csv") : uploaded.name;
      if (!text) return void status.append(errorNote(new Error("Choose a file or paste some rows first.")));
      Object.assign(body, { filename: name, content: text });
    }
    if (curveSel.value === "sample") body.curve = { text: await api.get("/api/samples/curve"), as_of: null };
    runBtn.disabled = true;
    const bar = h("div", {});
    status.append(bar);
    try {
      const final = await runJob("/api/batch", body, (st) => {
        const pctText = st.total ? `${fmt.int(st.done)} of ${fmt.int(st.total)} rows` : st.message || "starting";
        bar.replaceChildren(progress(st.done, st.total), h("p", { class: "hint" }, `${st.message ? st.message[0].toUpperCase() + st.message.slice(1) : "Working"}: ${pctText}, ${fmt.secs(st.seconds)} elapsed`));
      });
      clear(status);
      showResults(final);
    } catch (err) {
      clear(status).append(errorNote(err));
    } finally {
      runBtn.disabled = false;
    }
  }
  runBtn.addEventListener("click", run);

  function showResults(job) {
    const r = job.result;
    const st = r.stats;
    const hist = st.histograms;
    clear(output);
    const digest = h("code", { style: "overflow-wrap:anywhere" }, r.digest);
    output.append(
      sheet(
        "Result",
        `${r.label}`,
        r.errors ? note("warn", `${fmt.int(r.errors)} of ${fmt.int(r.rows)} rows were rejected. The engine reports each one with a reason and carries on. See the reasons below.`) : note("ok", "Every row was priced."),
        defs([
          { label: "Rows read", value: fmt.int(r.rows) },
          { label: "Priced", value: fmt.int(r.priced) },
          { label: "Rejected", value: fmt.int(r.errors) },
          { label: "Time", value: fmt.secs(r.seconds) },
          { label: "Throughput", value: fmt.rate(r.rows_per_second), hint: "Includes parsing, validating, compiling schedules and pricing." },
          { label: "Workers and chunk", value: `${r.workers} workers, ${fmt.int(r.chunk)} rows` },
          st.solved_from_price ? { label: "Yields solved from a price", value: fmt.int(st.solved_from_price) } : { label: "x", value: undefined },
          st.with_yield_to_worst ? { label: "With yield to worst", value: fmt.int(st.with_yield_to_worst) } : { label: "x", value: undefined },
          st.with_yield_to_best ? { label: "With yield to best", value: fmt.int(st.with_yield_to_best) } : { label: "x", value: undefined },
          r.ignored_columns.length ? { label: "Ignored columns", value: r.ignored_columns.join(", ") } : { label: "x", value: undefined },
        ]),
        h("div", { class: "mt" }, h("div", { class: "label" }, "Output digest"), h("p", {}, digest, " ", h("button", { type: "button", class: "ghost small", onClick: () => copyText(r.digest, "Digest copied") }, "Copy")), h("p", { class: "hint" }, "SHA-256 over every output value. It does not change with the number of workers or the chunk size. Use the check below to see that.")),
        h("div", { class: "actions mt" }, h("a", { class: "btn secondary", href: `/api/jobs/${job.id}/download?format=csv`, download: "" }, "Download CSV"), h("a", { class: "btn secondary", href: `/api/jobs/${job.id}/download?format=jsonl`, download: "" }, "Download JSON lines")),
      ),
    );

    if (st.error_reasons.length) {
      output.append(sheet("Rejected rows", "Why rows were not priced.", barList({ items: st.error_reasons.map((e) => ({ label: e.reason, value: e.count, cls: "err" })), format: (v) => fmt.int(v) })));
    }

    const charts = [];
    const hc = (title, hh, opts, note_) => hh && charts.push(h("div", {}, h("p", { class: "chart-title" }, title), histogram({ counts: hh.counts, edges: opts.scale ? hh.edges.map(opts.scale) : hh.edges, xFormat: opts.format, xLabel: opts.label, label: title }), note_ ? h("p", { class: "chart-note" }, note_ + (hh.outside ? ` ${fmt.int(hh.outside)} extreme values outside the 1st to 99th percentile are not drawn.` : "")) : null));
    hc("Yield", hist.yield, { scale: (v) => v * 100, format: (v) => v.toFixed(1) + "%", label: "Yield" }, hist.yield ? `Median ${fmt.pct(hist.yield.median, 3)}, 5th to 95th percentile ${fmt.pct(hist.yield.p05, 2)} to ${fmt.pct(hist.yield.p95, 2)}.` : null);
    hc("Clean price", hist.clean_price, { format: (v) => v.toFixed(0), label: "Per 100" }, hist.clean_price ? `Median ${fmt.fixed(hist.clean_price.median, 2)}.` : null);
    hc("Modified duration", hist.modified_duration, { format: (v) => v.toFixed(1), label: "Years" }, hist.modified_duration ? `Median ${fmt.fixed(hist.modified_duration.median, 2)} years.` : null);
    hc("Numerical error bound", hist.error_bound_dirty, { format: (v) => "1e" + Math.round(v), label: "Error bound per 100 (log scale)" }, hist.error_bound_dirty ? `The largest bound in this batch is ${fmt.sci(10 ** hist.error_bound_dirty.max, 1)}.` : null);
    if (st.scatter.length) {
      charts.push(h("div", {}, h("p", { class: "chart-title" }, "Duration against yield"), scatter({ points: st.scatter.map((p) => [p[0] * 100, p[2]]), xLabel: "Yield (%)", yLabel: "Modified duration", xFormat: (v) => v.toFixed(1), yFormat: (v) => v.toFixed(0), label: "Duration against yield" }), h("p", { class: "chart-note" }, `A sample of up to 1,500 priced rows.`)));
    }
    if (charts.length) output.append(sheet("Distributions", "Every priced row contributes.", h("div", { class: "chart-grid" }, charts)));

    output.append(rowsSheet(job.id, r));
    output.append(determinismSheet(job.id, r));
  }

  function rowsSheet(jobId, r) {
    const state = { sort: "row", dir: "asc", status: "all", q: "", offset: 0, limit: 25 };
    const body = h("div", {});
    const search = input("search", "", { placeholder: "Search by ID or reason", "aria-label": "Search rows" });
    const statusSel = select([{ value: "all", label: "All rows" }, { value: "ok", label: "Priced" }, { value: "error", label: "Rejected" }], "all", { "aria-label": "Filter by status" });
    const pager = h("div", { class: "actions mt" });
    async function load() {
      const qs = new URLSearchParams({ sort: state.sort, dir: state.dir, status: state.status, q: state.q, offset: state.offset, limit: state.limit });
      try {
        const page = await api.get(`/api/jobs/${jobId}/rows?${qs}`);
        body.replaceChildren(
          page.rows.length ? table(COLUMNS, page.rows, { sort: { key: state.sort, dir: state.dir }, caption: "Batch results", onSort: (k) => { state.dir = state.sort === k && state.dir === "asc" ? "desc" : "asc"; state.sort = k; state.offset = 0; load(); }, rowClass: (row) => (row.status === "ok" ? "" : "moved") }) : h("div", { class: "empty" }, "No rows match."),
        );
        const from = page.total ? page.offset + 1 : 0;
        const to = Math.min(page.total, page.offset + page.limit);
        pager.replaceChildren(
          h("button", { type: "button", class: "secondary small", disabled: page.offset === 0, onClick: () => { state.offset = Math.max(0, state.offset - state.limit); load(); } }, "Previous"),
          h("span", { class: "muted" }, `${fmt.int(from)} to ${fmt.int(to)} of ${fmt.int(page.total)}`),
          h("button", { type: "button", class: "secondary small", disabled: to >= page.total, onClick: () => { state.offset += state.limit; load(); } }, "Next"),
        );
      } catch (err) {
        body.replaceChildren(errorNote(err));
      }
    }
    search.addEventListener("input", debounce(() => { state.q = search.value; state.offset = 0; load(); }, 250));
    statusSel.addEventListener("change", () => { state.status = statusSel.value; state.offset = 0; load(); });
    load();
    return sheet("Rows", r.truncated ? `The table shows the first ${fmt.int(r.view_rows)} rows. Downloads contain all rows.` : "Click a column heading to sort.", h("div", { class: "actions" }, h("div", { style: "flex:1;min-width:12rem" }, search), h("div", { style: "min-width:10rem" }, statusSel)), h("div", { class: "mt" }, body), pager);
  }

  function determinismSheet(jobId, r) {
    const out = h("div", {});
    const btn = h("button", { type: "button", class: "secondary" }, "Run this file with other worker counts");
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      out.replaceChildren(h("p", { class: "hint" }, "Running"));
      try {
        const final = await runJob("/api/determinism", { job: jobId }, (st) => {
          const runs = st.result.runs || [];
          out.replaceChildren(progress(st.done, st.total), h("p", { class: "hint" }, `${runs.length} of ${st.total} runs finished`));
        });
        const res = final.result;
        out.replaceChildren(
          res.identical ? note("ok", `All ${res.runs.length} runs produced the same digest, so worker count and chunk size do not change a single output value.`) : note("err", "The digests differ. This should never happen; please report it."),
          table([{ key: "workers", label: "Workers", num: true }, { key: "chunk", label: "Chunk", num: true }, { key: "seconds", label: "Time", num: true, format: (v) => fmt.secs(v) }, { key: "digest", label: "Digest", render: (x) => h("code", {}, x.digest.slice(0, 24) + "...") }], res.runs),
        );
      } catch (err) {
        out.replaceChildren(errorNote(err));
      } finally {
        btn.disabled = false;
      }
    });
    return sheet("Determinism", "The same bonds priced in different ways must give identical output.", h("div", { class: "actions" }, btn), h("div", { class: "mt" }, out));
  }

  root.append(
    pageHead("Batch pricing", "Price many bonds at once. The batch runs on worker processes, streams its output, and reports every rejected row with its reason."),
    h("div", { class: "cols-2" }, controls, options),
    h("div", { class: "actions mt" }, runBtn),
    h("div", { class: "mt" }, status),
    h("div", { class: "mt" }, output),
  );
}
