"use strict";
// Light is the default everywhere. Dark only when the visitor picks it; the choice is remembered.
// Loaded in <head>, before the stylesheets paint, so a dark choice never flashes light.
(function () {
  const KEY = "redline:theme", root = document.documentElement;
  let theme = "light";
  try { theme = localStorage.getItem(KEY) === "dark" ? "dark" : "light"; } catch (e) { /* storage off: light */ }
  root.dataset.theme = theme;

  function label(b) {
    const dark = root.dataset.theme === "dark";
    b.setAttribute("aria-pressed", String(dark));
    b.title = dark ? "Switch to light" : "Switch to dark";
    b.textContent = dark ? "☀" : "☾";
  }
  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll(".theme-toggle").forEach((b) => {
      label(b);
      b.addEventListener("click", () => {
        root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
        try { localStorage.setItem(KEY, root.dataset.theme); } catch (e) { /* not remembered */ }
        document.querySelectorAll(".theme-toggle").forEach(label);
      });
    });
  });
})();
