"""Track 3: quotations and page numbers, on what courts themselves quote. (docs/BENCHMARK_PROTOCOL.md)

    python -m redline.cli opinions add US:266 ... US:572   # the words of the Supreme Court cases (once)
    python bench/million/quoted.py [--minutes 600]

Every quotation an opinion credits to a case is compared with that case. Then one word is changed, dropped or added in
each quotation that matched, and the page it is cited to is moved, and Redline has to notice.
"""
import argparse
import json
import random
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
import quotes  # noqa: E402

SEED, DRAW = 20261229, {"F3d": 120, "FSupp2d": 60, "FSupp3d": 60}
SEEN = pool.ROOT / "bench" / "results"


def draw():
    """Volumes no earlier quotation test used."""
    used = {v for f in SEEN.glob("quotes-*.json") for v in json.loads(f.read_text())["volumes"]}
    slugs = {"F3d": "f3d", "FSupp2d": "f-supp-2d", "FSupp3d": "f-supp-3d"}
    rng, out = random.Random(SEED), []
    for prefix, n in DRAW.items():
        have = sorted(int(m[1]) for p in (pool.ROOT / "data" / "raw" / "cap" / slugs[prefix]).glob("*.json.gz")
                      if (m := re.fullmatch(r"(\d+)\.json\.gz", p.name)))
        out += rng.sample([f"{prefix}:{v}" for v in have if f"{prefix}:{v}" not in used], n)
    rng.shuffle(out)
    return out


def job(store, name):
    from redline import service
    service._store = store
    r = quotes.one_volume(name.replace("~", ":"))
    return {**r, "n": sum(r["counts"].values()) + sum(r["changed"].values()) + sum(r["moved"].values())}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=600)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--name", default="quotes-first-run")
    ap.add_argument("--first", type=int, default=40, help="how many volumes of the draw, from its start")
    ap.add_argument("--skip", type=int, default=0, help="leave out this many from the start: the volumes of an earlier run")
    a = ap.parse_args()
    ok = pool.run(a.name, [v.replace(":", "~") for v in draw()][a.skip:a.skip + a.first], job, workers=a.workers, minutes=a.minutes)
    sys.exit(0 if ok else 1)
