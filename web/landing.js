"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const fmt = (n) => Number(n).toLocaleString("en-US");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const chip = (cls, label) => `<span class="chip ${cls}">${esc(label)}</span>`;
  const VERDICT_CHIP = { FABRICATED: "v-fab", VERIFIED: "v-ok", UNVERIFIABLE: "v-unk" };
  const STATUS_CHIP = { overruled: "s-ovr", "overruled in part": "s-ovr", caution: "s-cau", "good law": "s-good" };
  const kind = (c) => c.verdict === "FABRICATED" ? "fab" : c.verdict === "UNVERIFIABLE" ? "unk"
    : (c.status || "").startsWith("overruled") ? "ovr" : c.status === "caution" ? "cau" : "ok";

  // ---- try it: the checker, in the hero ----------------------------------------------------
  const form = $("try"), box = $("try-text"), asof = $("try-asof"), out = $("try-out"), go = $("try-go");
  let last = null;

  async function check() {
    const text = box.value.trim();
    if (!text) { box.focus(); return; }
    go.disabled = true; go.textContent = "Checking…";
    const t0 = performance.now();
    try {
      const r = await fetch("api/check", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text, as_of: asof.value || null, suggest: false }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "The check failed.");
      last = { text, as_of: asof.value || null };
      const ms = Math.round(performance.now() - t0);
      const s = d.summary;
      const rows = d.citations.map((c, i) => `
        <li class="tr ${kind(c)}" data-i="${i}">
          <div class="item-top">${chip(VERDICT_CHIP[c.verdict], c.verdict.toLowerCase())}
            ${c.status ? chip(STATUS_CHIP[c.status] || "v-ok", c.status) : ""}
            <span class="item-cite">${esc(c.text)}</span></div>
          ${c.name ? `<span class="item-name">${esc(c.name)}</span>` : ""}
          <span class="item-reason">${esc(c.reason)}</span>
        </li>`).join("");
      out.innerHTML = `
        <div class="try-head"><span class="k">${s.citations} citation${s.citations === 1 ? "" : "s"} · ${ms} ms${d.as_of ? ` · as of ${esc(d.as_of)}` : ""}</span>
          <button type="button" class="btn ghost small" id="try-open">Open the full evidence →</button></div>
        ${rows ? `<ol class="tr-list">${rows}</ol>` : `<p class="hint">No case citations found in that text. Try a full cite like <i>467 U.S. 837</i>.</p>`}`;
      out.hidden = false;
      d.citations.forEach((c, i) => {   // repairs follow the verdicts
        if (c.verdict !== "FABRICATED" || !c.name) return;
        fetch(`api/suggest?name=${encodeURIComponent(c.name)}`).then((r) => r.json()).then((g) => {
          const li = out.querySelector(`.tr[data-i="${i}"]`);
          if (li && g.length) li.insertAdjacentHTML("beforeend",
            `<span class="item-fix">Did you mean ${esc(g[0].name)}, ${esc(g[0].cite)} (${esc(g[0].court)} ${esc(g[0].year)})?</span>`);
        }).catch(() => {});
      });
    } catch (e) {
      out.innerHTML = `<p class="warn">${esc(e.message && e.message !== "Failed to fetch" ? e.message
        : "The checker isn't reachable from this page. Clone the repo and run make run to check live.")}</p>`;
      out.hidden = false;
    } finally { go.disabled = false; go.textContent = "Check"; }
  }
  form.addEventListener("submit", (e) => { e.preventDefault(); check(); });
  box.addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); check(); } });
  out.addEventListener("click", (e) => {
    if (!e.target.closest("#try-open") || !last) return;
    try { sessionStorage.setItem("redline:brief", JSON.stringify(last)); } catch (err) { /* private mode: the app opens on its demo */ }
    location.href = "app";
  });

  const samples = window.REDLINE_SAMPLES || [];
  for (const s of samples) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = s.label; b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => {
      for (const x of $("try-samples").children) x.setAttribute("aria-pressed", String(x === b));
      box.value = s.text; asof.value = s.as_of || ""; check();
    });
    $("try-samples").appendChild(b);
  }

  // The examples in "what it does" load into the hero box and run.
  document.querySelectorAll(".ex[data-try]").forEach((b) => b.addEventListener("click", () => {
    box.value = b.dataset.try; asof.value = b.dataset.asof || "";
    for (const x of $("try-samples").children) x.setAttribute("aria-pressed", "false");
    form.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "center" });
    check();
  }));

  // ---- live facts --------------------------------------------------------------------------
  // The Varghese verdict, checked live when the store is reachable. The page carries Redline's real
  // output as its fallback, so it reads the same when hosted without a server.
  fetch("api/check", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ text: "Varghese v. China Southern Airlines Co., 925 F.3d 1339, 1345 (11th Cir. 2019)." }) })
    .then((r) => (r.ok ? r.json() : Promise.reject()))
    .then((d) => {
      const c = d.citations[0];
      if (c && c.verdict === "FABRICATED") { $("varghese").textContent = c.reason; $("live").classList.add("on"); }
    }).catch(() => {});

  fetch("api/coverage").then((r) => (r.ok ? r.json() : Promise.reject())).then((c) => {
    if (c.hosted) {
      $("eyebrow").textContent = "Built on Relate by Neo4j · hosted demo · install it to run on your own machine";
      $("under").textContent = "Hosted demo: what you check is sent to this demo server. For client documents, run Redline on your own machine.";
    }
    document.querySelectorAll("[data-cases]").forEach((el) => (el.textContent = fmt(c.cases)));
    $("strip").textContent = `Relate directory store · read-only · ${fmt(c.cases)} cases · ${fmt(c.citations)} citations analysed · ` +
      `${fmt(c.overrulings)} overrulings · ` + (c.reporters.length > 6
        ? `${c.reporters.length} reporters, ${Math.min(...c.reporters.map((r) => r.first_year))}–${Math.max(...c.reporters.map((r) => r.last_year))} · fabrication proofs: ${c.reporters.filter((r) => r.proves !== false).map((r) => r.abbr).join(", ")}`
        : c.reporters.map((r) => `${r.abbr} ${r.first_year}–${r.last_year}${r.proves === false ? " (verification)" : ""}`).join(" · "));
  }).catch(() => {});

  fetch("static/data/replay.json").then((r) => (r.ok ? r.json() : Promise.reject())).then((d) => {
    ["rt-caught", "rt-caught2"].forEach((id) => ($(id).textContent = d.caught));
    ["rt-filings", "rt-filings2"].forEach((id) => ($(id).textContent = d.filings));
  }).catch(() => {});

  // ---- the Chevron ripple: counters climb hop by hop, and dots fill each ring ----------------
  const HOPS = [5082, 18224, 58574];
  const dots = $("dots"), NS = "http://www.w3.org/2000/svg";
  const rings = [[78, 120], [134, 182], [188, 196]];
  const per = [40, 90, 120];
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  rings.forEach(([r0, r1], h) => {
    for (let i = 0; i < per[h]; i++) {
      const a = rnd() * Math.PI * 2, r = r0 + rnd() * (r1 - r0);
      const s = h === 0 ? 7 : h === 1 ? 5.5 : 4.5;
      const el = document.createElementNS(NS, "rect");
      el.setAttribute("x", (200 + r * Math.cos(a) - s / 2).toFixed(1));
      el.setAttribute("y", (200 + r * Math.sin(a) - s / 2).toFixed(1));
      el.setAttribute("width", s); el.setAttribute("height", s);
      el.setAttribute("class", `dot h${h}`);
      dots.appendChild(el);
    }
  });
  const still = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function count(el, to, ms) {
    if (still) { el.textContent = fmt(to); return Promise.resolve(); }
    return new Promise((done) => {
      const t0 = performance.now();
      const step = (t) => {
        const p = Math.min(1, (t - t0) / ms);
        el.textContent = fmt(Math.round(to * (1 - Math.pow(1 - p, 3))));
        p < 1 ? requestAnimationFrame(step) : done();
      };
      requestAnimationFrame(step);
    });
  }
  let playing = false;
  async function play() {
    if (playing) return;
    playing = true;
    document.querySelectorAll(".dot").forEach((d) => d.classList.remove("on"));
    document.querySelectorAll(".hops li").forEach((li) => li.classList.remove("on"));
    ["h1", "h2", "h3"].forEach((id) => ($(id).textContent = "0"));
    for (let h = 0; h < 3; h++) {
      document.querySelectorAll(".hops li")[h].classList.add("on");
      const ds = [...document.querySelectorAll(`.dot.h${h}`)];
      ds.forEach((d, i) => setTimeout(() => d.classList.add("on"), still ? 0 : i * (900 / ds.length)));
      await count($(`h${h + 1}`), HOPS[h], 1000);
    }
    playing = false;
  }
  $("play").addEventListener("click", play);
  if ("IntersectionObserver" in window) {
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { play(); io.disconnect(); } },
      { threshold: 0.5 });
    io.observe($("ripple"));
  } else play();
})();
