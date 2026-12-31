"""An independent second implementation, checked against the SQL Redline runs.

Redline's verdicts rest on two answers: which case owns a page of a volume (fabrication), and which cases cite a case that
was later overruled (caution). This script reads the store's tables whole into plain Python, computes both answers itself,
and compares them with the queries in redline/verify.py and redline/status.py.

    python bench/crosscheck.py     # -> bench/results/crosscheck.json
"""
import json
import random
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from redline.status import STANDS_ON  # noqa: E402
from redline.store import Store  # noqa: E402
from redline.verify import _AT_PAGE  # noqa: E402

OUT = ROOT / "bench" / "results" / "crosscheck.json"
RANDOM_PAGES = 40  # per volume, on top of every case's first and last page


def main():
    t0 = time.time()
    store = Store()
    db = sqlite3.connect(f"{store._file.resolve().as_uri()}?mode=ro", uri=True)
    keys = dict(db.execute("SELECT n, key FROM volumes"))
    case, volumes = {}, defaultdict(list)
    for n, volume, first, last, year, status, own in db.execute("SELECT n, volume, first_page, last_page, year, status, id FROM printed"):
        case[n] = {"id": own or f"{keys[volume]}:{first}", "first": first, "last": last, "year": year or 0, "status": status}
        if volume:
            volumes[keys[volume]].append(case[n])
    cites, overrules = defaultdict(set), defaultdict(set)
    for a, b in db.execute("SELECT citing, cited FROM cites"):
        cites[b].add(a)
    for a, b in db.execute("SELECT new, old FROM overrules"):
        overrules[b].add(a)
    links = sum(map(len, cites.values()))
    print(f"read {len(case):,} cases and {links:,} citations in {time.time() - t0:.1f}s")

    rnd = random.Random(2026)
    pages_checked, page_mismatch = 0, []
    for key, cs in sorted(volumes.items()):
        last = max(c["last"] for c in cs)
        probe = {c["first"] for c in cs} | {c["last"] for c in cs} | {rnd.randint(1, last + 25) for _ in range(RANDOM_PAGES)}
        for page in sorted(probe):
            mine = sorted(c["id"] for c in cs if c["first"] <= page <= c["last"])
            theirs = sorted(r["id"] for r in store.query(_AT_PAGE, {"key": key, "page": page}))
            pages_checked += 1
            if mine != theirs:
                page_mismatch.append({"volume": key, "page": page, "mine": mine, "sql": theirs})
    print(f"page ownership: {pages_checked:,} lookups, {len(page_mismatch)} disagreements")

    # Caution: for every overruled case, the cases citing it that were decided no later than the
    # overruling (by a case other than themselves), computed from the rows of the table.
    chains_checked, chain_mismatch = 0, []
    overruled = {o: by for o, by in overrules.items() if case[o]["status"]}
    for c in sorted({c for o in overruled for c in cites[o]}, key=lambda n: case[n]["id"]):
        mine = sorted({(case[o]["id"], case[b]["id"]) for o, bys in overruled.items() if c in cites[o]
                       for b in bys if case[b]["year"] >= case[c]["year"] and b != c})
        theirs = sorted({(r["id"], r["by_id"]) for r in store.query(STANDS_ON, {"id": case[c]["id"]})})
        chains_checked += 1
        if mine != theirs:
            chain_mismatch.append({"case": case[c]["id"], "mine": mine, "sql": theirs})
    print(f"stands-on chains: {chains_checked:,} citing cases, {len(chain_mismatch)} disagreements")

    out = {"store": store.path.name, "cases": len(case), "citations": links,
           "page_lookups": pages_checked, "page_disagreements": page_mismatch[:50],
           "chain_cases": chains_checked, "chain_disagreements": chain_mismatch[:50],
           "agree": not page_mismatch and not chain_mismatch, "seconds": round(time.time() - t0, 1)}
    OUT.write_text(json.dumps(out, indent=2))
    print("AGREE" if out["agree"] else "DISAGREE", f"({out['seconds']}s) -> {OUT.relative_to(ROOT)}")
    return 0 if out["agree"] else 1


if __name__ == "__main__":
    sys.exit(main())
