"""Write the lookup file: what checking a brief needs from the graph, in SQLite (redline/lookup.py reads it).

    python -m ingest.lookup                      # data/packs/redline-us-all-hybrid -> data/lookup/redline-us-all.sqlite
    python -m ingest.lookup --store S --out F
"""
import argparse
import json
import sqlite3
import time
import zlib
from pathlib import Path

from redline import status
from redline.lookup import LISTS, SLOT, _flat
from redline.store import Store
from redline.verify import listed_volumes, store_shape, coverage, common_words, reporter_prefixes

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data" / "packs" / "redline-us-all-hybrid"
OUT = ROOT / "data" / "lookup" / "redline-us-all.sqlite"
SCHEMA = """
CREATE TABLE meta (query TEXT PRIMARY KEY, rows TEXT);
CREATE TABLE volumes (key TEXT PRIMARY KEY, n INTEGER UNIQUE, about TEXT, cases BLOB) WITHOUT ROWID;
CREATE TABLE cases (id TEXT PRIMARY KEY, row TEXT) WITHOUT ROWID;
CREATE TABLE courts (id TEXT PRIMARY KEY, name TEXT) WITHOUT ROWID;
CREATE TABLE overrules (old TEXT, new TEXT, partial, topic);
CREATE TABLE stands (id TEXT PRIMARY KEY, rows TEXT) WITHOUT ROWID;
CREATE TABLE citations (text TEXT, "case" TEXT);
CREATE TABLE known (at INTEGER PRIMARY KEY, cited_by INTEGER);
CREATE VIRTUAL TABLE names USING fts5(name, content='', detail='none', columnsize=0, prefix='4');
"""


class _Noting:
    """The store, keeping the answer to each question about the store itself."""

    def __init__(self, store):
        self.store, self.kept = store, {}

    def query(self, query, params=None):
        rows = self.store.query(query, params)
        if not params:
            self.kept[query] = rows
        return rows


def build(source=STORE, out=OUT):
    t0, s, out = time.time(), Store(source), Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    work = out.with_suffix(".part")
    work.unlink(missing_ok=True)
    db = sqlite3.connect(work)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;" + SCHEMA)
    noting = _Noting(s)
    if store_shape(noting) != "hybrid":
        raise SystemExit(f"{source} is not a hybrid store. Its cases are nodes, and it is small enough to use as it is.")
    listed_volumes(noting), coverage(noting), common_words(noting), reporter_prefixes(noting)
    noting.query("MATCH (m:Meta) RETURN m AS meta")
    db.executemany("INSERT INTO meta VALUES (?, ?)", ((_flat(q), json.dumps(rows)) for q, rows in noting.kept.items()))
    cited_by = {r["id"]: r["n"] for r in s.query("MATCH (c:Case) WHERE c.cited_by > 0 RETURN c.id AS id, c.cited_by AS n")}
    n = cases = 0
    for abbr in [r["a"] for r in s.query("MATCH (r:Reporter) RETURN r.abbr AS a ORDER BY a")]:
        for r in s.query("MATCH (v:Volume {reporter: $r}) RETURN v ORDER BY v.vol", {"r": abbr}):
            x = r["v"]
            lists = {k: x.pop(k, None) for k in LISTS}
            x.pop("names_text", None)
            if len(lists["ids"] or []) >= SLOT:
                raise SystemExit(f"{x['key']} has too many cases for the name index")
            db.execute("INSERT INTO volumes VALUES (?, ?, ?, ?)", (x["key"], n, json.dumps({**x, "open_ended": lists["sure"] is not None}),
                                                                    zlib.compress(json.dumps(lists, separators=(",", ":")).encode(), 6)))
            db.executemany("INSERT INTO names (rowid, name) VALUES (?, ?)", ((n * SLOT + i, name or "") for i, name in enumerate(lists["names"] or [])))
            db.executemany("INSERT INTO known VALUES (?, ?)", ((n * SLOT + i, cited_by[c]) for i, c in enumerate(lists["ids"] or []) if c in cited_by))
            n, cases = n + 1, cases + len(lists["ids"] or [])
    print(f"  {n:,} volumes, {cases:,} cases ({time.time() - t0:.0f}s)", flush=True)
    db.executemany("INSERT INTO cases VALUES (?, ?)", ((r["c"]["id"], json.dumps(r["c"])) for r in s.query("MATCH (c:Case) RETURN c")))
    db.executemany("INSERT INTO courts VALUES (?, ?)", ((r["id"], r["name"]) for r in s.query("MATCH (k:Court) RETURN k.id AS id, k.name AS name")))
    overruled = s.query("MATCH (o:Case)-[r:OVERRULES]->(c:Case) RETURN c.id AS c, o.id AS o, r.partial AS p, r.topic AS t")
    db.executemany("INSERT INTO overrules VALUES (?, ?, ?, ?)", ((r["c"], r["o"], r["p"], r["t"]) for r in overruled))
    for r in s.query("MATCH (c:Case)-[:CITES]->(m:Case) WHERE m.status IS NOT NULL RETURN DISTINCT c.id AS id"):
        found = s.query(status.STANDS_ON, {"id": r["id"]})  # what a case relies on that was overruled later, worked out once
        if found:
            db.execute("INSERT INTO stands VALUES (?, ?)", (r["id"], json.dumps(found)))
    db.executemany("INSERT INTO citations VALUES (?, ?)", ((r["t"], r["c"]) for r in s.query("MATCH (x:Citation)-[:CITATION_OF]->(c:Case) RETURN x.text AS t, c.id AS c")))
    db.executescript("CREATE INDEX overruled ON overrules (old); CREATE INDEX overruling ON overrules (new); CREATE INDEX cited ON citations (text);"
                     "INSERT INTO names (names) VALUES ('optimize');")
    db.commit()
    db.execute("VACUUM")
    db.close()
    work.rename(out)
    print(f"  {out}: {out.stat().st_size / 1e6:,.0f} MB ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", default=STORE)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()
    build(a.store, a.out)
