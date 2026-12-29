# What would raise the scores, in order

Every line comes from a miss or a mistake counted in [the benchmark](BENCHMARK.md#the-million-benchmark). The gain is the most the
fix could bring, not a promise. The next run, on fresh volumes, decides.

| | Fix | What it costs today | Most it could bring |
|---|---|---|---|
| 1 | **Know overruled cases from every court.** Read them from the courts' own sentences ("overruled by..."), and keep the sentence as proof. | 0 of 109 overruled cases outside the Supreme Court are reported, and 11 of 25 from it. A lawyer is told "no overruling found" for a dead case. | Most of those a court has described in words. The finder that built this test (`bench/million/overruled.py`) is the start of it. |
| 2 | **Repair the volumes Redline does not trust.** A gap or a clash in one page record holds back the whole volume. S.W.2d, A.D. and U.S. Reports are worst. | 147,009 fakes sent for checking and not proved. | Proved fake from 78% to at most 91%. This alone can pass the 80% mark. |
| 3 | **Check both parties of a name.** One shared word is enough today, so "Smith v. Jones" can pass on a page that holds "Smith v. Brown". | It is the main reason 1.42% of fakes pass as real. | Built in PR 22. Its own small sample fell from 67 passes to 3 of 4,461. Not yet measured on fresh volumes. |
| 4 | **Read the last wrong accusations away.** The case that ends on the cited page, an earlier citation read as part of the name, and in new opinions the page's own header and page number read as part of the citation (about 50 of the 168 mistakes there). | 136 wrong accusations in 645,938, and 168 in 747,524 in opinions since 2020. | 72 fewer passes the 1 in 10,000 mark. PR 22 already removes 42. |
| 5 | **Clean a quotation before comparing it.** Drop line and footnote numbers, allow a citation left out, accept what the brief marks in brackets. | 42 of the 78 wrong flags on quotations in real filings come from these. | Right flags on quotations from 69% to about 83%. |
| 6 | **Tie a quotation to its real source.** A quoted rule or a later case is compared with the case cited beside it. | 16 of the 78. | About 7 more points. |
| 7 | **Hold the official summaries of Supreme Court cases.** Briefs quote them as if they were the opinion. | 4 wrong flags in 305. | Small, and easy. |

Fixes 1 and 2 matter most: the first is the mistake that could hurt a client, the second is the largest number.
