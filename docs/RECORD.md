# The proof record

A proof record is one file that shows what Redline found in a brief and lets anyone check it. It answers two
questions a "not found" message cannot: **what is really on the cited page**, and **how do I know you didn't
make that up?**

```bash
redline record brief.docx --as-of 2026                          # -> brief.proof-record.pdf
redline rerun  brief.proof-record.pdf --brief brief.docx        # exits 0 if every answer holds
```

The same two steps are in the web checker ("Proof record", and the `/rerun` page) and the API.

## What is in it

The PDF is for people. It opens with the counts, then lists:

1. **Cannot be right**: each fabricated citation, with the pages around it drawn to scale, the real case that
   holds the cited page, a link to that case on CourtListener, and real cases with the cited name.
2. **Exist, but read before relying on them**: overruled, resting on overruled law, or cited with a wrong pin,
   year or court.
3. **Not checked**: everything Redline could not prove either way, with blank columns for the person who
   looks each one up.
4. **Exist as cited.**
5. How to run it again, and what the record does not show.

The PDF carries the complete record as an attachment, `redline-record.json`. The same JSON can be saved on its own.

| Field | Meaning |
|---|---|
| `schema` | `redline-record/1` |
| `id` | SHA-256 of everything else in the record (canonical JSON) |
| `created` | When it was made, by that computer's clock |
| `document` | File name, SHA-256 of the file, SHA-256 of its words, and the filing year. **Never the text** |
| `data` | Which store answered: name, build date, number of cases, sources, and a fingerprint of its files |
| `engine` | Redline and eyecite versions, and a hash of the code that decides verdicts |
| `citations[].cited` | The citation as Redline read it |
| `citations[].verdict`, `status`, `reason`, `warnings` | The answer |
| `citations[].real_case`, `page_map` | The real case on the page, and the cases printed before and after it |
| `citations[].same_name` | Real cases with the cited name |
| `citations[].steps` | Every query run for this citation: the Cypher, its parameters, the number of rows, their hash, and the rows themselves when there are few |

## What a rerun does

Redline reads each citation in the record afresh, asks the same questions of its own store, and compares
everything it gets with everything the record says.

| Result | Meaning | Passes |
|---|---|---|
| **reproduced** | Identical, down to every query result | yes |
| **holds** | The data or the rules have changed since; the verdict and the real case are the same | yes |
| **answered** | The record said unverifiable, and today's data can answer | yes |
| **changed** | A different answer from the one written down | no |
| **altered** | The record quotes one citation but was filled in for another | no |

With `--brief`, it also confirms that the record lists exactly the citations in the brief. Do this whenever you
can: without the brief, a rerun cannot tell that a citation was left out.

`redline rerun` exits 0 when the record passes, 1 when it does not, and 2 when a file cannot be read.

**Nothing in a record is ever executed.** The Cypher in it is there to be read and compared. A rerun uses this
copy of Redline's own queries, so it is safe to rerun a record from someone you do not trust.

## What it does not prove

- **That a case supports the point it is cited for,** or that a quotation is accurate.
- **Who made it, or when.** The `id` is a hash, not a signature, and anyone can recompute it after an edit. An
  edited answer is still caught, because the rerun gets the true one. An edited file name or date is not.
- **That the data is right.** Two copies of Redline with the same data agree with each other. To check the data
  itself, follow the CourtListener link to the real case, or open the printed volume.
- **Anything about citations marked not checked.** Someone has to look those up.

## Florida's rule

Since June 15, 2026, whoever signs a filing in a Florida court represents that the legal authorities in it "exist
and are accurately cited" (Rule 2.515, amended in
[No. SC2026-0673](https://flcourts-media.flcourts.gov/content/download/2489374/opinion/Opinion_SC2026-0673.pdf)).
A proof record is supporting work a signer can keep or hand over. It is not the representation itself, no court
has endorsed it, and it covers only what the list above says it covers. This is not legal advice.
Other courts: [COURT_RULES.md](COURT_RULES.md).

To put a record behind a statement you sign, make a [verification certificate](CERTIFICATE.md).

## API

| Endpoint | Body | Returns |
|---|---|---|
| `POST /api/record` | JSON `{"text": "...", "as_of": 2026, "format": "pdf"}` (`json` by default) | The record |
| `POST /api/record/file` | multipart `file` (.pdf, .docx, .md, .txt, ≤10 MB), `as_of`, `format` (`pdf` by default) | The record |
| `POST /api/rerun` | multipart `record` (.pdf or .json), optional `brief` | `ok`, `checks`, `counts`, `brief`, and a result per citation |
| `GET /api/page?volume=F3d:925&page=1339` | | The real case on a page, and its neighbours |

One record holds up to 2,000 citations. Code: `redline/record.py`, `redline/record_pdf.py`; tests:
`tests/test_record.py`.
