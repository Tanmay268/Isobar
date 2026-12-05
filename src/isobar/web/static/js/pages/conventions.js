// Conventions: day-count calculator and business-day calendar explorer.

import { api, getMeta } from "../api.js";
import { barList } from "../charts.js";
import { clear, errorNote, fmt, h } from "../dom.js";
import { field, input, note, pageHead, select, sheet, table, tag } from "../ui.js";

function dayCountSheet(meta) {
  const start = input("date", "2024-01-31");
  const end = input("date", "2025-03-15");
  const refStart = input("date", "");
  const refEnd = input("date", "");
  const freq = select([{ value: "", label: "None" }, ...meta.frequencies.map((f) => ({ value: String(f), label: `${f} per year` }))], "");
  const out = h("div", { "aria-live": "polite" });
  const go = async () => {
    try {
      const body = { start: start.value, end: end.value, ref_start: refStart.value || null, ref_end: refEnd.value || null, frequency: freq.value ? Number(freq.value) : null };
      const res = await api.post("/api/daycount", body);
      const rows = res.rows;
      clear(out).append(
        table([{ key: "day_count", label: "Convention" }, { key: "days", label: "Days", num: true, format: (v) => (v === null ? "n/a" : fmt.int(v)) }, { key: "year_fraction", label: "Year fraction", num: true, format: (v) => (v === null ? "n/a" : fmt.fixed(v, 8)) }, { key: "note", label: "Note", cls: "wrap" }], rows),
        h("div", { class: "mt" }, barList({ items: rows.filter((r) => r.year_fraction !== null).map((r) => ({ label: r.day_count, value: r.year_fraction })), format: (v) => v.toFixed(5), max: Math.max(...rows.map((r) => r.year_fraction || 0)) * 1.05 })),
        h("p", { class: "hint" }, "The bars share one scale, so the differences between conventions are visible. 30/360 variants treat every month as 30 days. ACT/360 and ACT/365F divide the real number of days by a fixed year. ACT/ACT ISDA splits the period at calendar-year boundaries. ACT/ACT ICMA counts coupon periods and therefore needs a reference period."),
      );
    } catch (err) {
      clear(out).append(errorNote(err));
    }
  };
  for (const el of [start, end, refStart, refEnd, freq]) el.addEventListener("change", go);
  go();
  return sheet(
    "Day counts",
    "How much time passes between two dates depends on the convention.",
    h("div", { class: "grid" }, field("Start date", start), field("End date", end), field("ICMA reference start", refStart, "Optional"), field("ICMA reference end", refEnd, "Optional"), field("Payments per year", freq, "For ACT/ACT ICMA")),
    h("div", { class: "mt" }, out),
  );
}

function calendarSheet(meta) {
  const cal = select(meta.calendars, meta.calendars.includes("sample_holidays") ? "sample_holidays" : meta.calendars[0]);
  const date = input("date", "2025-12-25");
  const extra = h("textarea", { rows: 3, placeholder: "2025-12-26\n2025-12-29", spellcheck: false, "aria-label": "Extra holidays, one per line" });
  const out = h("div", { "aria-live": "polite" });
  const go = async () => {
    try {
      const holidays = extra.value.split(/[\s,]+/).filter(Boolean);
      const res = await api.post("/api/calendar", { calendar: cal.value, date: date.value, holidays });
      const strip = res.strip;
      const first = strip[0];
      const lead = (new Date(first.date + "T00:00:00Z").getUTCDay() + 6) % 7;
      const cells = [...Array(lead).fill(null), ...strip];
      clear(out).append(
        table([{ key: "convention", label: "Business-day rule", render: (r) => r.convention.replaceAll("_", " ") }, { key: "date", label: "Adjusted date" }, { key: "moved_days", label: "Moved", render: (r) => (r.moved_days ? tag(`${r.moved_days > 0 ? "+" : ""}${r.moved_days} days`, "warn") : tag("not moved", "ok")) }], res.adjusted),
        h("p", { class: "label mt" }, "The days around the date"),
        h("div", { class: "day-strip", role: "list" }, ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => h("div", { class: "hint", style: "text-align:center" }, d)), cells.map((c) => (c ? h("div", { role: "listitem", class: "day " + (c.reason || "") + (c.selected ? " selected" : ""), title: `${c.date}, ${c.weekday}${c.reason ? ", " + c.reason : ""}` }, h("b", {}, c.date.slice(8)), c.reason || (c.business_day ? "open" : "")) : h("div", {})))),
        h("p", { class: "hint" }, "Grey days are weekends, amber days are holidays, the outlined day is the date you chose. Following moves forward to the next open day. Preceding moves back. The modified rules do the same unless that crosses into another month, in which case they go the other way."),
      );
    } catch (err) {
      clear(out).append(errorNote(err));
    }
  };
  for (const el of [cal, date, extra]) el.addEventListener("change", go);
  go();
  return sheet(
    "Business-day rules",
    "A payment date that falls on a weekend or holiday moves. The rule decides where.",
    h("div", { class: "grid" }, field("Holiday calendar", cal, "The shipped sample calendar is fictional. Add your own holidays below."), field("Date", date), field("Extra holidays", extra, "One date per line, YYYY-MM-DD", { wide: true })),
    h("div", { class: "mt" }, out),
  );
}

export default async function render(root) {
  const meta = await getMeta();
  root.append(pageHead("Conventions", "Two of the choices that change a bond's price most: how time between dates is counted, and where payments on non-business days move."), note("", "Both tools call the same functions the pricing engine uses, so what you see here is what the engine does."), dayCountSheet(meta), calendarSheet(meta));
}
