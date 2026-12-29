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

RUN, EACH = os.getenv("BENCH_RUN", "second-run"), 14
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
        out.append([t, c["verdict"][0], c["reason"]])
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
    short = lambda x: [x["n"], x["proved"]["k"], x["sent_for_checking"]["k"], x["passed_as_real"]["k"]]
    return {"engine": r["engine"], "seed": r["seed"], "volumes": a["volumes"], "opinions": a["opinions"], "citations": a["citations"],
            "different": a["different_citations"], "verified": a["verified"]["k"], "checking": a["sent_for_checking"]["k"], "accused": a["called_fabricated"]["k"],
            "proving": a["to_proving_reporters"], "judged": a["accusations"], "errors": a["redline_errors"], "errors_harsh": a["redline_errors_with_misspelled_names"],
            "why_real": a["why_sent_for_checking"],
            "fakes": short(b["all"]), "ci": {k: b["all"][k]["ci95"] for k in ("proved", "sent_for_checking", "passed_as_real")},
            "kinds": [[NAMES[k], *short(v)] for k, v in b["by_kind"].items()], "reporters": [[REPORTERS[k], *short(v)] for k, v in b["by_reporter"].items()],
            "controls": {k: [*short(v), v["year_warnings"]] for k, v in b["controls"].items()}, "why": b["why_sent_for_checking"]}


def main():
    over = read("overruled")
    if over:
        over.pop("rows")
    out = {"first": run("first-run"), "second": run("second-run"), "quotes": read("quotes"), "overruled": over, "filings": read("filings"), "slips": slips(),
           "examples": [[NAMES[k], r["rows"]] for k, r in pool.results("examples")]}
    path = pool.ROOT / "web" / "data" / "benchmark.json"
    path.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(path, path.stat().st_size)


if __name__ == "__main__":
    if sys.argv[1:] == ["examples"]:
        pool.run("examples", list(NAMES), draw, workers=4)
    else:
        main()
