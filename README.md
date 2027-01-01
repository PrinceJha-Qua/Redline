<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/img/banner-dark.png">
    <img src="docs/img/banner.png" alt="Redline: check every citation before the court does. A fabricated citation, 925 F.3d 1339, is proved fake: page 1339 of that volume is inside J.D. v. Azar." width="100%">
  </picture>
</p>

<div align="center">

# Redline

**Don't just flag a fake citation. Prove it.**

[![tests](https://github.com/PrinceJha-Qua/Redline/actions/workflows/ci.yml/badge.svg)](https://github.com/PrinceJha-Qua/Redline/actions/workflows/ci.yml)
![store](https://img.shields.io/badge/store-one%20SQLite%20file-0f7c6b)
![cases](https://img.shields.io/badge/cases-6%2C708%2C012-c0392b)
![benchmark](https://img.shields.io/badge/planted%20fakes%20stopped-99.6%25%20of%201%2C155%2C000-2e7d32)
![tests](https://img.shields.io/badge/tests-1076-555)
![licence](https://img.shields.io/badge/licence-MIT-555)

**[Live demo](https://20-2-209-174.sslip.io)** · **[How it scales](docs/STORE.md)** · **[Connect your AI](docs/CONNECT_AI.md)** · **[Proof records](docs/RECORD.md)** · **[Certificates](docs/CERTIFICATE.md)** · **[Privacy](docs/PRIVACY.md)** · **[Benchmarks](docs/BENCHMARK.md)**

</div>

Redline reads a legal brief and checks every case citation against **6,708,012 published US cases**
from 390 federal and state reporters, held in one SQLite file.
When a citation is **fabricated**, it shows the **real case printed on the cited page**, and writes a
**[proof record](docs/RECORD.md)** that a court, a colleague or opposing counsel can **run again**. It also flags
cases that are **overruled** or **rest on overruled law**, in about a millisecond each, on your own machine.

> **Brief → citations (eyecite) → page lookup → who it cites, and who overruled them → verdict + evidence + the SQL that produced it → repair**
>
> No language model decides a verdict. Every answer is a database query you can rerun.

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
- **Overruled cases from every court:** 18,742 cases, nearly all with the sentence in which a court says so.
- **Good law as of a filing date:** a 2023 brief citing *Chevron* cited good law.
- **What if:** overrule a case hypothetically, see who relied on it, then roll it back.
- **`find_authority`:** real cases for a proposition, in the words of the courts that cited them.

### The relationships that matter

- **Volume → case page ranges prove a fake.** A citation is a pointer to a page in a printed volume. The data knows which case owns the pages of 42,417 volumes, so a wrong page is proof, not a hunch.
- **Case → cites → case ← overrules ← case shows what a real citation stands on.** A brief that cites a case that rests on *Chevron* is standing on a precedent that no longer holds.

### Results at a glance

| Measure | Result | Source |
|---|---|---|
| Real sanctioned filings caught before filing | **83 of 285** US filings (101 citations proved fake) | `bench/results/replay_all.json`, `/replay` |
| Fake citations planted by rule, right answer certain | Of **1,155,000**: **74.8%** proved fake, **18.5%** answered with the right citation (a slip of one digit), 6.7% sent for checking, **0.03% passed as real** | `bench/results/million-eighth-run.json`, `/benchmark` |
| Real citations wrongly called fake, in 77,988 opinions from volumes nobody had tuned on | **21 of 536,038** (1 in 25,526; range at 95% confidence 1 in 17,300 to 1 in 44,700). The mark set beforehand was 1 in 10,000 | same file |
| The same on 66,304 opinions since 2020 | **168 of 747,524** (1 in 4,450), while finding 1,364 citations that are wrong in the opinions themselves | `bench/results/million-modern.json` |
| Citations to never-printed reporter series (LePhantomCite, Princeton 2026) | **129 of 129** caught | `docs/BENCHMARK.md` |
| Claude Haiku asked to check the same 390 LePhantomCite excerpts | Haiku accused **8** real citations (confirmed real in the court records); Redline **0** | `bench/results/phantom_llm-haiku-eval.json` |
| AI drafter with Redline's `check` + `find_authority` | Federal: **0 of 72** briefs with a provably wrong citation for Claude Sonnet (4 with no help) and Claude Haiku (6). State courts, Haiku: **2 of 72** (9 with no help). Small samples (p = 0.125 to 0.5) | `bench/results/agent/` |
| All cases rebuilt from raw court data by independent code | **6,585,520 cases, 121,373 edges: 0 differences** | `bench/results/crosscheck_raw.json` |
| The same verdicts after moving from a graph database to SQLite | **10,000 citations, 8,000 of them tampered with: 0 verdicts differ** | [docs/STORE.md](docs/STORE.md) |
| Speed | **≈1 ms per citation** across all 6.7 M cases, with the whole server in about 160 MB of memory | [docs/STORE.md](docs/STORE.md) |
| 1,363 quotations from real opinions compared with the case they credit | **92% match**; 1 called altered in 13, mostly true slips or scanning errors; **6** called wrong outright, 4 of them rightly | `bench/results/quotes-held-out.json`, [docs/QUOTES.md](docs/QUOTES.md) |
| Quotations with one word changed, on 20 fresh volumes | **98.5%** of 53,386 changes caught; 82.8% of 5,298 moved page numbers (80.5% before the last fixes) | `bench/results/million-quotes.json` |
| Pages courts cited for 1,008 quotations | **10** called wrong, 9 of them rightly | `bench/results/quotes-pins-held-out.json` |
| Safeguards removed one at a time | **44 of 44** caught by the tests | `bench/results/mutations.json` |

---

## Use it where you work

| Surface | What you get |
|---|---|
| **Web checker** (`/app`) | Paste a brief: every citation marked, with an evidence graph, the SQL behind the verdict, a repair, and a what-if. |
| **Citation spellcheck in Word** | Wrong citations are underlined in red as you type, and overruled cases in purple. Runs on your computer; needs Word with a Microsoft 365 subscription. `redline word`, then [docs/WORD.md](docs/WORD.md) |
| **Word in, redlined Word out** | Fabricated citations become **tracked deletions**, the real case is inserted, and every flag carries its evidence in a **margin comment**. Accept or reject in Word. Also `.md` and `.txt`. |
| **Court rule finder** (`/rules`) | Pick your court and judge: which AI rules apply, the certification wording where the court supplies one, and a link to the official document. [docs/COURT_RULES.md](docs/COURT_RULES.md) |
| **Redline Lens** (browser extension) | Marks every citation on any page, including ChatGPT and Claude answers as they stream. It talks to Redline on your machine by default. [`extension/`](extension/README.md) |
| **Your AI tools** | MCP (stdio and HTTP) for Claude Code, Claude Desktop and Cursor; an OpenAPI schema for ChatGPT custom GPTs; plain HTTP. [docs/CONNECT_AI.md](docs/CONNECT_AI.md) |
| **Command line** | `redline check`, `redline opinions add`, `redline word`, `redline record`, `redline certify`, `redline rerun`, `redline markup`, `redline toa`, `redline authority`, `redline what-if`, `redline query`, `redline rules` |

<p align="center"><img src="web/img/lens.png" alt="Redline Lens on a chat answer: fabricated citations in red, the evidence card open" width="80%" /></p>

---

## How the data is kept

- **Two SQLite files with the same tables,** opened **read-only** and in process. There is no database server.
  - `data/redline-us.sqlite`: the **core store**. U.S. Reports, F.3d, F.4th and F. Supp. 3d from volume 1 to 2026, and 18 more reporters from about 2018 on: 363,197 cases, 157 MB. It is in this repository compressed (41 MB) and unpacks itself on first use, so a fresh clone runs with no download.
  - `data/redline-us-all.sqlite`: the **all-cases store**. 6,708,012 cases, 1.3 GB, built from public data with `make all-cases`: every case the Caselaw Access Project publishes, plus the volumes since 2020.
- **Read from disk, not loaded.** A check reads the few rows it needs. The server uses about 160 MB of memory with every case in the store, and answers its first question in 0.2 seconds.
- **Local and private.** A firm's draft brief never leaves the machine (see [Privacy](#privacy)).
- **Safe to share.** Read-only connections. A what-if runs on a copy in memory, which is then thrown away.

```mermaid
graph LR
  R["reporters<br/>U.S., F.3d, N.E.2d, … (390)"] --> V["volumes<br/>42,417, and whether each can prove a fake"]
  V --> C1["printed<br/>6,708,012 cases, by page"]
  C1 -- "cites<br/>how often, and the court's words" --> C2["an overruled case"]
  C3["the overruling case"] -- "overrules" --> C2
  X["parallels<br/>'93 S.Ct. 705'"] --> C1
```

### How a verdict is made

```mermaid
flowchart TD
  A[Brief text, .docx, page or agent draft] --> B[eyecite: every citation, name, pin, court, year]
  B --> C{Reporter Redline holds?}
  C -- no --> U1[UNVERIFIABLE: outside the data]
  C -- yes --> D[SQL: which case owns page P of volume V?]
  D --> E{A case starts there and its name agrees?}
  E -- yes --> F[VERIFIED]
  E -- no --> G{Guards: page map audited, page not cited by courts as a start,<br/>not an order page, not a shared last page, reporter proves fakes?}
  G -- any fails --> U2[UNVERIFIABLE, with the reason]
  G -- all pass --> H[FABRICATED + evidence + the SQL + a repair]
  F --> S[SQL: what it cites, and who overruled that, as of the filing date]
  S --> T[good law · overruled · caution, with the chain and the court's own words]
```

### Where it came from

Redline was first built on [Relate](https://github.com/relatedb/relate), a graph database by Neo4j, for a hackathon. The last version on
Relate is commit `89470cc`. All 6.7 million cases needed 6 GB of memory there, and finding authority took 2 seconds. In SQLite the same
answers need 160 MB and 0.02 seconds ([the measurements](docs/STORE.md)). On the way we found and reported a slowdown in Relate's query planner:
[relatedb/relate#1163](https://github.com/relatedb/relate/issues/1163), with a repro in `bench/relate_repro/`.

---

## Design decisions

1. **A citation is a pointer, so a wrong one is proof, not a prediction.** Redline never asks a model whether a case is real; it looks up who owns the page.
2. **A wrong "fabricated" is worse than a miss.** Every doubt goes to *unverifiable*. A reporter earns fake-proving only after 1,500+ real citations to it with zero false alarms; 10 have, and the rest verify only, each held back for a named reason.
3. **Read only what a question needs.** Each verdict reads a volume, a page and the cases around it. An index finds them on disk, so nothing is loaded up front.
4. **Prove the move changed nothing.** Before the graph database was dropped, both versions checked the same 10,000 citations: 0 verdicts differ.
5. **Trust nothing, cross-check everything.**
   - Separate code rebuilds all 6.6 M cases from raw data.
   - Mutation testing removes each safeguard in turn.
   - First-run failures are published next to the wins.
6. **Read the database, not just the docs.** A planner slowdown in our first database was found, bisected, worked around and reported.

---

## Guarantees and invariants

| # | Guarantee | Enforced by |
|---|---|---|
| G1 | A verdict comes only from a database query, never from a model | Architecture; every verdict carries its SQL |
| G1a | A quotation verdict comes only from a word-for-word comparison with the opinion | `redline/quotes.py`, `tests/test_quotes.py` |
| G2 | **Fabricated** only from an audited page map in a proving reporter, never from a name alone | `verify.py` guards; `bench/mutations.py` (44 of 44) |
| G3 | The store is never written, not even by what-if | `tests/test_api.py::test_check_and_store_unchanged`, `tests/test_agent.py::test_what_if_rolls_back_and_never_touches_the_store` |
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
make setup                     # virtualenv + install
make run                       # http://127.0.0.1:8000, on the committed core store
```

Open http://127.0.0.1:8000 and click **Written by an AI**: the fabricated citations turn red,
each with its proof.

**All 6.7 million cases:**

```bash
make all-cases                 # download CAP metadata (3.4 GB gzipped), build (about 4 min), cross-check against the raw data (6 min), add the volumes since 2020
REDLINE_STORE=data/redline-us-all.sqlite make run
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
| **`data/redline-us.sqlite.xz`** | **The core store, committed to this repo:** U.S. Reports, F.3d, F.4th, F. Supp. 3d and recent state volumes, 363,197 cases. Unpacks to `data/redline-us.sqlite` on first use | 41 MB, 157 MB unpacked |
| `data/redline-us-all.sqlite` | The all-cases store (`make all-cases`; not in git) | 1.3 GB |
| `data/opinions/core.sqlite` | The text of the 1,000 most-cited Supreme Court cases, for quote checking | 20 MB |
| `data/opinions/court_quotes.db` | What other courts quote from 101,250 cases, and how many opinions print the same words | 22 MB |
| `data/reporters_all.json` | All 401 CAP reporters: how citations name them, and which prove fakes | |
| `data/pagemap_audit.json` | Pages courts cite as a case start where the data has none (protected from "fabricated") | |
| `data/us_missing.json` | 698 Supreme Court cases the Harvard scans lack, such as *Bivens* and *Reynolds v. Sims*, from CourtListener | |
| `data/renumbered.json` | 15,867 cases the Harvard data puts on the wrong page, such as *Johnson v. M'Intosh*, with the page courts cite | |
| `data/cited_names.txt.gz` | 1,693 other names courts give a case, such as *Williams v. Skrmetti* for *L. W. v. Jonathan Skrmetti* | |
| `data/companions.json` | 1,310 cases the Supreme Court decided in another case's opinion (*Alberts v. California* is *Roth*), so citing one is not called a wrong name, and 911 opinions that decided cases whose names the records lack | |
| `data/raw/` | Downloaded CAP metadata (not in git) | 3.4 GB gzipped |

Inspect the committed store directly:

```bash
# Which case owns the page Varghese claims?
.venv/bin/redline query "SELECT name, court, first_page, last_page FROM cases
  WHERE volume = 'F3d:925' AND first_page <= 1339 AND last_page >= 1339"

# What overruled Roe and Chevron?
.venv/bin/redline query "SELECT b.name AS overruled, a.name AS by, a.cite FROM overrules o
  JOIN every_case a ON a.n = o.new JOIN every_case b ON b.n = o.old WHERE b.id IN ('US:410:113', 'US:467:837')"
```

Any SQLite tool opens the file too. `ingest/store_file.py` lists the tables.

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
    "evidence": {"query": {"sql": "SELECT id, name, … FROM cases WHERE volume = :key AND first_page <= :page AND last_page >= :page …", "params": {"key": "F3d:925", "page": 1339}}}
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
                  find_authority, what-if) · markup.py (Word/MD/TXT) · word_addin.py (live checking in Word) · slip.py (opinions from court PDFs) · pages.py, toa.py, toa_docx.py (table of authorities) · api.py · mcp_server.py · cli.py · store.py · rules.py (court AI rules)
ingest/           fetch_cap.py (CAP download) · build_store.py (both stores) · store_file.py (their tables, and the writer) · reporters_all.py · overrulings.py · companions.py
                  courtlistener.py · attest.py · modern_maps.py · extend_store.py (2020 to now, from CourtListener)
web/              index.html (landing) · app.html (checker) · rules.html (court rules) · rerun.html · certificate.html · toa.html · replay.html · extension.html · word.html, word-live.js (the pane in Word) · data/replay.json
extension/        Redline Lens (Manifest V3): content.js, background.js, popup, test pages
bench/            false_alarms.py · false_alarms_modern.py · wild.py (sanctions replay) · phantom.py · agent_experiment.py · crosscheck.py
                  crosscheck_raw.py · mutations.py · brief_sweep.py · relate_repro/ · results/
tests/            1076 tests: verdicts, guards, status, agent tools, markup, privacy, store, API
docs/             RECORD · WORD · TOA · STORE · SCALING_RELATE (history) · CONNECT_AI · PRIVACY · BENCHMARK · DEPLOY · DATA · DECLARATIONS · DEVPOST · COURT_RULES
data/             redline-us.sqlite.xz (committed store) · modern/ (page maps since 2020) · reporters_all.json · pagemap_audit.json · overrulings.json · companions.json · court_rules/ (AI rules and the source texts)
scripts/          deploy_oracle.sh (any Ubuntu VM) · deploy_space.sh · pack_extension.sh · check_court_rules.py (have the orders changed?)
```

---

## Testing and verification

| Suite | What it proves | Command | Result |
|---|---|---|---|
| Unit and integration | verdicts, the four fabrication guards, status, agent tools, markup, API, store | `make test` | 1051 passed |
| Privacy | no network, no logs, no temp files, privacy headers; a control test that the network guard fires | `pytest tests/test_privacy.py` | 5 passed |
| Mutation testing | each of 44 safeguards removed in turn must fail the tests | `python bench/mutations.py` | 44 of 44 caught |
| False alarms | real citations from published opinions are never called fake | `python bench/false_alarms.py [--holdout|--f2d|--reporter X]` | 0 in 81,870, after fixing every error it found; fresh volumes are the million benchmark below |
| Million benchmark | rules published first, fresh volumes, every accusation judged against the raw records | `python bench/million/run.py --seed N` | 1 error in 25,526 real citations; 99.96% of 1,155,000 fakes stopped |
| False alarms, 2020 to now | the same, on the volumes added from CourtListener, with opinions kept out of the data | `python bench/false_alarms_modern.py` | 0 in 35,370 |
| Sanctions replay | citations courts found fabricated, checked as if before filing | `python bench/wild.py replay` | 83 of 285 filings |
| Raw cross-check | independent code rebuilds every case and caution edge from raw CAP data | `python bench/crosscheck_raw.py` | 0 differences |

---

## Limits

- **Redline verifies about 9 in 10 of the cases judges cite, not all of them.** The numbers by reporter are in [`docs/DATA.md`](docs/DATA.md#the-citation-directory) and on the site's coverage page.
- **Coverage runs into 2026 but is not even.** The Caselaw Access Project covers every case to about 2019. After that Redline uses CourtListener, which has nearly all federal appeals cases, most of F. Supp. 3d, and a thinner share of state cases. 87% to 97% of real citations to the newer federal volumes verify; a case Redline does not have is "unverifiable", never fake.
- **Some newer cases are known only from the courts that cite them:** at least 3 separate lawsuits in 2 courts citing the same name at the same page. Those answers say so, and Redline does not hold the opinion.
- **Not every reporter proves fakes.** In the volumes from 2020 on, 8 do: U.S., F.3d, F.4th, F. Supp. 3d, So. 3d, S.W.3d, Cal. 5th and Cal. App. 5th ([the test](docs/BENCHMARK.md)). In the older volumes of the all-cases store, F. Supp. 2d, A.D., A.D.2d, A.D.3d, S.W.2d and Ga. App. do too. The rest verify and status-check only.
- **Good law is what courts have written down.** Redline knows 18,742 cases, from every court, that a later opinion calls overruled, abrogated or disapproved (2,989 outright, 13,941 in part or on other grounds, 1,812 disapproved), and shows the court's sentence. It read every opinion published up to about 2019 and the later ones in CourtListener's public file, so it can miss a recent overruling (in a test it knew 195 of 230), and it misses one that no opinion it read mentions. Reversals on appeal are not tracked. "Caution" still follows only the 142 overruled Supreme Court decisions. ([How it is read](docs/DATA.md#overrulings-from-every-court))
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

One small server answers for all 6.7 M cases: about 160 MB of memory for checking briefs and research, and 320 MB at the peak of a what-if.

## Declarations and licence

Third-party code and data, AI tools used, and dates: [docs/DECLARATIONS.md](docs/DECLARATIONS.md).

Code: MIT. Case data: Caselaw Access Project, Harvard Law School Library (released without restriction), and
CourtListener bulk data, Free Law Project (free of known copyright restrictions).
Overrulings: Wikipedia (CC BY-SA 4.0). Sanctions data: AI Hallucination Cases database, Damien
Charlotin (CC BY 4.0).
