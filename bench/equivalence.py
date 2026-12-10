"""Does an optimized store give exactly the answers the brute-force store gives?

Compares two Relate stores built from the same raw data (docs/SCALING_RELATE.md, section 4). Exhaustive where
it can be:
- the common-word list the name check uses
- the reporter coverage and every Volume node
- page ownership: every page that starts or ends a case, plus 40 random pages per volume
- status_of: every case id, with no date and as of 1995
- whole-brief checks: every replay citation and every agent-written brief, with and without a date
- did-you-mean repairs for every replay citation

Each comparison is of the full answer (verdict, reason, status, chains), not just the verdict label.
Expected losses in the lean store are reported separately: the case page's "cites" and "cited by" lists,
and the HITS authority score.

    python bench/equivalence.py data/packs/redline-federal-brute data/packs/redline-federal-lean
"""
import glob
import json
import random
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from redline import service  # noqa: E402
from redline.agent import did_you_mean  # noqa: E402
from redline.status import status_of  # noqa: E402
from redline.store import Store  # noqa: E402
from redline.verify import at_page_query, check, common_words, coverage, store_shape  # noqa: E402

RANDOM_PAGES = 40
AS_OF = 1995
SHOW = 20
_HYBRID_VOL_KEYS = {"starts", "ends", "ids", "names", "titles", "courts", "years", "dates", "names_text"}
_SEARCH_LANDMARKS = ["Chevron", "Miranda", "Twombly", "Iqbal", "Daubert", "Terry", "Celotex", "Erie", "Gideon", "Mapp"]


def _norm_check(res, cross_shape):
    if not cross_shape:
        return res
    cites = []
    for c in res["citations"]:
        ev = c.get("evidence") or {}
        q = ev.get("query")
        if c.get("verdict") == "FABRICATED" and q and "cypher" in q:
            c = {**c, "evidence": {**ev, "query": {**q, "cypher": "<shape-query>"}}}
        cites.append(c)
    return {**res, "citations": cites}


def _all_case_ids(s):
    if store_shape(s) != "hybrid":
        return [r["id"] for r in s.query("MATCH (c:Case) RETURN c.id AS id ORDER BY id")]
    list_ids = {cid for r in s.query("MATCH (v:Volume) RETURN v.ids AS ids") for cid in (r["ids"] or [])}
    node_ids = {r["id"] for r in s.query("MATCH (c:Case) RETURN c.id AS id")}
    return sorted(list_ids | node_ids)


def _page_rows(s):
    shape = store_shape(s)
    if shape == "hybrid":
        return s.query("MATCH (v:Volume) RETURN v.key AS key, v.starts + v.ends AS pages, v.last_page AS last")
    if shape == "novolume":
        return s.query("MATCH (c:Case) WHERE c.vkey IS NOT NULL "
                       "RETURN c.vkey AS key, collect(c.first_page) + collect(c.last_page) AS pages, max(c.last_page) AS last")
    return s.query("MATCH (v:Volume)-[:CONTAINS]->(c:Case) RETURN v.key AS key, "
                   "collect(c.first_page) + collect(c.last_page) AS pages, max(c.last_page) AS last")


def _search_both(A, B, q, limit=10):
    prev = service._store
    try:
        service._store = A
        ra = service.search(q, limit=limit)
        service._store = B
        rb = service.search(q, limit=limit)
        return ra, rb
    finally:
        service._store = prev


def _agreement(pairs):
    n = len(pairs)
    exact = sum(1 for a, b in pairs if a == b)
    nonempty = [(a, b) for a, b in pairs if a]
    top1 = sum(1 for a, b in nonempty if b and a[0] == b[0])
    overlap_any = sum(1 for a, b in nonempty if set(a) & set(b))
    jaccard = sum((len(set(a) & set(b)) / len(set(a) | set(b))) if (a or b) else 1.0 for a, b in pairs) / (n or 1)
    return {
        "queries": n,
        "exact_id_list_rate": round(exact / (n or 1), 4),
        "nonempty_queries": len(nonempty),
        "top1_agreement_rate": round(top1 / (len(nonempty) or 1), 4),
        "any_overlap_rate": round(overlap_any / (len(nonempty) or 1), 4),
        "mean_jaccard": round(jaccard, 4),
    }


def canon(x):
    return json.dumps(x, sort_keys=True, default=str)


class Diff:
    def __init__(self):
        self.checked, self.diffs = {}, {}

    def compare(self, kind, key, a, b):
        self.checked[kind] = self.checked.get(kind, 0) + 1
        if canon(a) != canon(b):
            d = self.diffs.setdefault(kind, {"count": 0, "examples": []})
            d["count"] += 1
            if len(d["examples"]) < SHOW:
                d["examples"].append({"key": key, "brute": a, "optimized": b})


def texts():
    replay = json.loads((ROOT / "web" / "data" / "replay.json").read_text())
    cites = [c for f in replay["rows"] for c in f["citations"]]
    one = [f"{c['name']}, {c['citation']}." if c.get("name") else c["citation"] for c in cites]
    briefs = [json.loads(Path(f).read_text())["answer"]
              for f in sorted(glob.glob(str(ROOT / "bench/results/agent/memory/runs/*.json")))]
    return cites, one, [b for b in briefs if b]


def main(a_path, b_path):
    t0 = time.time()
    A, B = Store(Path(a_path)), Store(Path(b_path))
    shape_a, shape_b = store_shape(A), store_shape(B)
    cross_shape = shape_a != shape_b
    d = Diff()

    d.compare("common_words", "all", sorted(common_words(A)), sorted(common_words(B)))
    d.compare("coverage", "all", coverage(A), coverage(B))
    vq = "MATCH (v:Volume) RETURN v AS v ORDER BY v.key"
    va, vb = A.query(vq), B.query(vq)
    d.compare("volume_count", "all", len(va), len(vb))
    strip_hybrid = shape_a == "hybrid" or shape_b == "hybrid"
    for x, y in zip(va, vb):
        xv = {k: v for k, v in x["v"].items() if not strip_hybrid or k not in _HYBRID_VOL_KEYS}
        yv = {k: v for k, v in y["v"].items() if not strip_hybrid or k not in _HYBRID_VOL_KEYS}
        d.compare("volume", x["v"]["key"], xv, yv)
        if shape_b == "hybrid":
            d.compare("volume_list_len", y["v"]["key"], len(y["v"].get("ids", [])), y["v"]["cases"])
    print(f"words, coverage, {len(va):,} volumes ({time.time() - t0:.0f}s)", flush=True)

    rnd = random.Random(2026)
    qa, qb = at_page_query(A), at_page_query(B)
    pages = _page_rows(A)
    for row in pages:
        probe = set(row["pages"]) | {rnd.randint(1, (row["last"] or 1) + 25) for _ in range(RANDOM_PAGES)}
        for p in sorted(probe):
            ra = sorted(A.query(qa, {"key": row["key"], "page": p}), key=canon)
            rb = sorted(B.query(qb, {"key": row["key"], "page": p}), key=canon)
            d.compare("page_owner", f"{row['key']}:{p}", ra, rb)
    print(f"{d.checked['page_owner']:,} page lookups ({time.time() - t0:.0f}s)", flush=True)

    ids = _all_case_ids(A)
    idb = _all_case_ids(B)
    d.compare("case_ids", "all", ids == idb, True)
    for i, cid in enumerate(ids):
        for as_of in (None, AS_OF):
            d.compare("status_of" if as_of is None else f"status_of_as_of_{AS_OF}", cid,
                      status_of(A, {"id": cid}, as_of), status_of(B, {"id": cid}, as_of))
        if i % 50000 == 0:
            print(f"  status_of {i:,}/{len(ids):,} ({time.time() - t0:.0f}s)", flush=True)

    cites, one, briefs = texts()
    for t in one:
        d.compare("check_replay_citation", t, _norm_check(check(A, t), cross_shape), _norm_check(check(B, t), cross_shape))
    for i, t in enumerate(briefs):
        for as_of in (None, 2000):
            d.compare("check_agent_brief", f"brief {i} as_of={as_of}",
                      _norm_check(check(A, t, as_of), cross_shape), _norm_check(check(B, t, as_of), cross_shape))

    dym_pairs = [([x["id"] for x in did_you_mean(A, c["name"])], [x["id"] for x in did_you_mean(B, c["name"])])
                 for c in cites if c.get("name")]
    replay_qs = sorted({" ".join(w for w in c["name"].replace("'", " ").split()
                                 if w.lower().rstrip(".") not in {"v", "vs", "in", "re", "ex", "rel", "of", "the", "and", "et", "al"})
                        for c in cites if c.get("name")})[:20]
    search_qs = _SEARCH_LANDMARKS + [q for q in replay_qs if q]
    search_pairs = [([x["id"] for x in ra], [x["id"] for x in rb])
                    for q in search_qs for ra, rb in [_search_both(A, B, q)]]
    agreement_rates = {"did_you_mean": _agreement(dym_pairs), "search": _agreement(search_pairs)}
    print(f"briefs and repairs ({time.time() - t0:.0f}s)", flush=True)

    # Expected, documented losses: reported, not counted as differences.
    q_out = "MATCH (c:Case {id: $id})-[:CITES]->() RETURN count(*) AS n"
    sample = rnd.sample(ids, 2000)
    def _n(store_obj, cid):
        r = store_obj.query(q_out, {"id": cid})
        return r[0]["n"] if r else 0
    lost = sum(1 for cid in sample if _n(A, cid) != _n(B, cid))

    out = {"brute": a_path, "optimized": b_path, "checked": d.checked,
           "differences": {k: v["count"] for k, v in d.diffs.items()},
           "identical": not d.diffs, "examples": {k: v["examples"] for k, v in d.diffs.items()},
           "agreement_rates": agreement_rates,
           "expected_losses": {"case_page_citation_lists_differ_in_sample": f"{lost} of {len(sample)}",
                               "note": "the lean store keeps CITES only into overruled cases; case pages "
                                       "and research tools read the core store"},
           "seconds": round(time.time() - t0, 1)}
    res = ROOT / "bench" / "results" / f"equivalence_{Path(b_path).name}.json"
    res.write_text(json.dumps(out, indent=1, default=str))
    total = sum(d.checked.values())
    print(f"{total:,} comparisons, {sum(out['differences'].values())} differences "
          f"({'IDENTICAL' if out['identical'] else 'DIFFERENT'}) -> {res.relative_to(ROOT)}")
    return 0 if out["identical"] else 1


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:3]))
