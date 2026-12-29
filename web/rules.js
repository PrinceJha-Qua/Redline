"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const courtIn = $("cr-court"), judgeIn = $("cr-judge"), hint = $("cr-hint"), out = $("cr-out");
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const day = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { year: "numeric", month: "long", day: "numeric" });
  const OTHER = "*other";
  let courts = [], canCertify = false, shown = null, asked = 0;

  const needsAction = { certify: 1, certify_if_ai: 1, disclose: 1, ban: 1 };
  const statusChip = (r) => r.status === "in force" ? `<span class="chip v-ok">in force</span>`
    : r.status === "upcoming" ? `<span class="chip s-cau">from ${esc(day(r.effective))}</span>` : `<span class="chip v-unk">no longer in force</span>`;

  function fillJudges(court) {
    const names = court ? court.judges : [];
    judgeIn.disabled = !court;
    judgeIn.innerHTML = !court ? `<option value="">Choose a court first</option>`
      : `<option value="">${names.length ? "Not assigned yet" : "Any judge"}</option>` + names.map((n) => `<option>${esc(n)}</option>`).join("") +
        (names.length ? `<option value="${OTHER}">Another judge</option>` : "");
  }

  function wording(r, i) {
    return r.wording.map((w, j) => `<div class="cr-word">
        <div class="cr-word-top"><span>${esc(w.label)}</span><span class="cr-chips"><button type="button" class="ghost small" data-copy="${i},${j}">Copy</button>${
          canCertify && r.status === "in force" ? `<button type="button" class="primary small" data-certify="${i},${j}">Use in a certificate</button>` : ""}</span></div>
        <blockquote>${esc(w.text)}</blockquote></div>`).join("");
  }

  function rule(r, i) {
    const s = r.source;
    const none = !r.wording.length && s.read && needsAction[r.requires] && r.requires !== "ban"
      ? `<p><b>The court prescribes no form of words.</b> Write your own statement that covers everything below.</p>` : "";
    return `<article class="cr-rule box${r.status === "ended" ? " past" : ""}">
      <div class="cr-chips">${statusChip(r)}<span class="chip ${needsAction[r.requires] ? "s-cau" : ""}">${esc(r.requires_label)}</span></div>
      <h3>${esc(r.title)}</h3>
      <p class="cr-cite">${esc([r.judge, r.cite, r.dated].filter(Boolean).join(" · "))}</p>
      <p>${esc(r.summary)}</p>
      ${wording(r, i)}${none}
      ${r.form ? `<p class="cr-source"><a href="${esc(r.form.url)}" target="_blank" rel="noopener">${esc(r.form.name)} on the court's site ↗</a></p>` : ""}
      ${r.quote.length ? `<details class="cr-quote"${r.wording.length ? "" : " open"}><summary>What the document says</summary>${r.quote.map((q) => `<blockquote>${esc(q)}</blockquote>`).join("")}</details>` : ""}
      ${s.read ? `<p class="cr-source"><a href="${esc(r.url)}" target="_blank" rel="noopener">Open the official document ↗</a> Redline's text was taken from it on ${esc(day(s.read_on))}.</p>`
        : `<p class="warn">Redline has not read this document, so it shows no wording. <a href="${esc(r.url)}" target="_blank" rel="noopener"><b>Read it on the court's site ↗</b></a></p>`}
    </article>`;
  }

  function headline(d) {
    const live = d.rules.filter((r) => r.status === "in force");
    const soon = d.rules.find((r) => r.status === "upcoming"), more = d.judges.length && !d.judge;
    if (!live.length) return soon ? `A new rule starts on ${day(soon.effective)}.` : d.judges.length && !d.judge && judgeIn.value !== OTHER ? "It depends on your judge." : "No AI rule on file.";
    if (live.some((r) => r.requires === "ban")) return "Generative AI is not allowed in this filing.";
    if (live.some((r) => r.requires === "certify")) return "You need to file a certification.";
    if (live.some((r) => r.requires === "certify_if_ai")) return "If you used AI, you need to certify it.";
    if (live.some((r) => r.requires === "disclose")) return "If you used AI, you need to disclose it.";
    if (live.some((r) => r.requires === "signature")) return "Your signature is the certification.";
    if (live.some((r) => r.requires === "unknown" || !r.source.read)) return "There is a rule here. Read it before you file.";
    if (live.every((r) => r.requires === "none")) return "No AI certificate is asked for.";
    return `Nothing extra to file ${more ? "court-wide" : "on file"}, but you must verify.`;
  }

  async function show() {
    const court = courts.find((c) => c.id === courtIn.value), turn = ++asked;
    if (!court) { out.hidden = true; history.replaceState(null, "", location.pathname); return; }
    const other = judgeIn.value === OTHER, judge = other ? "" : judgeIn.value;
    const q = new URLSearchParams({ court: court.id });
    if (judge) q.set("judge", judge);
    history.replaceState(null, "", `?${q}`);
    try {
      const r = await fetch(`api/court-rules?${q}`), d = await r.json();
      if (turn !== asked) return;  // a later choice is already on its way
      if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `The lookup failed (${r.status}).`);
      shown = d;
      const notes = other ? ["Redline has no order on file from any other judge here. That does not mean there is none: check your judge's own page."] : d.notes;
      const site = d.court.site ? `<p class="cr-source"><a href="${esc(d.court.site)}" target="_blank" rel="noopener">${esc(d.court.name)} website ↗</a></p>` : "";
      out.innerHTML = `<div class="cr-answer"><h2>${esc(headline(d))}</h2>${notes.map((n) => `<p>${esc(n)}</p>`).join("")}${site}</div>` + d.rules.map(rule).join("");
      out.hidden = false;
    } catch (e) {
      if (turn !== asked) return;
      out.innerHTML = `<p class="warn">${esc(e instanceof TypeError ? "The lookup failed. Is the server running?" : e.message)}</p>`;
      out.hidden = false;
    }
  }

  const picked = (key) => { const [i, j] = key.split(",").map(Number); return [shown.rules[i], shown.rules[i].wording[j]]; };

  out.addEventListener("click", async (e) => {
    const copy = e.target.closest("[data-copy]"), cert = e.target.closest("[data-certify]");
    if (copy) {
      try { await navigator.clipboard.writeText(picked(copy.dataset.copy)[1].text); copy.textContent = "Copied"; }
      catch (err) {  // no clipboard access: select the wording so it can be copied by hand
        getSelection().selectAllChildren(copy.closest(".cr-word").querySelector("blockquote"));
        copy.textContent = "Selected";
      }
      setTimeout(() => (copy.textContent = "Copy"), 1800);
    }
    if (cert) {
      const [r, w] = picked(cert.dataset.certify);
      sessionStorage.setItem("redline:certificate-wording", JSON.stringify({
        court: shown.court.name, judge: r.judge || shown.judge || "", text: w.text, rule: r.cite, url: r.url, disclose_ai: Boolean(r.disclose_ai) }));
      location.href = "certificate";
    }
  });

  courtIn.addEventListener("change", () => { fillJudges(courts.find((c) => c.id === courtIn.value)); show(); });
  judgeIn.addEventListener("change", show);
  $("cr-form").addEventListener("submit", (e) => e.preventDefault());

  // The verification certificate is a separate page; offer to fill it in only where it exists.
  fetch("certificate").then((r) => { canCertify = r.ok; if (shown && canCertify) show(); }).catch(() => {});

  fetch("api/courts").then((r) => r.json()).then((d) => {
    courts = d.courts;
    const groups = new Map();
    courts.forEach((c) => groups.set(c.group, [...(groups.get(c.group) || []), c]));
    for (const [name, list] of groups) {
      const g = document.createElement("optgroup");
      g.label = name;
      list.forEach((c) => g.append(new Option(c.rules ? `${c.name} (${c.rules} on file)` : c.name, c.id)));
      courtIn.append(g);
    }
    hint.textContent = `${d.rules} rules on file, ${d.read} of them read at the source. Last checked ${day(d.checked)}. Redline does not have every judge's order.`;
    const q = new URLSearchParams(location.search), court = courts.find((c) => c.id === q.get("court"));
    if (court) {
      courtIn.value = court.id;
      fillJudges(court);
      if (court.judges.includes(q.get("judge"))) judgeIn.value = q.get("judge");
      show();
    }
  }).catch(() => { hint.textContent = "The list of courts could not be loaded. Is the server running?"; });
})();
