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

A match can carry a note: the words are on another page than the brief says, come from a dissent or concurrence the brief
does not mention, or had a citation inside them that the brief left out.

**It does not say whether the case supports the point.** That is a different question.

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

Two earlier rounds on eight other volumes found mistakes that are now fixed, such as reading "aff'd" history as the source of a
quotation. The numbers above are from the last round only.

## Limits

- **No text after about 2019** (Supreme Court: 2014). Newer opinions need another source.
- **Block quotations** without quotation marks are not read.
- **Proof records do not include quotations.** A record promises not to contain the brief, and a misquotation is the brief's own words.
- **The browser extension** shows citations only.
- Harvard's text is scanned. A line missing from the scan can make a true quotation look altered, so every answer links to the page.
