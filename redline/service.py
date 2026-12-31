"""The operations every surface shares: the HTTP API, the MCP tools and the command line."""
import os
import re

from . import agent, certificate, record
from .opinions import Shelf
from .quotes import check_quotes
from .status import listed, status_of, treatments
from .store import open_store, research_store_path
from .directory import directory
from .verify import check, coverage, listed_volumes, page_map, store_shape, volume_shape

_store = None
_research_store = None
MAX_TEXT = 200_000


def store():
    global _store
    if _store is None:
        _store = open_store()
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
            _research_store = open_store(rp)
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


_CASE_HYBRID = """
MATCH (v:Volume {key: $vkey})
UNWIND range(0, size(v.ids) - 1) AS i
WITH v, i WHERE v.ids[i] = $id
OPTIONAL MATCH (k:Court {id: v.courts[i]})
RETURN v.ids[i] AS id, v.names[i] AS name, v.titles[i] AS title,
       toString(v.vol) + ' ' + v.reporter + ' ' + toString(v.starts[i]) AS cite,
       v.courts[i] AS court, v.years[i] AS year, v.dates[i] AS date,
       v.starts[i] AS first_page, v.ends[i] AS last_page,
       k.name AS court_name
"""

_HYBRID_SEARCH = """
CALL db.index.fulltext.queryNodes('volume_names', $q) YIELD node AS v, score
WITH v, score ORDER BY score DESC, v.key LIMIT 300
UNWIND range(0, size(v.names) - 1) AS i
WITH v, i, score
WHERE ($all AND ALL(w IN $words WHERE toLower(v.names[i]) CONTAINS w))
   OR (NOT $all AND ANY(w IN $words WHERE toLower(v.names[i]) CONTAINS w))
OPTIONAL MATCH (c:Case {id: v.ids[i]})
RETURN v.ids[i] AS id, v.names[i] AS name,
       toString(v.vol) + ' ' + v.reporter + ' ' + toString(v.starts[i]) AS cite,
       v.courts[i] AS court, v.years[i] AS year,
       c.status AS status, coalesce(c.cited_by, 0) AS cited_by, score
ORDER BY cited_by DESC, score DESC LIMIT $limit
"""


# The most-cited match first: "Chevron" means Chevron.
_CASE_SEARCH = """
CALL db.index.fulltext.queryNodes('case_name', $q) YIELD node, score
RETURN node.id AS id, node.name AS name, node.cite AS cite, node.court AS court, node.year AS year,
       node.status AS status, node.cited_by AS cited_by, score
ORDER BY node.cited_by DESC, score DESC LIMIT $limit
"""


_CASE_NODE = """
MATCH (c:Case {id: $id}) OPTIONAL MATCH (k:Court {id: c.court})
RETURN c AS case, k.name AS court_name
"""
_OVERRULES = """
MATCH (c:Case {id: $id})-[r:OVERRULES]->(o:Case)
RETURN o.id AS id, o.name AS name, o.cite AS cite, o.year AS year, r.partial AS partial
"""


def get_case(case_id):
    s = store()
    rs = research_store()
    # The court is matched by its id (the case's court property), so a store without DECIDED_BY edges
    # gives the same answer.
    rows = s.query(_CASE_NODE, {"id": case_id})
    if rows:
        case = rows[0]["case"]
        case["court_name"] = rows[0]["court_name"]
    elif volume_shape(s, ":".join(case_id.split(":")[:2])) == "hybrid":
        parts = case_id.split(":")
        if len(parts) < 2:
            return None
        hrows = s.query(_CASE_HYBRID, {"vkey": f"{parts[0]}:{parts[1]}", "id": case_id})
        if not hrows:
            return None
        row = hrows[0]
        case = {k: row[k] for k in ("id", "name", "cite", "court", "year", "date", "first_page", "last_page", "court_name")}
        if row.get("title"):
            case["title"] = row["title"]
    else:
        return None
    st = status_of(s, case)
    # cites and cited_by use the research store (full CITES edges)
    cites = listed(rs.query("MATCH (c:Case {id: $id})-[r:CITES]->(t:Case) RETURN t.id AS id, t.name AS name, t.cite AS cite, "
                     "t.year AS year, t.status AS status, r.weight AS weight, r.parenthetical AS parenthetical "
                     "ORDER BY r.weight DESC LIMIT 25", {"id": case_id}))
    cited_by = rs.query("MATCH (c:Case {id: $id})<-[r:CITES]-(f:Case) RETURN f.id AS id, f.name AS name, f.cite AS cite, "
                        "f.year AS year, f.court AS court, r.weight AS weight, r.parenthetical AS parenthetical "
                        "ORDER BY r.weight DESC, f.year DESC LIMIT 25", {"id": case_id})
    overrules = s.query(_OVERRULES, {"id": case_id})
    return {"case": case, "status": st["status"], "reason": st["reason"], "overruled_by": st["overruled_by"],
            "overrules": overrules, "stands_on": st["stands_on"], "mentions": st.get("mentions", []), "cites": cites, "cited_by": cited_by}


def search(q, limit=10):
    raw_words = re.findall(r"[A-Za-z0-9]+", q or "")
    if not raw_words:
        return []
    words = [w for w in raw_words if w.lower() not in {"v", "vs"}] or raw_words
    limit = max(1, min(int(limit), 50))
    s = store()
    lowered = [w.lower() for w in words]

    def find(joiner, every):
        rows = []
        if store_shape(s) != "hybrid":
            rows = s.query(_CASE_SEARCH, {"q": joiner.join(words), "limit": limit})
        if store_shape(s) == "hybrid" or listed_volumes(s):
            have = {r["id"] for r in rows}
            rows += [r for r in s.query(_HYBRID_SEARCH, {"q": joiner.join(words), "words": lowered, "all": every, "limit": limit})
                     if r["id"] not in have]
            rows.sort(key=lambda r: -(r["cited_by"] or 0))  # stable: each query's own order breaks ties
        return listed(rows[:limit])
    return find(" AND ", True) or find(" OR ", False)


def get_coverage():
    s = store()
    meta = s.query("MATCH (m:Meta) RETURN m AS meta")[0]["meta"]
    return {"engine": "SQLite, built from the Relate graph" if s.path.suffix == ".sqlite" else "Relate", "store": str(s.path), "hosted": os.getenv("REDLINE_HOSTED") == "1", "pack": meta["pack"], "built": meta["built"],
            "cases": meta["cases"], "citations": meta["citations"], "overrulings": meta["overrulings"],
            "treated": len(treatments()),   # cases that later opinions call overruled, abrogated or disapproved
            "volumes": meta.get("volumes"),
            "opinion_texts": shelf().count(),
            "directory": directory().about(),
            "reporters": list(coverage(s).values()), "sources": meta["sources"],
            "verdicts": {"VERIFIED": "The case exists. Status: good law, caution or overruled.",
                         "FABRICATED": "Points into a volume Redline holds in full, and cannot be right.",
                         "UNVERIFIABLE": "Outside Redline's coverage. Never called fake."}}
