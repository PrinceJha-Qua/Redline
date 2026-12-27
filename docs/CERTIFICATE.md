# The verification certificate

A certificate is a [proof record](RECORD.md) made ready to sign and attach to a filing. It says which document
was checked, when, against which data, what Redline found, and what the signer looked up by hand.

```bash
redline certify motion.docx --title "Motion to Dismiss" --signer "A. Lawyer" --found-in 4="Westlaw" --timestamp
redline rerun   motion.certificate.pdf --brief motion.docx      # exits 0 if everything holds
```

The web page is `/certificate`. Make it from the final document: any later edit is a different document.

## What Redline does, and what the signer does

Redline fills in what it checked. It does not certify anything, and it never signs: the signature and date are
blank lines.

- **A citation that cannot be right blocks the certificate.** Correct the document, or say where you found the case.
- **Everything else Redline could not settle is listed** (not covered by its data, overruled, resting on overruled
  law, or cited with a wrong pin, year or court), with room for the source and initials.
- **The statement is yours.** The standard one names no rule. If your court or judge prescribes words, supply them
  (`--statement FILE --rule NAME --rule-url LINK`) and they are printed exactly, with their source.
  A blank left in them, such as `[insert description]`, has to be filled in first.
- **AI use is stated only if you say so** (`--no-ai` or `--ai-used "tool, and for what"`).

## Which courts want one

Rules differ, and Redline does not decide which applies to you. Read the rule or standing order yourself. Some
judges require a certificate in their own words or a disclosure of AI use. Florida's Rule 2.515 attaches the duty
to the signature on the filing itself; whether to attach anything more is for the signer. No court has approved
this form, and this is not legal advice.

## What ties it down

| Fingerprint (SHA-256) | Changes when |
|---|---|
| Document file | Any byte of the file changes, including saving it again or converting it to PDF |
| Document words | Any word changes. Spacing does not count |
| Data | Redline's store is a different version |
| Proof record | Anything in the record changes |
| This certificate | Anything on the certificate changes: record, statement, names or date |

The filing itself is usually a PDF made from the Word file. The fingerprints are of the file Redline read, so keep
that file with the certificate.

## The independent timestamp

Without it, the date comes from the computer that made the certificate, and anyone can change a clock. With
`--timestamp`, a public service ([RFC 3161](https://www.rfc-editor.org/rfc/rfc3161)) signs the certificate's hash
together with the time. That shows the certificate, and so the document's fingerprint in it, existed by then.
It does not show who made it.

This is the only step in Redline that uses the network, and it is off unless you ask. It sends the hash and a random
number. If the service cannot be reached, or its signature does not verify, no certificate is written.

The default service is DigiCert's public server. `REDLINE_TSA_URL` picks another, and `REDLINE_TSA_ROOTS` names a
PEM file with its root certificate, which whoever checks the certificate needs too.

Anyone can check the timestamp without Redline. `timestamp.response` in the attached JSON is the service's answer in
base64, and `id` is the hash it signed:

```bash
openssl ts -verify -digest <id> -in answer.tsr -CAfile redline/tsa-roots.pem
```

## Checking one

`redline rerun`, or the Rerun page, accepts a certificate wherever it accepts a proof record. It passes when:

1. every answer in the record still holds, as for any proof record;
2. the certificate's ID matches its contents;
3. the timestamp, if there is one, is valid, covers this certificate, and is not earlier than its stated date;
4. every citation that cannot be right has the signer's explanation;
5. the document, when given, has the same words. The same citations are not enough.

An ID is a hash, not a signature: someone who edits a certificate can recompute it, but then the timestamp no longer
fits. A certificate with its timestamp removed reads as one that never had it.

## API

| Endpoint | Body | Returns |
|---|---|---|
| `POST /api/certificate/preview` | multipart `file`, `as_of` | `summary`, the citations `left` to the signer (`must` marks those that block), the standard `statement` |
| `POST /api/certificate` | multipart `file`, `as_of`, `timestamp`, `format` (`pdf` or `json`), and `details`, a JSON object | The certificate |
| `POST /api/rerun` | multipart `record` (the certificate), optional `brief` | The rerun, plus `certificate` |

`details` may hold `title`, `case_name`, `case_number`, `court`, `judge`, `signer`, `bar_number`, `firm`, `ai`
(`none` or `used`), `ai_detail`, `statement` (`text`, `rule`, `url`) and `found_in` (citation number to source).

Code: `redline/certificate.py`, `redline/certificate_pdf.py`, `redline/stamp.py`; tests: `tests/test_certificate.py`.
