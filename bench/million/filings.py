"""Track 5: Redline on real court filings drawn at random (docs/BENCHMARK_PROTOCOL.md). First: python bench/million/draw_briefs.py

    python bench/million/filings.py volumes --name filings   # which cases do the filings quote? Their text is fetched, once
    python bench/million/filings.py run --name filings       # every citation and quotation; prints the flags to be read
    python bench/million/filings.py report --name filings --engine COMMIT    # -> bench/results/million-filings.json
"""
import argparse
import collections
import json
import os
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
os.environ.setdefault("REDLINE_OPINIONS", str(Path(__file__).resolve().parents[2] / "data" / "opinions"))
import pool  # noqa: E402
from draw_briefs import OUT, pick  # noqa: E402
from report import RESULTS, rate  # noqa: E402

READ = Path(__file__).parent / "filings_read_by_hand.json"  # flag key -> {"right": true/false, "why": "..."}
BAD_QUOTE = "ALTERED", "WRONG_CASE", "NOT_FOUND"
_texts = {}


def job(store, stem):
    from redline import service
    service._store = store
    if not _texts:
        _texts.update(json.loads((OUT / "texts.json").read_text()))
    text = _texts[stem][:service.MAX_TEXT]
    r = service.check_text(text, suggest=False)
    around = lambda span: " ".join(text[max(0, span[0] - 220):span[1] + 260].split())
    cites = [{**{k: c.get(k) for k in ("text", "name", "year", "verdict", "reason", "status", "problem", "warnings")},
              "context": around(c["span"])} for c in r["citations"]]
    quotes = [{"verdict": q["verdict"], "code": q.get("reason_code"), "volume": q.get("volume"), "text": q["text"], "reason": q.get("reason"), "passage": q.get("passage"),
               "pin": q.get("pin"), "case": (q.get("case") or {}).get("name"), "context": around(q["span"])} for q in r["quotes"]]
    return {"n": len(cites), "chars": len(_texts[stem]), "cites": cites, "quotes": quotes}


def flags(name):
    """Every accusation: a citation called fabricated, a quotation called wrong, a page called wrong. Repeats within a filing count once."""
    seen = set()
    for stem, r in pool.results(name):
        for c in r["cites"]:
            key = f"{stem}~{c['text']}"
            if c["verdict"] == "FABRICATED" and key not in seen:
                seen.add(key)
                yield key, "citation", c
        for q in r["quotes"]:
            wrong_page = (q.get("pin") or {}).get("verdict") == "WRONG_PAGE"
            if q["verdict"] in BAD_QUOTE or wrong_page:
                key = f"{stem}~{q['text'][:60]}"
                if key not in seen:
                    seen.add(key)
                    yield key, "quotation" if q["verdict"] in BAD_QUOTE else "page", q


def report(name, engine):
    hand = json.loads(READ.read_text()) if READ.exists() else {}
    runs = list(pool.results(name))
    out, unread = collections.defaultdict(collections.Counter), []
    listed = []
    for key, kind, f in flags(name):
        said = hand.get(key)
        if not said:
            unread.append(key)
        ok = bool(said and said["right"])
        out[kind]["right" if ok else "wrong"] += 1
        listed.append({"key": key, "kind": kind, "right": ok, "why": (said or {}).get("why", "not read"), **{k: f.get(k) for k in ("text", "verdict", "reason", "case")}})
    cites = [c for _, r in runs for c in r["cites"]]
    quotes = [q for _, r in runs for q in r["quotes"]]
    right, total = sum(c["right"] for c in out.values()), sum(sum(c.values()) for c in out.values())
    res = {"engine": engine, "filings": len(runs), "cases": len({s.rsplit(".", 1)[0] for s, _ in runs}), "unread": len(unread), "citations": len(cites),
           "verdicts": dict(collections.Counter(c["verdict"] for c in cites)), "quotations": len(quotes),
           "quote_verdicts": dict(collections.Counter(q["verdict"] for q in quotes)), "flags": {k: dict(c) for k, c in out.items()},
           "right": rate(right, total), "filings_with_a_flag": len({f["key"].split("~")[0] for f in listed}),
           "filings_with_a_wrong_flag": len({f["key"].split("~")[0] for f in listed if not f["right"]}), "list": listed}
    (RESULTS / "million-filings.json").write_text(json.dumps(res, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in res.items() if k != "list"}, indent=1))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["volumes", "run", "report"])
    ap.add_argument("--name", default="filings")
    ap.add_argument("--engine", default="")
    a = ap.parse_args()
    if a.what == "report":
        return report(a.name, a.engine)
    if a.what == "run":
        pool.run(a.name, pick(), job, workers=4, minutes=60)
        for key, kind, f in flags(a.name):
            print(json.dumps({"key": key, "kind": kind, **{k: f.get(k) for k in ("name", "verdict", "reason", "case", "passage", "pin", "context")}}, ensure_ascii=False))
        return None
    pool.run(f"{a.name}-volumes", pick(), job, workers=4, minutes=60)
    from ingest.opinions import add
    add(sorted({q["volume"] for _, r in pool.results(f"{a.name}-volumes") for q in r["quotes"] if q.get("volume")}))
    return None


if __name__ == "__main__":
    main()
