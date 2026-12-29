"use strict";
// What the checker, the landing page, the rerun page and the table of authorities page share: the drawing of the pages around a
// citation, and saving a proof record.
window.REDLINE_PROOF = (function () {
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

  // Where anyone can open the real case without Redline (as public_link in redline/record.py).
  function link(c) {
    if (c && c.cluster) return `https://www.courtlistener.com/opinion/${Number(c.cluster)}/case/`;
    if (c && c.attested) return null;  // known only from the opinions that cite it: no copy to open
    const m = /^(\d+) (.+) (\d+)$/.exec((c && c.cite) || "");
    return m ? `https://www.courtlistener.com/c/${encodeURIComponent(m[2])}/${m[1]}/${m[3]}/` : null;
  }

  // The last page of some cases is known only as a lower bound.
  const pages = (c) => c.sure_last ? `${esc(c.first_page)} to at least ${esc(c.sure_last)}` : `${esc(c.first_page)}–${esc(c.last_page)}`;

  // The case that owns the cited page, between the cases printed before and after it.
  function strip(map, page) {
    const on = map.on.find((c) => c.first_page < page && page < c.last_page) || map.on[0];
    if (!on) return "";
    const at = Math.min(1, Math.max(0, (page - on.first_page) / Math.max(1, (on.sure_last || on.last_page) - on.first_page)));
    const side = (c) => `<div class="sp">${c ? `<b title="${esc(c.name)}">${esc(c.name)}</b><span>${pages(c)}</span>` : ""}</div>`;
    return `<div class="strip" role="img" aria-label="Page ${esc(page)} is inside ${esc(on.name)}, pages ${pages(on)}">
      ${side(map.before)}<div class="sp on"><b>${esc(on.name)}</b><span>pages ${pages(on)}</span>
      <span class="pin" style="--at:${(at * 100).toFixed(1)}%;--shift:${at > .8 ? "-88%" : at < .2 ? "-12%" : "-50%"}"><i>cited: page ${esc(page)}</i></span></div>${side(map.after)}</div>`;
  }

  // The pages around a fabricated citation, from the store.
  async function around(c) {
    const volume = c.page_case.id.split(":").slice(0, 2).join(":");
    const r = await fetch(`api/page?${new URLSearchParams({ volume, page: c.page })}`);
    if (!r.ok) throw new Error("not found");
    return r.json();
  }

  // Ask the server for a file (a record, unless `what` says otherwise) and save it. `body` is an object
  // (sent as JSON) or a FormData.
  async function save(url, body, what = "record") {
    const form = body instanceof FormData;
    let r;
    try {
      r = await fetch(url, { method: "POST", headers: form ? {} : { "Content-Type": "application/json" }, body: form ? body : JSON.stringify(body) });
    } catch (e) { throw new Error(`The ${what} could not be made. Is the server running?`); }
    if (!r.ok) {
      const d = await r.json().catch(() => ({}));
      throw new Error(typeof d.detail === "string" ? d.detail : `The ${what} could not be made (${r.status}).`);
    }
    const m = /filename="([^"]+)"/.exec(r.headers.get("Content-Disposition") || "");
    const name = m ? m[1] : "brief.proof-record.pdf", href = URL.createObjectURL(await r.blob());
    const a = document.createElement("a");
    a.href = href; a.download = name; document.body.append(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(href), 60_000);
    return { name };
  }

  async function busy(button, work, saying = "Writing the record…") {
    const label = button.textContent;
    button.disabled = true; button.textContent = saying;
    try { return await work(); } finally { button.disabled = false; button.textContent = label; }
  }

  return { esc, link, strip, around, save, busy };
})();
