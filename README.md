<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/banner-dark.png">
    <img src="docs/img/banner.png" alt="Redline: check every citation before the court does. Built on Relate by Neo4j. A fabricated citation, 925 F.3d 1339, is proved fake: page 1339 of that volume is inside J.D. v. Azar." width="100%">
  </picture>
</p>

<div align="center">

# Redline

**Don't just flag a fake citation. Prove it.**

[![tests](https://github.com/PrinceJha-Qua/Redline/actions/workflows/ci.yml/badge.svg)](https://github.com/PrinceJha-Qua/Redline/actions/workflows/ci.yml)
![Relate](https://img.shields.io/badge/graph-Relate%20by%20Neo4j-0f7c6b)
![cases](https://img.shields.io/badge/cases-6%2C585%2C543-c0392b)
![benchmark](https://img.shields.io/badge/planted%20fakes%20stopped-99.6%25%20of%201%2C155%2C000-2e7d32)
![tests](https://img.shields.io/badge/tests-827-555)
![licence](https://img.shields.io/badge/licence-MIT-555)

**[Live demo](https://20-2-209-174.sslip.io)** · **[How it scales on Relate](docs/SCALING_RELATE.md)** · **[Connect your AI](docs/CONNECT_AI.md)** · **[Proof records](docs/RECORD.md)** · **[Certificates](docs/CERTIFICATE.md)** · **[Privacy](docs/PRIVACY.md)** · **[Benchmarks](docs/BENCHMARK.md)** · **[Relate issue #1163](https://github.com/relatedb/relate/issues/1163)**

</div>

Redline reads a legal brief and checks every case citation against **6,707,717 published US cases**
from 390 federal and state reporters, held in one [Relate](https://github.com/relatedb/relate) graph.
When a citation is **fabricated**, it shows the **real case printed on the cited page**, and writes a
**[proof record](docs/RECORD.md)** that a court, a colleague or opposing counsel can **run again**. It also flags
cases that are **overruled** or **rest on overruled law**, in about a millisecond each, on your own machine.

> **Brief → citations (eyecite) → page lookup in the Relate graph → status walk (`CITES` → `OVERRULES`) → verdict + evidence + the Cypher that produced it → repair**
>
> No language model decides a verdict. Every answer is a graph query you can rerun.

```console
$ redline record brief.docx                                    # a PDF for the file, with the full record inside
$ redline rerun brief.proof-record.pdf --brief brief.docx      # anyone, later, on their own copy
reproduced  Varghese v. China Southern Airlines Co., Ltd, 925 F.3d 1339  FABRICATED
...
Every answer holds: 7 reproduced
```

<p align="center"><img src="web/img/proof-record.png" alt="Page one of a proof record: two citations that cannot be right, each with the pages around it drawn to scale and the real case named" width="60%" /></p>

---

## Use case

### The problem

AI drafting tools invent case law, and courts sanction the lawyers who file it.

| | |
|---|---|
| **≈2,400** | court decisions involving AI-fabricated content, worldwide ([Damien Charlotin's AI Hallucination Cases database](https://www.damiencharlotin.com/hallucinations/), December 2026) |
| **$15,000 per attorney** | the Sixth Circuit's fine in *Whiting v. City of Athens*, March 2026, plus fees and a referral for discipline ([report](https://www.theleveragedyears.com/ai-regulation-news/us-sixth-circuit-whiting-ai-citation-sanctions-2026)) |
| **17–33%** | how often Lexis+ AI, Westlaw AI-Assisted Research and Ask Practical Law AI hallucinated in Stanford's study ([Magesh et al., *Journal of Empirical Legal Studies*, 2025](https://law.stanford.edu/publications/hallucination-free/)) |
| **ABA Formal Opinion 512** | lawyers must independently verify AI output and protect client confidences when they use it ([ABA, July 2024](https://www.americanbar.org/groups/business_law/resources/business-law-today/2024-october/aba-ethics-opinion-generative-ai-offers-useful-framework/)) |

The best-known case is *Mata v. Avianca* (S.D.N.Y. 2023): the lawyers cited *Varghese v. China
Southern Airlines, 925 F.3d 1339*, which does not exist. Redline:

> *Page 1339 of 925 F.3d is inside J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019), which runs from page
> 1291 to 1349. No case named Varghese is in volume 925.*

### What Redline does

| Verdict | Meaning |
|---|---|
| **Fabricated** | The citation cannot be right: the page belongs to another case, another case starts there, or the reporter series was never printed ("982 N.E.4th 701"). Proved only in reporters that passed a test of 1,500 real citations with no false alarm: U.S. Reports, F.3d, F. Supp. 2d, A.D., A.D.2d, A.D.3d, S.W.2d, S.W.3d, So. 3d, Ga. App., F.4th, F. Supp. 3d, Cal. 5th and Cal. App. 5th. |
| **Verified** | The case exists. Status: **no overruling found** (`good law` in the API), **overruled**, or **caution**: it relies on a case later overruled (more than a passing mention). |
| **Unverifiable** | Redline cannot prove it either way: outside its data, newer than its data, or in a reporter it verifies but does not yet prove fakes in. **Never called fake.** |

On top of the verdicts:
- **Proof records:** every verdict, the real case on each cited page, and the queries behind them, as a PDF that carries its own rerunnable data. Edit a verdict and the rerun catches it ([how](docs/RECORD.md)).
- **Quote checking:** is the quotation in the case, word for word? Redline shows the court's words next to the brief's, and says when they come from another case or a dissent ([how](docs/QUOTES.md)).
- **Pin-cite checking:** is it on the page the brief cites? "On page 678, not page 670 as the brief says, and the word 'not' was dropped" ([how](docs/QUOTES.md#the-page)).
- **Verification certificates:** a proof record with a statement to sign and attach, tied to the exact file and data version, with an optional independent timestamp ([how](docs/CERTIFICATE.md)).
- **Table of authorities:** built from the brief, or checked against it: cases left out, wrong pages, entries never cited, and cases that do not exist. A Word brief comes back with its citations marked and the table in it ([how](docs/TOA.md)).
- **Repairs:** the real case with the cited name, chosen by the court the brief names when several share it.
- **Overruled cases from every court:** 14,706 cases, each with the sentence in which a court says so.
- **Good law as of a filing date:** a 2023 brief citing *Chevron* cited good law.
- **What if:** overrule a case hypothetically, see who relied on it, then roll it back.
- **`find_authority`:** real cases for a proposition, in the words of the courts that cited them.

### The relationships that matter

- **Volume → case page ranges prove a fake.** A citation is a pointer to a page in a printed volume. The graph knows which case owns the pages of 42,417 volumes, so a wrong page is proof, not a hunch.
- **Case → cites → case ← overrules ← case shows what a real citation stands on.** A brief that cites a case that rests on *Chevron* is standing on a precedent that no longer holds.

### Results at a glance

| Measure | Result | Source |
|---|---|---|
| Real sanctioned filings caught before filing | **83 of 285** US filings (101 citations proved fake) | `bench/results/replay_all.json`, `/replay` |
| Fake citations planted by rule, right answer certain | Of **1,155,000**: **77.8%** proved fake, 21.8% sent for checking, **0.4% passed as real** | `bench/results/million-third-run.json`, `/benchmark` |
| Real citations wrongly called fake, in 93,320 opinions from volumes nobody had tuned on | **61 of 638,743** (1 in 10,471; range at 95% confidence 1 in 8,200 to 1 in 13,900). The mark set beforehand was 1 in 10,000, so it is met, narrowly | same file |
| The same on 66,304 opinions since 2020 | **168 of 747,524** (1 in 4,450), while finding 1,364 citations that are wrong in the opinions themselves | `bench/results/million-modern.json` |
| Citations to never-printed reporter series (LePhantomCite, Princeton 2026) | **129 of 129** caught | `docs/BENCHMARK.md` |
| Claude Haiku asked to check the same 390 LePhantomCite excerpts | Haiku accused **8** real citations (confirmed real in the court records); Redline **0** | `bench/results/phantom_llm-haiku-eval.json` |
| AI drafter with Redline's `check` + `find_authority` | Federal: **0 of 72** briefs with a provably wrong citation for Claude Sonnet (4 with no help) and Claude Haiku (6). State courts, Haiku: **2 of 72** (9 with no help). Small samples (p = 0.125 to 0.5) | `bench/results/agent/` |
| All cases rebuilt from raw court data by independent code | **6,585,520 cases, 121,373 edges: 0 differences** | `bench/results/crosscheck_raw.json` |
| Shrunken store vs brute-force graph | **1,506,331 answers: 0 differences** (negative control: 365,458) | `bench/results/equivalence_*.json` |
| Speed | **≈1 ms per citation** (p95 1.1 ms) across all 6.7 M cases, about 6 GB of RAM | `bench/results/scale_redline-us-all-hybrid.json` |
| 1,363 quotations from real opinions compared with the case they credit | **92% match**; 1 called altered in 13, mostly true slips or scanning errors; **6** called wrong outright, 4 of them rightly | `bench/results/quotes-held-out.json`, [docs/QUOTES.md](docs/QUOTES.md) |
| Quotations with one word changed, on 40 fresh volumes | **98.5%** of 97,187 changes caught; 80.5% of 9,636 moved page numbers | `bench/results/million-quotes.json` |
| Pages courts cited for 1,008 quotations | **10** called wrong, 9 of them rightly | `bench/results/quotes-pins-held-out.json` |
| Safeguards removed one at a time | **16 of 16** caught by the tests | `bench/results/mutations.json` |

---

## Use it where you work

| Surface | What you get |
|---|---|
| **Web checker** (`/app`) | Paste a brief: every citation marked, with an evidence graph, the Cypher behind the verdict, a repair, and a what-if. |
| **Citation spellcheck in Word** | Wrong citations are underlined in red as you type, and overruled cases in purple. Runs on your computer; needs Word with a Microsoft 365 subscription. `redline word`, then [docs/WORD.md](docs/WORD.md) |
| **Word in, redlined Word out** | Fabricated citations become **tracked deletions**, the real case is inserted, and every flag carries its evidence in a **margin comment**. Accept or reject in Word. Also `.md` and `.txt`. |
| **Court rule finder** (`/rules`) | Pick your court and judge: which AI rules apply, the certification wording where the court supplies one, and a link to the official document. [docs/COURT_RULES.md](docs/COURT_RULES.md) |
| **Redline Lens** (browser extension) | Marks every citation on any page, including ChatGPT and Claude answers as they stream. It talks to Redline on your machine by default. [`extension/`](extension/README.md) |
| **Your AI tools** | MCP (stdio and HTTP) for Claude Code, Claude Desktop and Cursor; an OpenAPI schema for ChatGPT custom GPTs; plain HTTP. [docs/CONNECT_AI.md](docs/CONNECT_AI.md) |
| **Command line** | `redline check`, `redline opinions add`, `redline word`, `redline record`, `redline certify`, `redline rerun`, `redline markup`, `redline toa`, `redline authority`, `redline what-if`, `redline query`, `redline rules` |

<p align="center"><img src="web/img/lens.png" alt="Redline Lens on a chat answer: fabricated citations in red, the evidence card open" width="80%" /></p>

---

## How it uses Relate

- **Mode: directory.** Two directory stores, both opened **read-only** and in process:
  - `data/redline-us/`: the **core store**, committed to this repo. U.S. Reports, F.3d, F.4th and F. Supp. 3d from volume 1 to 2026, and 18 more reporters from about 2018 on: 362,934 cases, about 70 MB. It runs from a fresh clone with no download.
  - `data/packs/redline-us-all-hybrid/`: the **all-cases store**. 6,707,717 cases, 640 MB, built from public data with `make all-cases`: every case the Caselaw Access Project publishes, plus the volumes since 2020.
- **For a small server, the same answers from one file.** `make lookup` writes what a brief check reads from the all-cases store into one SQLite file (575 MB). Checking then takes about 240 MB of memory instead of 6 GB, with every verdict identical ([the comparison](docs/SCALING_RELATE.md#7-the-same-answers-from-a-file)). Relate still builds that data and answers the graph questions: find-authority, related cases, what-if.
- **Why this mode:**
  - *Inspectable.* Parquet files a judge can open, commit and diff. The same graph as a single `.rl` file measured about eight times larger.
  - *Local and private.* A firm's draft brief never leaves the machine (see [Privacy](#privacy)).
  - *Safe to share.* Read-only connections; even the what-if runs in a transaction Relate refuses to commit.
- **What the graph models:**

```mermaid
graph LR
  R[":Reporter<br/>U.S., F.3d, N.E.2d, … (390)"] -- HAS_VOLUME --> V[":Volume<br/>starts[], ends[], ids[], names[]…<br/>42,417 volumes"]
  V -- "CONTAINS<br/>(walked cases only)" --> C1[":Case<br/>125,886 nodes"]
  C1 -- "CITES {weight, parenthetical}<br/>121,373 into overruled cases" --> C2[":Case (overruled)"]
  C3[":Case (overruling)"] -- "OVERRULES {partial, topic}<br/>144" --> C2
  X[":Citation<br/>'93 S.Ct. 705'"] -- CITATION_OF --> C1
```

Most cases are never walked by a graph query, so they live as entries in their volume's lists. A case
becomes a node only if a query walks it: overruled, overruling, citing an overruled case, or a
Supreme Court case. That is **1.9%** of cases. This one decision is how 6.7 million cases fit in about
6 GB ([the measurements](docs/SCALING_RELATE.md)).

### How a verdict is made

```mermaid
flowchart TD
  A[Brief text, .docx, page or agent draft] --> B[eyecite: every citation, name, pin, court, year]
  B --> C{Reporter Redline holds?}
  C -- no --> U1[UNVERIFIABLE: outside the data]
  C -- yes --> D[Cypher: which case owns page P of volume V?]
  D --> E{A case starts there and its name agrees?}
  E -- yes --> F[VERIFIED]
  E -- no --> G{Guards: page map audited, page not cited by courts as a start,<br/>not an order page, not a shared last page, reporter proves fakes?}
  G -- any fails --> U2[UNVERIFIABLE, with the reason]
  G -- all pass --> H[FABRICATED + evidence + the Cypher + a repair]
  F --> S[Cypher: CITES → OVERRULES walk, as of the filing date]
  S --> T[good law · overruled · caution, with the chain and the court's own words]
```

### Relate features used

| Feature | Where |
|---|---|
| Cypher: `MATCH`, `OPTIONAL MATCH`, `UNWIND`, multi-hop patterns, aggregation | `redline/verify.py`, `redline/status.py`, `redline/agent.py` |
| List properties: each volume's page map as parallel lists, read with `UNWIND range(...)` | `ingest/build_store.py`, `redline/verify.py` |
| Full-text index on a **relationship** property (courts' parentheticals on `CITES`) | `find_authority` in `redline/agent.py` |
| Full-text indexes on case names and on per-volume name text | repairs and search |
| Uniqueness constraints and range indexes | `ingest/build_store.py` |
| **Transactions on a read-only connection:** writes are staged and queried, then Relate refuses to commit | `what_if_overruled` in `redline/store.py` and `redline/agent.py` |
| Directory stores, read-only, one connection owned by a worker thread | `redline/store.py` |

### Given back to Relate: [relatedb/relate#1163](https://github.com/relatedb/relate/issues/1163)

As the graph grew, our caution query went from **0.2 ms to 274 ms**. We bisected the trigger from the
real citation graph: **one node with 256+ outgoing edges** makes a two-hop pattern anchored on a unique
key scale with the whole graph. It is still present in relate-db 1.5.0, at **up to 1,739× slower**.
- **Reported upstream:** with a self-contained repro.
- **Workaround:** split the pattern at `WITH`. The check now takes about 0.3 ms at 6.7 M cases.
- **Who benefits:** any Relate user writing multi-hop patterns, once it is fixed.

Details: [docs/SCALING_RELATE.md](docs/SCALING_RELATE.md).

---

## Design decisions

1. **A citation is a pointer, so a wrong one is proof, not a prediction.** Redline never asks a model whether a case is real; it looks up who owns the page.
2. **A wrong "fabricated" is worse than a miss.** Every doubt goes to *unverifiable*. A reporter earns fake-proving only after 1,500+ real citations to it with zero false alarms; 10 have, and the rest verify only, each held back for a named reason.
3. **The graph where relationships live, lists where they don't.** We measured Relate's memory (about 750 B per node, 375 B per case kept in a list), raced four store shapes, and kept nodes only where queries walk.
4. **Prove the shrink changed nothing.** We compared 1,506,331 answers with the brute-force graph, field by field: 0 differences, with a negative control that does find differences.
5. **Trust nothing, cross-check everything.**
   - Separate code rebuilds all 6.6 M cases from raw data.
   - Mutation testing removes each safeguard in turn.
   - First-run failures are published next to the wins.
6. **Read the database, not just the docs.** The planner cliff above was found, bisected, worked around and reported.

---

## Guarantees and invariants

| # | Guarantee | Enforced by |
|---|---|---|
| G1 | A verdict comes only from a Relate query, never from a model | Architecture; every verdict carries its Cypher |
| G1a | A quotation verdict comes only from a word-for-word comparison with the opinion | `redline/quotes.py`, `tests/test_quotes.py` |
| G2 | **Fabricated** only from an audited page map in a proving reporter, never from a name alone | `verify.py` guards; `bench/mutations.py` (16 of 12) |
| G3 | The graph is never written, not even by what-if | `tests/test_api.py::test_check_and_store_unchanged`, `tests/test_agent.py::test_what_if_rolls_back_and_never_touches_the_store` |
| G4 | Nothing you check leaves the machine, and nothing is kept | `tests/test_privacy.py` (5 tests) |
| G5 | Every public number comes from a committed results file | `bench/results/`, regenerated by `make bench` / `make verify` |
| G6 | A reporter proves fakes only with a clean benchmark committed | `tests/test_reporters_all.py` |
| G7 | An edited answer in a proof record fails its rerun, and nothing in a record is ever executed | `tests/test_record.py` |

## Privacy

Lawyers owe their clients confidentiality, so Redline runs where the brief already is.
- **No network calls while checking:** all 6.7 M cases are in the local store.
- **No brief text in logs, no copies on disk:** uploads are processed in memory.
- **The page can only talk to its own server:** pages ship with `Content-Security-Policy: connect-src 'self'`, and there are no CDNs, analytics or trackers.
- **Every claim is a test.** See [docs/PRIVACY.md](docs/PRIVACY.md).

The hosted demo is for public or sample text; check client documents locally.

---

## Setup and run

**Prerequisites:** Python 3.11+ and [uv](https://docs.astral.sh/uv/) (or `pip`). No API keys. No
network at run time.

```bash
git clone https://github.com/PrinceJha-Qua/Redline redline && cd redline
make setup                     # virtualenv + install (relate-db 1.1.0)
make run                       # http://127.0.0.1:8000, on the committed core store
```

Open http://127.0.0.1:8000 and click **Written by an AI**: the fabricated citations turn red,
each with its proof.

**All 6.7 million cases:**

```bash
make all-cases                 # download CAP metadata (3.4 GB gzipped), build (≈27 min), cross-check against the raw data, add the volumes since 2020
# or: make store               # download the prebuilt store from the GitHub release
REDLINE_STORE=data/packs/redline-us-all-hybrid REDLINE_RESEARCH_STORE=data/redline-us make run
# with little memory, after either of the two above:
make lookup && REDLINE_STORE=data/lookup/redline-us-all.sqlite make run
```

**Command line:**

```bash
.venv/bin/redline check brief.pdf --as-of 2023        # .pdf, .docx, .txt or .md: verdicts; exits 1 if a citation is fabricated or a quotation is wrong
.venv/bin/redline opinions add F3d:925                # the text of a volume, to check quotations from it (downloads it)
.venv/bin/redline record brief.docx                   # -> brief.proof-record.pdf
.venv/bin/redline rerun brief.proof-record.pdf --brief brief.docx   # exits 1 if any answer differs
.venv/bin/redline word                                # underline wrong citations in Word as you type
.venv/bin/redline markup brief.docx                   # -> brief.redline.docx with tracked changes
.venv/bin/redline toa brief.docx -o brief.toa.docx    # its table of authorities, built and checked
.venv/bin/redline authority "temporal proximity alone is insufficient" --circuit Third
.venv/bin/redline what-if US:545:967 --brief brief.txt
```

**For AI agents:** Claude Code opened in this folder finds the MCP server (`.mcp.json`) and the
`cite-check` skill. Elsewhere:

```bash
claude mcp add redline -- "$PWD/.venv/bin/redline" mcp                          # local, stdio
claude mcp add --transport http redline https://20-2-209-174.sslip.io/mcp/      # the hosted demo
```

Setup for Claude Desktop, Cursor and ChatGPT: [docs/CONNECT_AI.md](docs/CONNECT_AI.md). To host your
own copy (Docker + Caddy + HTTPS, any Ubuntu VM): [docs/DEPLOY.md](docs/DEPLOY.md).

---

## Where the data lives

| Path | What | Size |
|---|---|---|
| **`data/redline-us/`** | **The persistent Relate store, committed to this repo:** U.S. Reports, F.3d, F.4th, F. Supp. 3d and recent state volumes, 362,934 cases | ≈70 MB |
| `data/packs/redline-us-all-hybrid/` | The all-cases Relate store (built or downloaded; not in git) | 630 MB |
| `data/lookup/redline-us-all.sqlite` | What a brief check reads from the all-cases store, as one SQLite file (`make lookup`; not in git) | 575 MB |
| `data/opinions/core.sqlite` | The text of the 1,000 most-cited Supreme Court cases, for quote checking | 20 MB |
| `data/reporters_all.json` | All 401 CAP reporters: how citations name them, and which prove fakes | |
| `data/pagemap_audit.json` | Pages courts cite as a case start where the data has none (protected from "fabricated") | |
| `data/companions.json` | 1,254 cases the Supreme Court decided in another case's opinion (*Alberts v. California* is *Roth*), so citing one is not called a wrong name | |
| `data/raw/` | Downloaded CAP metadata (not in git) | 3.4 GB gzipped |

Inspect the committed store directly:

```bash
# Which case owns the page Varghese claims?
.venv/bin/redline query "MATCH (v:Volume {key:'F3d:925'})-[:CONTAINS]->(c:Case)
  WHERE c.first_page <= 1339 AND c.last_page >= 1339 RETURN c.name, c.court, c.first_page, c.last_page"

# What overruled Roe and Chevron?
.venv/bin/redline query "MATCH (a:Case)-[:OVERRULES]->(b:Case) WHERE b.id IN ['US:410:113','US:467:837']
  RETURN b.name, a.name, a.cite"
```

With the Relate CLI: `relate --database data/redline-us --read-only`.

---

## API contracts

**`POST /api/check`**, request body `{"text": "...", "as_of": 2023, "suggest": true}`:

```json
{
  "summary": {"citations": 1, "verified": 0, "fabricated": 1, "unverifiable": 0, "overruled": 0, "caution": 0},
  "citations": [{
    "text": "925 F.3d 1339",
    "verdict": "FABRICATED",
    "reason": "Page 1339 of 925 F.3d is inside J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019), which runs from page 1291 to 1349. No case named Varghese is in volume 925.",
    "evidence": {"query": {"cypher": "MATCH (v:Volume {key: $key}) UNWIND range(0, size(v.starts) - 1) AS i …", "params": {"key": "F3d:925", "page": 1339}}}
  }]
}
```

| Endpoint | Purpose |
|---|---|
| `POST /api/markup` | multipart `file` (.docx, .md, .txt, ≤10 MB) and optional `as_of`. Returns the marked-up file; counts in the `X-Redline-Summary` header |
| `POST /api/record`, `POST /api/record/file` | the proof record for text or a file, as JSON or PDF |
| `POST /api/certificate` | a certificate for an uploaded brief, ready to sign (`/api/certificate/preview` lists what is left to the signer) |
| `POST /api/rerun` | multipart `record` and optional `brief`: does every answer still come out the same? |
| `POST /api/toa`, `POST /api/toa/file` | multipart `file` (.docx, .pdf, .txt, .md) and optional `as_of`: the table of authorities and what is wrong with the one in the brief, or the Word file (`passim=true` to shorten long page lists) |
| `GET /api/page?volume=&page=` | the real case on a page, and the cases before and after it |
| `GET /api/authority?q=&circuit=&as_of=` | real cases for a proposition |
| `GET /api/suggest?name=` | real cases with a given name (repairs) |
| `POST /api/what-if` | `{"case_id": "US:467:837", "text": "..."}`: a hypothetical overruling, rolled back |
| `GET /api/related?ids=` | co-cited good-law authority |
| `GET /api/case/{id}`, `GET /api/search?q=`, `GET /api/coverage` | lookups and what the store holds |
| `GET /api/courts`, `GET /api/court-rules?court=&judge=&on=` | every court and the judges on file; the AI rules for one of them on a date |
| `GET /openapi.json` | the schema (ChatGPT Actions), with short operation ids: `check`, `authority`, … |

**MCP tools:** `check_citations`, `table_of_authorities`, `find_authority`, `related_authority`, `what_if_overruled`,
`get_case`, `search_cases`, `coverage`, `court_ai_rules`. These are available over stdio (`redline mcp`) and over
HTTP (`/mcp/`).

---

## Repository structure

```
redline/          the product: verify.py (verdicts, guards) · status.py (good law, caution) · record.py, record_pdf.py (proof records, rerun) · certificate.py, certificate_pdf.py, stamp.py (certificates) · agent.py (repairs,
                  find_authority, what-if) · markup.py (Word/MD/TXT) · word_addin.py (live checking in Word) · pages.py, toa.py, toa_docx.py (table of authorities) · api.py · mcp_server.py · cli.py · store.py · rules.py (court AI rules)
ingest/           fetch_cap.py (CAP download) · build_store.py (core, lean, hybrid packs) · lookup.py (the SQLite file for small servers) · reporters_all.py · overrulings.py · companions.py
                  courtlistener.py · attest.py · modern_maps.py · extend_store.py (2020 to now, from CourtListener)
web/              index.html (landing) · app.html (checker) · rules.html (court rules) · rerun.html · certificate.html · toa.html · replay.html · extension.html · word.html, word-live.js (the pane in Word) · data/replay.json
extension/        Redline Lens (Manifest V3): content.js, background.js, popup, test pages
bench/            false_alarms.py · false_alarms_modern.py · wild.py (sanctions replay) · phantom.py · agent_experiment.py · crosscheck.py
                  crosscheck_raw.py · equivalence.py · mutations.py · brief_sweep.py · scale_compare.py · relate_repro/ · results/
tests/            827 tests: verdicts, guards, status, agent tools, markup, privacy, hybrid store, API
docs/             RECORD · WORD · TOA · SCALING_RELATE · CONNECT_AI · PRIVACY · BENCHMARK · DEPLOY · DATA · DECLARATIONS · DEVPOST · COURT_RULES
data/             redline-us/ (committed store) · modern/ (page maps since 2020) · reporters_all.json · pagemap_audit.json · overrulings.json · companions.json · court_rules/ (AI rules and the source texts)
scripts/          deploy_oracle.sh (any Ubuntu VM) · deploy_space.sh · pack_extension.sh · check_court_rules.py (have the orders changed?)
```

---

## Testing and verification

| Suite | What it proves | Command | Result |
|---|---|---|---|
| Unit and integration | verdicts, the four fabrication guards, status, agent tools, markup, API, hybrid store | `make test` | 827 passed |
| Privacy | no network, no logs, no temp files, privacy headers; a control test that the network guard fires | `pytest tests/test_privacy.py` | 5 passed |
| Mutation testing | each of 16 safeguards removed in turn must fail the tests | `python bench/mutations.py` | 16 of 16 caught |
| False alarms | real citations from published opinions are never called fake | `python bench/false_alarms.py [--holdout|--f2d|--reporter X]` | 0 in 81,870, after fixing every error it found; fresh volumes are the million benchmark below |
| Million benchmark | rules published first, fresh volumes, every accusation judged against the raw records | `python bench/million/run.py --seed N` | 1 error in 10,471 real citations; 99.6% of 1,155,000 fakes stopped |
| False alarms, 2020 to now | the same, on the volumes added from CourtListener, with opinions kept out of the data | `python bench/false_alarms_modern.py` | 0 in 35,370 |
| Sanctions replay | citations courts found fabricated, checked as if before filing | `python bench/wild.py replay` | 83 of 285 filings |
| Raw cross-check | independent code rebuilds every case and caution edge from raw CAP data | `python bench/crosscheck_raw.py` | 0 differences |
| Equivalence | the shrunken store answers exactly like brute force (with a negative control) | `python bench/equivalence.py A B` | 0 in 1,506,331 |
| Relate repro | the planner cliff, with no data needed | `python bench/relate_repro/stands_on_plan.py` | up to 1,739× |

---

## Limits

- **Redline verifies about 9 in 10 of the cases judges cite, not all of them.** The numbers by reporter are in [`docs/DATA.md`](docs/DATA.md#the-citation-directory) and on the site's coverage page.
- **Coverage runs into 2026 but is not even.** The Caselaw Access Project covers every case to about 2019. After that Redline uses CourtListener, which has nearly all federal appeals cases, most of F. Supp. 3d, and a thinner share of state cases. 87% to 97% of real citations to the newer federal volumes verify; a case Redline does not have is "unverifiable", never fake.
- **Some newer cases are known only from the courts that cite them:** at least 3 separate lawsuits in 2 courts citing the same name at the same page. Those answers say so, and Redline does not hold the opinion.
- **Not every reporter proves fakes.** In the volumes from 2020 on, 8 do: U.S., F.3d, F.4th, F. Supp. 3d, So. 3d, S.W.3d, Cal. 5th and Cal. App. 5th ([the test](docs/BENCHMARK.md)). In the older volumes of the all-cases store, F. Supp. 2d, A.D., A.D.2d, A.D.3d, S.W.2d and Ga. App. do too. The rest verify and status-check only.
- **An all-cases store built before December 2026 needs one step to gain the newer volumes:** `make extend EXTEND=data/packs/redline-us-all-hybrid`.
- **Good law is what courts have written down.** Redline knows 14,706 cases, from every court, that a later opinion calls overruled, abrogated or disapproved (2,460 outright, 10,872 in part or on other grounds, 1,374 disapproved), and shows the court's sentence. It read the opinions published up to about 2019, so a newer overruling is missing unless it is the Supreme Court's, and so is one no later opinion mentions. Reversals on appeal are not tracked. "Caution" still follows only the 142 overruled Supreme Court decisions. ([How it is read](docs/DATA.md#overrulings-from-every-court))
- **The court rule finder is not a complete list.** It holds 61 rules, 59 read at the source on December 27, 2026. Nothing on file does not mean no rule ([what is missing](docs/COURT_RULES.md)).
- **Redline checks that a citation exists and what it stands on,** not whether the case says what the brief claims.

## From hackathon to product

About **1.37 million** US lawyers ([ABA, 2025](https://www.americanbar.org/news/profile-legal-profession/))
already pay for legal research seats, commonly **$80–$400 per lawyer per month**
([Vaquill, 2026](https://www.vaquill.ai/blog/legal-research-costs-what-firms-pay)). Redline's path:

| Stage | What |
|---|---|
| **Free and local** | the checker, CLI and MCP; this repo |
| **For firms, per seat** | Word redlining, Lens, and AI-tool integration |
| **For legal-AI vendors** | a verification API that checks every citation their models write |

One small server answers for all 6.7 M cases: checking briefs takes about 240 MB of memory, and the research tools 1.6 GB.

## Declarations and licence

Relate features, third-party code and data, AI tools used, and dates: [docs/DECLARATIONS.md](docs/DECLARATIONS.md).

Code: MIT. Case data: Caselaw Access Project, Harvard Law School Library (released without restriction), and
CourtListener bulk data, Free Law Project (free of known copyright restrictions).
Overrulings: Wikipedia (CC BY-SA 4.0). Sanctions data: AI Hallucination Cases database, Damien
Charlotin (CC BY 4.0).
