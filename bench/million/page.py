"""Everything the benchmark page shows, in one file: web/data/benchmark.json. No number is typed by hand.

    python bench/million/page.py examples    # planted fakes drawn at random, with Redline's whole answer (needs the store)
    python bench/million/page.py             # results -> web/data/benchmark.json
"""
import json
import os
import random
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
from report import RESULTS  # noqa: E402

RUN, EACH = os.getenv("BENCH_RUN", "eighth-run"), 14
NAMES = {"wrong_page": "Real case, page of another case", "wrong_volume": "Real case, wrong volume", "digit_typo": "One digit of the page changed",
         "swapped_name": "Real citation, another real case's name", "invented_name": "Real citation, made-up name",
         "invented_case": "Made-up name on a random page", "phantom_series": "A reporter series never printed"}
REPORTERS = {"us": "U.S. Reports", "f3d": "F.3d", "f-supp-2d": "F. Supp. 2d", "f-supp-3d": "F. Supp. 3d", "ad": "A.D.", "ad2d": "A.D.2d", "ad3d": "A.D.3d",
             "sw2d": "S.W.2d", "sw3d": "S.W.3d", "so3d": "So. 3d", "ga-app": "Ga. App."}


def draw(store, name):
    """Fakes of one kind, drawn at random whatever Redline said of them, and asked again to get the whole answer."""
    from redline.verify import check
    rng, texts = random.Random(f"examples {name}"), []
    for job, r in pool.results(RUN):
        if job.count("~") == 2 and job.split("~")[1] == name and job.endswith(("~0", "~7")):
            texts += [x[0] for x in rng.sample(r["rows"], 6)]
    out = []
    for t in rng.sample(texts, EACH):
        c = check(store, t)["citations"][0]
        out.append([t, "C" if c.get("correction") else c["verdict"][0], c["reason"]])
    return {"n": len(out), "rows": out}


def slips():
    """Wrong citations that courts printed (or a scanner made), each with the place the case is really at."""
    rows = [json.loads(x) for x in open(pool.SCRATCH / f"{RUN}-judged.jsonl")]
    rows = [r for r in rows if r["verdict"] == "text" and r["rule"] in ("one slip: volume", "one slip: page") and len(r["name"]) < 60 and len(r["opinion"]) < 60]
    return [[r["opinion"], r["date"][:4], r["name"], r["citation"], r["evidence"]] for r in random.Random(1).sample(rows, 24)]


def read(name):
    p = RESULTS / f"million-{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def run(name):
    r = read(name)
    if not r:
        return None
    a, b = r["track1"], r["track2"]
    short = lambda x: [x["n"], x["proved"]["k"], x["sent_for_checking"]["k"], x["passed_as_real"]["k"], *([x["corrected"]["k"], x["wrongly_corrected"]["k"]] if "corrected" in x else [])]
    return {"engine": r["engine"], "seed": r["seed"], "volumes": a["volumes"], "opinions": a["opinions"], "citations": a["citations"],
            "different": a["different_citations"], "verified": a["verified"]["k"], "checking": a["sent_for_checking"]["k"], "accused": a["called_fabricated"]["k"],
            "proving": a["to_proving_reporters"], "judged": a["accusations"], "errors": a["redline_errors"], "errors_harsh": a["redline_errors_with_misspelled_names"],
            "why_real": a["why_sent_for_checking"],
            **({"corrections": {"right": c["right"], "wrong": c.get("wrong", 0) + c.get("read", 0)}} if (c := a.get("corrections_of_real_citations")) else {}),
            "fakes": short(b["all"]), "ci": {k: b["all"][k]["ci95"] for k in ("proved", "sent_for_checking", "passed_as_real")},
            "kinds": [[NAMES[k], *short(v)] for k, v in b["by_kind"].items()], "reporters": [[REPORTERS[k], *short(v)] for k, v in b["by_reporter"].items()],
            "controls": {k: [*short(v), v["year_warnings"]] for k, v in b["controls"].items()}, "why": b["why_sent_for_checking"]}


def filings():
    r, before = read("filings-2") or read("filings"), read("filings")
    if not r:
        return None
    f, right = r["flags"], r["right"]
    n = {k: (f.get(k, {}).get("right", 0), sum(f.get(k, {}).values())) for k in ("citation", "page", "quotation")}
    then = "" if r is before or not before or r["engine"] == before["engine"] else (
        f" These are filings no fix had seen. On an earlier draw of {before['filings']}, before the fixes, {before['right']['k']} of {before['right']['n']} flags were right.")
    return {"headline": f"On real filings, {right['k']} of {right['n']} flags were right.",
            "text": f"We drew {r['filings']} briefs and motions at random from {r['cases']} federal cases, ran Redline on them, and read every flag against the filing and the opinion. "
                    f"They hold {r['citations']:,} citations. When we could not be sure, we counted the flag as Redline's mistake.{then}",
            "rows": [[f"{n['citation'][0]} of {n['citation'][1]}", "flags on a citation were right. The volume, page or series is wrong, and the case is somewhere else."],
                     [f"{n['page'][0]} of {n['page'][1]}", "flags on a page number were right. The quoted words are on another page of the opinion."],
                     [f"{n['quotation'][0]} of {n['quotation'][1]}", "flags on a quotation were right: a word dropped, added or changed. About half of the others come from misread letters in our scanned opinions."],
                     [f"{r['filings'] - r['filings_with_a_wrong_flag']} of {r['filings']}", "filings came back with no wrong flag at all."]]}


STYLES = "bluebook", "california", "new_york"


def styles():
    r, before = read("styles-2"), read("styles")
    if not r:
        r, before = before, None
    if not r:
        return None
    rows = []
    for key, name, example in (("bluebook", "Bluebook", "Kale v. Obuchowski, 985 F.2d 360 (7th Cir. 1993)"), ("california", "California", "Kale v. Obuchowski (7th Cir. 1993) 985 F.2d 360"),
                               ("new_york", "New York", "Kale v Obuchowski, 985 F2d 360 [7th Cir 1993]")):
        f = r["styles"][key]["fakes"]
        rows.append([name, f["n"], f["proved"]["k"], f["sent_for_checking"]["k"], f["passed_as_real"]["k"] + f["not_noticed"]["k"], f["repaired"]["k"], 0, example, f["not_noticed"]["k"]])
    caught = lambda d, k: (d["styles"][k]["fakes"]["proved"]["k"] + d["styles"][k]["fakes"]["repaired"]["k"]) / d["styles"][k]["fakes"]["n"]
    was = {k: [caught(before, k), before["styles"][k]["fakes"]["not_noticed"]["rate"]] for k in STYLES} if before else None
    return {"engine": r["engine"], "rows": rows, "before": was, "real": {k: [v["by_kind"]["real"]["n"], v["by_kind"]["real"]["proved"]["k"]] for k, v in r["styles"].items()}}


def modern():
    """Track 1b has real citations only."""
    r = read("modern")
    if not r:
        return None
    a = r["track1"]
    return {"engine": r["engine"], "opinions": a["opinions"], "citations": a["citations"], "verified": a["verified"]["k"], "checking": a["sent_for_checking"]["k"],
            "accused": a["called_fabricated"]["k"], "judged": a["accusations"], "errors": a["redline_errors"]}


def main():
    over = read("overruled")
    if over:
        over.pop("rows")
        old = read("overruled-before")["everything else"]["outright"]
        k = over["everything else"]["outright"]
        extra = over.get("with_directory", {}).get("everything else")
        over["note"] = (f"With the optional citation directory installed, which covers more state cases, it knows {extra['k']} of {extra['n']} from the other courts. " if extra else "") + (f"Before December 31 it knew {old['says_overruled']['k']} of {old['cases']} from the other courts, on an older sample. Of the {k['cases'] - k['says_overruled']['k']} not reported now, "
                        f"{k['answers'].get('UNVERIFIABLE', 0)} came back as cases Redline cannot verify. No warning does not mean the case is still good law.")
    quotes = read("quotes")
    if quotes:
        m = quotes["page_moved"]
        quotes["note"] = (f"The quotations that did not match were not read one by one here. Some are real misquotes, some are changes the court marked, and some are scanning faults. "
                          f"Of the moved page numbers, {m['ON_PAGE'] / sum(m.values()):.1%} were wrongly accepted, and the rest of the misses were left unchecked, with the reason given.")
    out = {"runs": [r for r in map(run, ("first-run", "second-run", "third-run", "fourth-run", "fifth-run", "sixth-run", "seventh-run", "eighth-run")) if r], "quotes": quotes, "overruled": over, "filings": filings(), "modern": modern(), "styles": styles(), "slips": slips(),
           "examples": [[NAMES[k], r["rows"]] for k, r in pool.results("examples")]}
    path = pool.ROOT / "web" / "data" / "benchmark.json"
    path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(path, path.stat().st_size)


if __name__ == "__main__":
    if sys.argv[1:] == ["examples"]:
        pool.run("examples", list(NAMES), draw, workers=4)
    else:
        main()
