"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const { esc, link } = window.REDLINE_PROOF;
  const form = $("rr-form"), recordIn = $("rr-record"), briefIn = $("rr-brief"), go = $("rr-go"), hint = $("rr-hint"), out = $("rr-out");
  const CHIP = { reproduced: "v-ok", holds: "v-ok", answered: "s-cau", changed: "v-fab", altered: "v-fab" };
  const RAIL = { reproduced: "ok", holds: "ok", answered: "cau", changed: "fab", altered: "fab" };
  const n = (k, one, many) => `${Number(k).toLocaleString("en-US")} ${k === 1 ? one : many}`;
  const said = (r) => `${esc((r.verdict || "").toLowerCase())}${r.status ? `, ${esc(r.status === "good law" ? "no overruling found" : r.status)}` : ""}`;

  fetch("api/coverage").then((r) => r.json()).then((c) => {
    if (c.hosted) hint.textContent = "Hosted demo: the files are sent to this demo server, read in memory and not kept. For client documents, run Redline on your own machine.";
  }).catch(() => {});

  const named = (input, label, empty) => input.addEventListener("change", () => {
    label.textContent = input.files[0] ? input.files[0].name : empty;
    go.disabled = !recordIn.files[0];
  });
  named(recordIn, $("rr-record-name"), "Choose a .pdf or .json file");
  named(briefIn, $("rr-brief-name"), "Confirms it is the same document");

  function headline(r) {
    const c = r.counts, bad = c.changed + c.altered;
    if (r.ok) return ["ok", r.citations.length ? "Every answer holds." : "This record lists no citations."];
    if (bad) return ["fab", `${n(bad, "answer does", "answers do")} not hold.`];
    if (r.brief && !r.brief.same_citations) return ["fab", "The record does not match this brief."];
    const t = r.certificate;
    if (t && r.brief && !r.brief.same_text) return ["fab", "This is not the document that was certified."];
    if (t && t.timestamp.state === "invalid") return ["fab", "The answers hold, but the timestamp is not valid."];
    if (t && t.id_matches && !t.conflicts_explained) return ["fab", "The certificate covers a citation that cannot be right."];
    if (t) return ["fab", "The answers hold, but the certificate was changed after it was made."];
    return ["fab", "The answers hold, but the record was changed after it was made."];
  }

  function facts(r) {
    const k = r.checks, b = r.brief, rows = [];
    if (r.certificate) {
      const t = r.certificate, w = t.timestamp, at = (s) => String(s).replace("T", " ").replace("Z", " UTC");
      rows.push([t.id_matches, t.id_matches ? "The certificate's ID matches its contents." : "The certificate's ID does not match its contents. It was edited or damaged after it was made."]);
      rows.push(w.state === "valid" ? [true, `It existed by ${at(w.time)}. That time is signed by ${w.authority}.`]
        : w.state === "invalid" ? [false, w.reason] : [null, "No independent timestamp. Its date comes from the computer that made it."]);
      if (w.agrees === false) rows.push([false, `The certificate says it was made at ${at(t.created)}, after its own timestamp.`]);
      if (!t.conflicts_explained) rows.push([false, "It covers a citation that cannot be right, and does not say where the signer found the case."]);
    }
    rows.push([k.id_matches, k.id_matches ? "The record's ID matches its contents." : "The record's ID does not match its contents. It was edited or damaged after it was made."]);
    if (!k.summary_matches) rows.push([false, "The totals in the record do not match its own list."]);
    if (k.data_described_correctly === false) rows.push([false, "The record describes its data wrongly."]);
    rows.push([null, k.same_data ? "Same data as when the record was made." : `Different data. The record used “${r.recorded_data.pack}”, built ${r.recorded_data.built}. This server has “${r.data.pack}”, built ${r.data.built}.`]);
    if (!k.same_rules) rows.push([null, "Redline's rules have changed since the record was made."]);
    if (b) {
      rows.push([b.same_citations, b.same_citations ? `The record lists exactly the ${n(b.in_brief, "citation", "citations")} in the brief.`
        : `The brief has ${n(b.in_brief, "citation", "citations")} and the record lists ${b.in_record}.` +
          (b.missing.length ? ` Missing from the record: ${b.missing.join("; ")}.` : "") + (b.extra.length ? ` Not in the brief: ${b.extra.join("; ")}.` : "")]);
      if (b.same_file) rows.push([true, "This is the exact file that was checked."]);
      else if (b.same_file === false && b.same_text) rows.push([null, "This is another copy of the file, with the same words."]);
      if (b.same_citations && !b.same_text) rows.push([r.certificate ? false : null, "The brief's wording has changed since, but not its citations."]);
    } else rows.push([null, "Add the brief to confirm that no citation was left out of the record."]);
    return rows.map(([good, t]) => `<li class="${good === true ? "yes" : good === false ? "no" : ""}">${esc(t)}</li>`).join("");
  }

  function show(r) {
    const [tone, title] = headline(r);
    const rows = r.citations.map((c) => {
      const real = c.verdict === "FABRICATED" && c.real_case, url = link(real);
      return `<li class="tr ${RAIL[c.result]}">
        <div class="item-top"><span class="chip ${CHIP[c.result]}">${esc(c.result)}</span><span class="item-cite">${esc(c.text)}</span></div>
        ${c.name ? `<span class="item-name">${esc(c.name)}</span>` : ""}
        ${c.also_read_as ? `<span class="hint">The parties were also read as: ${esc(c.also_read_as)}</span>` : ""}
        ${c.result === "altered" ? `<span class="item-reason">The volume, reporter or page the record used is not the one in the citation it quotes, so this answer means nothing.</span>` : ""}
        ${c.recorded ? `<span class="item-reason"><b>The record says</b> ${said(c.recorded)}: ${esc(c.recorded.reason)}</span><span class="item-reason"><b>Redline finds</b> ${said(c)}: ${esc(c.reason)}</span>`
          : c.reason ? `<span class="item-reason"><b>${said(c)}.</b> ${esc(c.reason)}</span>` : ""}
        ${url ? `<span class="source"><a href="${esc(url)}" target="_blank" rel="noopener">Read ${esc(real.name)} on CourtListener ↗</a></span>` : ""}</li>`;
    }).join("");
    out.innerHTML = `<div class="rr-head box ${tone}"><h2>${esc(title)}</h2>
        <p>${r.certificate ? `Certificate · ` : ""}${r.document ? `${esc(r.document)} · ` : ""}recorded ${esc(r.created.replace("T", " ").replace("Z", " UTC"))}${r.as_of ? ` · law as of ${esc(r.as_of)}` : ""}</p>
        <ul class="rr-facts">${facts(r)}</ul></div>
      <ol class="tr-list">${rows}</ol>`;
    out.hidden = false;
    out.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  async function rerun(record, brief) {
    const body = new FormData();
    body.append("record", record, record.name || "record.json");
    if (brief) body.append("brief", brief, brief.name || "brief.txt");
    const r = await fetch("api/rerun", { method: "POST", body });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `The rerun failed (${r.status}).`);
    show(d);
  }

  async function busy(button, label, work) {
    const buttons = form.querySelectorAll("button"), was = button.textContent;
    buttons.forEach((b) => (b.disabled = true)); button.textContent = label; hint.textContent = "";
    try { await work(); }
    catch (e) { out.hidden = true; hint.textContent = e.message === "Failed to fetch" ? "The rerun failed. Is the server running?" : e.message; }
    finally { buttons.forEach((b) => (b.disabled = false)); go.disabled = !recordIn.files[0]; button.textContent = was; }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (recordIn.files[0]) busy(go, "Rerunning…", () => rerun(recordIn.files[0], briefIn.files[0]));
  });

  // A live sample: make a record of a sample brief, then rerun it, as it is or with one verdict changed.
  form.addEventListener("click", (e) => {
    const b = e.target.closest("[data-sample]");
    if (!b) return;
    busy(b, "Making a record, then rerunning it…", async () => {
      const s = window.REDLINE_SAMPLES[0];
      const r = await fetch("api/record", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ text: s.text, as_of: s.as_of || null }) });
      if (!r.ok) throw new Error(`The sample record could not be made (${r.status}).`);
      const record = await r.json();
      if (b.dataset.sample === "edited") {
        const c = record.citations.find((x) => x.verdict === "FABRICATED");
        if (c) Object.assign(c, { verdict: "VERIFIED", status: "good law", reason: "Edited by hand to look real." });
      }
      await rerun(new File([JSON.stringify(record)], "sample.json"), new File([s.text], "sample.txt"));
    });
  });
})();
