// App shell: navigation, routing, theme.

import { clear, h, s, toast } from "./dom.js";

const icon = (paths) => {
  const svg = s("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" });
  for (const d of paths) svg.append(s("path", { d }));
  return svg;
};

const ROUTES = [
  { path: "/", name: "Overview", load: () => import("./pages/overview.js"), icon: ["M3 11l9-8 9 8", "M5 10v10h14V10"] },
  { path: "/price", name: "Price a bond", short: "Price", load: () => import("./pages/price.js"), icon: ["M4 19V5", "M4 19h16", "M7 15c3-1 4-6 7-7s4 0 6-2"] },
  { path: "/batch", name: "Batch", load: () => import("./pages/batch.js"), icon: ["M4 6h16", "M4 12h16", "M4 18h16", "M8 4v4M8 10v4M8 16v4"] },
  { path: "/verify", name: "Verify", load: () => import("./pages/verify.js"), icon: ["M5 12l4 4 10-10", "M4 4h16v16H4z"] },
  { path: "/bench", name: "Benchmarks", short: "Bench", load: () => import("./pages/bench.js"), icon: ["M5 20V10", "M12 20V4", "M19 20v-7"] },
  { path: "/elasticity", name: "Elasticity", load: () => import("./pages/elasticity.js"), icon: ["M4 19h16", "M4 5v14", "M7 8c2 6 6 8 11 8"] },
  { path: "/conventions", name: "Conventions", short: "Rules", load: () => import("./pages/conventions.js"), icon: ["M5 5h14v14H5z", "M5 10h14", "M10 5v14"] },
  { path: "/docs", name: "Documents", short: "Docs", load: () => import("./pages/docs.js"), icon: ["M7 3h8l4 4v14H7z", "M15 3v4h4", "M10 12h6M10 16h6"] },
];

const main = document.getElementById("main");
let cleanup = null;
let token = 0;

function currentPath() {
  const hash = location.hash.replace(/^#/, "") || "/";
  return hash.startsWith("/") ? hash : "/" + hash;
}

function routeFor(path) {
  return ROUTES.find((r) => (r.path === "/" ? path === "/" : path === r.path || path.startsWith(r.path + "/"))) || ROUTES[0];
}

function setTheme(dark) {
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
  try {
    localStorage.setItem("isobar-theme", dark ? "dark" : "light");
  } catch {
    /* storage may be blocked */
  }
}

function themeButton() {
  const dark = () => document.documentElement.getAttribute("data-theme") === "dark";
  const btn = h("button", { type: "button", class: "secondary small", "aria-pressed": String(dark()) });
  const sync = () => {
    btn.textContent = dark() ? "Use light theme" : "Use dark theme";
    btn.setAttribute("aria-pressed", String(dark()));
  };
  btn.addEventListener("click", () => {
    setTheme(!dark());
    sync();
  });
  sync();
  return btn;
}

function buildNav() {
  const rail = document.getElementById("rail");
  rail.append(
    h("a", { class: "brand", href: "#/" }, "Isobar", h("small", {}, "Bond pricing with a proof attached")),
    h("nav", { class: "nav", "aria-label": "Sections" }, ROUTES.map((r) => h("a", { href: "#" + r.path, dataset: { route: r.path } }, icon(r.icon), r.name))),
    h("div", { class: "rail-foot" }, themeButton(), h("div", { id: "rail-version" }, "")),
  );
  document.getElementById("topbar").append(h("span", {}, "Isobar"), themeButton());

  const tabbar = document.getElementById("tabbar");
  const first = ROUTES.slice(0, 4);
  const more = ROUTES.slice(4);
  for (const r of first) tabbar.append(h("a", { href: "#" + r.path, dataset: { route: r.path } }, icon(r.icon), r.short || r.name));
  let sheet = null;
  const closeSheet = () => {
    if (sheet) sheet.remove();
    sheet = null;
  };
  tabbar.append(
    h(
      "button",
      {
        type: "button",
        "aria-label": "More sections",
        onClick: () => {
          if (sheet) return closeSheet();
          sheet = h("div", { class: "more-sheet" }, more.map((r) => h("a", { href: "#" + r.path, onClick: closeSheet }, r.name)));
          document.body.append(sheet);
        },
      },
      icon(["M5 12h.01M12 12h.01M19 12h.01"]),
      "More",
    ),
  );
  window.addEventListener("hashchange", closeSheet);
}

function markCurrent(route) {
  for (const a of document.querySelectorAll("[data-route]")) {
    if (a.dataset.route === route.path) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  }
}

async function navigate() {
  const path = currentPath();
  const route = routeFor(path);
  const mine = ++token;
  markCurrent(route);
  document.title = (route.path === "/" ? "Isobar" : `${route.name} | Isobar`);
  if (cleanup) {
    try {
      cleanup();
    } catch {
      /* ignore */
    }
    cleanup = null;
  }
  clear(main).append(h("p", { class: "muted" }, "Loading"));
  try {
    const mod = await route.load();
    if (mine !== token) return;
    clear(main);
    const sub = path.slice(route.path.length).replace(/^\//, "");
    cleanup = (await mod.default(main, { sub, path })) || null;
    if (mine === token) {
      window.scrollTo(0, 0);
      const heading = main.querySelector("h1");
      if (heading) {
        heading.tabIndex = -1;
        heading.focus({ preventScroll: true });
      }
    }
  } catch (err) {
    if (mine !== token) return;
    clear(main).append(h("div", { class: "note err", role: "alert" }, `This page could not load: ${err.message}`));
    toast(err.message, "err");
  }
}

buildNav();
window.addEventListener("hashchange", navigate);
navigate();
fetch("/api/meta")
  .then((r) => r.json())
  .then((m) => {
    const v = document.getElementById("rail-version");
    if (v) v.textContent = `Engine ${m.version}`;
  })
  .catch(() => {});
