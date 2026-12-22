"""Add the CourtListener page maps in data/modern/ to a Redline store that was built from Caselaw Access Project data.

    python -m ingest.extend_store                                               # the core store, data/redline-us/
    python -m ingest.extend_store --store data/packs/redline-us-all-hybrid      # the all-cases store

Works on a copy and swaps it in when it is complete, so a store in use is never half written. Volumes the store
already holds are left as they are. Running it again on an extended store replaces what it added before.

New volumes keep their cases as parallel lists on the Volume node. A case also becomes a node when a query walks
it: Supreme Court cases, and cases that cite an overruled one.
"""
import argparse
import gzip
import json
import shutil
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

import relate

from ingest.modern_maps import ROOT
from ingest.modern_maps import OUT as MODERN
from ingest.reporters_all import PROVES_MODERN, load
from redline.verify import common_words_of

SOURCE = "CourtListener bulk data, Free Law Project"
UNTRUSTED_AT = 3   # pages where the courts and CourtListener name different cases, before a volume proves nothing
BATCH = 2000


def _rows(cur, query, params=None):
    cur.execute(query, params or {})
    return [dict(r) for r in cur.fetchall()]


def held_volumes(path):
    """The store's volume keys, its reporters, whether it is extended already, and its case names if the words too common
    to tell cases apart still have to be counted."""
    con = relate.connect(str(path), read_only=True)
    cur = con.cursor()
    keys = {r["k"] for r in _rows(cur, "MATCH (v:Volume) WHERE v.sure IS NULL RETURN v.key AS k")}
    reporters = {r["abbr"]: r for r in _rows(cur, "MATCH (r:Reporter) RETURN r.abbr AS abbr, r.prefix AS prefix, r.first_vol AS "
                                             "first_vol, r.last_vol AS last_vol, r.first_year AS first_year, r.last_year AS last_year, "
                                             "r.volumes AS volumes, r.proves AS proves")}
    extended = bool(_rows(cur, "MATCH (v:Volume) WHERE v.sure IS NOT NULL RETURN v.key AS k LIMIT 1"))
    listed = _rows(cur, "MATCH (m:Meta) RETURN m.common_words IS NOT NULL AS yes")[0]["yes"]
    names = [] if listed else [r["n"] for r in _rows(cur, "MATCH (c:Case) RETURN c.name AS n")]
    con.close()
    return keys, reporters, extended, names


def _remove(path):
    if path.is_dir():
        shutil.rmtree(path)
    elif path.exists():
        path.unlink()


def volume_row(prefix, abbr, v, proves):
    seen, ids = defaultdict(int), []
    for p in v["starts"]:
        seen[p] += 1
        ids.append(f"{prefix}:{v['vol']}:{p}" + (f".{seen[p]}" if seen[p] > 1 else ""))
    trusted = v["conflicts"] < UNTRUSTED_AT
    return {"key": f"{prefix}:{v['vol']}", "reporter": abbr, "vol": v["vol"], "first_page": v["starts"][0],
            "last_page": max(v["sure"]), "cases": len(ids), "order_pages": v.get("order_pages", []), "cited_starts": v["cited_starts"],
            "audit_ok": trusted, "complete": trusted and proves, "proves": proves, "source": SOURCE,
            "starts": v["starts"], "ends": v["ends"], "sure": v["sure"], "ids": ids, "names": v["names"],
            "titles": v["titles"], "courts": v["courts"], "years": v["years"], "dates": v["dates"],
            "clusters": v["clusters"], "attested": v["attested"], "names_text": "\n".join(v["names"])}


def extend(store, modern=MODERN):
    store = Path(store).resolve()
    t0 = time.time()
    held, reporters, extended, old_names = held_volumes(store)
    if extended:
        raise SystemExit(f"{store} already has CourtListener volumes. Rebuild it from Caselaw Access Project data (or restore "
                         f"the original), then run this again.")
    work = store.with_name("extending-" + store.name)
    _remove(work)
    (shutil.copytree if store.is_dir() else shutil.copy)(store, work)
    db = relate.Database(str(work))

    def run(query, rows, size=BATCH):
        for i in range(0, len(rows), size):
            db.execute(query, {"rows": rows[i:i + size]})
    # A reporter that passed its test on the Caselaw Access Project's volumes after this store was built (F. Supp. 3d).
    for row in load():
        had = reporters.get(row.get("eyecite"))
        if row["proves"] and had and had["prefix"] == row["prefix"] and had["proves"] is False:
            db.execute("MATCH (v:Volume {reporter: $abbr}) SET v.proves = true, v.complete = coalesce(v.audit_ok, false)", {"abbr": had["abbr"]})
            db.execute("MATCH (r:Reporter {abbr: $abbr}) SET r.proves = true", {"abbr": had["abbr"]})
            had["proves"] = True
    con_courts, new_names = {}, []
    added = {"volumes": 0, "cases": 0, "edges": 0, "attested": 0}
    for path in sorted(Path(modern).glob("*.json.gz")):
        m = json.loads(gzip.decompress(path.read_bytes()))
        prefix, abbr = m["prefix"], m["abbr"]
        proves = prefix in PROVES_MODERN
        vols = [volume_row(prefix, abbr, v, proves) for v in m["volumes"] if f"{prefix}:{v['vol']}" not in held]
        if not vols:
            continue
        con_courts.update(m["courts"])
        new_names += [n for v in vols for n in v["names"]]
        run("UNWIND $rows AS r CREATE (v:Volume) SET v = r", vols, 25)
        had = reporters.get(abbr)
        years = [y for v in vols for y in v["years"] if y]
        first_year = _low(years)
        row = {"abbr": abbr, "prefix": prefix, "name": m["name"], "complete": True,
               "first_vol": min(v["vol"] for v in vols), "last_vol": max(v["vol"] for v in vols),
               "first_year": first_year, "last_year": max(years), "volumes": len(vols), "proves": proves, "source": SOURCE}
        if had:
            row.update(first_vol=min(row["first_vol"], had["first_vol"]), last_vol=max(row["last_vol"], had["last_vol"]),
                       first_year=min(first_year, had["first_year"]), last_year=max(row["last_year"], had["last_year"]),
                       volumes=len(vols) + had["volumes"], proves=proves or had["proves"] is not False,
                       source="Caselaw Access Project, Harvard Law School Library; " + SOURCE)
        run("UNWIND $rows AS r MERGE (x:Reporter {abbr: r.abbr}) SET x += r", [row])
        run("UNWIND $rows AS r MATCH (x:Reporter {abbr: r.a}), (v:Volume {key: r.k}) CREATE (x)-[:HAS_VOLUME]->(v)",
            [{"a": abbr, "k": v["key"]} for v in vols])
        nodes, contains, edges, parallels = [], [], [], []
        for v in vols:
            for i, cid in enumerate(v["ids"]):
                cluster = str(v["clusters"][i])
                relies = m["relies"].get(cluster, []) if v["clusters"][i] else []
                if prefix != "US" and not relies:
                    continue
                nodes.append({"id": cid, "name": v["names"][i], "title": v["titles"][i], "cite": f"{v['vol']} {abbr} {v['starts'][i]}",
                              "reporter": abbr, "vol": v["vol"], "first_page": v["starts"][i], "last_page": v["ends"][i],
                              "date": v["dates"][i], "year": v["years"][i], "court": v["courts"][i], "cited_by": 0})
                contains.append({"v": v["key"], "c": cid})
                edges += [{"s": cid, "t": t, "w": n} for t, n in relies if t != cid]
                parallels += [{"text": _parallel(p), "c": cid} for p in m["parallel"].get(cluster, [])]
        # MERGE: Dobbs and Loper Bright are already there as names from the overruling list
        run("UNWIND $rows AS r MERGE (c:Case {id: r.id}) SET c += r REMOVE c.stub", nodes)
        run("UNWIND $rows AS r MATCH (v:Volume {key: r.v}), (c:Case {id: r.c}) CREATE (v)-[:CONTAINS]->(c)", contains)
        run("UNWIND $rows AS r MATCH (a:Case {id: r.s}), (b:Case {id: r.t}) CREATE (a)-[:CITES {weight: r.w}]->(b)", edges)
        run("UNWIND $rows AS r MERGE (:Citation {text: r.text})", parallels)
        run("UNWIND $rows AS r MATCH (x:Citation {text: r.text}), (c:Case {id: r.c}) CREATE (x)-[:CITATION_OF]->(c)", parallels)
        n = sum(v["cases"] for v in vols)
        only = sum(1 for v in vols for c in v["clusters"] if not c)
        added = {"volumes": added["volumes"] + len(vols), "cases": added["cases"] + n, "edges": added["edges"] + len(edges),
                 "attested": added["attested"] + only}
        print(f"  {abbr:14} {len(vols):4} volumes, {n:7,} cases ({only:,} from citations alone), {len(edges):,} edges into "
              f"overruled cases{', proves fakes' if row['proves'] else ''}", flush=True)
    run("UNWIND $rows AS r MERGE (k:Court {id: r.id}) ON CREATE SET k.name = r.name, k.level = 'other'",
        [{"id": k, "name": n} for k, n in con_courts.items()])
    if old_names:
        # words too common to tell cases apart, over the old names and the new ones: "state" is rare in the federal
        # reporters and says nothing in the state ones
        words = sorted(common_words_of(old_names) | common_words_of(new_names))
        db.execute("MATCH (m:Meta) SET m.common_words = $w", {"w": words})
    db.execute("CREATE FULLTEXT INDEX volume_names IF NOT EXISTS FOR (v:Volume) ON EACH [v.names_text]", {})
    db.execute("MATCH (m:Meta) SET m.cases = m.cases + $cases, m.volumes = m.volumes + $volumes, m.built = $built, "
               "m.citations_stored = coalesce(m.citations_stored, m.citations) + $edges, m.attested = $attested, "
               "m.through = $through, m.sources = m.sources + [$source]",
               {**added, "built": date.today().isoformat(), "through": m["release"],
                "source": f"{SOURCE} ({m['release']})"})
    db.flush()
    db.close()
    old = store.with_name("before-" + store.name)
    store.rename(old)
    work.rename(store)
    _remove(old)
    size = sum(f.stat().st_size for f in ([store] if store.is_file() else store.rglob("*")) if f.is_file()) / 1e6
    print(f"{store.name}: {added['volumes']:,} volumes and {added['cases']:,} cases added, {size:.1f} MB, in {time.time() - t0:.0f}s")


def _low(years):
    """The first decision year, ignoring a stray misdated case: the year by which 0.5% of cases are decided."""
    years = sorted(years)
    return years[len(years) // 200]


def _parallel(text):
    return text.replace("S. Ct.", "S.Ct.").replace("L. Ed.", "L.Ed.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default=str(ROOT / "data" / "redline-us"))
    extend(ap.parse_args().store)
