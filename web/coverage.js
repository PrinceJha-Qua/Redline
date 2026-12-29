"use strict";
fetch("static/data/coverage.json").then((r) => (r.ok ? r.json() : Promise.reject())).then((c) => {
  const pct = (x) => `${(100 * x).toFixed(1)}%`, n = (x) => x.toLocaleString("en-US");
  const row = (k) => `<tr><th scope="row">${k.name}</th><td class="num">${n(k.citations)}</td>
    <td class="cv-cell"><span class="cv-bar" aria-hidden="true"><i class="ok" style="width:${100 * k.verified}%"></i><i class="part" style="width:${100 * k.lawsuit}%"></i></span></td>
    <td class="num"><b>${pct(k.verified)}</b>${k.lawsuit >= 0.0005 ? `<br><small>+${pct(k.lawsuit)} lawsuit found</small>` : ""}</td></tr>`;
  const table = (title, rows) => `<div class="card cv-card"><h2>${title}</h2><table class="cv-table"><thead><tr><th scope="col">Citations to</th><th scope="col" class="num">Checked</th><th scope="col" class="cv-cell"></th>
    <th scope="col" class="num">Verified</th></tr></thead><tbody>${rows.map(row).join("")}</tbody></table></div>`;
  document.getElementById("cv").innerHTML = `<p class="cv-big"><b>${pct(c.verified)}</b> of ${n(c.citations)} citations verified, from ${n(c.opinions)} opinions.</p>
    <p>${c.lawsuit >= 0.0005 ? `For another <b>${pct(c.lawsuit)}</b>, Redline confirmed that the lawsuit is real by its docket number, but has no record of that decision. ` : ""}Redline marked ${n(c.flagged)} of them as fabricated. ${c.flagged_note}</p>
    ${table("By kind of citation", c.kinds)}${table("The 25 reporters judges cite most", c.reporters)}`;
}).catch(() => { document.getElementById("cv").innerHTML = "<p>The measurement could not be loaded.</p>"; });
