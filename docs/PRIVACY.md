# Privacy: nothing you check leaves your machine

A brief is confidential client work. ABA Formal Opinion 512 (July 2024) reminds lawyers that the duty of
confidentiality applies when they use AI tools. So Redline is built to run where the brief already is,
and to keep nothing.

## What Redline guarantees, and the test that holds it

| Guarantee | How | Enforced by |
|---|---|---|
| **No network calls while checking.** Checking, Word markup, repairs and `find_authority` never connect to anything but the local machine. All 6.7 million cases are in the local store; there is no API, model, or telemetry call. | Every verdict is a query on a SQLite file in the same process. | `tests/test_privacy.py::test_checking_marking_up_and_researching_make_no_network_connection` blocks every non-local connection, then runs all four. A control test confirms the guard catches a real outbound request. |
| **Quotations are compared on this machine.** The opinions are read from local files. Their text gets here only when you run `redline opinions add`, which downloads whole volumes from static.case.law. That site learns the volume number, never the case or the quotation. | `redline/quotes.py` and `redline/opinions.py` have no network code | the same no-network test, which checks a quotation too |
| **No brief text in logs.** | Requests are logged by path only. What follows the `?` in an address, such as a case name or a research question, is cut off before the line is written; brief text is never logged. | `tests/test_guard.py::test_search_words_never_reach_the_log`, and `test_brief_text_never_reaches_the_logs` sends a marker brief and searches every log record for it. |
| **No copies on disk.** Uploaded Word, PDF, Markdown and text files are read and written in memory, then discarded. | `redline/markup.py` and `redline/pages.py` work on bytes; the API never saves uploads. | `test_markup_writes_no_temporary_files` points the temp directory at an empty folder and checks that it stays empty. `tests/test_privacy_strict.py::test_uploads_never_touch_the_disk` fails on any file write or multipart spool while a 2.5 MB brief is uploaded (Redline raises Starlette's spool threshold above its 10 MB upload limit). |
| **The store is never written.** | The store is opened read-only. A what-if runs on a copy in memory, which is thrown away. | `tests/test_api.py::test_check_and_store_unchanged` hashes the store before and after checking every test brief; `tests/test_agent.py::test_what_if_rolls_back_and_never_touches_the_store` does the same around a what-if. |
| **The pages cannot send your text anywhere else.** | Every page is served with `Content-Security-Policy: connect-src 'self'`, so the browser refuses any request from the page to another site. Fonts and scripts are served locally: no CDN, analytics or trackers. The one exception is the pane inside Word, which must load Microsoft's `office.js` from Microsoft; it is held to the same `connect-src 'self'`. The pages run no inline script (`script-src 'self'`). | `test_privacy_headers_on_pages_and_api`; `tests/test_privacy_strict.py::test_pages_can_only_talk_to_this_server` and `test_pages_have_no_inline_scripts` |
| **A proof record does not contain the brief.** It holds the citations, the names in them, the file name, and hashes of the file and its words. Records are made and rerun in memory. | `redline/record.py` | `tests/test_record.py::test_the_record_never_holds_the_brief` and `test_records_leave_no_trace` |
| **A certificate makes one call only if you ask for it.** With the independent timestamp turned on, Redline sends the certificate's SHA-256 hash and a random number to a public timestamp service. No text, name or file is sent, though the service sees your internet address. It is off by default, and checking a timestamp later needs no network. | `redline/stamp.py`, the only module that connects out | `tests/test_certificate.py::test_a_timestamp_covers_the_certificate_and_sends_only_its_hash`, `test_nothing_connects_unless_a_timestamp_is_asked_for` and `test_a_stamped_certificate_is_checked_without_the_network` |
| **No caching, no referrer leaks.** | API responses carry `Cache-Control: no-store`; every page sends `Referrer-Policy: no-referrer`. | `test_privacy_headers_on_pages_and_api` |

## Where your text goes, by surface

| Surface | Where the text is processed |
|---|---|
| `make run`, then the browser at `127.0.0.1:8000` | Your machine only |
| `redline check` / `markup` / `record` / `certify` / `rerun` / `toa` (CLI) | Your machine only (`certify --timestamp` also sends one hash) |
| MCP over stdio (Claude Code, Claude Desktop, Cursor) | Your machine only. Redline itself makes no calls; your AI tool sees the draft as it always would |
| Redline Lens (browser extension) | **Your own Redline at `127.0.0.1:8000` by default.** Nothing is sent until you click "Check this page", and no page text is stored |
| Redline for Word (`redline word`) | Your machine only. The pane loads Microsoft's `office.js` from Microsoft and may send data only to Redline ([details](WORD.md#privacy)) |
| **The hosted demo** | The demo server. Each page says so. It keeps nothing (the same guarantees above), but **use it for public or sample text only.** For client documents, run Redline locally |

Proof records and the checker link to the real case on CourtListener. Following a link is your choice, opens
that site, and tells it which case you looked up; Redline itself never contacts it.

## Run it fully offline

After `make setup` (and `make all-cases` for every case), Redline needs no network at
all. Disconnect, run `make run`, and check briefs.
