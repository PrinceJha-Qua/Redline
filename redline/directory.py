"""The citation directory: cases at citations the store has no page map for.

Parallel reporters ("123 P.2d 456" for "20 Cal. 2d 1"), Westlaw and Lexis numbers, the numbers states give their own
opinions ("2021 IL App (1st) 200123"), and hundreds of small reporters. Redline has no access to Westlaw or Lexis. It
knows their numbers from two free sources: CourtListener's citation table, and the courts themselves, who write the
name, docket number, court and date next to the number when they cite it.

This module reads those parts out of a brief and looks them up. ingest/directory.py builds the file. It is SQLite on
disk, not part of the store: millions of short rows that are only ever looked up by key need no memory that way.
"""
import json
import os
import re
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path

from .store import log_query

ROOT = Path(__file__).resolve().parents[1]
DEFAULT = ROOT / "data" / "directory"

_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
_NO = r"(?:Nos?\.?:?|Docket|Dkt\.|Index|Cause|Case)"
# The docket number between the name and the database number: ", No. 19-cv-1234 (ABC), " or ", 19 Civ. 1234 (JPO), "
_DOCKET = re.compile(r",?\s*(?:\(?(?:slip op\.|unpublished)\)?,?\s*)?((?:\b(?:Civil|Criminal|Civ\.?|Crim\.?|Cr\.?|C\.?\s?A\.?|CV|Action|Adv\.?|Proc\.?|Bankr\.?|"
                     r"Bk\.?|Case|Docket|Dkt\.?|Cause|Index|App\.?|Appeal|Court of Appeals|MDL|Record|SCWC|CAAP)\s*)*\bNos?\.?:?\s*\S[^;]{1,110}"
                     r"|\b\d{1,2}[ -](?:Civ|Cr|Crim|CV|C|MC|MD)\.?[ -]\d{1,5}[^;]{0,40}|\b\d:\d\d-?(?:cv|cr|mc|md)-?\d{1,5}[^;]{0,40})$", re.I)
_CITE_TAIL = re.compile(r",?\s*\(?\b(?:(?:19|20)\d\d\s+(?:WL|(?:[A-Z][\w.']*\s*){1,5}LEXIS)\s+\d+|\d{1,4}\s+(?!(?:Civ|Crim|Cr|CV|C|MC|MD)\b)[A-Z][\w.' ]{0,18}\s\d{1,5})(?:,?\s*at\s*\*?\d+)?\s*$")
_AFTER = re.compile(r"^[^();]{0,90}\(\s*([^()]*?(?:\([^()]*\)[^()]*?)?)\s*((?:19|20)\d\d)\b")
_DATE = re.compile(r"\b(Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2}),?(?:\s+\d{1,2})?\s*$", re.I)

# "19-cv-1234", "19 Civ. 1234", "CV 19-1234", "1:19-cv-01234-ABC", "C 19-01234 WHA", "SACV 19-1234"
_KIND = {"civ": "cv", "cv": "cv", "c": "cv", "ca": "cv", "crim": "cr", "cr": "cr", "mc": "mc", "misc": "mc", "md": "md", "mdl": "md", "mj": "mj",
         "ap": "ap", "bk": "bk", "cy": "cv"}
_FEDERAL = re.compile(r"(?:\b(?P<office>\d):)?\b(?P<yy>\d{2}|(?:19|20)\d\d)\s*[-–—. ]?\s*(?P<kind>civ|cv|cy|crim|cr|c|ca|mc|misc|mdl|md|mj|ap|bk)(?![a-z])\.?\s*(?:A\.\s*)?(?:Nos?\.?)?\s*[-–—. ]?\s*(?P<serial>\d{1,6})(?!\d)", re.I)
_FEDERAL_FIRST = re.compile(r"\b(?P<kind>civ|cv|crim|cr|c|ca|mc|misc)(?![a-z])[.\s]*(?:A\.|Action)?\s*(?:Nos?\.?)?\s*[-–—: ]?\s*(?:[A-Z]{1,2}\s*-\s*)?(?:(?P<office>\d):)?(?P<yy>\d{2})\s*[-–—]\s*(?P<serial>\d{1,6})(?!\d)", re.I)
# "318CV00442GPCRBB" (S.D. Cal.), and the Texas courts of appeals: "2-06-383-CV" is "02-06-00383-CV"
_RUN_ON = re.compile(r"\b(?P<office>\d)(?P<yy>\d\d)-?(?P<kind>CV|CR)-?(?P<serial>\d{5})", re.I)
_TEXAS = re.compile(r"\b(\d{1,2})\s*-\s*(\d\d)\s*-\s*(\d{1,5})\s*-\s*(CV|CR)\b", re.I)
_PLAIN = re.compile(r"(?:\b(?P<office>\d):)?\b(?P<yy>\d{2})\s*[-–—]\s*(?P<serial>\d{1,6})(?!\d)")


def docket_keys(text):
    """The keys a docket number is filed under: [(office or '', key)]. "1:19-cv-01234-ABC" -> [("1", "19-cv-1234")].
    A federal number without its kind ("No. 19-1234") gives "19-1234"; any other number is its letters and digits."""
    out = []
    text = re.sub(r"^\W*(?:Nos?\b\.?|Docket|Case)\s*:?\s*", "", text or "", flags=re.I)
    text = re.sub(r"\b([A-Z]{2,4})(CV|CR)\b", r"\2", text)  # "SACV 19-1234", "EDCV"
    text = re.sub(r"(?<![-\d])(\d{1,3}),(\d{3})(?![\d-])", r"\1\2", text)  # Kansas: "106,877"
    text = re.sub(r"-\s+\d{1,2}\s+(?=\d{4,5}\b)", "-", text)  # a line number of the page: "23-CV- 21 00118"
    if texas := _TEXAS.findall(text):
        return list(dict.fromkeys(("", f"{int(a)}-{yy}-{int(n)}-{kind.lower()}") for a, yy, n, kind in texas))
    text = re.sub(r"^\W*[A-Z]{1,4}\s*-\s*(?=\d\d\s*-\s*\d)", "", text)  # a judge's or division's letters: "ADC-17-3343", "H-18-1412"
    text = re.sub(r"\b(?:19|20)(\d\d-\d{1,6})\b(?!-)", r"\1", text)  # "2020-0107"
    text = re.sub(r"(\b\d\d\s*-\s*\d{1,5})V\b", r"\1", text)  # vaccine cases: "18-0660V"
    text = re.sub(r"^\W*(?:C\.?\s?A\.?|CV)?\s*(?:Nos?\.?\s*)?(\d{3,5})-[A-Z]{2,4}\W*$", r"\1", text)  # Delaware: "C.A. No. 7628-VCL"
    rest = text
    for pattern in (_RUN_ON, _FEDERAL, _FEDERAL_FIRST):
        for m in pattern.finditer(rest):
            out.append((m["office"] or "", f"{m['yy'][-2:]}-{_KIND[m['kind'].lower()]}-{int(m['serial'])}"))
        if out:
            return list(dict.fromkeys(out))
    if re.fullmatch(r"\W*(?:\d:)?\d{2}\s*[-–—]\s*\d{1,6}\b(?:\W+(?:\d:)?\d{2}\s*[-–—]\s*\d{1,6}\b|\W+and\b|\W*\([A-Z]{2,4}\)|-[A-Z]{1,3}\b)*\W*", rest, re.I):
        return list(dict.fromkeys((m["office"] or "", f"{m['yy']}-{int(m['serial'])}") for m in _PLAIN.finditer(rest)))
    for part in re.split(r"\s*(?:,|&|\band\b|;)\s*", rest):
        key = re.sub(r"[^A-Z0-9]", "", re.sub(r"\([^)]*\)", "", part.upper()))
        if 3 <= len(key) <= 24 and re.search(r"\d{2}", key):
            out.append(("", key))
    return list(dict.fromkeys(out))


def number_forms(key):
    """The ways a lawsuit's number may be filed: a court that writes "No. 19-1234" may mean 19-cv-1234 or 19-cr-1234."""
    year, _, serial = key.partition("-")
    return [key, *(f"{year}-{kind}-{serial}" for kind in ("cv", "cr", "mc", "md"))] if re.fullmatch(r"\d\d-\d+", key) else [key]


def before_number(before):
    """(name text, docket number) from the words before a database number. The name text still ends with a comma, so
    citations._cited_name reads it as it reads any other citation."""
    text = re.sub(r"\s+", " ", before)
    while True:  # parallel numbers: "No. 19-cv-1234, 2020 U.S. Dist. LEXIS 9876, 2020 WL 1234"
        bare = _CITE_TAIL.sub("", text.rstrip(" ,"))
        if bare == text.rstrip(" ,"):
            break
        text = bare
    text = text.rstrip(" ,")
    # the last "No." that follows a comma or a case name, and nothing after it that looks like another citation
    start = 0
    best = None
    for m in re.finditer(r"(?:^|[,\s(])(?=(?:(?:Civil|Criminal|Civ|Crim|Case|Docket|Dkt|Cause|Index|C\.A|CA|App|Bankr|Adv|Appeal|Consolidated)\b[.\s]*(?:Action|A\.|Proc\.|Case)?\s*)*Nos?\b\.?)", text):
        between = text[best.end():m.start()] if best else ""
        if best is None or text.find(" v. ", best.end()) >= 0 or ";" in between or re.search(r"\([^()]*\b(?:19|20)\d\d\)", between):
            best = m
    m = best
    if not m:
        m = re.search(r",\s*(?=(?:\d:)?\d{2}\s?[- ]\s?(?:Civ|Cr|Crim|CV|C|MC|MD)\b\.?[^;,]{1,40}(?:\([A-Z]{2,4}\)\s*){0,3}$)", text, re.I) \
            or re.search(r",\s*(?=(?:[A-Z]{0,4}CV|C|CIV|Civ\. ?A\.)[ .-]*\d{2}-\d{1,6}[^;,]{0,30}$)", text)
    if not m or len(text) - m.end() > 130 or " v. " in text[m.end():]:
        return text[start:] + ", ", ""
    number = re.sub(r"^.*?\bNos?\b\.?:?\s*", "", text[m.end():]).strip(" ,()")
    if re.search(r"\bWL\s+\d|LEXIS\s+\d", number):  # it belongs to another decision, cited in between
        return text + ", ", ""
    return text[start:m.start()].rstrip(" ,(") + ", ", number[:110]


# Rulings, manuals and reports have Westlaw numbers too. The case named before one is another authority.
_NOT_A_CASE = re.compile(r"\b(?:SSRs?|S\.S\.R\.|Soc(?:ial|\.) Sec(?:urity|\.) Rul(?:ing|\.)?|POMS|HALLEX|Exec(?:utive|\.) Order|Op\. Att[’']y Gen|S\. Rep\.|H\.?R\.? Rep\.|"
                         r"Fed\. Reg\.|Rev\. Rul\.|Treas\. Reg\.|Acquiescence Ruling)[^;()]{0,60}$")


def not_a_case(before):
    """The number that follows is a Social Security ruling's, a report's or a manual's, not a court decision's."""
    return bool(_NOT_A_CASE.search(before[-120:]))


def past_line_number(number, after):
    """(number, how much of `after` it took). Courts that number their lines leave "2025 WL  24 1234567": 24 is the line.
    No number at all when the real one is not there."""
    if int(number) > 28:
        return int(number), 0
    m = re.match(r"\s*(\d{2,8})(?=\s*(?:[,(\[;.)]|at\b|$))", after)
    return (int(m.group(1)), m.end()) if m and int(m.group(1)) > 28 else (None, 0)


def plain_name(name):
    """The name without what stood around it: "46 Baca v. King, 92 F.3d 1031", "State v. Clark, 2nd Dist. Clark", and line
    numbers of the page ("Ramirez v. Baxter Credit 26 Union")."""
    name = re.sub(r"^(?:\d{1,3}\s+(?=[A-Z])|E\.g\.,?\s+)+", "", name)
    name = re.sub(r",\s*\d+\s+[A-Z][^,]*\s\d+.*$", "", name)
    name = re.sub(r",?\s*(?:\b\d{1,2}(?:st|nd|d|rd|th) (?:Dist|App)\b.*|[-–—] ?\d+ ?[-–—])$", "", name)
    return re.sub(r"(?<!No\.)(?<!Nos\.)(?<!Local)(?<!Dist\.)(?<!District)(?<!Union)(?<=[A-Za-z.,&]) (?:[1-9]|1\d|2[0-8]) (?=v\. |& |[A-Z][a-z])", " ", name)


def after_number(after):
    """(court, year, date) from the parenthesis after a database number: "(S.D.N.Y. Jan. 3, 2020)"."""
    m = _AFTER.match(re.sub(r"(?<=[a-z])- (?=[a-z])", "", re.sub(r"\s+", " ", after)))  # "Novem- ber"
    if not m:
        return "", None, ""
    court, year = m.group(1).strip(" ,"), int(m.group(2))
    d = _DATE.search(court)
    date = f"{year}-{_MONTHS[d.group(1)[:3].lower()]:02d}-{int(d.group(2)):02d}" if d else ""
    return clean_court(court[:d.start()] if d else court), year, date


_TAIL = re.compile(r"[\s,]*\b(?:(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\b\.?[\s\d,]*|(?:filed|decided|delivered|entered|issued|dated|slip op)\b.*|\d[\d\s,/-]*)$", re.I)


def clean_court(text):
    """The court alone: no line number of the page ("E.D. 17 Cal."), no rest of a date ("S.D.N.Y. July 13, 20")."""
    text = re.sub(r"(?<=[A-Za-z.]) \d{1,2} (?=[A-Z])", " ", text.strip(" ,"))
    while text != (shorter := _TAIL.sub("", text).strip(" ,")):
        text = shorter
    return text


def court_key(text):
    """"S.D.N.Y." and "S. D. N. Y." -> "sdny"."""
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def page_key(text):
    """A page or number as the directory files it: 456 for "456" and "00456", "200123-U" for "200123-U"."""
    text = str(text).strip().upper()
    return int(text) if text.isdigit() else text


# ---- the lookup file

LOOKUP = """
SELECT c.id AS id, c.name AS name, k.cite AS court, c.decided AS decided, c.graph AS graph, e.seen AS seen
FROM series s JOIN entries e ON e.series = s.id JOIN cases c ON c.id = e."case" LEFT JOIN courts k ON k.id = c.court
WHERE s.name = :series AND e.vol = :vol AND e.page = :page ORDER BY e.seen DESC, c.id
"""


LAWSUITS = """
SELECT DISTINCT k.key AS court_id, k.cite AS court, s.number AS number, s.office AS office, s.name AS name, s.filed AS filed
FROM written w JOIN courts k ON k.id = w.court JOIN suits s ON s.court = w.court
WHERE w.text = :court AND s.number IN (SELECT value FROM json_each(:numbers)) ORDER BY k.key, s.number, s.office, s.name LIMIT 200
"""


class Directory:
    """The lookup file, opened read-only. A missing file answers nothing, and Redline then says it cannot check."""

    def __init__(self, path=None):
        self.path = Path(path or os.getenv("REDLINE_DIRECTORY") or DEFAULT)
        self._local = threading.local()
        self.has_lawsuits = (self.path / "lawsuits.sqlite").exists()
        self.series = (frozenset(r["name"] for r in self._rows("citations", "SELECT name FROM series"))
                       if (self.path / "citations.sqlite").exists() else frozenset())

    def _rows(self, name, query, params=()):
        db = getattr(self._local, name, None)
        if db is None:
            db = sqlite3.connect(f"{(self.path / name).resolve().as_uri()}.sqlite?mode=ro&immutable=1", uri=True)
            db.row_factory = sqlite3.Row
            setattr(self._local, name, db)
        return [dict(r) for r in db.execute(query, params)]

    def about(self):
        """How many citations, cases and lawsuits the directory holds, or None."""
        if not self.series:
            return None
        meta = {r["key"]: r["value"] for r in self._rows("citations", "SELECT key, value FROM meta")}
        found = {"citations": int(meta["entries"]), "cases": int(meta["cases"]), "release": meta["release"]}
        if self.has_lawsuits:
            found["lawsuits"] = next((int(r["value"]) for r in self._rows("lawsuits", "SELECT value FROM meta WHERE key = 'lawsuits'")), None)
        return found

    def at(self, reporter, vol, page):
        """The cases at a citation."""
        if reporter not in self.series or vol is None or not page:
            return []
        params = {"series": reporter, "vol": vol, "page": page_key(page)}
        rows = self._rows("citations", LOOKUP, params)
        log_query(LOOKUP, params, rows)
        return rows

    @staticmethod
    def lawsuit_params(court, docket):
        return {"court": court_key(court), "numbers": json.dumps(sorted({x for _, k in docket_keys(docket)[:4] for x in number_forms(k)}))}

    def lawsuits(self, court, docket):
        """The lawsuits with this docket number in the court a brief names ("S.D.N.Y."). A division's number, when both
        give one, must match: 1:19-cv-1234 and 2:19-cv-1234 are two lawsuits."""
        keys = docket_keys(docket)[:4]
        if not self.has_lawsuits or not keys or not court:
            return []
        params = self.lawsuit_params(court, docket)
        rows = self._rows("lawsuits", LAWSUITS, params)
        log_query(LAWSUITS, params, rows)
        offices = {o for o, _ in keys if o}
        return [r for r in rows if not offices or not r["office"] or r["office"] in offices]


@lru_cache(maxsize=2)
def directory(path=None):
    return Directory(path)
