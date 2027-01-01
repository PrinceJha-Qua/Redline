"""Track 7: invented names with nothing to compare, a sum of money or single letters. (docs/BENCHMARK_PROTOCOL.md)

    python bench/million/thin.py NAME          # ask; run it once per version of Redline. THIN_SEED=N draws other names and places
    python bench/million/thin.py report NAME [NAME ...]   # -> bench/results/million-thin.json
"""
import collections
import json
import os
import random
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
import synthetic as syn  # noqa: E402
from real import registry  # noqa: E402

SEED, EACH, REAL = int(os.getenv("THIN_SEED", "20270108")), 150, 200
LETTERS = "ABCDEFGHJKLMNPRSTW"
FORMS = {
    "a sum of money": lambda g: f"United States v. ${g.randint(5, 98)},{g.randint(100, 999)}.00",
    "letter v. letter": lambda g: "{}. v. {}.".format(*g.sample(LETTERS, 2)),
    "In re letter": lambda g: f"In re {g.choice(LETTERS)}.",
    "In re two letters": lambda g: "In re {}.{}.".format(*g.sample(LETTERS, 2)),
}
THIN = re.compile(r"\$|(^|\s)([A-Z]\. ?){1,3}($|\s|,|')")  # a real name of this kind, or one with initials
REALLY = re.compile(r"^United States v\. \$[\d,.]+$|^In re ([A-Z]\. ?){1,3}$|^[A-Z]\. v\. [A-Z]\.$")


def job(store, slug):
    from redline.verify import check
    vols, rep, g = syn.load(slug), {r["slug"]: r["eyecite"] for r in registry()}[slug], random.Random(f"{SEED} {slug}")
    every = [(v, c) for v, cs in sorted(vols.items()) for c in cs if c[3]]
    rows = []
    for form, name in FORMS.items():
        n = 0
        while n < EACH:
            v, c = g.choice(every)
            here = [x for x in vols[v] if x[0] <= c[0] <= x[1]]
            if any(THIN.search(x[2]) or not syn.words(x[2]) for x in here):
                continue
            rows.append([form, syn.cite(name(g), v, rep, c[0], c[4], c[3])])
            n += 1
    thin = [(v, c) for v, c in every if REALLY.search(c[2])]
    rows += [["real", syn.cite(c[2], v, rep, c[0], c[4], c[3])] for v, c in g.sample(thin, min(REAL, len(thin)))]
    for r in rows:
        cites = check(store, r[1])["citations"]
        r += [cites[0]["verdict"], cites[0]["reason"][:200]] if cites else ["NOT_FOUND", ""]
    return {"n": len(rows), "seed": SEED, "rows": rows}


def report(names):
    out = {"versions": {}}
    for name in names:
        by = collections.defaultdict(collections.Counter)
        for _, r in pool.results(f"thin-{name}"):
            seed = r.get("seed", 20270108)
            for form, _, verdict, _ in r["rows"]:
                by[form][verdict] += 1
        out["versions"][name] = {"seed": seed, "answers": {k: dict(v) for k, v in by.items()}}
    (pool.ROOT / "bench" / "results" / "million-thin.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    if sys.argv[1] == "report":
        report(sys.argv[2:])
    else:
        pool.run(f"thin-{sys.argv[1]}", sorted(r["slug"] for r in registry() if r.get("proves")), job, workers=1)
