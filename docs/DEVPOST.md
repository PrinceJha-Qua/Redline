# Redline: Devpost submission

Each section below matches a field on the Devpost form.

---

## Elevator pitch

Redline checks every case citation in a brief against 6,707,717 published US cases in one Relate graph. It proves which citations are fabricated, flags overruled law, and offers the real case, in Word, in the browser, or inside your AI tools.

---

## Project story

### Inspiration

In *Mata v. Avianca* (S.D.N.Y. 2023), two lawyers filed a brief citing *Varghese v. China Southern Airlines*, 925 F.3d 1339. The case does not exist; an AI tool had invented it, and the court sanctioned them. It was the first famous case, and far from the last:

- **≈2,400 court decisions** now involve AI-fabricated content ([Damien Charlotin's AI Hallucination Cases database](https://www.damiencharlotin.com/hallucinations/), December 2026).
- **Courts have lost patience.** The Sixth Circuit fined two attorneys **$15,000 each** in *Whiting v. City of Athens* (March 2026) and referred them for discipline ([report](https://www.theleveragedyears.com/ai-regulation-news/us-sixth-circuit-whiting-ai-citation-sanctions-2026)).
- **The professional tools are not immune.** Stanford found that Lexis+ AI, Westlaw AI-Assisted Research and Ask Practical Law AI hallucinate **17–33%** of the time ([Magesh et al., *Journal of Empirical Legal Studies*, 2025](https://law.stanford.edu/publications/hallucination-free/)).
- **The duty is clear.** ABA Formal Opinion 512 (July 2024) says lawyers must independently verify AI output, and must protect client confidences when they use it.

A fake citation is not a matter of opinion. A citation is a pointer to a page in a printed book. If you know which case occupies every page of every volume, you can **prove** that a citation points at someone else's case, without asking any model. That is a graph problem, so we built the graph, for every published US case.

### What it does

Redline gives every citation one of three verdicts:

- **Fabricated.** The citation cannot be correct. For *Varghese*: *"Page 1339 of 925 F.3d is inside J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019), which runs from page 1291 to 1349. No case named Varghese is in volume 925."*
- **Verified**, with a status: **good law**, **overruled**, or **caution**. Caution means the case relies on a decision later overruled. Redline shows the chain and the court's own words.
- **Unverifiable.** Redline cannot prove it either way. It never calls such a citation fake.

Every verdict comes from a graph query, and the interface shows the Cypher behind it. No language model decides a verdict. Redline also offers the real case for a fabricated citation (picking the one from the court the brief names, when several share the name), judges by the law on the filing date, and answers "what if this case were overruled?".

It works where lawyers and their tools already are:

- **Paste a brief** into the checker, with an evidence graph for every citation.
- **Upload a Word file and get it back redlined.** Fabricated citations become tracked deletions, the real case is inserted, and every flag carries its evidence as a margin comment. Accept or reject in Word.
- **Redline Lens**, a browser extension, marks every citation on any page, including ChatGPT and Claude answers as they stream. By default it talks to Redline on your own machine.
- **AI tools** call it over MCP (Claude Code, Claude Desktop, Cursor), through an OpenAPI schema (ChatGPT custom GPTs), or over HTTP. `find_authority` gives a drafting agent real cases for a proposition, in the words of the courts that cited them, so it cites from the graph instead of from memory.

### How we built it

**The graph.** The data is every published US case in the Caselaw Access Project (Harvard Law School Library): 6,585,543 cases in 387 federal and state reporters, 40,120 volumes. The volumes since 2020 come from CourtListener and bring it to 6,707,717 cases in 390 reporters. The overrulings are the Supreme Court's express overrulings, from the Library of Congress list.

```
(:Reporter)-[:HAS_VOLUME]->(:Volume {starts[], ends[], ids[], names[], ...})
(:Volume)-[:CONTAINS]->(:Case)                    only for cases a graph query walks
(:Case)-[:CITES {weight, parenthetical}]->(:Case)  every citation into an overruled case
(:Case)-[:OVERRULES {partial}]->(:Case)            144 overrulings
```

**Fitting it in Relate.** Brute force (every case a node, every citation an edge) used 3.6 GB for just 445,773 cases. We measured where Relate's memory goes:
- about 750 B per node, plus about 100 B per property
- about 245 B per edge
- about 375 B for a case kept as entries in its volume's lists

Then we built four store shapes and measured each. The winner keeps the graph where there are relationships and compact page maps where there are none:
- only 1.9% of cases are nodes
- edges exist only where a verdict reads them

All 6.6 million cases serve in **about 6 GB, at 1.1 ms per citation** (95th percentile), the same speed as at 445,773.

**Proving nothing changed.** An equivalence harness compared 1,506,331 answers (every page lookup, every case's status, 288 agent-written briefs) between the shrunken store and brute force: 0 differences. A negative control found 365,458 between stores that do differ. At full scale, a second program rebuilt all 6,585,520 cases and 121,373 caution edges from the raw files without Redline's code: 0 differences.

**Relate features used:**
- Cypher traversals
- list properties for page maps
- a full-text index on a *relationship* property (courts' parentheticals, which `find_authority` searches)
- transactions on a read-only connection: the what-if writes a hypothetical overruling, runs the real checker against it, and Relate refuses to commit, so the store stays byte-for-byte unchanged

**Six decisions that made it work.**
1. **A citation is a pointer, so a wrong one is proof.** Redline never asks a model whether a case exists; it looks up who owns the page.
2. **A wrong "fabricated" is worse than a miss.** Every doubt goes to *unverifiable*. A reporter earns fake-proving only after 1,500+ real citations to it with zero false alarms: 14 of 390 have.
3. **The graph where relationships live, lists where they don't.** Only 1.9% of cases are nodes. That is what fits 6.6 million cases in about 6 GB.
4. **Prove the shrink changed nothing.** 1,506,331 answers compared with brute force: 0 differences.
5. **Trust nothing, cross-check everything.** Independent code rebuilds all 6.6 million cases from raw data; mutation testing removes each safeguard in turn.
6. **Read the database, not just the docs.** We found a query-planner cliff in Relate, bisected it, worked around it, and reported it (below).

**Private by construction.** Lawyers owe their clients confidentiality, so Redline runs where the brief already is.
- **No network while checking.** All 6.7 million cases are local.
- **Nothing kept.** No brief text in logs, and uploads never touch the disk.
- **Nothing sent elsewhere.** Pages ship with a Content-Security-Policy that lets them talk only to their own server.
- **Each guarantee is a test** in `tests/test_privacy.py`, including a control test that the network guard really fires.

**Stack.** Python, eyecite, FastAPI, the MCP Python SDK, python-docx, and a Manifest V3 Chrome extension. Claude Code wrote much of the code, under our direction and review.

### Does it work?

Every number is regenerated by a script and published with the first-run failures:

- **Real sanctioned filings.** Of 285 US filings in which a court found fabricated case law within Redline's data, Redline proves a citation fabricated in **83**: 101 citations, from page evidence alone.
- **It rarely cries wolf.**
  - **0 false alarms** in 69,841 citations from 1,195 published opinions, including a 495-opinion holdout never used for tuning.
  - **0 false alarms** in 12,029 citations to the 8 reporters added to the proving list, about 1,500 each.
  - Every remaining flag is a typo in the court's own text, confirmed by how the rest of US case law cites that case.
- **220,000 citations with known answers**, built from the court records with no model anywhere: 110,000 real citations across 11 of the proving reporters, and 110,000 fakes, each one detail off a real citation and confirmed fake against the raw data. **0 of the 110,000 real citations were called fake**; 80.8% of the fakes were proved fake, 1.4% passed as real, and the rest were marked unverifiable rather than guessed. The first run found two name-matching bugs, which we fixed and re-gated.
- **LePhantomCite** (Princeton, 2026): 129 of 129 citations to reporter series that never existed were caught.
- **Against a model as the checker.** On the same 390 LePhantomCite excerpts, Claude Haiku asked to check them accused **8 real citations** (each confirmed real in the court records); Redline accused **0**. The model catches more kinds of error, and it should: the two are built to work together.
- **It helps an AI drafter.** Asked for circuit authority from memory, Claude Sonnet filed a provably wrong citation in 4 of 72 briefs with no help and 5 of 72 when told to verify; Claude Haiku in 6 and 4 of 72. With Redline's check plus `find_authority`, both were **0 of 72**. In state appellate courts, Haiku went from 9 of 72 with no help to **2 of 72** with Redline. Small samples (p = 0.125 to 0.5), presented as a direction, not a proof.
- **Mutation testing:** each of 16 safeguards removed in turn; the tests catch all 16.

### Challenges we ran into

- **Memory, not disk, was the limit.** Relate keeps the graph in memory, so 50 MB on disk became 1 GB of RAM. We had to measure Relate's cost per node, property and edge before we could design a store that held 6.6 million cases.
- **A query-planner cliff.** One caution query went from 0.2 ms to 274 ms as the graph grew. We bisected it from real data: it appears once any node has 256 or more outgoing edges. It is still present in Relate 1.5.0, at up to 1,739×. We reported it with a self-contained repro as [relatedb/relate#1163](https://github.com/relatedb/relate/issues/1163), and split the query at `WITH` meanwhile.
- **Silent data loss.** Our first streaming build flushed edges before the nodes they matched, and quietly dropped 53,080 of 121,373 caution edges. That is why the raw-data cross-check exists.
- **Precision across 387 reporters.** Old citation styles ("Smith v. United States, 5 Cir., 1960") caused 21 false alarms in F.2d. So a reporter may prove fakes only after a false-alarm test on real citations to it shows none. Ten pass today; the rest verify only, each held back for a named reason.

### Accomplishments that we're proud of

- 6.6 million cases on one machine, proved identical to the brute-force graph and to the raw data.
- 99.6% of 1,155,000 planted fakes stopped (77.8% proved fake, 21.8% sent for checking), and 1 error in 10,471 on 638,743 real citations from volumes nobody had tuned on, with the rules published first and every accusation published.
- A brief comes back from Redline the way a senior partner would return it: redlined in Word, with the evidence in the margin.
- A bug report the Relate team can reproduce in one command.

### What we learned

A citation is a pointer, and pointers belong in a graph. But "a graph" does not mean "a node for everything". Keep relationships where queries walk them, keep lists where they do not, and prove the answers did not change. A claim of zero false alarms is only credible when the misses, the first runs and the null results are published next to it.

### What's next

**From hackathon to product.** About 1.37 million US lawyers ([ABA, 2025](https://www.americanbar.org/news/profile-legal-profession/)) already pay for research seats, commonly $80–$400 per lawyer per month ([Vaquill, 2026](https://www.vaquill.ai/blog/legal-research-costs-what-firms-pay)), and every one of them now has a duty to verify AI output. Redline's path:
- **Free and local:** the checker, CLI and MCP, open source, to earn trust.
- **For firms, per seat:** Word redlining, Redline Lens, and AI-tool integration.
- **For legal-AI vendors:** a verification API that checks every citation their models write. Stanford's 17–33% is their problem too.

One 16 GB server answers for all 6.7 million cases at about 1 ms per citation, so serving costs stay small.

**Next in the product:**
- Read negative treatment from courts' own parentheticals ("overruled on other grounds by…"). They name about 1,000 more overruled cases, which would extend good law beyond 142 Supreme Court overrulings.
- Prove fabrications in more reporters as each passes its false-alarm test.
- Check that a cited case says what the brief claims.

---

## Built with

relate, neo4j, cypher, python, fastapi, uvicorn, model-context-protocol, eyecite, reporters-db, caselaw-access-project, python-docx, chrome-extension, parquet, pyarrow, docker, claude-code, claude, javascript, html, css, pytest, uv, github-actions

---

## Which Relate mode does your project use?

Directory

## Path to the persistent store in your repo

`data/redline-us/`

## Why did you choose this mode?

Directory stores are Parquet files we can commit and inspect. The core store (U.S. Reports, F.3d, F.4th, F. Supp. 3d and recent state volumes, 70 MB) is in the repository, so a fresh clone runs with no download. The all-cases store (6.6 million cases, 630 MB) is built from public data with `make all-cases`, or downloaded with `make store`. Redline opens both read-only and in process, so a firm's draft briefs never leave the machine. The same graph as a single `.rl` file measured about eight times larger.

---

## Before you submit

- [ ] Add the GitHub topics `relate` (required) and `relate-neo4j-hackathon` to the repository.
- [ ] Make the repository public.
- [ ] Record the 1–2 minute demo video.
- [ ] Confirm the dates in `docs/DECLARATIONS.md` against the hackathon window.
