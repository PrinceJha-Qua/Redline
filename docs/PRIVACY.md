# Privacy

Redline is built so that a brief can be checked without the text leaving the machine it runs on.
Each guarantee below is enforced by a test in [`tests/test_privacy.py`](../tests/test_privacy.py)
that fails if the guarantee breaks.

| Guarantee | How it holds | Test |
|---|---|---|
| No network connection while checking | Every verdict, repair and markup is a query against the local Relate store. Nothing calls out. | `test_checking_opens_no_network_connection` blocks every socket connect and DNS lookup, then checks, repairs and marks up a brief. |
| No brief text in logs | Redline logs no request bodies. Uvicorn's access log records only the method and path. | `test_no_brief_text_in_logs` sends a brief carrying a unique marker, then searches every log record for it. |
| Uploads never touch the disk | `/api/markup` reads the upload into memory and returns the marked-up file in the response. Starlette normally spools a multipart file over 1 MB to a temporary file; Redline raises that threshold above its 10 MB upload limit. | `test_uploads_never_touch_the_disk` fails on any file write, temporary file or spool rollover while a 2.5 MB brief and a .docx are marked up. |
| The graph is opened read-only | The store is opened with `read_only=True`. The what-if writes inside a transaction that Relate refuses to commit. | `test_graph_is_opened_read_only`, and `tests/test_store.py`, which also checks that the store's files are byte-identical after every test. |
| The page can only talk to this server | Every response carries a Content-Security-Policy: `default-src 'self'`, `connect-src 'self'`, `script-src 'self'`, `frame-ancestors 'none'`. The pages have no inline scripts. | `test_pages_can_only_talk_to_this_server` and `test_pages_have_no_inline_scripts`. |

## The hosted demo

The hosted demo runs the same code, so the same guarantees hold on that server: nothing is stored,
logged or sent onward. But your text does travel to that server to be checked. Use the demo for
public text. Check client documents with Redline running on your own machine:

```bash
git clone https://github.com/PrinceJha-Qua/Redline redline && cd redline
make setup && make run      # http://127.0.0.1:8000
```

## Redline Lens

The browser extension sends nothing until you click **Check this page**, or turn on auto-check for a
site yourself. It then sends that page's visible text to the Redline server you chose (your own
machine by default). It stores your settings, never page text.
