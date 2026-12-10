"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const CHIP = { FABRICATED: "v-fab", VERIFIED: "v-ok", UNVERIFIABLE: "v-unk" };
  let data = null, filter = "all";
  function draw() {
    const rows = data.rows.filter((f) => filter === "all" || (filter === "caught") === f.caught);
    $("rows").innerHTML = rows.map((f) => `<article class="filing${f.caught ? " caught" : ""}">
      <div class="fh"><div class="item-top">${f.caught ? '<span class="chip v-fab">caught before filing</span>' : '<span class="chip v-unk">not proved</span>'}<h3>${esc(f.case)}</h3></div>
      <div class="when">${esc(f.court)} · ${esc(f.date)}</div></div>
      ${f.citations.map((c) => `<div class="rc">
        <div class="item-top"><span class="chip ${CHIP[c.verdict]}">${esc(c.verdict.toLowerCase())}</span><span class="item-cite">${esc(c.citation)}</span></div>
        <span class="item-reason">${esc(c.reason)}</span>
        <span class="court">The court: “${esc(c.court_said)}”</span>
        ${c.suggestion.length ? `<span class="fix">Redline's repair: ${c.suggestion.map((s) => `<b>${esc(s.name)}</b>, ${esc(s.cite)} (${esc(s.court)} ${esc(s.year)})`).join(" or ")}</span>` : ""}
      </div>`).join("")}</article>`).join("") || `<p class="hint">None.</p>`;
  }
  fetch("static/data/replay.json").then((r) => r.json()).then((d) => {
    data = d;
    $("headline").textContent = `${d.filings} sanctioned filings. Redline would have flagged ${d.caught} before they were filed.`;
    $("n-caught").textContent = `${d.caught} of ${d.filings}`;
    $("n-fab").textContent = `${d.verdicts.FABRICATED} of ${d.citations}`;
    $("n-fix").textContent = `${d.suggestions}`;
    draw();
  }).catch(() => { $("rows").innerHTML = '<p class="warn">Could not load the replay data.</p>'; });
  document.querySelector(".filters").addEventListener("click", (e) => {
    const b = e.target.closest("[data-f]");
    if (!b) return;
    filter = b.dataset.f;
    for (const x of e.currentTarget.children) x.setAttribute("aria-pressed", String(x === b));
    draw();
  });
})();
