# Redline for Word: citation spellcheck

Word underlines a citation while you write, the way it underlines a typo.

| Underline | Meaning |
|---|---|
| **Red** | The citation cannot be right. The page belongs to another case, or was never printed. |
| **Purple** | The case is real and has been overruled, in whole or in part. |
| **Blue** | The case is real, but a detail is off: the year, the court, or a pin cite outside the case. |

Click an underline to see the reason in the Redline pane. When exactly one real case has the name you cited,
Word's popup offers its citation. When several do, the pane lists them with their courts and years, and you choose.

Three things are listed in the pane without an underline: cases that rely on overruled law or that a later court disapproved, citations Redline
cannot check, and citations you dismissed. A citation without an underline is not proof that it is right, so look
at "to look up by hand" before you file.

## What you need

- **Word connected to a Microsoft 365 subscription.** Microsoft's underlines do not work in a one-time-purchase Word
  ([Microsoft's note](https://learn.microsoft.com/office/dev/add-ins/word/annotations)). The pane still lists every finding there.
- **Word for Mac 16.85 or later** for the underlines and the popup. Versions 16.79 to 16.84 draw the underlines without the popup.
- Redline installed on the same computer (`make setup`).

## Set it up on a Mac

```bash
.venv/bin/redline word
```

1. macOS asks for your password once. Word loads add-ins only over HTTPS, so Redline makes a certificate for
   `https://localhost` and asks macOS to trust it.
2. Quit Word and open it again.
3. In a document, choose **Home > Add-ins > Redline**.

Leave the command running while you write. You can close the pane; checking goes on. Open Redline once in each document.

To check against all 6.7 million cases, start it with the larger store:

```bash
REDLINE_STORE=data/packs/redline-us-all-hybrid REDLINE_RESEARCH_STORE=data/redline-us .venv/bin/redline word
```

To take it off: `.venv/bin/redline word --remove`, then restart Word.

### Windows, and Word on the web

Setup is not automatic there, and it has not been tried. `redline word` writes `ca.pem` and `manifest.xml` and prints where they are.
Trust the certificate for your user, then add the manifest
([Windows](https://learn.microsoft.com/office/dev/add-ins/testing/create-a-network-shared-folder-catalog-for-task-pane-and-content-add-ins),
[web](https://learn.microsoft.com/office/dev/add-ins/testing/sideload-office-add-ins-for-testing)).

## How it behaves

- **It waits until you finish.** A half-typed `925 F.3d 13` is not flagged while the cursor is on it. It is checked when
  you type past it or move away, or after eight seconds.
- **It sends only what changed.** Each pause sends the paragraphs you edited to Redline on your computer.
- **It never marks the wrong words.** After drawing an underline, Redline reads back the text under it. If that is not
  the citation, the underline is removed and the citation is only listed.
- **It does not change your document.** The underlines are not saved or printed. Text changes only when you accept a suggestion.
- **Footnotes and endnotes** are read when you open the pane and every ten seconds after that. Headers, text boxes and
  comments are not checked.

## Privacy

Your text goes from Word to `https://localhost` on your computer, and nowhere else. The pane loads one thing from the
internet: Microsoft's add-in library, `office.js`, which Microsoft requires to come from its servers. The pane's
security policy lets it send data only to Redline. This covers Redline's part; Word's own connected features follow your
Microsoft settings.

The certificate is signed by an authority made for that one signature. Its private key is never saved, so nobody can
use it to vouch for another site.

## How it is tested

`tests/test_word.py` runs the live checker against the real Redline over the add-in's own HTTPS certificate, with a
stand-in for Word that follows Microsoft's published API. A stand-in cannot show how Word itself behaves. That part has
to be tried in Word.
