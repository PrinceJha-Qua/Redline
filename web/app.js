"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const text = $("text"), doc = $("doc"), list = $("list"), summary = $("summary");
  const checkBtn = $("check"), editBtn = $("edit"), hint = $("hint");
  const detail = $("detail"), detailBody = $("detail-body"), empty = $("empty"), asof = $("asof");
  const recordBar = $("record"), proof = window.REDLINE_PROOF;
  let result = null, selected = -1;

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (n) => Number(n).toLocaleString("en-US");
  const unq = (s) => String(s || "").trim().replace(/^["“'”]+|["”'“]+$/g, "");  // the page adds its own quotes

  function kind(c) {
    if (c.verdict === "FABRICATED") return "fab";
    if (c.verdict === "UNVERIFIABLE") return "unk";
    if (c.status === "overruled" || c.status === "overruled in part") return "ovr";
    if (c.status === "caution") return "cau";
    return "ok";
  }
  const VERDICT_CHIP = { FABRICATED: "v-fab", VERIFIED: "v-ok", UNVERIFIABLE: "v-unk" };
  const STATUS_CHIP = { overruled: "s-ovr", "overruled in part": "s-ovr", caution: "s-cau", "good law": "s-good" };
  const said = (s) => (s === "good law" ? "no overruling found" : s);  // the data cannot promise more than that
  const QUOTE = {  // how each answer about a quotation looks: [colour class, chip class, words]
    MATCHES: ["ok", "v-ok", "quote matches"], ALTERED: ["fab", "v-fab", "quote altered"], WRONG_CASE: ["fab", "v-fab", "quote from another case"],
    NOT_FOUND: ["fab", "v-fab", "quote not found"], NOT_CHECKED: ["unk", "v-unk", "quote not checked"] };
  const wrongPage = (q) => !!q.pin && q.pin.verdict === "WRONG_PAGE";
  const quoteChips = (q) => chip(QUOTE[q.verdict][1], QUOTE[q.verdict][2]) + (wrongPage(q) ? " " + chip("s-cau", "wrong page") : "");
  const quoteKind = (q) => (q.verdict === "MATCHES" && (wrongPage(q) || (q.notes || []).length) ? "cau" : QUOTE[q.verdict][0]);
  const chip = (cls, label) => `<span class="chip ${cls}">${esc(label)}</span>`;

  // ---- store line -------------------------------------------------------------------------
  fetch("/api/coverage").then((r) => r.json()).then((c) => {
    if (c.hosted) hint.textContent = "Hosted demo: text you check is sent to this demo server. For client documents, install Redline and run it on your own machine.";
    const where = c.store.split(/[\\/]/).slice(-2).join("/");
    $("store").textContent = `● ${where} · ${fmt(c.cases)} cases · ${fmt(c.citations)} citations · ` + (c.reporters.length > 4
      ? `${c.reporters.length} reporters`
      : c.reporters.map((r) => `${r.abbr} ${r.first_year}–${r.last_year}`).join(", "));
    $("store").title = c.reporters.map((r) => `${r.abbr} ${r.first_year}–${r.last_year}`).join(", ");
  }).catch(() => { $("store").textContent = "Store not reachable. Start it with `make run`."; });

  // ---- samples ----------------------------------------------------------------------------
  const samples = window.REDLINE_SAMPLES || [];
  function pickSample(id) {
    const s = samples.find((x) => x.id === id);
    if (!s) return;
    for (const b of $("samples").children) b.setAttribute("aria-pressed", String(b.dataset.id === id));
    text.value = s.text;
    asof.value = s.as_of || "";
    run();
  }
  for (const s of samples) {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = s.label; b.dataset.id = s.id; b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => pickSample(s.id));
    $("samples").appendChild(b);
  }

  // ---- check ------------------------------------------------------------------------------
  let checks = 0;
  async function run() {
    const body = text.value;
    if (!body.trim()) { hint.textContent = "Paste a brief first."; return; }
    const mine = ++checks;  // a newer check stops this one's repair lookups
    checkBtn.disabled = true; checkBtn.textContent = "Checking…";
    const started = performance.now();
    try {
      const r = await fetch("/api/check", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: body, as_of: asof.value || null, suggest: false }) });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || `The check failed (${r.status}).`);
      result = { text: body, ...data };
      const ms = Math.round(performance.now() - started);
      hint.textContent = `Checked ${data.summary.citations} citation${data.summary.citations === 1 ? "" : "s"}${data.quotes.length ? ` and ${data.quotes.length} quotation${data.quotes.length === 1 ? "" : "s"}` : ""} in ${ms} ms, on this machine` +
        (data.as_of ? `, as of ${data.as_of}.` : ".");
      render();
      const first = data.citations.findIndex((c) => kind(c) === "fab");
      const badQuote = data.quotes.findIndex((q) => quoteKind(q) === "fab");
      if (first < 0 && badQuote >= 0) selectQuote(badQuote);
      else select(first >= 0 ? first : (data.citations.length ? 0 : -1));
      repairs(result, mine);
    } catch (e) {
      hint.textContent = e.message || "The check failed. Is the server running?";
    } finally {
      checkBtn.disabled = false; checkBtn.textContent = "Check citations";
    }
  }

  // Verdicts come back in milliseconds; the name lookups behind each repair follow, one at a time:
  // the server answers one request at a time, so a check made next never waits behind a queue of them.
  async function repairs(res, mine) {
    for (const c of res.citations) if (c.verdict === "FABRICATED" && c.name) c.suggestions = null;
    for (const [i, c] of res.citations.entries()) {
      if (mine !== checks) return;
      if (c.verdict !== "FABRICATED" || !c.name) continue;
      try {
        const s = await fetch(`/api/suggest?name=${encodeURIComponent(c.name)}`).then((r) => r.json());
        if (result !== res) return;
        c.suggestions = s;
        const item = list.querySelector(`.item[data-i="${i}"]`);
        // the one from the court the brief names, when there is one (as the Word redlining does)
        const r = s.find((x) => c.court && x.court === c.court) || s[0];
        if (item && r) item.insertAdjacentHTML("beforeend",
          `<span class="item-fix">Did you mean ${esc(r.name)}, ${esc(r.cite)}?</span>`);
        if (selected === i) showDetail(c);
      } catch (_) { c.suggestions = []; if (selected === i && result === res) showDetail(c); }
    }
  }

  function render() {
    const s = result.summary, qs = result.quote_summary, wrong = qs.altered + qs.wrong_case + qs.not_found;
    summary.innerHTML = [
      s.fabricated ? chip("v-fab", `${s.fabricated} fabricated`) : "",
      s.overruled ? chip("s-ovr", `${s.overruled} overruled`) : "",
      s.caution ? chip("s-cau", `${s.caution} caution`) : "",
      chip("v-ok", `${s.verified} verified`),
      s.unverifiable ? chip("v-unk", `${s.unverifiable} unverifiable`) : "",
      wrong ? chip("v-fab", `${wrong} quote${wrong === 1 ? "" : "s"} wrong`) : "",
      qs.wrong_page ? chip("s-cau", `${qs.wrong_page} wrong page${qs.wrong_page === 1 ? "" : "s"}`) : "",
      qs.matches ? chip("v-ok", `${qs.matches} quote${qs.matches === 1 ? "" : "s"} match${qs.matches === 1 ? "es" : ""}`) : "",
    ].join("");

    // the document with each citation and quotation marked in place
    let html = "", at = 0;
    const marks = result.citations.map((c, i) => ({ span: c.span, cls: `cite ${kind(c)}`, at: `data-i="${i}"`, says: `${c.text}: ${c.verdict.toLowerCase()}` }))
      .concat(result.quotes.map((q, i) => ({ span: q.span, cls: `cite quoted ${quoteKind(q)}`, at: `data-q="${i}"`, says: QUOTE[q.verdict][2] + (wrongPage(q) ? ", wrong page" : "") })))
      .sort((x, y) => x.span[0] - y.span[0]);
    for (const m of marks) {
      const [a, b] = m.span;
      if (a < at) continue;
      html += esc(result.text.slice(at, a)) +
        `<span class="${m.cls}" ${m.at} tabindex="0" role="button" aria-label="${esc(m.says)}">${esc(result.text.slice(a, b))}</span>`;
      at = b;
    }
    doc.innerHTML = html + esc(result.text.slice(at));
    text.hidden = true; doc.hidden = false; editBtn.hidden = false;

    list.innerHTML = result.citations.map((c, i) => `
      <li><button class="item ${kind(c)}" data-i="${i}" type="button">
        <span class="item-top">${chip(VERDICT_CHIP[c.verdict], c.verdict.toLowerCase())}
          ${c.status ? chip(STATUS_CHIP[c.status] || "v-ok", said(c.status)) : ""}
          <span class="item-cite">${esc(c.text)}</span></span>
        ${c.name ? `<span class="item-name">${esc(c.name)}</span>` : ""}
        <span class="item-reason">${esc(c.reason)}</span>
      </button></li>`).join("") + quoteItems();
    empty.hidden = result.citations.length > 0;
    recordBar.hidden = !result.citations.length;
    if (!result.citations.length) empty.querySelector("p").textContent = "No case citations found in this text.";
  }

  // The quotations, wrong ones first; those Redline could not check are folded away.
  function quoteItems() {
    const order = { fab: 0, cau: 1, ok: 2 };
    const all = result.quotes.map((q, i) => ({ q, i })), checked = all.filter((x) => x.q.verdict !== "NOT_CHECKED")
      .sort((x, y) => order[quoteKind(x.q)] - order[quoteKind(y.q)]);
    const rest = all.filter((x) => x.q.verdict === "NOT_CHECKED");
    const item = ({ q, i }) => `
      <li><button class="item ${quoteKind(q)}" data-q="${i}" type="button">
        <span class="item-top">${quoteChips(q)}</span>
        <span class="item-name">“${esc(q.text.trim())}”</span>
        <span class="item-reason">${esc([q.reason].concat(q.notes || []).join(" "))}</span>
      </button></li>`;
    return (checked.length ? `<li class="k">Quotations, compared with the opinions</li>${checked.map(item).join("")}` : "") +
      (rest.length ? `<li><details class="unchecked"><summary>${rest.length} quotation${rest.length === 1 ? "" : "s"} not checked</summary><ol class="list">${rest.map(item).join("")}</ol></details></li>` : "");
  }

  function mark(attr, i) {
    document.querySelectorAll(".cite.sel, .item.sel").forEach((el) => el.classList.remove("sel"));
    if (i < 0) { detail.hidden = true; return; }
    document.querySelectorAll(`[${attr}="${i}"]`).forEach((el) => el.classList.add("sel"));
    const span = doc.querySelector(`.cite[${attr}="${i}"]`);
    if (span) {  // scroll the brief pane only, never the page
      const top = span.offsetTop, bottom = top + span.offsetHeight;
      if (top < doc.scrollTop || bottom > doc.scrollTop + doc.clientHeight)
        doc.scrollTo({ top: Math.max(0, top - doc.clientHeight / 3), behavior: "smooth" });
    }
  }

  function select(i) {
    selected = i;
    mark("data-i", i);
    if (i >= 0) showDetail(result.citations[i]);
  }

  function selectQuote(i) {
    selected = -1;
    mark("data-q", i);
    showQuote(result.quotes[i]);
  }

  // The brief's words above the court's, with every difference marked in both.
  function showQuote(q) {
    const strike = (text, words) => {
      let html = "", rest = text;
      for (const w of words.filter(Boolean)) {
        const at = rest.indexOf(w);
        if (at < 0) continue;
        html += esc(rest.slice(0, at)) + `<mark class="diff">${esc(w)}</mark>`;
        rest = rest.slice(at + w.length);
      }
      return html + esc(rest);
    };
    const d = q.differences || [], parts = [`<div class="item-top">${quoteChips(q)}</div>`, `<p class="reason">${esc(q.reason)}</p>`];
    for (const n of q.notes || []) parts.push(`<p class="warn">${esc(n)}</p>`);
    if (q.pin && q.pin.verdict === "NOT_CHECKED") parts.push(`<p class="hint">Page not checked. ${esc(q.pin.reason)}</p>`);
    const flat = q.text.trim().replace(/\s+/g, " ");
    parts.push(`<div class="k">The brief</div><blockquote class="quote">${strike(flat, d.map((x) => x.brief))}</blockquote>`);
    if (q.passage) parts.push(`<div class="k">${q.verdict === "NOT_FOUND" ? "The closest passage in the opinion" : `The opinion${q.page ? `, page ${esc(q.page)}` : ""}`}</div>
      <blockquote class="quote">${strike(q.passage, d.map((x) => x.opinion))}</blockquote>`);
    if (q.source) parts.push(`<p class="source"><a href="${esc(q.source.url)}" target="_blank" rel="noopener">Read ${esc(q.case.name)} at the Caselaw Access Project ↗</a></p>`);
    if (q.volume) parts.push(`<p class="hint">To check quotations from this volume, run this where Redline is installed:</p><pre class="cmd">redline opinions add ${esc(q.volume)}</pre>`);
    parts.push(`<p class="hint">A word-for-word comparison. Capitals and punctuation are not compared, and it does not say whether the case supports the point.</p>`);
    detailBody.innerHTML = parts.join("");
    detail.hidden = false;
  }

  // ---- evidence ---------------------------------------------------------------------------
  function showDetail(c) {
    const parts = [];
    parts.push(`<div class="item-top">${chip(VERDICT_CHIP[c.verdict], c.verdict.toLowerCase())}
      ${c.status ? chip(STATUS_CHIP[c.status] || "v-ok", said(c.status)) : ""}<span class="item-cite">${esc(c.text)}</span></div>`);
    if (c.page_case) parts.push(`<div class="k">What is really on that page</div><div id="page-strip">${c.page_map ? proof.strip(c.page_map, c.page) : ""}</div>`);
    parts.push(`<p class="reason">${esc(c.reason)}</p>`);
    if (c.page_case && proof.link(c.page_case)) parts.push(`<p class="source"><a href="${esc(proof.link(c.page_case))}" target="_blank" rel="noopener">Read ${esc(c.page_case.name)} on CourtListener ↗</a></p>`);
    for (const w of c.warnings || []) parts.push(`<p class="warn">${esc(w)}</p>`);
    if ((c.suggestions || []).length) {
      parts.push(`<div class="k">The real case${c.suggestions.length > 1 ? "s" : ""} with this name</div>`);
      parts.push(`<ol class="chain fixes">${c.suggestions.map((g, j) => `
        <li><span><b>${esc(g.name)}</b>, ${esc(g.cite)} (${esc(g.court)} ${esc(g.year)})</span>
        <span><button class="fix" type="button" data-fix="${j}">Replace in the brief</button></span></li>`).join("")}</ol>`);
    } else if (c.verdict === "FABRICATED" && c.suggestions === null) {
      parts.push(`<p class="hint">Looking for the real case with this name…</p>`);
    } else if (c.verdict === "FABRICATED") {
      parts.push(`<p class="hint">No real case with this name is in Redline's data. Find authority for the proposition instead.</p>`);
    }
    if (c.evidence && c.evidence.nodes.length) parts.push(`<div class="graph">${graph(c)}</div>`);
    if (c.stands_on && c.stands_on.length) {
      parts.push(`<div class="k">What it stands on${c.stands_on_total > c.stands_on.length ? ` (top ${c.stands_on.length} of ${c.stands_on_total})` : ""}</div>`);
      parts.push(`<ol class="chain">${c.stands_on.map((ch) => `
        <li><span><b>${esc(ch.case.name)}</b>, ${esc(ch.case.cite)} (${esc(ch.case.year)}), cited ${esc(ch.weight)}×</span>
        ${ch.parenthetical ? `<span class="paren">“${esc(ch.parenthetical)}”</span>` : ""}
        <span>${chip("s-ovr", ch.case.status)} by ${esc(ch.overruled_by.name)} (${esc(ch.overruled_by.year)})</span></li>`).join("")}</ol>`);
    }
    if (c.mentions && c.mentions.length) {
      parts.push(`<div class="k">Mentioned in passing, not relied on</div>`);
      parts.push(`<ul class="mentions">${c.mentions.map((m) => `
        <li>${esc(m.case.name)}, ${esc(m.case.cite)}: later overruled by ${esc(m.overruled_by.name)} (${esc(m.overruled_by.year)})</li>`).join("")}</ul>`);
    }
    if (c.case) {
      parts.push(`<div class="row-btns"><button class="case-link" type="button" data-case="${esc(c.case.id)}">Open ${esc(c.case.name)} in the graph</button>
        ${c.status !== "overruled" && c.case.id.startsWith("US:") ? `<button class="ghost small" type="button" data-whatif="${esc(c.case.id)}">What if it were overruled?</button>` : ""}</div>
        <div id="whatif-box"></div><div id="case-box"></div>`);
    }
    if (c.evidence && c.evidence.query) {
      parts.push(`<details class="cypher"><summary>The Cypher behind this verdict</summary><pre>${esc(c.evidence.query.cypher)}\n\n// params ${esc(JSON.stringify(c.evidence.query.params))}</pre></details>`);
    }
    detailBody.innerHTML = parts.join("");
    detail.hidden = false;
    if (c.page_case && !c.page_map) proof.around(c).then((m) => {
      c.page_map = m;
      if (result && result.citations[selected] === c && $("page-strip")) $("page-strip").innerHTML = proof.strip(m, c.page);
    }).catch(() => {});  // the sentence below says the same thing in words
  }

  // ---- the proof record ---------------------------------------------------------------------
  recordBar.addEventListener("click", async (e) => {
    const b = e.target.closest("[data-record]");
    if (!b || !result) return;
    const said = $("record-hint");
    try {
      const { name } = await proof.busy(b, () => proof.save("/api/record", { text: result.text, as_of: result.as_of, format: b.dataset.record }));
      said.textContent = `Saved ${name}. Anyone can check it on the Rerun page.`;
    } catch (err) { said.textContent = err.message; }
  });

  function openCase(id) {
    const box = $("case-box");
    if (!box) return;
    box.innerHTML = `<p class="hint">Loading…</p>`;
    fetch(`/api/case/${encodeURIComponent(id)}`).then((r) => r.json()).then((d) => {
      const k = d.case;
      box.innerHTML = `<div class="stats"><span>${esc(k.court_name || k.court)}</span><span>decided ${esc(k.date || k.year)}</span>
        ${k.cited_by ? `<span>cited by ${fmt(k.cited_by)} cases in this store</span>` : ""}
        ${k.authority ? `<span>authority ${Number(k.authority).toFixed(3)}</span>` : ""}</div>
        ${d.cited_by.length ? `<div class="k" style="margin-top:10px">Most reliant citing cases</div><ol class="chain">${d.cited_by.slice(0, 5).map((f) => `
          <li><span><b>${esc(f.name)}</b>, ${esc(f.cite)} (${esc(f.court)} ${esc(f.year)}), cited ${esc(f.weight)}×</span>
          ${f.parenthetical ? `<span class="paren">“${esc(f.parenthetical)}”</span>` : ""}</li>`).join("")}</ol>` : ""}`;
    }).catch(() => { box.innerHTML = `<p class="warn">Could not load that case.</p>`; });
  }

  // A small layered drawing: brief → cited case (or volume) → what it rests on → what overruled it.
  function graph(c) {
    const ev = c.evidence, k = kind(c);
    const nodes = [{ id: "__brief", label: "Your brief", sub: c.text, role: "brief" }].concat(
      ev.nodes.map((n) => ({ id: n.id, label: n.label, sub: n.cite + (n.year ? ` (${n.year})` : ""), role: n.role })));
    const edges = [{ source: "__brief", target: (ev.nodes.find((n) => n.role === "cited" || n.role === "volume") || {}).id,
      type: k === "fab" ? "POINTS TO" : "CITES" }].concat(ev.edges).filter((e) => e.target);
    const citedId = (ev.nodes.find((n) => n.role === "cited") || {}).id;
    const col = (n) => {
      if (n.role === "brief") return 0;
      if (n.role === "cited" || n.role === "volume") return 1;
      if (n.role === "overruling") return ev.edges.some((e) => e.source === n.id && e.target === citedId) ? 2 : 3;
      return 2;
    };
    const cols = {};
    for (const n of nodes) { n.col = col(n); n.row = (cols[n.col] = (cols[n.col] || 0) + 1) - 1; }
    const W = 176, H = 48, GX = 84, GY = 18, P = 16;
    const ncols = Math.max(...nodes.map((n) => n.col)) + 1, nrows = Math.max(...Object.values(cols));
    const width = P * 2 + ncols * W + (ncols - 1) * GX, height = P * 2 + nrows * H + (nrows - 1) * GY + 8;
    const pos = {};
    for (const n of nodes) {
      const colRows = cols[n.col], offset = ((nrows - colRows) * (H + GY)) / 2;
      pos[n.id] = { x: P + n.col * (W + GX), y: P + offset + n.row * (H + GY), n };
    }
    const stroke = (n) => ({ brief: "var(--ink)", cited: { fab: "var(--red)", ovr: "var(--red)", cau: "var(--amber)", ok: "var(--green)", unk: "var(--grey)" }[k],
      volume: "var(--grey)", actual: "var(--ink)", overruled: "var(--red)", overruling: "var(--ink)" }[n.role] || "var(--muted)");
    const fill = (n) => ({ brief: "var(--input)", overruled: "var(--red-soft)", overruling: "var(--paper)" }[n.role] || "var(--paper)");
    const trim = (s, m) => (s && s.length > m ? s.slice(0, m - 1) + "…" : s || "");
    let svg = `<svg viewBox="0 0 ${width} ${height}" role="img" aria-label="Evidence graph for ${esc(c.text)}">
      <defs><marker id="arr" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0 0L10 5L0 10z" fill="var(--ink)"/></marker>
      <marker id="arr-r" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
      <path d="M0 0L10 5L0 10z" fill="var(--red-ink)"/></marker></defs>`;
    for (const e of edges) {
      const a = pos[e.source], b = pos[e.target];
      if (!a || !b) continue;
      const forward = a.x < b.x;
      const x1 = forward ? a.x + W : a.x, x2 = forward ? b.x : b.x + W;
      const y1 = a.y + H / 2, y2 = b.y + H / 2, mx = (x1 + x2) / 2;
      const ovr = e.type === "OVERRULES";
      svg += `<path class="edge${ovr ? " ovr" : ""}" d="M${x1} ${y1} C${mx} ${y1}, ${mx} ${y2}, ${x2} ${y2}" marker-end="url(#${ovr ? "arr-r" : "arr"})"/>`;
      svg += `<text class="elbl" x="${mx}" y="${(y1 + y2) / 2 - 5}" text-anchor="middle">${esc(e.type)}</text>`;
    }
    for (const id in pos) {
      const { x, y, n } = pos[id];
      const key = n.role === "cited" || n.role === "volume";
      svg += `<g><rect class="node-shadow" x="${x + 4}" y="${y + 4}" width="${W}" height="${H}" rx="7"/>
        <rect x="${x}" y="${y}" width="${W}" height="${H}" rx="7" fill="${fill(n)}" stroke="var(--line)" stroke-width="2.5"/>
        ${key ? `<rect x="${x}" y="${y}" width="8" height="${H}" rx="3" fill="${stroke(n)}" stroke="var(--line)" stroke-width="2.5"/>` : ""}
        <text class="lbl" x="${x + (key ? 16 : 10)}" y="${y + 20}">${esc(trim(n.label, 25))}</text>
        <text class="sub" x="${x + (key ? 16 : 10)}" y="${y + 37}">${esc(trim(n.sub, 28))}</text><title>${esc(n.label)} · ${esc(n.sub)}</title></g>`;
    }
    return svg + "</svg>";
  }

  // ---- events -----------------------------------------------------------------------------
  checkBtn.addEventListener("click", run);
  editBtn.addEventListener("click", () => {
    doc.hidden = true; text.hidden = false; editBtn.hidden = true; text.focus();
  });
  text.addEventListener("keydown", (e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") run(); });
  const pick = (e) => {
    const el = e.target.closest("[data-i], [data-q]");
    if (el && el.dataset.q) selectQuote(Number(el.dataset.q));
    else if (el) select(Number(el.dataset.i));
  };
  doc.addEventListener("click", pick);
  doc.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(e); } });
  list.addEventListener("click", pick);
  detailBody.addEventListener("click", (e) => {
    const b = e.target.closest("[data-case]");
    if (b) openCase(b.dataset.case);
    const f = e.target.closest("[data-fix]");
    if (f) applyFix(result.citations[selected], Number(f.dataset.fix));
    const w = e.target.closest("[data-whatif]");
    if (w) whatIf(w.dataset.whatif, w);
  });

  // Replace a fabricated citation with the real one: the reporter citation, and the case name before it.
  function applyFix(c, j) {
    const g = c.suggestions[j], body = result.text;
    const [a, b] = c.span;
    let before = body.slice(0, a), after = body.slice(b);
    if (c.name) {
      const at = before.lastIndexOf(c.name);
      const name = c.name.endsWith(".") ? g.name : g.name.replace(/\.$/, "");  // no "Ltd.." when the brief adds the period
      if (at >= 0 && a - at < c.name.length + 40) before = before.slice(0, at) + name + before.slice(at + c.name.length);
    }
    text.value = before + g.cite + after;
    run();
  }

  async function whatIf(id, btn) {
    const box = $("whatif-box");
    btn.disabled = true;
    box.innerHTML = `<p class="hint">Overruling it inside a transaction…</p>`;
    try {
      const r = await fetch("/api/what-if", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case_id: id, text: result.text }) });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "failed");
      const courts = Object.entries(d.relying_by_court).slice(0, 8);
      const max = Math.max(1, ...courts.map(([, n]) => n));
      box.innerHTML = `<div class="whatif">
        <p class="reason">If <b>${esc(d.case.name)}</b> were overruled, <b>${fmt(d.relying)}</b> of the ${fmt(d.citing)} decisions that cite it rely on it and would turn amber.</p>
        <div class="bars">${courts.map(([k, n]) => `<div class="bar-row"><span>${esc(k)}</span><span class="meter"><i style="width:${(100 * n / max).toFixed(1)}%"></i></span><span>${fmt(n)}</span></div>`).join("")}</div>
        ${d.brief && d.brief.changed.length ? `<p class="warn">In this brief: ${d.brief.changed.map((ch) => `${esc(ch.text)} goes from ${esc(ch.before)} to ${esc(ch.after)}`).join("; ")}.</p>` : ""}
        <p class="hint">${esc(d.how)} ${d.rolled_back ? "Nothing was saved." : ""}</p></div>`;
    } catch (e) {
      box.innerHTML = `<p class="warn">The what-if failed.</p>`;
    } finally { btn.disabled = false; }
  }

  // ---- find authority ---------------------------------------------------------------------
  function mode(which) {
    const find = which === "find";
    $("tab-check").setAttribute("aria-selected", String(!find));
    $("tab-find").setAttribute("aria-selected", String(find));
    $("mode-check").hidden = find; $("mode-find").hidden = !find;
    $("res-h").textContent = find ? "Authority" : "Citations";
    list.innerHTML = ""; summary.innerHTML = ""; detail.hidden = true; recordBar.hidden = true; empty.hidden = find || !!result;
    if (!find && result) { render(); select(selected); }
  }
  $("tab-check").addEventListener("click", () => mode("check"));
  $("tab-find").addEventListener("click", () => mode("find"));

  $("find-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = $("find-btn"), q = $("prop").value.trim();
    if (!q) return;
    btn.disabled = true; btn.textContent = "Searching…";
    const started = performance.now();
    try {
      const params = new URLSearchParams({ q, limit: "6" });
      if ($("circuit").value) params.set("circuit", $("circuit").value);
      const d = await (await fetch(`/api/authority?${params}`)).json();
      const ms = Math.round(performance.now() - started);
      summary.innerHTML = chip("v-ok", `${d.authorities.length} authorities`) +
        (d.circuit_opinions.length ? chip("v-unk", `${d.circuit_opinions.length} ${d.circuit} opinions`) : "");
      const auth = d.authorities.map((a) => `<li class="auth"><div class="item-top">
          ${chip(STATUS_CHIP[a.status] || "v-ok", said(a.status))}<span class="item-cite">${esc(a.case.cite)}</span></div>
          <span class="item-name">${esc(a.case.name)} (${esc(a.case.year)})</span>
          ${a.described_as.map((x) => `<span class="paren">“${esc(unq(x.parenthetical))}”</span>
            <span class="by">${esc(x.by.court)}, ${esc(x.by.name)}, ${esc(x.by.cite)} (${esc(x.by.year)})</span>`).join("")}
          ${a.status !== "good law" ? `<span class="warn">${esc(a.status_reason)}</span>` : ""}</li>`).join("");
      const ops = d.circuit_opinions.length ? `<li class="auth"><div class="k">${esc(d.circuit)} opinions that said it</div>
        ${d.circuit_opinions.map((o) => `<span><b>${esc(o.case.name)}</b>, ${esc(o.case.cite)} (${esc(o.case.year)})</span>
          <span class="paren">“${esc(unq(o.said))}” (citing ${esc(o.citing)})</span>`).join("")}</li>` : "";
      list.innerHTML = auth + ops || `<li class="hint">Nothing found. Try other words.</li>`;
      empty.hidden = true;
      summary.insertAdjacentHTML("beforeend", `<span class="hint">${ms} ms · ${esc(d.note)}</span>`);
    } catch (err) {
      list.innerHTML = `<li class="warn">The search failed.</li>`;
    } finally { btn.disabled = false; btn.textContent = "Find authority"; }
  });
  $("close").addEventListener("click", () => select(-1));

  // The landing page hands over what its visitor typed; otherwise start on the demo brief.
  let handoff = null;
  try { handoff = JSON.parse(sessionStorage.getItem("redline:brief") || "null"); sessionStorage.removeItem("redline:brief"); } catch (e) { handoff = null; }
  if (handoff && handoff.text) {
    text.value = handoff.text; asof.value = handoff.as_of || ""; run();
  } else pickSample("demo");
})();

// ---- upload a brief: the file goes to /api/markup and comes back marked up ----------------------
(function () {
  const $ = (id) => document.getElementById(id);
  const form = $("upload"); if (!form) return;
  const file = $("up-file"), go = $("up-go"), name = $("up-name"), hint = $("up-hint");
  const out = $("up-out"), chips = $("up-chips"), dl = $("up-dl");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const OK = /\.(docx|md|markdown|txt)$/i;
  const SOON = "Upload is coming in the next version.";
  const CHIP = { fabricated: "v-fab", overruled: "s-ovr", "overruled in part": "s-ovr", caution: "s-cau",
    "good law": "s-good", good_law: "s-good", verified: "v-ok", unverifiable: "v-unk" };
  const ORDER = ["fabricated", "overruled", "overruled in part", "caution", "verified", "good law", "good_law", "unverifiable"];
  let url = null;

  function soon() {
    form.classList.add("up-off"); go.disabled = true; out.hidden = true;
    hint.textContent = SOON;
  }

  // Opened at #upload (from the landing page or the nav): the check tab, with the control in view.
  function arrive() {
    if (location.hash !== "#upload") return;
    if ($("tab-check").getAttribute("aria-selected") !== "true") $("tab-check").click();
    form.classList.add("flash");
    form.scrollIntoView({ block: "center" });
    setTimeout(() => form.classList.remove("flash"), 1600);
  }
  addEventListener("hashchange", arrive);
  arrive();

  fetch("/api/coverage").then((r) => r.json()).then((c) => { $("up-hosted").hidden = !c.hosted; }).catch(() => {});

  file.addEventListener("change", () => {
    const f = file.files[0];
    out.hidden = true;
    if (!f) { name.textContent = ".docx, .md or .txt"; go.disabled = true; return; }
    name.textContent = f.name;
    const good = OK.test(f.name);
    go.disabled = !good || form.classList.contains("up-off");
    if (!good) hint.innerHTML = /\.pdf$/i.test(f.name)
      ? 'A PDF cannot be marked up. Make a <a href="/certificate">certificate</a> or check its <a href="/toa">table of authorities</a> instead, or choose the Word file.'
      : "This box takes .docx, .md and .txt files.";
  });

  function counts(raw) {
    let s = {};
    try { s = JSON.parse(raw || "{}"); } catch (e) { return ""; }
    if (s && typeof s.summary === "object") s = s.summary;
    const n = {};
    for (const [k, v] of Object.entries(s || {})) if (typeof v === "number") n[k.toLowerCase()] = v;
    const keys = ORDER.filter((k) => k in n && n[k] > 0);
    if (!keys.length) return Object.keys(n).length ? `<span class="hint">No case citations found.</span>` : "";
    return keys.map((k) => `<span class="chip ${CHIP[k]}">${n[k]} ${esc(k.replace("_", " "))}</span>`).join("");
  }

  $("up-record").addEventListener("click", async (e) => {
    const f = file.files[0], proof = window.REDLINE_PROOF;
    if (!f) { hint.textContent = "Choose the file again to make its proof record."; return; }
    const body = new FormData();
    body.append("file", f); body.append("format", "pdf");
    if ($("asof").value) body.append("as_of", $("asof").value);
    try {
      const { name } = await proof.busy(e.currentTarget, () => proof.save("/api/record/file", body));
      hint.textContent = `Saved ${name}.`;
    } catch (err) { hint.textContent = err.message; }
  });

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const f = file.files[0];
    if (!f || !OK.test(f.name)) return;
    const body = new FormData();
    body.append("file", f);
    if ($("asof").value) body.append("as_of", $("asof").value);
    go.disabled = true; go.textContent = "Redlining…"; out.hidden = true;
    try {
      const r = await fetch("/api/markup", { method: "POST", body });
      if (r.status === 404) { soon(); return; }
      if (!r.ok) {
        let msg = `The upload failed (${r.status}).`;
        try { const d = await r.json(); if (d.detail) msg = typeof d.detail === "string" ? d.detail : msg; } catch (err) { /* not JSON */ }
        throw new Error(msg);
      }
      const blob = await r.blob();
      const cd = r.headers.get("Content-Disposition") || "";
      const m = /filename\*=UTF-8''([^;]+)|filename="?([^";]+)"?/i.exec(cd);
      const fname = m ? decodeURIComponent(m[1] || m[2]) : f.name.replace(/(\.[^.]+)$/, ".redlined$1");
      if (url) URL.revokeObjectURL(url);
      url = URL.createObjectURL(blob);
      dl.href = url; dl.download = fname; dl.hidden = false;
      chips.innerHTML = counts(r.headers.get("X-Redline-Summary"));
      out.hidden = false;
      hint.textContent = `Redlined ${f.name}${$("asof").value ? `, as of ${$("asof").value}` : ""}.`;
    } catch (err) {
      hint.textContent = err.message && err.message !== "Failed to fetch" ? err.message : "The upload failed. Is the server running?";
    } finally {
      go.textContent = "Redline it";
      go.disabled = form.classList.contains("up-off") || !file.files[0];
    }
  });
})();
