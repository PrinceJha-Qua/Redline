# Quote checking: are these words in the case?

A real citation can carry an invented quotation. Redline compares every quotation a brief credits to a case with
the text of that opinion, word for word. No language model takes part.

| Answer | Meaning |
|---|---|
| **MATCHES** | The words are in the opinion. Changes the brief marks, such as `[t]he` or `. . .`, are allowed. |
| **ALTERED** | The passage is there, but a word differs and the brief does not say so. Redline shows both versions. |
| **WRONG_CASE** | The words are not in the cited case. They are in another case the brief cites. |
| **NOT_FOUND** | The words are not in Redline's copy of the opinion. |
| **NOT_CHECKED** | Redline cannot tell, and says why. Never evidence of a fake. |

A match can carry a note: the words come from a dissent or concurrence the brief does not mention, or had a citation inside them that the brief left out.

**It does not say whether the case supports the point.** That is a different question.

## The page

When the brief names a page, Redline also says whether the words are on it (`pin` in the JSON):

> The passage is in Ashcroft v. Iqbal, 556 U.S. 662, on page 678, not page 670 as the brief says, and the words differ: the word
> "not" was dropped.

| Answer | Meaning |
|---|---|
| **ON_PAGE** | At least some of the words are on a page the brief names, or in the footnote it names. |
| **WRONG_PAGE** | The words are on another page, which Redline names. One page off counts. |
| **NO_PAGE** | The brief names no page. The answer still says which page the words are on. |
| **NOT_CHECKED** | Redline cannot tell, and says why. |

- A wrong page is a warning (amber, a margin comment in Word). It does not make `redline check` exit 1.
- WRONG_PAGE needs a sentence that ties the quotation to the citation, five words or more, and pages from the reporter
  Redline has the numbers of ("127 S. Ct. at 1965" is not compared with U.S. pages). If nearly the same words are also on
  the cited page, or the source skips a page number there, Redline does not call the page wrong.
- Only quotations are placed on a page. For a citation without one, Redline checks that the page is inside the case.

## How it works

1. **Find the quotations** in each paragraph (double quotation marks, straight or curly).
2. **Decide whose words they are** from the way the sentence is written: `"..." Smith v. Jones, 1 U.S. 1`,
   `Smith v. Jones, 1 U.S. 1 (1990) ("...")`, `"..." Id. at 5`, or `In Smith, 1 U.S. 1, the Court held that "..."`. "Id." means
   the citing case, not one it quotes, and must point to a page the case has. Quotations of statutes, records and
   anything not tied to a case are left alone.
3. **Compare the words** with the opinion. Capitals, punctuation, spacing and hyphens are ignored. Everything else counts.
4. **Accuse only when sure.** WRONG_CASE and NOT_FOUND need a sentence that ties the quotation to one case. After "but see", in a
   string of citations, or when a witness is speaking, the answer is NOT_CHECKED. So is a missing phrase under five words.

A word in the source that looks like a scanning error ("tbe" for "the") is not held against the brief, and the match says so.
When both are real words that a scan confuses ("it" and "if", "case" and "ease"), the match shows the two of them, because
Redline cannot tell a bad scan from a brief that changed the word. A spelling the court used ("wilful") is noted, not called altered.

A brief can be a PDF with text in it. A scanned PDF needs OCR first.

## Which opinions Redline can compare

The repository includes the 1,000 Supreme Court cases that courts cite most. Add any other volume the Caselaw Access Project
has:

```bash
redline opinions add F3d:925 US:550        # whole volumes, a few MB each
redline opinions add --brief brief.docx    # every volume this brief needs
```

This is the only step that uses the network, and it runs only when you ask. It downloads whole volumes from
static.case.law, so the site learns a volume number, never the case or the quotation.

## Measured on real opinions

`python bench/quotes.py --out held-out F3d:720 F3d:870 F3d:590 FSupp3d:50`: the quotations in 453 federal opinions, none used while the
rules were being written. Courts quote carefully, so nearly all should match.

| | |
|---|---:|
| Quotations compared with an opinion | 1,363 |
| MATCHES | 1,254 (92.0%) |
| ALTERED | 103 (7.6%) |
| NOT_FOUND | 6 (0.4%) |
| WRONG_CASE | 0 |

- **The 6 NOT_FOUND, read by hand:** four are right (in three the words are not the Supreme Court's, one is the
  court's own description in quotation marks). One quotes a syllabus our source lacks. One is Redline's mistake: words
  from a statute, credited to the case cited after them.
- **ALTERED:** the differences in a sample of 40 were read, not each full passage. Most are small slips by the court ("the" for "a", a dropped word) or scanning errors in
  the citing opinion, which a typed brief would not have. This is a sample, not a full review.
- **One word changed on purpose** in each matching quotation of eight words or more: 2,738 of 2,780 changes caught (98.5%). The 42 missed
  sit next to a bracket or ellipsis, which already tells the reader that words changed there.

### Pages

`python bench/quotes.py --out pins-held-out F3d:800 F3d:750 F3d:610 FSupp3d:120`: 444 other opinions, not used while the page rules
were written.

| | |
|---|---:|
| Quotations with a page Redline could decide on | 1,008 |
| ON_PAGE | 998 |
| WRONG_PAGE | 10 |

- **The 10 WRONG_PAGE, read by hand:** nine are the court's slips, such as *Jackson v. Virginia* cited to 310 for its test on 319. One is
  Redline's mistake: a dissent repeats part of the words, in another order, on the cited page.
- **The page changed on purpose** to one three pages away, for 630 quotations: 515 called WRONG_PAGE (82%). 105 were not
  checked, mostly because the sentence does not clearly tie the quotation to the citation, or the phrase is short. 9 were ON_PAGE again; the one looked up is a phrase the opinion repeats there.
- 59 more quotations had a page that was NOT_CHECKED, and 209 had none.

The word-for-word answers on these opinions: 1,341 MATCHES, 105 ALTERED, 4 NOT_FOUND.

### Earlier rounds

Two earlier rounds on eight other volumes found mistakes that are now fixed, such as reading "aff'd" history as the source of a
quotation. The word-for-word table above is from the round after them.

## Limits

- **No text after about 2019** (Supreme Court: 2014). Newer opinions need another source.
- **Block quotations** without quotation marks are not read.
- **Proof records do not include quotations.** A record promises not to contain the brief, and a misquotation is the brief's own words.
- **The browser extension** shows citations only.
- Harvard's text is scanned. A line missing from the scan can make a true quotation look altered, so every answer links to the page.

### Filed briefs

The numbers above were measured before Redline read a brief's quotations in a PDF and before the rules below. They have not been run again.

Thirteen briefs and motions filed in five federal cases were checked, and every flag was read against the opinion. The first
run had 8 false flags: 7 scanning errors, spellings, or words quoted from the other side's brief called altered, and one quotation in a
parenthetical credited to the case cited after it. Those are fixed, and the rules were written from these same briefs, so this is
not a held-out test. Every flag that was right is still there: 7 quotations not found, 3 altered, 5 on another page.

**Briefs Redline had not seen.** Two sets of briefs, chosen before looking at any result, were then checked, and every flag was
read against the opinion. All of them are from US federal courts, most in California.

| | Set 1: 22 briefs, 9 cases | Set 2: 21 briefs, 4 other cases |
|---|---|---|
| Version | before the fixes from set 1 | after them |
| Flags | 62 | 42 |
| Right | 46 | 31 |
| **False** | **16** | **11** |
| Briefs with a false flag | 10 | 10 |
| Real citations called fabricated | 1 | 0 |

So about one flag in four was false, both times. The fabrication was a citation split by a page break: "533 U.S." ended one page, and
footnote 5 came before the "678" on the next. Footnotes now go after the body, as in a Word file. The other causes were scanning errors, brackets
that mark a change ("tak[es]" for "taking"), and words credited to the wrong one of two cases. Most are fixed, with a test for each;
three from set 2 are not. Neither set is held out any more, so the next new brief may well show another
kind. **Read each flag against the opinion before you act on it or show it to anyone.**

On two volumes of court opinions (`python bench/quotes.py F3d:900 F3d:905`), before and after: ALTERED went from 27 to 25 of 1,125
compared, with no new flags, and the changes made on purpose were caught as often (97.5%).

After the fixes from sets 1 and 2, the same benchmark was run with more opinions at hand (2,273 compared): it caught 98.3% of the changes made on purpose.
The 15 correct flags on the first thirteen briefs are all still there.

## Opinions read from the court's own PDF

The text of opinions since about 2018 is the court's PDF, so footnotes, page numbers, page headers and line numbers stand in the middle of its
sentences. `redline/slip.py` makes a second reading without them, and the quotation is compared with both. The test is what other courts quote: 2,501
wordings of 12 words or more that at least two opinions quote from a case in F.3d or F.4th.

| | Before | After |
|---|---|---|
| No difference found | 1,844 | 2,033 |
| A difference found | 567 | 381 |
| Not found | 90 | 87 |

These are the results of the comparison alone. Many of the differences that remain are real: a court changed a word or left out a citation. 900 of the
matching quotations were then changed on purpose. Every swapped or added word and every dropped "not" was found.

Two other causes came from real briefs in December 2026. A short form on a page that two cases share ("43 F.4th at 1325") now means the case the brief
has cited. And a copy with fewer than 700 letters for each page of the case, such as an order that vacated the first version of an opinion, no longer
proves that a quotation is missing.

The first day of the sweep of public briefs (1,444 briefs, January 1, 2027) gave 57 findings, and 20 were Redline's mistake. The causes that could be
rebuilt are fixed: the words before a string of citations, or before "(quoting Smith)", may be from any case in it; page headers and footnotes of the
brief itself no longer count as part of a quotation; a sentence that names a court rule, such as Rule 37(e), may quote the rule; and where a brief says itself
that a case does not exist, the result says so (`brief_says_so`). Those briefs are used up as a test, so only later ones can show the new rate.
