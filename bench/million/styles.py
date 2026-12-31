"""Track 6: the same fakes written the way California and New York write citations. (docs/BENCHMARK_PROTOCOL.md)

    python bench/million/styles.py --seed 20270103 --name styles    # -> bench/results/million-styles.json

    Bluebook     Kale v. Obuchowski, 985 F.2d 360 (7th Cir. 1993)
    California   Kale v. Obuchowski (7th Cir. 1993) 985 F.2d 360
    New York     Kale v Obuchowski, 985 F2d 360 [7th Cir 1993]

Every fake is asked three times, once in each style, so a difference is the style's and not the fake's.
"""
import argparse
import collections
import json
import random
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import planted  # noqa: E402
import pool  # noqa: E402
import synthetic as syn  # noqa: E402
from real import registry  # noqa: E402
from report import RESULTS, rate  # noqa: E402

EACH = 240  # fakes of a kind in a reporter


def california(text):
    m = re.fullmatch(r"(.+), (\d+ .+? \d+) (\([^()]*\))", text)
    return f"{m[1]} {m[3]} {m[2]}" if m else None


def new_york(text):
    m = re.fullmatch(r"(.+), (\d+ .+? \d+) \(([^()]*)\)", text)
    return f"{m[1].replace(' v. ', ' v ')}, {m[2].replace('.', '').replace('F Supp', 'F Supp')} [{m[3].replace('.', '')}]" if m else None


STYLES = {"bluebook": lambda t: t, "california": california, "new_york": new_york}


def job(store, name):
    from redline.verify import check
    slug, kind = name.split("~")
    vols = syn.load(slug)
    allc = [(v, c) for v, cs in sorted(vols.items()) for c in cs if c[3] and syn.words(c[2])]
    rep, rng = {r["slug"]: r["eyecite"] for r in registry()}[slug], random.Random(f"{planted._seed} styles {name}")
    rows, tries = [], 0
    while len(rows) < EACH and tries < EACH * 40:
        tries += 1
        got = planted.one(kind, slug, rep, vols, allc, rng)
        if not got or not all(w(got[0]) for w in STYLES.values()):
            continue
        answers = []
        for write in STYLES.values():
            t = write(got[0])
            cites = check(store, t)["citations"]
            r = cites[0] if cites else {"verdict": "NOT_FOUND"}
            fix = r.get("correction")
            answers.append([t, "R" if fix and got[1] and planted.squash(fix["cite"]) == planted.squash(got[1]) else r["verdict"][0], (r.get("reason") or "")[:200]])
        rows.append(answers)
    return {"n": len(rows) * len(STYLES), "rows": rows}


def report(name, engine, seed):
    count = {s: collections.defaultdict(collections.Counter) for s in STYLES}
    missed = []
    for j, r in pool.results(name):
        kind = j.split("~")[1]
        for answers in r["rows"]:
            for style, (text, v, why) in zip(STYLES, answers):
                count[style][kind][v] += 1
                if kind in planted.FAKES and v in "VN":
                    missed.append([style, kind, text, v, why])
    out = {"run": name, "engine": engine, "seed": seed, "styles": {}}
    for style, kinds in count.items():
        def row(c):
            n = sum(c.values())
            return {"n": n, "proved": rate(c["F"], n), "repaired": rate(c["R"], n), "sent_for_checking": rate(c["U"], n), "passed_as_real": rate(c["V"], n), "not_noticed": rate(c["N"], n)}
        out["styles"][style] = {"fakes": row(sum((kinds[k] for k in planted.FAKES), collections.Counter())), "by_kind": {k: row(c) for k, c in kinds.items()}}
    out["missed"] = missed
    (RESULTS / f"million-{name}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    for style, s in out["styles"].items():
        for k, r in [("fakes", s["fakes"]), *s["by_kind"].items()]:
            print(style, k, r["n"], {x: round(100 * r[x]["rate"], 2) for x in r if x != "n"})


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=20270103)
    ap.add_argument("--name", default="styles")
    ap.add_argument("--engine", default="")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    planted._seed = a.seed
    slugs = sorted(r["slug"] for r in registry() if r.get("proves"))
    if pool.run(a.name, [f"{s}~{k}" for s in slugs for k in planted.FAKES + planted.CONTROL], job, workers=a.workers):
        report(a.name, a.engine, a.seed)
