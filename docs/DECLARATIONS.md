# Declarations

What Redline uses, what it was built with, and when the work was done.

## Relate

Redline was built on Relate until 2026-12-31, and now runs on SQLite. This table describes the last version on Relate, commit `89470cc`.

| Feature | Where |
|---|---|
| Embedded engine, Python package `relate-db` | `redline/store.py`, `ingest/build_store.py` |
| Directory store (Parquet): the core store committed to the repo; the all-cases store built by `make all-cases` | `data/redline-us/`, `data/packs/redline-us-all-hybrid/` |
| List properties on nodes (each volume's page map as parallel lists), read with `UNWIND range(...)` | `ingest/build_store.py` (hybrid pack), `redline/verify.py` |
| Full-text index on a node's list-derived text (`volume_names`), for repairs on the all-cases store | `ingest/build_store.py`, `redline/agent.py` |
| Read-only connections (the store's files are byte-identical after every test) | `redline/store.py`, `tests/test_store.py` |
| Cypher: `MATCH`, `OPTIONAL MATCH`, `UNWIND` bulk load, variable multi-hop paths, aggregation | `redline/verify.py`, `redline/status.py`, `redline/service.py` |
| Uniqueness constraints and a property index | `ingest/build_store.py` |
| Full-text index (`case_name`), queried with `db.index.fulltext.queryNodes` | `redline/service.py`, `redline/agent.py` |
| Full-text index on a relationship property (`cites_parenthetical` on `CITES`), queried with `db.index.fulltext.queryRelationships` | `redline/agent.py` (`find_authority`), `ingest/build_store.py` |
| Transactions on a read-only connection: writes staged, queried, refused at commit, rolled back | `redline/store.py` (`hypothetical`), `redline/agent.py` (`what_if`), `tests/test_agent.py` |
| One connection per thread, owned by a worker that serves the web app and the MCP server | `redline/store.py` |

## Third-party code and data

| Name | Use | Licence |
|---|---|---|
| eyecite, reporters-db (Free Law Project) | Finding citations in text; the list of real reporter series | BSD |
| FastAPI, Uvicorn | Web app and HTTP API | MIT / BSD |
| MCP Python SDK | MCP server (stdio and HTTP) | MIT |
| pytest, httpx | Tests | MIT / BSD |
| Docker, `python:3.12-slim` | The hosted demo (`Dockerfile`) | Apache 2.0 / PSF |
| rfc3161-client | Asking for and verifying the optional certificate timestamp (`redline/stamp.py`) | Apache-2.0 |
| DigiCert Trusted Root G4 (`redline/tsa-roots.pem`) | The public root certificate that timestamps are verified against | Public certificate, taken from certifi (MPL-2.0) |
| fpdf2 | Drawing the proof record PDF (`redline/record_pdf.py`) | LGPL-3.0 |
| pypdf | Reading the record back out of the PDF | BSD |
| IBM Plex Serif and Mono (`redline/fonts/`) | The type in the proof record PDF | SIL OFL 1.1 |
| python-docx | Reading and writing Word files for the redlined output (`redline/markup.py`) | MIT |
| Caddy (`caddy:2` image) | HTTPS in front of the hosted demo (`scripts/deploy_oracle.sh`) | Apache 2.0 |
| AI Hallucination Cases database, Damien Charlotin | Citations courts found fabricated (`bench/wild.py`, `/replay`) | CC BY 4.0 |
| Caselaw Access Project, Harvard Law School Library | Every case, page range and citation in the store: 40,622 volumes in 401 reporters (387 used) | Released without restriction |
| CourtListener bulk data, Free Law Project (release 2026-09-30) | Cases, dates, courts, page numbers and citations since 2020, and all of F. Supp. 3d and F.4th (`ingest/courtlistener.py`). Page maps derived from it are in `data/modern/`; no opinion text is stored | Free of known copyright restrictions (Public Domain Mark) |
| Wikipedia, *List of overruled United States Supreme Court decisions* | The 144 overrulings in the graph; 18,742 more overruled cases come from the opinions in the Caselaw Access Project | CC BY-SA 4.0 |
| Fowler & Jeon, *The Authority of Supreme Court Precedent* (2008) | Method only: HITS authority scores, implemented in `ingest/build_store.py` | — |
| LePhantomCite (Princeton, 2026) | Benchmark data, downloaded by `make bench`, not redistributed | See the dataset |

No code was copied from other hackathon entries. Some ideas were, and are credited here:

| Idea | From | In Redline |
|---|---|---|
| Agent experiment arms: plain / "be careful" warning / tool | [Precedent](https://github.com/ZNLong2203/precedent) | `bench/agent_experiment.py` |
| A what-if inside a transaction that is rolled back | Precedent, [Blind Flange](https://github.com/loksai-codes/blind-flange) | `what_if_overruled` |
| A suggested fix with each finding | Precedent (`fix-status`), [memory-pr](https://github.com/himanshu748/memory-pr) (one-click fixes) | repairs for fabricated citations |
| Time travel as a filter, not a copy | [Prometheus](https://github.com/Rishikoli/prometheus) | `as_of` |
| Co-citation normalised by Salton's cosine | [PaperGraph](https://github.com/Kevin29Johnson/PaperGraph) | `related_authority` |
| Replaying real incidents, case by case | [WAKE](https://github.com/derealt/wake) | `/replay` |
| An independent implementation checked against the queries; mutation tests | Blind Flange, Prometheus, WAKE | `bench/crosscheck.py`, `bench/mutations.py` |
| A contradiction headline with a before/after split | memory-pr | the landing page |

## Contributed back

| What | Where |
|---|---|
| A Relate query-planner slowdown, bisected from real data, with a self-contained repro (1.1.0, 1.4.0 and 1.5.0) | [relatedb/relate#1163](https://github.com/relatedb/relate/issues/1163), `bench/relate_repro/` |

## AI tools

- **Claude Code** (Anthropic) wrote most of the code, tests and documentation, working with the
  team, which reviewed and directed the work.
- **Claude Sonnet**, run through the `claude` CLI, is the *subject* of the agent experiment
  (`bench/agent_experiment.py`): it drafts the briefs that are scored. It also serves as the blinded
  judge in the packet experiment. Every prompt and answer is committed under `bench/results/agent/`.
- **Antigravity** (Google), with Gemini and Claude Sonnet models, ran delegated tasks from written
  briefs: the federal and all-CAP downloads, the brute-force baseline, the store-shape bake-off and
  hybrid store, the per-reporter false-alarm benchmarks, the Word markup and the browser extension.
  Claude Code wrote the briefs, reviewed every result before it was merged, and reran the gates.
- **Claude Design** (Anthropic) produced the web UI redesigns (pull requests #1 and #4).
- No language model decides a Redline verdict. Verdicts are database queries only.

## When the work was done

<!-- Team: confirm these dates against the hackathon window before submitting. -->
- 2026-11-17: first commit, *v_0 with Relate integration*.
- 2026-11-19 to 11-22: agent experiment and knowledge probe, declarations, CI, Claude Code setup
  (`.mcp.json`, `cite-check` skill), stricter "caution" rule (reliance, not a passing mention).
- 2026-11-26 to 11-27: agent tools (`find_authority`, repairs, `what_if_overruled`,
  `related_authority`, `as_of`), arm D of the agent experiment, landing page, checker at `/app`,
  sanctions replay, Dockerfile, independent cross-check and mutation tests.
- 2026-11-28 to 11-30: scaling. A brute-force baseline, the lean store (3.1× less memory, proved
  identical), the planner slowdown bisected, every CAP reporter downloaded, the hybrid store for all
  6,585,543 cases.
- 2026-12-01 to 12-03: Relate issue #1163 filed; fabrication proofs for 8 more reporters after
  per-reporter false-alarm tests; Word markup, Redline Lens, Connect-AI guide, full sanctions replay
  (83 of 285 filings), raw-data cross-check, final UI.
