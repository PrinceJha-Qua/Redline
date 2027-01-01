"use strict";
// Draws the benchmark page from data/benchmark.json, which bench/million/page.py writes from the result files.
(function () {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (n) => Math.round(n).toLocaleString("en-US");
  const pct = (k, n, d) => (100 * k / n).toFixed(d === undefined ? 1 : d) + "%";
  const oneIn = (k, n) => k ? "1 in " + num(n / k) : "none in " + num(n);

  const tip = $("tip");
  function hover(root) {
    const show = (el, x, y) => {
      tip.textContent = el.dataset.tip; tip.hidden = false;
      tip.style.left = Math.max(8, Math.min(x + 14, innerWidth - tip.offsetWidth - 8)) + "px";
      tip.style.top = (y + 18 + tip.offsetHeight > innerHeight ? y - tip.offsetHeight - 12 : y + 18) + "px";
    };
    root.addEventListener("pointermove", (e) => { const el = e.target.closest("[data-tip]"); if (el) show(el, e.clientX, e.clientY); else tip.hidden = true; });
    root.addEventListener("pointerleave", () => { tip.hidden = true; });
    root.addEventListener("focusin", (e) => { const el = e.target.closest("[data-tip]"); if (el) { const r = el.getBoundingClientRect(); show(el, r.left, r.bottom); } });
    root.addEventListener("focusout", () => { tip.hidden = true; });
  }

  // one row: label, bar of parts, and the figures at the right
  function bar(label, parts, n, figures, note) {
    const said = parts.map(([, k, what]) => `${num(k)} ${what}`).join(", ") + `, of ${num(n)}`;
    return `<div class="br"><span class="l">${esc(label)}${note ? `<small>${esc(note)}</small>` : ""}</span>` +
      `<span class="trk" tabindex="0" role="img" aria-label="${esc(said)}" data-tip="${esc(said)}">${parts.filter((p) => p[1]).map(([c, k]) => `<i class="${c}" style="flex:${k} 0 0"></i>`).join("")}</span>` +
      figures.map((f, i) => `<span class="n${i ? " p" : ""}">${f}</span>`).join("") + "</div>";
  }
  const head = (a, b) => `<div class="br h" aria-hidden="true"><span class="l"></span><span class="trk"></span><span class="n">${a}</span><span class="n">${b}</span></div>`;
  // n, proved, sent for checking, passed, and since the fifth run: corrected ("the case is at..."), and corrected to a wrong place
  const fakeRow = ([label, n, f, u, v, c = 0, w = 0], note) => bar(label, [["f", f, "proved fake"], ["c", c, "slips repaired with the right citation"], ["u", u + w, "sent for checking"], ["v", v, "passed as real"]].filter((p) => p[0] !== "c" || c), n, [pct(f + c, n), pct(v, n, 2)], note);

  function field(run) {
    const c = $("field"), [n, f, u0, v, fixed = 0, w = 0] = run.fakes, u = u0 + w, side = 100, all = side * side;
    const cells = new Uint8Array(all), nv = Math.round(all * v / n), nu = Math.round(all * u / n), nc = Math.round(all * fixed / n);
    // the misses and the doubtful ones fall anywhere: a fixed shuffle, the same for every visitor
    const order = Array.from({ length: all }, (_, i) => i);
    let s = 7;
    for (let i = all - 1; i > 0; i--) { s = (s * 1103515245 + 12345) % 2147483648; const j = s % (i + 1); [order[i], order[j]] = [order[j], order[i]]; }
    for (let i = 0; i < nv + nu + nc; i++) cells[order[i]] = i < nv ? 2 : i < nv + nu ? 1 : 3;
    const each = num(n / all);
    $("field-cap").textContent = `10,000 squares, each one ${each} fakes: ${num(all - nv - nu - nc)} proved fake, ${nc ? `${num(nc)} repaired, ` : ""}${num(nu)} sent for checking, ${num(nv)} passed as real.`;
    c.setAttribute("aria-label", $("field-cap").textContent);
    function draw() {
      const w = c.clientWidth, r = Math.min(2, devicePixelRatio || 1), css = getComputedStyle(document.documentElement);
      if (!w) return;
      c.width = c.height = Math.round(w * r);
      const g = c.getContext("2d"), step = c.width / side, gap = Math.max(1, step * .2);
      const ink = ["--red", "--amber", "--ink", "--blue"].map((k) => css.getPropertyValue(k).trim());
      for (let k = 0; k < 4; k++) {
        g.fillStyle = ink[k];
        const grow = k === 2 ? gap * .5 : 0;
        for (let i = 0; i < all; i++) if (cells[i] === k) g.fillRect((i % side) * step - grow / 2, Math.floor(i / side) * step - grow / 2, step - gap + grow, step - gap + grow);
      }
    }
    new ResizeObserver(draw).observe(c);
    new MutationObserver(draw).observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
  }

  function page(d) {
    const run = d.runs[d.runs.length - 1], [n, f, u0, v, fixed = 0, w = 0] = run.fakes, u = u0 + w, P = run.proving, E = run.errors;
    const fill = { fakes: num(n), stopped: `${Math.floor(1e4 * (f + u + fixed) / n) / 100}%`, fixed: pct(fixed, n), proved: pct(f, n), checking: pct(u, n), "real-checking": pct(P.sent_for_checking, P.n), passed: pct(v, n, 2) };
    document.querySelectorAll("[data-n]").forEach((e) => { e.textContent = fill[e.dataset.n]; });
    document.querySelectorAll(".fixed-only").forEach((e) => { e.hidden = !fixed; });
    field(run);

    const marks = [
      [v / n < .02, "Fakes passed as real", "below 2%", pct(v, n, 2)],
      [f / n > .8, "Fakes proved fake", "above 80%", pct(f, n), fixed ? `Another ${pct(fixed, n)} were answered with the right citation instead, together ${pct(f + fixed, n)}. The mark was set before that answer existed, so it does not count here.` : ""],
      [E.rate < 1e-4, "Real citations wrongly called fake", "below 1 in 10,000", oneIn(E.k, E.n),
        E.rate < 1e-4 && E.ci95_by_opinion[1] >= 1e-4 ? `A narrow pass: at 95% confidence, 1 in ${num(1 / E.ci95_by_opinion[1])} to 1 in ${num(1 / E.ci95_by_opinion[0])}.` : ""]];
    const met = marks.filter((m) => m[0]).length;
    $("marks-h").textContent = met === 3 ? "All three marks met." : `${["No marks", "One mark", "Two marks"][met]} met, ${["three", "two", "one"][met]} missed.`;
    $("marks-rows").innerHTML = marks.map(([ok, what, mark, got, note]) =>
      `<div class="mk ${ok ? "met" : "missed"}"><span class="chip">${ok ? "✓ Met" : "✕ Missed"}</span><b>${what}</b><span class="m">Mark: ${mark}${note ? `. ${note}` : ""}</span><span class="r">${got}</span></div>`).join("");

    const caught = fixed ? "caught" : "proved";
    $("kinds").innerHTML = head(caught, "passed") + run.kinds.slice().sort((a, b) => b[2] + (b[5] || 0) - a[2] - (a[5] || 0)).map((k) => fakeRow(k)).join("");
    $("reps").innerHTML = head(caught, "passed") + run.reporters.slice().sort((a, b) => b[2] + (b[5] || 0) - a[2] - (a[5] || 0)).map((k) => fakeRow(k)).join("");
    const causes = { volume_not_trusted: "the volume’s page records have a gap or a clash somewhere", shared_page: "several cases share the page", name_differs: "part of the name fits by chance",
      after_last: "the page is after the last case Redline holds in the volume", short_name: "the name is one short or common word", gap_in_map: "the page is in a gap of the records" };
    const why = Object.entries(run.why).filter(([k]) => causes[k]).sort((a, b) => b[1] - a[1]).slice(0, 4);
    $("why").innerHTML = `Why the rest were sent for checking and not proved: ${why.map(([k, n]) => `${causes[k]} (<b>${pct(n, u, 0)}</b>)`).join(", ")}. In each case Redline has a doubt, and it does not accuse on a doubt.${w ? ` In ${pct(w, n, 2)} of all fakes it suggested a citation that is not the one the fake was made from.` : ""}`;

    let kind = 0, at = d.examples.map(() => 0);
    const said = { F: ["v-fab", "Proved fake"], C: ["fix", "Sent to the right place"], U: ["s-cau", "Sent for checking"], V: ["v-ok", "Passed as real: a miss"], N: ["v-ok", "Not noticed: a miss"] };
    function example() {
      const [, rows] = d.examples[kind], [text, verdict, reason] = rows[at[kind] % rows.length];
      $("ex").innerHTML = `<q>${esc(text)}</q><span class="chip ${said[verdict][0]}">${said[verdict][1]}</span><p>${esc(reason || "")}</p>`;
      document.querySelectorAll("#ex-kinds button").forEach((b, i) => b.setAttribute("aria-pressed", String(i === kind)));
    }
    if (d.examples.length) {
      $("ex-kinds").innerHTML = d.examples.map((k, i) => `<button type="button" data-i="${i}">${esc(k[0])}</button>`).join("");
      $("ex-kinds").addEventListener("click", (e) => { const b = e.target.closest("button"); if (b) { kind = +b.dataset.i; example(); } });
      $("ex-next").addEventListener("click", () => { at[kind]++; example(); });
      example();
    } else document.querySelector(".try-one").hidden = true;

    const J = run.judged, wrong = (J.redline || 0) + (J.read || 0), acc = run.accused;
    $("real-h").textContent = `Real citations wrongly called fake: ${oneIn(E.k, E.n)}.`;
    $("real-p").innerHTML = `We also ran ${num(run.opinions)} published opinions through it: ${num(run.citations)} citations that judges wrote. ${num(P.n)} of them are to reporters where Redline proves fakes. It called ${num(acc)} citations fake, and every one was judged against the raw court records.${run.corrections ? ` For ${num(run.corrections.right)} more it gave the right place of a mistyped citation, and ${num(run.corrections.wrong)} times it suggested a change to a citation that was fine.` : ""}`;
    $("judged").innerHTML = `<div class="trk jbar" tabindex="0" role="img" aria-label="${num(J.text)} right, ${num(J.name || 0)} name garbled, ${num(wrong)} wrong" data-tip="${num(acc)} citations called fake">` +
      `<i class="g" style="flex:${J.text} 0 0"></i>${J.name ? `<i class="n" style="flex:${J.name} 0 0"></i>` : ""}<i class="f" style="flex:${wrong} 0 0"></i></div><div class="jd">` +
      `<div class="jrow"><b>${num(J.text)}</b><p><i class="v" style="background:var(--green)"></i>Redline was right: the citation is wrong as printed.</p></div>` +
      (J.name ? `<div class="jrow"><b>${num(J.name)}</b><p><i class="v" style="background:var(--blue)"></i>The page is right and the name is garbled in the text. Counted as Redline errors too, the rate is ${oneIn(run.errors_harsh.k, run.errors_harsh.n)}.</p></div>` : "") +
      `<div class="jrow"><b>${num(wrong)}</b><p><i class="f"></i>Redline was wrong, or the records could not settle it. Range at 95% confidence: 1 in ${num(1 / E.ci95_by_opinion[1])} to 1 in ${num(1 / Math.max(E.ci95_by_opinion[0], 1e-9))}.</p></div></div>`;
    $("slips").innerHTML = d.slips.slice(0, 7).map(([op, year, name, cite, right]) => {
      const m = right.match(/, (\d+ [^,(]+? \d+) \(\d*\)$/);
      return `<li><span class="c"><s>${esc(cite)}</s> <ins>${esc(m ? m[1] : right)}</ins></span><small>${esc(name)}, as cited in ${esc(op)} (${esc(year)})</small></li>`;
    }).join("");

    const M = d.modern;
    if (M) {
      const bad = (M.judged.redline || 0) + (M.judged.read || 0);
      $("mod-h").textContent = `${num(M.judged.text)} wrong citations found in court opinions since 2020.`;
      $("mod-p").textContent = `The runs above use printed volumes that end around 2018. These opinions are newer, from courts all over the country, and nothing in Redline was built from them. In ${num(M.opinions)} of them it wrongly called a real citation fake ${oneIn(M.errors.k, M.errors.n)}, about the same as the second run above. This was measured before the latest fixes, which were tried on these opinions, so we do not run them again.`;
      $("mod-b").innerHTML = head("verified", "to check") + bar("What it said", [["g", M.verified, "verified"], ["u", M.checking, "sent for checking"], ["f", M.accused, "called fake"]], M.citations, [pct(M.verified, M.citations, 0), pct(M.checking, M.citations, 0)], `${num(M.citations)} citations`);
      $("mod-n").textContent = `Of the ${num(M.accused)} it called fake, ${num(M.judged.text || 0)} are wrong as they stand, some by the court and some by the scanner, ${num(M.judged.name || 0)} have a garbled name, and ${num(bad)} are Redline’s mistakes or could not be settled. About 50 of those come from page headers and page numbers in the opinion being read as part of a citation.`;
    } else $("modern").hidden = true;

    if (d.runs.length > 1) {
      const rows = [["Real citations judges wrote", (r) => num(r.citations)], ["Fakes planted", (r) => num(r.fakes[0])],
        ["Real citations sent for checking", (r) => pct(r.proving.sent_for_checking, r.proving.n)],
        ["Fakes proved", (r) => pct(r.fakes[1], r.fakes[0])], ...(fixed ? [["Slips repaired with the right citation", (r) => r.fakes[4] ? pct(r.fakes[4], r.fakes[0]) : "–"]] : []), ["Fakes sent for checking", (r) => pct(r.fakes[2] + (r.fakes[5] || 0), r.fakes[0])], ["Fakes passed as real", (r) => pct(r.fakes[3], r.fakes[0], 2)],
        ["Real citations wrongly called fake", (r) => `${oneIn(r.errors.k, r.errors.n)}<small>${num(r.errors.k)} of ${num(r.errors.n)}</small>`]];
      $("runs-t").innerHTML = `<thead><tr><th></th>${d.runs.map((_, i) => `<th>${["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth"][i]} run<small>${["before any fix", "after the first fixes", "after the second fixes", "after the third fixes", "after the fourth fixes", "after the fifth fixes", "after the sixth fixes", "after the seventh fixes"][i]}</small></th>`).join("")}</tr></thead><tbody>` +
        rows.map(([l, g]) => `<tr><th scope="row">${l}</th>${d.runs.map((r) => `<td>${g(r)}</td>`).join("")}</tr>`).join("") + "</tbody>";
    } else $("runs").hidden = true;

    const T = d.styles;
    if (T) {
      const caught = T.rows.map((r) => (r[2] + r[5]) / r[1]), W = T.before, missed = Math.max(...T.rows.map((r) => r[4] / r[1]));
      $("sty-h").textContent = `California and New York write citations their own way. Redline catches ${pct(Math.min(...caught), 1, 0)} or more in every style.`;
      $("sty-p").textContent = `Every run above writes its fakes the Bluebook way. Here ${num(T.rows[0][1])} new fakes are each asked three times, once in each style, so any difference is the style’s.`;
      $("sty-b").innerHTML = head("caught", "missed") + T.rows.map((r) => fakeRow(r.slice(0, 7), r[7])).join("");
      $("sty-n").textContent = `At most ${pct(missed, 1, 2)} are missed in any style.` + (W ? ` The first time we asked, with other fakes, it caught ${pct(W.california[0], 1)} in California style and ${pct(W.new_york[0], 1)} in New York style, and did not even notice ${pct(W.new_york[1], 1)} of the New York ones, because it did not know “Ga App” and “So 3d” without periods.` : "");
    } else $("styles").hidden = true;

    const q = d.quotes;
    if (q) {
      const c = q.changed_all, m = q.page_moved_caught;
      $("quotes-h").textContent = `Change one word of a quotation, and Redline notices ${pct(c.k, c.n)} of the time.`;
      $("quotes-p").textContent = `Taken from ${num(q.volumes)} volumes of federal opinions quoting the Supreme Court. Redline compared ${num(q.compared)} quotations with the original and matched ${pct(q.matched.k, q.matched.n)}. Then we changed the ones that matched, ${num(c.n)} times.`;
      $("quotes-b").innerHTML = head("caught", "missed") + Object.entries(q.changed).map(([k, r]) => bar(k[0].toUpperCase() + k.slice(1), [["g", r.k, "caught"], ["v", r.n - r.k, "missed"]], r.n, [pct(r.k, r.n), pct(r.n - r.k, r.n, 2)])).join("") +
        bar("Page number moved by three", [["g", m.k, "caught"], ["v", m.n - m.k, "missed or not checked"]], m.n, [pct(m.k, m.n), pct(m.n - m.k, m.n, 2)]);
      $("quotes-n").textContent = q.note || "";
    } else $("quotes").hidden = true;

    const o = d.overruled;
    if (o) {
      const a = o["U.S. Reports"].outright, b = o["everything else"].outright;
      $("over-h").textContent = `Overruled cases: it knows ${num(a.says_overruled.k)} of ${num(a.cases)} from the Supreme Court, and ${pct(b.says_overruled.k, b.cases, 0)} from everyone else.`;
      $("over-p").textContent = `We searched court opinions since 2020 for cases they describe as overruled or abrogated, then asked Redline about each. It reads overrulings from the courts’ own words in opinions up to 2018 and in about a third of those since, never in the ones used for this test. So it still misses many.`;
      $("over-b").innerHTML = head("knows", "misses") + [["Supreme Court cases", a], ["Cases of every other court", b]].map(([l, r]) =>
        bar(l, [["g", r.says_overruled.k, "reported as overruled"], ["v", r.cases - r.says_overruled.k, "not reported"]], r.cases, [pct(r.says_overruled.k, r.cases, 0), pct(r.cases - r.says_overruled.k, r.cases, 0)], `${num(r.cases)} cases`)).join("");
      $("over-n").textContent = o.note || "";
    } else $("overruled").hidden = true;

    const F = d.filings;
    if (F) {
      $("fil-h").textContent = F.headline; $("fil-p").textContent = F.text;
      $("fil-b").innerHTML = `<div class="box judged wide"><div class="jd">${F.rows.map(([k, t]) => `<div class="jrow"><b>${esc(k)}</b><p>${esc(t)}</p></div>`).join("")}</div></div>`;
    } else $("filings").hidden = true;
    document.querySelectorAll(".links a[href^='#']").forEach((a) => { if ($(a.hash.slice(1)).hidden) a.hidden = true; });
    $("foot").textContent = `Engine ${run.engine}, seed ${run.seed}. Court records: Caselaw Access Project, Harvard Law School Library.`;
    document.querySelectorAll(".bars, .judged").forEach(hover);
  }

  const here = $("benchmark-data");
  if (here) page(JSON.parse(here.textContent));
  else fetch("static/data/benchmark.json").then((r) => r.json()).then(page);
})();
