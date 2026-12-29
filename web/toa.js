"use strict";
(function () {
  const $ = (id) => document.getElementById(id);
  const { esc, link, save, busy } = window.REDLINE_PROOF;
  const form = $("ta-form"), input = $("ta-file"), year = $("ta-year"), go = $("ta-go"), hint = $("ta-hint"), out = $("ta-out");
  const n = (k, one, many) => `${Number(k).toLocaleString("en-US")} ${k === 1 ? one : many}`;
  let brief = null;

  fetch("api/coverage").then((r) => r.json()).then((c) => {
    if (c.hosted) hint.textContent = "Hosted demo: the file is sent to this demo server, read in memory and not kept. For client documents, run Redline on your own machine.";
  }).catch(() => {});

  input.addEventListener("change", () => {
    $("ta-name").textContent = input.files[0] ? input.files[0].name : "Choose a .docx, .pdf or .txt file";
    go.disabled = !input.files[0];
  });

  function headline(r) {
    const errors = r.problems.filter((p) => p.level === "error").length, look = r.problems.length - errors;
    if (!r.authorities.length) return ["fab", "No authorities found in this brief."];
    if (errors) return ["fab", r.table ? `${n(errors, "thing", "things")} to fix.` : `${n(errors, "case needs", "cases need")} fixing.`];
    if (look) return ["ok", `No clear mistakes. ${n(look, "thing", "things")} to look at.`];
    return ["ok", r.table ? "The table matches the brief." : "The table is ready."];
  }

  const PAGES = {
    printed: "Page numbers are the ones printed on the brief.",
    labels: "Page numbers are the PDF's own page labels. None were found printed on the pages.",
    counted: "No printed page numbers were found, so pages are counted from the first.",
    word: "Page numbers are where Word last broke the pages. Word sets the final ones when it updates the table.",
  };

  function facts(r) {
    const rows = [[null, `${n(r.authorities.length, "authority", "authorities")} cited in the brief.`]], t = r.table;
    if (t) {
      rows.push([t.matched === t.count, `The brief's own table has ${n(t.count, "entry", "entries")}; ${t.matched} matched to a citation.`]);
      if (t.pages_checked) rows.push([t.pages_right === t.pages_checked, `${t.pages_right} of ${n(t.pages_checked, "page number is", "page numbers are")} right.`]);
    } else rows.push([null, "The brief has no table of authorities yet."]);
    rows.push([null, r.pages.known ? PAGES[r.pages.source] || "" : "This file does not say where its pages break, so no page numbers are shown. A PDF, or a brief saved by Word, does."]);
    return rows.filter((x) => x[1]).map(([good, s]) => `<li class="${good === true ? "yes" : good === false ? "no" : ""}">${esc(s)}</li>`).join("");
  }

  const problem = (p) => `<li class="tr ${p.level === "error" ? "fab" : "cau"}">
      <div class="item-top"><span class="chip ${p.level === "error" ? "v-fab" : "s-cau"}">${p.level === "error" ? "fix" : "look"}</span><span class="item-cite">${esc(p.entry)}</span></div>
      <span class="item-reason">${esc(p.message)}${p.listed && p.listed.length ? ` The table says ${esc(p.listed.join(", "))}.` : ""}</span></li>`;

  function authority(a, known) {
    const url = a.case && link(a.case);
    const flag = a.verdict === "FABRICATED" ? `<span class="chip v-fab">does not exist</span> ` : a.verdict === "UNVERIFIABLE" ? `<span class="chip s-cau">not checked</span> ` : "";
    const text = `${a.name ? `<i>${esc(a.name)}</i>, ` : ""}${esc(a.cite)}`;
    return `<li><span class="ta-text">${flag}${url && a.verdict === "VERIFIED" ? `<a href="${esc(url)}" target="_blank" rel="noopener">${text}</a>` : text}</span>
      ${known ? `<span class="ta-dots" aria-hidden="true"></span><span class="ta-pages">${esc(a.pages.join(", "))}</span>` : ""}</li>`;
  }

  function show(r) {
    const [tone, title] = headline(r), groups = new Map();
    r.authorities.forEach((a) => groups.set(a.category, [...(groups.get(a.category) || []), a]));
    const unread = [...new Set([...(r.table ? r.table.unread : []), ...r.unplaced.map((u) => u.text + (u.page ? ` (page ${u.page})` : ""))])];
    const word = /\.docx$/i.test(brief.name);
    out.innerHTML = `<div class="rr-head box ${tone}"><h2>${esc(title)}</h2><p>${esc(r.document)}</p><ul class="rr-facts">${facts(r)}</ul>
        ${r.authorities.length ? `<div class="ta-save"><button type="button" class="btn" id="ta-save">${word ? "Save the brief with its table" : "Save the table as a Word file"}</button>
        <label><input type="checkbox" id="ta-passim"> Write <i>passim</i> for five pages or more</label><span class="hint" id="ta-saved" role="status"></span></div>` : ""}</div>
      ${r.problems.length ? `<ol class="tr-list">${r.problems.map(problem).join("")}</ol>` : ""}
      ${unread.length ? `<details class="ta-unread"><summary>${n(unread.length, "item", "items")} Redline could not read. Check by hand.</summary><ul>${unread.map((u) => `<li>${esc(u)}</li>`).join("")}</ul></details>` : ""}
      ${r.authorities.length ? `<div class="ta-table box"><h3>Table of Authorities</h3>${[...groups].map(([name, list]) =>
        `<h4>${esc(name)}</h4><ul>${list.map((a) => authority(a, r.pages.known)).join("")}</ul>`).join("")}</div>` : ""}`;
    out.hidden = false;
    out.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "start" });
  }

  function upload() {
    const body = new FormData();
    body.append("file", brief.file, brief.name);
    if (brief.as_of) body.append("as_of", brief.as_of);
    return body;
  }

  async function read(button, file, name, as_of) {
    hint.textContent = "";
    await busy(button, async () => {
      brief = { file, name, as_of };
      try {
        const r = await fetch("api/toa", { method: "POST", body: upload() });
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(typeof d.detail === "string" ? d.detail : `The brief could not be read (${r.status}).`);
        show(d);
      } catch (e) {
        out.hidden = true;
        hint.textContent = e.message === "Failed to fetch" ? "The check failed. Is the server running?" : e.message;
      }
    }, "Reading the brief…");
    go.disabled = !input.files[0];
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    if (input.files[0]) read(go, input.files[0], input.files[0].name, year.value.trim());
  });

  out.addEventListener("click", async (e) => {
    if (e.target.id !== "ta-save") return;
    const body = upload(), said = $("ta-saved");
    if ($("ta-passim").checked) body.append("passim", "true");
    try {
      const { name } = await busy(e.target, () => save("api/toa/file", body, "Word file"), "Writing the Word file…");
      said.textContent = /\.docx$/i.test(brief.name) ? `Saved ${name}. In Word, press Ctrl+A then F9 to fill in the pages.` : `Saved ${name}.`;
    } catch (err) { said.textContent = err.message; }
  });

  // A short brief whose table has a case left out, a wrong page, a wrong citation and a case that does not exist.
  const SAMPLE = [
    `TABLE OF AUTHORITIES
Cases                                                                Page(s)
Anderson v. Liberty Lobby, Inc., 477 U.S. 242 (1986) .......... 2
Bell Atlantic Corp. v. Twombly, 550 U.S. 544 (2007) .......... 1, 3
Celotex Corp. v. Catrett, 477 U.S. 371 (1986) .......... 2
Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019) .......... 3
Statutes
28 U.S.C. § 1331 .......... 1
28 U.S.C. § 1367 .......... 3

i`,
    `INTRODUCTION
This Court has jurisdiction under 28 U.S.C. § 1331. A complaint must state a claim that is plausible on its face. Bell Atlantic Corp. v. Twombly, 550 U.S. 544, 570 (2007). Bare conclusions are not enough. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009).

1`,
    `ARGUMENT
Summary judgment is proper when there is no genuine dispute of material fact. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986). A dispute is genuine only if a reasonable jury could find for the other side. Anderson v. Liberty Lobby, Inc., 477 U.S. 242, 248 (1986). The claim here is not plausible. Twombly, 550 U.S. at 556.

2`,
    `The limitations period was tolled. Varghese v. China Southern Airlines Co., 925 F.3d 1339, 1345 (11th Cir. 2019). The Court may also hear the state claims. 28 U.S.C. § 1367(a).

3`,
  ].join("\f");
  $("ta-sample").addEventListener("click", (e) => read(e.target, new Blob([SAMPLE], { type: "text/plain" }), "sample-brief.txt", ""));
})();
