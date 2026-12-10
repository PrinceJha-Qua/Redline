# Filed as relatedb/relate#1163 (https://github.com/relatedb/relate/issues/1163)

## Summary

In a 2-hop pattern anchored by a unique property constraint on the start node:

```cypher
MATCH (c:Case {id: $id})-[r:CITES]->(m:Case)<-[o:OVERRULES]-(by:Case)
WHERE m.status IS NOT NULL AND by.year >= c.year AND by.id <> c.id
RETURN m.id AS m, by.id AS by ORDER BY m, by
```

once **a single node** in the graph reaches **256** outgoing `[:CITES]` relationships (`>= 256`), every `$id` lookup, including nodes with 0 outgoing relationships, takes time that grows with the number of `:Case` nodes (`15–19 ms` at 50k nodes, `150–158 ms` at 450k nodes). The same slowdown happens even with no `WHERE` clause (`13.27 ms` vs `0.08 ms` at 50k nodes on 1.4.0).

Splitting the exact same query at a `WITH` boundary keeps it at `~0.1 ms` at every size (up to **1,739×** faster on 1.5.0) with identical rows.

`relate-db` **1.1.0**, **1.4.0** and **1.5.0** are all affected.

## Trigger threshold (bisected from real data and verified synthetically)

- With `142` `OVERRULES` edges and `50,000` `:Case` nodes:
  - `1` node with out-degree **`255`**: `0.20 ms` (1.1.0) / `0.10 ms` (1.4.0)
  - `1` node with out-degree **`256`**: `15.80 ms` (1.1.0) / `13.31 ms` (1.4.0)
  - `50` nodes with out-degree `200` (`10,000` edges total): `0.08 ms` (fast)
- A lookup on a `:Case` with **0 outgoing edges** is just as slow (186.78 ms on a 445,773-node real citation graph), while a nonexistent `$id` returns in 0.23 ms. So the cost is paid after the start node is found, and it grows with the size of the graph, not with the start node's degree.
- We have not inspected the planner. The threshold above is what we measured; the mechanism is for you to judge.
- Previous synthetic tests with uniform degree `10` never crossed `256`, whereas real legal citation graphs contain opinions citing up to `346` cases.

## Setup

```bash
pip install relate-db   # tested on 1.1.0 and 1.4.0 (Python 3.12, Linux x86_64)
python bench/relate_repro/stands_on_plan.py
```

## Measured timings (three sizes)

### `relate-db` 1.1.0

| cases | CITES | OVERRULES | single `MATCH` (ms) | staged `WITH` (ms) | speedup | same rows |
|---|---|---|---|---|---|---|
| 50,000 | 100,298 | 142 | 18.52 | 0.15 | 127× | True |
| 200,000 | 400,298 | 142 | 71.22 | 0.14 | 524× | True |
| 450,000 | 900,298 | 142 | 158.40 | 0.12 | 1,287× | True |

### `relate-db` 1.5.0

| cases | CITES | OVERRULES | single `MATCH` (ms) | staged `WITH` (ms) | speedup | same rows |
|---|---|---|---|---|---|---|
| 50,000 | 100,298 | 142 | 19.48 | 0.08 | 231× | True |
| 200,000 | 400,298 | 142 | 72.79 | 0.06 | 1,219× | True |
| 450,000 | 900,298 | 142 | 160.00 | 0.09 | 1,739× | True |

### `relate-db` 1.4.0

| cases | CITES | OVERRULES | single `MATCH` (ms) | staged `WITH` (ms) | speedup | same rows |
|---|---|---|---|---|---|---|
| 50,000 | 100,298 | 142 | 18.94 | 0.07 | 261× | True |
| 200,000 | 400,298 | 142 | 66.79 | 0.08 | 799× | True |
| 450,000 | 900,298 | 142 | 149.56 | 0.10 | 1,478× | True |

## Self-contained reproduction script

```python
import random, shutil, statistics, tempfile, time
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


print(f"relate-db {relate.__version__}")
print(f"{'cases':>9} {'CITES':>10} {'single MATCH (ms)':>18} {'staged (ms)':>12} {'speedup':>9}  same rows")
for n in (50_000, 200_000, 450_000):
    tmp, db, n_edges = build(n)
    try:
        ids = ["C0"] + [f"C{i}" for i in random.Random(1).sample(range(1, n), 19)]
        same = all(db.execute(SINGLE, {"id": i}).fetchall() == db.execute(STAGED, {"id": i}).fetchall() for i in ids)
        s_ms, st_ms = p50(db, SINGLE, ids), p50(db, STAGED, ids)
        print(f"{n:>9,} {n_edges:>10,} {s_ms:>18.2f} {st_ms:>12.2f} {s_ms / st_ms:>8.0f}x  {same}")
    finally:
        db.close()
        shutil.rmtree(tmp, ignore_errors=True)
```

## Workaround

Split the two hops across an explicit `WITH` boundary so the planner completes the indexed first hop before expanding `OVERRULES`:

```cypher
MATCH (c:Case {id: $id})-[r:CITES]->(m:Case)
WHERE m.status IS NOT NULL
WITH c, r, m
MATCH (m)<-[o:OVERRULES]-(by:Case)
WHERE by.year >= c.year AND by.id <> c.id
RETURN m.id AS m, by.id AS by ORDER BY m, by
```

---
Found while building [Redline](https://github.com/PrinceJha-Qua/Redline), a citation checker for US case law on Relate, where this query decides whether a cited case relies on overruled precedent. We work around it with the staged form; thank you for Relate.
