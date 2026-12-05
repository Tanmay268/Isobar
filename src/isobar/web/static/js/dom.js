// DOM helpers, formatting and small utilities shared by all pages.

const SVG_NS = "http://www.w3.org/2000/svg";

function append(el, kids) {
  for (const kid of kids.flat(Infinity)) {
    if (kid === null || kid === undefined || kid === false) continue;
    el.append(kid.nodeType ? kid : document.createTextNode(String(kid)));
  }
}

/** Create an element. Props: class, on<Event> handlers, dataset, for, other DOM properties or attributes. */
export function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [key, value] of Object.entries(props || {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") el.className = value;
    else if (key === "for") el.htmlFor = value;
    else if (key === "dataset") Object.assign(el.dataset, value);
    else if (key.startsWith("on") && typeof value === "function") el.addEventListener(key.slice(2).toLowerCase(), value);
    else if (key.startsWith("aria-") || key === "role" || key === "title" || key === "colspan") el.setAttribute(key, value === true ? "" : value);
    else if (key in el) el[key] = value;
    else el.setAttribute(key, value === true ? "" : value);
  }
  append(el, kids);
  return el;
}

/** Create an SVG element. */
export function s(tag, attrs, ...kids) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs || {})) {
    if (value === null || value === undefined) continue;
    el.setAttribute(key, value);
  }
  append(el, kids);
  return el;
}

export function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
  return el;
}

export function mount(el, ...kids) {
  clear(el);
  append(el, kids);
  return el;
}

// ---------- formatting ----------

const NA = "n/a";

export const fmt = {
  n(x, d = 2) {
    if (x === null || x === undefined || Number.isNaN(x)) return NA;
    return Number(x).toLocaleString("en-US", { minimumFractionDigits: d, maximumFractionDigits: d });
  },
  int(x) {
    return x === null || x === undefined ? NA : Math.round(x).toLocaleString("en-US");
  },
  fixed(x, d = 6) {
    return x === null || x === undefined ? NA : Number(x).toFixed(d);
  },
  pct(x, d = 4) {
    return x === null || x === undefined ? NA : (x * 100).toFixed(d) + "%";
  },
  bp(x, d = 2) {
    return x === null || x === undefined ? NA : (x * 1e4).toFixed(d) + " bp";
  },
  sci(x, d = 2) {
    return x === null || x === undefined ? NA : Number(x).toExponential(d);
  },
  secs(x) {
    if (x === null || x === undefined) return NA;
    if (x < 1) return (x * 1000).toFixed(0) + " ms";
    if (x < 120) return x.toFixed(1) + " s";
    return Math.floor(x / 60) + " min " + Math.round(x % 60) + " s";
  },
  rate(x) {
    return x === null || x === undefined ? NA : Math.round(x).toLocaleString("en-US") + " per second";
  },
  short(x, d = 4) {
    if (x === null || x === undefined) return NA;
    const a = Math.abs(x);
    if (a !== 0 && (a < 1e-3 || a >= 1e7)) return Number(x).toExponential(2);
    return Number(x).toFixed(d);
  },
};

// ---------- feedback ----------

export function toast(message, kind) {
  const region = document.getElementById("toasts");
  if (!region) return;
  const el = h("div", { class: "toast" + (kind === "err" ? " err" : ""), role: kind === "err" ? "alert" : "status" }, message);
  region.append(el);
  setTimeout(() => el.remove(), kind === "err" ? 9000 : 4500);
}

export async function copyText(text, label = "Copied") {
  try {
    await navigator.clipboard.writeText(text);
    toast(label);
  } catch {
    const ta = h("textarea", { value: text });
    document.body.append(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
    toast(label);
  }
}

export function download(filename, content, mime = "text/plain") {
  const blob = new Blob([content], { type: mime + ";charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = h("a", { href: url, download: filename });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function readFileText(file) {
  return new Promise((resolve, reject) => {
    const r = new FileReader();
    r.onload = () => resolve(String(r.result));
    r.onerror = () => reject(new Error("The file could not be read."));
    r.readAsText(file);
  });
}

export function debounce(fn, ms) {
  let t;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

/** A button that shows a spinner and stays disabled while an async action runs. */
export function busyButton(label, action, props = {}) {
  const btn = h("button", { type: "button", ...props }, label);
  btn.addEventListener("click", async () => {
    if (btn.disabled) return;
    btn.disabled = true;
    const original = btn.textContent;
    btn.replaceChildren(h("span", { class: "spinner", "aria-hidden": "true" }), " Working");
    try {
      await action();
    } finally {
      btn.disabled = false;
      btn.textContent = original;
    }
  });
  return btn;
}

export function errorNote(err) {
  return h("div", { class: "note err", role: "alert" }, err.message || String(err));
}

export function debounceFrame(fn) {
  let pending = false;
  return (...args) => {
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      fn(...args);
    });
  };
}
