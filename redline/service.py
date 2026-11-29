"""The operations every surface shares: the HTTP API, the MCP tools and the command line."""
import os
import re

from . import agent
from .status import status_of
from .store import Store, research_store_path
from .verify import check, coverage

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
            _research_store = Store(str(rp))
    return _research_store


def as_of_year(value):
    """2023, "2023" or "2023-05-01" -> 2023. Overrulings are recorded by year."""
    if value in (None, ""):
        return None
    m = re.match(r"\s*(\d{4})", str(value))
    if not m or not (1754 <= int(m.group(1)) <= 2100):
        raise ValueError(f"as_of must be a year or a date, such as 2023 or 2023-05-01; got {value!r}.")
    return int(m.group(1))


def check_text(text, as_of=None, suggest=True):
    if len(text) > MAX_TEXT:
        raise ValueError(f"The text is {len(text):,} characters; the limit is {MAX_TEXT:,}.")
    result = check(store(), text, as_of_year(as_of))
    return agent.suggest_for(store(), result) if suggest else result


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


def get_case(case_id):
    s = store()
    rs = research_store()
    # The court is matched by its id (the case's court property), so a store without DECIDED_BY edges
    # gives the same answer.
    rows = s.query("MATCH (c:Case {id: $id}) OPTIONAL MATCH (k:Court {id: c.court}) "
                   "RETURN c AS case, k.name AS court_name", {"id": case_id})
    if not rows:
        return None
    case = rows[0]["case"]
    case["court_name"] = rows[0]["court_name"]
    st = status_of(s, case)
    # cites and cited_by use the research store (full CITES edges)
    cites = rs.query("MATCH (c:Case {id: $id})-[r:CITES]->(t:Case) RETURN t.id AS id, t.name AS name, t.cite AS cite, "
                     "t.year AS year, t.status AS status, r.weight AS weight, r.parenthetical AS parenthetical "
                     "ORDER BY r.weight DESC LIMIT 25", {"id": case_id})
    cited_by = rs.query("MATCH (c:Case {id: $id})<-[r:CITES]-(f:Case) RETURN f.id AS id, f.name AS name, f.cite AS cite, "
                        "f.year AS year, f.court AS court, r.weight AS weight, r.parenthetical AS parenthetical "
                        "ORDER BY r.weight DESC, f.year DESC LIMIT 25", {"id": case_id})
    overrules = s.query("MATCH (c:Case {id: $id})-[r:OVERRULES]->(o:Case) RETURN o.id AS id, o.name AS name, "
                        "o.cite AS cite, o.year AS year, r.partial AS partial", {"id": case_id})
    return {"case": case, "status": st["status"], "reason": st["reason"], "overruled_by": st["overruled_by"],
            "overrules": overrules, "stands_on": st["stands_on"], "mentions": st.get("mentions", []), "cites": cites, "cited_by": cited_by}


def search(q, limit=10):
    words = re.findall(r"[A-Za-z0-9]+", q or "")
    if not words:
        return []
    limit = max(1, min(int(limit), 50))
    query = ("CALL db.index.fulltext.queryNodes('case_name', $q) YIELD node, score "
             "RETURN node.id AS id, node.name AS name, node.cite AS cite, node.court AS court, node.year AS year, "
             "node.status AS status, node.cited_by AS cited_by, score "
             "ORDER BY node.cited_by DESC, score DESC LIMIT $limit")  # the most-cited match first: "Chevron" means Chevron
    rows = store().query(query, {"q": " AND ".join(words), "limit": limit})
    return rows or store().query(query, {"q": " OR ".join(words), "limit": limit})


def get_coverage():
    s = store()
    meta = s.query("MATCH (m:Meta) RETURN m AS meta")[0]["meta"]
    return {"engine": "Relate", "store": str(s.path), "hosted": os.getenv("REDLINE_HOSTED") == "1", "pack": meta["pack"], "built": meta["built"],
            "cases": meta["cases"], "citations": meta["citations"], "overrulings": meta["overrulings"],
            "reporters": list(coverage(s).values()), "sources": meta["sources"],
            "verdicts": {"VERIFIED": "The case exists. Status: good law, caution or overruled.",
                         "FABRICATED": "Points into a volume Redline holds in full, and cannot be right.",
                         "UNVERIFIABLE": "Outside Redline's coverage. Never called fake."}}
