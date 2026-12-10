"""Relate: a bound start node, an expand, then a far node with an inline property test and a second
expand. As one MATCH, the time grows linearly with total nodes once any node has >= 256 outgoing
relationships of the first edge type. Split at a WITH, it stays constant (~0.1 ms), with identical
rows.

Self-contained: pip install relate-db && python stands_on_plan.py

Shape (from a legal citation graph: does this case cite a case that was later overruled?):
    MATCH (c:Case {id: $id})-[:CITES]->(m:Case)<-[:OVERRULES]-(by:Case)
    WHERE m.status IS NOT NULL AND by.year >= c.year
"""
import random
import shutil
import statistics
import tempfile
import time

import relate

SINGLE = """MATCH (c:Case {id: $id})-[r:CITES]->(m:Case)<-[o:OVERRULES]-(by:Case)
WHERE m.status IS NOT NULL AND by.year >= c.year AND by.id <> c.id
RETURN m.id AS m, by.id AS by ORDER BY m, by"""
STAGED = """MATCH (c:Case {id: $id})-[r:CITES]->(m:Case)
WHERE m.status IS NOT NULL
WITH c, r, m
MATCH (m)<-[o:OVERRULES]-(by:Case)
WHERE by.year >= c.year AND by.id <> c.id
RETURN m.id AS m, by.id AS by ORDER BY m, by"""


def build(n_cases, cites_per_case=2, hub_deg=300, n_overruled=142, share_into_overruled=0.01, seed=0):
    # One high-citation node (out-degree >= 256; real case law reaches 346) flips the query plan
    # for every lookup in the store—even cases with 0 or 2 outgoing edges—to an O(|Case|) scan.
    rnd = random.Random(seed)
    tmp = tempfile.mkdtemp(prefix="relate_repro_")
    path = tmp + "/g"
    db = relate.connect(path)
    db.execute("CREATE CONSTRAINT case_id IF NOT EXISTS FOR (c:Case) REQUIRE c.id IS UNIQUE")
    db.execute("CREATE INDEX case_status IF NOT EXISTS FOR (c:Case) ON (c.status)")
    overruled = set(rnd.sample(range(1, n_cases), n_overruled))
    for i in range(0, n_cases, 20_000):
        rows = [{"id": f"C{j}", "year": 1900 + j % 120, **({"status": "overruled"} if j in overruled else {})}
                for j in range(i, min(i + 20_000, n_cases))]
        db.execute("UNWIND $rows AS r CREATE (c:Case) SET c = r", {"rows": rows})
    targets = sorted(overruled)
    edges = [{"a": "C0", "b": f"C{targets[j] if j < 5 else (n_overruled + j)}"} for j in range(hub_deg)]
    for a in range(1, n_cases):
        for _ in range(cites_per_case):
            b = rnd.choice(targets) if rnd.random() < share_into_overruled else rnd.randrange(n_cases)
            edges.append({"a": f"C{a}", "b": f"C{b}"})
    for i in range(0, len(edges), 50_000):
        db.execute("UNWIND $rows AS r MATCH (a:Case {id: r.a}), (b:Case {id: r.b}) CREATE (a)-[:CITES]->(b)",
                   {"rows": edges[i:i + 50_000]})
    ov = [{"a": f"C{rnd.randrange(1, n_cases)}", "b": f"C{t}"} for t in targets]
    db.execute("UNWIND $rows AS r MATCH (a:Case {id: r.a}), (b:Case {id: r.b}) CREATE (a)-[:OVERRULES]->(b)", {"rows": ov})
    db.close()
    return tmp, relate.connect(path, read_only=True), len(edges)


def p50(db, q, ids, runs=5):
    times = []
    for _ in range(runs):
        t = time.perf_counter()
        for i in ids:
            db.execute(q, {"id": i}).fetchall()
        times.append((time.perf_counter() - t) / len(ids) * 1000)
    return statistics.median(times)


if __name__ == "__main__":
    print(f"relate-db {relate.__version__}")
    print(f"{'cases':>9} {'CITES':>10} {'single MATCH (ms)':>18} {'staged (ms)':>12} {'speedup':>9}  same rows")
    for n in (50_000, 200_000, 450_000):
        tmp, db, n_edges = build(n)
        try:
            ids = ["C0"] + [f"C{i}" for i in random.Random(1).sample(range(1, n), 19)]
            same = all(db.execute(SINGLE, {"id": i}).fetchall() == db.execute(STAGED, {"id": i}).fetchall() for i in ids)
            s_ms = p50(db, SINGLE, ids)
            st_ms = p50(db, STAGED, ids)
            print(f"{n:>9,} {n_edges:>10,} {s_ms:>18.2f} {st_ms:>12.2f} {s_ms / st_ms:>8.0f}x  {same}", flush=True)
        finally:
            db.close()
            shutil.rmtree(tmp, ignore_errors=True)
