"use strict";
// The Redline task pane in Word. word-live.js does the reading, checking and underlining; this draws the list.
(function () {
  const $ = (id) => document.getElementById(id);
  const LABEL = { fake: "Wrong citation", overruled: "Overruled", detail: "Check the details" };
  const RANK = { fake: 0, overruled: 1, detail: 2 };
  let live = null;

  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };
  const button = (cls, text, fn) => {
    const b = el("button", cls, text);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  };
  const many = (n, one, more) => `${n} ${n === 1 ? one : more}`;
  const title = (f) => (f.cite.name ? `${f.cite.name}, ${f.text}` : f.text);

  function why(f) {
    if (f.kind === "detail") return f.cite.warnings.join(" ") + (f.cite.case ? ` The case there is ${f.cite.case.name}, ${f.cite.case.cite}.` : "");
    return [f.cite.reason, ...(f.cite.warnings || [])].join(" ");
  }

  function fixes(f) {
    if (f.kind !== "fake" || !f.cite.name) return null;
    if (!f.fixes) return el("div", "fixes", "Looking for a real case with this name…");
    if (!f.fixes.length) return el("div", "fixes", "No real case with this name was found in Redline's data.");
    const box = el("div", "fixes");
    box.append(el("b", "", f.fixes.length === 1 ? "A real case has this name" : "Real cases with this name"));
    for (const s of f.fixes) {
      const row = el("div", "", `${s.name}, ${s.cite} (${[s.court === "U.S." ? "" : s.court, s.year].filter(Boolean).join(" ")})`);
      row.append(el("br"), button("btn small", `Use ${s.cite}`, () => live.use(f, s.cite)));
      box.append(row);
    }
    return box;
  }

  function card(f, extra) {
    const li = el("li", "finding");
    li.dataset.id = f.id;
    if (LABEL[f.kind]) li.append(el("span", `chip k-${f.kind}`, LABEL[f.kind]));
    li.append(el("div", "what", title(f)), el("div", "why", why(f)));
    const fx = f.dismissed ? null : fixes(f);
    if (fx) li.append(fx);
    const acts = el("div", "acts");
    acts.append(button("link", "Show in document", () => live.show(f)), ...(extra || []));
    li.append(acts);
    return li;
  }

  function group(id, items, label, extra) {
    const d = $(id);
    d.hidden = !items.length;
    d.querySelector("summary").textContent = label;
    d.querySelector("ul").replaceChildren(...items.map((f) => card(f, extra && extra(f))));
  }

  function render(s) {
    const st = $("status");
    st.className = s.phase;
    st.lastElementChild.textContent = s.phase === "error" ? s.error
      : s.phase === "live" ? "Checking as you type" : "Checking the document";
    $("again").hidden = false;

    const says = [];
    if (s.underlines === "old") says.push("This version of Word cannot draw Redline's underlines. Update Word to get them. The list below still works.");
    if (s.underlines === "refused") says.push("Word did not draw the underlines. It needs to be signed in to a Microsoft 365 subscription. The list below still works.");
    if (s.notes === "unread") says.push("Footnotes and endnotes could not be read, so they are not checked.");
    const missing = s.findings.filter((f) => LABEL[f.kind] && !f.dismissed && f.drawn === false).length;
    if (missing && s.underlines === "on") says.push(`${many(missing, "citation", "citations")} could not be underlined in the text. ${missing === 1 ? "It is" : "They are"} listed here.`);
    $("notice").hidden = !says.length;
    $("notice").textContent = says.join(" ");

    const open = s.findings.filter((f) => LABEL[f.kind] && !f.dismissed).sort((a, b) => RANK[a.kind] - RANK[b.kind]);
    $("wrong").replaceChildren(...open.map((f) => card(f, [button("link", "Dismiss", () => live.dismiss(f))])));

    const n = s.counts, checked = s.findings.length - (n.unknown || 0);
    $("clear").hidden = open.length > 0 || s.phase === "starting";
    $("clear").textContent = !s.findings.length ? "No case citations yet. Type or paste one."
      : checked ? `Nothing to fix in the ${many(checked, "citation", "citations")} Redline could check.` : "Redline could not check any citation here.";

    const gone = s.findings.filter((f) => f.dismissed && LABEL[f.kind]);
    const caution = s.findings.filter((f) => f.kind === "caution"), unknown = s.findings.filter((f) => f.kind === "unknown");
    group("caution", caution, `${many(caution.length, "case relies", "cases rely")} on overruled law`);
    group("unknown", unknown, `${many(unknown.length, "citation", "citations")} to look up by hand`);
    group("dismissed", gone, `${gone.length} dismissed`, (f) => [button("link", "Bring back", () => live.restore(f))]);

    if (s.focus) {
      Office.addin.showAsTaskpane().catch(() => {});    // the pane may be closed; checking goes on without it
      const li = [...document.querySelectorAll(".finding")].find((x) => x.dataset.id === s.focus);
      if (li) {
        const box = li.closest("details");
        if (box) box.open = true;
        li.classList.add("focus");
        li.scrollIntoView({ block: "center" });
      }
    }
  }

  function stop(message) {
    $("status").className = "error";
    $("status").lastElementChild.textContent = message;
  }

  const local = ["localhost", "127.0.0.1"].includes(location.hostname);
  $("where").textContent = local ? "Your text is checked by Redline on this computer. The underlines are not saved in the document."
    : `Your text is sent to ${location.hostname} to be checked. Use it for public or sample text only.`;

  if (typeof Office === "undefined") {
    stop("Word's add-in library did not load. It comes from Microsoft, so connect to the internet once and reopen this pane.");
    return;
  }
  Office.onReady(async (info) => {
    if (info.host !== Office.HostType.Word) return stop("Open this from Word: Home, then Redline.");
    const supports = (v) => Office.context.requirements.isSetSupported("WordApi", v);
    if (!supports("1.6")) return stop("This version of Word is too old for live checking. Update Word and reopen this pane.");
    live = new RedlineLive.Live({ Word, fetch: (u, o) => fetch(u, o), supports, onUpdate: render });
    Office.context.document.addHandlerAsync(Office.EventType.DocumentSelectionChanged, () => live.moved());
    $("again").addEventListener("click", () => live.recheck());
    try { await live.start(); } catch (e) { stop(`Word did not let Redline watch the document: ${e.message}`); }
  });
})();
