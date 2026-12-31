"""Check the all-cases store against the raw CAP files it was built from.

At full scale there is no brute-force store to compare with, so this recomputes, from the downloaded
CAP metadata alone, the two things Redline's verdicts read:

1. Page ownership: for every volume of every reporter in the store, the cases (id, first page, last
   page, name) that the documented rules derive from CAP. Pages are parsed as digits; U.S. Reports
   entries under 300 words are order lists, not cases; cases sharing a first page get `.2`, `.3`…
   in descending word count. The cases of data/us_missing.json, which CAP lacks (ingest/missing_us.py), are compared
   with that list.
2. Caution edges: every citation from a case to a case that is overruled, with its summed weight.

It then reads the store with its own SQL (not through Redline's code) and compares. A builder
bug that drops, duplicates or misplaces a case or an edge shows up as a difference. Volumes that ingest/extend_store.py
added come from another source and are left out.

    python bench/crosscheck_raw.py data/redline-us-all.sqlite   # -> bench/results/crosscheck_raw.json
"""
import gzip
import json
import re
import sqlite3
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "cap"
OUT = ROOT / "bench" / "results" / "crosscheck_raw.json"
SHOW = 25


def page(text, last=False):
    nums = re.findall(r"\d+", str(text or ""))
    return int(nums[-1 if last else 0]) if nums else None


def volumes(slug):
    """{volume number: [files]}: a volume can be split across files (e.g. 12.json.gz and 12-2.json.gz)."""
    by_name = {}
    for p in (RAW / slug).glob("[0-9]*.json"):
        by_name[p.name[:-5]] = p
    for p in (RAW / slug).glob("[0-9]*.json.gz"):
        by_name.setdefault(p.name[:-8], p)
    out = defaultdict(list)
    for name, p in sorted(by_name.items()):
        out[int(re.match(r"\d+", name).group())].append(p)
    return out


def records(paths):
    for p in paths:
        with (gzip.open(p, "rt", encoding="utf-8") if p.suffix == ".gz" else open(p, encoding="utf-8")) as f:
            yield from json.load(f)


def expected_volume(prefix, vol, recs, min_words):
    """[(id, first, last, name, cap_id, cites_to)] for one volume, by the documented rules."""
    by_first = defaultdict(list)
    for r in recs:
        first, last = page(r.get("first_page")), page(r.get("last_page"), last=True)
        if first is None:
            continue
        words = (r.get("analysis") or {}).get("word_count") or 0
        if words < min_words:
            continue
        by_first[first].append((words, r, max(last or first, first)))
    out = []
    for first, group in by_first.items():
        group.sort(key=lambda g: -g[0])
        for n, (_, r, last) in enumerate(group):
            cid = f"{prefix}:{vol}:{first}" + (f".{n + 1}" if n else "")
            out.append((cid, first, last, (r.get("name_abbreviation") or r.get("name") or "")[:160], r["id"],
                        r.get("cites_to") or []))
    return out


def main(store_path):
    t0 = time.time()
    db = sqlite3.connect(f"{Path(store_path).resolve().as_uri()}?mode=ro", uri=True)
    q = lambda sql, p=(): db.execute(sql, p).fetchall()
    ID = "coalesce(c.id, v.key || ':' || c.first_page)"
    reporters = dict(q("SELECT DISTINCT r.prefix, r.abbr FROM reporters r JOIN volumes v ON v.reporter = r.abbr WHERE v.source IS NULL"))
    registry = {r["prefix"]: r["slug"] for r in json.loads((ROOT / "data" / "reporters_all.json").read_text())}
    overruled = {r[0] for r in q(f"SELECT {ID} FROM printed c JOIN volumes v ON v.n = c.volume WHERE c.status IS NOT NULL AND v.source IS NULL")}
    print(f"{len(reporters)} reporters, {len(overruled)} overruled cases in the store", flush=True)

    vol_diffs, vols, cases = [], 0, 0
    cap_to_id, raw_edges = {}, defaultdict(int)
    pending, overruled_cap = [], {}  # U.S. citations, resolved once U.S. Reports is read
    filled = defaultdict(list)
    for m in json.loads((ROOT / "data" / "us_missing.json").read_text(encoding="utf-8")):
        filled[m["volume"]].append(m)
    order = sorted(reporters, key=lambda p: (p != "US", p))  # U.S. first: the overruled cases live there
    for prefix in order:
        slug = registry.get(prefix)
        if not slug:
            vol_diffs.append({"reporter": prefix, "problem": "not in data/reporters_all.json"})
            continue
        min_words = 300 if slug == "us" else 0
        for vol, paths in sorted(volumes(slug).items()):
            exp = expected_volume(prefix, vol, records(paths), min_words)
            if not exp:
                continue
            for m in filled.get(vol, ()) if prefix == "US" else ():
                before = sum(1 for e in exp if e[1] == m["page"])
                exp.append((f"US:{vol}:{m['page']}" + (f".{before + 1}" if before else ""), m["page"], m["last_page"], m["name"], None, []))
            vols += 1
            cases += len(exp)
            for cid, _, _, _, cap_id, cites in exp:
                if prefix == "US":
                    cap_to_id[cap_id] = cid
                for t in cites:
                    for tid in t.get("case_ids") or []:
                        if tid == cap_id:
                            continue
                        if prefix == "US":
                            pending.append((cid, tid, t.get("weight") or 1))
                        elif tid in overruled_cap:  # only citations into an overruled case are compared
                            raw_edges[(cid, overruled_cap[tid])] += t.get("weight") or 1
            key = f"{prefix}:{vol}"
            got = sorted(q(f"SELECT {ID}, c.first_page, c.last_page, c.name FROM volumes v JOIN printed c ON c.n BETWEEN v.first_case AND v.last_case WHERE v.key = ?", (key,)))
            want = sorted((cid, f, l, n) for cid, f, l, n, _, _ in exp)
            if got != want:
                gi, wi = {g[0]: g for g in got}, {w[0]: w for w in want}
                vol_diffs.append({"volume": key, "store_only": sorted(set(gi) - set(wi))[:5],
                                  "raw_only": sorted(set(wi) - set(gi))[:5],
                                  "changed": [[gi[k], wi[k]] for k in sorted(set(gi) & set(wi)) if gi[k] != wi[k]][:3]})
        if prefix == "US":  # overruled cases are U.S. Reports cases: resolve them before the rest
            overruled_cap = {cap: cid for cap, cid in cap_to_id.items() if cid in overruled}
            for src, tid, w in pending:
                if tid in overruled_cap and overruled_cap[tid] != src:
                    raw_edges[(src, overruled_cap[tid])] += w
            pending.clear()
        print(f"  {prefix}: {vols:,} volumes, {cases:,} cases so far, {len(vol_diffs)} volumes differ "
              f"({time.time() - t0:.0f}s)", flush=True)
    store_edges = {(a, b): w for a, b, w in q(
        "SELECT a.id, b.id, e.weight FROM printed o JOIN cites e ON e.cited = o.n JOIN every_case a ON a.n = e.citing JOIN every_case b ON b.n = o.n "
        "JOIN volumes v ON v.key = a.volume WHERE o.status IS NOT NULL AND v.source IS NULL")}
    missing = sorted(set(raw_edges) - set(store_edges))
    extra = sorted(set(store_edges) - set(raw_edges))
    weight = sorted(k for k in set(raw_edges) & set(store_edges) if raw_edges[k] != store_edges[k])

    out = {"store": str(store_path), "volumes": vols, "cases": cases, "volumes_differing": len(vol_diffs),
           "volume_examples": vol_diffs[:SHOW], "caution_edges_raw": len(raw_edges),
           "caution_edges_store": len(store_edges), "edges_missing_from_store": len(missing),
           "edges_only_in_store": len(extra), "edges_weight_differs": len(weight),
           "edge_examples": {"missing": missing[:SHOW], "extra": extra[:SHOW], "weight": weight[:SHOW]},
           "agree": not vol_diffs and not missing and not extra and not weight,
           "seconds": round(time.time() - t0, 1)}
    OUT.write_text(json.dumps(out, indent=1, default=str))
    print(f"{vols:,} volumes, {cases:,} cases: {len(vol_diffs)} volumes differ; caution edges raw "
          f"{len(raw_edges):,} vs store {len(store_edges):,} (missing {len(missing)}, extra {len(extra)}, "
          f"weight {len(weight)}) -> {'AGREE' if out['agree'] else 'DISAGREE'} ({out['seconds']}s)")
    return 0 if out["agree"] else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / "data" / "redline-us-all.sqlite")))
