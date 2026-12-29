"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const fmt = (n) => Number(n).toLocaleString("en-US");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const chip = (cls, label) => `<span class="chip ${cls}">${esc(label)}</span>`;
  const VERDICT_CHIP = { FABRICATED: "v-fab", VERIFIED: "v-ok", UNVERIFIABLE: "v-unk" };
  const STATUS_CHIP = { overruled: "s-ovr", "overruled in part": "s-ovr", caution: "s-cau", "good law": "s-good" };
  const said = (s) => (s === "good law" ? "no overruling found" : s);
  // The real case to offer: one from the court the brief names, when there is one (as the Word redlining does).
  const best = (g, c) => g.find((s) => c.court && s.court === c.court) || g[0];
  const kind = (c) => c.verdict === "FABRICATED" ? "fab" : c.verdict === "UNVERIFIABLE" ? "unk"
    : (c.status || "").startsWith("overruled") ? "ovr" : c.status === "caution" ? "cau" : "ok";

  // ---- try it: the checker, in the hero ----------------------------------------------------
  const form = $("try"), box = $("try-text"), asof = $("try-asof"), out = $("try-out"), go = $("try-go");
  let last = { text: box.value.trim(), as_of: null }, checks = 0;  // the citation the page opens on
  const proof = window.REDLINE_PROOF;
  // The pages around Varghese, as the committed store gives them (live below, when the store is reachable).
  const VARGHESE = {"before": {"name": "United Steel v. Mine Safety & Health Admin.", "first_page": 1279, "last_page": 1291}, "on": [{"name": "J.D. v. Azar", "first_page": 1291, "last_page": 1349}], "after": {"name": "Philipp v. Fed. Republic of Ger.", "first_page": 1349, "last_page": 1359}};
  const drawVarghese = (m) => document.querySelectorAll("[data-varghese-strip]").forEach((el) => (el.innerHTML = proof.strip(m, 1339)));
  drawVarghese(VARGHESE);

  async function check() {
    const text = box.value.trim();
    if (!text) { box.focus(); return; }
    const mine = ++checks;  // a newer check stops this one's repair lookups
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
            ${c.status ? chip(STATUS_CHIP[c.status] || "v-ok", said(c.status)) : ""}
            <span class="item-cite">${esc(c.text)}</span></div>
          ${c.name ? `<span class="item-name">${esc(c.name)}</span>` : ""}
          ${c.page_case ? `<div class="tr-strip"></div>` : ""}
          <span class="item-reason">${esc(c.reason)}</span>
          ${c.page_case && proof.link(c.page_case) ? `<span class="source"><a href="${esc(proof.link(c.page_case))}" target="_blank" rel="noopener">Read ${esc(c.page_case.name)} on CourtListener ↗</a></span>` : ""}
        </li>`).join("");
      out.innerHTML = `
        <div class="try-head"><span class="k">${s.citations} citation${s.citations === 1 ? "" : "s"} · ${ms} ms${d.as_of ? ` · as of ${esc(d.as_of)}` : ""}</span>
          <button type="button" class="btn ghost small" id="try-open">Open the full evidence →</button></div>
        ${rows ? `<ol class="tr-list">${rows}</ol>` : `<p class="hint">No case citations found in that text. Try a full cite like <i>467 U.S. 837</i>.</p>`}
        ${rows ? `<div class="try-rec"><button type="button" class="btn small" data-record>Get the proof record (PDF)</button><span class="hint" data-record-hint>Every answer, the real cases, and the queries to run it again.</span></div>` : ""}`;
      out.hidden = false;
      // Repairs follow the verdicts, one lookup at a time: the server answers one request at a time,
      // so a check made next never waits behind a queue of them.
      (async () => {
        for (const [i, c] of d.citations.entries()) {
          if (mine !== checks) return;
          if (c.page_case) try {
            const m = await proof.around(c), el = mine === checks && out.querySelector(`.tr[data-i="${i}"] .tr-strip`);
            if (el) el.innerHTML = proof.strip(m, c.page);
          } catch (_) { /* the sentence under it says the same thing in words */ }
          if (c.verdict !== "FABRICATED" || !c.name) continue;
          try {
            const g = await fetch(`api/suggest?name=${encodeURIComponent(c.name)}`).then((r) => r.json());
            const li = mine === checks && out.querySelector(`.tr[data-i="${i}"]`);
            const r = g.length && best(g, c);
            if (li && r) li.insertAdjacentHTML("beforeend",
              `<span class="item-fix">Did you mean ${esc(r.name)}, ${esc(r.cite)} (${esc(r.court)} ${esc(r.year)})?</span>`);
          } catch (_) { /* a repair is a bonus: the verdict stands without it */ }
        }
      })();
    } catch (e) {
      out.innerHTML = `<p class="warn">${esc(e.message && e.message !== "Failed to fetch" ? e.message
        : "The checker isn't reachable from this page. Clone the repo and run make run to check live.")}</p>`;
      out.hidden = false;
    } finally { go.disabled = false; go.textContent = "Check"; }
  }
  form.addEventListener("submit", (e) => { e.preventDefault(); check(); });
  box.addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); check(); } });
  out.addEventListener("click", async (e) => {
    const rec = e.target.closest("[data-record]");
    if (rec) {
      const said = out.querySelector("[data-record-hint]");
      try {
        const { name } = await proof.busy(rec, () => proof.save("api/record", { ...last, format: "pdf" }));
        said.textContent = `Saved ${name}.`;
      } catch (err) { said.textContent = err.message; }
      return;
    }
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
      if (c && c.verdict === "FABRICATED") { $("varghese").textContent = c.reason; $("live").classList.add("on"); if (c.page_case) return proof.around(c).then(drawVarghese); }
    }).catch(() => {});

  // The scale: the all-cases store's numbers from web/data/facts.json (written by scripts/site_facts.py),
  // and the test count. When this server runs a smaller store, the note says so, with its live count.
  const facts = fetch("static/data/facts.json").then((r) => (r.ok ? r.json() : Promise.reject()));
  const showCases = (n) => {
    document.querySelectorAll("[data-cases]").forEach((el) => (el.textContent = fmt(n)));
    document.querySelectorAll("[data-cases-m]").forEach((el) => (el.textContent = (n / 1e6).toFixed(1)));
  };
  facts.then((f) => {
    if (f.tests) $("box-tests").textContent = fmt(f.tests);
    const a = f.all_cases || {};
    if (a.cases) showCases(a.cases);
    if (a.citations) $("sc-cites").textContent = fmt(a.citations);
    if (a.reporters) $("sc-reps").textContent = fmt(a.reporters);
    if (a.volumes) $("sc-vols").textContent = fmt(a.volumes);
    if (a.first_year && a.last_year) {
      $("sc-years").textContent = `${a.first_year}–${a.last_year}`;
      $("sc-span").textContent = fmt(a.last_year - a.first_year);
    }
  }).catch(() => {});

  Promise.all([fetch("api/coverage").then((r) => (r.ok ? r.json() : Promise.reject())), facts.catch(() => ({}))]).then(([c, f]) => {
    if (c.hosted) {
      $("eyebrow").textContent = "Built on Relate by Neo4j · hosted demo · install it to run on your own machine";
      $("lede-where").textContent = "here or on their own machine";
      $("trust-where").textContent = "hosted demo: checked here, never stored";
    }
    const all = (f.all_cases || {}).cases;
    if (!all) showCases(c.cases);
    else if (c.cases < all) {
      const note = document.createElement("span");
      note.className = "sc-local";
      note.textContent = ` This server is running a smaller store (${fmt(c.cases)} cases); make all-cases builds all of them.`;
      $("scale-note").append(note);
    }
  }).catch(() => {});

  fetch("static/data/replay.json").then((r) => (r.ok ? r.json() : Promise.reject())).then((d) => {
    ["rt-caught", "rt-caught2"].forEach((id) => ($(id).textContent = fmt(d.caught)));
    $("rt-filings").textContent = fmt(d.filings);
    const fab = d.verdicts && d.verdicts.FABRICATED;
    if (fab != null) ["rt-fab", "dec-fab"].forEach((id) => ($(id).textContent = fmt(fab)));
    if (d.filings_in_database) $("pr-db").textContent = "≈" + fmt(Math.round(d.filings_in_database / 100) * 100);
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

// ---- the sections after "Three verdicts": connect tabs, coverage grid ------------------------------
(function () {
  const $ = (id) => document.getElementById(id);
  const fmt = (n) => Number(n).toLocaleString("en-US");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // Snippets name this server, wherever it is running.
  if (/^https?:$/.test(location.protocol)) document.querySelectorAll("[data-site]").forEach((el) => (el.textContent = location.origin));

  // Tabs: each tablist on the page on its own; click, or arrow keys along the strip.
  const lists = [...document.querySelectorAll("[role=tablist]")].map((l) => [...l.querySelectorAll("[role=tab]")]);
  function pick(tabs, t, focus) {
    for (const x of tabs) {
      const on = x === t;
      x.setAttribute("aria-selected", String(on)); x.tabIndex = on ? 0 : -1;
      $(x.getAttribute("aria-controls")).hidden = !on;
    }
    if (focus) t.focus();
  }
  lists.forEach((tabs) => tabs.forEach((t, i) => {
    t.addEventListener("click", () => pick(tabs, t));
    t.addEventListener("keydown", (e) => {
      const d = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
      if (d) { e.preventDefault(); pick(tabs, tabs[(i + d + tabs.length) % tabs.length], true); }
    });
  }));
  // #markup, #lens and #connect (nav links, older links) open their tab, then scroll to it.
  function openFromHash() {
    const id = location.hash.slice(1);
    const tab = id && document.querySelector(`[role=tab][aria-controls="${CSS.escape(id)}"]`);
    if (!tab) return;
    pick(lists.find((l) => l.includes(tab)), tab);
    $(id).closest("section").scrollIntoView();
  }
  addEventListener("hashchange", openFromHash);
  openFromHash();

  // The planner cliff from relatedb/relate#1163 (Relate 1.5.0, medians): one pattern vs split at WITH,
  // and the speed-up the issue reports (from unrounded timings, so it differs slightly from a / b).
  const CLIFF = [[50000, 19.48, 0.08, 231], [200000, 72.79, 0.06, 1219], [450000, 160.00, 0.09, 1739]];
  const cliff = $("cliff-r");
  if (cliff) {
    const max = Math.max(...CLIFF.map((c) => c[1]));
    const show = () => {
      const [n, a, b, x] = CLIFF[+cliff.value];
      $("cliff-n").textContent = `${fmt(n)} cases`;
      $("cliff-a").style.width = `${(a / max) * 100}%`;
      $("cliff-b").style.width = `${(b / max) * 100}%`;
      $("cliff-av").textContent = `${a.toFixed(2)} ms`;
      $("cliff-bv").textContent = `${b.toFixed(2)} ms`;
      $("cliff-x").textContent = `${fmt(x)}×`;
    };
    cliff.addEventListener("input", show);
    show();
  }

  document.querySelectorAll(".snip .copy").forEach((b) => b.addEventListener("click", async () => {
    const text = b.parentElement.querySelector("pre").textContent;
    try { await navigator.clipboard.writeText(text); }
    catch (e) {   // no clipboard API (plain http on another host): select it for Ctrl+C
      const r = document.createRange(); r.selectNodeContents(b.parentElement.querySelector("pre"));
      const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r);
      b.textContent = "Selected"; return;
    }
    b.textContent = "Copied"; b.classList.add("done");
    setTimeout(() => { b.textContent = "Copy"; b.classList.remove("done"); }, 1600);
  }));

  // Coverage: every reporter in the store, grouped Federal / State.
  // Reporters CAP lists under the U.S. jurisdiction alone (data/reporters_all.json) count as federal.
  const FEDERAL = new Set(["Alaska Fed.", "B.R.", "B.T.A.", "C.C.P.A.", "C.M.A.", "Cl. Ct.", "Ct. Cl.", "Ct. Cust.",
    "Ct. Int'l Trade", "Cust. Ct.", "D. Haw.", "D.C.", "E.D. Pa.", "F.", "F. App'x", "F. Cas.", "F. Supp.", "F. Supp. 2d",
    "F. Supp. 3d", "F.2d", "F.3d", "F.4th", "F.R.D.", "Fed. Cl.", "L. Ed. 2d", "M.J.", "N. Mar. I. Commw.", "P.R. Fed.", "S. Ct.",
    "T.C.", "U.S.", "Vet. App."]);
  const isFederal = (r) => (r.jurisdiction ? r.jurisdiction === "federal" : FEDERAL.has(r.abbr));
  const SHOW = 30;

  function group(title, reps) {
    if (!reps.length) return "";
    const proves = reps.filter((r) => r.proves !== false).length;
    const tile = (r, i) => {
      const yrs = r.first_year ? `${r.first_year}–${r.last_year}` : `to ${r.last_year}`;
      return `<li class="rep"${i >= SHOW ? " hidden" : ""} tabindex="0" title="${esc(r.name)}, ${esc(yrs)}">
        <b>${esc(r.abbr)}</b>
        <span class="badge${r.proves !== false ? " proves" : ""}">${r.proves !== false ? "proves fakes" : "verifies"}</span>
        <span class="yrs" aria-hidden="true">${esc(yrs)}</span><span class="sr">${esc(r.name)}, ${esc(yrs)}</span></li>`;
    };
    return `<div class="cov-group">
      <h3>${title} <span class="k">${fmt(reps.length)} reporter${reps.length === 1 ? "" : "s"}${proves ? ` · ${fmt(proves)} prove${proves === 1 ? "s" : ""} fakes` : ""}</span></h3>
      <ul class="reps">${reps.map(tile).join("")}</ul>
      ${reps.length > SHOW ? `<button type="button" class="btn ghost small cov-more" style="margin-top:14px">Show all ${fmt(reps.length)}</button>` : ""}
    </div>`;
  }

  fetch("api/coverage").then((r) => (r.ok ? r.json() : Promise.reject())).then((c) => {
    // biggest first, with the reporters that prove fabrication leading: U.S., F.3d, A.2d before Aik.
    const reps = c.reporters.slice().sort((a, b) => ((b.proves !== false) - (a.proves !== false)) || ((b.volumes || 0) - (a.volumes || 0))
      || a.abbr.localeCompare(b.abbr, "en", { numeric: true }));
    const firsts = reps.map((r) => r.first_year).filter(Boolean), lasts = reps.map((r) => r.last_year).filter(Boolean);
    $("cov-cases").textContent = fmt(c.cases);
    $("cov-reps").textContent = fmt(reps.length);
    $("cov-years").textContent = firsts.length ? `${Math.min(...firsts)}–${Math.max(...lasts)}` : "–";
    $("cov-groups").innerHTML = group("Federal", reps.filter(isFederal)) + group("State", reps.filter((r) => !isFederal(r)));
    $("cov-groups").querySelectorAll(".cov-more").forEach((b) => b.addEventListener("click", () => {
      b.parentElement.querySelectorAll(".rep[hidden]").forEach((li) => (li.hidden = false));
      b.remove();
    }));
  }).catch(() => {
    $("cov-groups").innerHTML = `<p class="warn">Coverage comes live from the store. Run Redline (<code>make run</code>) to see every reporter it holds.</p>`;
  });
})();
