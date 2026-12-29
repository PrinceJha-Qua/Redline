# The table of authorities, built and checked

Give Redline a brief. It lists every authority the brief cites, with the pages that cite it. If the brief already
has a table, Redline checks that table entry by entry against the brief.

```bash
redline toa brief.docx                      # the table, and what is wrong with the one in the brief
redline toa brief.docx -o brief.toa.docx    # the brief, with its citations marked and the table in it
redline toa brief.pdf  -o table.docx        # a new Word file that holds the table
```

The same check is on the web page `/toa`, at `POST /api/toa` and `POST /api/toa/file`, and in the MCP tool
`table_of_authorities`. The command exits 1 when there is something to fix.

## What it reads

Cases (full, short, *Id.* and *supra* citations; parallel citations count as one case), constitutions, federal and
state statutes, court rules, regulations, Restatements, treatises with a section number, law review articles, and
House and Senate reports. Each case is also looked up in Redline's data, so a case that does not exist is named.

## Which page

An authority is on the page where its citation starts.

| File | Page numbers |
|---|---|
| PDF | The numbers printed on the pages. If there are none, the PDF's page labels, then a plain count |
| Word | Where Word last broke the pages. A file Word never saved has none |
| Text, Markdown | Form feeds between pages; otherwise none |

If the numbers are not the printed ones and the table disagrees with most of them, Redline says that it could not
compare the pages. It does not call the table wrong.

## What it finds

**Fix** means the table and the brief disagree, or a case does not exist. **Look** means Redline is not sure, or
offices differ on it.

| Fix | Look |
|---|---|
| a case that does not exist | a case that was overruled |
| an authority the table leaves out | one cited only inside another citation ("quoting …") |
| an entry the brief never cites | an entry Redline could not read or match |
| a page that is missing or wrong | *passim* over fewer than five pages |
| page numbers off by the same amount throughout | out of alphabetical order |
| a citation, year or name that differs from the brief's | pages Redline could not compare |
| an entry listed twice, with no page, or never filled in | |

## The Word file

A Word brief comes back whole. Redline adds a hidden mark (a `TA` field) after each citation and a table made of
Word's own `TOA` fields. A table already there is replaced; otherwise the new one goes after the table of contents
or before the introduction. Word sets the page numbers: open the file, press Ctrl+A, then F9. After later edits,
press F9 again.

## How it did on real filings

Development used 40 public federal filings that hold a table. Then 27 others were run once, with no changes first.
Redline found the table in all 27, but read two of them wrongly:

- In one, the page number sat in a footer ("-13- Case No. …") Redline did not read, so it called nearly every page wrong.
- In the other, the PDF's text kept the page numbers apart from the entries, so it called listed cases missing.

Both are fixed and now have tests, along with smaller faults the run showed: a passage that runs on to the next page,
and an acronym read as a subsection. Because of those fixes, **the 27 no longer count as unseen**, and there is no
false-alarm rate to quote. The flags left on the 27 were read against the filings only in part. Most of those checked
were mistakes in the filing, such as a section the brief cites and the table leaves out, or a page number one off.
Treat every flag as a place to look.

## Limits

- Books, articles and websites are often not read. They are listed for you to check by hand.
- A case only named, with no citation, is not counted.
- An *Id.* is followed to the citation before it. In a PDF, footnotes set in the size of the body text can sit in the
  middle of it, so a few can go to the wrong case; Redline does not call the table wrong on those alone.
- The Word file was opened and rendered in LibreOffice, not in Microsoft Word.
- Local rules on what a table must list are not checked.
