// SVG charts. No libraries: every chart is drawn from the data it is given.

import { h, s } from "./dom.js";


function niceStep(range, count) {
  const raw = range / Math.max(1, count);
  const mag = 10 ** Math.floor(Math.log10(raw));
  const norm = raw / mag;
  return (norm < 1.5 ? 1 : norm < 3 ? 2 : norm < 7 ? 5 : 10) * mag;
}

export function niceTicks(min, max, count = 5) {
  if (!(max > min)) return [min];
  const step = niceStep(max - min, count);
  const out = [];
  for (let v = Math.ceil(min / step - 1e-9) * step; v <= max + step * 1e-9; v += step) out.push(Number(v.toPrecision(12)));
  return out;
}

function decimals(ticks) {
  if (ticks.length < 2) return 2;
  const step = Math.abs(ticks[1] - ticks[0]);
  return Math.max(0, Math.min(10, Math.ceil(-Math.log10(step) + 1e-9)));
}

function tickFormatter(ticks, custom) {
  if (custom) return custom;
  const d = decimals(ticks);
  return (v) => Number(v).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
}

function extent(values, pad = 0) {
  let lo = Infinity;
  let hi = -Infinity;
  for (const v of values) {
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  if (!Number.isFinite(lo)) return [0, 1];
  if (lo === hi) return [lo - 1, hi + 1];
  const p = (hi - lo) * pad;
  return [lo - p, hi + p];
}

function frame(W, height, margin) {
  const m = { l: 58, r: 14, t: 12, b: 36, ...margin };
  const svg = s("svg", { viewBox: `0 0 ${W} ${height}`, class: "chart", role: "img", preserveAspectRatio: "xMidYMid meet" });
  return { svg, m, x0: m.l, x1: W - m.r, y0: m.t, y1: height - m.b };
}

function axes(svg, f, xs, ys, fx, fy, xLabel, yLabel, sx, sy) {
  for (const t of ys) svg.append(s("line", { class: "grid-line", x1: f.x0, x2: f.x1, y1: sy(t), y2: sy(t) }), s("text", { x: f.x0 - 6, y: sy(t) + 4, "text-anchor": "end" }, fy(t)));
  for (const t of xs) svg.append(s("line", { class: "grid-line", x1: sx(t), x2: sx(t), y1: f.y0, y2: f.y1 }), s("text", { x: sx(t), y: f.y1 + 16, "text-anchor": "middle" }, fx(t)));
  svg.append(s("line", { class: "axis", x1: f.x0, x2: f.x1, y1: f.y1, y2: f.y1 }), s("line", { class: "axis", x1: f.x0, x2: f.x0, y1: f.y0, y2: f.y1 }));
  if (xLabel) svg.append(s("text", { x: (f.x0 + f.x1) / 2, y: f.y1 + 32, "text-anchor": "middle" }, xLabel));
  if (yLabel) svg.append(s("text", { x: 12, y: (f.y0 + f.y1) / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${(f.y0 + f.y1) / 2})` }, yLabel));
}

function legend(series) {
  const items = series.filter((x) => x.name);
  if (!items.length) return null;
  return h("ul", { class: "legend" }, items.map((x) => h("li", { style: `color:${x.color || "var(--blue)"}` }, h("i", {}), h("span", { style: "color:var(--ink-2)" }, x.name))));
}

/** Line chart. series: [{name, points:[[x,y]], color, dash, width}]. markers: [{x, y, label}]. */
function drawLine(opts, W) {
  const { series, xLabel, yLabel, markers = [], height = 280, label = "Line chart", vlines = [] } = opts;
  const f = frame(W, height, opts.margin);
  f.svg.setAttribute("aria-label", label);
  const all = series.flatMap((x) => x.points);
  const [xmin, xmax] = opts.xRange || extent(all.map((p) => p[0]));
  const [ymin, ymax] = opts.yRange || extent(all.map((p) => p[1]), 0.06);
  const xt = niceTicks(xmin, xmax, 6);
  const yt = niceTicks(ymin, ymax, 5);
  const sx = (v) => f.x0 + ((v - xmin) / (xmax - xmin)) * (f.x1 - f.x0);
  const sy = (v) => f.y1 - ((v - ymin) / (ymax - ymin)) * (f.y1 - f.y0);
  axes(f.svg, f, xt, yt, tickFormatter(xt, opts.xFormat), tickFormatter(yt, opts.yFormat), xLabel, yLabel, sx, sy);
  for (const v of vlines) {
    f.svg.append(s("line", { x1: sx(v.x), x2: sx(v.x), y1: f.y0, y2: f.y1, stroke: v.color || "var(--amber)", "stroke-dasharray": "4 3" }));
    if (v.label) f.svg.append(s("text", { x: sx(v.x) + 4, y: f.y0 + 10 }, v.label));
  }
  for (const ser of series) {
    const d = ser.points.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join(" ");
    f.svg.append(s("path", { class: "series", d, stroke: ser.color || "var(--blue)", "stroke-dasharray": ser.dash || null, "stroke-width": ser.width || 2 }));
  }
  for (const m of markers) {
    f.svg.append(s("circle", { class: "quote", cx: sx(m.x), cy: sy(m.y), r: 5.5 }));
    if (m.label) f.svg.append(s("text", { class: "label-strong", x: Math.min(sx(m.x) + 9, f.x1 - 80), y: sy(m.y) - 9 }, m.label));
  }
  const first = series[0] && series[0].points;
  if (opts.hover !== false && first && first.length) {
    const guide = s("line", { y1: f.y0, y2: f.y1, stroke: "var(--ink-3)", "stroke-dasharray": "2 3", visibility: "hidden" });
    const readout = s("text", { class: "label-strong", x: f.x0 + 6, y: f.y0 + 11 }, "");
    const overlay = s("rect", { x: f.x0, y: f.y0, width: f.x1 - f.x0, height: f.y1 - f.y0, fill: "transparent" });
    const hx = opts.hoverX || tickFormatter(xt, opts.xFormat);
    const hy = opts.hoverY || tickFormatter(yt, opts.yFormat);
    overlay.addEventListener("pointermove", (e) => {
      const r = f.svg.getBoundingClientRect();
      const vx = ((e.clientX - r.left) / r.width) * W;
      const xv = xmin + ((vx - f.x0) / (f.x1 - f.x0)) * (xmax - xmin);
      let best = first[0];
      for (const p of first) if (Math.abs(p[0] - xv) < Math.abs(best[0] - xv)) best = p;
      guide.setAttribute("x1", sx(best[0]));
      guide.setAttribute("x2", sx(best[0]));
      guide.setAttribute("visibility", "visible");
      readout.textContent = `${xLabel || "x"} ${hx(best[0])}   ${yLabel || "y"} ${hy(best[1])}`;
    });
    overlay.addEventListener("pointerleave", () => {
      guide.setAttribute("visibility", "hidden");
      readout.textContent = "";
    });
    f.svg.append(guide, readout, overlay);
  }
  return h("div", {}, f.svg, legend(series));
}

/** Histogram from counts and bin edges. bands: [{from, to}], vlines: [{x, label}]. */
function drawHistogram(opts, W) {
  const { counts, edges, xLabel, yLabel = "Count", height = 220, label = "Histogram", bands = [], vlines = [], cls = "" } = opts;
  const f = frame(W, height, opts.margin);
  f.svg.setAttribute("aria-label", label);
  const xmin = edges[0];
  const xmax = edges[edges.length - 1];
  const ymax = Math.max(1, ...counts);
  const xt = niceTicks(xmin, xmax, 6);
  const yt = niceTicks(0, ymax * 1.05, 4);
  const sx = (v) => f.x0 + ((v - xmin) / (xmax - xmin)) * (f.x1 - f.x0);
  const sy = (v) => f.y1 - (v / (ymax * 1.05)) * (f.y1 - f.y0);
  axes(f.svg, f, xt, yt, tickFormatter(xt, opts.xFormat), (v) => Math.round(v).toLocaleString("en-US"), xLabel, yLabel, sx, sy);
  for (const b of bands) f.svg.append(s("rect", { class: "band", x: sx(b.from), y: f.y0, width: Math.max(0, sx(b.to) - sx(b.from)), height: f.y1 - f.y0 }));
  counts.forEach((c, i) => {
    const x = sx(edges[i]);
    const w = Math.max(1, sx(edges[i + 1]) - x - 1);
    const bar = s("rect", { class: "bar " + cls, x, y: sy(c), width: w, height: Math.max(0, f.y1 - sy(c)) }, s("title", {}, `${c.toLocaleString("en-US")} between ${edges[i].toPrecision(4)} and ${edges[i + 1].toPrecision(4)}`));
    f.svg.append(bar);
  });
  for (const v of vlines) {
    f.svg.append(s("line", { x1: sx(v.x), x2: sx(v.x), y1: f.y0, y2: f.y1, stroke: v.color || "var(--amber)", "stroke-width": 2 }));
    if (v.label) f.svg.append(s("text", { class: "label-strong", x: Math.min(sx(v.x) + 5, f.x1 - 60), y: f.y0 + 11 }, v.label));
  }
  return h("div", {}, f.svg);
}

/** Scatter plot with an optional line. points: [[x, y]]. */
function drawScatter(opts, W) {
  const { points, xLabel, yLabel, height = 280, label = "Scatter plot", lines = [] } = opts;
  const f = frame(W, height, opts.margin);
  f.svg.setAttribute("aria-label", label);
  const [xmin, xmax] = extent(points.map((p) => p[0]), 0.04);
  const [ymin, ymax] = extent(points.map((p) => p[1]), 0.06);
  const xt = niceTicks(xmin, xmax, 6);
  const yt = niceTicks(ymin, ymax, 5);
  const sx = (v) => f.x0 + ((v - xmin) / (xmax - xmin)) * (f.x1 - f.x0);
  const sy = (v) => f.y1 - ((v - ymin) / (ymax - ymin)) * (f.y1 - f.y0);
  axes(f.svg, f, xt, yt, tickFormatter(xt, opts.xFormat), tickFormatter(yt, opts.yFormat), xLabel, yLabel, sx, sy);
  for (const p of points) f.svg.append(s("circle", { class: "dot", cx: sx(p[0]), cy: sy(p[1]), r: 2.6 }));
  for (const ln of lines) {
    const d = ln.points.map((p, i) => `${i ? "L" : "M"}${sx(p[0]).toFixed(1)},${sy(p[1]).toFixed(1)}`).join(" ");
    f.svg.append(s("path", { class: "series", d, stroke: ln.color || "var(--amber)", "stroke-dasharray": ln.dash || null }));
  }
  return h("div", {}, f.svg, legend(lines));
}

/** Grouped columns, for example one bar per payment date. series: [{name, values, cls}]. */
function drawColumns(opts, W) {
  const { labels, series, yLabel, height = 260, label = "Column chart" } = opts;
  const f = frame(W, height, opts.margin);
  f.svg.setAttribute("aria-label", label);
  const ymax = Math.max(...series.flatMap((x) => x.values), 1e-12);
  const yt = niceTicks(0, ymax * 1.08, 5);
  const n = labels.length;
  const slot = (f.x1 - f.x0) / n;
  const sy = (v) => f.y1 - (v / (ymax * 1.08)) * (f.y1 - f.y0);
  const fy = tickFormatter(yt, opts.yFormat);
  for (const t of yt) f.svg.append(s("line", { class: "grid-line", x1: f.x0, x2: f.x1, y1: sy(t), y2: sy(t) }), s("text", { x: f.x0 - 6, y: sy(t) + 4, "text-anchor": "end" }, fy(t)));
  f.svg.append(s("line", { class: "axis", x1: f.x0, x2: f.x1, y1: f.y1, y2: f.y1 }));
  const every = Math.max(1, Math.ceil(n / 8));
  const gw = Math.max(0.6, (slot * 0.8) / series.length);
  labels.forEach((lb, i) => {
    series.forEach((ser, k) => {
      const v = ser.values[i];
      f.svg.append(s("rect", { class: "bar " + (ser.cls || ""), x: f.x0 + i * slot + slot * 0.1 + k * gw, y: sy(v), width: gw, height: Math.max(0, f.y1 - sy(v)) }, s("title", {}, `${lb}: ${ser.name} ${fy(v)}`)));
    });
    if (i % every === 0) f.svg.append(s("text", { x: f.x0 + i * slot + slot / 2, y: f.y1 + 16, "text-anchor": "middle" }, lb));
  });
  if (yLabel) f.svg.append(s("text", { x: 12, y: (f.y0 + f.y1) / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${(f.y0 + f.y1) / 2})` }, yLabel));
  const lg = h("ul", { class: "legend" }, series.map((x) => h("li", {}, h("i", { style: `color:${x.cls === "alt" ? "var(--green)" : x.cls === "warn" ? "var(--amber)" : "var(--blue)"}` }), x.name)));
  return h("div", {}, f.svg, lg);
}

/** Horizontal bars as HTML so labels wrap on small screens. items: [{label, value, note, cls}]. */
export function barList(opts) {
  const { items, format = (v) => String(v), max } = opts;
  const top = max || Math.max(...items.map((i) => i.value), 1e-12);
  return h(
    "div",
    { class: "barlist" },
    items.map((it) =>
      h(
        "div",
        { class: "barrow" },
        h("div", { class: "barlabel" }, it.label, it.note ? h("div", { class: "hint" }, it.note) : null),
        h("div", { class: "bartrack", role: "img", "aria-label": `${it.label}: ${format(it.value)}` }, h("div", { class: "barfill " + (it.cls || ""), style: `width:${Math.max(0.8, (it.value / top) * 100)}%` })),
        h("div", { class: "barvalue mono" }, format(it.value)),
      ),
    ),
  );
}

/**
 * The error-bound gauge. The axis is magnified so that the guaranteed numerical error, which is far
 * too small to see on a price scale, becomes a readable interval around the price.
 */
function drawGauge(price, bound, unit, W) {
  const hgt = 74;
  const f = frame(W, hgt, { l: 16, r: 16, t: 10, b: 24 });
  f.svg.setAttribute("aria-label", `Price ${price} with a numerical error of at most ${bound} ${unit}`);
  const span = bound * 3;
  const sx = (v) => f.x0 + ((v - (price - span)) / (2 * span)) * (f.x1 - f.x0);
  const mid = (f.y0 + f.y1) / 2;
  f.svg.append(
    s("line", { class: "axis", x1: f.x0, x2: f.x1, y1: mid, y2: mid }),
    s("rect", { class: "band", x: sx(price - bound), y: mid - 14, width: sx(price + bound) - sx(price - bound), height: 28, style: "opacity:0.3" }),
    s("line", { x1: sx(price - bound), x2: sx(price - bound), y1: mid - 20, y2: mid + 20, stroke: "var(--blue)", "stroke-width": 2 }),
    s("line", { x1: sx(price + bound), x2: sx(price + bound), y1: mid - 20, y2: mid + 20, stroke: "var(--blue)", "stroke-width": 2 }),
    s("circle", { class: "quote", cx: sx(price), cy: mid, r: 6 }),
    s("text", { x: f.x0, y: f.y1 + 16, "text-anchor": "start" }, `-${span.toExponential(1)}`),
    s("text", { x: f.x1, y: f.y1 + 16, "text-anchor": "end" }, `+${span.toExponential(1)}`),
    s("text", { x: sx(price + bound) + 6, y: f.y0 + 8, class: "label-strong" }, "range"),
  );
  const digits = Math.max(6, Math.min(16, Math.ceil(-Math.log10(bound)) + 3));
  const numbers = h(
    "dl",
    { class: "gauge-values" },
    h("div", {}, h("dt", {}, "Lowest possible value"), h("dd", {}, (price - bound).toFixed(digits))),
    h("div", {}, h("dt", {}, "Computed price"), h("dd", {}, price.toFixed(digits))),
    h("div", {}, h("dt", {}, "Highest possible value"), h("dd", {}, (price + bound).toFixed(digits))),
  );
  return h("div", {}, f.svg, numbers);
}

/** Draw a chart at the real width of its container, and redraw when that width changes. */
function fit(draw) {
  const box = h("div", { class: "chart-box" });
  let last = 0;
  const paint = () => {
    const w = Math.max(280, Math.round(box.clientWidth || 640));
    if (last && Math.abs(w - last) < 12) return;
    last = w;
    box.replaceChildren(draw(w));
  };
  paint();
  if (typeof ResizeObserver !== "undefined") new ResizeObserver(paint).observe(box);
  return box;
}

export const lineChart = (opts) => fit((W) => drawLine(opts, W));
export const histogram = (opts) => fit((W) => drawHistogram(opts, W));
export const scatter = (opts) => fit((W) => drawScatter(opts, W));
export const columnChart = (opts) => fit((W) => drawColumns(opts, W));
export const boundGauge = (price, bound, unit = "per 100") => fit((W) => drawGauge(price, bound, unit, W));
