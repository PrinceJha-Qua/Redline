"""Give every citation in a brief one of three verdicts, with the evidence behind it.

VERIFIED      the case exists; its status (good law, caution, overruled) comes from status.py
FABRICATED    the citation points into a reporter volume Redline holds in full, and cannot be right:
              the page belongs to another case, lies past the volume's last page, or starts a case
              with a different name
UNVERIFIABLE  outside Redline's coverage; never called fake

Every verdict comes from a database query. No language model writes or changes one.
"""
import gzip
import hashlib
import json
import math
import os
import re
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path

from .citations import COVERED, PARALLEL, both_parties, comparable, extract, is_caption, names_agree as _agree, name_tokens, nearly, NEWER_SERIES, OTHER_CITE, party_missing, shares_agency, without_history, _DATABASE, _fold, _initials, _letters, _same_word, _party_fits, _spelled_out, _strip_court_tail
from .directory import LAWSUITS, LOOKUP, directory, page_key
from .reporters import year_outside_series
from .status import STANDS_ON, status_of
from .store import is_recording

_CASE_COLUMNS = "id, name, title, cite, court, year, first_page, last_page, stub, cluster, attested, sure_last"


def _names(case):
    """Short name plus full caption, so co-defendants and relators match."""
    return f"{case['name']}\t{case.get('title') or ''}"


_AT_PAGE = f"""
SELECT {_CASE_COLUMNS} FROM cases
WHERE volume = :key AND first_page <= :page AND last_page >= :page ORDER BY first_page DESC, id
"""
# A case known only by name, such as a decision newer than the data, is in no volume held here: `walked` finds it by its id.
_BY_ID = f"""
SELECT {_CASE_COLUMNS} FROM cases WHERE volume = :key AND id = :id
UNION ALL SELECT {_CASE_COLUMNS} FROM every_case WHERE n = (SELECT n FROM walked WHERE id = :id) AND stub
"""
_VOLUME = "SELECT last_page, cases, order_pages, cited_starts, complete, proves, audit_ok, open_ended FROM volumes WHERE key = :key"
_PARALLEL = f"SELECT {_CASE_COLUMNS} FROM parallels p JOIN every_case c ON c.n = p.printed WHERE p.text = :text ORDER BY p.n"
_NAMED_IN_VOLUME_PAGES = """
SELECT name, title, cite, first_page, last_page FROM cases
WHERE volume = :key AND instr(lower(name), :word) ORDER BY first_page, name LIMIT 10
"""
_NAMED_IN_VOLUME = "SELECT name, cite FROM cases WHERE volume = :key AND instr(lower(name), :word) ORDER BY first_page, name LIMIT 3"
_SPANS = "SELECT first_page AS a, last_page AS b FROM cases WHERE volume = :key"


COMPANIONS = Path(__file__).resolve().parents[1] / "data" / "companions.json"


@lru_cache(maxsize=1)
def companions():
    """Supreme Court cases decided in one opinion under another case's name (ingest/companions.py)."""
    return json.loads(COMPANIONS.read_text(encoding="utf-8")) if COMPANIONS.exists() else {}


CITED_NAMES = COMPANIONS.with_name("cited_names.txt.gz")


@lru_cache(maxsize=1)
def cited_names():
    """{case id: [names]}: what courts also call a case, when one party differs from its caption (ingest/cited_names.py)."""
    out = {}
    if CITED_NAMES.exists():
        for line in gzip.decompress(CITED_NAMES.read_bytes()).decode().splitlines():
            case_id, name = line.split("\t")
            out.setdefault(case_id, []).append(name)
    return out


@lru_cache(maxsize=4)
def listed_volumes(store):
    """Volumes whose last pages are only a lower bound: the ones ingest/extend_store.py adds from CourtListener."""
    return frozenset(r["key"] for r in store.query("SELECT key FROM volumes WHERE open_ended"))


def by_id(store, case_id):
    return store.query(_BY_ID, {"key": ":".join(case_id.split(":")[:2]), "id": case_id})


# The case printed just before a page and the next one to start after it.
_BEFORE, _AFTER = (f"""
SELECT {_CASE_COLUMNS} FROM cases
WHERE volume = :key AND first_page {op} :page ORDER BY first_page {order}, id LIMIT 1
""" for op, order in (("<", "DESC"), (">", "ASC")))


def page_map(store, key, page):
    """What volume `key` prints around `page`: the case or cases on it, and the ones before and after."""
    on = store.query(_AT_PAGE, {"key": key, "page": page})
    start = min([c["first_page"] for c in on], default=page)
    before, after = store.query(_BEFORE, {"key": key, "page": start}), store.query(_AFTER, {"key": key, "page": page})
    return {"key": key, "page": page, "before": _case(before[0]) if before else None, "on": [_case(c) for c in on],
            "after": _case(after[0]) if after else None}


def _named_in_volume_pages(store, key, word):
    return store.query(_NAMED_IN_VOLUME_PAGES, {"key": key, "word": word})


def _named_in_volume(store, key, word):
    return store.query(_NAMED_IN_VOLUME, {"key": key, "word": word})


COMMON_SHARE = 0.001  # a word in 0.1% or more of all case names is too common to identify a case


def common_words_of(names):
    counts = {}
    for n in names:
        for w in set(name_tokens(n)):
            counts[w] = counts.get(w, 0) + 1
    floor = COMMON_SHARE * len(names)
    return frozenset(w for w, n in counts.items() if n >= floor)


@lru_cache(maxsize=4)
def common_words(store):
    return frozenset(store.meta["common_words"])  # counted over every case name when the store was built


@lru_cache(maxsize=4)
def coverage(store):
    rows = store.query("SELECT abbr, name, first_vol, last_vol, first_year, last_year, complete, proves, volumes FROM reporters ORDER BY abbr DESC")
    return {r["abbr"]: r for r in rows}


@lru_cache(maxsize=4)
def reporter_prefixes(store):
    rows = store.query("SELECT abbr, prefix FROM reporters")
    return {r["abbr"]: r["prefix"] for r in rows if r["prefix"]}


def _coverage_text(store):
    reps = list(coverage(store).values())
    if len(reps) > 6:  # a whole-country store: name its size, not 387 reporters
        first, last = min(r["first_year"] for r in reps), max(r["last_year"] for r in reps)
        return f"{len(reps)} federal and state reporters, {first}–{last} (listed at /api/coverage)"
    return ", ".join(f"{r['abbr']} vols. {r['first_vol']}–{r['last_vol']} ({r['first_year']}–{r['last_year']})"
                     for r in reps)


def _short(case):
    when = " ".join(str(x) for x in ("" if case["court"] == "U.S." else case["court"], case["year"]) if x)
    return f"{case['name']}, {case['cite']}" + (f" ({when})" if when else "")


def _pages(case):
    """The pages a case is known to cover. For cases added from CourtListener the last page is a lower bound."""
    if case.get("sure_last") is None:
        return f"which runs from page {case['first_page']} to {case['last_page']}"
    return f"which starts at page {case['first_page']} and runs at least to page {case['sure_last']}"


def _known_from(case):
    """How Redline knows a case that CourtListener does not hold."""
    n = case.get("attested")
    return (f"Redline knows this case from {n} later opinion{'s' * (n > 1)} that cite{'s' * (n == 1)} it by this name and "
            f"{'number' if str(case['id']).startswith('cited:') else 'page'}; it does not hold the opinion itself.") if n else ""


def _evidence_case(case, role):
    return {"id": case["id"], "label": case["name"], "cite": case["cite"], "year": case.get("year"), "role": role}


def _verified(store, cite, case, warnings, note="", as_of=None):
    st = status_of(store, case, as_of)
    if as_of and case.get("year") and case["year"] > as_of:
        warnings = warnings + [f"Decided in {case['year']}, after {as_of}: a brief dated {as_of} could not cite it."]
    nodes = [_evidence_case(case, "cited")]
    edges = []
    for o in st["overruled_by"]:
        by = o["id"] or o["cite"]   # an overruling opinion outside the store has only its citation
        nodes.append(_evidence_case({**o, "id": by}, "overruling"))
        edges.append({"source": by, "target": case["id"], "type": "OVERRULES"})
    for ch in st["stands_on"]:
        nodes.append(_evidence_case(ch["case"], "overruled"))
        nodes.append(_evidence_case({**ch["overruled_by"], "court": "U.S."}, "overruling"))
        edges.append({"source": case["id"], "target": ch["case"]["id"], "type": "CITES",
                      "label": ch["parenthetical"] or f"cited {ch['weight']}×"})
        edges.append({"source": ch["overruled_by"]["id"], "target": ch["case"]["id"], "type": "OVERRULES"})
    uniq = list({n["id"]: n for n in nodes}.values())
    note = " ".join(x for x in (note, _known_from(case)) if x)
    reason = _short(case) + ". " + (note + " " if note else "") + st["reason"]
    if case.get("stub"):
        reason = (f"{case['name']}, {case['cite']} ({case['year']}). Decided after Redline's Supreme Court data ends "
                  f"(2014): the case is known from the overruling record, its own citations are not checked. ") + st["reason"]
    return {**cite, "verdict": "VERIFIED", "status": st["status"], "reason": reason.strip(),
            "warnings": warnings, "case": _case(case),
            "overruled_by": st["overruled_by"], "stands_on": st["stands_on"],
            "stands_on_total": st.get("stands_on_total", len(st["stands_on"])),
            "mentions": st.get("mentions", []), "later": st.get("later", []),
            "evidence": {"nodes": uniq, "edges": edges, "query": _query(STANDS_ON, id=case["id"])}}


def _case(case):
    """The case as results report it. Where the store has them: `cluster` (its CourtListener id), `attested`
    (known only from this many opinions citing it) and `sure_last` (its last page is at least this)."""
    out = {k: case.get(k) for k in ("id", "name", "cite", "court", "year", "first_page", "last_page")}
    return out | {k: case[k] for k in ("cluster", "attested", "sure_last") if case.get(k) is not None}


def _fabricated(cite, problem, reason, nodes=(), edges=(), query=None, page_case=None):
    """`page_case` is the real case that holds the cited page: the proof."""
    return {**cite, "verdict": "FABRICATED", "problem": problem, "status": None, "reason": reason, "warnings": [],
            "case": None, "page_case": _case(page_case) if page_case else None,
            "overruled_by": [], "stands_on": [], "stands_on_total": 0,
            "evidence": {"nodes": list(nodes), "edges": list(edges), "query": query}}


def _query(sql, **params):
    """The SQL behind a verdict, so anyone can rerun it against the store."""
    return {"sql": " ".join(sql.split()), "params": params}


def _unverifiable(cite, reason, reason_code=None):
    out = {**cite, "verdict": "UNVERIFIABLE", "status": None, "reason": reason, "warnings": [], "case": None,
           "overruled_by": [], "stands_on": [], "stands_on_total": 0,
           "evidence": {"nodes": [], "edges": [], "query": None}}
    if reason_code:
        out["reason_code"] = reason_code
    return out


_CIRCUIT = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th|d)\s*Cir|\b(D\.\s?C|Fed)\.\s*Cir", re.I)


def _circuit(text):
    m = _CIRCUIT.search(text or "")
    if not m:
        return None
    return m.group(1) or m.group(2).replace(" ", "").upper().replace("FED", "Fed")


def _warnings(cite, case):
    out = []
    cited_court, real_court = _circuit(cite.get("court")), _circuit(case.get("court"))
    if cited_court and real_court and cited_court != real_court:
        out.append(f"Cited as {cite['court'].split(',')[0].strip().rstrip('.')}.; decided by the {case['court'].rstrip('.')}.".replace("..", "."))
    # where the last page is only a lower bound, the next case's first page is the limit, when one is known
    limit = case["last_page"] if case.get("sure_last") is None or case["last_page"] > case["sure_last"] else None
    if cite["pin"] and case["last_page"] and (cite["pin"] < case["first_page"] or (limit and cite["pin"] > limit)):
        out.append(f"Pin cite {cite['pin']} is outside the case, " + (
            f"which runs from page {case['first_page']} to {case['last_page']}." if case.get("sure_last") is None else
            f"which starts at page {case['first_page']}" + (f", and the next case starts at page {limit}." if limit else ".")))
    if cite["year"] and case.get("year") and abs(cite["year"] - case["year"]) > 1:
        out.append(f"Cited as {cite['year']}; decided {case['year']}.")
    gone = [party_missing(x, _names(case)) for x in _readings(cite) if " v. " in x] if cite.get("name") and not cite.get("short") else []
    if gone and all(gone):
        gone = gone[0]
        out.append(f"The brief names {gone}; the case is {case['name']}. Check that this is the case you mean.")
    return out


def _cited(cite):
    return f"{cite['name'] or cite.get('short_name', '')} {cite.get('parties', '')}"


def _readings(cite):
    """The ways the brief names the case: the name Redline read, and eyecite's guess at the parties.
    Each is compared on its own, so noise in one cannot hide agreement in the other."""
    short = cite.get("short_name", "")
    if re.search(r"^\d|\d\s+[A-Z][\w.' ]*\s\d|\bCourt\b|^(?:Wall|Pet|How|Cranch|Wheat|Dall)\b", short):  # "14 Wall. 511, 81 U.S. 511", "affirmed by the Supreme Court in 1915"
        short = ""
    name = re.sub(r"\s?\[[A-Z][\w.’' ]*\](?=\s[A-Z])", "", cite["name"] or "")  # "United States v. [Billy] Young"
    name = re.sub(r"^.*?\b\d{4} Order, (?=[A-Z])", "", name)  # "the Court's September 6, 2012 Order, Coleman v. Thompson"
    out = [y for x in (name or short, cite.get("also", ""), cite.get("parties", "")) if x and comparable(y := without_history(x))]
    # "...to pass FACE, United States v. Wilson": the word before the comma may belong to the sentence
    for x in list(out):
        left, v, right = x.partition(" v. ")
        if v and ", " in left and (comparable(own := left.rsplit(", ", 1)[1]) or own == "United States") and comparable(tail := own + v + right):
            out.append(tail)
    # a line number inside the name: "Castillo v. 24 Marshall", "20 City of Pomona v. SQM", "24Dunn v. U. S."
    out += [y for x in out if (y := re.sub(r"^\d{1,3}(?=[A-Z][a-z])|(?:(?<=^)|(?<=\s))\d{1,2}\s(?=[A-Zv])|(?<=[a-z])\s\d{1,2}(?=\sv\.)", "", x)) != x]
    out += [m[1] for x in out if (m := re.match(r"[A-Z]{3,}\. ([A-Z][a-z].* v\. .+)", x))]  # "...the scope of the COA. Williams v. United States"
    out += [m[1] for x in out if (m := re.match(r"[A-Z][a-z]{4,}([A-Z][a-z]{2,} v\. .+)", x))]  # "CharlesPaul v. United States"
    # "InReid v. State", "SeeBowe v. State": the space was lost
    return out + [m[1] for x in out if (m := re.match(r"(?:In|See|Cf)([A-Z][a-z]+ v\. .+)", x))]


MISPLACED = 20  # starts that courts cite inside another case: with more than this, the names or pages of the volume are mixed up
NEAR = 5
# 107 F.3d reached the Caselaw Access Project with its names on the wrong cases (it calls page 1000 "Candies v. Texaco"; the case is
# Burgio & Campofelice v. New York State Department of Labor). Real citations to it disagree with the map four times as often as elsewhere.
_SCRAMBLED = {"F3d:107"}


@lru_cache(maxsize=4096)
def _misplaced(store, key, stray):
    """How many of these pages, where courts say a case starts, fall inside another case."""
    spans = store.query(_SPANS, {"key": key})
    return sum(any(s["a"] < p < s["b"] for s in spans) for p in stray)


def _sound_here(store, key, volume, at_page, page):
    """Is the map right around this page, in a volume where courts cite starts that it does not have?

    Such a page casts doubt on the case around it, not on the volume. In 1.7 million real citations to these volumes, away from the
    stray pages, the name disagreed with the map no more often than in volumes with none, however many cases were missing. The
    exceptions are the few volumes where the courts' starts fall inside other cases again and again, such as 258 A.D.2d."""
    stray = tuple(volume["cited_starts"] or ())
    return (bool(stray) and bool(at_page) and key not in _SCRAMBLED and all(abs(p - page) > NEAR for p in stray)
            and not any(c["first_page"] <= p <= c["last_page"] for c in at_page for p in stray)
            and (_misplaced.__wrapped__ if is_recording() else _misplaced)(store, key, stray) <= MISPLACED)


def _try_proves_prefixes():
    """Benchmark-only override: prefixes in REDLINE_TRY_PROVES are treated as proving using Volume.audit_ok."""
    raw = os.environ.get("REDLINE_TRY_PROVES", "")
    return {p.strip() for p in raw.split(",") if p.strip()}


# Words that say nothing about which case is meant, spelled as name_tokens spells them.
_ANYONE = frozenset(name_tokens("state people commonwealth city county town village board department dept commission commissioner "
                                "secretary director warden attorney general district federal national bank insurance ins estate "
                                "matter group services holdings company american association university school"))


def _shares_a_party(readings, case):
    """One name in common, though not enough to call the names the same: "Alexander v. Tex. Dep't of Crim. Just." and
    "Alexander v. TDCJ". It proves nothing either way."""
    real = [w for w in name_tokens(_names(case)) if w not in _ANYONE]
    return any(_same_word(w, r) for x in readings for w in name_tokens(x) if w not in _ANYONE for r in real)


_PARALLEL_TAIL = re.compile(r",\s*\d+\s+[A-Z][^,]*\s.*$")
# "579 U.S.   3": in a brief copied from numbered pleading paper, a line number can stand where the page was
_LINE_NUMBER = re.compile(r"\s{2,}\d{1,2}$")


# A name that ran into something else: an earlier citation or its history ("Crump v. Commissioner, 290 A.3d 441, cert.
# denied, 295 A.3d 420"), a page header, or a table of authorities. The page then may not be the named case's.
_GARBLED = re.compile(r"\b(?:denied|allowed|granted|refused|dismissed|aff.d|rev.d|affirmed|reversed|ante|supra)\b|\bPage \d|\bNo\. \d"
                      r"|[Dd]iscussed|[Cc]ited|¶|^\W*\d{4} [A-Z]|\d{4} OK\b|[.!?][”\"’']?\s+(?:See|Id)\b|[a-z]{2}\. [A-Z0-9][^.]*\b\d+\s+[A-Z]")


_HISTORY = re.compile(r"\b(?:denied|granted|dismissed|aff.d|rev.d|affirmed|reversed|vacated|remanded|sub nom)\b|\b(?:cert|reh.?g|review|lv)\.? den\b")


# The top or foot of a page, read into the name: "Green v. Throckmorton, -4- Case No. 23-3620, Marriott v. Persing 681 F.3d 853"
_PAGE_FURNITURE = re.compile(r"\bCase No\.|\bCase:|\bNos?\. ?\d\d-|\bPage:? ?\d|\bFiled:|\bDocument:|\bId\. |\bStatement of\b|\bJUSTICE\b| J\. ")


def _clean_name(name):
    """The case name alone: no footnote number ("19Rhomer v. State"), word split across lines ("Per- ryman") or parallel
    citation. State cases are cited to two reporters: "State v. Keel, 302 Kan. 560, 357 P.3d 251"."""
    name = re.sub(r"^\d{1,3}(?=[A-Z][a-z])", "", name)
    return _PARALLEL_TAIL.sub("", re.sub(r"(?<=[a-z])- (?=[a-z])", "", name))


def _sides(name):
    """Each party as its words. "United States" has none that name_tokens keeps, so it stands for itself."""
    return [frozenset({"united states"} if re.fullmatch(r"\W*(?:united states(?: of america)?|u\.?\s?s\.?)\W*", x, re.I) else name_tokens(x))
            for x in re.split(r"\s+vs?\.?\s+", name)]


def _same_side(readings, case):
    """One party is the same: "United States v. Garrett" and "United States v. Rivera"."""
    real = [_sides(x) for x in (case["name"], case.get("title") or "") if x]
    return any(len(a) == len(b) == 2 and (a[0] and a[0] == b[0] or a[1] and a[1] == b[1])
               for a in map(_sides, readings) for b in real)


def _one_party(readings, case):
    """One party is the same, word for word, and says who it is: "Daniels v. Allen" for "Brown v. Allen", "Smith v. Cari,
    LLC" for "Smith v. Carl, LLC". "United States" and "State" are parties to every other case."""
    real = [set(name_tokens(side)) for x in (case["name"], case.get("title") or "") for side in re.split(r"\s+v\.?\s+", x)]
    for x in readings:
        for side in re.split(r"\s+v\.?\s+", x):
            words = [w for w in name_tokens(side) if w not in _ANYONE]
            if words and any(all(any(_same_word(w, r) for r in side_) for w in words) for side_ in real):
                return True
    return False


def _other_party(readings, case, common):
    """The brief's name and the real one share a party or a word, but not both parties: "Bell Atlantic v. MCI Worldcom" for
    "Monotype Corp. v. International Typeface". One shared word must not make a made-up name "verified"."""
    if readings and is_caption(readings[0]):
        return False
    readings = [r for r in readings if not is_caption(r) and re.search(r"\S\s+v\.?\s+\S", r)] or readings
    # "Co. v. Gross", cut from "Newburger, Loeb & Co. v. Gross", names one party
    readings = [r for r in readings if all(_sides(r))] or readings
    return bool(readings) and not any(both_parties(r, (case["name"], case.get("title")), common) for r in readings)


def _same_time_and_place(cite, case):
    ours, theirs = _circuit(cite.get("court")), _circuit(case.get("court"))
    return ((not cite["year"] or not case.get("year") or abs(cite["year"] - case["year"]) <= 1)
            and (not ours or not theirs or ours == theirs))


def _states_its_court_and_year(cite, case):
    """The brief gives the circuit and the year of the case that starts there: a made-up citation seldom gets page,
    circuit and year right. "Mahdawi v. Trump, 155 F.4th 187 (2d Cir. 2025)" was decided with Ozturk v. Hyde."""
    ours = _circuit(cite.get("court"))
    return bool(ours and ours == _circuit(case.get("court")) and cite["year"] and cite["year"] == case.get("year"))


def _printed_there(store, cite, key, common):
    """The case named in the brief does start on the cited page: only the year is wrong. A name Redline could not
    read ("McLaurin v. Noble Drilling (U.S.), Inc.") contradicts nothing, so any case starting there counts."""
    if not cite["volume"] or not cite["page"]:
        return False
    readings = _readings(cite)
    return any(c["first_page"] == cite["page"] and (not readings or any(_agree(r, _names(c), common) for r in readings))
               for c in store.query(_AT_PAGE, {"key": key, "page": cite["page"]}))


def _maybe_line_number(cite):
    return bool(_LINE_NUMBER.search(cite.get("text") or ""))


def _beyond(case, page):
    return case.get("sure_last") is not None and page >= max(case["sure_last"], case["first_page"] + 1)


NAME_WORDS = Path(__file__).resolve().parents[1] / "data" / "name_words.json"
ENOUGH = 6.0  # bits: a made-up name fits the case on a given page this well about once in 64 tries
# What a caption calls people and papers. "In the Matter of the Application of Smith, Respondent" says "Smith".
_ROLES = frozenset(name_tokens("parte matter interest appellant appellants appellee appellees respondent respondents plaintiff plaintiffs defendant defendants "
                               "petitioner petitioners relator relators claimant applicant deceased individually others another etc et al jr sr his her application "
                               "claim petition proceeding account estate last testament codicils probate proving judicial settlement intermediate accounting acquiring partners servs services fin financial holdings construction constr auth sys health"))


@lru_cache(maxsize=1)
def _name_words():
    return json.loads(NAME_WORDS.read_text(encoding="utf-8"))["share"] if NAME_WORDS.exists() else {}


def name_evidence(cited, name, title="", same=99.0):
    """How many bits the words a brief's name shares with the case's say for it: log2(1 / share of all cases with the word).
    "State" says 2, "Smith" 6, a word in no list 9. None when the two cannot be compared."""
    if not comparable(cited) or not comparable(name) or not _name_words():
        return None
    if same and _letters(cited) == _letters(name):
        return same
    ours, real = set(name_tokens(_spelled_out(cited))) - _ROLES, set(name_tokens(_spelled_out(name))) - _ROLES
    full = set(name_tokens(title or "")) - _ROLES
    if not ours:
        return None
    bits, joined, silent = 0.0, _letters(name), set()
    pairs = {a + b for x in (cited, name) for w in [name_tokens(_spelled_out(x))] for a, b in zip(w, w[1:])}
    for word in ours:
        best = 0.0
        for there, cost in ((real, 0.0), (full - real, math.log2(max(1.0, len(full) / 8)))):  # among sixty words, a chance fit is likelier
            for other in there:
                if word == other or len(word) >= 4 and len(other) >= 4 and _same_word(word, other):
                    best = max(best, math.log2(1 / _name_words().get(other, 1 / 512)) - cost - (0 if word == other else 3 if len(word) >= 7 else 3.5))
        if not best and (len(word) >= 5 and word in joined or 3 <= len(word) <= 6 and word in _initials(_fold(name))):
            # "Mc Donald", "NRDC"; but the "Stein" of "In re Stein" is no part of "Steinbrenner"
            best = 6.0 if word in pairs or any(word in p and p in real for p in pairs) or word in _initials(_fold(name)) else 3.0
        bits += best
        if not best:
            silent.add(word)
    sides = [set(name_tokens(_spelled_out(x))) - _ROLES for x in re.split(r"\s+v\.?\s+", cited)]
    if bits and len(sides) == 2 and not re.search(r"\sv\.?\s", name) and any(side and side <= silent for side in sides):
        bits -= 4  # one of the two parties is nowhere in the case
    return bits


def _another_caption(cite, cases):
    """Is this "In re" or "ex rel." name nowhere in the cases at the page, nor in their full titles? The data often names such a case
    by its parties, but then its title still says whom it is about."""
    name = cite["name"]
    words = set(name_tokens(name or "")) - _ROLES - _ANYONE
    if cite.get("short") or not name or not is_caption(name) or not any(len(w) >= 4 for w in words):
        return False
    # "In re Memorandum of Decision" is "In re Judicial Conduct & Disability": a matter with no parties can go by two names
    if any(c["first_page"] == cite["page"] and is_caption(c["name"]) and not re.search(r"\sv\.?\s", c["name"]) for c in cases):
        return False
    return all(name_evidence(x, c["name"], c.get("title")) == 0 for x in {name, *_readings(cite)} if comparable(x) for c in cases)


def _guessed(parties):
    """eyecite's guess at the name, when it reads like one: "the Interest of Beste". Not "affirmed by the Third District"."""
    ok = re.match(r"(?:the )?(?:Interest|Matter|Estate|Custody|Marriage|Guardianship|Adoption|Welfare|Succession) of [A-Z]|[A-Z][^;:§\[\]\d]* v\. [A-Z][^;:§\[\]\d]*$", parties)
    return parties if ok else ""


IN_TITLE = 16.0  # bits, when only the full title of a case fits: it can name dozens of people, and one of them is a "Scott"


def _printed_in(cited, title):
    """Does the full title hold the brief's name, word after word? "In re Ludlow Hosp. Soc., Inc." in "In re LUDLOW HOSPITAL SOCIETY, INC.,
    Debtor. David J. NOONAN, Trustee, v. SECRETARY OF HEALTH"."""
    ours, theirs = name_tokens(_spelled_out(_strip(cited))), name_tokens(_spelled_out(title or ""))
    if is_caption(cited) and is_caption((title or "")[:30]) and " v. " not in cited:  # "In re ESTATE OF Mary CALLAHAN, Deceased (Oughton v. Parkhurst)"
        first = set(name_tokens(re.split(r"\sv\.?\s|[a-z]{3}\.\s", title)[0]))
        if (whom := set(ours) - _ROLES) and whom <= first:
            return True
    return bool(ours) and any(all(a == b or _same_word(a, b) for a, b in zip(ours, theirs[i:])) for i in range(len(theirs) - len(ours) + 1))


# "In re Finjan Holdings, Inc. Secs. Litig." is Grier v. Finjan Holdings: these say what the suit is about, not whose it is.
_KIND_OF_SUIT = frozenset(name_tokens("litig litigation secs securities derivative shareholder shareholders antitrust products product liability liab practices sales "
                                      "marketing cases actions class erisa patent"))


def _telling_word_missing(readings, name, title):
    """In no reading of the brief's name does the rarest word of either party stand in the case's name or full title:
    "In re Brian F." for Bellamy v. Fischer. False when there is no word to go by."""
    there = set(name_tokens(_spelled_out(name))) | set(name_tokens(_spelled_out(title or "")))
    run, first, seen = _letters(name), _initials(_fold(name)), False
    for x in readings:
        for party in re.split(r"\s+v\.?\s+", x):
            words = name_tokens(_spelled_out(party))
            if any(a + b in there for a, b in zip(words, words[1:])):
                return False
            own = [w for w in set(words) - _ROLES if len(w) >= 4 and w != "pship" and re.search("[aeiouy]", w)]
            if not own or len(own) < len(set(words) - _ROLES) and any(len(w) <= 7 and w in first for w in words):
                if set(words) - _ROLES:
                    return False  # only short forms: nothing to go by
                continue
            own = [w for w in own if w not in _KIND_OF_SUIT]
            if not own:
                continue
            seen, rarest = True, max(own, key=lambda w: (1 / _name_words().get(w, 1 / 512), w))
            if rarest in there or len(rarest) >= 5 and rarest in run or len(rarest) <= 7 and rarest in first \
                    or any(o != "state" and _same_word(rarest, o) and (rarest[:4] == o[:4] or len(rarest) <= 5 and rarest[-1] == o[-1]  # "Int'l"
                                                                         or SequenceMatcher(None, rarest, o).ratio() >= 0.7) for o in there):
                return False
    return seen


def _bare(name):
    return re.sub(r"\b(?:Matter|Interest|Estate) of\b", "", _strip(name))


def _fits_initials(cited, names):
    """"In re A.S." can be "In re Andrew S.", "In re A. S. (Anonymous)" or "Department of Human Services v. A. S.", but not "Gutman v. Besharov"."""
    wanted = _letters(re.sub(r"\b(?:[Cc]hild(?:ren)?|[Mm]inors?|[Aa]nonymous|an?|and|the)\b", "", _bare(cited)))
    if not wanted:
        return True
    for name in filter(None, names):
        for party in re.split(r"[,;()]|\s(?:v\.?|and|&)\s|\s(?:in re|matter of|interest of|estate of)\s", _bare(name), flags=re.I):
            words = [w for w in (_letters(x) for x in re.split(r"[^\w'’]+|_", party)) if w]
            end = words[-len(wanted):]
            if words[-1:] == [wanted] or "".join(w[0] for w in end) == wanted and (len(end[-1]) == 1 or len(wanted) > 1 and is_caption(name)):
                return True
    return False


def _thin(cite, result):
    """A match that rests on "In re", "Ex parte" or one everyday word is no match."""
    case = result["case"]
    cited = cite["name"] or _guessed(cite.get("parties", ""))
    if cite.get("short") or not cited or not case or "decided in the same opinion" in result["reason"]:
        return False
    whole, words = _letters(_strip(cited)), [_letters(w) for w in re.split(r"[\s\-–/]+", _strip(case["name"]))]
    if whole and whole in _letters(_strip(case["name"])) and any("".join(words[i:j]) == whole for i in range(len(words)) for j in range(i + 1, len(words) + 1)):
        return False  # word for word, and so not the "Stein" of "Steinbrenner"
    if " v. " in cited and not comparable(cited) and comparable(case["name"]) and _letters(cited) != _letters(case["name"]):
        return True  # "J. v. K." is no word of Moses H. Cone Hospital v. Mercury Construction
    if cited.startswith("v. ") or " v. " in cited and not is_caption(cited) and re.search(r"\sv\.?\s", case["name"]) and both_parties(cited, (case["name"],)):
        return False
    if re.match(r"In re [A-Z][\w'’]+ [A-Z]\b\.?$", cited) and re.search(r"\b(?:Services|Servs|Agency|Welfare|Children)\b.* v\. .+ [A-Z]\.$", case["name"]):
        return False  # "In re Anthony T.": a child, in a case the data names by the county's agency and a parent's initial
    if _telling_word_missing({x for x in (cited, *_readings(cite)) if x}, case["name"], result.get("title")):
        return True
    known = [name_evidence(x, case["name"], result.get("title")) for x in {cited, *_readings(cite)}]
    known = [b for b in known if b is not None]
    if not known and case["name"] and " v. " in cited and comparable(cited) and not comparable(case["name"]):
        return True  # "Galloway v. Sorensen Ins. Co." for "In re A. S.": nothing in the name can be compared
    if is_caption(cited) and _letters(_bare(cited)) and not comparable(_bare(cited)) and comparable(case["name"]):
        return not _fits_initials(cited, (case["name"], result.get("title")))
    if known and ENOUGH <= max(known) < IN_TITLE and not any(_printed_in(x, result.get("title")) for x in {cited, *_readings(cite)}):
        # "In re Exide Technologies" shares one word with the full title of Medtronic Navigation, Inc. v. Brainlab
        return max((b for x in {cited, *_readings(cite)} if (b := name_evidence(x, case["name"])) is not None), default=ENOUGH) < ENOUGH
    return bool(known) and max(known) < ENOUGH


CONTESTED = Path(__file__).resolve().parents[1] / "data" / "contested.txt.gz"


@lru_cache(maxsize=1)
def _contested():
    """{"F3d:447 324": ["jordan alternative res"]}: other cases that courts have cited at a page (ingest/contested.py)."""
    out = {}
    if CONTESTED.exists():
        with gzip.open(CONTESTED, "rt", encoding="utf-8") as f:
            for line in f:
                key, page, words = line.rstrip("\n").split(" ", 2)
                out.setdefault(f"{key} {page}", []).append(words)
    return out


# "Co. v. Board of Ed.", cut from "Norton Realty &c. Co. v. Board of Ed.", or a sentence about another case
_HALF_A_NAME = re.compile(r"^(?:Co|Inc|Corp|Ltd|LLC|L\.L\.C|Am|Assn|Ass[’']n|Ctr)\b[.,]* |\bSupreme Court (?:relied|held|said|found)\b|\bsupra\b|\bId\.?$|\d, (?:is|was|are|the)\b|[“”]|\b(?:In this case|held that)\b"
                          # another citation, a page number or a footnote number inside the name: "Wever v. Lincoln Cty., 388 F.3d 601, 606 Crandell"
                          r"|, ?\d+ [A-Z][\w.]*\.|, \d+(?: \w+)?$|\bNo\. ?\d|^\d{4} \d|^[^v]*[.,] \d{1,2} [A-Z][a-z]+ (?:.* )?v\. |, \d+ [A-Z][\w. ]{0,9} \d+, (?:aff|rev|lv|mod)|^(?:had|has|have|is|was|were) [a-z]+ [a-z]+ "
                          # the end of a sentence about another case, or a role without its name: "Texas Dep't v. Burdine. See 411 U.S. 792"
                          r"|\. See$|\sv\. .*\s(?:had|has|have|was|were|is|are|cited|held|stated|said|observed) [a-z]+\b|\sv\. .*[.,] (?:The Court of|(?:Chief )?Justice [A-Z])"
                          r"|^v\. .*\b(?:which|that|who)\b|^St\. v\. |^(?:Petitioners?|Error,?|Respondents?|Appell(?:ants?|ees?)|Plaintiffs?|Defendants?) v\. |^Anonymous v\.? Anonymous$")


def name_lists_digest():
    """A fingerprint of the two lists of names, for the proof record: a verdict can depend on them."""
    return "".join(hashlib.sha256(p.read_bytes()).hexdigest() for p in (NAME_WORDS, CONTESTED) if p.exists())


# How letters break up in a scan: "King" and "Klug", "Scally" and "Scatty", "Gracie" and "Grade" leave the same strokes
_STROKES = str.maketrans({**dict.fromkeys("aceo", "o"), **dict.fromkeys("iltfjr1", "l"), **dict.fromkeys("nuh", "ll"), "m": "lll", "d": "ol", "b": "lo", "w": "vv"})


def _same_strokes(a, b):
    return max(len(a), len(b)) >= 4 and a.translate(_STROKES) == b.translate(_STROKES)


def _near(a, b):
    """The letters of one name, misread or mistyped: "Bern" and "Benn", "Rearm" and "Hearne", "Riff" and "Iliff"."""
    if min(len(a), len(b)) < 3 or abs(len(a) - len(b)) > 2:
        return False
    alike, strokes = SequenceMatcher(None, a, b).ratio(), SequenceMatcher(None, a.translate(_STROKES), b.translate(_STROKES)).ratio()
    return alike >= 0.6 and (a[0] == b[0] or a[-1] == b[-1]) or strokes >= 0.8 and alike >= 0.5


_COMMONWEALTHS = frozenset(map(_letters, ("Kentucky", "Massachusetts", "Pennsylvania", "Virginia")))


def _plain(name, i):
    return re.sub(r"[^a-z]", "", re.split(r"\s+v\.?\s+", _strip_court_tail(name))[i].lower())


def _garbled(cited, name):
    """One party is the same and the other reads like a scan or a slip of it: "United States v. Hides" for "United States v. Hicks",
    "Kurds v. State" for "Kunis v. State"."""
    ours, real = ([_letters(x) for x in re.split(r"\s+v\.?\s+", re.sub(r"\s+ex rel\..*", "", _strip_court_tail(n)))] for n in (cited, name))
    if len(ours) != 2 or len(real) != 2:
        return False
    nation = [bool(re.fullmatch(r"unitedstates(ofamenca|ofamerica)?|usa?", x)) for x in (*ours, *real)]
    if all(a == b or _same_strokes(a, b) or nation[i] and nation[2 + i] for i, (a, b) in enumerate(zip(ours, real))) \
            or any(a != b and len(a) >= 5 and _same_strokes(a, b) for a, b in zip(ours, real)):
        return True
    if all(a == b or nation[i] and nation[2 + i] or a.startswith("state") and b.startswith("state") or _near(a, b) for i, (a, b) in enumerate(zip(ours, real))):
        return True  # "Hass v. Hinkle" for "Haas v. Henkel"
    if any((ours[i] == real[i] or nation[i] and nation[2 + i]) and max(len(ours[1 - i]), len(real[1 - i])) <= 3 for i in (0, 1)):  # "D. R. v. State" for "D. P. v. State"
        return True
    if any((ours[i] == real[i] or nation[i] and nation[2 + i] or ours[i].startswith("state") and real[i].startswith("state") or ours[i] == "commonwealth" and real[i] in _COMMONWEALTHS)
           and (_near(a := ours[1 - i], b := real[1 - i]) or len(a) == 3 and len(b) <= 4 and a[:2] == b[:2]
                or len(a) >= 3 and sorted(_plain(cited, 1 - i)) == sorted(_plain(name, 1 - i))) for i in (0, 1)):
        return True  # "Burning v. Commonwealth" for "Bunning v. Kentucky", "State v. Rug" for "State v. Ruff", "United States v. De Ri" for "v. Di Re"
    whole = [re.split(r"\s+v\.?\s+", re.sub(r"\s+ex rel\..*", "", _strip_court_tail(n))) for n in (cited, name)]
    for i in (0, 1):
        a, b, (said, held) = ours[1 - i], real[1 - i], (w[i] for w in whole)
        if set(name_tokens(said)) - _ANYONE and _party_fits(said, held, _ANYONE) and _near(a, b):
            return True  # "Wright v. Central of Ga. Ry. Co." for "Weight v. Central of Georgia Railway Co."
        last = _letters(whole[1][1 - i].split()[-1])
        if nation[i] and nation[2 + i] and last != b and len(a) == len(last) >= 3 and sum(x != y for x, y in zip(a, last)) == 1:
            return True  # "United States v. Due" for "United States v. Wang Kun Lue"
    # "Boss v Boss" for "Ross v. Ross": the same slip on both sides
    if all(min(len(a), len(b)) >= 4 and abs(len(a) - len(b)) <= 1 and a[-2:] == b[-2:] and SequenceMatcher(None, a, b).ratio() >= 0.7
           for a, b in zip(ours, real)):
        return True
    for i in (0, 1):
        a, b = ours[1 - i], real[1 - i]
        same = ours[i] == real[i] or nation[i] and nation[2 + i] or i == 1 and ours[i].startswith("state") and real[i].startswith("state")
        if same and abs(len(a) - len(b)) <= 2 and min(len(a), len(b)) >= 3 and (a[0] == b[0] or a[-1] == b[-1]) and SequenceMatcher(None, a, b).ratio() >= 0.6:
            return True
        # "Pinker v. State" for "Fluker v. State": letters that break up into nearly the same strokes
        if same and min(len(a), len(b)) >= 6 and abs(len(a) - len(b)) <= 2 and (a[0] == b[0] or a[-1] == b[-1]) \
                and SequenceMatcher(None, a.translate(_STROKES), b.translate(_STROKES)).ratio() >= 0.85:
            return True
    return False


def _between(store, key, page, name):
    """Would a ruling of this name stand on this page, in the order of the alphabet? "People v. Gerace" does, where "People v. Gely" is
    on the page and "People v. Hepburn" on the next one. The first letters of the two neighbours must be close, or it says nothing."""
    def place(x):
        people = re.match(r"(?:The )?People v\.? ", x)
        return bool(people), _letters(re.sub(r"^(?:In re|(?:In the )?Matter of|(?:The )?People v\.?) (?:the )?", "", x))
    group, word = place(name)
    near = store.query("SELECT name, first_page FROM cases WHERE volume = :key AND first_page BETWEEN :a AND :b", {"key": key, "a": page - 1, "b": page + 2})
    rulings = [(c["first_page"], place(c["name"])[1]) for c in near if place(c["name"])[0] == group]
    before, after = [w for p, w in rulings if p <= page and w and w < word], [w for p, w in rulings if p >= page and w > word]
    return bool(word and before and after) and ord(min(after)[0]) - ord(max(before)[0]) <= 1


def _doubt(store, cite, result):
    """What speaks for a citation whose page Redline has under another name, as (reason, code), or None."""
    case, readings = result.get("page_case"), [r for r in _readings(cite) if comparable(r)]
    if cite["reporter"] == "A.D." and (cite.get("year") or 0) >= 1960:
        # "In re Sol Salins, Inc., 37 A.D. 1699 (1978)" is in Agriculture Decisions
        return (f"The first series of New York's Appellate Division Reports (A.D.) ended in 1955, and the brief gives {cite['year']}. \"A.D.\" can also "
                "mean Agriculture Decisions, which Redline does not hold, or be a slip for A.D.2d or A.D.3d. Check this citation by hand.",
                "other_reporter")
    if cite.get("cut") or str(cite.get("page_text") or "").startswith("0"):
        return (f"The page number of {cite['text']} is cut off or misread where the brief's text was made, so Redline cannot tell which page is meant. "
                "Check this citation by hand.", "page_unclear")
    if cite["reporter"] == "A.D." and (cite["volume"] or 0) <= 100 and (
            "A. D.," in cite["text"] or any(not b["reporter"].startswith(("N.Y", "A.D.", "Misc")) for b in cite.get("beside", ()))):
        return (f"\"{cite['text']}\" is written or placed as another state's courts do it, so \"A.D.\" here is probably American Decisions, which Redline does not hold, and not "
                "New York's Appellate Division Reports. Check this citation by hand.", "other_reporter")
    if result.get("problem") in ("wrong_name", "inside_other_case") and not cite["name"] \
            and (not re.fullmatch(r"[^\d]*[a-z]{3}[^\d]*", cite.get("short_name") or "") or re.search(r", J\.,?$", cite["short_name"]) or result["problem"] == "wrong_name"):  # "Atkins, 536 U.S. 14" has one
        return (f"Redline could not read a case name before {cite['text']}, so it cannot tell whether {_short(case) if case else 'the case there'} is "
                "the one meant. Check this citation by hand.", "name_unclear")
    if result.get("problem") not in ("wrong_name", "inside_other_case") or not case or not readings:
        return None
    where = _contested().get(f"{case['id'].rsplit(':', 1)[0]} {cite['page']}", ())
    # "United States v. Wilson" leaves one word to compare, so that word must be the whole of what the other courts wrote.
    if any((name_evidence(x, y) or 0) >= 10 and len(set(name_tokens(x)) - _ROLES) >= 2 or set(name_tokens(x)) == set(y.split())
           for x in readings for y in where):
        return (f"Redline has {_short(case)} at that page, but other courts have cited a case by this name there too. The page may hold more than one "
                "case, or the opinion may have been withdrawn or replaced. Check this citation by hand.", "cited_by_courts")
    if _HALF_A_NAME.search(cite["name"] or ""):
        return (f"{cite['text']} is in {_short(case)}. The words before the citation do not read like a whole case name (\"{cite['name']}\"), so Redline "
                "cannot tell which case is meant. Check this citation by hand.", "name_unclear")
    if (cite.get("pin") or 0) >= 100 and cite["pin"] < cite["page"] and len(str(cite["pin"])) == len(str(cite["page"])):
        # "Boyd v. State, 205 S.W.3d 384, 338": no case is quoted at a page before its first, so a number was mistyped
        return (f"{cite['text']} is in {_short(case)}. But the brief cites page {cite['pin']} of a case it says starts on page {cite['page']}, which "
                "cannot be: one of the two numbers looks mistyped. Check this citation by hand.", "page_mistyped")
    # The back of a volume of the U.S. Reports lists orders, many to a page: "Booker v. Mississippi, 469 U.S. 873"
    if cite["reporter"] == "U.S." and case["last_page"] - case["first_page"] <= 5 and 800 < cite["page"] < 1300:  # opinions in chambers start at 1301
        return (f"Page {cite['page']} of {cite['volume']} U.S. lists short orders in many cases; Redline knows only {_short(case)} there. Check this "
                "citation by hand.", "name_differs")
    if result["problem"] != "wrong_name":
        return None
    # "United States v. 266 Tonawanda Trail" for "United States v. One Tract of Real Property ...": land is sued by its address or by its description
    if re.search(r"\bv\.? (?:One|Certain|Two|Three|A) (?:Parcel|Tract|Lot|Piece)|\bReal Property\b", case["name"]) and re.search(r"^(?:United States|U\. ?S\.) v\.? (?:No\. )?\d+ [A-Z]", cite["name"] or ""):
        return (f"{cite['text']} is {_short(case)}, a suit against land. The brief names the land by an address (\"{cite['name']}\"), and it may be the "
                "same land. Check this citation by hand.", "name_differs")
    if "$" in cite["name"] and "dollar" in _names(case).lower():
        return (f"{cite['text']} is {_short(case)}. The brief gives the sum in figures (\"{cite['name']}\") and the record in words. Check that "
                "this is the case you mean.", "name_differs")
    if case["first_page"] == cite["page"] and " v" in cite["name"] and re.search(r"^In re .*\b(?:Litig|Litigation|MDL)\b", case["name"]) and case["court"] != "J.P.M.L.":
        return (f"{cite['text']} is {_short(case)}, many lawsuits under one title. The brief calls it \"{cite['name']}\", which may be one of them. "
                "Check this citation by hand.", "name_differs")
    sums = [set(re.findall(r"\d{2,}", x)) for x in (cite["name"], case["name"])]
    key = case["id"].rsplit(":", 1)[0]
    here = [c for c in store.query(_AT_PAGE, {"key": key, "page": cite["page"]}) if c["first_page"] == cite["page"]] if store else []
    if (read := next((c for c in [case, *here] if any(_garbled(x, c["name"]) for x in readings)), None)):
        return (f"{cite['text']} is {_short(read)}. The brief calls it \"{cite['name']}\", which looks like a misprint of that name. Check that this "
                "is the case you mean.", "name_differs")
    if cite["reporter"] == "A.D.2d" and store and _between(store, key, cite["page"], cite["name"] or ""):
        return (f"Redline has {_short(case)} at that page. But New York's Appellate Division prints its short rulings in the order of the alphabet, and "
                f"\"{cite['name']}\" falls just between the ones Redline has there: a ruling may be missing. Check this citation by hand.", "page_crowded")
    if sums[0] and sums[0] & sums[1]:
        return (f"{cite['text']} is {_short(case)}. The brief calls it \"{cite['name']}\", which looks like a misprint of that name. Check that this "
                "is the case you mean.", "name_differs")
    return None


# The series people mix up: "417 F.2d 317" for "417 F.3d 317"
_SERIES = (("F.2d", "F.3d", "F.4th"), ("F. Supp.", "F. Supp. 2d", "F. Supp. 3d"), ("S.W.", "S.W.2d", "S.W.3d"), ("So.", "So. 2d", "So. 3d"),
           ("A.D.", "A.D.2d", "A.D.3d"), ("N.E.", "N.E.2d", "N.E.3d"), ("P.", "P.2d", "P.3d"), ("A.", "A.2d", "A.3d"), ("S.E.", "S.E.2d"),
           ("N.W.", "N.W.2d"), ("N.Y.S.", "N.Y.S.2d", "N.Y.S.3d"), ("Cal. App. 2d", "Cal. App. 3d", "Cal. App. 4th", "Cal. App. 5th"),
           ("Cal. 2d", "Cal. 3d", "Cal. 4th", "Cal. 5th"))
SLIP_EASY = 9.5
SLIP = 14.0  # bits a name needs before one digit off is believed: some 150 places are looked at, so a chance fit costs 7 or 8 of them


def _one_slip(number):
    """The numbers one typing slip away: a wrong digit, two swapped, one missing or one too many."""
    s = str(number)
    out = {s[:i] + d + s[i + 1:] for i in range(len(s)) for d in "0123456789"}
    out |= {s[:i] + s[i + 1] + s[i] + s[i + 2:] for i in range(len(s) - 1)} | {s[:i] + s[i + 1:] for i in range(len(s))}
    out |= {s[:i] + d + s[i:] for i in range(len(s) + 1) for d in "0123456789"}
    return sorted(int(x) for x in out if x and x[0] != "0" and int(x) != int(number))


def _swapped(number):
    """The numbers with two neighbouring digits the other way round: 431 for 341."""
    s = str(number)
    return {int(s[:i] + s[i + 1] + s[i] + s[i + 2:]) for i in range(len(s) - 1) if s[i] != s[i + 1]}


_ABOUT = re.compile(r"\b(?:In re|Matter of|Ex parte|Estate of|Interest of|Application of|ex rel)\b", re.I)


def _other_state(cited, real):
    """The brief gives one state's court and the case is another's: "Tex. App." and "Mo. Ct. App."."""
    ours, theirs = (re.match(r"([A-Z][a-z]{1,4}|N\. ?[A-CE-Z][a-z]*|N\. ?D(?!\.\s?[A-Z])|S\. ?C|S\. ?D(?!\.\s?[A-Z])|W\. ?Va)\b\.?", x or "") for x in (cited, real))
    ours, theirs = (m and re.sub(r"[^a-z]", "", m[1].lower()) for m in (ours, theirs))
    return bool(ours and theirs and ours in _STATES and theirs in _STATES and ours != theirs)


_STATES = frozenset("ala ariz ark cal colo conn del fla ga haw idaho ill ind iowa kan ky la me md mass mich minn miss mo mont neb nev nh nj nm ny nc nd ohio "
                    "okla or pa ri sc sd tenn tex utah vt va wash wva wis wyo".split())


def _mistyped(store, cite):
    """The real case the brief most likely means, when the citation is one slip away from it: "Celotex Corp. v. Catrett, 417 U.S. 317"
    is at 477 U.S. 317. None when no case fits, or more than one does."""
    name = cite["name"]
    year = cite.get("year") or cite.get("beside_year")
    if cite.get("short") or not name or not (" v. " in f" {name} " or " v " in name or is_caption(name)) or not cite["page"] or not cite["volume"]:
        return None
    from .agent import same_parties
    vol, page, reporter = cite["volume"], cite["page"], cite["reporter"]
    prefixes, common = reporter_prefixes(store), common_words(store)
    places = [(reporter, v, page) for v in _one_slip(vol)] + [(reporter, vol, p) for p in _one_slip(page)]
    places += [(r, vol, page) for family in _SERIES if reporter in family for r in family if r != reporter]
    # Two digits swapped or the wrong series: half a dozen places, so a chance fit costs less, and the name may have a slip of its own
    likely = {(reporter, v, page) for v in _swapped(vol)} | {(reporter, vol, p) for p in _swapped(page)} | {x for x in places if x[0] != reporter}
    found, readings, two = {}, _readings(cite), re.search(r"\sv\.?\s", name)
    for r, v, p in places:
        if r not in prefixes:
            continue
        key = f"{prefixes[r]}:{v}"
        for c in store.query(_AT_PAGE, {"key": key, "page": p}):
            if c["first_page"] != p:
                continue
            if two and not same_parties(name, c["name"]) or not any(_agree(x, _names(c), common) for x in readings):  # the quick test first
                if not ((r, v, p) in likely and two and nearly(name, (c["name"],)) and year and year == c.get("year")):
                    continue
            bits = max((name_evidence(x, c["name"], c.get("title"), same=None) or 0) for x in {name, *readings})
            if _letters(name) == _letters(c["name"]) and set(name_tokens(name)) - _ROLES - set(_name_words()):
                bits += 5  # letter for letter, with a word too rare for the list: "Blockburger v. United States"
            if not two and re.search(r"\sv\.?\s", c["name"]) and not re.search(_ABOUT, c.get("title") or ""):
                bits -= 6  # "In re Hoffman" is not every suit with a Hoffman in it
            if _other_state(cite.get("court"), c.get("court")):
                bits -= 6  # "Cook v. State" of Georgia is not the one of Texas
            gap = abs(year - c["year"]) if year and c.get("year") else None
            if bits + (0 if gap is None else 5 if gap <= 1 else -6) >= (SLIP_EASY if (r, v, p) in likely else SLIP):
                found[c["id"]] = (bits + (0 if gap is None else 5 if gap <= 1 else -6) >= SLIP, c)
    sure = [c for strong, c in found.values() if strong or len(found) == 1]
    if len(sure) != 1:
        return None
    meant = sure[0]
    here = f"{prefixes.get(reporter)}:{vol}"
    if meant["id"].startswith(here + ":") and any(page in (v["cited_starts"] or []) for v in store.query(_VOLUME, {"key": here})):
        return None  # courts cite Hartford Fire Insurance v. California at 509 U.S. 764; Redline's data starts it at 766
    return meant


def _proved_beside(store, cite):
    """The case, when a parallel citation proves it: "Illinois v. Allen, 397 U.S. 387, 90 S. Ct. 1057" has the wrong page of the U.S. Reports
    and the right one of the Supreme Court Reporter."""
    for other in cite.get("beside", ()) if cite["name"] else ():
        one = {**cite, **other, "pin": None}
        found = _from_graph(store, one, None)
        if found["verdict"] == "VERIFIED" and found["case"] and (name_evidence(cite["name"], found["case"]["name"]) or 0) >= ENOUGH:
            return found["case"], other["text"]
    return None


def _strip(name):
    return re.sub(r"\b(?:In re|Ex parte|(?:In )?the (?:Matter|Interest) of|The)\b", "", name or "", flags=re.I)


def verify(store, cite, as_of=None):
    if cite.get("name") and (alone := OTHER_CITE.sub("", cite["name"])) != cite["name"] and comparable(alone):
        cite = {**cite, "name": alone}
    result = _from_graph(store, cite, as_of)
    if result["verdict"] == "VERIFIED":
        result["title"] = next((r.get("title") for r in by_id(store, result["case"]["id"])), "") if cite["name"] or cite.get("parties") else ""
        thin = _thin(cite, result)
        title = result.pop("title")
        if not thin and not cite["name"] and not cite.get("short") and (unread := cite.get("caption")) and "decided in the same opinion" not in result["reason"]:
            # "The Conemaugh, 402 U.S. 183" is McGautha v. California. Only a doubt: "The Fourth Amendment, 392 U.S. 1" can look the same
            thin = not (name_evidence(unread, result["case"]["name"], title) or 0)
            cite = {**cite, "name": unread} if thin else cite
        if thin:
            case = result["case"]
            result = _unverifiable(cite, f"{case['cite']} is {_short(case)}. The brief calls it \"{cite['name'] or cite['parties']}\", and the two names have "
                                         "little or nothing in common. A case can be printed under more than one name, so check that this is the case "
                                         "you mean.", reason_code="name_differs")
    accused = result["verdict"] == "FABRICATED"  # Redline knows what is printed there, and it is not this case
    if accused and (doubt := _doubt(store, cite, result)):
        result = _unverifiable(cite, doubt[0], reason_code=doubt[1])
    if result["verdict"] == "VERIFIED" or cite.get("phantom"):
        return result
    result = _from_directory(store, cite, result, as_of) or result
    if result["verdict"] == "FABRICATED" or result["verdict"] == "UNVERIFIABLE" and result.get("reason_code") in _MAYBE_A_SLIP:
        there, beside = result.get("page_case"), None
        meant = _mistyped(store, cite)
        if not meant and cite.get("first") and (whole := _mistyped(store, cite["first"])) and cite["page"] in range(whole["first_page"], whole["last_page"] + 1):
            meant = whole  # the short form of a citation with a slip in it has the same slip
        if meant:
            why = f"but {_short(meant)}, is one digit or series away. Correct the citation."
        elif (beside := _proved_beside(store, cite)) and not accused:
            # "Perry v. Farmer, 47 Ariz. 185, 54 P.2d 999": Redline lacks that page of P.2d, which is no evidence against it
            result["reason"] += f" The case itself is real: the citation beside it, {beside[1]}, is {_short(beside[0])}. Only {cite['text']} is unchecked."
        elif beside:
            meant, other = beside
            why = f"but the citation beside it, {other}, is {_short(meant)}. The case is real. Correct the citation."
        if meant:
            result = _unverifiable(cite, f"This looks like a typing slip. {cite['text']} is {'in ' + _short(there) if there else 'not where Redline has this case'}, "
                                         + why, reason_code="mistyped")
            result["correction"] = {k: meant[k] for k in ("id", "name", "cite", "court", "year")}
            result["suggestions"] = [{**result["correction"], "cited_by": None}]  # the repair the site, Word and the marked-up brief offer
            result["evidence"]["nodes"] = [_evidence_case(meant, "actual")]
    return result


# Answers that leave room for "the case is one slip away".
_MAYBE_A_SLIP = (None, "page_crowded", "page_mistyped", "page_not_mapped", "outside_coverage", "after_coverage")


# Why the graph could not answer. The directory may add to these, but never takes back a reason to be careful.
_NO_ANSWER = (None, "outside_coverage", "after_coverage", "page_not_mapped", "unproven_series", "name_differs")


# What is left where Redline could not read a name: another citation or a court and year ("Conn. 913", "Wis. 2009").
_NOT_A_NAME = re.compile(r"\W*[A-Z][\w.'’]*(?:\s+[A-Z][\w.'’]*)*\s*(?:\d(?:d|th)\s*)?\d+\W*")


# Courts hide the names of minors and of people who claim benefits: "Betty J. v. Comm'r", "J.L. v. Smith", "Doe v. Roe".
_HIDDEN_NAME = re.compile(r"\b[A-Z]\.(?:\s?[A-Z]\.)*,?\s+v\.|\bv\.\s+[A-Z]\.(?:\s?[A-Z]\.)+$|\b(?:Doe|Roe|Sealed)\b")


# The heads of the Social Security Administration, who are sued by name.
_BENEFITS = re.compile(r"\bv\. (?:.* )?(?:Barnhart|Astrue|Colvin|Berryhill|Saul|Kijakazi|O[’']Malley|Dudek|Bisignano|Comm[’']r)\b")


# "Oregon v. Schoen", "Com. v. Finley" and "People v. Allen" are criminal cases the list calls "State v.", or by the defendant alone.
_STATE_SUES = re.compile(r"^(?:(?:The )?(?:State|People|Commonwealth|Com\.|Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|"
                         r"Georgia|Hawai[‘’'ʻ]?i|Idaho|Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|"
                         r"Mississippi|Missouri|Montana|Nebraska|Nevada|New (?:Hampshire|Jersey|Mexico|York)|(?:North|South) (?:Carolina|Dakota)|Ohio|"
                         r"Oklahoma|Oregon|Pennsylvania|Rhode Island|Tennessee|Texas|Utah|Vermont|Virginia|Washington|West Virginia|Wisconsin|Wyoming)"
                         r"(?: of [A-Z][\w ]*)?)? ?v\. ", re.I)


def _is_listed(readings, row, common):
    """Whether the brief names the case of this directory row."""
    if any(_agree(x, row["name"], common) for x in readings) and not _other_party(readings, row, common):
        return True
    if not (real := _STATE_SUES.match(row["name"])):
        return False
    defendant = row["name"][real.end():]
    # the directory lost the first party of a few names: "v. Allen"
    return any((m := _STATE_SUES.match(x)) and name_tokens(x[m.end():]) and _agree(x[m.end():], defendant, common) for x in readings)


def _from_directory(store, cite, result, as_of):
    """What the citation directory knows of a citation the graph did not verify, or None."""
    book = directory()
    if cite.get("short") or _DATABASE.search(cite["reporter"]) and (cite["page"] or 0) <= 28:
        return None  # (such a small number is a line number of the page, not Westlaw's)
    rows = book.at(cite["reporter"], cite["volume"], cite["page_text"])
    common = common_words(store)
    readings = [x for x in map(_clean_name, _readings(cite)) if comparable(x) and (" v" in x or not _NOT_A_NAME.fullmatch(x))]
    every = readings
    if not cite["name"]:  # only eyecite's guess is left: heed it when it reads like a name, not like a line of the page
        readings = [x for x in readings if " v" in x and not re.search(r"[\d()§\[\]:]", x)]
    if not rows:
        return _from_lawsuits(book, cite, common) if cite.get("docket") and readings else None
    same = [r for r in rows if _is_listed(every, r, common)]
    if same or not readings and len(rows) == 1 and result["verdict"] != "FABRICATED":
        return _verified_by_directory(store, cite, (same or rows)[0], as_of)
    if result["verdict"] == "FABRICATED" or result.get("reason_code") not in _NO_ANSWER or not readings:
        return None
    if result.get("reason_code") == "name_differs":
        return None  # the graph has already said which case is there
    if _DATABASE.search(cite["reporter"]) and not re.search(r"\sv\.?\s|\bIn re\b|\bEx parte\b|\bMatter of\b", cite["name"]):
        return None  # "SSR 12-2p, 2012 WL 3104869", or words Redline took for a name
    named = _listed(cite, rows[0])
    more = f" and {len(rows) - 1} other case{'s' if len(rows) > 2 else ''}" if len(rows) > 1 else ""
    out = _unverifiable(cite, f"{cite['text']} is listed as {_short(named)}{more}, not as the case named in the brief "
                              f"(\"{cite['name'] or cite.get('short_name') or cite.get('parties')}\"). Check this citation by hand.",
                        reason_code="name_differs")
    out["evidence"] = {"nodes": [_evidence_case(named, "actual")], "edges": [],
                       "query": _query(LOOKUP, series=cite["reporter"], vol=cite["volume"], page=page_key(cite["page_text"]))}
    return out


def _from_lawsuits(book, cite, common):
    """A Westlaw or Lexis number nobody has listed, cited with a docket number: is that lawsuit the one named?"""
    rows = book.lawsuits(cite["court"], cite["docket"])
    if not rows:
        return None
    same = [r for r in rows if any(_agree(x, r["name"], common) for x in _readings(cite))]
    if same and not (same := [r for r in same if not _other_party(_readings(cite), r, common)]) \
            and not _BENEFITS.search(cite["name"]):
        return None  # one party fits: the docket's own caption may be out of date, so this shows nothing either way
    if not same and _BENEFITS.search(cite["name"]):  # "Justice v. Colvin" is filed as "Justice v. SSA"
        first = name_tokens(cite["name"].split(" v. ")[0])
        same = [r for r in rows if re.search(r"\bSSA\b|Social Security|Commissioner", r["name"], re.I) and set(first) & set(name_tokens(r["name"]))]
    if not same and (" v. " not in cite["name"] or not comparable(cite["name"]) or _HIDDEN_NAME.search(cite["name"])
                     or cite["name"].startswith("United States v.")):  # one of several defendants, perhaps
        return None
    r = (same or rows)[0]
    where = f"No. {cite['docket']} ({r['court']})"
    if same:
        out = _unverifiable(cite, f"The lawsuit is real: {r['name']}, {where}. Redline has no record of {cite['text']} itself, so check that "
                                  f"this decision exists and says what the brief says.", reason_code="lawsuit_found")
    else:
        out = _unverifiable(cite, f"The lawsuit Redline has under {where} is {r['name']}, not the case named in the brief (\"{cite['name']}\"). "
                                  f"Check this citation by hand.", reason_code="docket_differs")
    lawsuit = {"id": f"docket:{r['court_id']}:{r['number']}", "name": r["name"], "cite": where, "year": r["filed"]}
    out["evidence"] = {"nodes": [_evidence_case(lawsuit, "lawsuit" if same else "actual")], "edges": [],
                       "query": _query(LAWSUITS, **book.lawsuit_params(cite["court"], cite["docket"]))}
    return out


def _listed(cite, row):
    """A directory row as a case. Its id is CourtListener's, or for a case known only from other opinions, the citation."""
    listed = row["id"] > 0
    return {"id": f"CL:{row['id']}" if listed else f"cited:{cite['text']}", "name": row["name"], "cite": cite["text"], "court": row["court"] or "",
            "year": int(str(row["decided"])[:4]) if row["decided"] else None, "first_page": cite["page"], "last_page": None, "stub": None,
            **({"cluster": row["id"]} if listed else {"attested": row["seen"]})}


def _verified_by_directory(store, cite, row, as_of):
    case, note = _listed(cite, row), ""
    graph = by_id(store, row["graph"]) if row["graph"] else []
    if graph:
        case = {**graph[0], "cluster": row["id"]}
        note = f"{cite['text']} is another citation of the same case."
    elif row["id"] > 0:
        note = "Listed by CourtListener."
    out = _verified(store, {**cite, "pin": None}, case, _warnings({**cite, "pin": None}, case), note=note, as_of=as_of)
    return {**out, "pin": cite["pin"]}


def _from_graph(store, cite, as_of=None):
    reporter, vol, page = cite["reporter"], cite["volume"], cite["page"]
    cov = coverage(store)
    common = common_words(store)
    prefixes = reporter_prefixes(store)
    held = cov.get(reporter)
    prefix = (prefixes.get(reporter) if held else None) or COVERED.get(reporter)
    try_proving = bool(prefix and prefix in _try_proves_prefixes())

    readings = _readings(cite)

    def names_agree(cited, actual):
        if cited is cite:  # compare every reading of the cited name
            return any(_agree(r, actual, common) for r in readings) if readings else True
        return _agree(cited, actual, common)

    if cite.get("phantom"):
        return _fabricated(cite, "no_such_series", cite["phantom"])

    # Reporters that began after Redline's data ends: tell the user clearly instead of the
    # generic "outside Redline's data" message.
    if reporter in NEWER_SERIES and not held:
        started = NEWER_SERIES[reporter]
        return _unverifiable(
            cite,
            f"{reporter} ({started} onward) is newer than the data in this store. Check this citation by hand.",
            reason_code="after_coverage",
        )

    # publication years are only trusted for the reporters Redline holds (reporters-db dates vary), and
    # only proved for a reporter that may prove fabrications (a mistyped year on a real F.2d case is a typo)
    if held and (held.get("proves") is not False or try_proving):
        impossible = year_outside_series(reporter, cite["year"], held["first_year"])
        if impossible and not _printed_there(store, cite, f"{prefix}:{vol}", common):
            return _fabricated(cite, "series_not_in_print", impossible)

    if reporter in PARALLEL and vol and page:
        rows = store.query(_PARALLEL, {"text": f"{vol} {PARALLEL[reporter]} {page}"})
        same = [r for r in rows if names_agree(cite, _names(r)) and not (cite["name"] and not cite.get("short") and _other_party(readings, r, common))]
        if same:
            return _verified(store, cite, same[0], _warnings({**cite, "pin": None}, same[0]),
                             note=f"Parallel citation of {same[0]['cite']}.", as_of=as_of)
        mapped = held and vol is not None and held["first_vol"] <= vol <= held["last_vol"]
        if rows and not mapped:
            return _unverifiable(cite, f"{cite['text']} is a parallel citation of {_short(rows[0])}, not of the case named in the "
                                       f"brief (\"{cite['name'] or cite.get('short_name')}\"). Check this citation by hand.",
                                 reason_code="name_differs")
        if not mapped:
            return _unverifiable(cite, f"{cite['text']} is a parallel Supreme Court citation that Redline cannot match "
                                       f"to a U.S. Reports page. Redline holds {_coverage_text(store)}.")

    rep = held
    if (not rep and reporter not in COVERED) or vol is None or page is None:
        return _unverifiable(cite, f"{reporter or 'This reporter'} is outside Redline's data, so this citation "
                                   f"cannot be checked. Redline holds {_coverage_text(store)}.",
                             reason_code="outside_coverage")

    if not rep:
        # Reporter is known to Redline (in COVERED) but not loaded in this store.
        return _unverifiable(cite, f"{reporter} is outside Redline's data for this store, so this citation "
                                   f"cannot be checked. Redline holds {_coverage_text(store)}.",
                             reason_code="outside_coverage")
    if not (rep["first_vol"] <= vol <= rep["last_vol"]):
        stub = by_id(store, f"{prefix}:{vol}:{page}")
        if stub:
            return _verified(store, cite, stub[0], [], as_of=as_of)
        if vol < rep["first_vol"]:
            return _unverifiable(cite, f"This store holds {reporter} from volume {rep['first_vol']} ({rep['first_year']}) on, "
                                       f"so volume {vol} cannot be checked here. Check this citation by hand.",
                                 reason_code="outside_coverage")
        last = f"{rep['last_vol']} ({rep['last_year']})"
        return _unverifiable(cite, f"Volume {vol} of {reporter} is after volume {last}, where Redline's "
                                   f"{reporter} data ends. Check this citation by hand.",
                             reason_code="after_coverage")

    key = f"{prefix}:{vol}"
    volume = store.query(_VOLUME, {"key": key})
    if not volume:
        return _unverifiable(cite, f"Redline has no page map for volume {vol} of {reporter}.")
    volume = volume[0]
    if volume["open_ended"]:
        readings = [r for r in (_clean_name(x) for x in readings) if comparable(r)]
        # "State", read alone from "Taylor v. State", would agree with every criminal case in the volume
        readings = [r for r in readings if set(name_tokens(r)) - _ANYONE] or readings
    vol_node = {"id": key, "label": f"{vol} {reporter}", "cite": f"{vol} {reporter}", "year": None, "role": "volume"}

    at_page = store.query(_AT_PAGE, {"key": key, "page": page})
    starts = [] if cite.get("short") else [c for c in at_page if c["first_page"] == page]
    def differs(case):
        return cite["name"] and not cite.get("short") and _other_party(readings, case, common) and not misspelled(case)

    def misspelled(case):  # "Grayned v. City of Rockville" for "Grayned v. City of Rockford"
        return (cite["name"] and not cite.get("short") and nearly(cite["name"], (case["name"], case.get("title")))
                and _other_party(readings, case, common))

    def notes(case):
        return _warnings(cite, case) + ([f"The brief spells the name \"{cite['name']}\"; the case is {case['name']}."] if misspelled(case) else [])

    def one_party_only(case, where=""):
        return _unverifiable(cite, f"{case['cite']} is {_short(case)}.{where} The brief calls it \"{cite['name']}\": only part of that name "
                                   f"fits. Check that this is the case you mean.", reason_code="name_differs")

    fits = [c for c in starts if names_agree(cite, _names(c))]
    for case in fits:
        if not differs(case):
            return _verified(store, cite, case, notes(case), as_of=as_of)
    for case in at_page:
        same = next((n for n in companions().get(case["id"], ()) if readings and names_agree(cite, n)
                     and any(both_parties(r, (n,), common) for r in readings)), None)
        if same:  # "Alberts v. California" on the first page of Roth v. United States, "Westover v. United States" inside Miranda
            return _verified(store, cite, case, _warnings({**cite, "name": "", "parties": ""}, case), as_of=as_of,
                             note=f"{same} was decided in the same opinion.")
    for case in starts:
        if (readings and " v. " in cite["name"]
                and any(both_parties(r, (n,), common) and names_agree(cite, n) for n in cited_names().get(case["id"], ()) for r in readings)):
            return _verified(store, cite, case, _warnings({**cite, "name": "", "parties": ""}, case), as_of=as_of,
                             note=f"Courts also call this case \"{cite['name']}\".")
    if fits:
        return one_party_only(fits[0])
    if starts and " v. " in cite["name"] and companions().get(starts[0]["id"]) == []:
        return _unverifiable(cite, f"{starts[0]['cite']} is {_short(starts[0])}, which the Supreme Court decided together with other cases. "
                                   f"Redline does not have their names, and \"{cite['name']}\" may be one of them. Check this citation by hand.",
                             reason_code="name_differs")
    if starts and cite["name"] and not cite.get("short"):
        # "United States v. Atlantic Dredging Co., 253 U.S. 12": the last page of 253 U.S. 1, where the next case starts
        for case in at_page:
            if case not in starts and not _beyond(case, page) and names_agree(cite, _names(case)) and not differs(case):
                return _verified(store, cite, case, notes(case) + [
                    f"Cited at page {page}, inside the case, which starts at page {case['first_page']}."], as_of=as_of)
    if cite.get("unprinted") and cite["name"]:
        return _unverifiable(cite, "The brief says this decision was unpublished or is only listed in a table. Redline's data does not hold "
                                   "those, so this citation cannot be checked.", reason_code="unpublished")
    if starts and " v. " in cite["name"] and not any(" v. " in x or " v. " in x.lower() or is_caption(x) for x in (starts[0]["name"], starts[0].get("title") or "")):
        return _unverifiable(cite, f"{starts[0]['cite']} is {_short(starts[0])}. The brief calls it \"{cite['name']}\", and a case printed under a "
                                   f"title without parties can be cited by its parties. Check that this is the case you mean.",
                             reason_code="name_differs")
    raw_name = cite["name"] or cite.get("short_name")
    # A name read from the brief itself, not guessed. "In re" captions don't count: the data names those
    # cases by their parties.
    named = bool(cite["name"] or cite.get("short_name")) and not is_caption(_cited(cite))
    elsewhere = []  # for a short form: the named case, found at another place in this volume
    if named and (cite.get("short") or not cite["name"]):
        words = [w.strip(",.") for w in cite["short_name"].split() if len(w.strip(",.")) > 3 and w[0].isupper()
                 and name_tokens(w)][:1]
        if not _readings(cite):
            words = []  # nothing comparable in the name: no evidence either way
        if words:
            elsewhere = [h for h in _named_in_volume_pages(store, key, words[0].lower())
                         if names_agree(cite, _names(h)) and not (h["first_page"] <= page <= h["last_page"])]
        if not cite.get("short"):  # a guess: "then an Associate Justice, 272 App. Div. 210" is not "Associated Press"
            elsewhere = [h for h in elsewhere if re.search(rf"\b{re.escape(words[0].lower())}\b", _names(h).lower())]
        # A short name that matches no other case may be a nickname or a relator ("Newell" for
        # "United States ex rel. Newell v. City of St. Paul"): not proof of anything.
        named = bool(elsewhere)
    # A page can belong to two cases: the last page of one opinion and the first of the next.
    agreeing = [c for c in at_page if names_agree(cite, _names(c))] if _readings(cite) else []
    if not named and at_page and not agreeing and not volume["open_ended"] and _another_caption(cite, at_page):
        named = True
    if raw_name and not named and at_page and not agreeing:
        case = (starts or at_page)[0]
        return _unverifiable(cite, f"Page {page} of {vol} {reporter} is in {_short(case)}. Redline cannot match "
                                   f"\"{raw_name}\" to that case: it may be a short name, a relator or an \"In re\" "
                                   f"caption the data does not use, so the citation is not called fabricated.")
    if at_page and not starts and not agreeing and not cite.get("short") and not named:
        case = at_page[0]  # "affirmed, 148 F.3d 1348": a full citation should give a first page
        return _unverifiable(cite, f"Page {page} of {vol} {reporter} is inside {_short(case)}, which starts at page "
                                   f"{case['first_page']}. Without a case name Redline cannot tell whether this is a "
                                   f"pin cite to that case or a wrong citation.")
    # Past the pages a case is known to cover, the page may belong to a case Redline does not hold.
    if at_page and not starts and not agreeing and all(_beyond(c, page) for c in at_page):
        case = at_page[0]
        far = (f"is known to run only to page {case['sure_last']}" if case["sure_last"] > case["first_page"]
               else "may or may not run that far")
        return _unverifiable(cite, f"Redline knows of no case starting on page {page} in volume {vol} of {reporter}. The one "
                                   f"before it, {_short(case)}, {far}, so Redline cannot tell what is printed there.",
                             reason_code="page_not_mapped")
    if at_page and not starts and not cite.get("short") and all(_beyond(c, page) for c in agreeing or at_page):
        # Past the known pages, one shared party is not enough: 768 F. Supp. 3d 1239 is Washington v. Trump, a case of
        # its own, and not a page of Pacito v. Trump, 768 F. Supp. 3d 1199.
        from .agent import same_parties
        case = (agreeing or at_page)[0]
        if not cite["name"] or not same_parties(cite["name"], case["name"]):
            return _unverifiable(cite, f"Redline knows of no case starting on page {page} in volume {vol} of {reporter}, and cannot tell "
                                       f"whether {_short(case)}, the one before it, runs that far.", reason_code="page_not_mapped")
    if at_page and not starts and (not named or agreeing):
        case = next((c for c in agreeing if not differs(c)), (agreeing or at_page)[0])
        if agreeing and differs(case):
            return one_party_only(case, f" It covers page {page}.")
        # a pin cite: "Havens Realty Corp., 455 U.S. 366" or "Fowler, 344 F.3d at 1211"
        note = [] if cite.get("short") else [f"Cited at page {page}, inside the case, which starts at page {case['first_page']}."]
        return _verified(store, cite, case, notes(case) + note, as_of=as_of)
    if starts and not named:
        return _verified(store, cite, starts[0], _warnings(cite, starts[0]), as_of=as_of)

    if cite.get("short") and elsewhere:
        # "George, 203 So. 3d at 561" when George is 203 So. 3d 541: a short form points back to a full
        # citation (checked on its own), and the named case exists here. A wrong pin page, not a fake case.
        h = elsewhere[0]
        return _unverifiable(cite, f"{h['name']} is {h['cite']} (pages {h['first_page']}–{h['last_page']}), so page "
                                   f"{page} is outside it. The case exists; check the pin cite.", reason_code="pin_outside")

    # The right first page and the right agency, with another party: the name may be garbled, or that of another
    # petitioner in a joined case ("Idees v. FAA" for "Ickes v. FAA"). Not proof of a fake, and not a match.
    for case in starts:
        if any(shares_agency(r, _names(case)) for r in _readings(cite)):
            return _unverifiable(cite, f"{case['cite']} is {_short(case)}. The brief calls it \"{raw_name}\": the agency "
                                       f"is the same and the other party is not. Check that this is the case you mean.",
                                 reason_code="agency_only")

    for case in starts:
        if _one_party(_readings(cite), case) or any(nearly(r, (case["name"], case.get("title"))) for r in _readings(cite)):
            return _unverifiable(cite, f"{case['cite']} is {_short(case)}. The brief calls it \"{raw_name}\": part of the name is the "
                                       f"same and the rest is not. The name may be mistyped, or that of a case decided with it. Check that this "
                                       f"is the case you mean.", reason_code="name_differs")

    # Everything below would call the citation fabricated. Only a page map that agrees with how courts
    # cite this volume can prove that.
    if page in set(volume["cited_starts"] or []):
        return _unverifiable(cite, f"Courts cite a case starting on page {page} of {vol} {reporter}, but Redline's "
                                   f"data has no case starting there, so this citation cannot be checked.")
    distrusted = not volume["audit_ok"] if try_proving else not volume["complete"] and volume.get("proves") is not False
    if distrusted and not volume["open_ended"] and _sound_here(store, key, volume, at_page, page):
        pass
    elif not try_proving:
        if not volume["complete"]:
            if volume.get("proves") is False:
                return _unverifiable(cite, f"Redline verifies {reporter} citations and their good-law status, but does not "
                                           f"yet call {reporter} citations fabricated: that waits until a false-alarm test on "
                                           f"real {reporter} citations shows none. Check this citation by hand.", reason_code="unproven_series")
            return _unverifiable(cite, f"Redline's page map for volume {vol} of {reporter} disagrees with how courts cite "
                                       f"it, so Redline does not prove fabrications in this volume.")
    elif not volume.get("audit_ok"):
        return _unverifiable(cite, f"Redline's page map for volume {vol} of {reporter} disagrees with how courts cite "
                                   f"it, so Redline does not prove fabrications in this volume.")

    if volume["open_ended"]:
        if not cite["name"] or _GARBLED.search(cite["name"]):
            return _unverifiable(cite, f"Redline could not read a clear case name before {cite['text']}, so it cannot tell "
                                       f"whether the case at that page is the one meant. Check this citation by hand.",
                                 reason_code="name_unclear")
        joined = next((c for c in starts if _same_side(readings, c) and _same_time_and_place(cite, c)
                       or _states_its_court_and_year(cite, c)), None)
        if joined:
            return _unverifiable(cite, f"{vol} {reporter} {page} is {_short(joined)}, not \"{raw_name}\". But the year and court "
                                       f"fit, and appeals decided together are cited under more than one name, so Redline does "
                                       f"not call this fabricated. Check this citation by hand.", reason_code="name_differs")
        near = next((c for c in at_page if _shares_a_party(readings, c)), None)
        if near:
            return _unverifiable(cite, f"Page {page} of {vol} {reporter} is in {_short(near)}. That name and the one in the brief "
                                       f"(\"{raw_name}\") have a party in common but do not match, so Redline cannot tell whether "
                                       f"they are the same case. Check this citation by hand.", reason_code="name_differs")
    if at_page and _HISTORY.search(cite["name"] or ""):
        return _unverifiable(cite, f"{vol} {reporter} {page} is {'' if starts else 'inside '}{_short((starts or at_page)[0])}. The brief gives it as the later history of another "
                                   f"citation (\"{raw_name}\"), and a case can change its name on appeal. Check this citation by hand.",
                             reason_code="name_unclear")
    if cite.get("header") or _PAGE_FURNITURE.search(cite["name"] or ""):
        return _unverifiable(cite, f"The words before {cite['text']} look like the header of a page, so Redline cannot tell which case is "
                                   f"named. Check this citation by hand.", reason_code="name_unclear")
    if _maybe_line_number(cite):
        return _unverifiable(cite, f"The number after \"{vol} {reporter}\" may be a line or page number of the page the text was copied "
                                   f"from, not a page of the reporter. Check this citation by hand.", reason_code="line_number")
    if starts and page in set(volume["order_pages"] or []):
        holds = "may hold" if volume["open_ended"] else "holds"
        return _unverifiable(cite, f"Page {page} of {vol} {reporter} {holds} several short orders; Redline cannot tell "
                                   f"which one is meant.")
    if starts:
        case = starts[0]
        return _fabricated(cite, "wrong_name",
                           f"{vol} {reporter} {page} is {_short(case)}, not the case named in the brief "
                           f"(\"{cite['name']}\")." + (" " + _known_from(case) if case.get("attested") else ""),
                           [vol_node, _evidence_case(case, "actual")],
                           [{"source": key, "target": case["id"], "type": "CONTAINS"}],
                           query=_query(_AT_PAGE, key=key, page=page), page_case=case)

    strictly_inside = [c for c in at_page if c["first_page"] < page < c["last_page"] and not _beyond(c, page)]
    if at_page and not strictly_inside:
        case = at_page[0]  # a shared boundary page: the next opinion may start here, missing from the data
        return _unverifiable(cite, f"Page {page} of {vol} {reporter} is the last page of {_short(case)}; another "
                                   f"opinion may begin on the same page, so Redline cannot tell.")
    if at_page:
        case = strictly_inside[0]
        missing = ""
        words = [w.strip(",.") for w in (cite["name"] or cite.get("short_name", "")).split()
                 if len(w.strip(",.")) > 3 and w[0].isupper() and w.strip(",.").lower() not in {"united", "states"}][:1]
        if words:
            any_word = _named_in_volume(store, key, words[0].lower())
            # Naming another case as "the" case needs both parties to match, not one shared word
            # ("Mount Royal Joint Venture" is not "Mount Vernon Fire Ins.").
            from .agent import same_parties
            hits = [h for h in any_word if names_agree(cite, h["name"])
                    and (not cite["name"] or same_parties(cite["name"], h["name"]))]
            if not any_word:
                missing = f" No case named {words[0]} is in volume {vol}."
            elif not hits:
                missing = f" No case matching \"{cite['name'] or cite.get('short_name')}\" is in volume {vol}."
            else:
                missing = f" {hits[0]['name']} is {hits[0]['cite']}."
        return _fabricated(cite, "inside_other_case",
                           f"Page {page} of {vol} {reporter} is inside {_short(case)}, {_pages(case)}.{missing}"
                           + (" " + _known_from(case) if case.get("attested") else ""),
                           [vol_node, _evidence_case(case, "actual")],
                           [{"source": key, "target": case["id"], "type": "CONTAINS"}],
                           query=_query(_AT_PAGE, key=key, page=page), page_case=case)

    if volume["open_ended"]:
        return _unverifiable(cite, f"Redline knows of no case that starts on page {page} of {vol} {reporter} or is certain to "
                                   f"cover it. The volume may hold cases Redline does not have. Check this citation by hand.",
                             reason_code="page_not_mapped")
    if page > volume["last_page"]:
        printed = ("order lists, such as certiorari denials" if reporter == "U.S." else
                   "tables of decisions without published opinions")
        return _unverifiable(cite, f"Page {page} is after the last opinion in volume {vol} of {reporter} "
                                   f"(page {volume['last_page']}). {printed.capitalize()} are printed there and are not "
                                   f"in Redline's data.")
    if page in set(volume["order_pages"] or []):
        return _unverifiable(cite, f"Page {page} of {vol} {reporter} holds a short order (such as certiorari "
                                   f"denied), which Redline does not store as a case.")
    return _unverifiable(cite, f"No case in Redline's data begins or runs on page {page} of {vol} {reporter}. It may "
                               f"be a table of decisions without published opinions, which Redline does not hold.")


def _cited_before(store, cite, result, before, as_of):
    """The answer for a short form whose page two cases share: "Id., 43 F.4th at 1325" is the last page of Victor Elias v. Ice Portal and the
    first of Meyer v. United States. The brief means the one that it has cited. `before`: the answers up to here."""
    case, page = result["case"], cite["page"]
    if not cite.get("short") or result["verdict"] != "VERIFIED" or not case or page != case["first_page"]:
        return result
    for other in reversed(before):
        known = other["case"]
        if other["verdict"] != "VERIFIED" or not known or known["id"].split(":")[:2] != case["id"].split(":")[:2]:
            continue
        if known["id"] == case["id"]:
            return result
        rows = by_id(store, known["id"]) if known["first_page"] <= page <= (known["last_page"] or 0) else ()
        said = _strip(cite["short_name"]).strip(" ,.")
        if rows and (not comparable(said) or _agree(said, _names(rows[0])) and not _agree(said, case["name"])):
            return _verified(store, cite, rows[0], _warnings(cite, rows[0]), as_of=as_of)
    return result


# "Opposing counsel cites Smith v. Jones, 1 F.4th 2, which does not exist."
_SAID_TO_BE_FAKE = re.compile(r"\b(?:do(?:es)? not (?:appear to )?exist|non-?existent|fabricat\w+|hallucinat\w+|fictitious|fake|bogus|phantom|no such (?:case|decision|opinion)|"
                              r"(?:cannot|could not|unable to) (?:be )?(?:locate|find|found)\w*|AI[- ]generated|not a real (?:case|decision))\b", re.I)


def _says_so(text, span):
    """Whether the brief itself says, close to a citation, that there is no such case: a reply that points out the other side's citation."""
    return bool(_SAID_TO_BE_FAKE.search(text[max(0, span[0] - 400):span[1] + 400]))


def check(store, text, as_of=None):
    """Check every citation in `text`. `as_of` (a year) asks whether each case was good law then."""
    results = []
    for c in extract(text):
        results.append(_cited_before(store, c, verify(store, c, as_of), results, as_of))
    for r in results:
        if r["verdict"] == "FABRICATED" and _says_so(text, r["span"]):
            r["brief_says_so"] = True
            r["reason"] += " The brief seems to say so itself: words near it speak of a citation that does not exist."
    summary = {"citations": len(results), "verified": 0, "fabricated": 0, "unverifiable": 0,
               "overruled": 0, "caution": 0}
    for r in results:
        summary[r["verdict"].lower()] += 1
        if r["status"] in ("overruled", "overruled in part"):
            summary["overruled"] += 1
        elif r["status"] == "caution":
            summary["caution"] += 1
    return {"summary": summary, "as_of": as_of, "citations": results}
