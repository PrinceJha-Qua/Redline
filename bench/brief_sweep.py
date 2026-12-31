"""Check a folder of real filed briefs and list everything Redline objects to.

Briefs filed by the government or by large firms rarely cite cases that do not exist, so each "fabricated" here is either a
false accusation by Redline or a typing error in the brief. Someone has to look at each one: this script only collects them.

    python bench/brief_sweep.py BRIEFS OUT              reads every PDF, Word and text file under BRIEFS
    python bench/brief_sweep.py BRIEFS OUT --workers 2  about 7 GB of memory for each worker with the all-cases store

It can be stopped and started again: a brief already in OUT is not checked twice. Writes OUT/<file hash>.json for each brief,
OUT/flags.csv (one line per objection) and OUT/summary.json. Exit code 1 means some files could not be read.
"""
import argparse
import csv
import hashlib
import json
import os
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

KINDS = {".pdf", ".docx", ".txt", ".md"}
FIELDS = ["brief", "kind", "problem", "said", "reason", "context", "human_verdict", "human_note"]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()[:20]


def check(path, out):
    from redline import markup, service
    found = {"brief": path.name, "error": None, "characters": 0, "citations": {}, "quotes": 0, "flags": []}
    try:
        text = markup.read_brief(path.read_bytes(), path.name)
        found["characters"] = len(text)
        r = service.check_text(text[:service.MAX_TEXT], suggest=False)
    except Exception as e:  # one bad file must not stop a sweep of thousands, and a crash is a finding
        found["error"] = f"{type(e).__name__}: {e}"
    else:
        found["cut_short"] = len(text) > service.MAX_TEXT
        found["citations"] = dict(Counter(c["verdict"] for c in r["citations"]))
        found["quotes"] = len(r["quotes"])
        for c in r["citations"]:
            if c["verdict"] == "FABRICATED" or c["warnings"]:
                a, b = c["span"]
                found["flags"].append({"kind": c["verdict"], "problem": c.get("problem") or "warning", "said": c["text"],
                                       "reason": c["reason"] if c["verdict"] == "FABRICATED" else " ".join(map(str, c["warnings"])),
                                       "context": " ".join(text[max(0, a - 200):b + 100].split())})
    part = out / f"{digest(path)}.part"
    part.write_text(json.dumps(found, ensure_ascii=False, default=str), encoding="utf-8")
    part.replace(part.with_suffix(".json"))
    return found


def report(out):
    briefs = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(out.glob("*.json")) if p.name != "summary.json"]
    total = Counter()
    for b in briefs:
        total.update(b["citations"])
    with open(out / "flags.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        for b in briefs:
            w.writerows({"brief": b["brief"], **flag} for flag in b["flags"])
    summary = {"briefs": len(briefs), "unreadable": sum(1 for b in briefs if b["error"]),
               "errors": Counter(b["error"] for b in briefs if b["error"]).most_common(20),
               "no_citations": sum(1 for b in briefs if not b["error"] and not b["citations"]),
               "citations": sum(total.values()), "verdicts": dict(total), "quotes": sum(b["quotes"] for b in briefs),
               "fabricated_flags": sum(1 for b in briefs for x in b["flags"] if x["kind"] == "FABRICATED")}
    (out / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return summary


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("briefs", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--workers", type=int, default=1)
    a = ap.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    files = {digest(p): p for p in sorted(a.briefs.rglob("*")) if p.is_file() and p.suffix.lower() in KINDS}
    todo = [p for h, p in files.items() if not (a.out / f"{h}.json").exists()]
    print(f"{len(files)} different files, {len(files) - len(todo)} already checked. Store: {os.getenv('REDLINE_STORE', 'data/redline-us.sqlite')}", flush=True)
    with ProcessPoolExecutor(a.workers) as pool:
        for n, job in enumerate(as_completed([pool.submit(check, p, a.out) for p in todo]), 1):
            b = job.result()
            print(f"[{n}/{len(todo)}] {b['brief']}: {b['error'] or b['citations']}", flush=True)
    summary = report(a.out)
    print(json.dumps(summary, indent=2))
    raise SystemExit(1 if summary["unreadable"] else 0)


if __name__ == "__main__":
    main()
