"""Redline on citations that US courts found fabricated, from the AI Hallucination Cases database
(Damien Charlotin, CC BY 4.0).

Each case lists its hallucinations as items such as "Fabricated: Case Law | Counsel cited Hinkle v.
CBE Grp., 827 F.3d 129 (5th Cir. 2016); ...". For every "Fabricated: Case Law" item in a US case, the
first citation the item quotes is the one the court could not find. Redline checks it with the item's
own wording around it, so the cited case name is read the same way it would be in a brief.

    python bench/wild.py          # downloads the CSV once -> bench/results/wild.json
    python bench/wild.py replay   # -> bench/results/replay_all.json (all reporters covered by store)
"""
import argparse
import collections
import csv
import json
import os
import sys
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from redline.store import Store  # noqa: E402
from redline.verify import check, coverage  # noqa: E402

CSV = ROOT / "data" / "raw" / "charlotin" / "hallucinations.csv"
URL = "https://www.damiencharlotin.com/hallucinations/hallucinations/download.csv"
OUT = ROOT / "bench" / "results" / "wild.json"
HELD = {"U.S.", "F.3d"}


def load():
    if not CSV.exists():
        CSV.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(URL, headers={"User-Agent": "redline-bench/0.1"})
        CSV.write_bytes(urllib.request.urlopen(req, timeout=120).read())
    return list(csv.DictReader(CSV.open(encoding="utf-8", errors="replace")))


def main():
    store = Store()
    rows = [r for r in load() if "USA" in (r.get("State(s)") or "")]
    results, verdicts = [], collections.Counter()
    for r in rows:
        for item in (r.get("Hallucination Items") or "").split("||"):
            label, _, text = item.partition("|")
            if label.strip() != "Fabricated: Case Law":
                continue
            found = check(store, text)["citations"]
            if not found:
                continue
            c = found[0]
            in_scope = c["reporter"] in HELD or c.get("problem") in ("no_such_series", "series_not_in_print")
            if not in_scope:
                continue
            verdicts[c["verdict"]] += 1
            results.append({"case": r["Case Name"], "date": r["Date"], "court": r["Court"], "citation": c["text"],
                            "verdict": c["verdict"], "problem": c.get("problem"), "reason": c["reason"],
                            "item": " ".join(text.split())[:400]})
    total = sum(verdicts.values())
    out = {"source": "AI Hallucination Cases database, Damien Charlotin (CC BY 4.0)", "us_cases": len(rows),
           "fabricated_citations_in_scope": total, "verdicts": dict(verdicts),
           "proved_fabricated": verdicts["FABRICATED"], "results": results}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"{len(rows)} US cases; {total} court-identified fabricated citations in U.S., F.3d or impossible series")
    print(f"Redline: {dict(verdicts)}")
    return out


REPLAY_ALL = ROOT / "bench" / "results" / "replay_all.json"


def replay(out_path=None):
    """The sanctions cases across every reporter the store covers, one filing at a time, keeping
    the court's own wording around each citation. Writes bench/results/replay_all.json (or --out)
    and never overwrites web/data/replay.json."""
    from redline.agent import did_you_mean

    all_rows = load()
    us_rows = [r for r in all_rows if "USA" in (r.get("State(s)") or "")]
    store = Store()
    cov = set(coverage(store))
    filings = {}
    by_rep = {}
    by_problem = collections.Counter()

    for r in us_rows:
        for item in (r.get("Hallucination Items") or "").split("||"):
            label, _, text = item.partition("|")
            if label.strip() != "Fabricated: Case Law":
                continue
            wording = " ".join(text.split())
            found = check(store, wording)["citations"]
            if not found:
                continue
            c = found[0]
            in_scope = c["reporter"] in cov or c.get("problem") in ("no_such_series", "series_not_in_print")
            if not in_scope:
                continue

            rep_key = c["reporter"] or "(unknown)"
            rep_bucket = by_rep.setdefault(rep_key, {"citations": 0, "FABRICATED": 0, "UNVERIFIABLE": 0, "VERIFIED": 0})
            rep_bucket["citations"] += 1
            rep_bucket[c["verdict"]] += 1
            if c["verdict"] == "FABRICATED" and c.get("problem"):
                by_problem[c["problem"]] += 1

            fix = did_you_mean(store, c["name"]) if c["verdict"] == "FABRICATED" and c.get("name") else []
            f = filings.setdefault((r["Case Name"], r["Court"], r["Date"]), {
                "case": r["Case Name"], "court": r["Court"], "date": r["Date"], "citations": []})
            f["citations"].append({
                "citation": c["text"], "reporter": c["reporter"], "name": c.get("name"),
                "verdict": c["verdict"], "problem": c.get("problem"),
                "reason_code": c.get("reason_code"), "reason": c["reason"],
                "court_said": wording[:400],
                "suggestion": [{"name": s["name"], "cite": s["cite"], "court": s["court"],
                                "year": s["year"]} for s in fix[:3]],
            })

    rows = sorted(filings.values(), key=lambda f: f["date"], reverse=True)
    for f in rows:
        f["caught"] = any(c["verdict"] == "FABRICATED" for c in f["citations"])
    named = [c for f in rows for c in f["citations"] if c["suggestion"]]
    agree = [c for c in named if any(s["cite"] in c["court_said"] for s in c["suggestion"])]
    by_reporter = dict(sorted(by_rep.items(), key=lambda kv: (-kv[1]["citations"], kv[0])))
    verdicts = dict(collections.Counter(c["verdict"] for f in rows for c in f["citations"]))

    out = {
        "source": "AI Hallucination Cases database, Damien Charlotin (CC BY 4.0)",
        "try_proves": os.environ.get("REDLINE_TRY_PROVES", ""),
        "filings_in_database": len(all_rows),
        "us_filings": len(us_rows),
        "filings": len(rows),
        "caught": sum(f["caught"] for f in rows),
        "citations": sum(len(f["citations"]) for f in rows),
        "verdicts": verdicts,
        "by_problem": dict(by_problem),
        "by_reporter": by_reporter,
        "suggestions": len(named),
        "suggestion_matches_court": len(agree),
        "rows": rows,
    }
    target = Path(out_path) if out_path else REPLAY_ALL
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(f"DB: {len(all_rows)} filings, {len(us_rows)} US filings, {len(rows)} with checkable citations")
    print(f"{out['caught']} of {out['filings']} filings caught; {out['citations']} citations; verdicts {verdicts}")
    print(f"Top reporters: {list(by_reporter.items())[:10]}")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", nargs="?")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.cmd == "replay":
        replay(args.out)
    else:
        main()
