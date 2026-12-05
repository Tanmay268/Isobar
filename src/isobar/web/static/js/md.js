// A small Markdown renderer for the project documents. It builds DOM nodes, never HTML strings.

import { h } from "./dom.js";

function safeHref(url) {
  if (/^(https?:|#|mailto:)/i.test(url)) return url;
  const doc = url.match(/^(?:\.\/)?(?:docs\/)?([A-Za-z0-9_-]+)\.md(?:#.*)?$/);
  if (doc) return `#/docs/${doc[1]}`;
  return null;
}

/** Inline code, bold, italics and links. */
export function inline(text) {
  const out = [];
  const re = /`([^`]+)`|\*\*([^*]+)\*\*|\*([^*\s][^*]*)\*|\[([^\]]+)\]\(([^)]+)\)/g;
  let last = 0;
  for (let m = re.exec(text); m; m = re.exec(text)) {
    if (m.index > last) out.push(text.slice(last, m.index));
    if (m[1] !== undefined) out.push(h("code", {}, m[1]));
    else if (m[2] !== undefined) out.push(h("strong", {}, m[2]));
    else if (m[3] !== undefined) out.push(h("em", {}, m[3]));
    else {
      const href = safeHref(m[5]);
      out.push(href ? h("a", { href, ...(href.startsWith("http") ? { target: "_blank", rel: "noopener noreferrer" } : {}) }, m[4]) : m[4]);
    }
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

function splitRow(line) {
  return line.trim().replace(/^\|/, "").replace(/\|$/, "").split("|").map((c) => c.trim());
}

/** Render Markdown text to a DOM element. */
export function renderMarkdown(text) {
  const root = h("div", { class: "prose" });
  const lines = text.replace(/\r\n/g, "\n").split("\n");
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) {
      i++;
      continue;
    }
    const fence = line.match(/^```(\w*)/);
    if (fence) {
      const body = [];
      i++;
      while (i < lines.length && !lines[i].startsWith("```")) body.push(lines[i++]);
      i++;
      if (fence[1] === "mermaid") root.append(h("p", { class: "hint" }, "Diagram source (Mermaid):"));
      root.append(h("pre", {}, h("code", {}, body.join("\n"))));
      continue;
    }
    const head = line.match(/^(#{1,4})\s+(.*)$/);
    if (head) {
      root.append(h(`h${head[1].length}`, {}, inline(head[2])));
      i++;
      continue;
    }
    if (/^---+$/.test(line.trim())) {
      root.append(h("hr"));
      i++;
      continue;
    }
    if (line.trim().startsWith("|") && i + 1 < lines.length && /^\s*\|?\s*:?-{2,}/.test(lines[i + 1])) {
      const header = splitRow(line);
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) rows.push(splitRow(lines[i++]));
      root.append(h("div", { class: "table-wrap" }, h("table", {}, h("thead", {}, h("tr", {}, header.map((c) => h("th", {}, inline(c))))), h("tbody", {}, rows.map((r) => h("tr", {}, r.map((c) => h("td", {}, inline(c)))))))));
      continue;
    }
    if (/^\s*([-*]|\d+\.)\s+/.test(line)) {
      const ordered = /^\s*\d+\./.test(line);
      const items = [];
      while (i < lines.length && /^\s*([-*]|\d+\.)\s+/.test(lines[i])) {
        let t = lines[i].replace(/^\s*([-*]|\d+\.)\s+/, "");
        i++;
        while (i < lines.length && lines[i].trim() && /^\s{2,}\S/.test(lines[i]) && !/^\s*([-*]|\d+\.)\s+/.test(lines[i])) t += " " + lines[i++].trim();
        items.push(h("li", {}, inline(t)));
      }
      root.append(h(ordered ? "ol" : "ul", {}, items));
      continue;
    }
    if (line.startsWith(">")) {
      const body = [];
      while (i < lines.length && lines[i].startsWith(">")) body.push(lines[i++].replace(/^>\s?/, ""));
      root.append(h("blockquote", {}, inline(body.join(" "))));
      continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,4}\s|```|>|\s*([-*]|\d+\.)\s+)/.test(lines[i]) && !lines[i].trim().startsWith("|")) para.push(lines[i++].trim());
    root.append(h("p", {}, inline(para.join(" "))));
  }
  return root;
}
