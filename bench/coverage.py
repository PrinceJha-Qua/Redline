"""How much of what US courts cite can Redline check?

    python bench/coverage.py                       # -> bench/results/coverage.json
    python bench/coverage.py --out /tmp/before.json --directory none      # the same, without the citation directory

Reads opinions since 2020 that were held back when Redline's data was built (one in 20, chosen by id), and checks every
full case citation in them, whatever the reporter. These are citations judges wrote, so nearly all are real: what Redline
cannot verify is a gap, and a FABRICATED answer is a false alarm or the court's own slip. Every one is listed.
Statutes, "Id." and short forms are not counted.
"""
import argparse
import collections
import gzip
import json
import multiprocessing as mp
import os
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ingest.attest import about_fakes, held_out  # noqa: E402
from ingest.courtlistener import RAW, table  # noqa: E402

OUT = ROOT / "bench" / "results" / "coverage.json"
SEED = 20261229


def kind_of(reporter, volume):
    """The sort of citation, for the public coverage table."""
    if reporter == "WL":
        return "Westlaw numbers"
    if "LEXIS" in reporter:
        return "Lexis numbers"
    if reporter in ("U.S.", "S. Ct.", "L. Ed.", "L. Ed. 2d"):
        return "Supreme Court"
    if reporter in ("F.", "F.2d", "F.3d", "F.4th", "F. App'x"):
        return "Federal appeals courts"
    if reporter in ("F. Supp.", "F. Supp. 2d", "F. Supp. 3d", "F.R.D.", "B.R.", "Fed. Cl.", "Cl. Ct.", "Ct. Cl."):
        return "Federal trial courts"
    if (volume or 0) >= 1900 or reporter == "NY Slip Op":
        return "Official state numbers"
    return "State reporters"


def _cites(row):
    from redline.citations import extract
    cluster, court, text = row
    out = [(c, " ".join(text[max(0, c["span"][0] - 160):c["span"][1] + 90].split())) for at in range(0, len(text), 200_000)
           for c in extract(text[at:at + 200_000]) if not c["short"]]
    return cluster, court, out


def sample(size):
    """Held-back opinions by any court, the same ones every run."""
    rng, kept, n = random.Random(SEED), [], 0
    f = RAW / "held_out.jsonl.gz"
    with gzip.open(f if f.exists() else RAW / "texts.jsonl.gz", "rt") as lines:
        for line in lines:
            r = json.loads(line)
            if len(r["text"]) < 2000 or not held_out(r["cluster"]):
                continue
            n += 1  # reservoir sampling
            if len(kept) < size:
                kept.append(r)
            elif (at := rng.randrange(n)) < size:
                kept[at] = r
    return [r for r in kept if not about_fakes(r["text"])], n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--opinions", type=int, default=6000)
    ap.add_argument("--store", default=str(ROOT / "data" / "packs" / "redline-us-all-hybrid"))
    ap.add_argument("--directory", help='another directory folder, or "none"')
    ap.add_argument("--cites", default="/tmp/coverage_cites.json.gz", help="where the sampled citations are kept between runs")
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    if a.directory:
        os.environ["REDLINE_DIRECTORY"] = "/nonexistent" if a.directory == "none" else a.directory
    t0 = time.time()
    if Path(a.cites).exists():
        opinions, pool_size, rows = json.loads(gzip.open(a.cites, "rt").read())
    else:
        picked, pool_size = sample(a.opinions)
        court = {}
        want = {r["cluster"] for r in picked}
        with gzip.open(RAW / "clusters.tsv.gz", "rt") as f:
            for line in f:
                x = line.rstrip("\n").split("\t")
                if x[0] in want:
                    court[x[0]] = x[6]
        with mp.Pool() as pool:
            rows = pool.map(_cites, [(r["cluster"], court.get(r["cluster"], ""), r["text"]) for r in picked], chunksize=10)
        opinions = len(picked)
        gzip.open(a.cites, "wt").write(json.dumps([opinions, pool_size, rows]))
    print(f"{opinions:,} opinions read ({time.time() - t0:.0f}s)", flush=True)

    from redline.store import Store
    from redline.verify import verify
    store = Store(a.store)
    level = {cid: {"F": "federal", "FD": "federal", "FB": "federal", "FS": "federal", "FBP": "federal"}.get(k, "state")
             for cid, k in table("courts", ("id", "jurisdiction"))}
    total, by_kind, by_reporter, by_court = collections.Counter(), *(collections.defaultdict(collections.Counter) for _ in range(3))
    flagged, disputed, gaps = [], [], collections.defaultdict(list)
    rng = random.Random(SEED)
    for cluster, court, cites in rows:
        for c, around in cites:
            r = verify(store, c)
            verdict = r["verdict"]
            answer = "lawsuit found" if r.get("reason_code") == "lawsuit_found" else verdict.lower()
            for counter in (total, by_kind[kind_of(c["reporter"], c["volume"])], by_reporter[c["reporter"]], by_court[level.get(court, "state")]):
                counter[answer] += 1
            if verdict == "FABRICATED":
                flagged.append({"opinion": cluster, "cite": c["text"], "name": c["name"], "problem": r["problem"], "reason": r["reason"], "around": around})
            elif verdict == "UNVERIFIABLE":
                if r.get("reason_code") in ("name_differs", "docket_differs"):
                    disputed.append({"cite": c["text"], "code": r["reason_code"], "name": c["name"] or c["short_name"], "docket": c["docket"], "court": c["court"],
                                     "reason": r["reason"], "around": around})
                gaps[r.get("reason_code") or "none"].append({"cite": c["text"], "name": c["name"] or c["short_name"], "reason": r["reason"][:200], "around": around[-260:]})

    def table_of(counters):
        rows = {k: {"citations": sum(v.values()), "verified": round(v["verified"] / sum(v.values()), 4), "answers": dict(v)} for k, v in counters.items()}
        return dict(sorted(rows.items(), key=lambda x: -x[1]["citations"]))
    n = sum(total.values())
    out = {"opinions": opinions, "held_back_opinions": pool_size, "citations": n, "answers": dict(total), "verified": round(total["verified"] / n, 4),
           "by_kind": table_of(by_kind), "by_citing_court": table_of(by_court), "by_reporter": dict(list(table_of(by_reporter).items())[:80]),
           "why_not": {k: len(v) for k, v in sorted(gaps.items(), key=lambda x: -len(x[1]))}, "flagged": flagged,
           "disputed": disputed,
           "gap_examples": {k: rng.sample(v, min(12, len(v))) for k, v in gaps.items()}}
    a.out.write_text(json.dumps(out, indent=1, ensure_ascii=False))
    print(f"{n:,} citations: {dict(total)}; {out['verified']:.1%} verified ({time.time() - t0:.0f}s)")
    for k, v in out["by_kind"].items():
        print(f"  {k:26} {v['citations']:7,} {v['verified']:7.1%}")
    print("  why not:", out["why_not"])


if __name__ == "__main__":
    main()
