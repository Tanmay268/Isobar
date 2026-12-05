// Reusable interface pieces: page heads, sheets, tabs, tables, fields.

import { h } from "./dom.js";

export function pageHead(title, description) {
  return h("div", { class: "page-head" }, h("h1", {}, title), description ? h("p", {}, description) : null);
}

/** A sheet: a titled panel. */
export function sheet(title, subtitle, ...body) {
  return h("section", { class: "sheet" }, title || subtitle ? h("header", {}, title ? h("h2", {}, title) : null, subtitle ? h("p", {}, subtitle) : null) : null, ...body);
}

export function note(kind, ...kids) {
  return h("div", { class: "note " + (kind || ""), role: kind === "err" ? "alert" : null }, ...kids);
}

export function tag(text, kind) {
  return h("span", { class: "tag " + (kind || "") }, text);
}

/** Accessible tabs. panels: [{id, label, render: () => Node, hidden?}]. Returns {root, select(id)}. */
export function tabs(panels, initial) {
  const visible = panels.filter((p) => !p.hidden);
  const list = h("div", { class: "tabs", role: "tablist" });
  const body = h("div", { class: "tabpanel", role: "tabpanel", tabindex: 0 });
  const root = h("div", {}, list, body);
  const rendered = new Map();
  let current = null;
  const buttons = new Map();
  function select(id) {
    current = id;
    for (const [pid, btn] of buttons) {
      btn.setAttribute("aria-selected", String(pid === id));
      btn.tabIndex = pid === id ? 0 : -1;
    }
    if (!rendered.has(id)) rendered.set(id, visible.find((p) => p.id === id).render());
    body.replaceChildren(rendered.get(id));
  }
  visible.forEach((p, i) => {
    const btn = h("button", { type: "button", role: "tab", id: "tab-" + p.id, "aria-selected": "false", onClick: () => select(p.id) }, p.label);
    btn.addEventListener("keydown", (e) => {
      const k = e.key;
      if (k !== "ArrowRight" && k !== "ArrowLeft") return;
      const next = visible[(i + (k === "ArrowRight" ? 1 : visible.length - 1)) % visible.length];
      select(next.id);
      buttons.get(next.id).focus();
    });
    buttons.set(p.id, btn);
    list.append(btn);
  });
  select(initial && visible.some((p) => p.id === initial) ? initial : visible[0].id);
  return { root, select, current: () => current };
}

/**
 * A table. columns: [{key, label, num, render(row), format(value), cls}].
 * Options: rowClass(row), sort {key, dir, onSort(key)}, caption.
 */
export function table(columns, rows, opts = {}) {
  const head = h(
    "tr",
    {},
    columns.map((c) => {
      const content = opts.onSort && c.sortable !== false ? h("button", { type: "button", onClick: () => opts.onSort(c.key), title: `Sort by ${c.label}` }, c.label, opts.sort && opts.sort.key === c.key ? (opts.sort.dir === "desc" ? " (descending)" : " (ascending)") : "") : c.label;
      return h("th", { class: c.num ? "num" : "", scope: "col", "aria-sort": opts.sort && opts.sort.key === c.key ? (opts.sort.dir === "desc" ? "descending" : "ascending") : null }, content);
    }),
  );
  const body = rows.map((row) =>
    h(
      "tr",
      { class: opts.rowClass ? opts.rowClass(row) : "" },
      columns.map((c) => {
        const value = c.render ? c.render(row) : c.format ? c.format(row[c.key]) : row[c.key];
        return h("td", { class: (c.num ? "num " : "") + (c.cls || "") }, value === null || value === undefined ? "n/a" : value);
      }),
    ),
  );
  return h("div", { class: "table-wrap" }, h("table", {}, opts.caption ? h("caption", { class: "sr-only" }, opts.caption) : null, h("thead", {}, head), h("tbody", {}, body)));
}

/** Definition list of label and value pairs. items: [{label, value, hint}]. */
export function defs(items) {
  return h(
    "dl",
    { class: "defs" },
    items
      .filter((i) => i.value !== undefined)
      .map((i) => h("div", {}, h("dt", {}, i.hint ? h("abbr", { title: i.hint }, i.label) : i.label), h("dd", {}, i.value === null ? "n/a" : i.value))),
  );
}

let idCounter = 0;
export function uid(prefix = "f") {
  return `${prefix}${++idCounter}`;
}

/** A labelled field. `control` is an input, select or textarea. */
export function field(label, control, hint, opts = {}) {
  if (!control.id) control.id = uid();
  const errorId = control.id + "-err";
  const err = h("div", { class: "field-error", id: errorId, role: "alert" });
  control.setAttribute("aria-describedby", errorId);
  const el = h("div", { class: "field " + (opts.wide ? "wide" : "") }, h("label", { for: control.id }, label), control, hint ? h("div", { class: "hint" }, hint) : null, err);
  el.setError = (message) => {
    err.textContent = message || "";
    if (message) control.setAttribute("aria-invalid", "true");
    else control.removeAttribute("aria-invalid");
  };
  return el;
}

export function select(options, value, props = {}) {
  const el = h("select", props, options.map((o) => (typeof o === "string" ? h("option", { value: o }, o) : h("option", { value: o.value }, o.label))));
  if (value !== undefined) el.value = value;
  return el;
}

export function input(type, value, props = {}) {
  return h("input", { type, value: value ?? "", ...props });
}

export function checkbox(label, checked, props = {}) {
  const box = h("input", { type: "checkbox", checked: !!checked, ...props });
  const wrap = h("label", { class: "check" }, box, label);
  wrap.input = box;
  return wrap;
}

/** A segmented control. options: [{value, label}]. */
export function segmented(options, value, onChange, label) {
  const root = h("div", { class: "seg", role: "group", "aria-label": label });
  let current = value;
  const buttons = options.map((o) =>
    h("button", { type: "button", "aria-pressed": String(o.value === value), onClick: () => set(o.value, true) }, o.label),
  );
  function set(v, notify) {
    current = v;
    options.forEach((o, i) => buttons[i].setAttribute("aria-pressed", String(o.value === v)));
    if (notify) onChange(v);
  }
  root.append(...buttons);
  root.set = (v) => set(v, false);
  root.value = () => current;
  return root;
}

export function progress(done, total) {
  const pct = total > 0 ? Math.min(100, (done / total) * 100) : 0;
  const bar = h("div", { class: "progress" + (total > 0 ? "" : " indeterminate"), role: "progressbar", "aria-valuemin": 0, "aria-valuemax": 100, "aria-valuenow": Math.round(pct) }, h("span", { style: total > 0 ? `width:${pct}%` : "" }));
  return bar;
}

/** Number input parsing that reports a message instead of silently producing NaN. */
export function num(el, name) {
  const raw = String(el.value).trim();
  if (raw === "") return null;
  const v = Number(raw.replace(/,/g, ""));
  if (!Number.isFinite(v)) throw Object.assign(new Error(`${name} must be a number.`), { field: name });
  return v;
}
