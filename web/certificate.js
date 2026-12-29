"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const { esc, save } = window.REDLINE_PROOF;
  const form = $("ct-form"), file = $("ct-file"), found = $("ct-found"), details = $("ct-details"), hint = $("ct-hint"), go = $("ct-go");
  const field = (name) => form.elements[name];
  let standard = "", wording = null, asked = 0;

  fetch("api/coverage").then((r) => r.json()).then((c) => {
    if (c.hosted) hint.textContent = "Hosted demo: the file is sent to this demo server, read in memory and not kept. For client documents, run Redline on your own machine.";
  }).catch(() => {});

  // Wording handed over by the court rule finder: {court, judge, text, rule, url, disclose_ai}.
  try {
    const w = JSON.parse(sessionStorage.getItem("redline:certificate-wording") || "null");
    if (w && typeof w === "object") {
      wording = { disclose: w.disclose_ai === true };
      for (const k of ["court", "judge", "text", "rule", "url"]) wording[k] = typeof w[k] === "string" ? w[k].trim() : "";
      if (!/^https?:\/\/\S+$/.test(wording.url)) wording.url = "";
      field("court").value = wording.court; field("judge").value = wording.judge;
    }
  } catch (e) { wording = null; }

  // The blanks a court's form leaves for the signer (as _BLANK in redline/certificate.py).
  const BLANK = /\[[^[\]]*\s[^[\]]*\]|_{3,}/;
  const exact = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  // Still the court's words, once the signer has filled in its blanks?
  const theirs = (text) => new RegExp(`^${wording.text.split(new RegExp(BLANK, "g")).map(exact).join("[^]+?")}$`).test(text);

  function source() {
    const text = field("text").value.trim(), blank = BLANK.exec(text);
    const used = !!(wording && wording.text && theirs(text));
    field("text").setCustomValidity(blank ? `Fill in the blank: ${blank[0]}` : "");
    const link = wording && wording.url ? ` <a href="${esc(wording.url)}" target="_blank" rel="noopener">Read the source ↗</a>` : "";
    $("ct-source").innerHTML = used ? `These are the words from ${esc(wording.rule || wording.judge || wording.court || "the rule finder")}. Fill in any blanks, and check that your answer about AI above does not repeat or contradict them.${link}`
      : wording && wording.disclose ? `${esc(wording.rule || "This rule")} asks you to disclose AI use. Answer the question above.${link}`
      : "If your court or judge prescribes the words, paste them over this statement.";
    return used;
  }
  field("text").addEventListener("input", source);

  function aiChoice() {
    const used = field("ai").value === "used";
    $("ct-ai").hidden = !used;
    field("ai_detail").required = used;
    field("ai").required = !!(wording && wording.disclose && !wording.text);  // the court's own words disclose it
  }
  field("ai").addEventListener("change", aiChoice);

  function list(d) {
    const n = d.summary.citations, settled = n - d.left.length;
    if (!n) { found.innerHTML = `<div class="rr-head box fab"><h2>No case citations found.</h2><p>There is nothing to certify in this document.</p></div>`; return; }
    const must = d.left.filter((c) => c.must).length;
    const title = !d.left.length ? `All ${n === 1 ? "of it" : n} settled.` : `${settled} of ${n} settled. ${d.left.length} for you to check.`;
    found.innerHTML = `<div class="rr-head box ${must ? "fab" : "ok"}"><h2>${esc(title)}</h2>
        <p>${must ? "A citation in red cannot be right. Correct the document and choose it again. If you found the case yourself, say where."
          : d.left.length ? "Look up each one and note the source, or leave it blank and fill it in by hand on the page." : "Every citation matches a case in the reporters, with no overruling in Redline's data."}</p></div>
      <ol class="tr-list">${d.left.map((c) => `<li class="tr ${c.must ? "fab" : "cau"}">
        <div class="item-top"><span class="chip ${c.must ? "v-fab" : "s-cau"}">${c.must ? "cannot be right" : c.verdict === "UNVERIFIABLE" ? "not checked" : "look again"}</span><span class="item-cite">${esc(c.text)}</span></div>
        ${c.name ? `<span class="item-name">${esc(c.name)}</span>` : ""}<span class="item-reason">${esc(c.why)}</span>
        <label class="ct-where">Where you found it<input data-n="${Number(c.n)}" maxlength="300" ${c.must ? "required" : ""}></label></li>`).join("")}</ol>`;
  }

  async function preview() {
    const f = file.files[0], turn = ++asked;
    $("ct-name").textContent = f ? f.name : "Choose a .pdf, .docx, .md or .txt file";
    found.hidden = details.hidden = true;
    if (!f) return;
    hint.textContent = "Checking the citations…";
    const body = new FormData();
    body.append("file", f);
    if (field("as_of").value) body.append("as_of", field("as_of").value);
    try {
      const r = await fetch("api/certificate/preview", { method: "POST", body }), d = await r.json().catch(() => ({}));
      if (turn !== asked) return;  // another file was chosen meanwhile
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `The check failed (${r.status}).`);
      list(d);
      const box = field("text");
      if (!box.value.trim() || box.value === standard) box.value = (wording && wording.text) || d.statement;
      standard = d.statement;
      found.hidden = false; details.hidden = !d.summary.citations; hint.textContent = "";
      aiChoice(); source();
    } catch (e) {
      if (turn === asked) hint.textContent = e.message === "Failed to fetch" ? "The check failed. Is the server running?" : e.message;
    }
  }
  file.addEventListener("change", preview);
  field("as_of").addEventListener("change", preview);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = { found_in: {}, statement: { text: field("text").value.trim() } };
    for (const k of ["title", "case_name", "case_number", "court", "judge", "signer", "bar_number", "firm", "ai"]) d[k] = field(k).value.trim();
    if (d.ai === "used") d.ai_detail = field("ai_detail").value.trim();
    if (source()) Object.assign(d.statement, { rule: wording.rule, url: wording.url });
    found.querySelectorAll("[data-n]").forEach((i) => { if (i.value.trim()) d.found_in[i.dataset.n] = i.value.trim(); });
    const body = new FormData();
    body.append("file", file.files[0]); body.append("details", JSON.stringify(d)); body.append("timestamp", field("timestamp").checked);
    if (field("as_of").value) body.append("as_of", field("as_of").value);
    go.disabled = true; go.textContent = "Writing the certificate…"; hint.textContent = "";
    try {
      const { name } = await save("api/certificate", body);
      hint.textContent = `Saved ${name}. Read it, check what is left to you, then sign. Keep the original file: printing drops the data inside it.`;
    } catch (err) { hint.textContent = err.message; }
    finally { go.disabled = false; go.textContent = "Make the certificate"; }
  });
})();
