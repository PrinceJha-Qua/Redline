# What would raise the scores, in order

Every line comes from a miss or a mistake counted in [the benchmark](BENCHMARK.md#the-million-benchmark). The gain is the most the
fix could bring, not a promise. The next run, on fresh volumes, decides.

| | Fix | What it costs today | Most it could bring |
|---|---|---|---|
| 1 | **Repair the volumes Redline does not trust.** A gap or a clash in one page record holds back the whole volume. S.W.2d, A.D. and U.S. Reports are worst. | 147,095 fakes sent for checking and not proved, more than half of all that were. | Proved fake from 78% to at most 91%. This alone can pass the 80% mark, the only one still missed. |
| 2 | **Know overruled cases from every court.** Read them from the courts' own sentences ("overruled by..."), and keep the sentence as proof. | 0 of 109 overruled cases outside the Supreme Court are reported, and 11 of 25 from it. A lawyer is told "no overruling found" for a dead case. | Built and merged in PR 25. Not yet measured here on a fresh sample. |
| 3 | **Prove a fake whose name has only one short or common word.** Redline does not accuse on a name such as "Smith" alone. | 40,377 fakes sent for checking. | Up to 3 points more proved, but it risks wrong accusations, so it needs its own test first. |
| 4 | **Prove a fake where one party fits by chance.** The stricter name check now sends these to a person instead of passing them. | 16,693 fakes sent for checking, and 1,134 real citations (0.18%). | About 1 point. |
| 5 | **Read an official cite printed before the regional one.** "State v. King, 213 Ariz. 632, 146 F.3d 1274" is read as one long name. | 11 of the 61 wrong accusations left. | 1 in 10,471 becomes about 1 in 12,800. |
| 6 | **Tie a quotation to its real source.** A quoted rule or a later case is compared with the case cited beside it. | 16 of the 78 wrong flags on quotations in real filings. | About 7 points of right flags. |
| 7 | **Hold the official summaries of Supreme Court cases.** Briefs quote them as if they were the opinion. | 4 wrong flags in 305. | Small, and easy. |

Fixes 1 and 2 matter most: the first is the largest number, the second is the mistake that could hurt a client.

## Done, and what it brought

| Fix | Before (second run) | After (third run, fresh volumes and fakes) |
|---|---|---|
| Check both parties of a name | 1.42% of fakes passed as real | 0.39% |
| Read the last wrong accusations away | 1 in 4,750 real citations wrongly called fake | 1 in 10,471 |
| The price | 4.3% of real citations sent for checking | 4.9%. The stricter name check is 0.15 points of it; the rest is mostly the luck of the volumes drawn |
