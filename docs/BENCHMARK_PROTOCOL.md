# The rules of the million-citation benchmark

Written and pushed **before** the first run, so the samples, the scoring and the pass marks cannot be fitted to the
results. The commit that adds this file is the proof of the date. Later changes are listed at the end, never made
silently.

**Engine under test, first run:** commit `b4e5412`, with the all-cases store of December 23, 2026
(`redline-us-all-hybrid.tar.gz`). No rule in `redline/` may be changed between this commit and the first run. Later
engines are run on the same samples and published *next to* the first run, not in place of it.

## Two questions, never mixed

1. **Does Redline accuse real citations?** Asked on citations judges wrote, in published opinions.
2. **Does Redline let fakes through?** Asked on fakes planted by us, because nobody has a million labelled real ones.

Planted fakes show how Redline behaves on known errors. They do not show how often a flag in a lawyer's brief is right.
That is a third question, answered on real filings Redline has never seen, with a far smaller sample, and always
reported on its own.

## Words

| Word | Meaning |
|---|---|
| **Proved fake** | Redline says FABRICATED and names the real case on that page. An accusation. |
| **Sent for checking** | Redline says UNVERIFIABLE: "check this by hand". Not an accusation and not an approval. |
| **Passed as real** | Redline says VERIFIED. For a planted fake, this is the failure that hurts. |
| **Stopped** | Proved fake or sent for checking. Always shown split into its two parts, and next to the share of *real* citations that are also sent for checking: a tool that sent everything for checking would score 100% here. |

## Track 1: citations judges wrote

- **Frame:** every volume of the Caselaw Access Project (`VolumesMetadata.json`).
- **Draw:** seed `20261229`. 25 volumes from each of the 11 reporters in that project where Redline proves fakes, and
  225 volumes from all its other reporters together, each volume equally likely. Whole volumes, every opinion in them.
- **Left out:** the opinions of the earlier tuning and hold-out samples of `bench/false_alarms.py` (F.3d, U.S., F.2d).
  The smaller per-reporter samples used before cannot be excluded by id here, so a small share of opinions may have
  been seen before.
- **Counted:** every case citation Redline reads in the text, full and short forms. Repeats count, because each is a
  chance to be wrong; the number of different citations is given too.
- **Each FABRICATED verdict is judged**, and is a **court or scanning error** only with evidence:
  1. the same parties, within a year, are in the raw court records at a citation that differs in one thing only (the
     volume, the page or the series); or
  2. the same opinion cites the same case elsewhere at a citation that differs in one thing only; or
  3. the series was never printed, or did not exist in the year cited; or
  4. a reading by hand, with the evidence written down.

  Anything else is a **Redline error**. A flag nobody can settle counts as a Redline error.
- **Known leak, disclosed:** Redline protects pages that two or more courts cite as the start of a case although the
  data has none there. That list was built from these same opinions. The number of verdicts it decided is reported, and
  opinions since 2020, which it never saw, are tested apart (Track 1b, when the coverage data is ready).

## Track 1b: opinions since 2020

- **Sample:** CourtListener opinions since 2020, one in twenty by number, kept out of everything Redline's data was built from.
- Checked, judged and scored as Track 1, on the newest engine. The raw records used for judging end in 2020, so every
  accusation in a newer volume is read by hand, and one that cannot be settled counts against Redline.

## Track 2: planted fakes

- **Source:** the raw court records of the same 11 reporters, with no model anywhere. Seed `20261229`.
- **15,000 of each kind for each reporter**, or as many as the reporter allows:

| Kind | What is changed |
|---|---|
| `wrong_page` | right name and volume, a page of another case |
| `wrong_volume` | right name and page, a volume up to 15 away |
| `digit_typo` | right name and volume, one digit of the page changed |
| `swapped_name` | a real citation under the name of another real case |
| `invented_name` | a real citation under a made-up name (*Mata v. Avianca*) |
| `invented_case` | a made-up name at a random page of a random volume |
| `phantom_series` | a series never printed ("512 F.5th 100") |

- **A fake is used only if it is one:** no case covering that page shares a distinctive word with the name cited.
- **The headline is the plain average over kinds and reporters.** Every kind and reporter is published, worst included.
- **Controls:** 5,000 citations per reporter copied from the records unchanged, and 5,000 with only the year wrong.
  These must verify. They are controls, not evidence for question 1: the store was built from the same records.

## Track 3: quotations and page numbers

- **Volumes:** 240 drawn with seed `20261229` from F.3d (120), F. Supp. 2d (60) and F. Supp. 3d (60), none used by an
  earlier quotation test. The words of every Supreme Court case in volumes 266 to 572 are added first.
- **Real:** every quotation an opinion credits to a case Redline has the words of. Nearly all should match. "Altered" is
  not an error count: courts and scanners do change words, and no sample this size can be read in full.
- **Planted:** in each quotation that matched, one word is dropped, swapped or added, and a negation removed where there
  is one. Each quotation found on its cited page is moved three pages. A change Redline does not notice is a miss.

## Track 4: overruled cases, by the courts' own word

- Every "overruled by" and "abrogated by" that directly follows a citation in the volumes of Track 1.
- Redline is asked about the case so described. The score is the share it reports as overruled, for U.S. Reports and for
  everything else apart. Redline's list covers Supreme Court cases only, so a low score is expected for the rest.

## Track 5: real court filings

- **Sample:** `bench/million/draw_briefs.py`. Case numbers drawn at random in ten federal trial courts, looked up in the
  public RECAP archive. A fixed rule keeps lawyers' filings that argue law. At most four from one case.
- **Every flag is read**: each citation called FABRICATED, and each quotation called ALTERED, WRONG_CASE or NOT_FOUND.
  The reading is by Claude, not by a lawyer, against the filing and the source, and each one is published with its
  evidence so that anyone can disagree.
- **Score:** wrong flags out of all flags, and flags per filing. An undecided flag counts as wrong.
- Once read, these filings are used up: any later engine needs a new draw (another seed) for its own number.

## Statistics

- 95% intervals. For Track 1 the opinion is the unit (bootstrap over opinions), because citations in one opinion are
  not independent. With no errors, the upper limit is the rule of three on *opinions* and on *citations*, both given.
- For Track 2, Clopper-Pearson.
- No result is dropped. A job that fails is rerun; the count that never succeeded is published.

## Pass marks, set in advance

| | Mark |
|---|---|
| Real citations wrongly called fake, of those to reporters where Redline proves fakes | below 1 in 10,000 |
| Planted fakes passed as real | below 2% |
| Planted fakes proved fake | above 80% |

A missed mark is published as missed.

## Changes after the first commit

- **2026-12-29, while Track 1 was running:** Tracks 3, 4 and 5 were written down, before any of them was run.
- **2026-12-29, after reading the first 56 accusations of Track 1:** those showed a kind the rules above do not name: the
  page is right and the *name* is misspelled by the court or the scanner ("Smith v Cari, LLC" for *Smith v. Carl, LLC*).
  It is counted as its own group, and the result is given with and without it. A second automatic rule was added
  *against* Redline: when the raw records do have the named case at that page, it is a Redline error without a reading.
- **2026-12-29, after the first 114 volumes:** three more automatic rules. Two count against Redline (an earlier citation of
  the case read as part of its name; the old "l. c." read as page 1). One is evidence that the text is wrong: a pin cite
  before the first page ("904 S.W.2d 388, 347-48").
- **2026-12-29:** to save time, workers read a volume's lists once instead of once per question. One answer in 50 is
  asked again in Redline's own query, and any difference stops the run. The number compared is in the results.
- **2026-12-29, while the first run was going:** the first 56 accusations were sent to the people fixing Redline, and their
  fixes were merged as `c780698`. So the first run and the second run answer different questions:
  - **First run** (`b4e5412`, seed `20261229`): how good was Redline before it had seen this test?
  - **Second run** (`c780698`, seed `20261230`): how good is it now, on volumes and fakes nobody has looked at? The volumes
    of the first run are left out of the draw. Accusations of the second run are judged by the same rules.
- **2026-12-29:** the draw of real filings asks for 900 cases instead of 300, because the first draw gave too few briefs.
  It was changed before Redline had been run on any of them.
- **2026-12-29, after judging the first run:** a check of the judge itself found two accusations it had wrongly excused,
  because "Wood" counted as the beginning of "Woodall" and "Johnson" of "John". A beginning now counts only where the text
  cuts the word short. Both were read and count against Redline (231 errors became 233).
  Two more were wrongly excused where an old reporter's volume was read as the page ("60 U.S. 19 How. 393"): 235.
- **2026-12-29, 30 jobs into the second run:** one function of the new engine (`_syllables`) took half the running time, so
  the workers use a faster form that skips cases which cannot match. One call in 50 is also answered by the engine's own
  function, and any difference stops the job.
- **2026-12-29, after the second run:** Track 1b was written down, before Redline had been run on any of it. Tracks 1b, 3, 4 and
  5 use the newest engine, `77e3851`. In Track 4, "cert. denied, 453 U.S. 922, overruled by" speaks of the case before the
  page of orders, so ten such pages were left out.
- **2026-12-29, one volume into Track 3, before any result was read:** a volume takes minutes, not seconds, so the run is
  cut to the first 40 volumes of the draw (which is in random order) instead of 240.
- **2026-12-29, real filings.** Repeated citations in one filing count once. A flag whose cause is a line number, a footnote number, a
  scanning fault, a properly marked change or a quotation of another source is counted as Redline's mistake; so is one that could not be settled.
  Every judgement is in `bench/million/filings_read_by_hand.json`.
- **2026-12-29, halfway through Track 1b:** the raw records stop in 2020, so the judge also looks at 9,953,686 citations read in other
  opinions since 2020 (the tested opinions are not among them). If more of those courts cite the named case at the accused place than
  anywhere else, Redline is counted wrong, even where the courts may be copying one mistake. If at least two cite it at a place that
  differs in one thing only, the text is wrong.
- **2026-12-29, before the third run:** the fixes that came out of the first two runs were merged as `f7bf493`. The **third run** (seed
  `20261231`) asks how good Redline is after them. Its draw leaves out every volume of the first and second runs, and the 373
  volumes (`bench/million/tuned_volumes.txt`) whose opinions the fixes were tried on. Its fakes are made with the new seed. The
  rules and the marks do not change. A name where only one party fits is now "check this" instead of "fake", so expect fewer
  proved fakes and more sent for checking; both are reported.
- **2026-12-29, during the third run, before any quotation was checked again:** Track 3 is repeated on `f7bf493` with the next volumes of
  its draw (planned: 40; cut to the first 20 of them for time, before any result was read), which no test and no fix has used. Tracks 1b, 4 and 5 keep the numbers of `77e3851`, because the fixes were tried on their
  samples and a second look at the same sample would flatter Redline.
- **2026-12-29, after judging the third run:** 96 accusations were read by hand, by the rules used before: 45 are wrong as printed, 7 have a
  garbled name, and 44 count against Redline, 32 of them only because the records could not settle them. The mark of 1 in 10,000 is met by
  the measured rate (61 of 638,743) but its 95% range, 1 in 8,200 to 1 in 13,900, reaches across the mark. Three more readings against Redline
  would miss it.
- **2026-12-31, before the fourth run:** more fixes were merged as `18ebbaf`. They let most distrusted volumes prove a fake away from their stray
  pages, call invented "In re" and "ex rel." names fake, and send more doubtful names to a person. They were tried on the first three
  runs. The **fourth run** (seed `20270101`) leaves out every volume of those runs and the 373 tuned volumes, and its fakes are new.
  The rules and the marks do not change. Watched most closely: wrong accusations of real citations in volumes that used to be
  distrusted, and of "In re" names.
- **2026-12-31, 649 of 1,688 jobs into the fourth run:** the machine ran out of memory while the new SQLite lookup file was being built beside it. The
  run goes on from there with that file and engine `89470cc`, which has the same rules as `18ebbaf` (the difference is only where the
  answers are kept). One job in 50 of those already finished is done again with the file; any difference stops the run.
- **2026-12-31, overruled cases again:** Redline now reads overrulings from every opinion of the Caselaw Access Project, so Track 4 is repeated on
  opinions it has not read: the held-out opinions since 2020 (`overruled.py find-since-2020`). The first result is kept in
  `bench/results/million-overruled-before.json`. To see whether a warning can be trusted, 60 cases that Redline called overruled in the
  first half of the fourth run were drawn at random. 26 were short citations to a later page and could not be looked up alone. The other 34 all
  have a court's sentence or the official table behind them.
- **2026-12-31:** six quotation flags on real filings, first read as Redline's mistakes, were read again after the people fixing Redline
  questioned them. In all six the brief changes, adds or drops a word without marking it, so the flags are right: 228 of 305, not 222.
- **2026-12-31, before the fifth run:** the first mistakes of the fourth run were fixed in pull request 29. The run measures `104b52a`, main on that day, which reads the cases from one SQLite file. A first start on `f6b67e9` stopped after 5 jobs, because the check hung on long words in capital letters (fixed in `54af7f9`); its results were thrown away unread. For the same reason the fourth run lacks 2 of its 1,688 volumes (ark 319 and so3d 140). The **fifth run** (seed `20270102`) leaves out
  every volume of the four runs before it. That version has a new answer: when the case cited is real and one digit or series away, or the citation
  beside it proves it, Redline now says "typing slip" and gives the right citation, instead of "fabricated". So the report gets a line of its own, "corrected":
  a fake made from a real case, where the correction is the very citation it was made from. A correction to any other case, or of an invented or
  swapped name, is counted as a mistake ("wrongly corrected"). The mark of 80% stays on "proved fake" alone, as it was set; the two together
  are reported beside it. Corrections of real citations are judged like accusations.
- **2026-12-31, before any result was read:** the repeat of Track 3 on volumes 41 to 60 of the draw, announced for `f7bf493`, had stopped after
  14 volumes. It is done again, all 20. The 14 were not looked at. A first try on `104b52a` lacked most of the opinions' texts and compared next to
  nothing; it was thrown away. The one reported is on
  `6aec78a`, main when it began, with the texts, but without the file of wordings that courts quote (`court_quotes.db`): that file
  is built from opinions that may include the ones tested here.
- **2026-12-31, the fifth run stopped after 7 of its 1,688 jobs:** `104b52a` called 479 of the first 11,340 real citations "a typing slip" because the
  citation printed beside them proved the case, although nearly all of them were right as printed. That is a fault of the new answer, not of the
  volumes. It was fixed in `ca34205` (pull request 34), and the whole run started again on that version with the same seed. Of its fakes, only the 5,000 "page of another case"
  in A.D. had been answered; what was looked at there is how the typing-slip answer is counted.
- **2026-12-31, during the fifth run:** the benchmark (not Redline) got two more shortcuts, because the new search for a slip took most of the time.
  It asks the quicker of that search's two questions first, and it keeps the answers of functions that depend on their words alone. On 740 fakes
  the whole answers were identical with and without them, and one search in 50 is still done the engine's own way; a difference stops the job.
- **2026-12-31, 15% into the fifth run:** main got the fixes for the fourth run's mistakes (`b807f30`, pull request 35), so the fifth run was started
  again on it, with the same seed, to measure the version people use. Nothing seen in the first 15% (12 accusations and one correction left
  to read) had been passed to the people who made the fixes.
- **2026-12-31:** Track 4 on opinions since 2020 was asked again on `66f8026` (pull request 36), which adds overrulings read from about a third of the
  opinions since 2019 and from Congress's table. The opinions of this test are one in twenty, kept back from that reading. Same questions, same
  opinions: from the Supreme Court 21 of 24 (was 20), from other courts 125 of 216 (was 94). None that was reported before is missing now.
  With the optional citation directory installed as well, it is 149 of 216: 5 cases cannot be verified instead of 44. The runs of Track 1 and 2 are
  all without that directory.
- **2026-12-31, a new track, announced before it ran:** until now every fake was written in Bluebook style, "Kale v. Obuchowski, 985 F.2d 360 (7th Cir.
  1993)". The people fixing Redline found that a name before "(7th Cir. 1993) 985 F.2d 360", as California writes it, was not read at all before
  `c2664f7`, so an invented name could pass there, and no run so far could show it. **Track 6** (`bench/million/styles.py`) plants 240 fakes of each of
  the seven kinds in each of the 11 reporters, seed `20270103`, and asks about each three times: in Bluebook, California and New York style. The same
  is done with 240 real citations and 240 with a wrong year. It measures `c2664f7`. No mark is set; the three styles are to be compared.
- **2026-12-31, before any of them was checked:** a second draw of real filings, `BRIEFS_SEED=20270101`, by the same rule, leaving out the cases of the
  first draw: 900 more case numbers that the archive holds, 261 with more than a complaint, 2,149 documents. The fixed rule picks the briefs. They are
  checked with `c2664f7`, main on that day, which had been tried on the first draw but never on these.
- **2026-12-31, result of the second draw of filings:** 120 filings from 67 cases, 8,845 citations, 195 flags. All were read by one reader, Claude,
  with the rule of the first draw: a flag that could not be settled counts as Redline's mistake. 165 were right (first draw: 228 of 305).
  Both are in `bench/results`, and the reading is in `bench/million/filings_read_by_hand.json`.
- **2026-12-31, the records used:** all runs so far read the national file whose SHA-256 begins `f76d04c4`. Pull request 40 replaced it with one that has
  698 more Supreme Court cases (`7b0666dc`). No number here was measured with that one.
- **2026-12-31, result of the fifth run (`b807f30`):** 1,726,847 real citations and 1,155,000 fakes, all 1,688 jobs finished. Of 652,806 real citations to
  reporters where Redline proves fakes, 48 were wrongly called fake: 1 in 13,600, mark met, and for the first time the whole 95% range is on the right
  side of 1 in 10,000. Fakes passed as real: 0.04%, mark met. Proved fake: 75.05%, mark of 80% **missed**: another 18.50% were answered with the right
  citation, an answer that did not exist when the mark was set, so it is reported beside the mark and not counted for it. The accusations and
  corrections that the rules could not decide were read by one reader, Claude. Where neither the records nor another citation of the same case could settle
  it, it counts against Redline. Of 998 corrections of real citations, 5 were wrong. They are not among the 48; with them it is 1 in 12,317.
- **2026-12-31, result of Track 6 (`c2664f7`), 18,480 fakes in each style:** proved or repaired: Bluebook 93.6%, California 58.5%, New York 77.9%. Passed as
  real: 0.01%, 0.57% and 0.01%. In New York style another 15.6% were not read as citations at all, because "Ga App" and "So 3d" were not known
  without periods. That is as bad as passing, because nobody is told, so the page counts it as missed.
- **2026-12-31, result of Track 3 on volumes 41 to 60 (`6aec78a`):** 24,093 quotations compared, 93.3% match (92.4% on the first 40 volumes, engine `77e3851`).
  One word changed: 98.5% of 53,386 caught, as before. Page number moved: 82.8% of 5,298 caught (was 80.5%), and 97 wrongly accepted. The first result
  is kept in `bench/results/million-quotes-before.json`.
- **2026-12-31, before the sixth run:** the mistakes of the fifth run and of Track 6 were fixed in pull requests 45 and 46. The **sixth run** (seed
  `20270104`) measures `ce091d8`, main on that day, and leaves out every volume of the five runs before it. Rules and marks do not change. It reads
  the national file of pull request 40 after `python -m ingest.renumber`, which moves 1,418 cases to the page where courts cite them (SHA-256 begins
  `ef315af1`). The judge and the planted fakes still use the raw records, where those pages are wrong, so a planted citation from such a page
  can count against Redline although Redline is right. Nothing is taken out for it. **Track 6** is repeated with new fakes (seed `20270105`) on the same version;
  the first result stays in `bench/results/million-styles.json`, the new one is `million-styles-2.json`.
- **2026-12-31, result of Track 6 again (`ce091d8`), 18,480 new fakes in each style:** proved or repaired: Bluebook 93.3%, California 93.3%, New York 92.2%. Missed:
  0.05%, 0.04% and 0.05%. All were read as citations. In Bluebook style 10 passed; in the first run it was 2.
- **2026-12-31:** Track 4 on opinions since 2020 was asked a third time, on `0c4e1f2` (pull request 49: 16,430 overruled cases, read from all opinions
  since 2019 except one in twenty). The 1,456 opinions of this test were checked to be all among the ones kept back. From the Supreme Court 21 of 24
  as before, from other courts 128 of 216 (was 125), and 152 with the citation directory (was 149). Many more cases are on the list now, but few of
  them are the ones this test asks about: it also asks about cases overruled long before 2019, and that reading adds only later overrulings. It reads
  the national file whose SHA-256 begins `519153bb` (packed), with the corrections of pull requests 45 and 50.
- **2026-12-31:** that gap was passed on in words, without the cases, and closed in pull request 51, which also adds overrulings from before 2019 out of
  the same opinions, with the one in twenty still kept back. Track 4 was asked a fourth time, on `bf597ca`: Supreme Court 21 of 24, other courts 151 of 216,
  and 177 with the citation directory. Two cases of the 925 that were reported on `66f8026` are not reported now: in both, an unpublished opinion was
  said to undo a published one, and Redline no longer accepts that. The page shows this fourth result.
- **2026-12-31, result of the sixth run (`ce091d8`):** 1,704,779 real citations and 1,155,000 fakes, all 1,688 jobs finished. Of 652,552 real citations to
  reporters where Redline proves fakes, 48 were wrongly called fake: 1 in 13,600 (95% range 1 in 10,400 to 1 in 18,600), mark met, and the same as in
  the fifth run. The fixes between the two runs did not lower it. Fakes passed as real: 0.03% (was 0.04%), mark met. Proved fake: 75.02%, mark of 80%
  **missed** again; another 18.49% were answered with the right citation. Real citations sent for checking: 5.1% (was 5.4%). Of 950 corrections of real
  citations, 4 were wrong. 93 accusations and 113 corrections were read by one reader, Claude, with the rules of the runs before. After the count, the optional
  citation directory showed that 3 of the 48 are wrong as printed after all. They still count against Redline, because the runs before were not looked up there.
- **2026-12-31, before the seventh run:** most causes of the sixth run's mistakes were fixed in pull request 54. The **seventh run** (seed `20270106`) measures
  `045419a`, main on that day, and leaves out every volume of the six runs before it. Rules and marks do not change. It reads the national file
  whose SHA-256 begins `519153bb` (packed), with the page corrections of pull request 45 and the 515 restored citations of pull request 50.
- **2026-12-31, result of the seventh run (`045419a`):** 1,562,969 real citations and 1,155,000 fakes, all 1,670 jobs finished. It read 482 volumes instead of 500,
  because the runs before used up the volumes of some reporters. Of 578,284 real citations to reporters where Redline proves fakes, 30 were wrongly called
  fake: 1 in 19,276 (95% range 1 in 13,800 to 1 in 28,900), mark met, against 1 in 13,595 in the sixth run. The ranges of the two runs overlap, so
  part of the gain can be chance. Fakes passed as real: 0.03%, mark met. Proved fake: 74.87%, mark of 80% **missed**; another 18.54% were answered with the right
  citation. Real citations sent for checking: 5.2%. Of 989 corrections of real citations, 4 were wrong. 119 accusations and 96 corrections were read by one
  reader, Claude. 5 accusations were judged right although the right citation was not found, because the case cannot be in the volume named, such as a
  federal trade case in A.D.3d. Counting those 5 against Redline too, it is 35, or 1 in 16,500.
- **2026-12-31, before the eighth run:** most causes of the seventh run's mistakes were fixed in pull request 57. The **eighth run** (seed `20270107`) measures
  `aa1c89f`, main on that day, and leaves out every volume of the seven runs before it, so it has 475 volumes to read. Rules and marks do not change. It reads a new
  national file (SHA-256 of the packed file begins `cfd0732c`) with about 13,500 more page numbers corrected and 439 listings with a wrong volume removed.
- **2026-12-31, a new track, announced before it ran:** the people fixing Redline found that "United States v. $9,999.00, 460 U.S. 1" passed as real, because a
  name made only of a sum of money or of single letters left nothing to compare. All invented names of Track 2 have words, so no run could show it.
  **Track 7** (`bench/million/thin.py`, seed `20270108`) puts such names on the place of a real case with an ordinary name: four forms, 150 of each in
  each of the 11 reporters. It also asks about up to 200 real cases per reporter that do have such names. It measures `045419a`, before the fix, and `aa1c89f`, after
  it, with the same citations. No mark is set.
- **2026-12-31, result of Track 7:** 6,600 fakes. On `045419a`, the version of the seventh run, 5,003 of them (75.8%) passed as real. That is a hole all runs so far
  missed. On `aa1c89f` sums of money and "A. v. B." no longer passed, but "In re M." still did, 1,648 of 1,650. Pull request 58 closed that. On `bb3c4b8`, with
  other names and places (seed `20270109`), 4 of 6,600 passed (0.06%), 1,601 were proved fake and 4,995 sent for checking. Of 632 real cases with such names 626 were verified, 6 sent for
  checking and none called fake (before the fixes: 631 verified).
- **2026-12-31, result of the eighth run (`aa1c89f`):** 1,550,855 real citations and 1,155,000 fakes, all 1,663 jobs finished, 475 volumes. Of 536,038 real citations to
  reporters where Redline proves fakes, 21 were wrongly called fake: 1 in 25,526 (95% range 1 in 17,300 to 1 in 44,700), mark met, against 1 in 19,276 in the seventh run.
  The ranges of the two runs overlap, so part of the gain can be chance. 9 of the 21 are unsettled: nothing we hold proves or clears them, so they count against Redline.
  Fakes passed as real: 0.03%, mark met. Proved fake: 74.75%, mark of 80% **missed**; another 18.49% were answered with the right citation. Real citations sent
  for checking: 5.3%. All 1,040 corrections of real citations were right. 113 accusations and 117 corrections were read by one reader, Claude.
  Of the 54,912 control citations copied unchanged from the raw records, 41 were called fake and 9 were answered with another page. We listed all 50 and looked up 12 of
  the 41: each raw record has a wrong page (it puts *Massiah*, 377 U.S. 201, on page 333), which the national file had corrected. So they are not counted as mistakes.
