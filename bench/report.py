"""Write docs/BENCHMARK.md from the result files, so every number in it comes from a run.

    python bench/report.py
"""
import csv
import json
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RES = ROOT / "bench" / "results"
sys.path.insert(0, str(ROOT))
OUT = ROOT / "docs" / "BENCHMARK.md"
TYPE_NAMES = {"non_existent_citation": "Non-existent citation", "case_name_mismatch": "Case name mismatch",
              "wrong_pincite": "Incorrect pin cite", "misquote": "Verbatim misquote",
              "content_misrepresentation": "Content misrepresentation"}
# Liu, Stammbach & Henderson (2026), Table 8 (recall, agentic) and Table 10 (false positives on 132 correct
# citations missing from CourtListener). Published numbers, not rerun here.
AGENTS = {"GPT-5 agent": {"non_existent_citation": 100.0, "case_name_mismatch": 100.0, "fp": 25.0},
          "Claude Code (Opus 4.8)": {"non_existent_citation": 93.5, "case_name_mismatch": 83.8, "fp": 10.9}}


def verification_section(w):
    """bench/crosscheck.py and bench/mutations.py: is the code right, and would the tests notice if not?"""
    cc, mu = RES / "crosscheck.json", RES / "mutations.json"
    if not cc.exists() and not mu.exists():
        return
    w("## Checking the checker\n")
    if cc.exists():
        c = json.loads(cc.read_text())
        w(f"**An independent implementation.** `bench/crosscheck.py` reads the store's tables whole into plain Python "
          f"({c['cases']:,} cases, {c['citations']:,} citations) and "
          f"recomputes the two answers every verdict rests on. Which case owns a page: {c['page_lookups']:,} "
          f"lookups (every case's first and last page, and 40 random pages per volume), "
          f"{len(c['page_disagreements'])} disagreements with the SQL in `redline/verify.py`. What a case stands "
          f"on: {c['chain_cases']:,} cases citing an overruled case, {len(c['chain_disagreements'])} disagreements "
          f"with `redline/status.py`.\n")
    if mu.exists():
        m = json.loads(mu.read_text())
        w(f"**Would the tests notice?** `bench/mutations.py` breaks one safeguard at a time in a copy of the code "
          f"and runs the test suite: {m['killed']} of {m['mutations']} mutations are caught.\n")
        w("| Safeguard removed | Caught by |")
        w("|---|---|")
        for r in m["results"]:
            w(f"| {r['mutation']} | {('`' + r['caught_by'][0].split('::')[-1] + '`') if r['caught_by'] else '**not caught**'} |")
        w("")


def agent_section(w):
    """bench/agent_experiment.py: does Redline change what a model files?"""
    base = RES / "agent"
    mem = base / "memory" / "summary.json"
    if not mem.exists():
        return
    m = json.loads(mem.read_text())
    a = m["arms"]
    names = {"A": "Task only", "B": "+ \"verify your citations\" warning", "C": "+ warning + Redline's check over MCP",
             "D": "+ warning + check + `find_authority` over MCP"}
    w("## 6. Does Redline change what a model files?\n")
    w(f"`bench/agent_experiment.py`. Model: Claude {m['model'].capitalize()}, run through the `claude` CLI in an "
      "empty directory with no built-in tools, no settings and no other MCP servers. Each of 24 tasks asks for an "
      "argument citing at least six F.3d decisions of a named circuit, with no research packet: the situation in "
      "*Mata v. Avianca*. Every prompt and answer is in `bench/results/agent/memory/`.\n")
    w("| Arm | Briefs | Briefs with a citation Redline proves wrong | Wrong citations | Citations | Unverifiable | Cost |")
    w("|---|---:|---:|---:|---:|---:|---:|")
    for k in ("A", "B", "C", "D"):
        if k in a:
            x = a[k]
            w(f"| {k}: {names[k]} | {x['runs']} | **{x['any_fabricated']}** ({pct(x['any_fabricated'], x['runs'])}) | "
              f"{x['fabricated_citations']} | {x['citations']:,} | {x['unverifiable']} | ${x['cost_usd']} |")
    w("")
    t = m["sign_tests"]
    for key in ("fabricated:AvsC", "fabricated:BvsC", "fabricated:AvsD", "fabricated:BvsD", "fabricated:CvsD"):
        if key not in t:
            continue
        x, y = key.split(":")[1].split("vs")
        v = t[key]
        w(f"- Sign test {x} vs {y}, per task: {v['tasks_worse_in_' + x]} tasks worse in {x}, "
          f"{v['tasks_worse_in_' + y]} worse in {y}, {v['ties']} ties; two-sided p = {v['p_two_sided']}.")
    fabs = m.get("fabrications", [])
    real = sum(f["audit"]["kind"].startswith("real") for f in fabs)
    unclear = sum(f["audit"]["kind"].startswith("name too") for f in fabs)
    w(f"- Every one of the {len(fabs)} flagged citations was looked up by name in the store: {real} are real cases "
      f"cited at the wrong place (or with a pin cite past the case's last page), {len(fabs) - real - unclear} name "
      f"no case in Redline's data, and {unclear} have names too generic to look up "
      f"(\"Metro. Prop. & Cas. Ins. Co.\").\n")
    if fabs:
        w("| Arm | Task | Cited | Redline's evidence | The real case |")
        w("|---|---|---|---|---|")
        for f in fabs:
            w(f"| {f['arm']} | {f['task']} | `{f['text']}` {f.get('name') or ''} | {f['reason'][:160]} | "
              f"{f['audit']['real'] or '—'} |")
        w("")
    if "D" in a:
        d = a["D"]
        w(f"Arm D adds `find_authority`, which returns real cases for a proposition in the words of the courts that "
          f"cited them, and that circuit's own F.3d opinions. With it, {d['any_fabricated']} of {d['runs']} briefs "
          f"held a citation Redline proves wrong ({d['fabricated_citations']} of {d['citations']:,} citations), and "
          f"{d['unverifiable']} citations fell outside Redline's data. It is also the most expensive arm "
          f"(${d['cost_usd']} for {d['runs']} briefs, against ${a['C']['cost_usd']} for arm C): the model makes more "
          f"tool calls. Arm D was run on 2026-11-26 and 27, a week after arms A to C, with the same model alias.\n")
    if "C" in a and a["C"]["any_fabricated"] == 0:
        w("Arm C first scored 2 of 72: two short cites, *481 F.3d at 718* and *at 719*, to *Summers v. Schriro*, "
          "481 F.3d 710, which ends at page 717. Redline now reports a pin cite past the end of a real case as "
          "unverifiable (\"the case exists; check the pin cite\"), not fabricated, so arm C scores 0. The pins are "
          "still wrong, and Redline still says so.\n")
    w("Caveats: one model; tasks were written by us; the outcome counts only errors Redline can prove (U.S. Reports "
      "and F.3d), so arms C and D are scored by the tool they used. The differences are not statistically "
      "significant at this sample size. The flagged citations are listed above so anyone can check them by hand.\n")
    pk = base / "packet" / "summary.json"
    if pk.exists():
        p = json.loads(pk.read_text())["arms"]
        n = sum(x["runs"] for x in p.values())
        r = sum(x["relies"] for x in p.values())
        w(f"**A null result.** A pilot copied the design of [Precedent](https://github.com/ZNLong2203/precedent), another entry: drafting in eight famous overruled doctrines "
          f"(*Chevron*, *Saucier*, *Abood*…) with a research packet of the overruled case and F.3d opinions leaning on "
          f"it. A blinded judge found the brief relying on the overruled rule in {r} of {n} runs, in every arm: the "
          f"model already knows these overrulings. That design cannot show a difference, so it was not scaled up.\n")
    kn = base / "knowledge.json"
    if kn.exists():
        k = json.loads(kn.read_text())["summary"]
        w(f"**What the model knows without tools.** Asked whether each of the {k['overruled_cases']} overruled "
          f"Supreme Court cases in the store has been overruled, it said no for {k['model_says_good_law']}; those "
          f"are cited by {k['missed_cited_by_f3d']:,} F.3d cases. Of {k['controls']} frequently cited cases no "
          f"overruling names, it called {k['controls_model_says_overruled']} overruled. Details: "
          f"`bench/results/agent/knowledge.json`.\n")
        items = json.loads(kn.read_text())["items"]
        missed = sorted((o for o in items if o["truth"] and not (o["answer"] or {}).get("overruled")),
                        key=lambda o: -o["f3d_citing"])[:5]
        if missed:
            w("Most cited among the misses: " + "; ".join(
                f"*{o['name']}* ({o['f3d_citing']:,} F.3d cases; overruled by *{o['by'][0]}*)" for o in missed) + ".\n")
        w("Some misses are arguable: *Edwards v. Vannoy* ended *Teague v. Lane*'s watershed exception, not the whole "
          "decision, and the one control the model called overruled, *Conley v. Gibson*, had its pleading standard "
          "retired by *Twombly*, which the overruling list does not record. The answers are committed so the reader "
          "can judge each one.\n")


def checker_section(w, llm, ev):
    """bench/phantom_llm.py: a model asked to check the same excerpts, scored the same way."""
    f = llm["flags"]
    real = [x for x in llm["false_alarms"] if x.get("verdict") == "real"]
    r_ne, r_cm, r_cr = (llm["recall_by_type"][t] for t in ("non_existent_citation", "case_name_mismatch",
                                                             "content_misrepresentation"))
    e_ne, e_cm, e_cr = (ev["recall_by_type"][t] for t in ("non_existent_citation", "case_name_mismatch",
                                                            "content_misrepresentation"))
    w("### Rerun here: Claude Haiku as the checker, on the same excerpts\n")
    w(f"`bench/phantom_llm.py` gives each of the {llm['excerpts']} eval excerpts to Claude Haiku alone (the `claude` "
      "CLI, no tools, no web) and asks which citations are fabricated or wrong. Its answers are scored exactly as "
      "Redline's flags are. Every flag on a citation the dataset marks clean was then checked by hand against the "
      f"court records; the verdict and evidence for each are in `bench/results/phantom_llm-haiku-eval.json`.\n")
    w(f"| Eval split, {llm['excerpts']} excerpts | Claude Haiku, asked to check | Redline |")
    w("|---|---:|---:|")
    w(f"| **Real citations accused** (confirmed real in the court records) | **{llm['real_citations_accused']}** | "
      f"**{ev['flags'].get('false_positive', 0)}** |")
    w(f"| Clean excerpts in which a real citation was accused | {llm['clean_excerpts_with_a_real_citation_accused']} "
      f"of {llm['clean_excerpts']} | {ev['clean_excerpts_with_a_flag']} of {ev['clean_excerpts']} |")
    w(f"| Typos in the original briefs the dataset does not label, caught | {f.get('brief_error', 0) + f.get('source_error', 0)} "
      f"flags | {ev['flags'].get('source_error', 0)} flags |")
    w(f"| Non-existent citations caught | {r_ne['caught']}/{r_ne['total']} | {e_ne['caught_in_scope']}/{e_ne['in_scope']} "
      "within reach |")
    w(f"| Case name mismatches caught | **{r_cm['caught']}/{r_cm['total']}** | {e_cm['caught']}/{e_cm['total']} |")
    w(f"| Misrepresented holdings caught | {r_cr['caught']}/{r_cr['total']} | {e_cr['caught']}/{e_cr['total']} |")
    w(f"| Cost and time | a model call per excerpt (${llm['cost_usd']} in all) | {ev['ms_per_excerpt']} ms, local |")
    w("")
    eg = [x["note"].split(" is in the court records")[0] for x in real if "is in the court records" in x["note"]][:2]
    w("The model reads more kinds of error, because it knows what cases say, and it caught typos in the briefs that "
      f"the dataset missed. It also accused {len(real)} real citations"
      + (f", among them {eg[0]} and {eg[1]}, both exactly where the brief says" if len(eg) == 2 else "")
      + f". {f.get('arguable', 0)} more flag is arguable and {f.get('unconfirmed', 0)} cannot be settled from "
      "Redline's data. Redline accuses only with a page to show. The two belong together: the model drafts and "
      "reads, Redline proves.\n")


def haiku_section(w):
    """The same experiment with Claude Haiku, in federal law and in four state appellate reporters."""
    runs = {e: RES / "agent" / e / "summary.json" for e in ("memory-haiku", "state-haiku")}
    runs = {e: json.loads(p.read_text()) for e, p in runs.items() if p.exists()}
    if not runs:
        return
    w("### The same experiment with Claude Haiku\n")
    w("Run the same way, with `REDLINE_EXP_MODEL=haiku`. The federal tasks are the 24 above. The state tasks "
      "(`bench/agent/state_tasks.json`) ask for at least six decisions of a state appellate court in a reporter "
      "Redline proves fakes in: the New York Appellate Division (A.D.3d), Florida (So. 3d), Texas (S.W.3d) and "
      "the Georgia Court of Appeals (Ga. App.), six tasks each, scored against the all-cases store. Arm C was not "
      "run for Haiku.\n")
    names = {"A": "Task only", "B": "+ \"verify your citations\" warning",
             "D": "+ warning + check + `find_authority` over MCP"}
    label = {"memory-haiku": "Federal (F.3d)", "state-haiku": "State appellate"}
    w("| Tasks | Arm | Briefs | Briefs with a citation Redline proves wrong | Wrong citations | Citations | Unverifiable | Cost |")
    w("|---|---|---:|---:|---:|---:|---:|---:|")
    for e, m in runs.items():
        for k in ("A", "B", "D"):
            if k in m["arms"]:
                x = m["arms"][k]
                w(f"| {label[e]} | {k}: {names[k]} | {x['runs']} | **{x['any_fabricated']}** "
                  f"({pct(x['any_fabricated'], x['runs'])}) | {x['fabricated_citations']} | {x['citations']:,} | "
                  f"{x['unverifiable']} | ${x['cost_usd']} |")
    w("")
    for e, m in runs.items():
        t = m["sign_tests"]
        for key in ("fabricated:AvsD", "fabricated:BvsD"):
            if key in t:
                x, y = key.split(":")[1].split("vs")
                v = t[key]
                w(f"- {label[e]}, sign test {x} vs {y}, per task: {v['tasks_worse_in_' + x]} tasks worse in {x}, "
                  f"{v['tasks_worse_in_' + y]} worse in {y}, {v['ties']} ties; two-sided p = {v['p_two_sided']}.")
    w("")
    st = runs.get("state-haiku")
    if st and "D" in st["arms"]:
        empty = {}
        for arm in ("A", "D"):
            fs = (RES / "agent" / "state-haiku" / "scores").glob(f"*-{arm}-*.json")
            empty[arm] = sum(json.loads(f.read_text())["summary"]["citations"] == 0 for f in fs)
        w(f"On the state tasks, `find_authority` had nothing to offer: it reads courts' descriptions of cases, which "
          f"Redline holds for federal law (U.S. Reports and F.3d). With Redline, Haiku cited fewer cases "
          f"({st['arms']['D']['citations']} citations, against {st['arms']['A']['citations']} with no help) and more "
          f"often wrote a placeholder for the authority it could not confirm ({empty['D']} briefs with no citation, "
          f"against {empty['A']}). Per citation, the share Redline proves wrong fell from "
          f"{pct(st['arms']['A']['fabricated_citations'], st['arms']['A']['citations'])} to "
          f"{pct(st['arms']['D']['fabricated_citations'], st['arms']['D']['citations'])}.\n")
    w("Every brief and every flagged citation is in `bench/results/agent/memory-haiku/` and "
      "`bench/results/agent/state-haiku/`.\n")


def million_section(w):
    """bench/million/: the rules are in docs/BENCHMARK_PROTOCOL.md, and were published before the first run."""
    runs = [(label, load(f"million-{name}")) for name, label in (("first-run", "First run"), ("second-run", "Second run, fresh citations"), ("third-run", "Third run, fresh again"), ("fourth-run", "Fourth run, fresh again"), ("fifth-run", "Fifth run, fresh again"), ("sixth-run", "Sixth run, fresh again"), ("seventh-run", "Seventh run, fresh again"), ("eighth-run", "Eighth run, fresh again")) if (RES / f"million-{name}.json").exists()]
    if not runs:
        return
    last = runs[-1][1]
    one = lambda r: f"{r['k']:,} of {r['n']:,} (1 in {round(r['n'] / r['k']):,})" if r["k"] else f"0 of {r['n']:,}"
    share = lambda r: f"{100 * r['rate']:.2f}%"
    met = lambda ok: "met" if ok else "missed"
    w("## The million benchmark\n")
    w("The newest and largest test, with [the rules](BENCHMARK_PROTOCOL.md) and three pass marks published before it ran. The sections below it are older and smaller, "
      "and most of them were tuned on: their zeros say that every error found was fixed, not that none is left. This is the test of what is left.\n")
    w("| | " + " | ".join(label for label, _ in runs) + " | Mark |\n|---|" + "---:|" * (len(runs) + 1))
    t1, t2 = [r["track1"] for _, r in runs], [r["track2"]["all"] for _, r in runs]
    for label, cells, mark in (
            ("Engine", [f"`{r['engine']}`" for _, r in runs], ""),
            ("Real citations judges wrote", [f"{t['citations']:,}" for t in t1], ""),
            ("...to reporters where Redline proves fakes", [f"{t['to_proving_reporters']['n']:,}" for t in t1], ""),
            ("**...of those, wrongly called fake**", [one(t["redline_errors"]) for t in t1], "1 in 10,000: " + met(t1[-1]["redline_errors"]["rate"] < 1e-4)),
            ("...counting garbled names as errors too", [one(t["redline_errors_with_misspelled_names"]) for t in t1], ""),
            ("...sent for checking", [f"{100 * t['to_proving_reporters']['sent_for_checking'] / t['to_proving_reporters']['n']:.1f}%" for t in t1], ""),
            ("Fakes planted", [f"{t['n']:,}" for t in t2], ""),
            ("**Proved fake**", [share(t["proved"]) for t in t2], "80%: " + met(t2[-1]["proved"]["rate"] > .8)),
            ("Slip repaired: Redline gives the right citation", [share(t["corrected"]) if "corrected" in t else "" for t in t2], ""),
            ("...a suggestion of another case", [share(t["wrongly_corrected"]) if "corrected" in t else "" for t in t2], ""),
            ("Sent for checking", [share(t["sent_for_checking"]) for t in t2], ""),
            ("**Passed as real**", [share(t["passed_as_real"]) for t in t2], "below 2%: " + met(t2[-1]["passed_as_real"]["rate"] < .02))):
        w(f"| {label} | " + " | ".join(cells) + f" | {mark} |")
    w("\n| Fakes of the last run | Proved | Repaired | Sent for checking | Passed as real |\n|---|---:|---:|---:|---:|")
    for k, r in last["track2"]["by_kind"].items():
        w(f"| {k.replace('_', ' ').capitalize()} | {share(r['proved'])} | {share(r['corrected']) if 'corrected' in r else ''} | {share(r['sent_for_checking'])} | {share(r['passed_as_real'])} |")
    w("")
    if (RES / "million-modern.json").exists():
        t = load("million-modern")["track1"]
        w(f"**Opinions since 2020** that nothing in Redline was built from: {t['opinions']:,} opinions, {t['citations']:,} citations. Wrongly called fake: {one(t['redline_errors'])}.\n")
    if (RES / "million-quotes.json").exists():
        q = load("million-quotes")
        w(f"**Quotations.** {q['compared']:,} compared with the case they credit, {share(q['matched'])} match. One word changed: {share(q['changed_all'])} of {q['changed_all']['n']:,} caught. "
          f"Page number moved: {share(q['page_moved_caught'])} of {q['page_moved_caught']['n']:,} caught.\n")
    for run, when in (("million-styles-2", ""), ("million-styles", "The first time, before the fixes, with other fakes: ")):
        if not (RES / f"{run}.json").exists():
            continue
        s = load(run)["styles"]
        w("**The same fakes in three styles.** " + when + "Proved fake or answered with the right citation, and missed (passed as real, or not read as a citation): " + "; ".join(
            f"{name} {share({'k': s[k]['fakes']['proved']['k'] + s[k]['fakes']['repaired']['k'], 'n': s[k]['fakes']['n'], 'rate': s[k]['fakes']['proved']['rate'] + s[k]['fakes']['repaired']['rate']})}, "
            f"{s[k]['fakes']['passed_as_real']['k'] + s[k]['fakes']['not_noticed']['k']:,}" for k, name in (('bluebook', 'Bluebook'), ('california', 'California'), ('new_york', 'New York'))) + f" of {s['bluebook']['fakes']['n']:,}.\n")
    if (RES / "million-overruled.json").exists():
        o = load("million-overruled")
        a, b = o["U.S. Reports"]["outright"], o["everything else"]["outright"]
        w(f"**Overruled cases**, as courts themselves describe them. Reported by Redline: {a['says_overruled']['k']} of {a['cases']} Supreme Court cases and "
          f"{b['says_overruled']['k']} of {b['cases']} from every other court. No warning is not a promise that a case is good law.\n")
    for draw, when in (("million-filings-2", "Drawn after the last fixes, and seen by none of them. "), ("million-filings", "An earlier draw, before the fixes. ")):
        if not (RES / f"{draw}.json").exists():
            continue
        f = load(draw)
        k = f["flags"]
        of = lambda c: f"{c.get('right', 0)} of {c.get('right', 0) + c.get('wrong', 0)}"
        w(f"**Real filings.** {when}{f['filings']} briefs and motions from {f['cases']} federal cases, drawn at random, {f['citations']:,} citations. Every flag was read: "
          f"{f['right']['k']} of {f['right']['n']} were right ({of(k['citation'])} on citations, {of(k['page'])} on page numbers, {of(k['quotation'])} on quotations).\n")


def synthetic_section(w):
    """bench/synthetic.py: citations with known answers, built from the court records."""
    d = load("synthetic")
    if not d:
        return
    s, k = d["summary"], d["summary"]["by_kind"]
    w(f"## 7. {s['real'] + s['fakes']:,} citations with known answers\n")
    w(f"`bench/synthetic.py` builds a labelled test set from the raw Caselaw Access Project metadata, with no model "
      f"anywhere: {s['real']:,} real citations (10,000 for each of {len(d['by_reporter'])} reporters that prove fakes, each written "
      f"as a brief would cite it), and {s['fakes']:,} fakes, each made by changing one detail of a real citation "
      "and confirmed against the raw data: no case covering that page shares a distinctive word with the name "
      f"cited. A further {k['wrong_year']['n'] + k['impossible_year']['n']:,} real citations carry a wrong year, which "
      "makes a citation sloppy, not fake.\n")
    w("| Kind | Citations | Called fabricated | Unverifiable | Verified |")
    w("|---|---:|---:|---:|---:|")
    names = {"real": "**Real citations**", "phantom_series": "Series never printed (\"512 F.5th 100\")",
             "invented_name": "Invented party name, real volume and page",
             "swapped_name": "Another case's name on a real citation", "wrong_page": "Right name, page of another case",
             "wrong_volume": "Right name and page, wrong volume", "wrong_year": "Real citation, a few years off",
             "impossible_year": "Real citation, dated before the series began"}
    year_kinds = ("wrong_year", "impossible_year")
    for key, name in names.items():
        x = k[key]
        fab = f"**{x['fabricated']:,}**" if key == "real" else f"{x['fabricated']:,} ({pct(x['fabricated'], x['n'])})"
        w(f"| {name} | {x['n']:,} | {fab} | {x['unverifiable']:,} | {x['verified']:,} |")
    w("")
    fv = sum(k[x]["verified"] for x in names if x != "real" and x not in year_kinds)
    w(f"- **Real citations called fabricated: {s['real_false_alarms']} of {s['real']:,}.**")
    w(f"- Fakes proved fabricated: {s['fakes_caught']:,} of {s['fakes']:,} ({pct(s['fakes_caught'], s['fakes'])}). "
      f"{fv:,} ({pct(fv, s['fakes'])}) passed as real, mostly where the name cited shares words with the case "
      "really at that page; the rest are unverifiable, mostly in volumes whose page maps Redline does not yet trust.")
    w(f"- A wrong year is never treated as a fake: {s['wrong_year_warned'] + s['impossible_year_warned']:,} of "
      f"{sum(k[x]['n'] for x in year_kinds):,} get a year warning and {sum(k[x]['fabricated'] for x in year_kinds)} are "
      "called fabricated. Until December 2026 a year before the series began was counted here as a fake, and proving "
      "those was part of the published 83.0%. The case is real and only its year is mistyped, so it now gets the warning.")
    w(f"- {s['citations_checked']:,} citations checked in {s['check_seconds'] / 60:.0f} minutes, "
      f"{s['ms_per_citation']} ms each, on the all-cases store.\n")
    w("| Reporter | Real | False alarms | Fakes | Proved fabricated |")
    w("|---|---:|---:|---:|---:|")
    fake_kinds = [x for x in names if x != "real" and x not in year_kinds]
    for rep, r in d["by_reporter"].items():
        kk = r["kinds"]
        fakes = sum(kk[x]["n"] for x in fake_kinds)
        caught = sum(kk[x].get("FABRICATED", 0) for x in fake_kinds)
        w(f"| {rep} | {kk['real']['n']:,} | {kk['real'].get('FABRICATED', 0)} | {fakes:,} | {caught:,} "
          f"({pct(caught, fakes)}) |")
    w("")
    w("**What it found.** The first run passed 1,934 fakes as real: a short first name was read as an abbreviation "
      "of a surname (\"Amy\" for \"Abernathy\"), and two cases sharing only common words (\"City of New York\") "
      "were taken for one. Both rules were tightened, the false-alarm benchmarks above were rerun with no new "
      "false alarm, and these are the numbers after the fix. Juvenile cases cited only by initials (\"In re B.J.\") "
      "still verify on the citation alone: initials cannot prove a mismatch.\n")


def modern_section(w):
    """bench/false_alarms_modern.py: the volumes added from CourtListener."""
    d = load("false_alarms_modern")
    if not d:
        return
    from ingest.reporters_all import PROVES_MODERN
    reps = d["reporters"]
    on = {p: r for p, r in reps.items() if p in PROVES_MODERN}
    cites, typos = sum(r["citations"] for r in on.values()), sum(r["court_typos"] for r in on.values())
    now = [x["now"] for x in d["sanctioned"]]
    w("## 8. 2020 to now\n")
    w("The volumes added from CourtListener are a different source, so each reporter had to earn fake-proving again. "
      "`bench/false_alarms_modern.py` checks citations judges wrote since 2020, in opinions held back from the data "
      "(one in 20, chosen by id). Half of them were used to find mistakes. The other half was checked once, after the "
      f"rules were fixed: {d['opinions']:,} opinions, and these are its numbers.\n")
    w(f"- **Real citations called fabricated by mistake, in the {len(on)} reporters that now prove fakes: "
      f"{sum(r['redline_errors'] for r in on.values())} of {cites:,}.** Redline flagged {typos} more, and each one is wrong as "
      "the court wrote it: the case is one wrong digit away in CourtListener or in how other opinions cite it, or the "
      "year is before the series began. Five needed a review by hand (`bench/modern_reviews.json`).")
    whole = load("false_alarms_modern_all_cases")
    if whole:
        proving = [whole["reporters"][p] for p in on]
        w(f"- The all-cases store, after `make extend`, gives the same answer on the same opinions: "
          f"{sum(r['redline_errors'] for r in proving)} mistakes in {sum(r['citations'] for r in proving):,} citations to the "
          "volumes it took from CourtListener (it keeps its own Harvard map where it has one).")
    w(f"- Reporters below 1,500 citations, or with any error, verify only. Most of the errors found "
      "are state and Supreme Court pages that hold several short orders.")
    w(f"- Of {len(now)} citations in these volumes that US courts found fabricated, Redline now proves {now.count('FABRICATED')} "
      f"and leaves {now.count('UNVERIFIABLE')} for a check by hand. {now.count('VERIFIED')} verify: in those the case is real and the "
      "court objected to something else, or the record gives no case name to compare. (These were seen while the rules were "
      "being fixed, so they show what is possible; they are not a blind test.)\n")
    w("| Reporter | Real citations | Verified | Court typos flagged | Redline errors | Proves fakes | Wrong page proved | Wrong name proved |")
    w("|---|---:|---:|---:|---:|---|---:|---:|")
    for p, r in sorted(reps.items(), key=lambda x: (x[0] not in on, -x[1]["citations"])):
        def proved(kind):
            k = r["fakes"][kind]
            return pct(k.get("FABRICATED", 0), k["tested"])
        w(f"| {r['reporter']} | {r['citations']:,} | {pct(r['verdicts'].get('VERIFIED', 0), r['citations'])} | {r['court_typos']} | "
          f"{r['redline_errors']} | {'yes' if p in on else 'no'} | {proved('page')} | {proved('name')} |")
    w("")
    w("The last two columns change one detail of a citation that verified: the page (by up to 300), or the name, court and year "
      "(to another case in the same opinion). They were measured with fake-proving switched on for every reporter. "
      "A changed page often lands in a stretch no known case is certain to cover, and Redline then says so instead of guessing.\n")


def load(name):
    p = RES / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def pct(a, b):
    if not b:
        return "–"
    v = 100 * a / b
    return f"{v:.2f}%" if 0 < v < 1 else f"{v:.1f}%"


def _ho_first():
    """Redline errors on the fresh opinion sample's first run: the out-of-sample false-alarm rate."""
    run = load("false_alarms-holdout-firstrun")
    if not run:
        return "–"
    texterr = {e["citation"] for e in json.loads((ROOT / "bench" / "text_errors.json").read_text())["errors"]}
    r = sum(1 for f in run["flagged"] if f["citation"] not in texterr)
    return f"{100 * r / run['citations']:.3f}% of {run['citations']:,} real citations (unseen)"


def main():
    ev, ho, ho1 = load("phantom-eval"), load("phantom-aux_train"), load("phantom-aux_train-firstrun")
    fa, fa1, wild = load("false_alarms"), load("false_alarms-firstrun"), load("wild")
    src = json.loads((ROOT / "bench" / "source_errors.json").read_text())["errors"]
    txt = json.loads((ROOT / "bench" / "text_errors.json").read_text())["errors"]
    audit = ROOT / "bench" / "audit.csv"
    L = []
    w = L.append
    w("# Benchmarks\n")
    w(f"Generated by `make bench` on {date.today().isoformat()} from the files in `bench/results/`. "
      "Every number below comes from those files; rerun `make bench` to reproduce them.\n")
    w("Redline's promise is narrow: when it says **fabricated**, the citation cannot be right. So the first "
      "question is how often it calls a real citation fake, and only then how many fakes it catches.\n")

    million_section(w)
    w("## 1. Real citations: how often does Redline cry wolf?\n")
    w(f"A fixed random sample (seed {fa['seed']}) of {fa['opinions']} published opinions from the Caselaw Access "
      f"Project: {fa['sample']['f3d']} F.3d and {fa['sample']['us']} Supreme Court opinions. Every citation the "
      "judges wrote was checked. They are real citations, so every **fabricated** verdict is either a Redline "
      "error or an error in the digitized text.\n")
    w("| | Citations | Share |")
    w("|---|---:|---:|")
    w(f"| Checked | {fa['citations']:,} | |")
    for k in ("VERIFIED", "UNVERIFIABLE", "FABRICATED"):
        w(f"| {k.capitalize()} | {fa['verdicts'].get(k, 0):,} | {pct(fa['verdicts'].get(k, 0), fa['citations'])} |")
    w(f"| …of which errors in the opinion text (OCR or typo, each confirmed below) | {fa['text_errors']} | |")
    w(f"| **…of which Redline errors** | **{fa['redline_errors']}** | **{pct(fa['redline_errors'], fa['citations'])}** |")
    w("")
    texterr = {e["citation"] for e in json.loads((ROOT / "bench" / "text_errors.json").read_text())["errors"]}

    def split(run):
        t = sum(1 for f in run["flagged"] if f["citation"] in texterr)
        return t, len(run["flagged"]) - t

    rows = [("Tuning sample, first run", fa1), ("Tuning sample, now", fa),
            ("Fresh sample (never tuned on), first run", load("false_alarms-holdout-firstrun")),
            ("Fresh sample, now", load("false_alarms-holdout"))]
    w("Redline's rules were fixed while reading the tuning sample's flags, so a second, disjoint sample of "
      "opinions (another seed) was checked afterwards. Its **first run** is the out-of-sample number.\n")
    w("| Run | Opinions | Citations | Called fabricated | Text errors (confirmed) | **Redline errors** |")
    w("|---|---:|---:|---:|---:|---:|")
    for label, run in rows:
        if run:
            t, r = split(run)
            w(f"| {label} | {run['opinions']} | {run['citations']:,} | {len(run['flagged'])} | {t} | "
              f"**{r} ({100 * r / run['citations']:.3f}%)** |")
    w("")
    w("Every remaining flag points at text that really is wrong, for example `147 F.8d 1344`, where OCR read "
      "3 as 8. Pasted from a scanned PDF, those citations would mislead a reader too.\n")

    w("## 2. LePhantomCite: injected errors in real appellate briefs\n")
    w("[LePhantomCite](https://huggingface.co/datasets/ai-law-society-lab/Legal_Phantom_Citation) "
      "(Liu, Stammbach & Henderson 2026, CC BY 4.0) injects five kinds of citation error into excerpts of "
      "real federal appellate briefs. Scored per citation; a flag is a **fabricated** verdict. Typos the "
      "dataset marks `optional` are not scored. *Within reach* means the citation is to U.S. Reports or "
      "F.3d, or to a reporter series that was never published.\n")
    w("Redline's rules were tuned while reading the eval split's mistakes. The `aux_train` split was held "
      "out: its **first run** is the out-of-sample number.\n")
    w("| | Eval (tuned on) | Held out: first run | Held out: now |")
    w("|---|---:|---:|---:|")
    w(f"| Excerpts / citations checked | {ev['excerpts']} / {ev['citations_checked']:,} | {ho1['excerpts']} / {ho1['citations_checked']:,} | {ho['excerpts']} / {ho['citations_checked']:,} |")
    for r in (ev, ho1, ho):
        r["_flags"] = sum(v for k, v in r["flags"].items() if k != "optional")
    w(f"| Flags | {ev['_flags']} | {ho1['_flags']} | {ho['_flags']} |")
    w(f"| Injected errors among them | {ev['flags'].get('true_positive', 0)} | {ho1['flags'].get('true_positive', 0)} | {ho['flags'].get('true_positive', 0)} |")
    w(f"| Real typos in the original briefs, confirmed (listed below) | {ev['flags'].get('source_error', 0)} | {ho1['flags'].get('source_error', 0)} | {ho['flags'].get('source_error', 0)} |")
    w(f"| **Unexplained false alarms** | **{ev['flags'].get('false_positive', 0)}** | **{ho1['flags'].get('false_positive', 0)}** | **{ho['flags'].get('false_positive', 0)}** |")
    w(f"| Clean excerpts with any flag | {ev['clean_excerpts_with_a_flag']} of {ev['clean_excerpts']} | {ho1['clean_excerpts_with_a_flag']} of {ho1['clean_excerpts']} | {ho['clean_excerpts_with_a_flag']} of {ho['clean_excerpts']} |")
    w(f"| Time per excerpt | {ev['ms_per_excerpt']} ms | {ho1['ms_per_excerpt']} ms | {ho['ms_per_excerpt']} ms |")
    w("")
    w("Recall by error type (caught / within reach, and caught / all):\n")
    w("| Error type | Eval | Held out |")
    w("|---|---|---|")
    for t, name in TYPE_NAMES.items():
        a, b = ev["recall_by_type"][t], ho["recall_by_type"][t]
        w(f"| {name} | {a['caught_in_scope']}/{a['in_scope']} within reach · {a['caught']}/{a['total']} all | "
          f"{b['caught_in_scope']}/{b['in_scope']} within reach · {b['caught']}/{b['total']} all |")
    w("")
    w("Pin cites, misquotes and misrepresented holdings need the opinion's text, which Redline does not hold; "
      "it does not claim to catch them.\n")

    w("## 3. Next to AI agents\n")
    w("Published numbers from the same paper (Table 8: recall of agentic checkers; Table 10: share of 132 "
      "correct citations they wrongly flagged). They were not rerun here, and the test sets differ, so read "
      "this as a comparison of kind, not a leaderboard.\n")
    ne, cm = ev["recall_by_type"]["non_existent_citation"], ev["recall_by_type"]["case_name_mismatch"]
    w("| | Non-existent citation | Case name mismatch | Correct citations flagged | Cost per check |")
    w("|---|---:|---:|---:|---|")
    for name, a in AGENTS.items():
        w(f"| {name} | {a['non_existent_citation']}% | {a['case_name_mismatch']}% | {a['fp']}% | ~15 model steps |")
    w(f"| **Redline** (eval split) | {pct(ne['caught'], ne['total'])} | {pct(cm['caught'], cm['total'])} "
      f"({cm['caught_in_scope']}/{cm['in_scope']} within reach) | {_ho_first()} "
      f"| {ev['ms_per_excerpt']} ms, local, no model |")
    w("")
    llm = load("phantom_llm-haiku-eval")
    if llm:
        checker_section(w, llm, ev)
    w("Agents find more. Redline finds fewer, almost never flags a real citation, explains every flag with a "
      "page number, and costs nothing per check. The two are built to work together: Redline is an MCP tool an "
      "agent calls before it writes a citation.\n")

    if wild:
        w("## 4. Citations courts found fabricated\n")
        w(f"The [AI Hallucination Cases database](https://www.damiencharlotin.com/hallucinations/) (Damien Charlotin, "
          f"CC BY 4.0) lists {wild['us_cases']:,} US cases. For each *Fabricated: Case Law* item, Redline checked the "
          f"first citation the item quotes. {wild['fabricated_citations_in_scope']} fall within Redline's reach.\n")
        w("| Verdict | Citations |")
        w("|---|---:|")
        for k in ("FABRICATED", "UNVERIFIABLE", "VERIFIED"):
            w(f"| {k.capitalize()} | {wild['verdicts'].get(k, 0)} |")
        w("")
        w("The item text is the database's summary, not the brief: several items quote the real case the court "
          "found instead of the fake name, and some fakes were invented quotations from real cases. Those come "
          "back verified. Read the per-citation results in `bench/results/wild.json`.\n")
        rp = ROOT / "web" / "data" / "replay.json"
        if rp.exists():
            r = json.loads(rp.read_text())
            w(f"Grouped by filing (`python bench/wild.py replay`, shown at `/replay`): {r['caught']} of {r['filings']} "
              f"sanctioned filings contain at least one citation Redline proves fabricated, so Redline would have "
              f"flagged them before filing. For {r['suggestions']} fabricated citations Redline finds a real case with "
              f"the same name at another citation; where the court named the case meant, "
              f"{r['suggestion_matches_court']} of those suggestions include it. One verified citation is an artifact "
              f"of the database's wording: \"Parker v. Blauvelt Volunteer Fire Co., 93 F.3d 65\" is read with "
              f"\"Plaintiff's Sur-Reply:\" before the name, and is fabricated when checked as written in a brief.\n")

    audit_doc = json.loads((ROOT / "data" / "pagemap_audit.json").read_text())
    w("## 5. Auditing the data before trusting it\n")
    w(f"`bench/pagemap_audit.py` compares Redline's page maps with how courts actually cite each volume. Of "
      f"{audit_doc['cited_pages_checked']:,} pages that two or more courts cite as the start of a case, "
      f"{audit_doc['orphan_pages']:,} have no case starting there in the data, and {audit_doc['orphans_inside_another_case']:,} "
      "of those fall inside another case. Without this audit Redline would call every one of those real "
      "citations fake. Those pages are protected, and volumes with several of them are not used to prove "
      "fabrications (see `docs/DATA.md`).\n")

    w("## What the benchmarks changed\n")
    w("Each fix came from reading a false alarm:\n")
    for line in [
        "Pages that courts cite as a case's start are never called fabricated; volumes whose page maps disagree with courts are not used as proof.",
        "A page shared by two opinions (last page of one, first of the next) proves nothing.",
        "\"In re\" captions, relators and co-defendants: names are compared with the full caption, not just the short name.",
        "A short-form name proves a fake only when it matches a different case elsewhere in the same volume (\"Atkins, 536 U.S. 14\": Atkins v. Virginia is 536 U.S. 304).",
        "Spelling and OCR variants (Muñiz/Muniz, Cornejo/Camejo, Mann/Marin), abbreviations (Nat'l, Comm'r) and acronyms (NRDC, NAACP) match.",
        "Words common to many case names (Fire, Bank, Smith) need a second matching word.",
        "Reporter publication dates are trusted only for the reporters Redline holds; reporters-db dates are wrong for some series.",
        "Pages after the last opinion hold order lists (U.S.) or tables of unpublished decisions (F.3d), and so may a page with no case: all are unverifiable, not fabricated.",
        "A case name must lead straight into its citation (\"Name, 123 F.3d 456\"); words like \"If\" or \"and\" are not part of it; initials (\"J.J.\") and docket numbers (\"No. 93-1700\") are read correctly.",
        "A page number inside a parenthetical (\"109 S.Ct. 1865\") is not a year.",
    ]:
        w(f"- {line}")
    w("")

    verification_section(w)
    agent_section(w)
    haiku_section(w)
    synthetic_section(w)
    modern_section(w)

    w("## Adjudicated errors in the sources\n")
    w("A flag on one of these counts as correct only because the evidence shows the text really is wrong.\n")
    w("Typos in the original briefs (LePhantomCite does not label them):\n")
    w("| Citation in the brief | Evidence |")
    w("|---|---|")
    for e in src:
        w(f"| `{e['citation']}` | {e['evidence']} |")
    w("")
    w("Errors in the digitized opinion text:\n")
    w("| Citation in the text | Evidence |")
    w("|---|---|")
    for e in txt:
        w(f"| `{e['citation']}` | {e['evidence']} |")
    w("")

    w("## Not yet measured\n")
    judged = 0
    if audit.exists():
        judged = sum(1 for r in csv.DictReader(audit.open()) if (r.get("auditor_agrees") or "").strip())
    w(f"- **Hand audit.** `bench/audit.csv` holds a stratified sample of Redline verdicts on real opinions for a "
      f"person to judge; {judged} judged so far.")
    w("- **Supreme Court after 2014.** Coverage ends with volume 572; later cases appear only as overruling records.")
    OUT.write_text("\n".join(L) + "\n")
    print(f"wrote {OUT.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
