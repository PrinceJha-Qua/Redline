# Scaling Relate to every published US case

> **History.** Redline moved to SQLite on 2026-12-31 ([STORE.md](STORE.md)). This page describes the store before that, and the
> commands in it work at commit `89470cc`.

Redline started with 170,651 cases (U.S. Reports and F.3d). It now serves **6,585,543 cases from 387
federal and state reporters** in one Relate store:
- about **6.1 GB of RAM**
- **1.1 ms** per citation at the 95th percentile, the same as at 445,773 cases
- **630 MB** on disk

In December 2026 the volumes since 2020 brought it to 6,707,717 cases and 390 reporters, in 640 MB on disk and
the same 6.1 GB of RAM. The measurements below are of the store before that.

This is how we got there, with every number measured and the command that produced it. The short
version: keep the graph where there are relationships, keep compact lists where there are none, and
prove that the answers did not change.

## 1. What a verdict actually reads

| verdict | reads |
|---|---|
| FABRICATED / VERIFIED | which case owns page P of volume V, and its name: a lookup, no edges walked |
| overruled | OVERRULES edges into the case |
| caution | CITES edges from the case **into an overruled case** |

On U.S. + F.3d + F.2d (445,773 cases, 5,275,075 CITES edges), only **36,535 CITES edges (0.7%)** point
into an overruled case, and only **13%** of cases are ever walked by a graph query. Everything else is
answered by page ownership.

## 2. Where Relate's memory goes

Relate's query engine keeps the graph in memory. We measured steady-state RSS on synthetic stores of
200,000 cases, then checked the model against the real stores:

| unit | RSS |
|---|---|
| empty Relate process | 30 MB |
| a node, with its unique-id index | about 750 B |
| each further property | about 100 B, plus the string |
| a relationship | about 245 B |
| each relationship property | about 100 B |
| **a case kept as entries in its Volume node's lists** | **about 375 B in all** |

The model predicted the brute-force store at 3.0 GB; it measured 2.97 GB. So **node count, not edge
count, sets the floor**: 6.9 million cases as nodes cannot fit in 16 GB, however few edges they have.

## 3. The bake-off (same 445,773 cases, `bench/scale_compare.py`)

| store | what changes | RSS | build | build peak | open | check p95 | answers vs brute |
|---|---|---|---|---|---|---|---|
| brute | everything: 5.3 M CITES, HITS scores | 3,583 MB | 11.7 min | 7.5 GB | 16.0 s | 1.1 ms | reference |
| lean | CITES only into overruled cases, no DECIDED_BY, word list precomputed | 1,157 MB | 3.2 min | 3.5 GB | 4.8 s | 1.0 ms | **0 differences** in 1,503,903 |
| lean-diet | lean, minus properties no verdict reads | 951 MB | 2.9 min | 3.3 GB | 3.9 s | 0.9 ms | 0 differences |
| lean-novolume | lean-diet, case→volume as a property instead of an edge | 1,068 MB | 2.7 min | 3.4 GB | 4.5 s | 1.3 ms | 0 differences |
| **hybrid** | **Case nodes only for walked cases; every other case lives in its Volume's lists** | **684 MB** | **2.6 min** | **1.2 GB** | **2.4 s** | **1.1 ms** | **0 differences** in 1,506,331 |

`lean-novolume` used *more* memory than `lean-diet`. A string property plus an index on 445,773
nodes costs more than the CONTAINS edges it replaced. Measure, do not assume.

For all of CAP, the hybrid store measured **6.1 GB**, against a linear projection of 9.8 GB. Only
125,886 of 6,585,543 cases (1.9%) need to be nodes.

## 4. Proving the answers did not change

`bench/equivalence.py` compares two stores answer by answer, in full (reason text, caution chains,
mentions), not just the verdict label:

| compared | count |
|---|---|
| page lookups: every first and last page, plus 40 random pages per volume | 609,107 |
| `status_of` for every case, with no date and as of 1995 | 891,546 |
| whole-brief checks: 288 agent-written briefs × 2 dates, plus 86 replay citations | 662 |
| repairs (did-you-mean) | 78, 100% agreement |

- **Lean against brute:** 0 differences.
- **Hybrid against lean:** 0 differences.
- **Negative control:** the same harness, pointed at two stores that really differ, reports 365,458 differences. So the zero is meaningful.

At full scale there is no brute-force store to compare against. There, the all-cases store is
cross-checked against the raw CAP files directly: `bench/crosscheck_raw.py`.

## 5. A query-planner cliff, reported upstream

At 445,773 cases, this caution query went from **0.2 ms to 274 ms**:

```cypher
MATCH (c:Case {id: $id})-[r:CITES]->(m:Case)<-[o:OVERRULES]-(by:Case)
WHERE m.status IS NOT NULL AND by.year >= c.year AND by.id <> c.id
```

- **Cause:** we bisected it down from the real citation graph. It appears once **any single node has 256 or more outgoing CITES edges**. Real opinions cite up to 346 cases.
- **Size of the effect:** the time then grows with the whole graph, even for a start node with no edges.
- **Workaround:** splitting the pattern at `WITH` gives identical rows in 0.1 ms.
- **Versions:** present in relate-db 1.1.0, 1.4.0 and 1.5.0 (up to 1,739× slower).
- **Reported:** with a self-contained repro, as [relatedb/relate#1163](https://github.com/relatedb/relate/issues/1163).

We also checked the obvious knob: `RELATE_PATTERN_ENGINE` (`auto`, `nfa`, `walk`) changes nothing (204–209 ms on all three). It is the plan's shape.

## 6. Other things we learned

- **A 256 MB commit cap.** Relate refuses any single commit whose write-log record exceeds 256 MB. Deleting millions of edges in one statement hits it; batch with `CALL { … } IN TRANSACTIONS` or from the client.
- **Order buffered writes.** Our streaming builder first flushed edges before the nodes they `MATCH`ed, and silently dropped 53,080 of 121,373 caution edges: `MATCH` on a missing node yields no row, not an error. Flush nodes before edges, and count what you wrote.
- **Pin your Relate version for stored data.** relate-db 1.5.0 refuses to open stores written before its lock-file rename (`.cypherlite.*` → `.relate.*`) until they are opened writable once. Redline pins 1.1.0, the version every benchmark ran on.
- **Read-only transactions are a feature.** On a read-only connection, Relate accepts writes inside a transaction, answers queries against them and refuses to commit. `what_if_overruled` overrules a case hypothetically on the shared store, and the store's files stay byte-for-byte unchanged.

## 7. The same answers from a file

Checking a brief asks the all-cases store about a dozen kinds of question, and each is about one volume or one case. None of them
walks the graph further than one step. So the answers can sit in a file on disk. `make lookup` reads them out of the Relate store
into one SQLite file, and `redline/lookup.py` answers the same Cypher texts from it, with the same rows. It refuses every other query.

| | all-cases store in Relate | lookup file |
|---|---|---|
| on disk | 640 MB | 575 MB |
| memory to check briefs | 6 to 8 GB | 150 to 240 MB |
| until the first answer | 47 s | 0.2 s |
| each citation, with its whole proof record | 16 ms | 1.5 ms |

**Every verdict is the same.** `bench/sqlite_store.py` compared the whole proof record of 10,000 citations (2,000 as courts
wrote them, 8,000 with the page, volume or name changed): verdict, reason, status, page map and the rows of every query. None differ. Another
20,261 citations as courts wrote them gave the same result.
The tests for the hybrid store run on both, and one test asks both every question.

**One thing differs on purpose:** the search for a real case with the same name, which suggests a repair. Relate looks in the 300
volumes that fit best, and the file looks in all of them. So the file can suggest a repair where Relate had none, or a better-known one.

**Relate stays** where the graph does the work: building the data, find-authority, related cases, what-if and your own Cypher.
Those use the core store (`data/redline-us`), which opens at the first such question, or when a case's page is opened, and takes the
server to about 1.6 GB.

## Reproduce

```bash
make all-cases        # download all CAP metadata (3.4 GB gzipped), build the store (about 17 min), cross-check it
python bench/scale_compare.py data/packs/redline-us-all-hybrid
python bench/equivalence.py data/packs/redline-federal-lean data/packs/redline-federal-hybrid
make lookup           # the all-cases store as one SQLite file; bench/sqlite_store.py compares the two
python bench/relate_repro/stands_on_plan.py             # the planner cliff, no data needed
```
