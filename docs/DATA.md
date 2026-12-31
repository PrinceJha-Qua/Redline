# Data

Everything in Redline's stores is rebuilt from public sources with `make data` (core store) and
`make all-cases` (every case). Nothing is hand-edited.

## Sources

| Source | What Redline takes | Licence |
|---|---|---|
| [reporters-db](https://github.com/freelawproject/reporters-db), Free Law Project (ships with eyecite) | Which reporter series exist, to prove "982 N.E.4th 701" impossible | BSD |
| [Caselaw Access Project](https://static.case.law), Harvard Law School Library: *United States Reports* (vols. 1–572, 1754–2014) and *Federal Reporter, Third Series* (vols. 1–935, 1990–2019) | Every case's name, court, date and page range; parallel citations; the citations each opinion makes, already resolved to case ids; the court's parenthetical on a citation | Released without restriction (March 2024) |
| [CourtListener bulk data](https://www.courtlistener.com/help/api/bulk-data/), Free Law Project, release 2026-09-30 | Volumes the Harvard data does not reach: case names, dates, courts, how long each opinion is, the page numbers printed inside it, and how 1.4 million opinions since 2020 cite other cases | Free of known copyright restrictions |
| [Wikipedia: List of overruled United States Supreme Court decisions](https://en.wikipedia.org/wiki/List_of_overruled_United_States_Supreme_Court_decisions), which follows the Library of Congress table | 144 explicit overrulings, including 6 partial ones | CC BY-SA 4.0 |
| Every opinion in the [Caselaw Access Project](https://static.case.law), all 40,622 volumes, and CourtListener's opinions | 18,742 cases a later opinion calls overruled, abrogated or disapproved, with the sentence that says so | Released without restriction; free of known copyright restrictions |
| [Table of Supreme Court Decisions Overruled by Subsequent Decisions](https://constitution.congress.gov/resources/decisions-overruled/), Congressional Research Service | 292 overruled decisions (`data/congress_overruled.tsv`). 105 of the cases are in neither of the two lists above | A work of the U.S. Government |

Downloads land in `data/raw/` (about 2.4 GB, not committed). `ingest/fetch_cap.py` is resumable
and refuses truncated files.

## Coverage

| Reporter | Volumes | Years | Cases in the store | Complete |
|---|---|---|---|---|
| U.S. | 1–572 | 1754–2014 | 29,144 opinions of 300 words or more | yes: every page of every volume is mapped |
| F.3d | 1–935 | 1990–2019 | 141,484 | yes |
| 22 reporters from CourtListener | see below | 2013–2026 | 192,283 | no: a case Redline lacks is unverifiable |

A page map lets Redline call a citation **fabricated**: when the page belongs to a different case,
or a different case starts on it, the citation cannot be right. Outside these reporters a citation is
**unverifiable**, never fabricated.

### Checking the page maps against the courts

The Harvard data is not perfect. Some volumes are missing cases, and a few have page numbers shifted
against the printed books. `bench/pagemap_audit.py` finds this from the data itself: every opinion
lists the citations it makes, including ones CAP could not link to a case. When two or more courts
cite a page as the start of a case and the data has no case starting there, the page map is wrong at
that point. 4,056 such pages exist; 1,895 fall inside another case.

The store builder uses the audit two ways:

- each volume records those pages (`cited_starts`); a citation to one is never called fabricated;
- a volume with 2 or more such pages inside other cases, or 10 or more in all, is marked
  `complete: false` and never used to prove a fabrication.

Trusted volumes: 844 of 935 in F.3d, 352 of 572 in U.S. Reports. Volume 925 F.3d, where
*Varghese* points, is trusted: courts cite every one of its cases where the data says they start.

Short U.S. Reports entries (under 300 words) are almost always one-line orders such as
"certiorari denied". They are not stored as cases, but their pages are recorded on the volume
(`order_pages`) so a citation to one is not mistaken for a fabrication.

Supreme Court decisions after volume 572 (2014) appear only when the overruling list names them,
for example *Dobbs* (597 U.S. 215) and *Loper Bright* (603 U.S. 369). They are stored with
`stub: true`: name and citation, no citations of their own.

## 2020 to now

The Harvard data stops around 2019. `ingest/extend_store.py` adds the volumes after it, built from CourtListener.
The page maps are in git (`data/modern/`, 8 MB), so adding them to a store takes under a minute and no download:

```
make extend                                              # the store in this repository (already done)
make extend EXTEND=data/redline-us-all.sqlite            # an all-cases store built before this: a volume it already has is kept
```

`make modern` rebuilds the maps from the source. It streams CourtListener's 55 GB opinions file once and needs about
40 GB of free disk and about 3 hours.

| Reporter | Volumes | Cases | Known only from citations | Proves fakes |
|---|---|---:|---:|---|
| F. Supp. 3d | 1–834 | 48,443 | 11,425 | yes |
| F.4th | 1–186 | 15,910 | 2,960 | yes |
| So. 3d | 260–429 | 9,760 | 1,739 | yes |
| S.W.3d | 565–735 | 7,406 | 4,052 | yes |
| F.3d | 936–999 | 7,345 | 668 | yes |
| Cal. App. 5th | 1–113 | 2,939 | 295 | yes |
| U.S. | 573–608 | 836 | 133 | yes |
| Cal. 5th | 1–18 | 438 | 52 | yes |
| N.Y.S.3d | 91–233 | 20,963 | 139 | no |
| A.D.3d | 157–237 | 18,575 | 102 | no |
| P.3d | 430–587 | 17,473 | 1,192 | no |
| N.E.3d | 115–280 | 10,517 | 799 | no |
| A.3d | 200–357 | 9,011 | 2,149 | no |
| N.W.2d | 920–999 | 6,619 | 896 | no |
| F. App'x | 739–877 | 5,511 | 5,504 | no |
| S.E.2d | 820–926 | 4,572 | 849 | no |
| B.R. | 590–677 | 1,694 | 790 | no |
| S. Ct. | 134–149 | 1,417 | 629 | no |
| N.Y.3d | 30–44 | 1,011 | 61 | no |
| Cal. Rptr. 3d | 240–329 | 1,006 | 58 | no |
| N.W.3d | 1–36 | 465 | 407 | no |
| Fed. Cl. | 135–179 | 372 | 372 | no |

CourtListener does not have every case, so these maps work differently from the Harvard ones:

- **Where a case starts** comes from CourtListener, or from the courts. When opinions in at least 3 separate lawsuits
  and 2 courts cite the same name at a page CourtListener lacks, Redline adds the case and marks it `attested`
  with the number of opinions. 35,271 cases are known this way, and every answer about one says so.
- **How far a case runs** is a lower bound (`sure`), never a guess: the page numbers printed inside the opinion, its
  length at the densest printing measured for that reporter, or a page two opinions cite inside it.
- **A page proves a fake only inside that bound.** Between it and the next known case, Redline answers "unverifiable".
- **Pages courts cite as a start** that do not become a case, pages with short orders, and appeals decided together
  under two names never prove a fake.
- **Each reporter earns it.** Fabrication is proved only in reporters with 1,500 or more real citations in the
  held-out test and no Redline error ([results](BENCHMARK.md)).

Known only this far: opinions CourtListener released by 2026-09-30, and state cases thin out after 2020.

## The citation directory

`data/directory/` answers the citations the store has no page map for. It is two SQLite files on disk, looked up by key, so
it costs a server no memory. Redline runs without it, and then says it cannot check those citations.

| File | Size | Holds |
|---|---|---|
| `citations.sqlite` | 655 MB | 12,624,766 citations of 7,489,408 cases, in 1,274 series |
| `lawsuits.sqlite` | 1,039 MB | 19,123,477 lawsuits by court and docket number |

- **Listed by CourtListener:** 11,352,699 citations. Parallel reporters ("123 P.2d 456"), Westlaw and Lexis numbers, the numbers
  states give their own opinions ("2021 IL App (1st) 200123") and hundreds of smaller reporters.
- **Written by the courts:** Redline has no access to Westlaw or Lexis. Judges who cite a Westlaw number write the case name, docket
  number, court and date next to it, so 10.9 million opinions give the rest. A name known from one lawsuit only
  counts if the opinion was written before 2023, when chatbots began to invent citations.
- **Lawsuits:** when nobody has listed a Westlaw or Lexis number, Redline looks up the docket number. The answer stays
  `UNVERIFIABLE`, with the reason `lawsuit_found` or `docket_differs`. Bankruptcies, warrants and criminal cases without an opinion are
  left out.

The directory can only turn an answer into `VERIFIED` or explain an `UNVERIFIABLE`. It never makes anything `FABRICATED`.

`make directory` builds it after `make modern-fetch` and `python -m ingest.attest` (about 1 hour, 7 GB of memory).

### How much of what judges cite is covered

`make coverage` checks every full case citation in opinions since 2020 that were held back from the data (one in 20, chosen by id).

| Citations to | Checked | Before the directory | Now |
|---|---|---|---|
| State reporters | 35,363 | 64.8% | 89.5% |
| Federal appeals courts | 32,077 | 96.6% | 97.2% |
| Supreme Court | 15,077 | 94.0% | 94.9% |
| Westlaw numbers | 12,816 | 0.0% | 68.9% |
| Official state numbers | 5,568 | 0.0% | 88.6% |
| Federal trial courts | 5,038 | 92.7% | 96.2% |
| Lexis numbers | 1,001 | 0.0% | 38.3% |
| **All** | **106,940** | **68.0%** | **89.9%** |

For another 1.8% the lawsuit is confirmed by its docket number. 104 were called fabricated, against 132 without the directory, and no
new one. Nearly all are typing mistakes in the opinions; every one is listed in `bench/results/coverage.json`. `bench/results/coverage_before.json` is the run without the directory.

## The two stores

| | Core store `data/redline-us.sqlite` | All-cases store `data/redline-us-all.sqlite` |
|---|---|---|
| Committed to git | yes, compressed (`.xz`, 41 MB) | no; `make all-cases` builds it |
| Cases | 363,197 | 6,708,012 |
| Citations between cases | 987,792: all by the Supreme Court and F.3d to the Supreme Court, and later ones to overruled cases | the same, and every citation of an overruled case |
| Size on disk | 157 MB | 1.3 GB |

Both have the same tables, so either answers every question. When the all-cases store gives the verdicts, Redline still takes research and what-ifs from the
core store, because a what-if copies its store into memory.

## Opinion texts (for quote checking)

The store holds where a case is printed, not what it says. The words are in SQLite files under `data/opinions/`:

| File | What | In git |
|---|---|---|
| `core.sqlite` | the 1,000 Supreme Court cases that courts cite most (vols. 1–572), and how many of them use each word | yes, 20 MB |
| `court_quotes.db` | the words that 3 or more opinions quote from a Supreme Court case or a core case, and 6 or more from any other: 416,259 wordings of 101,250 cases, read out of 85% of CourtListener's opinions (`ingest/court_quotes.py`) | yes, 22 MB |
| `local.sqlite` | whole volumes you add with `redline opinions add F3d:925` | no |

The two opinion files come from the Caselaw Access Project's page for each case, with its page numbers, footnotes and who wrote each
opinion. `python -m ingest.opinions core` rebuilds the committed file in about 3 minutes.

`court_quotes.db` has one table, `q(k, w, n)`: the case ("360 US 264"), a wording courts credit to it, and how many opinions
print it. Where the brief and Redline's copy differ and other courts print the brief's words at least five times as often, the
copy is taken for misprinted and the quotation is not flagged. Where they print the copy's words, the flag says how many do.

## Tables


| Table | One row for |
|---|---|
| `reporters` | a series: its years, volumes, and whether it can prove a citation fake |
| `volumes` | a volume: its pages, `order_pages`, `cited_starts`, and whether its page map is trusted (`complete`) |
| `printed` | a case: its volume, first and last page, name, court, date, and `status` when it is overruled |
| `cites` | a case citing a case, how often (`weight`), and the court's own words about it (`parenthetical`) |
| `overrules` | a case overruling a case, whether in part, and where that is from |
| `cited` | how many cases cite a case |
| `walked` | the number (`n`) of a case id, for the cases that cite or are cited in the store |
| `parallels` | a parallel citation: "93 S.Ct. 705" |
| `names`, `said` | full-text indexes of case names and of the parentheticals |
| `meta` | what the store is: pack, date built, counts, sources |

The views `cases` (look up by `volume`) and `every_case` (by `n`) spell out each case's id and citation.

Case ids are `<reporter>:<volume>:<first page>`, such as `US:410:113` or `F3d:925:1291`. When two
opinions start on the same page, the longer one keeps the plain id and the others get `.2`, `.3`.

`cited_by` counts distinct citing cases.
`status` is `overruled` or `overruled in part` where the overruling list says so.

## Overrulings from every court

`data/renumbered.json` (`python -m ingest.renumber`) lists 15,867 cases that the Harvard data puts on the wrong page, in 897 volumes: 350 F.3d is 52 pages off
from page 132 on, and six early volumes of the U.S. Reports are scans of another printing. The step moves them to the page courts cite, in both stores. A case is on the
list when its official citation in the same data disagrees with its first page and later opinions cite the new page. The head of `ingest/renumber.py` has the
whole rule. The step also joins 55 cases that `data/us_missing.json` had added because the scan's copy stood elsewhere.
`python -m ingest.cited_pages` found 13,497 of them, more than half in the Louisiana Reports, by counting which of the two pages later opinions cite.

CourtListener has slips of its own: it lists 1992 cases of 978 F.2d under 978 F.3d too. `ingest/modern_maps.py` leaves out a listing whose year is more than three
years from the volumes around it, unless an opinion cites it there. *United States v. Washington* (1987) really is at 18 F. Supp. 3d 1123.

`data/us_missing.json` (`python -m ingest.missing_us`) lists 698 Supreme Court cases that the Harvard scans lack or file among one-line orders:
*Bivens*, *Reynolds v. Sims*, *Massiah*, *Buckley v. Valeo*. CourtListener lists each one at its page, and at least two later opinions cite
it there by name (one is enough where courts are known to cite a start the scan lacks, and none is needed for a case on Congress's table of
overruled decisions). The store builder adds them. They verify citations and never prove one fake, and what cites them is not known.

Two small lists help weigh a case name. `data/name_words.json` (`python -m ingest.name_words`) says how common the commonest words of
case names are, so "In re" or "State" alone never makes a match. `data/contested.txt.gz` (`python -m ingest.contested`) holds 32,789 names
that two or more court opinions have cited at a page where Redline has another case. Redline then leaves the citation for a person instead of calling it
fabricated. The list never verifies anything, because courts copy each other's typing errors.

`data/pagemap_audit.json` (`bench/pagemap_audit.py`) lists stray pages: pages that two or more courts cite as the start of a case where the data
has none. Redline never proves a fake on such a page, in the case around it, or within five pages of it. The rest of the volume can still prove
one: in 1.7 million real citations to volumes with stray pages, the name disagreed with the map no more often than in volumes without. A volume is
distrusted whole when more than 20 stray pages fall inside other cases (258 A.D.2d has 124), and so is 107 F.3d, whose names are on the wrong
cases in the source. `redline/verify.py` holds the rule (`_sound_here`).

`data/treatments.json.gz` holds 18,742 cases, whichever store is in use: 2,989 overruled or abrogated outright, 13,941 in part or on
other grounds, 1,812 disapproved. `python -m ingest.treatments` reads them from what opinions say themselves, in two ways: the
history courts add to a citation ("abrogated by Bell Atl. Corp. v. Twombly, 550 U.S. 544 (2007)") and the overruling court's
own announcement ("we overrule Griffin v. State, 533 So.2d 444"). A sentence counts only when Redline verifies the overruled
case, the overruling case is named and not older, and its court had the power to overrule. A claim about a Supreme Court case
needs two opinions, or the Supreme Court's own.

| What courts say | Status |
|---|---|
| overruled, abrogated | `overruled` |
| the same "in part", "to the extent", or "on other grounds" | `overruled in part`, and the reason says which |
| disapproved | `caution` |
| "should be overruled", "abrogated by statute", a dissent's announcement | nothing |

When opinions differ, the overruling court's words decide, and otherwise what most opinions say.

**Overrulings since 2019.** The Caselaw Access Project ends around then, so the same sentences are also read in CourtListener's opinions
(`scan-recent` and `recent`). All of its opinions in the public file are read. They add an overruling
since 2019 to 1,663 cases and change nothing that was there, except that rows where an unpublished opinion
is said to undo a published one are dropped. One opinion in 20 was left out of the build: of the 230 cases those
opinions call overruled since 2019, Redline knew 11 before and knows 195 now (85%). Three samples of 100 new rows
were read by hand. The first had two mistakes (the next citation taken for the overruling case, and "in other part" read as outright). The second
had two (the first kind again, and a court's mistyped "261 A.2d 381" for 261 A.3d 381). After those kinds were fixed, the third had one, another
mistyped citation, with the right case and year. As the list grew, 80 and
then 60 more were read: one each was wrong (a statute's work credited to a court, and a Texas court said to overrule a federal one). Of the last 54, all
read, two credited the wrong later case, because the right one was named only in short. All these kinds are
fixed now and are tests.

**Older overrulings in the same opinions.** They also report what was overruled before 2019. `recent` adds those too, for 2,317 cases
that were not on the list at all, and only when the overruling case is one Redline verifies. In the opinions left out, 873 cases are called
overruled before 2019: the list knew 612 of them and knows 794 now (91%). All of 100 new rows drawn at random said what the court's sentence says.

**Congress's table.** The Congressional Research Service lists the Supreme Court decisions that later decisions overruled. Redline verifies all
292, and 105 of the cases were not marked as overruled, because no opinion it had read says so in words. `python -m ingest.treatments congress` adds them. Their
reason names the table, quotes no court, and tells the reader to check how much of the case is gone: the table lists *Texas v. White*,
which courts still cite on other points. The table was copied from the data of [Zhang, Savelka and Ashley (2025)](https://arxiv.org/abs/2510.20941), since
Congress's site was out of reach, and stops in 2024.

**How often the older rows are right.** Of 100 rows drawn at random and read by hand, 98 were right; the two mistakes are fixed and are now
tests. Another 60 of the overruling courts' own announcements were all right. **How much it finds:** 433 cases that Redline
verifies are called overruled or abrogated in the opinions of the benchmark's sample. With all 157 volumes those opinions came
from left unread, Redline still warned on 354 of them (82%); before, it warned on 22. With every volume read it warns on 415 (96%),
so most of the rest are cases whose overruling only one opinion mentions. The check and the reading were done by the same hand, so an independent test belongs in the benchmark.

## Measured on the core store

Apple Silicon laptop, `python bench/scale.py`, 20 runs per row.

| Question | Cases returned | Median |
|---|---|---|
| Cases that cite *Chevron* (1 hop) | 5,082 | 0.8 ms |
| … or cite a case that does (2 hops) | 18,224 | 14 ms |
| … 3 hops | 58,574 | 86 ms |
| Appeals-court cases citing any overruled Supreme Court case | 12,096 | 16 ms |
| … through one intermediate case | 74,710 | 281 ms |

Build: about 2 minutes from the downloads. Store size before the volumes since 2020: 51.6 MB (it holds each case's full caption,
so co-defendants and relators the short name drops can still be matched).

## Measured on the federal pack

Same machine and runs. The extra appeals-to-appeals citations widen every hop.

| Question | Cases returned | Median | Worst |
|---|---|---|---|
| Cases that cite *Chevron* (1 hop) | 5,082 | 0.8 ms | 2.3 ms |
| 2 hops | 33,225 | 33 ms | 38 ms |
| 3 hops | 99,006 | 255 ms | 283 ms |
| Appeals-court cases resting on an overruled Supreme Court case, through one intermediate case | 91,714 | 422 ms | |

Build: about 2 minutes from the downloads.
