"""The published numbers of Tracks 3 and 4, from the finished parts.

    python bench/million/report_more.py quotes NAME ENGINE     # -> bench/results/million-quotes.json (+ .jsonl.gz with every flag and miss)
    python bench/million/report_more.py overruled NAME ENGINE  # -> bench/results/million-overruled.json
"""
import collections
import gzip
import json
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
from report import RESULTS, rate  # noqa: E402

FAULTS = "ALTERED", "WRONG_CASE", "NOT_FOUND"


def quotes(name):
    runs = [r for _, r in pool.results(name)]
    total = {k: sum((collections.Counter(r[k]) for r in runs), collections.Counter()) for k in ("counts", "changed", "pages", "moved", "notes")}
    counts = total["counts"]
    compared = counts["MATCHES"] + sum(counts[f] for f in FAULTS)
    kinds = sorted({k.rsplit(": ", 1)[0] for k in total["changed"]})
    changed = {k: rate(total["changed"][f"{k}: caught"], total["changed"][f"{k}: caught"] + total["changed"][f"{k}: missed"]) for k in kinds}
    caught, tried = sum(c["k"] for c in changed.values()), sum(c["n"] for c in changed.values())
    moved = total["moved"]
    out = {"engine": ENGINE, "volumes": len(runs), "opinions": sum(r["opinions"] for r in runs),
           "quotations": sum(counts.values()), "answers": dict(counts.most_common()), "compared": compared, "matched": rate(counts["MATCHES"], compared),
           "changed": changed, "changed_all": rate(caught, tried), "pages": dict(total["pages"].most_common()),
           "page_moved": dict(moved.most_common()),
           "page_moved_caught": rate(moved["NOT_ON_PAGE"] + moved["OFF_PAGE"] + moved["WRONG_PAGE"], sum(moved.values()))}
    with gzip.open(RESULTS / f"million-{name}-flags.jsonl.gz", "wt") as f:
        for r in runs:
            for kind in ("flagged", "missed", "wrong_pages"):
                for x in r[kind]:
                    f.write(json.dumps({"volume": r["volume"], "list": kind, **x}, ensure_ascii=False) + "\n")
    return out


def overruled(name):
    rows = [x for _, r in pool.results(name) for x in r["rows"]]
    # "cert. denied, 453 U.S. 922, overruled by": 453 U.S. 922 is a page of orders, and it is the case before it that was overruled
    orders = [r for r in rows if r["reporter"] == "U.S." and r["verdict"] == "UNVERIFIABLE"]
    rows = [r for r in rows if r not in orders]
    out = {"engine": ENGINE, "pages_of_orders_left_out": len(orders), "mentions_found": len(json.loads((pool.SCRATCH / ("overruled-found.json" if name == "overruled-first-run" else f"{name}-found.json")).read_text())), "cases": len(rows)}
    for label, some in (("U.S. Reports", [r for r in rows if r["reporter"] == "U.S."]), ("everything else", [r for r in rows if r["reporter"] != "U.S."])):
        full = [r for r in some if any(re.match(r"(overruled|abrogated),? (by|in)", s[0]) for s in r["said"])]
        part = [r for r in some if r not in full]
        out[label] = {k: {"cases": len(g), "says_overruled": rate(sum((r["status"] or "").startswith("overruled") for r in g), len(g)),
                          "answers": dict(collections.Counter(r["status"] or r["verdict"] for r in g).most_common())}
                      for k, g in (("outright", full), ("in part or on other grounds", part))}
    more = [x for _, r in pool.results(f"{name}-directory") for x in r["rows"] if x["cite"] not in {o["cite"] for o in orders}]
    if more:  # the same questions with the optional citation directory installed
        full = lambda us: [r for r in more if (r["reporter"] == "U.S.") == us and any(re.match(r"(overruled|abrogated),? (by|in)", s[0]) for s in r["said"])]
        out["with_directory"] = {k: rate(sum((r["status"] or "").startswith("overruled") for r in full(us)), len(full(us))) for k, us in (("U.S. Reports", True), ("everything else", False))}
    out["rows"] = rows
    return out


if __name__ == "__main__":
    what, name, ENGINE = sys.argv[1], sys.argv[2], sys.argv[3]
    r = {"quotes": quotes, "overruled": overruled}[what](name)
    path = RESULTS / f"million-{what}.json"
    path.write_text(json.dumps(r, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in r.items() if k != "rows"}, indent=1))
