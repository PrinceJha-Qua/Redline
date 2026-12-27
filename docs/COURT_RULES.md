# Court rule finder

Pick a court and a judge at `/rules`, and Redline shows the rules on AI in court filings that it has on
file, what each one asks for, and the wording to use where the court supplies one.

```bash
redline rules "N.D. Ga." --judge Johnson
redline rules "Texas" --on 2027-01-15      # a rule can start later than today
```

Also `GET /api/court-rules?court=&judge=&on=`, `GET /api/courts`, and the MCP tool `court_ai_rules`.

## What is on file

61 rules, last checked December 27, 2026. 59 were read in the court's own document. Every federal circuit and
district and every state is in the list of courts, but most have no rule on file.

- **The text comes from the document.** Every quotation and every certification wording is checked word for word
  against the stored source text in `data/court_rules/sources/` by `tests/test_rules.py`. Line breaks, spacing and
  the style of quotation marks are ignored.
- **Most orders supply no form of words.** The page then says so and shows the rule's text. Redline does not draft
  a certification and present it as the court's.
- **A document that was not read has a link and no wording.** That is New York's 22 NYCRR Part 161 (the site
  blocks automated readers) and the Western District of North Carolina's 2026 order.
- **One order was transcribed by eye:** General Order 210 of the Bankruptcy Court for the Southern District of
  California is a scanned image.

## Limits

- **It is not complete.** Judges post these orders on their own pages, and many are missing here. "No AI rule on
  file" does not mean there is none. Check the local rules, the general orders and your judge's page.
- **Orders change without notice.** Open the official document before you file.
- An order entered in a single case may not apply to yours. The summary says when that is so.
- This is not legal advice.

## Rechecking

```bash
.venv/bin/python scripts/check_court_rules.py     # needs pdftotext and access to the courts' sites
```

It downloads every document again and lists those that changed or no longer open. A changed document has to be read
again by a person: update its entry in `data/court_rules/rules.json` and its text in `sources/`, then run the tests.
The page of Judge Sagar (C.D. Cal.) needs a browser, so the script always lists it.
