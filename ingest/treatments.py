"""Which cases did a later court overrule, abrogate or disapprove? Read from what opinions themselves say.

Judges record it when they cite: "Conley v. Gibson, 355 U.S. 41 (1957), abrogated by Bell Atl. Corp. v. Twombly, 550 U.S.
544 (2007)". And the overruling court says it outright: "We overrule Griffin v. State, 533 So.2d 444 (Miss. 1988)". This
script reads every volume of the Caselaw Access Project for both, and keeps a sentence only when

- the case overruled is one Redline verifies, by name, volume and page;
- the overruling case is named, is not older, and its court could overrule the other (its own court, a higher court
  of the same State, a circuit over its district courts, the Supreme Court over anyone);
- at least two opinions say it, when the case is the Supreme Court's, unless the Supreme Court says it itself;
- it is a statement, not a wish: "should be overruled" and "until we overrule" are left out, and so are dissents that
  announce an overruling.

"In part" and "on other grounds" are kept apart from an outright overruling, always with the court's words.

    python -m ingest.treatments scan WORK     read every volume (about 90 minutes, resumes where it stopped)
    python -m ingest.treatments find WORK     take the sentences apart (about 40 minutes on two cores)
    python -m ingest.treatments tie WORK      check both cases against the store, write data/treatments.json.gz

`tie` needs the store with every reporter: REDLINE_STORE=data/redline-us-all.sqlite. `tie WORK volumes.txt out.json.gz`
leaves the listed volumes unread, for a test on opinions the data was not built from.

The Caselaw Access Project ends around 2019. For overrulings since then, the same sentences are read in CourtListener's opinions:

    python -m ingest.treatments scan-recent WORK   read CourtListener's opinions (55 GB as a stream, about 3 hours on 4 cores)
    python -m ingest.treatments find WORK          the same step as above
    python -m ingest.treatments recent WORK        add what they say to data/treatments.json.gz

Then the Supreme Court cases in Congress's own table of overruled decisions that no opinion was read to call overruled:

    python -m ingest.treatments congress           add data/congress_overruled.tsv to data/treatments.json.gz

`recent` only adds: overrulings from RECENT on, by a case it can cite, and older ones by a verified case of cases that are not on the
list at all. One opinion in 20 (attest.held_out) is not used, and
`recent` prints how many of the cases overruled in those the finished list knows.
"""
import bz2
import concurrent.futures as cf
import csv
import gzip
import io
import json
import re
import sys
import time
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from ingest import bulk
from ingest.attest import held_out
from ingest.courtlistener import RAW, _get as _fetch, _size, to_text, url
from redline.citations import extract

OUT = Path(__file__).resolve().parents[1] / "data" / "treatments.json.gz"
CAP = "https://static.case.law"
LONGEST = 430   # characters of a court's sentence kept
PER_CASE = 4    # overrulings kept for one case
RECENT = 2019   # CourtListener's opinions are read for overrulings from this year on

# Said by a court, checked by hand, and wrong or disputed: (case, the case said to have overruled it).
MISTAKEN = {
    ("US:383:301", "US:570:529"),   # South Carolina v. Katzenbach: Shelby County struck a later coverage formula
    ("US:395:752", "US:564:229"),   # Chimel v. California: Davis v. United States is about the exclusionary rule
    ("US:395:752", "US:556:332"),   # and Arizona v. Gant applied Chimel; it was Belton that it limited
    ("US:463:277", "US:501:957"),   # Solem v. Helm: only two justices in Harmelin would have overruled it
    ("US:443:307", "US:513:298"),   # Jackson v. Virginia: Schlup v. Delo set a different test for a different claim
    ("US:453:454", "US:564:229"),   # New York v. Belton: limited by Arizona v. Gant, as Davis v. United States recounts
    ("US:422:332", "US:432:173"),   # Hicks v. Miranda: Mandel v. Bradley explained its rule on summary affirmances
    ("US:409:205", "US:562:170"),   # Trafficante: Thompson v. North American Stainless declined to extend its dictum
    ("US:555:122", "US:576:591"),   # Chambers v. United States: Johnson overruled James and Sykes
}

# ---- scan: the passages that speak of overruling -------------------------------------------------------------------
_SAYS = re.compile(r"[Oo]verrul|OVERRUL|[Aa]brogat|ABROGAT|[Dd]isapprov|[Ss]uperseded by|no longer good law")
_WORDS = (b"verrul", b"VERRUL", b"brogat", b"BROGAT", b"isapprov", b"uperseded by", b"o longer good law")
_CITE = re.compile(r"\b\d{1,4} [A-Z][A-Za-z0-9.' ]{0,24}?\.?,? ?\d{1,5}\b")


def _get(url):
    for wait in (1, 2, 4, 8, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "redline"}), timeout=120) as r:
                return r.read()
        except OSError:
            if wait is None:
                raise
            time.sleep(wait)


def passages(text):
    """The stretches of an opinion around each word of overruling that also hold a citation."""
    spans = []
    for m in _SAYS.finditer(text):
        a, b = max(0, m.start() - 450), min(len(text), m.end() + 350)
        if spans and a <= spans[-1][1]:
            spans[-1][1] = b
        else:
            spans.append([a, b])
    return [text[a:b] for a, b in spans if _CITE.search(text[a:b])]


def _scan_one(job):
    slug, folder, out = job
    book, keep = zipfile.ZipFile(io.BytesIO(_get(f"{CAP}/{slug}/{folder}.zip"))), []
    for name in book.namelist():
        if not re.search(r"(?:^|/)json/[^/]+\.json$", name):
            continue
        raw = book.read(name)
        if not any(w in raw for w in _WORDS):
            continue
        case = json.loads(raw)
        said = [[o.get("type"), p] for o in (case.get("casebody") or {}).get("opinions") or []
                for p in passages(" ".join((o.get("text") or "").split()))]
        if said:
            keep.append({"id": case.get("id"), "name": case.get("name_abbreviation"), "date": case.get("decision_date"),
                         "cites": [c["cite"] for c in case.get("citations", [])],
                         "court": (case.get("court") or {}).get("name_abbreviation"),
                         "at": f"{slug}~{folder}~{Path(name).stem}", "p": said})
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(keep, ensure_ascii=False).encode(), 5))
    tmp.rename(out)


def _all(jobs, work, workers):
    failed = []
    with cf.ProcessPoolExecutor(workers) as pool:
        for n, (job, run) in enumerate([(j, pool.submit(work, j)) for j in jobs], 1):
            try:
                run.result()
            except Exception as e:  # noqa: BLE001 - one bad volume must not stop the other 40,000
                failed.append(f"{job[:2]}: {e}")
            if n % 1000 == 0:
                print(n, "of", len(jobs), flush=True)
    print(f"{len(jobs) - len(failed)} done, {len(failed)} failed", *failed[:5], sep="\n  ")


def scan(work):
    raw = work / "raw"
    raw.mkdir(parents=True, exist_ok=True)
    volumes = {(v["reporter_slug"], v["volume_folder"]) for v in json.loads(_get(f"{CAP}/VolumesMetadata.json"))
               if v.get("reporter_slug") and v.get("volume_folder")}
    jobs = [(s, f, raw / f"{s}~{f}.gz") for s, f in sorted(volumes)]
    _all([j for j in jobs if not j[2].exists()], _scan_one, 4)


_NEW_YEAR = re.compile(r"\b20(?:19|2\d)\b")
_TEXTS = ("plain_text", "html_with_citations", "html_lawbox", "xml_harvard", "html_columbia", "html", "html_anon_2020")   # the first that is not empty
_TABLES = {}


def _about(clusters):
    """{cluster: (name, date)} and {cluster: its citations}, for these cases of CourtListener."""
    if not _TABLES:
        names, cites = {}, defaultdict(list)
        with gzip.open(RAW / "clusters.tsv.gz", "rt", encoding="utf-8") as f:
            for line in f:
                c = line.rstrip("\n").split("\t")
                if c[0] in clusters:
                    names[c[0]] = (c[2] or c[3] or c[4], c[1])
        with bz2.open(next(RAW.glob("citations-*.csv.bz2")), "rt", encoding="utf-8") as f:
            for r in csv.DictReader(f, doublequote=False, escapechar="\\"):
                if r["cluster_id"] in clusters:
                    cites[r["cluster_id"]].append(f"{r['volume']} {r['reporter']} {r['page']}")
        _TABLES.update(names=names, cites=cites)
    return _TABLES["names"], _TABLES["cites"]


def _scan_stretch(job):
    link, start, total, header, out = job
    at, keep = {name: i for i, name in enumerate(header)}, []
    for r in bulk.rows(bulk.stretch(link, start, total)):
        if len(r) != len(header) or not r[0].isdigit():
            continue
        text = next((r[at[c]] for c in _TEXTS if r[at[c]].strip()), "")
        if not _NEW_YEAR.search(text) or not _SAYS.search(text):
            continue
        said = passages(" ".join((text if r[at["plain_text"]].strip() else to_text(text)).split()))
        if said:
            keep.append({"at": r[at["cluster_id"]], "name": "", "date": "", "cites": [], "court": "", "p": [[r[at["type"]], p] for p in said]})
    tmp = out.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(keep, ensure_ascii=False).encode(), 5))
    tmp.rename(out)


def scan_recent(work):
    raw, link = work / "raw", url("opinions")
    raw.mkdir(parents=True, exist_ok=True)
    total = _size(link)
    header = bz2.BZ2Decompressor().decompress(_fetch(link, 0, (1 << 20) - 1)).split(b"\n", 1)[0].decode().split(",")
    jobs = [(link, start, total, header, raw / f"courtlistener~{n:05d}.gz") for n, start in enumerate(range(0, total, bulk.STRETCH))]
    _all([j for j in jobs if not j[4].exists()], _scan_stretch, 4)


# ---- find: who overruled whom, sentence by sentence ----------------------------------------------------------------
_VERB = r"overruled|abrogated|disapproved(?: of)?"
_GROUND = (r"(?:on|as to) (?:an)?(?:other|different|unrelated|separate|alternative|alternate) (?:grounds?|points?|issues?|matters?)"
           r"|on (?:grounds?|points?|issues?) not (?:relevant|pertinent|at issue|material)(?: here| to this case)?")
# After a citation: "overruled in part on other grounds by". "In 'part" and "in pari" are how a scan can read "in part".
_HISTORY = re.compile(
    rf"\b(?P<neg>not |never )?(?P<verb>{_VERB})"
    rf"(?P<q>(?:,? (?:in [’'‘]?(?:part|pari|fart)|in (?:relevant|pertinent) part|{_GROUND}|sub silentio|sub nom\.|implicitly|effectively|expressly))*)"
    r",? ?(?P<how>(?:as )?(?:stated|recognized|noted|explained|discussed) (?:in|by)|by|in)\b"
    r"(?P<q2> [’'‘]?(?:part|pari|fart)\b[^A-Z(]{0,60}?(?:by|in)?)?", re.I)
# What may stand between a citation and "overruled by": parallel pages, parentheses, "cert. denied", earlier history.
_FILL = re.compile(
    r"\([^()]*(?:\([^()]*\)[^()]*)*\)|\[[^\]]*\]|\b(?:n|nn|at|and|cert|denied|per curiam|en banc|supra|expressly|implicitly|"
    r"partially|impliedly|effectively|p|pp|fn|footnote|dictum|overruled|abrogated|in part|on other grounds|hereinafter|rev|ed|"
    r"Ct|App|partly|dism|ref)\b\.?|[\d\s.,*¶§–—\-:&'’]")
_NOW = r"now|hereby|therefore|thus|expressly|specifically|accordingly|also|explicitly|today|likewise"
_WE = re.compile(rf"\b[Ww]e(?:,? (?:{_NOW}|must|do|further|similarly|consequently|and do|here)\b,?)* "
                 r"(?P<verb>overrule|abrogate|disapprove(?: of)?)\b")
_IS = re.compile(rf"^(?P<gap>[^;“\"]{{0,90}}?)\b(?P<be>is|are|was|were|must be)(?: (?:{_NOW}))* "
                 r"(?P<verb>overruled|abrogated|disapproved)\b(?P<rest>[^.;]{0,160})")
_TOLD = re.compile(r"\b(?:is|are|was|were|be)\b[^.;]{0,40}(?:overruled|abrogated|disapproved)")
# Between "we overrule" and the case, only words like these: "our prior decision in".
_GAP = re.compile(
    r"^[\s,(\[]*(?:(?:the|our|this|that|both|its|own|parts?|portion|of|in|those|these|courts?|court[’']s|Courts?|Court[’']s|"
    r"Appeals?|Appellate|District|Circuit|Division|Department|prior|earlier|previous|previously|decisions?|holdings?|opinions?|"
    r"cases?|precedent|language|dicta|dictum|statement|reasoning|rule|standard|test|syllabus|point|paragraph|announced|"
    r"established|articulated|expressed|adopted|set forth|stated|made|as|to|the extent|panel|contrary|such|First|Second|Third|"
    r"Fourth|Fifth|Sixth|decided|made in|from|v|\d+|expressly|explicitly|on|and)\b[\s,.’'()\[\]“\"-]*)*$")
# "Until we overrule", "the State asks that we overrule": nothing has been overruled yet.
_NOT_YET = re.compile(
    r"\b(?:unless|until|if|whether|ask(?:s|ed|ing)?|urg(?:e|es|ed|ing)|suggest(?:s|ed)?|request(?:s|ed)?|that|before|when|should|"
    r"requires?|would|not|never|nor|argues?|contends?|invit\w+|propos\w+|cannot|could|might|may|lest|were)\b[^.;]{0,25}$", re.I)
_DOUBT = re.compile(r"\b(?:whether|if|that|unless|until|think|believe)\b[^.;]{0,30}$", re.I)
_PART = re.compile(r"to the extent|insofar|in so far|so far as|in ?part|only as|inconsistent with|in conflict|contrary to|"
                   r"on (?:this|that) (?:point|issue)", re.I)
_EARLIER = re.compile(r",\s*\d+\s+[A-Z][\w.' ]*\s\d+")   # a "name" that is still an earlier citation
_KEEP = ("also", "text", "volume", "reporter", "page", "page_text", "pin", "year", "court", "name", "short_name", "short",
         "parties", "span")


def _slim(cite):
    return {k: cite.get(k) for k in _KEEP}


def _only_filler(text):
    return not _FILL.sub("", text).strip()


def _start(text, name, at):
    """Where a citation's name begins, given where its volume number does."""
    i = text.rfind(name[:15], 0, at)
    return i if i >= 0 and at - i < 200 else at


class _Passage:
    def __init__(self, text):
        self.text = text
        self.cites = [c for c in extract(text) if c["volume"] and c["page"]]
        self.full = [c for c in self.cites if not c.get("short")]

    def group(self, j):
        """The citation that ends at `j` with its parallels before it: "270 Kan. 804, 19 P.3d 80" is one case."""
        k = j
        while k > 0 and (not self.full[k]["name"] or _EARLIER.search(self.full[k]["name"])) and _only_filler(
                self.text[self.full[k - 1]["span"][1]:self.full[k]["span"][0]]):
            k -= 1
        return self.full[k:j + 1] if self.full[k]["name"] else []

    def next_case(self, at):
        """The case named right after `at`, with its parallels; None when a sentence ends in between."""
        after = [c for c in self.cites if c["span"][0] >= at]
        if not after:
            return None
        first = after[0]
        gap = self.text[at:first["span"][0]]
        named = gap.find((first["name"] or "#")[:12])
        if len(gap) > 200 or re.search(r"[a-z]{3}[.;] ", gap[:named] if named >= 0 else gap):
            return None
        if first.get("short"):
            return first
        run = [first]
        for c in after[1:4]:
            another = c["name"] and c["name"] != first["name"] and not _EARLIER.search(c["name"])
            if c.get("short") or another or not _only_filler(self.text[run[-1]["span"][1]:c["span"][0]]):
                break
            run.append(c)
        return {**first, "also": [_slim(c) for c in run[1:]]}

    def histories(self):
        """X, 1 F.3d 2 (5th Cir. 1993), overruled on other grounds by Y, 3 F.3d 4 (5th Cir. 1994)"""
        t = self.text
        for m in _HISTORY.finditer(t):
            before = [c for c in self.full if c["span"][1] <= m.start()]
            if m["neg"] or not before or not _only_filler(t[before[-1]["span"][1]:m.start()]):
                continue
            of = self.group(len(before) - 1)
            if not of:
                continue
            by = self.next_case(m.end())
            if by and _ENDED.search(t[m.end():by["span"][0]]):
                continue
            end = by["span"][1] if by else m.end() + 90
            close = t.find(")", end) + 1
            yield {"form": "history", "verb": m["verb"].lower(), "how": m["how"].lower(), "of": of, "by": by,
                   "q": ((m["q"] or "") + (m["q2"] or "")).strip(" ,").lower(), "bytext": t[m.end():end],
                   "said": t[_start(t, of[0]["name"], of[0]["span"][0]):close if by and 0 < close - end < 61 else end]}

    def announced(self):
        """We overrule our decision in X, 1 F.3d 2 (5th Cir. 1993), to the extent it holds otherwise."""
        t = self.text
        for m in _WE.finditer(t):
            c = next((c for c in self.full if c["span"][0] >= m.end()), None)
            if not c or not c["name"]:
                continue
            i = t.rfind(c["name"][:12], m.end(), c["span"][0])
            if not 0 <= i - m.end() <= 110 or not _GAP.match(t[m.end():i]) \
                    or _NOT_YET.search(t[max(0, m.start() - 60):m.start()]):
                continue
            stop = re.search(r"(?:[a-z]{2}|[\])])\.(?= [A-Z]|$)", t[c["span"][1]:])
            end = c["span"][1] + (stop.end() if stop else 80)
            part = _PART.search(t[m.start():end]) or re.search(r"(?:to the extent|insofar)[^.;]*$", t[max(0, m.start() - 160):m.start()],
                                                                re.I)
            if "must" in m.group(0) and re.search(r"\bif\b|\bin order\b|\bbefore\b", t[m.end():end]):
                continue   # "we must overrule Bailies v. Des Moines if they are to prevail"
            yield {"form": "we", "verb": m["verb"].lower(), "q": "in part" if part else "", "how": "here", "of": [c], "by": None,
                   "said": t[self._sentence(m.start()):end]}

    def _sentence(self, at):
        """Where the sentence around `at` begins, when it begins close by."""
        start = [m.end() for m in re.finditer(r"[a-z)\]”]\.[”\"]? (?=[A-Z])", self.text[max(0, at - 160):at])]
        return max(0, at - 160) + start[-1] if start else at

    def declared(self):
        """X, 1 F.3d 2 (5th Cir. 1993), is overruled. / was overruled by Y, 3 F.3d 4."""
        t = self.text
        for j, c in enumerate(self.full):
            end = c["span"][1]
            m = _IS.match(t[end:self.full[j + 1]["span"][0] if j + 1 < len(self.full) else len(t)])
            if not m or not _only_filler(m["gap"]):
                continue
            of = self.group(j)
            if not of:
                continue
            start = _start(t, of[0]["name"], of[0]["span"][0])
            if _DOUBT.search(t[max(0, start - 60):start]):
                continue
            ground = re.search(_GROUND + r"|on (?:precisely )?th(?:ese|is) grounds?", m["rest"], re.I)
            q = " ".join(x for x in ("in part" if _PART.search(m["rest"]) else "", ground.group(0) if ground else "") if x)
            another = re.search(r"\b(?:by|in)\b", m["rest"])
            by, stop = None, end + m.end() + 1
            if another:
                by = self.next_case(end + m.start("rest") + another.end())
                if by and not by["name"]:
                    by = None
                if by:
                    stop = max(stop, by["span"][1] + 25)
            elsewhere = m["be"] in ("was", "were") or another and not _PART.search(m["rest"][:another.start()])
            yield {"form": "is", "verb": m["verb"].lower(), "q": q, "how": "by" if by else "then" if elsewhere else "here",
                   "of": of, "by": by, "said": t[start:stop]}


# The foot of a page, in the middle of a sentence: "abrogated by -12- Bluegrass Trust", "116 A.3d -6- J-S25024-25 1103".
_FOOTER = re.compile(r"\s-\s?\d{1,3}\s?-(?:\s+J-[A-Z]\d+-\d\d)?(?=\s)")
_LINE_NUMBER = re.compile(r"(?<=\bother )\d{1,2} (?=(?:grounds?|points?|issues?)\b)|(?<=\bon )\d{1,2} (?=other (?:grounds?|points?|issues?)\b)")


# "abrogated by Wells-Yates, ¶ 55; People v. Castillo, 2022 COA 20": Castillo is the next citation, not the overruling case.
_ENDED = re.compile(r"[;¶“]|\)\. ")


def finds(opinion):
    """Every statement in one opinion's passages that a case was overruled, abrogated or disapproved."""
    for kind, text in opinion["p"]:
        text = _LINE_NUMBER.sub("", _FOOTER.sub("", text))
        if not (_HISTORY.search(text) or _WE.search(text) or _TOLD.search(text)):
            continue   # reading the citations is the slow part
        p = _Passage(text)
        told = list(p.histories())
        if not re.search(r"dissent|concur|counsel", kind or "", re.I):
            told += list(p.announced()) + list(p.declared())
        for f in told:
            yield {**f, "of": [_slim(c) for c in f["of"]], "by": f["by"] and _slim(f["by"]), "type": kind,
                   "src": [opinion["at"], opinion["name"], opinion["cites"], opinion["court"], opinion["date"]]}


def _find_one(job):
    raw, _, out = job
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps([f for o in json.loads(gzip.decompress(raw.read_bytes())) for f in finds(o)],
                              ensure_ascii=False), encoding="utf-8")
    tmp.rename(out)


def find(work):
    (work / "found").mkdir(exist_ok=True)
    jobs = [(f, "", work / "found" / (f.name[:-3] + ".json")) for f in sorted((work / "raw").glob("*.gz"))]
    _all([j for j in jobs if not j[2].exists()], _find_one, 2)


# ---- tie: both cases checked, one row per overruling ---------------------------------------------------------------
_STATE = re.compile(
    r"^(?:Tex|Cal|N\.Y|Fla|Ill|Ohio|Pa|Mich|N\.J|Ga|Va|N\.C|Mass|Wash|Ind|Mo|Tenn|Wis|Md|Minn|Colo|Ala|S\.C|La|Ky|Or|Okla|Conn|"
    r"Iowa|Miss|Ark|Kan|Utah|Nev|N\.M|W\. ?Va|Neb|Idaho|Haw|Me|N\.H|R\.I|Mont|Del|S\.D|N\.D|Alaska|Vt|Wyo|Ariz|D\.C|P\.R|Guam)\b")
_TRIAL = re.compile(r"[NSEWMC]\.D\. ?[A-Z]|^D\. ?[A-Z]|Bankr|B\.A\.P|Fed\. Cl|Cl\. Ct|Int'l|C\.I\.T|T\.C|Tax|D\.C")
_FEDERAL = re.compile(r"Cir\.|[NSEWMC]\.D\. ?[A-Z]|^D\. ?(?!C\.$)[A-Z]|Bankr|Fed\. Cl|T\.C")
_UNDER_FED_CIR = re.compile(r"Ct\. Cl|C\.C\.P\.A|CCPA|Vet\.|Fed\. Cl|Cl\. Ct|C\.I\.T|[NSEWMC]\.D|^D\. ")
_MONTH = re.compile(r"(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)\w*\.? *\d*.*$")
_BY_LAW = re.compile(r"statute|recogni[sz]ed|stated in|noted in|superseded|\bact\b|amend|legislat|constitutional")


def _court(name):
    name = _MONTH.sub("", name or "").strip().replace("2nd", "2d").replace("3rd", "3d")
    return re.sub(r"(?<=\w)\.(?=[A-Z][a-z])", ". ", name).strip(" ,")


def _state(court):
    m = not _FEDERAL.search(court) and _STATE.match(court)   # "N.D. Cal." is not North Dakota
    return re.sub(r"\W", "", m.group(0)) if m else None


def _rank(court, year):
    """2 for a State's highest court, 1 for the court of appeals below it, 0 for a trial court."""
    if not re.search(r"[A-Za-z]", _STATE.sub("", court)):
        return 2
    if re.search(r"Err", court) or re.match(r"(?:Tex|Okla)\. Crim", court) or (court == "Ky. Ct. App." and year < 1976):
        return 2
    return 1 if re.search(r"App|Super|Commw|Gen\. Term", court) and not re.search(r"^Del\.", court) else 0


def _unpublished_over_published(by, of):
    """An unpublished opinion does not bind, so it cannot undo a published one."""
    return bool(re.search(r"\bF\. ?App|\bFed\. ?App", by or "") and re.match(r"F(?:2d|3d|4th):", of))


def could_overrule(by, of):
    """Could the court of `by` overrule the court of `of`? None when a court is not known."""
    if _unpublished_over_published(by.get("cite"), of["id"]):
        return False
    b, o = _court(by["court"]), _court(of["court"])
    if b == "U.S." or (by["id"] or "").startswith("US:"):
        return True
    if o == "U.S." or of["id"].startswith("US:"):
        return False
    if not b or not o:
        return None
    if b == o:
        return True
    if _FEDERAL.search(b):
        if b == "11th Cir." and o == "5th Cir.":   # Bonner v. City of Prichard: the old Fifth Circuit's cases bind it
            return of["year"] <= 1981
        if b == "Fed. Cir.":
            return bool(_UNDER_FED_CIR.search(o))
        return "Cir." in b and (o.startswith("B.A.P") or "Cir." not in o and bool(_TRIAL.search(o)))
    if not _state(b) or not _state(o):
        # A State's highest court on its own law, read earlier by a federal court.
        if not _state(b):
            return None
        return "Cty." in o or _rank(b, by["year"]) == 2 and bool("Cir." in o or _TRIAL.search(o))
    return _state(b) == _state(o) and _rank(b, by["year"]) >= _rank(o, of["year"])


def _between(f):
    """The words from "overruled by" to the overruling case's name."""
    if not f["by"] or not f.get("bytext"):
        return ""
    named = f["bytext"].find((f["by"]["name"] or "#")[:12])
    if named < 0:   # named in short, "by statute on other grounds, Whyte, 928 F.3d at 1331": up to its citation
        named = f["bytext"].find(f["by"]["text"])
    return f["bytext"][:max(0, named)].lower()


def kind_of(f):
    """(verb, "" for outright | "part" | "other" for on other grounds)"""
    verb = next(v for v in ("disapproved", "abrogated", "overruled") if f["verb"][:6] == v[:6])
    q, more = f["q"], _between(f)
    if re.search(r"(?:other|different|unrelated).*ground|(?:other|different|unrelated|separate) (?:parts?|respects?)\b|(?:ir|non-?|not )relevant part", more):
        q += " on other grounds"
    elif re.search(r"\bpar[ti]\b|to the extent", more):
        q += " part"
    if re.search(r"ground|point|issue|matter", q):
        return verb, "other"
    return verb, "part" if re.search(r"part|pari|fart", q) else ""


def only_recognised(f):
    """ "Abrogated by statute, as recognized in Z": Z reports it, Z did not do it."""
    if re.match(r"as |stated|recog|noted|expl|disc", f["how"]):
        return True
    # "overruled in part by Hohenshelt, at p. 349, and Williams, 86 Cal.App.5th 1054": a case named in short did it.
    return bool(_BY_LAW.search(_between(f)) or re.search(r"(?:\bsupra\b|\bat pp?\. ?\d+)(?!\W*$)", _between(f)))


def _key(c):
    return json.dumps([c["text"], c["name"], c["year"], c["court"]])


def _itself(f):
    """The opinion a statement stands in, as citations to look up."""
    _, name, cites, _, date = f["src"]
    return [{**found[0], "court": ""} for c in cites[:3] if (found := [
        x for x in extract(f"{name}, {c} ({date[:4]})") if x["page"]])]


class _Lookup:
    """Citations checked against the store, once each."""

    def __init__(self, path):
        from redline.store import Store
        self.path, self.store = path, Store()
        self.seen = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}

    def __call__(self, cite):
        from redline.verify import verify
        if cite["reporter"] in ("WL", "LEXIS"):
            return None
        if cite.get("short"):
            return self.short(cite)
        key = _key(cite)
        if key not in self.seen:
            # here "also" lists the parallel citations of an overruling case; to verify it is a case's other name
            v = verify(self.store, {k: x for k, x in cite.items() if k != "also" or not isinstance(x, list)})
            self.seen[key] = [v["verdict"], v.get("case") and {k: v["case"][k] for k in ("id", "name", "cite", "court", "year")}]
        verdict, case = self.seen[key]
        return case if verdict == "VERIFIED" else None

    def short(self, cite):
        """ "Killinger, 542 F.3d at 784": the case of that name in the volume, when page 784 is in it and no other fits."""
        from redline.verify import _named_in_volume_pages, page_map, reporter_prefixes
        word, prefix = (cite["short_name"] or "").lower().strip(), reporter_prefixes(self.store).get(cite["reporter"])
        if not cite["pin"] or len(word) < 4 or not prefix or not isinstance(cite["volume"], int):
            return None
        key = f"{prefix}:{cite['volume']}"
        at = f"{key} at {cite['pin']} {word}"
        if at not in self.seen:
            fits = {c["cite"] for c in _named_in_volume_pages(self.store, key, word)
                    if c["first_page"] <= cite["pin"] <= (c["last_page"] or 0)}
            case = next((c for c in page_map(self.store, key, cite["pin"])["on"] if c["cite"] in fits), None) if len(fits) == 1 else None
            self.seen[at] = ["VERIFIED", {k: case[k] for k in ("id", "name", "cite", "court", "year")}] if case else ["", None]
        return self.seen[at][1]

    def first(self, cites):
        return next((case for c in cites if (case := self(c))), None)

    def save(self):
        self.path.write_text(json.dumps(self.seen, ensure_ascii=False), encoding="utf-8")


def _overruler(f, look):
    """The case that did the overruling; without an id when it is newer than the store or outside it."""
    if f["how"] == "here":
        return look.first(_itself(f)) or {"id": None, "name": f["src"][1], "cite": (f["src"][2] or [""])[0], "court": "",
                                          "year": int(f["src"][4][:4])}
    b = f["by"]
    if not b:
        return None
    also = b.get("also") or []
    case = look.first([b] + [{**c, "name": c["name"] or b["name"]} for c in also] + also)
    if case:
        return case
    year = b["year"] or next((c["year"] for c in also if c["year"]), None)
    if not year and re.fullmatch(r"(?:19|20)\d\d", str(b["volume"])):   # 2014 CO 67
        year = int(b["volume"])
    if b.get("short") or not b["name"] or not year or len(b["name"]) > 90 or look.seen.get(_key(b), [""])[0] == "FABRICATED" \
            or _EARLIER.search(b["name"]) or re.search(r",? \d+ \d*$", b["name"]) \
            or not re.search(r" v\. |In re|Ex parte|Matter of|State|Estate", b["name"]):
        return None
    name = re.sub(r",?\s*[—–-]+\s*U\. ?S\.?.*$", "", b["name"])   # "Jones v. Bock, — U.S. —" before a page was printed
    court = "U.S." if b["reporter"] in ("U.S.", "S. Ct.", "S.Ct.", "L. Ed.", "L.Ed.", "L. Ed. 2d", "L.Ed.2d") else b["court"]
    return {"id": None, "name": name, "cite": b["text"], "court": court, "year": year}


def shorten(said):
    said = re.sub(r"\s+([,.;)])", r"\1", " ".join(said.split()))
    if len(said) <= LONGEST:
        return said
    words = list(_SAYS.finditer(said))
    at = next((m.start() for m in reversed(words) if m.start() < len(said) - 20), 0)
    return said[:90].rsplit(" ", 1)[0] + " … " + said[max(90, at - 60):at + 240].split(" ", 1)[-1]


def row(statements):
    """One overruling from all the opinions that state it: how most of them put it, and one of their sentences.
    The overruling court's own announcement, when it was read, decides."""
    own = [s for s in statements if s["here"]]
    opinions = {s["src"][0]: s for s in statements}
    kinds = Counter(s["kind"] for s in opinions.values())
    verbs = Counter(s["verb"] for s in opinions.values())
    if own:
        verb, kind = own[0]["verb"], own[0]["kind"]
    else:
        verb = max((v for v in verbs if v != "disapproved" or len(verbs) == 1), key=verbs.get)
        kind = "" if kinds[""] * 2 >= len(opinions) else "part" if kinds["part"] >= kinds["other"] else "other"
    fit = [s for s in own or statements if (s["verb"], s["kind"]) == (verb, kind)] \
        or [s for s in statements if s["kind"] == kind] or statements
    best = min(fit, key=lambda s: (not s["src"][2], abs(len(s["said"]) - 160) > 150, -int(s["src"][4][:3]), abs(len(s["said"]) - 160), s["src"][0]))
    by, (_, name, cites, _, date) = best["by"], best["src"]
    return [by["id"], by["name"], by["cite"], by["year"], by["court"], verb, kind, len(opinions), shorten(best["said"]),
            name, (cites or [""])[0], int(date[:4])]


_PLAIN = re.compile(r"\b(?:United States|State|People|Commonwealth|City|County|Town|Estate|Marriage|In re|In the Matter|Matter|Interest|"
                    r"Ex parte|ex rel|The|Pers|Personal|Restraint|of|v|U\.? ?S)\b\.?", re.I)


def _same(name, year):
    """Equal for one case written two ways. "United States v." and the like are passed over: Gomez and Lopez are two cases."""
    letters = "".join(c for c in _PLAIN.sub("", name).lower() if c.isalpha())
    return letters[:12] or name.lower(), year


# Series that ended before RECENT. A court that prints "142 U.S. 2111 (2022)" or "261 A.2d 381 (Pa. 2021)" has mistyped it.
_ENDED_SERIES = re.compile(r"(?:F|A|P|S\. ?W|N\. ?E|So|F\. ?Supp)\. ?2d")


def _mistyped(cite, year):
    m = re.match(r"(\d+) (.+?) \d+$", cite)
    return bool(m) and year >= RECENT and (bool(_ENDED_SERIES.fullmatch(m[2])) or m[2] == "U.S." and int(m[1]) < 585)


def _joined(overrulings):
    """One entry for a case cited both as 601 U.S. 346 and as 144 S. Ct. 967: same name, same year."""
    groups = defaultdict(list)
    for statements in overrulings.values():
        groups[_same(statements[0]["by"]["name"], statements[0]["by"]["year"])].append(statements)
    out = {}
    for group in groups.values():
        by = max(group, key=lambda s: ((s[0]["by"]["id"] or "").startswith("US:"), bool(s[0]["by"]["id"]), len(s)))[0]["by"]
        out[by["id"] or by["cite"]] = [{**s, "by": by} for statements in group for s in statements]
    return out


# "Floyd v. State, 2024 WL 4757855" names no court, but it is a State's, which cannot overrule a federal one.
_STATE_CASE = re.compile(r"^(?:State|People|Commonwealth)(?: of [\w ]+)? v\.|v\. (?:State|Commonwealth)$")


def gather(statements, look):
    """{overruled case id: rows}, and why the other statements were left out."""
    cases, why = defaultdict(lambda: defaultdict(list)), Counter()
    for f in statements:
        of = look.first(f["of"])
        if not of:
            why["the overruled case is not verified"] += 1
            continue
        if only_recognised(f):
            why["only reports a change made elsewhere"] += 1
            continue
        by = _overruler(f, look)
        if not by:
            why["the overruling case is not clear"] += 1
        elif by["id"] == of["id"]:
            why["both are the same case"] += 1
        elif not of["year"] <= by["year"] <= int(f["src"][4][:4]) + 1:
            why["the years do not fit"] += 1
        elif could_overrule(by, of) is False or not by["id"] and _STATE_CASE.search(by["name"]) and re.match(r"F(?:2d|3d|4th|Supp)", of["id"]):
            why["that court could not overrule it"] += 1
        elif (of["id"], by["id"]) in MISTAKEN:
            why["checked by hand and wrong"] += 1
        else:
            verb, kind = kind_of(f)
            cases[of["id"]][by["id"] or by["cite"]].append(
                {"by": by, "verb": verb, "kind": kind, "here": f["how"] == "here", "said": f["said"], "src": f["src"]})
            why["kept"] += 1
    out = {}
    for case_id, overrulings in sorted(cases.items()):
        overrulings = _joined(overrulings)
        if case_id.startswith("US:"):   # one court's slip about a Supreme Court case would reach thousands of briefs
            overrulings = {k: s for k, s in overrulings.items()
                           if len({x["src"][0] for x in s}) > 1 or s[0]["src"][3] == "U.S."}
            if not overrulings:
                why["one opinion alone on a Supreme Court case"] += 1
                continue
        rows = [row(s) for s in overrulings.values()]
        out[case_id] = sorted(rows, key=_order)[:PER_CASE]
    return out, why


def _order(r):
    """Outright before in part, disapproved last, then the one most opinions report."""
    return r[5] == "disapproved", bool(r[6]), -r[7], r[2]


def tie(work, without=None, out_file=OUT):
    """`without`: a file of volumes ("f3d~543", one a line) to leave unread, to test on opinions the data was not built from."""
    held_out = set(Path(without).read_text().split()) if without else set()
    look = _Lookup(work / "seen.json")
    files = [p for p in sorted((work / "found").glob("*.json")) if p.stem not in held_out]
    out, why = gather((f for p in files for f in json.loads(p.read_text(encoding="utf-8"))), look)
    look.save()
    Path(out_file).write_bytes(gzip.compress(json.dumps(out, ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
    print(f"{len(out):,} cases from {len(files):,} volumes, {Path(out_file).stat().st_size >> 10:,} KB")
    print(Counter((rows[0][5], rows[0][6]) for rows in out.values()).most_common())
    print(why.most_common())


def _recent(work):
    """{is the overruling older than RECENT: (statements for the list, statements of the opinions held out)}, each statement with
    its opinion's name, date and citations."""
    said = [f for p in sorted((work / "found").glob("courtlistener~*.json")) for f in json.loads(p.read_text(encoding="utf-8"))
            if f["form"] != "is" or f["by"]]   # "Smith v. Jones, 190 A.3d 782, are overruled": its exceptions
    names, cites = _about({f["src"][0] for f in said})
    out = {False: ([], []), True: ([], [])}
    for f in said:
        cluster = f["src"][0]
        if cluster not in names:
            continue
        (name, date), printed = names[cluster], cites.get(cluster, [])
        by = f["by"] and f["by"]["year"] or 9999
        if by >= RECENT and date[:4] < str(RECENT):
            continue
        court = "U.S." if any(re.match(r"\d+ (?:U\.S\.|S\. Ct\.) \d", c) for c in printed) else ""
        out[by < RECENT][held_out(cluster)].append({**f, "src": [f"courtlistener~{cluster}", name, printed, court, date]})
    return out


def recent(work, out_file=OUT):
    def since(cases):
        rows = {k: [r for r in rs if r[1] and r[2] and r[3] >= RECENT and not _mistyped(r[2], r[3])] for k, rs in cases.items()}
        return {k: rs for k, rs in rows.items() if rs}

    def older(cases):   # the store has nearly every case of those years, so an overruling case it does not know is a misreading
        rows = {k: [r for r in rs if r[0] and r[1] and r[2] and r[3] < RECENT] for k, rs in cases.items()}
        return {k: rs for k, rs in rows.items() if rs}

    look, data = _Lookup(work / "seen.json"), json.loads(gzip.decompress(OUT.read_bytes()))
    said = _recent(work)
    (use, test), (use_old, test_old) = said[False], said[True]
    data = {k: kept for k, rs in data.items() if (kept := [r for r in rs if not _unpublished_over_published(r[2], k)])}
    (new, why), (known, _) = gather(use, look), gather(test, look)
    (old, why_old), (known_old, _) = gather(use_old, look), gather(test_old, look)
    look.save()
    before, added, known, known_old = set(data), 0, since(known), older(known_old)
    for case_id, rows in since(new).items():
        have = data.get(case_id, [])
        rows = [r for r in rows if all((r[0] or r[2]) not in (h[0], h[2]) and _same(r[1], r[3]) != _same(h[1], h[3]) for h in have)]
        if rows:
            data[case_id] = sorted(have + rows, key=_order)[:max(PER_CASE, len(have))]
            added += 1
    old = {k: rows for k, rows in older(old).items() if k not in data}
    data.update(old)
    Path(out_file).write_bytes(gzip.compress(json.dumps(dict(sorted(data.items())), ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
    print(f"{added:,} cases with an overruling since {RECENT} added; {len(data):,} cases, {Path(out_file).stat().st_size >> 10:,} KB")
    print(why.most_common())
    print(f"held out: {len(known)} cases overruled since {RECENT}; on the list before {len(before & set(known))}, now {len(set(data) & set(known))}")
    print(f"{len(old):,} cases with an older overruling added", why_old.most_common())
    print(f"held out: {len(known_old)} cases overruled before {RECENT}; on the list before {len(before & set(known_old))}, now {len(set(data) & set(known_old))}")
    (work / "held-out.json").write_text(json.dumps({k: rows for k, rows in known.items() if k not in data}, ensure_ascii=False, indent=1), encoding="utf-8")


CONGRESS = OUT.with_name("congress_overruled.tsv")
TABLE = "Table of Supreme Court Decisions Overruled by Subsequent Decisions, Congressional Research Service"


def congress(out_file=OUT):
    """Add what Congress's table lists and neither the store nor the opinions say. No court is quoted: the row names the table."""
    from redline.status import overrulings_of
    from redline.verify import verify
    look = _Lookup(Path("/nonexistent"))

    def case(name, cite, year):
        (c,) = extract(f"{name}, {cite} ({year}).")
        v = verify(look.store, c)
        return v["case"] if v["verdict"] == "VERIFIED" else None

    data, listed, unknown, added = json.loads(gzip.decompress(OUT.read_bytes())), 0, 0, set()
    for line in CONGRESS.read_text(encoding="utf-8").splitlines()[1:]:
        name, cite, year, part, by_name, by_cite, by_year = line.split("\t")
        listed += 1
        of = case(name, cite, year)
        by = case(by_name, by_cite, by_year) or {"id": None, "name": by_name, "cite": by_cite, "year": int(by_year)}
        if not of or of["id"] == by["id"]:
            unknown += 1
        elif of["id"] in added or not any(o.get("verb") != "disapproved" for o in overrulings_of(look.store, of["id"])):
            added.add(of["id"])
            row = [by["id"], by["name"], by["cite"], by["year"], "U.S.", "overruled", part, 1, "", TABLE, "", 2024]
            data[of["id"]] = sorted(data.get(of["id"], []) + [row], key=_order)
    Path(out_file).write_bytes(gzip.compress(json.dumps(dict(sorted(data.items())), ensure_ascii=False, separators=(",", ":")).encode(), 9, mtime=0))
    print(f"{listed} on the table, {unknown} that Redline does not verify, {len(added)} cases added; {len(data):,} cases")


if __name__ == "__main__":
    if sys.argv[1] == "congress":
        congress(*sys.argv[2:])
    else:
        {"scan": scan, "find": find, "tie": tie, "scan-recent": scan_recent, "recent": recent}[sys.argv[1]](Path(sys.argv[2]), *sys.argv[3:])
