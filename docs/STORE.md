# How every published US case fits on a small server

Both stores are single SQLite files with the same tables (`ingest/store_file.py` lists them). Redline opens them read-only and reads
from disk only the rows a question needs.

| All 6,707,717 cases | Before, on Relate | Now, on SQLite |
|---|---:|---:|
| Memory to check briefs | about 6 GB | 128 MB |
| Memory of the whole server, research included | about 7.6 GB | 162 MB (321 MB at the peak of a what-if) |
| Time per citation when 8 in 10 are altered, so Redline also looks for a typing slip | 29 ms | 5 ms |
| First answer after starting | 47 s | 0.2 s |
| Finding authority for a proposition | 2.1 s | 0.02 s |
| Size on disk | 640 MB | 1,291 MB |
| Build from the raw data | 17 min | 4 min |

Measured on one machine with 4 processors and 16 GB of memory on 2026-12-31. The time per citation is on the core store. The brief-check rows are 10,000 citations in one process, and the server row is
`redline serve` after a brief check, an authority search and a what-if.

## What was compared before the old store was dropped

| Question | Compared | Result |
|---|---|---|
| Verdict, status, reason and evidence, core store | 10,000 citations, 8,000 of them altered | 0 verdicts differ; 13 answers gain a link to the opinion |
| The same on the all-cases store | the same 10,000 | 0 verdicts differ; the same 13 gain a link |
| Verdicts on citations from real opinions (with the first SQLite version) | 20,261 | 0 differ |
| Every case, page and edge into an overruled case, against the raw court data | 6,585,520 cases, 121,373 edges | 0 differences (`bench/crosscheck_raw.py`) |
| Which case owns a page, and what a case rests on, by a second implementation | 551,521 pages, 19,493 cases | 0 disagreements (`bench/crosscheck.py`) |
| What-if | 22 cases | the same |
| Finding authority | 200 propositions | the same first case in 196; 96% of all cases listed are the same |
| Related cases | 200 | the same set in 198 |
| Suggested repairs | 150 | the same in 149; the other differs in order |

Search ranks text a little differently in the two databases, which is why finding authority is not identical.

[SCALING_RELATE.md](SCALING_RELATE.md) is the history: how the same data was first made to fit in a graph database.
