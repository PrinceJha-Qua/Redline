# Redline

[![tests](https://github.com/PrinceJha-Qua/Redline/actions/workflows/ci.yml/badge.svg)](https://github.com/PrinceJha-Qua/Redline/actions/workflows/ci.yml)

Catch fabricated and overruled case citations before you file. Redline checks every citation in a
brief against a citation graph of 6,585,543 US cases (387 federal and state reporters, from the Caselaw Access Project), stored in Relate and running on your machine.

![Redline checking a brief: two fabricated citations struck through, one overruled, two resting on overruled cases](docs/screenshot.png)

## Use case

Lawyers now file briefs drafted with AI tools, and some of those briefs cite cases that do not exist.
By June 2026 US courts had dealt with 1,058 cases involving AI-hallucinated content
([UNC Law Library](https://library.law.unc.edu/2026/06/handling-hallucinations-a-reflection/), from
Damien Charlotin's AI Hallucination Cases database). The best-known is *Mata v. Avianca* (S.D.N.Y. 2023),
where the lawyers were sanctioned for citing *Varghese v. China Southern Airlines, 925 F.3d 1339*. A
real citation can also be a problem: the case may have been overruled, or it may rest on a case that
was.

Redline reads a brief and gives each citation one of three verdicts:

| Verdict | Meaning |
|---|---|
| **Fabricated** | The citation cannot be right: the page falls inside a different case, a different case starts on that page, or the reporter series was never published ("982 N.E.4th 701"). Only volumes whose page maps agree with how courts cite them are used as proof. |
| **Verified** | The case exists. Its status is **good law**, **overruled**, or **caution**: it relies on a case that was later overruled, citing it more than once or saying what for. A single passing mention is shown, but not flagged. |
| **Unverifiable** | Outside Redline's data. Never called fake. |

For *Varghese*, Redline says: *"Page 1339 of 925 F.3d is inside J.D. v. Azar, 925 F.3d 1291
(D.C. Cir. 2019), which runs from page 1291 to 1349. No case named Varghese is in volume 925."*

The relationships that matter:

- **Volume → case page ranges** prove a fake. A citation is a pointer to a page; the graph knows
  which case owns every page of every volume.
- **Case → cites → case → overruled by → case** shows what a real citation stands on. Of the 141,484
  appeals-court cases in the store, 9,194 cite a Supreme Court case that was later overruled, and
  5,342 rely on one: 2,616 on *Chevron* (overruled by *Loper Bright*, 2024), 732 on *Saucier v. Katz*,
  555 on *Teague v. Lane*, 205 on *Planned Parenthood v. Casey*. Redline flags those as **caution** and
  shows the chain, with the court's own words about the case it relied on. *United States v. Lopez*
  mentions *Casey* once; Redline notes that and leaves it green.
- **Authority.** Every case carries a HITS authority score over the citation graph, the measure
  Fowler and Jeon used for Supreme Court precedent (*Social Networks*, 2008), shown on every case
  in the evidence panel next to how many cases cite it (*Chevron*: 5,082).

Every verdict comes from a graph query, and the UI shows the Cypher behind each one. No language
model writes or changes a verdict.

Beyond the verdicts:

- **Repairs.** A fabricated citation comes with the real case of that name, when there is one: Claude
  Sonnet cited *Campbell v. Air Jamaica* at 863 F.3d 1255; Redline offers 760 F.3d 1165, one click
  away. A name that fits several cases, or fits only loosely, gets no suggestion.
- **Good law on the filing date.** Give a year and only overrulings decided by then count: a 2023
  brief citing *Chevron* cited good law, and Redline says it was overruled later. A case decided after
  that year is flagged: the brief could not have cited it.
- **What if.** Overrule any Supreme Court case hypothetically and see who relied on it, by court, and
  which citations in your brief change status (*Miranda*: 688 of the 1,754 decisions citing it rely on
  it). It runs inside a Relate transaction on the read-only store, which Relate refuses to commit.

## For agents

An AI drafter invents citations because it cites from memory. Redline gives it a graph to cite from.
The same tools serve MCP (stdio and HTTP), the HTTP API and the command line:

| Tool | What it does |
|---|---|
| `find_authority` | A proposition in, real cases out, each described in the words of the courts that cited it (241,801 parentheticals, full-text indexed), with that circuit's own F.3d opinions. Overruled cases rank last. |
| `check_citations` | Every citation in a draft, with verdict, evidence and repair; `as_of` judges by the law of that date. |
| `what_if_overruled` | A hypothetical overruling, measured and rolled back. |
| `related_authority` | Good-law cases courts cite together with yours (co-citation, Salton's cosine). |
| `get_case`, `search_cases`, `coverage` | Look up cases and what Redline holds. |

```bash
redline authority "temporal proximity alone is insufficient to establish causation" --circuit Third
# Clark County School District v. Breeden, 532 U.S. 268 (2001)  [good law]
#     3d Cir.: (temporal proximity alone, when "very close," can in some instances establish ...)
# 3d Cir. opinions: LeBoon v. Lancaster Jewish Community Center Ass'n, 503 F.3d 217 (2007) ...
```

## How it uses Relate

- **Mode: directory.** The store is `data/redline-us/`, opened read-only.
- **Relate features it leans on:** Cypher multi-hop traversals; full-text indexes on case names and on
  a *relationship* property (the courts' parentheticals on `CITES`), which is how `find_authority`
  searches; and transactions on a read-only connection: Relate accepts the writes, answers queries
  against them, and refuses to commit, which makes `what_if_overruled` safe on the committed store.
- **Why this mode:**
  - *Persistent and inspectable.* Judges and users get the whole graph in the repo, with no
    download and no server.
  - *Small enough to commit.* The directory store is 51.6 MB of Parquet files, none over 50 MB. The
    same graph written as one `.rl` file measured about eight times larger, because a single file
    keeps the space its write log and earlier snapshots once used (8.6 MB against 73.8 MB for the
    Supreme Court alone). `relate clone data/redline-us redline-us.rl` gives a compact single file
    when one is wanted.
  - *Read-only and local.* A law firm cannot paste a client's draft into a cloud service. Redline
    opens the store read-only in-process and sends nothing anywhere. Tests confirm the store's files
    are byte-for-byte unchanged after checking every test brief.
- **What the graph models:**

```
(:Reporter)-[:HAS_VOLUME]->(:Volume {last_page, order_pages})-[:CONTAINS]->(:Case {first_page, last_page})
(:Case)-[:CITES {weight, parenthetical}]->(:Case)            983,247 citations
(:Case)-[:OVERRULES {partial, topic}]->(:Case)              144 overrulings
(:Case)-[:DECIDED_BY]->(:Court)
(:Citation {text: "93 S.Ct. 705"})-[:CITATION_OF]->(:Case)  parallel citations
```

Coverage: every *United States Reports* case to 2014 (vols. 1–572) and every *Federal Reporter,
Third Series* case (vols. 1–935, 1990–2019). Details, sources and licences: [docs/DATA.md](docs/DATA.md).

Speed on the committed store (Apple Silicon laptop, median of 20 runs): checking a brief takes
17–45 ms; finding every case that rests on *Chevron* takes 1 ms at one hop (5,082 cases), 14 ms at
two (18,224), 86 ms at three (58,574).

## Setup and run

Prerequisites: Python 3.11+ and [uv](https://docs.astral.sh/uv/) (or plain `pip`). No API keys.

```bash
git clone <this repo> redline && cd redline
make setup          # or: python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
make run            # http://127.0.0.1:8000
```

Open http://127.0.0.1:8000 for the overview, or go straight to http://127.0.0.1:8000/app: a sample
brief is loaded and checked. Click any citation to see its evidence graph, what it stands on, the
Cypher behind the verdict, its repair, and a what-if. The **Find authority** tab searches for real
cases by proposition. http://127.0.0.1:8000/replay replays real sanctions cases.

From the command line:

```bash
.venv/bin/redline check tests/fixtures/briefs/mata.txt     # exits 1 if anything is fabricated
.venv/bin/redline check - < my-brief.txt --json --as-of 2023  # good law on the filing date?
.venv/bin/redline authority "proposition" --circuit Ninth   # real authority, in the courts' words
.venv/bin/redline what-if US:545:967 --brief my-brief.txt   # overrule Brand X, then roll back
make test                                                 # 92 tests against the committed store
make bench                                                # every benchmark -> docs/BENCHMARK.md
make verify                                               # independent reimplementation + mutation tests
```

As MCP tools for an agent (`check_citations`, `get_case`, `search_cases`, `coverage`). Open Claude
Code in this folder and it finds them through `.mcp.json`, along with the `cite-check` skill
(`.claude/skills/cite-check/`), which tells the agent what to do with each verdict. Elsewhere:

```bash
claude mcp add redline -- "$PWD/.venv/bin/redline" mcp     # stdio
# or, with `make run` going, point any MCP client at http://127.0.0.1:8000/mcp/
```

HTTP API: `POST /api/check {"text": "...", "as_of": 2023}`, `GET /api/authority?q=&circuit=`,
`POST /api/what-if {"case_id": "..."}`, `GET /api/related?ids=`, `GET /api/suggest?name=`,
`GET /api/case/{id}`, `GET /api/search?q=`, `GET /api/coverage`.

Hosted copy: `docker build -t redline . && docker run -p 7860:7860 redline` runs the same app, API and
MCP over HTTP; [docs/DEPLOY.md](docs/DEPLOY.md) puts it on Hugging Face Spaces.

## Where the data lives

`data/redline-us/` is the Relate store, committed to this repo. Inspect it directly:

```bash
# Which case owns the page Varghese claims?
.venv/bin/redline query "MATCH (v:Volume {key:'F3d:925'})-[:CONTAINS]->(c:Case)
  WHERE c.first_page <= 1339 AND c.last_page >= 1339 RETURN c.name, c.court, c.first_page, c.last_page"

# What overruled Roe and Chevron?
.venv/bin/redline query "MATCH (a:Case)-[:OVERRULES]->(b:Case) WHERE b.id IN ['US:410:113','US:467:837']
  RETURN b.name, a.name, a.cite"

# Which overruled cases do appeals courts lean on most?
.venv/bin/redline query "MATCH (c:Case {reporter:'F.3d'})-[:CITES]->(o:Case)<-[:OVERRULES]-(by:Case)
  WHERE by.year >= c.year RETURN o.name, by.name, count(DISTINCT c) AS n ORDER BY n DESC" --limit 10

# What did the Fifth Circuit say when it relied on Chevron?
.venv/bin/redline query "MATCH (c:Case {id:'F3d:920:999'})-[r:CITES]->(o:Case {id:'US:467:837'})
  RETURN c.name, r.weight, r.parenthetical"

# Three hops out from Chevron
.venv/bin/redline query "MATCH (t:Case {id:'US:467:837'})<-[:CITES]-(m:Case) WITH DISTINCT m
  MATCH (m)<-[:CITES]-(n:Case) WITH DISTINCT n MATCH (n)<-[:CITES]-(a:Case) RETURN count(DISTINCT a)"
```

With the Relate CLI installed, `relate --database data/redline-us --read-only` opens the same store.

To rebuild it from the public sources (about 2.4 GB of downloads, then 90 seconds):

```bash
make data           # Caselaw Access Project metadata + Wikipedia's overruling list -> data/redline-us/
make pack           # optional federal pack: adds 1.2M appeals-to-appeals citations (65 MB, not committed)
```

## How well it works

Full method and every number: [docs/BENCHMARK.md](docs/BENCHMARK.md), regenerated by `make bench`.

- **It rarely cries wolf.** On a fresh sample of 495 published opinions it had never seen, its first run
  called 9 of 31,877 real citations fabricated (0.028%); those 9 led to fixes. Across both opinion samples
  (60,437 citations), and on 200 F.2d opinions (9,404 citations), it now calls none of them fake. Every
  remaining flag is a citation the digitized text really gets wrong, such as `147 F.8d 1344`, where the
  scan read 3 as 8. F.2d citations are verified and status-checked, but not yet called fabricated: on
  that sample, older citation styles ("Smith v. United States, 5 Cir., 1960") caused 21 false alarms
  until fabrication was turned off for F.2d.
- **It catches what it can prove.** On LePhantomCite (Princeton, 2026), every citation to a reporter series
  that never existed was caught (129 of 129), with no unexplained false alarms on either split. It also
  found 10 real typos in the original briefs that the dataset does not label.
- **It works on real sanctions cases.** Of 86 citations that US courts found fabricated and that fall
  within Redline's data, it proves 47 fake from page evidence alone.
- **It helps an AI drafter.** Asked to cite circuit authority from memory, Claude Sonnet filed a
  provably wrong citation in 4 of 72 briefs with no help and 5 of 72 when told to verify its
  citations; 2 of 72 with Redline's check over MCP, and **0 of 72 (0 of 935 citations)** with the check
  plus `find_authority`. A small sample, not statistically significant (p = 0.25 against the warning),
  and the full toolset costs about four times as much per brief. Without tools, the same model said 26
  of 142 overruled Supreme Court decisions were still good law.
- **It works on real sanctions cases, filing by filing.** Of 66 sanctioned filings with a citation in
  Redline's data, 38 contain one Redline proves fabricated: it would have flagged them before filing.
  See `/replay`.
- **An independent implementation agrees.** `bench/crosscheck.py` reads the store's Parquet files
  without Relate or Cypher and recomputes page ownership (264,100 lookups) and what each case stands on
  (15,685 cases): 0 disagreements. `bench/mutations.py` removes each of 12 safeguards in turn; the tests
  catch all 12.
- **It knows its limits.** Agents catch more (GPT-5 found every injected wrong name), but flag 11–25% of
  correct citations. Redline is meant to sit underneath an agent as a tool, not replace it.
- **It audits its own data.** Courts cite 4,056 pages as the start of a case where the Harvard data has
  none, 1,895 of them inside another case. Redline protects those pages and does not use the volumes
  around them as proof.

## Limits

- Coverage ends in 2019 for F.3d and 2014 for the Supreme Court. Later Supreme Court cases appear
  only when the overruling list names them (*Dobbs*, *Loper Bright*).
- State reporters, F. Supp., F.2d, F.4th and Westlaw citations are **unverifiable**: Redline says so
  and never calls them fake, unless the series itself was never published.
- Pages after the last opinion in a volume (order lists, tables of unpublished decisions), short-form
  names it cannot match, and "In re" captions come back **unverifiable**, not fabricated.
- Overrulings come from one curated list of explicit Supreme Court overrulings. Lower-court
  reversals and implicit abrogation are not modelled yet.
- Redline checks that a citation exists and what it stands on. It does not yet check that the case
  says what the brief claims.

## Declarations

Relate features, third-party code and data, AI tools used, and when the work was done:
[docs/DECLARATIONS.md](docs/DECLARATIONS.md).

## Licence

Code: MIT. Case data: Caselaw Access Project, Harvard Law School Library (released without
restriction). Overrulings: Wikipedia, CC BY-SA 4.0.
