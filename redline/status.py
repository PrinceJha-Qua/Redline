"""Is a verified case still good law, and what does it stand on?

overruled  the case itself was overruled (explicit OVERRULES edge)
caution    the case relies on a case that was later overruled: it cites one directly, more than in
           passing (see relies_on), and was decided before that overruling
good law   neither, in Redline's data.

With `as_of` (a year), only overrulings decided by then count: a 2023 brief citing Chevron cited good
law, and the overruling that came later (Loper Bright, 2024) is reported in `later`, not as the status. A passing mention of a later-overruled case is reported in
           `mentions` but does not make a case yellow: United States v. Lopez (Commerce Clause) cites
           Planned Parenthood v. Casey once, and does not rest on it.
"""
import re

LIMIT = 5

_OVERRULED_BY = """
MATCH (o:Case)-[r:OVERRULES]->(c:Case {id: $id})
RETURN o.id AS id, o.name AS name, o.cite AS cite, o.year AS year, r.partial AS partial, r.topic AS topic
ORDER BY o.year
"""

# One hop out from the cited case to a case that was overruled after the cited case was decided,
# by some other case (Brown cites Plessy because Brown overruled it).
# Written in two stages on purpose: as one pattern, Relate's planner picks a plan that scans every
# OVERRULES edge once the graph is large (0.2 ms on 170k cases, 274 ms on 446k). Anchoring on the
# cited case first keeps it a lookup (0.3 ms) with identical rows. See docs/SCALING_RELATE.md.
STANDS_ON = """
MATCH (c:Case {id: $id})-[r:CITES]->(m:Case)
WHERE m.status IS NOT NULL
WITH c, r, m
MATCH (m)<-[o:OVERRULES]-(by:Case)
WHERE by.year >= c.year AND by.id <> c.id
RETURN m.id AS id, m.name AS name, m.cite AS cite, m.year AS year, m.status AS status,
       r.weight AS weight, r.parenthetical AS parenthetical,
       by.id AS by_id, by.name AS by_name, by.cite AS by_cite, by.year AS by_year
ORDER BY r.weight DESC, by.year DESC
"""


# CAP counts every citation string, parallel citations included: an F.3d opinion citing a Supreme
# Court case once usually scores 3 (U.S., S.Ct., L.Ed.), a Supreme Court opinion 1.
# CourtListener's depth counts the same way: 3 is its commonest value for F.4th and F. Supp. 3d opinions, and in the
# opinions checked it often stands for a single mention with its S. Ct. and L. Ed. 2d citations.
SINGLE_MENTION = {"F3d": 3, "F2d": 3, "F4th": 3, "FSupp3d": 3, "US": 1}
_NOISE = re.compile(r"^\s*(quoting|citing|see|cf\.)\b|omitted|emphasis|alteration|brackets|quotation|internal", re.I)


def relies_on(case_id, weight, parenthetical):
    """More than one citation, or a parenthetical saying what the case was cited for."""
    if parenthetical and not _NOISE.search(parenthetical):
        return True
    return (weight or 0) > SINGLE_MENTION.get(case_id.split(":")[0], 1)


def _by(as_of, year):
    return as_of is None or (year or 0) <= as_of


def status_of(store, case, as_of=None):
    every = store.query(_OVERRULED_BY, {"id": case["id"]})
    overruled_by = [o for o in every if _by(as_of, o["year"])]
    later = [{"id": o["id"], "name": o["name"], "cite": o["cite"], "year": o["year"], "partial": o["partial"]}
             for o in every if not _by(as_of, o["year"])]
    out = _status(store, case, as_of, overruled_by)
    out["later"] = later
    if later and out["status"] != "overruled":
        o = later[0]
        out["reason"] += (f" Overruled{' in part' if o['partial'] else ''} later, by {o['name']}, {o['cite']} "
                          f"({o['year']}), after {as_of}.")
    return out


def _status(store, case, as_of, overruled_by):
    chains, mentions, seen = [], [], set()
    for row in store.query(STANDS_ON, {"id": case["id"]}):
        if row["id"] in seen or not _by(as_of, row["by_year"]):
            continue
        seen.add(row["id"])
        (chains if relies_on(case["id"], row["weight"], row["parenthetical"]) else mentions).append({
            "case": {"id": row["id"], "name": row["name"], "cite": row["cite"], "year": row["year"],
                     "status": row["status"]},
            "weight": row["weight"], "parenthetical": row["parenthetical"],
            "overruled_by": {"id": row["by_id"], "name": row["by_name"], "cite": row["by_cite"], "year": row["by_year"]},
        })
    if overruled_by:
        full = [o for o in overruled_by if not o["partial"]]
        label = "overruled" if full else "overruled in part"
        first = (full or overruled_by)[0]
        reason = f"{label.capitalize()} by {first['name']}, {first['cite']} ({first['year']})."
        return {"status": label, "reason": reason, "overruled_by": overruled_by, "stands_on": chains[:LIMIT],
                "mentions": mentions[:LIMIT]}
    if chains:
        top = chains[0]
        more = f" and {len(chains) - 1} other overruled case{'s' if len(chains) > 2 else ''}" if len(chains) > 1 else ""
        reason = (f"Relies on {top['case']['name']}, {top['case']['cite']}{more}, "
                  f"later overruled by {top['overruled_by']['name']} ({top['overruled_by']['year']}).")
        return {"status": "caution", "reason": reason, "overruled_by": [], "stands_on": chains[:LIMIT],
                "stands_on_total": len(chains), "mentions": mentions[:LIMIT]}
    reason = f"No overruling by {as_of} in Redline's data." if as_of else "No overruling found in Redline's data."
    if mentions:
        m = mentions[0]
        reason += (f" It mentions {m['case']['name']} once in passing (later overruled by "
                   f"{m['overruled_by']['name']}, {m['overruled_by']['year']}); a single mention is not counted as reliance.")
    return {"status": "good law", "reason": reason, "overruled_by": [], "stands_on": [], "mentions": mentions[:LIMIT]}
