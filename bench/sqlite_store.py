"""Would the case lookup be better off in SQLite than in the graph? Same questions, both stores, compared answer by answer.

    python bench/sqlite_store.py build   data/packs/redline-us-all-hybrid data/sqlite-store.sqlite
    python bench/sqlite_store.py answer  STORE CITES OUT    # STORE is a graph folder or the .sqlite file; one process each
    python bench/sqlite_store.py compare OUT_A OUT_B

It answers the queries that checking a brief runs, and no others: search, the citation graph and what-if stay in Relate.
Nothing in redline/ uses it. CITES is a gzipped JSON list of citations, as bench/coverage.py --cites writes it.
"""
import gzip
import json
import os
import resource
import sqlite3
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["REDLINE_DIRECTORY"] = "none"  # the main lookup alone
from redline import status, verify as v  # noqa: E402
from redline.store import Store, log_query  # noqa: E402

LISTS = ("starts", "ends", "ids", "names", "titles", "courts", "years", "clusters", "attested", "sure")
CASE = ("id", "name", "title", "cite", "court", "year", "first_page", "last_page", "stub", "status")


def build(source, out):
    t0, s = time.time(), Store(source)
    Path(out).unlink(missing_ok=True)
    db = sqlite3.connect(out)
    db.executescript("""PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE meta (query TEXT PRIMARY KEY, rows TEXT);
        CREATE TABLE volumes (key TEXT PRIMARY KEY, about TEXT, cases BLOB) WITHOUT ROWID;
        CREATE TABLE cases (id TEXT PRIMARY KEY, vkey TEXT, row TEXT) WITHOUT ROWID;
        CREATE TABLE overrules (old TEXT, new TEXT, partial, topic);
        CREATE TABLE stands (id TEXT PRIMARY KEY, rows TEXT) WITHOUT ROWID;
        CREATE TABLE citations (text TEXT, "case" TEXT);""")
    for q in ("MATCH (m:Meta) RETURN m.shape AS shape", "MATCH (m:Meta) RETURN m.common_words AS w", "MATCH (r:Reporter) RETURN r.abbr AS abbr, r.prefix AS prefix"):
        db.execute("INSERT INTO meta VALUES (?, ?)", (q, json.dumps(s.query(q))))
    db.execute("INSERT INTO meta VALUES ('coverage', ?)", (json.dumps(list(v.coverage(s).values())),))
    for abbr in [r["a"] for r in s.query("MATCH (r:Reporter) RETURN r.abbr AS a")]:
        for r in s.query("MATCH (v:Volume {reporter: $r}) RETURN v", {"r": abbr}):
            x = r["v"]
            lists = {k: x.pop(k, None) for k in LISTS}
            has_sure = lists["sure"] is not None
            for k in ("names_text", "dates"):
                x.pop(k, None)
            db.execute("INSERT INTO volumes VALUES (?, ?, ?)", (x["key"], json.dumps({**x, "open_ended": has_sure}),
                                                                 zlib.compress(json.dumps(lists, separators=(",", ":")).encode(), 6)))
    rows = s.query(f"MATCH (c:Case) RETURN {', '.join(f'c.{k} AS {k}' for k in CASE)}")
    db.executemany("INSERT INTO cases VALUES (?, ?, ?)", ((r["id"], ":".join(r["id"].split(":")[:2]), json.dumps(r)) for r in rows))
    overruled = s.query("MATCH (o:Case)-[r:OVERRULES]->(c:Case) RETURN c.id AS c, o.id AS o, r.partial AS p, r.topic AS t")
    db.executemany("INSERT INTO overrules VALUES (?, ?, ?, ?)", ((r["c"], r["o"], r["p"], r["t"]) for r in overruled))
    citing = s.query("MATCH (c:Case)-[:CITES]->(m:Case) WHERE m.status IS NOT NULL RETURN DISTINCT c.id AS id")
    for r in citing:  # what a case relies on that was later overruled: kept as rows, worked out once
        found = s.query(status.STANDS_ON, {"id": r["id"]})
        if found:
            db.execute("INSERT INTO stands VALUES (?, ?)", (r["id"], json.dumps(found)))
    db.executemany("INSERT INTO citations VALUES (?, ?)", ((r["t"], r["c"]) for r in s.query("MATCH (x:Citation)-[:CITATION_OF]->(c:Case) RETURN x.text AS t, c.id AS c")))
    db.executescript("CREATE INDEX a ON overrules (old); CREATE INDEX b ON citations (text);")
    db.commit()
    print(f"{Path(out).stat().st_size / 1e6:,.0f} MB in {time.time() - t0:.0f}s")


class SqliteStore:
    """Answers the store's queries from SQLite. It knows each query by its text and refuses any it was not written for."""

    def __init__(self, path):
        self.db = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True)
        self.answers = {
            v._VOLUME: self.volume, v._AT_PAGE_HYBRID: self.at_page, v._BY_ID: self.case, v._BY_ID_HYBRID: self.case_in_volume,
            v._PARALLEL: self.parallel, v._NAMED_IN_VOLUME_PAGES_HYBRID: self.named_pages, v._NAMED_IN_VOLUME_HYBRID: self.named,
            v._SPANS["hybrid"]: self.spans,
            status._OVERRULED_BY: self.overruled_by, status.STANDS_ON: self.stands_on,
            "MATCH (v:Volume) WHERE v.sure IS NOT NULL RETURN v.key AS key":
                lambda: [{"key": k} for k, a in self.db.execute("SELECT key, about FROM volumes") if json.loads(a)["open_ended"]]}

    def query(self, query, params=None):
        meta = self.db.execute("SELECT rows FROM meta WHERE query = ?", (query,)).fetchone()
        if meta:
            rows = json.loads(meta[0])
        elif query.startswith("MATCH (r:Reporter) RETURN r.abbr AS abbr, r.name"):
            rows = json.loads(self.db.execute("SELECT rows FROM meta WHERE query = 'coverage'").fetchone()[0])
        else:
            rows = self.answers[query](**(params or {}))
        log_query(query, params, rows)
        return rows

    def _lists(self, key):
        r = self.db.execute("SELECT about, cases FROM volumes WHERE key = ?", (key,)).fetchone()
        return (json.loads(r[0]), json.loads(zlib.decompress(r[1]))) if r else ({}, {})

    @staticmethod
    def _listed(about, x, i):
        def at(k):
            return x[k][i] if x[k] else None
        cluster = at("clusters")
        return {"id": at("ids"), "name": at("names"), "title": at("titles") or None, "cite": f"{about['vol']} {about['reporter']} {x['starts'][i]}",
                "court": at("courts"), "year": at("years"), "first_page": x["starts"][i], "last_page": x["ends"][i], "stub": None,
                "cluster": cluster if cluster and cluster > 0 else None, "attested": at("attested") if cluster == 0 else None, "sure_last": at("sure")}

    def volume(self, key):
        r = self.db.execute("SELECT about FROM volumes WHERE key = ?", (key,)).fetchone()
        a = json.loads(r[0]) if r else None
        return [{k: a.get(k) for k in ("last_page", "cases", "order_pages", "cited_starts", "complete", "proves", "audit_ok", "open_ended")}] if a else []

    def spans(self, key):
        x = self._lists(key)[1]
        return [{"a": a, "b": b} for a, b in zip(x.get("starts") or [], x.get("ends") or [])]

    def at_page(self, key, page):
        a, x = self._lists(key)
        found = [self._listed(a, x, i) for i, (s, e) in enumerate(zip(x.get("starts") or [], x.get("ends") or [])) if s <= page <= e]
        return sorted(sorted(found, key=lambda r: r["id"]), key=lambda r: -r["first_page"])

    def case_in_volume(self, vkey, id):
        a, x = self._lists(vkey)
        return [self._listed(a, x, i) for i, c in enumerate(x.get("ids") or []) if c == id]

    def _case(self, id):
        return json.loads(self.db.execute("SELECT row FROM cases WHERE id = ?", (id,)).fetchone()[0])

    def case(self, id):
        r = self.db.execute("SELECT row FROM cases WHERE id = ?", (id,)).fetchone()
        return [{k: x for k, x in json.loads(r[0]).items() if k != "status"}] if r else []

    def parallel(self, text):
        return [self.case(c)[0] for (c,) in self.db.execute('SELECT "case" FROM citations WHERE text = ?', (text,))]

    def named_pages(self, key, word, limit=10, fields=("name", "title", "cite", "first_page", "last_page")):
        a, x = self._lists(key)
        found = [self._listed(a, x, i) for i, n in enumerate(x.get("names") or []) if word in (n or "").lower()]
        return [{k: r[k] for k in fields} for r in sorted(found, key=lambda r: (r["first_page"], r["name"]))[:limit]]

    def named(self, key, word):
        return self.named_pages(key, word, 3, ("name", "cite"))

    def overruled_by(self, id):
        rows = [{**{k: self._case(o)[k] for k in ("id", "name", "cite", "year")}, "partial": p if p is None else bool(p), "topic": t}
                for o, p, t in self.db.execute("SELECT new, partial, topic FROM overrules WHERE old = ?", (id,))]
        return sorted(rows, key=lambda r: r["year"])

    def stands_on(self, id):
        r = self.db.execute("SELECT rows FROM stands WHERE id = ?", (id,)).fetchone()
        return json.loads(r[0]) if r else []


def answer(path, cites, out):
    t0 = time.time()
    s = SqliteStore(path) if path.endswith(".sqlite") else Store(path)
    rows = json.loads(gzip.open(cites, "rt").read())
    v.verify(s, rows[0])
    opened, t0 = time.time() - t0, time.time()
    with gzip.open(out, "wt", compresslevel=1) as f:
        for c in rows:
            f.write(json.dumps(v.verify(s, c), sort_keys=True, default=str) + "\n")
    spent = time.time() - t0
    print(json.dumps({"store": path, "citations": len(rows), "first_answer_s": round(opened, 2), "ms_each": round(1000 * spent / len(rows), 2),
                      "peak_memory_mb": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024}))


def compare(a, b):
    n, differ, shown = 0, 0, 0
    with gzip.open(a, "rt") as fa, gzip.open(b, "rt") as fb:
        for x, y in zip(fa, fb, strict=True):
            n += 1
            if x != y:
                differ += 1
                if shown < 5:
                    shown += 1
                    x, y = json.loads(x), json.loads(y)
                    print({k: (x.get(k), y.get(k)) for k in {*x, *y} if x.get(k) != y.get(k)})
    print(f"{n:,} full answers compared, {differ:,} differ")


if __name__ == "__main__":
    {"build": build, "answer": answer, "compare": compare}[sys.argv[1]](*sys.argv[2:])
