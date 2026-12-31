"""Add the CourtListener page maps in data/modern/ to a Redline store that was built from Caselaw Access Project data.

    python -m ingest.extend_store                                               # the core store, data/redline-us.sqlite
    python -m ingest.extend_store --store data/redline-us-all.sqlite              # the all-cases store

Works on a copy and swaps it in when it is complete, so a store in use is never half written. Volumes the store already holds are left
as they are. Their last pages are exact; those of the volumes added here are lower bounds (open_ended).
"""
import argparse
import gzip
import json
import sqlite3
import time
from collections import defaultdict
from datetime import date
from pathlib import Path

from ingest.modern_maps import ROOT
from ingest.modern_maps import OUT as MODERN
from ingest.reporters_all import PROVES_MODERN, load
from ingest.store_file import Writer
from redline.verify import common_words_of

SOURCE = "CourtListener bulk data, Free Law Project"
UNTRUSTED_AT = 3   # pages where the courts and CourtListener name different cases, before a volume proves nothing


def volume_row(prefix, abbr, v, proves):
    seen, ids = defaultdict(int), []
    for p in v["starts"]:
        seen[p] += 1
        ids.append(f"{prefix}:{v['vol']}:{p}" + (f".{seen[p]}" if seen[p] > 1 else ""))
    trusted = v["conflicts"] < UNTRUSTED_AT
    return {"key": f"{prefix}:{v['vol']}", "reporter": abbr, "vol": v["vol"], "first_page": v["starts"][0],
            "last_page": max(v["sure"]), "cases": len(ids), "order_pages": v.get("order_pages", []), "cited_starts": v["cited_starts"],
            "audit_ok": trusted, "complete": trusted and proves, "proves": proves, "open_ended": True, "source": SOURCE,
            "starts": v["starts"], "ends": v["ends"], "sure": v["sure"], "ids": ids, "names": v["names"],
            "titles": v["titles"], "courts": v["courts"], "years": v["years"], "dates": v["dates"],
            "clusters": v["clusters"], "attested": v["attested"]}


def extend(store, modern=MODERN):
    store, t0 = Path(store).resolve(), time.time()
    db = sqlite3.connect(f"{store.as_uri()}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    if db.execute("SELECT 1 FROM volumes WHERE open_ended LIMIT 1").fetchone():
        raise SystemExit(f"{store} already has CourtListener volumes. Rebuild it from Caselaw Access Project data (or restore "
                         f"the original), then run this again.")
    held = {k for k, in db.execute("SELECT key FROM volumes")}
    reporters = {r["abbr"]: dict(r) for r in db.execute("SELECT * FROM reporters")}
    meta = {k: json.loads(v) for k, v in db.execute("SELECT name, value FROM meta")}
    db.close()
    w = Writer(store, extend=store)
    # A reporter that passed its test on the Caselaw Access Project's volumes after this store was built (F. Supp. 3d).
    for row in load():
        had = reporters.get(row.get("eyecite"))
        if row["proves"] and had and had["prefix"] == row["prefix"] and not had["proves"]:
            w.db.execute("UPDATE volumes SET proves = 1, complete = coalesce(audit_ok, 0) WHERE reporter = ?", (had["abbr"],))
            w.db.execute("UPDATE reporters SET proves = 1 WHERE abbr = ?", (had["abbr"],))
            had["proves"] = 1
    new_names, relies_on = [], []
    added = {"volumes": 0, "cases": 0, "attested": 0}
    for path in sorted(Path(modern).glob("*.json.gz")):
        m = json.loads(gzip.decompress(path.read_bytes()))
        prefix, abbr = m["prefix"], m["abbr"]
        proves = prefix in PROVES_MODERN
        vols = [volume_row(prefix, abbr, v, proves) for v in m["volumes"] if f"{prefix}:{v['vol']}" not in held]
        if not vols:
            continue
        w.courts([(k, n, "other") for k, n in m["courts"].items()])
        years, edges = [y for v in vols for y in v["years"] if y], 0
        for v in vols:
            new_names += v["names"]
            cases = [{"id": v["ids"][i], "first_page": v["starts"][i], "last_page": v["ends"][i], "sure_last": v["sure"][i], "name": v["names"][i],
                      "title": v["titles"][i], "court": v["courts"][i], "year": v["years"][i], "date": v["dates"][i],
                      "cluster": v["clusters"][i] or None, "attested": None if v["clusters"][i] else v["attested"][i]} for i in range(v["cases"])]
            for n, c in enumerate(cases, w.volume(v, cases)):
                cluster = str(c["cluster"] or 0)
                relies = m["relies"].get(cluster, []) if c["cluster"] else []
                if prefix != "US" and not relies:
                    continue
                w.replace_stub(c["id"], n)  # Dobbs and Loper Bright are already there as names from the overruling list
                w.walk(c["id"], n)
                relies_on += [(n, t, weight) for t, weight in relies if t != c["id"]]
                edges += sum(t != c["id"] for t, _ in relies)
                w.parallels([(_parallel(p), n) for p in m["parallel"].get(cluster, [])])
        had, first_year = reporters.get(abbr), _low(years)
        row = {"abbr": abbr, "prefix": prefix, "name": m["name"], "complete": True,
               "first_vol": min(v["vol"] for v in vols), "last_vol": max(v["vol"] for v in vols),
               "first_year": first_year, "last_year": max(years), "volumes": len(vols), "proves": proves, "source": SOURCE}
        if had:
            row.update(first_vol=min(row["first_vol"], had["first_vol"]), last_vol=max(row["last_vol"], had["last_vol"]),
                       first_year=min(first_year, had["first_year"]), last_year=max(row["last_year"], had["last_year"]),
                       volumes=len(vols) + had["volumes"], proves=proves or bool(had["proves"]),
                       source="Caselaw Access Project, Harvard Law School Library; " + SOURCE)
        w.reporter(row)
        only = sum(1 for v in vols for c in v["clusters"] if not c)
        n = sum(v["cases"] for v in vols)
        added = {"volumes": added["volumes"] + len(vols), "cases": added["cases"] + n, "attested": added["attested"] + only}
        print(f"  {abbr:14} {len(vols):4} volumes, {n:7,} cases ({only:,} from citations alone), {edges:,} edges into "
              f"overruled cases{', proves fakes' if row['proves'] else ''}", flush=True)
    number = dict(w.db.execute("SELECT id, n FROM walked"))
    rows = [(n, number[t], weight, None) for n, t, weight in relies_on if t in number]
    w.cites(rows)
    if meta["pack"] == "core":
        # words too common to tell cases apart, over the old names and the new ones: "state" is rare in the federal
        # reporters and says nothing in the state ones
        meta["common_words"] = sorted({*meta["common_words"], *common_words_of(new_names)})
    meta.update(cases=meta["cases"] + added["cases"], volumes=meta["volumes"] + added["volumes"], built=date.today().isoformat(),
                citations_stored=meta["citations_stored"] + len(rows), attested=added["attested"], through=m["release"],
                sources=meta["sources"] + [f"{SOURCE} ({m['release']})"])
    size = w.finish(meta)
    print(f"{store.name}: {added['volumes']:,} volumes and {added['cases']:,} cases added, {size:,.1f} MB, in {time.time() - t0:.0f}s")


def _low(years):
    """The first decision year, ignoring a stray misdated case: the year by which 0.5% of cases are decided."""
    years = sorted(years)
    return years[len(years) // 200]


def _parallel(text):
    return text.replace("S. Ct.", "S.Ct.").replace("L. Ed.", "L.Ed.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default=str(ROOT / "data" / "redline-us.sqlite"))
    extend(ap.parse_args().store)
