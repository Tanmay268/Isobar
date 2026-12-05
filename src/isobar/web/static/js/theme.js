// Applies the saved or system colour theme before the page paints.
(function () {
  var saved = null;
  try { saved = localStorage.getItem("isobar-theme"); } catch (e) { /* storage may be blocked */ }
  var dark = saved ? saved === "dark" : window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
})();
