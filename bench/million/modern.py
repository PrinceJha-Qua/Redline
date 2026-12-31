"""Track 1b: opinions since 2020 that no part of Redline was built from. (docs/BENCHMARK_PROTOCOL.md)

    python bench/million/modern.py held_out.jsonl.gz [--minutes 600] [--name modern]

The file has one opinion a line, {"cluster", "text"}: one in twenty of CourtListener's, picked by number and kept out of
everything Redline holds. Judge and report as for Track 1: judge.py --name modern, report.py --name modern.
"""
import argparse
import gzip
import itertools
import json
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
from real import opinion  # noqa: E402

PART = 500


def job(store, name):
    from redline.verify import check
    k, out, n = int(name.split("~")[1]), [], 0
    with gzip.open(FILE, "rt", encoding="utf-8") as f:
        for line in itertools.islice(f, k * PART, (k + 1) * PART):
            o = json.loads(line)
            if o["text"].strip() and (found := opinion(check, store, o["text"][:2_000_000])):
                n += len(found["rows"])
                title = " ".join(o["text"][:400].split())[:80]
                year = re.search(r"\b(20[12]\d)\b", o["text"][:3000])
                out.append({"id": o["cluster"], "name": title, "date": year[1] if year else "", **found})
    return {"n": n, "job": name, "opinions": out}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("file", type=Path)
    ap.add_argument("--minutes", type=float, default=600)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--name", default="modern")
    a = ap.parse_args()
    FILE = a.file
    with gzip.open(FILE, "rt", encoding="utf-8") as f:
        parts = sum(1 for _ in f) // PART + 1
    sys.exit(0 if pool.run(a.name, [f"modern~{k}" for k in range(parts)], job, workers=a.workers, minutes=a.minutes) else 1)
