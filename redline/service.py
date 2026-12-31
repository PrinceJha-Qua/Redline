"""The operations every surface shares: the HTTP API, the MCP tools and the command line."""
import os
import re

from . import agent, certificate, record
from .opinions import Shelf
from .quotes import check_quotes
from .status import listed, status_of, treatments
from .store import Store, research_store_path
from .directory import directory
from .verify import check, coverage, page_map

_store = None
_research_store = None
MAX_TEXT = 200_000


def store():
    global _store
    if _store is None:
        _store = Store()
    return _store


def research_store():
    """The research store for find_authority, related and what-if.

    When REDLINE_RESEARCH_STORE is unset it falls back to REDLINE_STORE (or the default), so the
    path equals the verdict store's path and Python returns the same Store object — one store,
    opened once, used for everything. This keeps behaviour identical to before when neither variable
    is set.
    """
    global _research_store
    if _research_store is None:
        rp = research_store_path()
        vp = store().path
        # Reuse the verdict store if the paths are the same (default: neither var set).
        if rp == vp:
            _research_store = store()
        else:
            _research_store = Store(rp)
    return _research_store


def shelf():
    """The opinions whose text is on this machine, for quote checking."""
    return Shelf()


def as_of_year(value):
    """2023, "2023" or "2023-05-01" -> 2023. Overrulings are recorded by year."""
    if value in (None, ""):
        return None
    m = re.match(r"\s*(\d{4})", str(value))
    if not m or not (1754 <= int(m.group(1)) <= 2100):
        raise ValueError(f"The filing date (as_of) must be a year or a date, such as 2023 or 2023-05-01; got {value!r}.")
    return int(m.group(1))


def check_text(text, as_of=None, suggest=True):
    if len(text) > MAX_TEXT:
        raise ValueError(f"The text is {len(text):,} characters; the limit is {MAX_TEXT:,}.")
    result = check(store(), text, as_of_year(as_of))
    result["quotes"], result["quote_summary"] = check_quotes(text, result["citations"], shelf())
    return agent.suggest_for(store(), result) if suggest else result


def make_record(text, as_of=None, name=None, file_bytes=None):
    """The proof record for `text` (see redline/record.py)."""
    if file_bytes is None and len(text) > MAX_TEXT:
        raise ValueError(f"The text is {len(text):,} characters; the limit is {MAX_TEXT:,}.")
    return record.build(store(), text, as_of_year(as_of), name, file_bytes)


def certificate_preview(text, as_of=None):
    """What a certificate for this document would leave to the signer, and the standard statement."""
    r = make_record(text, as_of, file_bytes=b"")
    return {"summary": r["summary"], "left": certificate.left_to_signer(r), "statement": certificate.default_statement(r)}


def make_certificate(text, as_of, name, file_bytes, details=None, timestamp=False):
    """The verification certificate for a file (see redline/certificate.py)."""
    return certificate.build(make_record(text, as_of, name, file_bytes), details, timestamp)


def rerun_record(data, text=None, file_bytes=None):
    """Run a saved proof record or certificate (the bytes of its .json or .pdf) against this store and compare."""
    found = record.read_json(data)
    if certificate.is_certificate(found):
        return certificate.check(store(), certificate.validate(found), text, file_bytes)
    return record.rerun(store(), record.validate(found), text, file_bytes)


def table_of_authorities(data, name, as_of=None):
    """The table of authorities of a .pdf, .docx, .txt or .md brief, and what is wrong with the one in it."""
    from . import pages, toa  # pages reads Word files through markup, which imports this module

    result, _ = toa.analyse(store(), pages.read(data, name), as_of_year(as_of))
    return {"document": name, **result}


def table_of_authorities_file(data, name, as_of=None, passim=False):
    """(Word file, result, what was done). A Word brief comes back with its citations marked and the table in it;
    anything else gives a new Word file that holds the table."""
    from . import pages, toa, toa_docx

    brief = pages.read(data, name)
    result, work = toa.analyse(store(), brief, as_of_year(as_of))
    if not result["authorities"]:
        raise ValueError("No authorities were found in this brief, so there is no table to build.")
    if isinstance(brief, pages.WordBrief):
        out, done = toa_docx.into_brief(brief, result, work, passim)
    else:
        out, done = toa_docx.new_file(result, passim), "new"
    return out, {"document": name, **result}, done


def pages_around(volume, page):
    """The case on a page of a volume (key such as "F3d:925"), and the cases printed before and after it."""
    found = page_map(store(), volume, page)
    return found if found["on"] or found["before"] or found["after"] else None


def suggest(name):
    return agent.did_you_mean(store(), name[:300])


def find_authority(proposition, circuit=None, limit=5, as_of=None):
    return agent.find_authority(research_store(), proposition, circuit, max(1, min(int(limit), 10)), as_of_year(as_of))


def related(case_ids, limit=5):
    return agent.related(research_store(), case_ids, max(1, min(int(limit), 20)))


def what_if(case_id, text=None):
    if text and len(text) > MAX_TEXT:
        raise ValueError(f"The text is {len(text):,} characters; the limit is {MAX_TEXT:,}.")
    return agent.what_if(research_store(), case_id, text)


_CASE = """
SELECT c.id, c.name, c.title, c.cite, c.court, c.year, c.date, c.first_page, c.last_page, c.stub, c.cluster, c.attested, c.status,
       coalesce(t.times, 0) AS cited_by, k.name AS court_name
FROM every_case c LEFT JOIN cited t ON t.n = c.n LEFT JOIN courts k ON k.id = c.court
WHERE c.n = coalesce((SELECT n FROM cases WHERE volume = :key AND id = :id), (SELECT n FROM walked WHERE id = :id))
"""
_OVERRULES = """
SELECT o.id, o.name, o.cite, o.year, r.partial
FROM overrules r JOIN every_case o ON o.n = r.old WHERE r.new = (SELECT n FROM walked WHERE id = :id) ORDER BY r.n
"""
_CITES = """
SELECT t.id, t.name, t.cite, t.year, t.status, r.weight, r.parenthetical
FROM cites r JOIN every_case t ON t.n = r.cited
WHERE r.citing = (SELECT n FROM walked WHERE id = :id) ORDER BY r.weight DESC, r.n LIMIT 25
"""
_CITED_BY = """
SELECT f.id, f.name, f.cite, f.year, f.court, r.weight, r.parenthetical
FROM cites r JOIN every_case f ON f.n = r.citing
WHERE r.cited = (SELECT n FROM walked WHERE id = :id) ORDER BY r.weight DESC, f.year DESC, r.n LIMIT 25
"""
# The most-cited match first: "Chevron" means Chevron.
_SEARCH = """
WITH found AS (SELECT names.rowid AS n, coalesce(t.times, 0) AS cited_by FROM names LEFT JOIN cited t ON t.n = names.rowid
               WHERE names MATCH :q ORDER BY cited_by DESC, names.rowid LIMIT :limit)
SELECT c.id, c.name, c.cite, c.court, c.year, c.status, f.cited_by
FROM found f JOIN every_case c ON c.n = f.n ORDER BY f.cited_by DESC, f.n
"""


def get_case(case_id):
    s, rs, on = store(), research_store(), {"id": case_id}
    rows = s.query(_CASE, {"key": ":".join(case_id.split(":")[:2]), **on})
    if not rows:
        return None
    case = {k: v for k, v in rows[0].items() if v is not None or k in ("court_name", "title")}
    st = status_of(s, case)
    return {"case": case, "status": st["status"], "reason": st["reason"], "overruled_by": st["overruled_by"],
            "overrules": s.query(_OVERRULES, on), "stands_on": st["stands_on"], "mentions": st.get("mentions", []),
            "cites": listed(rs.query(_CITES, on)), "cited_by": rs.query(_CITED_BY, on)}


def search(q, limit=10):
    """Cases by name, most cited first: with every word, else with words that start so ("Telecomm"), else with any of the words."""
    raw_words = re.findall(r"[A-Za-z0-9]+", q or "")
    words = [w for w in raw_words if w.lower() not in {"v", "vs"}] or raw_words
    limit = max(1, min(int(limit), 50))
    for joiner, end in ((" AND ", ""), (" AND ", "*"), (" OR ", "")) if words else ():
        rows = store().query(_SEARCH, {"q": joiner.join(f'"{w}"{end}' for w in words), "limit": limit})
        if rows:
            return listed(rows)
    return []


def get_coverage():
    s = store()
    meta = s.meta
    return {"engine": "SQLite", "store": str(s.path), "hosted": os.getenv("REDLINE_HOSTED") == "1", "pack": meta["pack"], "built": meta["built"],
            "cases": meta["cases"], "citations": meta["citations"], "overrulings": meta["overrulings"],
            "treated": len(treatments()),   # cases that later opinions call overruled, abrogated or disapproved
            "volumes": meta.get("volumes"),
            "opinion_texts": shelf().count(),
            "directory": directory().about(),
            "reporters": list(coverage(s).values()), "sources": meta["sources"],
            "verdicts": {"VERIFIED": "The case exists. Status: good law, caution or overruled.",
                         "FABRICATED": "Points into a volume Redline holds in full, and cannot be right.",
                         "UNVERIFIABLE": "Outside Redline's coverage. Never called fake."}}
