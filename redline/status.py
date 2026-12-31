"""Is a verified case still good law, and what does it stand on?

overruled  the case itself was overruled or abrogated: an explicit OVERRULES edge, or a court's own
           sentence saying so (data/treatments.json.gz, read from every published opinion by
           ingest/treatments.py). "In part" and "on other grounds" both give "overruled in part", and the
           reason says which of the two the court wrote.
caution    the case relies on a case that was later overruled: it cites one directly, more than in
           passing (see relies_on), and was decided before that overruling. Or a later court disapproved it.
good law   neither, in Redline's data.

With `as_of` (a year), only overrulings decided by then count: a 2023 brief citing Chevron cited good
law, and the overruling that came later (Loper Bright, 2024) is reported in `later`, not as the status. A passing mention of a later-overruled case is reported in
           `mentions` but does not make a case yellow: United States v. Lopez (Commerce Clause) cites
           Planned Parenthood v. Casey once, and does not rest on it.
"""
import gzip
import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path

LIMIT = 5
TREATMENTS = Path(__file__).resolve().parents[1] / "data" / "treatments.json.gz"
GROUNDS = {"": "", "part": " in part", "other": " on other grounds"}


@lru_cache(maxsize=1)
def treatments():
    """What later opinions say was done to each case: {case id: [row]}, the best attested first."""
    return json.loads(gzip.decompress(TREATMENTS.read_bytes())) if TREATMENTS.exists() else {}


def treatments_digest():
    """Which edition of that data answered: a proof record names it (record.engine)."""
    return hashlib.sha256(TREATMENTS.read_bytes()).hexdigest() if TREATMENTS.exists() else ""


def _said(case_id):
    """The rows for one case, each as an overruling with the sentence a court wrote about it."""
    out = []
    for row in treatments().get(case_id, ()):
        by_id, name, cite, year, court, verb, kind, opinions, words, s_name, s_cite, s_year = row
        out.append({"id": by_id, "name": name, "cite": cite, "year": year, "court": court, "partial": bool(kind),
                    "topic": None, "verb": verb, "grounds": kind, "opinions": opinions, "said": words,
                    "said_by": {"name": s_name, "cite": s_cite, "year": s_year}})
    return out


def overrulings_of(store, case_id):
    """Every overruling of a case on record: the store's own edges, then what courts say."""
    edges, said = store.query(_OVERRULED_BY, {"id": case_id}), _said(case_id)
    for e in edges:
        same = next((s for s in said if s["id"] == e["id"]), None)
        if same:   # the list names the overruling, a court's sentence shows it
            said.remove(same)
            e.update({k: same[k] for k in ("opinions", "said", "said_by")})
    return edges + said


def listed(rows):
    """Search and citation lists carry the store's own status; add what courts say of the cases it has none for."""
    for r in rows:
        if r.get("status") is None:
            said = [o for o in _said(r["id"]) if o["verb"] != "disapproved"]
            if said:
                r["status"] = "overruled in part" if all(o["partial"] for o in said) else "overruled"
    return rows


def in_words(o):
    """'Abrogated on other grounds by Y, 5 F.3d 6 (2001).' and the sentence it was read from."""
    verb = (o.get("verb") or "overruled").capitalize()
    how = GROUNDS[o["grounds"]] if "grounds" in o else " in part" if o["partial"] else ""
    line = f"{verb}{how} by {o['name']}, {o['cite']} ({o['year']})."
    if o.get("said"):
        s = o["said_by"]
        who = "In its words" if s["cite"] == o["cite"] else f"{s['name']}{', ' if s['cite'] else ''}{s['cite']} ({s['year']})"
        many = f" {o['opinions']:,} opinions say so." if o["opinions"] > 1 else ""
        line += f"{many} {who}: \u201c{o['said']}\u201d"
    elif o.get("said_by"):   # listed, without a court's sentence (ingest/treatments.py, congress)
        line += f" Listed in the {o['said_by']['name']}. No opinion Redline read puts it in words, so read {o['name']} for how much of the case is gone."
    return line

_OVERRULED_BY = """
SELECT o.id, o.name, o.cite, o.year, r.partial, r.topic
FROM overrules r JOIN every_case o ON o.n = r.new
WHERE r.old = (SELECT n FROM walked WHERE id = :id) ORDER BY o.year, r.n
"""

# One hop out from the cited case to a case that was overruled after the cited case was decided,
# by some other case (Brown cites Plessy because Brown overruled it).
STANDS_ON = """
SELECT m.id, m.name, m.cite, m.year, m.status, r.weight, r.parenthetical,
       o.id AS by_id, o.name AS by_name, o.cite AS by_cite, o.year AS by_year
FROM cites r JOIN overrules x ON x.old = r.cited JOIN every_case m ON m.n = r.cited
     JOIN every_case o ON o.n = x.new JOIN printed c ON c.n = r.citing
WHERE r.citing = (SELECT n FROM walked WHERE id = :id) AND o.year >= c.year AND o.n <> c.n
ORDER BY r.weight DESC, o.year DESC, r.n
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
    every = overrulings_of(store, case["id"])
    overruled_by = [o for o in every if _by(as_of, o["year"])]
    later = [{"id": o["id"], "name": o["name"], "cite": o["cite"], "year": o["year"], "partial": o["partial"],
              "verb": o.get("verb") or "overruled"} for o in every if not _by(as_of, o["year"])]
    out = _status(store, case, as_of, overruled_by)
    out["later"] = later
    if later and out["status"] != "overruled":
        o = later[0]
        out["reason"] += (f" {o['verb'].capitalize()}{' in part' if o['partial'] else ''} later, by {o['name']}, {o['cite']} "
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
    disapproved = [o for o in overruled_by if o.get("verb") == "disapproved"]
    overruled = [o for o in overruled_by if o.get("verb") != "disapproved"]
    if overruled:
        full = [o for o in overruled if not o["partial"]]
        first = (full or overruled)[0]
        return {"status": "overruled" if full else "overruled in part", "reason": in_words(first),
                "overruled_by": [first] + [o for o in overruled if o is not first],
                "stands_on": chains[:LIMIT], "mentions": mentions[:LIMIT]}
    if disapproved:
        return {"status": "caution", "reason": in_words(disapproved[0]), "overruled_by": disapproved,
                "stands_on": chains[:LIMIT], "stands_on_total": len(chains), "mentions": mentions[:LIMIT]}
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
