"""Tools for a drafting agent: find real authority instead of recalling it, repair a bad citation,
and ask what a brief would lose if a case were overruled.

find_authority   a proposition -> the cases courts have cited for it, in the courts' own words
                 (the parentheticals on CITES edges: "(holding that temporal proximity alone ...)"),
                 and the appeals-court opinions that said so
did_you_mean     a case name -> the real cases with that name, and where they are reported
related          cases courts cite together with the given ones (co-citation, Salton's cosine)
what_if          overrule a case in a copy of the store in memory, measure who relied on it and
                 re-check a brief with the same code, then drop the copy

Every answer is a database query. Nothing is generated.
"""
import json
import math
import re

from .citations import _ABBREVIATIONS as ABBREVIATIONS, extract
from .status import listed, relies_on, status_of
from .verify import check

_STOP = set("""a about above after again against all also although an and any are as at be because been before
being below between both but by can could did do does doing down during each either even every few for from further
had has have having here how however if in into is it its itself just may might more most must no nor not now of off
on once only or other our out over own same shall should so some such than that the their them then there these they
this those through to too under until up upon very was were what when where whether which while who whom why will
with within without would court courts case cases held holding hold holds finding noting""".split())

_CIRCUITS = {"first": "1st", "second": "2d", "third": "3d", "fourth": "4th", "fifth": "5th", "sixth": "6th",
             "seventh": "7th", "eighth": "8th", "ninth": "9th", "tenth": "10th", "eleventh": "11th",
             "dc": "D.C.", "d.c.": "D.C.", "federal": "Fed.", "fed": "Fed."}


def court_label(circuit):
    """"Third", "3rd", "3d Cir." or "3" -> "3d Cir." (the court field in the store)."""
    if not circuit:
        return None
    c = circuit.strip().lower().replace(" circuit", "").replace(" cir.", "").replace(" cir", "").strip()
    if c in _CIRCUITS:
        return f"{_CIRCUITS[c]} Cir."
    m = re.match(r"(\d{1,2})", c)
    if m:
        n = int(m.group(1))
        return f"{n}{'st' if n == 1 else 'd' if n in (2, 3) else 'th'} Cir."
    return circuit


def _terms(text):
    words = re.findall(r"[A-Za-z][A-Za-z\-]+", text or "")
    return list(dict.fromkeys(w.lower() for w in words if len(w) > 2 and w.lower() not in _STOP))


_FIND = """
WITH found AS (SELECT rowid AS n, -bm25(said) AS score FROM said WHERE said MATCH :q ORDER BY score DESC, rowid LIMIT :pool)
SELECT a.id AS a_id, a.name AS a_name, a.cite AS a_cite, a.court AS a_court, a.year AS a_year,
       b.id, b.name, b.cite, b.court, b.year, coalesce(t.times, 0) AS cited_by, r.parenthetical, f.score
FROM found f JOIN cites r ON r.n = f.n JOIN every_case a ON a.n = r.citing JOIN every_case b ON b.n = r.cited
     LEFT JOIN cited t ON t.n = r.cited ORDER BY f.score DESC, f.n
"""


RELEVANCE = 0.35  # a result must score at least this share of the best one


def find_authority(store, proposition, circuit=None, limit=5, as_of=None):
    """Cases courts have cited for `proposition`, ranked by how well and how often the courts' own
    descriptions match it. With `circuit`, that circuit's descriptions come first, and its opinions are
    returned as circuit authority."""
    terms = _terms(proposition)
    if not terms:
        return {"proposition": proposition, "authorities": [], "circuit_opinions": [], "query": None}
    court = court_label(circuit)
    params = {"q": " OR ".join(f'"{t}"' for t in terms), "pool": 300}
    rows = store.query(_FIND, params)
    if as_of:
        rows = [r for r in rows if (r["a_year"] or 0) <= as_of and (r["year"] or 0) <= as_of]
    by_case = {}
    for r in rows:
        e = by_case.setdefault(r["id"], {"case": {k: r[k] for k in ("id", "name", "cite", "court", "year")},
                                         "cited_by": r["cited_by"], "score": 0.0, "described_as": []})
        e["score"] += r["score"] * (1.5 if court and r["a_court"] == court else 1.0)
        e["described_as"].append({"by": {"id": r["a_id"], "name": r["a_name"], "cite": r["a_cite"],
                                         "court": r["a_court"], "year": r["a_year"]},
                                  "parenthetical": r["parenthetical"], "score": round(r["score"], 2)})
    ranked = sorted(by_case.values(), key=lambda e: -e["score"])
    # Keep what is close to the best match: a case found through one common word ("alone") is noise.
    if ranked:
        floor = RELEVANCE * ranked[0]["score"]
        ranked = [e for e in ranked if e["score"] >= floor]
    ranked = ranked[:limit]
    for e in ranked:
        st = status_of(store, e["case"], as_of)
        e["status"], e["status_reason"] = st["status"], st["reason"]
        e["described_as"].sort(key=lambda d: (d["by"]["court"] != court, -d["score"]))
        e["described_as"] = e["described_as"][:3]
        e["score"] = round(e["score"], 1)
    # Good law first: an agent should not be handed an overruled case as its best authority.
    ranked.sort(key=lambda e: (e["status"] in ("overruled", "overruled in part"), -e["score"]))
    opinions = []
    if court:
        seen = set()
        best = max((r["score"] for r in rows), default=0)
        for r in sorted(rows, key=lambda r: -r["score"]):
            if r["score"] < RELEVANCE * best:
                break
            if r["a_court"] == court and r["a_id"] not in seen:
                seen.add(r["a_id"])
                opinions.append({"case": {"id": r["a_id"], "name": r["a_name"], "cite": r["a_cite"],
                                          "court": r["a_court"], "year": r["a_year"]},
                                 "said": r["parenthetical"], "citing": f"{r['name']}, {r['cite']}"})
        opinions = opinions[:limit]
    return {"proposition": proposition, "circuit": court, "as_of": as_of, "authorities": ranked,
            "circuit_opinions": opinions,
            "note": "Each authority is described in the words of the courts that cited it. Read the case before "
                    "relying on it: a parenthetical is a court's summary, not the holding itself.",
            "query": {"sql": " ".join(_FIND.split()), "params": params}}


_GENERIC = {"inc", "corp", "corporation", "company", "insurance", "ins", "mutual", "services", "service", "serv",
            "national", "nat'l", "natl", "united", "states", "america", "american", "metro", "metropolitan", "prop",
            "property", "cas", "casualty", "fire", "assn", "association", "bank", "group", "holdings", "the", "and",
            "llc", "ltd", "dept", "department", "county", "city", "state", "board", "commission", "fed", "federal",
            "people", "commissioner", "secretary", "director", "warden", "attorney", "general"}

_BY_NAME = """
WITH found AS (SELECT names.rowid AS n, coalesce(t.times, 0) AS cited_by FROM names LEFT JOIN cited t ON t.n = names.rowid
               WHERE names MATCH :q ORDER BY cited_by DESC, names.rowid LIMIT 5000)
SELECT c.id, c.name, c.cite, c.court, c.year, c.status, f.cited_by
FROM found f JOIN every_case c ON c.n = f.n ORDER BY f.cited_by DESC, f.n
"""


def _distinct(party):
    words = [w.strip(".,'").lower() for w in re.findall(r"[A-Za-z][A-Za-z'.]+", party)]
    return sorted({w for w in words if len(w) >= 4 and w.isalpha() and w not in _GENERIC}, key=lambda w: (-len(w), w))[:2]


_SUFFIX = {"inc", "co", "corp", "corporation", "company", "llc", "ltd", "the", "and", "of", "for", "et", "al", "v", "vs"}


def _tokens(name):
    """(word, written as an abbreviation) pairs: "Ins." and "Nat'l" are abbreviations, "Brown" is not."""
    name = re.sub(r"\b(?:[A-Za-z]\.\s?){2,}", lambda m: re.sub(r"[.\s]", "", m.group()) + " ", name or "")
    out = []
    for raw in re.findall(r"[A-Za-z][A-Za-z'’.]*", name):
        w = raw.strip(".,'()").lower()
        if w and w not in _SUFFIX:
            out.append((w, raw.endswith(".") or "'" in raw or "’" in raw or w.replace("'", "") in ABBREVIATIONS))
    return out


def _words(name):
    return [w for w, _ in _tokens(name)]


def _abbreviates(short, word):
    """"natl" abbreviates "national", "telecomms" "telecommunications": same first letter, and the
    short form's letters appear in order."""
    short, word = short.replace("'", "").replace(".", ""), word.replace("'", "").replace(".", "")
    if not short or not word or short[0] != word[0]:
        return False
    it = iter(word)
    return all(ch in it for ch in short)


def _covers(candidate, words):
    """Every word of the cited name appears in the candidate's name, in full or abbreviated. Only a word
    written as an abbreviation may stand for a longer one: "Ins." for "Insurance", never "Brown" for
    "Browning"."""
    have = _tokens(candidate)
    mine = {w: a for w, a in words} if words and isinstance(words[0], tuple) else {w: True for w in words}

    def same(w, aw, h, ah):
        return w == h or (aw and len(w) < len(h) and _abbreviates(w, h)) or (ah and len(h) < len(w) and _abbreviates(h, w))
    return all(any(same(w, aw, h, ah) for h, ah in have) for w, aw in mine.items() if len(w) >= 3)


def _same_parties(parties, candidate):
    """Each side of the cited "v." matches the same side of the candidate's name."""
    theirs = [p for p in re.split(r"\s+v\.?\s+", candidate or "") if p.strip()]
    if len(parties) != len(theirs):
        return len(parties) == 1 and _covers(candidate, _tokens(parties[0]))
    return all(_covers(t, _tokens(p)) for p, t in zip(parties, theirs))


def same_parties(name, candidate):
    parties = [p for p in re.split(r"\s+v\.?\s+", name or "") if p.strip()][:2]
    return _same_parties(parties, candidate)


def did_you_mean(store, name, exclude=None, limit=3):
    """Real cases whose names carry the distinctive words of each party in `name`. A name made only of
    generic words ("Metro. Prop. & Cas. Ins. Co.") is not looked up: it would match the wrong case."""
    parties = [p for p in re.split(r"\s+v\.?\s+", name or "") if p.strip()][:2]
    per_party = [_distinct(p) for p in parties]
    if not per_party or not all(per_party):
        return []
    words = [w for ws in per_party for w in ws]
    # prefixes, so an abbreviation in the brief ("Telecomms.") still finds the full name
    q = " AND ".join(f'"{w[:4]}"*' for w in words)
    rows = store.query(_BY_NAME, {"q": q})
    same = [h for h in rows if h["cite"] != exclude and _same_parties(parties, h["name"])]
    if len(same) > 5:  # "Smith v. Jones": many real cases fit, so any one of them would be a guess
        return []
    same.sort(key=lambda h: -(h["cited_by"] or 0))
    return same[:limit]


_RELATED = """
WITH chosen AS (SELECT n FROM walked WHERE id IN (SELECT value FROM json_each(:ids))),
     shared AS (SELECT r.cited AS n, count(*) AS together
                FROM (SELECT DISTINCT citing FROM cites WHERE cited IN chosen) b JOIN cites r ON r.citing = b.citing
                WHERE r.cited NOT IN chosen GROUP BY r.cited HAVING count(*) >= 2 ORDER BY together DESC, r.cited LIMIT 200)
SELECT c.id, c.name, c.cite, c.court, c.year, c.status, coalesce(t.times, 0) AS cited_by, s.together
FROM shared s JOIN every_case c ON c.n = s.n LEFT JOIN cited t ON t.n = s.n ORDER BY s.together DESC, s.n
"""


def related(store, case_ids, limit=5):
    """Cases courts cite together with `case_ids`: co-citation normalised by Salton's cosine, so a case
    cited everywhere (Celotex, Anderson v. Liberty Lobby) does not crowd out the specific ones."""
    ids = [i for i in case_ids if i][:20]
    if not ids:
        return []
    base = store.query("SELECT sum(times) AS n FROM cited WHERE n IN (SELECT n FROM walked WHERE id IN (SELECT value FROM json_each(:ids)))",
                       {"ids": json.dumps(ids)})[0]["n"] or 1
    rows = store.query(_RELATED, {"ids": json.dumps(ids)})
    for r in rows:
        r["cosine"] = round(r["together"] / math.sqrt(base * max(r["cited_by"] or 1, 1)), 4)
    rows = [r for r in rows if r["status"] is None]  # never suggest an overruled case
    rows = [r for r in listed(rows) if r["status"] != "overruled"]
    return sorted(rows, key=lambda r: -r["cosine"])[:limit]


def what_if(store, case_id, text=None, year=2026):
    """Overrule `case_id` hypothetically and report what changes: how many decisions rely on it, by
    court, and, given a brief, which of its citations change status. Runs on a copy of the store
    in memory; the store itself is open read-only."""
    target = store.query("SELECT c.n, c.id, c.name, c.cite, c.year, c.status FROM every_case c "
                         "WHERE c.n = coalesce((SELECT n FROM walked WHERE id = :id), (SELECT n FROM cases WHERE volume = :key AND id = :id))",
                         {"id": case_id, "key": ":".join(case_id.split(":")[:2])})
    if not target:
        return None
    target = target[0]
    n = target.pop("n")
    writes = [("INSERT INTO printed (n, id, name, cite, year) VALUES (0, 'HYPOTHETICAL', 'Hypothetical overruling', '(hypothetical)', :year)", {"year": year}),
              ("INSERT INTO overrules (new, old, partial, topic) VALUES (0, :n, 0, 'hypothetical')", {"n": n}),
              ("INSERT OR IGNORE INTO walked VALUES (:id, :n)", {"id": case_id, "n": n}),
              ("UPDATE printed SET status = coalesce(status, 'overruled') WHERE n = :n", {"n": n})]
    before = check(store, text) if text else None

    def measure():
        citing = store.query("SELECT c.id, c.name, c.cite, c.court, c.year, r.weight, r.parenthetical "
                             "FROM cites r JOIN every_case c ON c.n = r.citing WHERE r.cited = :n ORDER BY r.n", {"n": n})
        after = check(store, text) if text else None
        return citing, after

    citing, after = store.hypothetical(writes, measure)
    relying = [c for c in citing if relies_on(c["id"], c["weight"], c["parenthetical"])]
    by_court = {}
    for c in relying:
        by_court[c["court"]] = by_court.get(c["court"], 0) + 1
    changed = []
    if text:
        for b, a in zip(before["citations"], after["citations"]):
            if b["status"] != a["status"]:
                changed.append({"text": a["text"], "before": b["status"], "after": a["status"], "reason": a["reason"]})
    still = store.query("SELECT count(*) AS n FROM printed WHERE n = :n", {"n": 0})[0]["n"]
    return {"case": target, "citing": len(citing), "relying": len(relying),
            "relying_by_court": dict(sorted(by_court.items(), key=lambda kv: -kv[1])),
            "examples": sorted(relying, key=lambda c: -(c["weight"] or 0))[:5],
            "brief": {"changed": changed, "citations": len(after["citations"])} if text else None,
            "rolled_back": still == 0,
            "how": "Ran on a copy of the store in memory: the overruling was written to the copy, every query and the "
                   "brief check ran against it, and the copy was thrown away."}


def suggest_for(store, result):
    """Attach repairs to a checked brief: for each fabricated citation, the real cases with that name."""
    for c in result["citations"]:
        if c["verdict"] == "FABRICATED" and c.get("name"):
            c["suggestions"] = did_you_mean(store, c["name"], exclude=None)
    return result


def citations_in(text):
    return [c["text"] for c in extract(text)]
