"""Does the lookup file (redline/lookup.py) answer exactly as the graph it was made from?

    python bench/sqlite_store.py sample  CITES                # real citations and altered ones, from /tmp/coverage_cites.json.gz
    python bench/sqlite_store.py answer  STORE CITES OUT      # STORE is the graph's folder or the .sqlite file; one process each
    python bench/sqlite_store.py compare OUT_A OUT_B          # -> bench/results/lookup_vs_graph.json

For each citation it compares the proof record's whole entry: verdict, reason, status, page map and the rows of every query.
Repairs ("did you mean") are compared apart, because the file looks for a name in all volumes and the graph in the 300 likeliest.
"""
import gzip
import json
import os
import random
import resource
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["REDLINE_DIRECTORY"] = "none"  # the main lookup alone
from redline import agent, record  # noqa: E402
from redline.store import open_store  # noqa: E402

SEED = 7
NAMES = 20  # repairs looked up in each run: the graph needs seconds for one


def sample(out, real=2_000, altered=8_000):
    rng = random.Random(SEED)
    rows = json.loads(gzip.open("/tmp/coverage_cites.json.gz", "rt").read())[2]
    cites = [x for _, _, cs in rows for x, _ in cs if x["reporter"] != "WL" and "LEXIS" not in x["reporter"]]
    rng.shuffle(cites)
    picked = cites[:real]
    for i, x in enumerate(c for c in cites[real:] if c["page"] and c["volume"]):
        if i == altered:
            break
        y = dict(x)
        if i % 3 == 0:  # another page
            y["page"] = max(1, y["page"] + rng.randint(-60, 900))
            y["page_text"] = str(y["page"])
        elif i % 3 == 1:  # another volume
            y["volume"] += rng.randint(1, 300)
        else:  # another case's name
            y.update(name=rng.choice(cites)["name"], parties="", short_name="")
        picked.append(y)
    gzip.open(out, "wt").write(json.dumps(picked))
    print(f"{len(picked):,} citations")


def answer(path, cites, out):
    t0 = time.time()
    s = open_store(path)
    rows = json.loads(gzip.open(cites, "rt").read())
    record._warm(s)
    record._entry(s, rows[0], None)
    opened, t0 = time.time() - t0, time.time()
    look, left = record.did_you_mean, iter(range(NAMES))
    record.did_you_mean = lambda *a: look(*a) if next(left, None) is not None else []
    by_name = " ".join(agent._VOLUME_BY_NAME.split())
    with gzip.open(out, "wt", compresslevel=1) as f:
        for c in rows:
            e = record._entry(s, {k: c.get(k) for k in record._CITED}, None)
            names = e.pop("same_name")
            e["steps"] = [x for x in e["steps"] if x["cypher"] != by_name]
            f.write(json.dumps([e, names], sort_keys=True) + "\n")
    spent = time.time() - t0
    print(json.dumps({"store": Path(path).name, "citations": len(rows), "first_answer_s": round(opened, 2), "ms_each": round(1000 * spent / len(rows), 2),
                      "peak_memory_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}))


def compare(a, b):
    n = differ = names = more = fewer = 0
    shown = []
    with gzip.open(a, "rt") as fa, gzip.open(b, "rt") as fb:
        for x, y in zip(fa, fb, strict=True):
            n += 1
            if x == y:
                continue
            (x, nx), (y, ny) = json.loads(x), json.loads(y)
            if x != y:
                differ += 1
                if len(shown) < 5:
                    shown.append({k: [x.get(k), y.get(k)] for k in {*x, *y} if x.get(k) != y.get(k)})
            if nx != ny:
                names, more, fewer = names + 1, more + (len(ny) > len(nx)), fewer + (len(ny) < len(nx))
    out = {"answers_compared": n, "answers_that_differ": differ, "repairs_that_differ": names, "more_repairs_in_the_file": more, "fewer_repairs_in_the_file": fewer}
    print(json.dumps(out), json.dumps(shown)[:3000])
    (ROOT / "bench" / "results" / "lookup_vs_graph.json").write_text(json.dumps(out, indent=1) + "\n")


if __name__ == "__main__":
    {"sample": sample, "answer": answer, "compare": compare}[sys.argv[1]](*sys.argv[2:])
