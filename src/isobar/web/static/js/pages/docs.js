// Documents: the project documentation, rendered in place.

import { api } from "../api.js";
import { clear, errorNote, h } from "../dom.js";
import { renderMarkdown } from "../md.js";
import { pageHead } from "../ui.js";

export default async function render(root, ctx) {
  const list = await api.get("/api/docs");
  const order = ["README", "PROJECT_OVERVIEW", "REQUIREMENTS", "ARCHITECTURE", "SYSTEM_DESIGN", "DATABASE_SCHEMA", "API_DOCUMENTATION", "TECH_STACK", "DECISIONS", "TESTING_STRATEGY", "BUGS_AND_ISSUES", "DEVELOPMENT_GUIDELINES", "IMPLEMENTATION_PLAN", "TASK_TRACKER", "CHANGELOG"];
  const docs = [...list.docs].sort((a, b) => (order.indexOf(a.name) + 100) % 100 - (order.indexOf(b.name) + 100) % 100);
  const current = ctx.sub && docs.some((d) => d.name === ctx.sub) ? ctx.sub : "README";
  const names = { README: "Read me", PROJECT_OVERVIEW: "Project overview", REQUIREMENTS: "Requirements", ARCHITECTURE: "Architecture", SYSTEM_DESIGN: "System design", DATABASE_SCHEMA: "Data formats", API_DOCUMENTATION: "Interfaces", TECH_STACK: "Tech stack", DECISIONS: "Decisions", TESTING_STRATEGY: "Testing strategy", BUGS_AND_ISSUES: "Bugs and issues", DEVELOPMENT_GUIDELINES: "Development guidelines", IMPLEMENTATION_PLAN: "Implementation plan", TASK_TRACKER: "Task tracker", CHANGELOG: "Changelog" };
  const nav = h("nav", { class: "docs-nav", "aria-label": "Documents" }, docs.map((d) => h("a", { href: `#/docs/${d.name}`, "aria-current": d.name === current ? "true" : null }, names[d.name] || d.title)));
  const body = h("article", {}, h("p", { class: "muted" }, "Loading"));
  root.append(pageHead("Documents", "The project documentation, read from the repository."), h("div", { class: "docs-layout" }, nav, body));
  try {
    const doc = await api.get(`/api/docs/${current}`);
    clear(body).append(renderMarkdown(doc.markdown));
  } catch (err) {
    clear(body).append(errorNote(err));
  }
}
