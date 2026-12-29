"""Find case citations in a brief and read what each one claims: volume, reporter, page,
pin cite, year, court and case name.

eyecite (Free Law Project) finds the citations. Names, years and courts are read from the text
around each citation, because in a string of citations eyecite can attach one citation's year to
another.
"""
import logging
import re
import unicodedata
from difflib import SequenceMatcher

from eyecite import get_citations
from eyecite.models import FullCaseCitation, ShortCaseCitation

from .directory import after_number, before_number
from .reporters import phantom_series

logging.getLogger("eyecite").setLevel(logging.ERROR)  # "Unknown overlap case" notices on string cites

# Reporters Redline holds in full: what eyecite calls them -> how the store keys them.
COVERED = {"U.S.": "US", "F.3d": "F3d", "F.2d": "F2d"}
# Parallel reporters for Supreme Court cases, looked up through (:Citation) nodes.
PARALLEL = {"S. Ct.": "S.Ct.", "L. Ed.": "L.Ed.", "L. Ed. 2d": "L.Ed. 2d"}
# Reporter series that began after Redline's data ends: year is when the series started.
# A citation to one of these is UNVERIFIABLE with reason_code "after_coverage".
NEWER_SERIES = {"F.4th": 2021}

_YEAR = re.compile(r"^[\s,]*(?:at\s+)?[\d\s,\-–—n.]*\(([^()]*?)\b(1[6-9]\d\d|20\d\d)\)")
_STOP = {"v", "vs", "the", "of", "and", "in", "re", "ex", "rel", "inc", "co", "corp", "ltd", "llc", "et",
         "al", "a", "an", "for", "on", "to", "at", "by", "us", "u", "s", "united", "states", "america",
         "company", "corporation", "see", "also", "cf", "eg", "e", "g", "but", "compare", "with", "accord",
         "citing", "quoting", "id", "supra", "ibid", "dist", "llp", "plc", "na", "n", "ass", "assn",
         # English words that open sentences and clauses, never a party's name
         "if", "when", "while", "because", "although", "though", "since", "unless", "until", "after",
         "before", "where", "whether", "then", "thus", "here", "there", "this", "that", "these", "those",
         "under", "following", "test", "contra", "or", "nor", "so", "yet", "however", "moreover", "finally",
         "first", "second", "third", "like", "unlike", "as", "from", "into", "with", "without", "per"}


_JOINERS = {"of", "the", "&", "ex", "rel.", "rel", "de", "la", "for", "in", "re"}
_SIGNALS = {"see", "also", "cf", "accord", "compare", "but", "in", "under", "following", "citing", "quoting", "and"}


_ABBREVIATIONS = {"inc", "co", "corp", "ltd", "llc", "bd", "educ", "elec", "dep't", "dept", "ass'n", "assn", "nat'l",
                  "natl", "dist", "univ", "comm'n", "commn", "comm'r", "gen", "admin", "sec'y", "int'l", "intern",
                  "mfg", "mut", "ins", "fed", "gov't", "govt", "auth", "transp", "envtl", "env't", "hosp", "med",
                  "ctr", "cnty", "twp", "sch", "indus", "pub", "serv", "servs", "sys", "tel", "bros", "assocs",
                  "cal", "fla", "tex", "ill", "mich", "mass", "penn", "pa", "wash", "jr", "sr", "st", "mt", "ft",
                  "no", "ex", "rel", "al", "am", "s", "n", "e", "w", "r", "ry", "r.r", "l.p", "p.c", "p.a", "atty",
                  "att'y", "gen.", "emps", "emp", "prot", "res", "def", "agric", "comm", "coal", "found", "dev",
                  "mgmt", "prods", "props", "sav", "fin", "invs", "techs", "tech", "cmty", "ref", "reg'l",
                  "condo", "assoc", "assocs", "intern", "int'l", "pharm", "pharms", "indus", "mktg", "litig", "soc",
                  "servs", "chem", "elecs", "enters", "grp", "hldgs", "holdings", "info", "ins", "lab", "labs",
                  "mem", "mgt", "nw", "ne", "sw", "se", "prop", "prot", "reins", "rest", "ret", "sch", "sols",
                  "telecomms", "transp", "u", "util", "utils", "v", "dep’t", "ass’n", "nat’l", "int’l", "gov’t",
                  "comm’n", "sec’y", "att’y", "reg’l", "envtl", "fid", "guar", "inv", "invs", "liab", "mfrs", "pac",
                  "petro", "pub", "res", "sys", "tr", "twp", "univ", "vill", "brd", "comms", "cos", "dists"}


_SENTENCE_ENDERS = {"act", "acts", "code", "amendment", "amendments", "constitution", "clause", "rule", "rules",
                    "court", "courts", "circuit", "congress", "statute", "statutes", "regulation", "regulations",
                    "section", "title", "chapter", "article", "order", "opinion", "decision", "claim", "claims",
                    "evidence", "law", "laws", "treaty", "convention", "agency", "government", "states", "state",
                    "commission", "board", "secretary", "district", "jury", "trial", "here", "there", "it"}


def _abbreviation(word):
    """A word ending in a period that is a legal abbreviation ("Balt.", "Mach.", "Elec.") rather than the end
    of a sentence. Capitalized words are taken as abbreviations unless they usually end sentences ("Act.");
    missing a sentence end only makes name matching more lenient, never stricter."""
    core = word.rstrip(".").strip("(\"'*")
    if core.lower() in _ABBREVIATIONS or len(core) <= 2 or "." in core:
        return True
    return core[:1].isupper() and core.lower() not in _SENTENCE_ENDERS


def _fold(text):
    """Drop accents and undo the commonest OCR swaps: "Muñiz" -> "muniz", "Cornejo" ~ "Camejo"."""
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return text.lower().replace("rn", "m").replace("ri", "n")  # "Cornejo"/"Camejo", "Marin"/"Mann"


def name_tokens(text):
    text = re.sub(r"\b([A-Za-z])\.(?=[A-Za-z]\b)", r"\1", text)  # "J.J." -> "JJ."
    words = re.findall(r"[a-z0-9]+", _fold(text).replace("'", "").replace("’", ""))
    return [w for w in words if w not in _STOP and not w.isdigit() and len(w) > 1]


def _abbreviates(short, long):
    """'natl' / 'national', 'commr' / 'commissioner', 'assn' / 'association': same first letter, and the
    short form's letters appear in order in the long word."""
    if len(short) < 3 or short[0] != long[0] or len(short) < 0.3 * len(long):
        return False
    # An abbreviation keeps the word's first two letters ("natl", "assn", "corp") or, when longer, its last
    # letter ("mgmt", "cnty"): a short first name is not an abbreviation of a surname ("amy" / "abernathy").
    # (that second kind drops vowels: "bnan", an OCR reading of "Brian", is no abbreviation of "Brannigan")
    if short[:2] != long[:2] and not (len(short) >= 4 and short[-1] == long[-1] and not re.search("[aeiou]", short[1:])):
        return False
    it = iter(long)
    return all(ch in it for ch in short)


def _same_word(c, a):
    if c == a:
        return True
    short, long = sorted((c, a), key=len)
    if _abbreviates(short, long):
        return True
    if len(c) >= 5 and len(c) == len(a) and c[1:] == a[1:]:
        return True  # an OCR'd first letter: Kasalo / Rasalo
    # spelling and OCR variants keep the first letter: Mazzarella/Marzzarella, Guernsey/Gurnsey
    return len(c) >= 4 and len(a) >= 4 and c[0] == a[0] and SequenceMatcher(None, c, a).ratio() >= 0.8


def comparable(name):
    return bool(name_tokens(name))


_TRAIL_YEAR = re.compile(r",\s*(?:1[7-9]\d\d|20\d\d)\.?\s*$")
_TRAIL_COURT = re.compile(
    r",\s*(?:"
    r"(?:\d{1,2}\s*Cir\.?|D\.?\s*C\.?\s*Cir\.?|Fed\.?\s*Cir\.?|C\.?\s*C\.?\s*A\.?(?:\s*\d{1,2})?|C\.?\s*A\.?\s*\d{1,2})"
    r"|Ct\.?\s*Cl\.?"
    r"|C\.?\s*C\.?(?:\s*[NSEW]\.?\s*D\.?)?(?:\s*[A-Z][a-z.]{1,10}\.?)?"
    r"|[NSEW]\.?\s*D\.?(?:\s*[A-Z][a-z.]{0,10}\.?)+"
    r"|D\.?\s*(?:C\.?\s*)?[A-Z][a-z]{1,10}\.?"
    r")(?:\s*(?:1[7-9]\d\d|20\d\d))?\.?\s*$"
)
_JUNK_SIGNAL = re.compile(r"\b(?:In|See|Also|Compare|Accord|Cf|Under|Following|Citing|Quoting|Contra|But)\b\.?\s+(?=[A-Z])", re.I)


def _strip_court_tail(name):
    """Strip trailing court/year groups from an old-style case name ('Smith v. U.S., 5 Cir. 1960')."""
    out = (name or "").strip(" ,.")
    while True:
        nxt = _TRAIL_YEAR.sub("", out)
        nxt = _TRAIL_COURT.sub("", nxt)
        nxt = nxt.strip(" ,")
        if nxt == out:
            return out
        out = nxt


def _strip_leading_junk(name):
    """If text before ' v. ' has a sentence break or intro word ('In', 'See', 'Compare') before a
    capitalised party, keep from that party on."""
    m_v = re.search(r"\s+v\.?\s+", name or "")
    if not m_v:
        return name
    head, rest = name[:m_v.start()], name[m_v.start():]
    # 0. A colon or an opening quote ends what came before: "Plaintiff's Sur-Reply: 'Parker" -> "Parker"
    # (a quote only at the start of a word: never the apostrophe in "O'Brien" or "McDonald's")
    marks = [m.end() for m in re.finditer(r":\s|(?:^|\s)['‘“\"]", head)]
    if marks and head[marks[-1]:].strip(" '‘“\"")[:1].isupper():
        head = head[marks[-1]:].strip(" '‘“\"")
    # 1. Sentence break before "v.": "... opinion. United States" or "... 1990. United States" or ". ."
    tokens = head.split(" ")
    for i in range(len(tokens) - 1, 0, -1):
        prev = tokens[i - 1]
        if prev.endswith(".") and tokens[i][:1].isupper():
            core = prev.rstrip(".")
            if core.isdigit() or not _abbreviation(prev):
                head = " ".join(tokens[i:])
                break
    # 2. Intro word ("In", "See", "Compare", ...) followed by a capitalised party
    sigs = list(_JUNK_SIGNAL.finditer(head))
    if sigs:
        head = head[sigs[-1].end():]
    return (head + rest).strip(" ,.")


# Agencies whose short name is not the initials of what the data calls them.
_AGENCIES = {"va": ("veterans", "affairs"), "usda": ("agriculture",)}

# Agencies in court so often that sharing one says little: "Smith v. EPA" is not every case against the EPA.
_LITIGANTS = {"atf", "bia", "blm", "bop", "cftc", "cia", "cms", "cpsc", "dea", "dhs", "dod", "doe", "doi", "doj", "dol",
              "dot", "eeoc", "epa", "faa", "fbi", "fcc", "fda", "fdic", "fec", "fema", "ferc", "fhwa", "flra", "fmc",
              "fpc", "ftc", "gsa", "hhs", "hud", "icc", "ins", "irs", "itc", "mspb", "msha", "nhtsa", "nlrb",
              "nmfs", "nrc", "ntsb", "opm", "osha", "pto", "sba", "sec", "ssa", "stb", "tsa", "tva", "usda", "usps", "va"}


def _agencies(cited):
    """The agencies a cited name gives as capitals: "Smith v. EPA", "Smith v. E.P.A."."""
    capitals = re.findall(r"\b[A-Z]{2,5}\b", re.sub(r"\b([A-Z])\.(?=[A-Z]\b)", r"\1", cited or ""))
    return {w.lower() for w in capitals} & _LITIGANTS


def _agency_acronym(word, plain):
    """"DOJ" for "Department of Justice": initials that count "of", which most acronyms leave out. `plain` is the
    real name, folded. One agency is a party to hundreds of cases, so this never identifies a case on its own."""
    if word in _AGENCIES:
        return all(_fold(w) in plain for w in _AGENCIES[word])
    if len(word) < 3 or not word.isalpha():
        return False
    return any(word in "".join(w[0] for w in re.findall(r"[a-z]+", side) if w not in {"the", "and", "for", "in", "on"})
               for side in re.split(r"\bv\b", plain))


# Bluebook abbreviations too short, or too unlike the word, to be matched letter by letter.
_SHORT_FORMS = [(re.compile(r"\bR\. ?Rs?\."), "Railroad"), (re.compile(r"\bRys?\."), "Railway"), (re.compile(r"\bAm\."), "American")]


def _spelled_out(name):
    """"Am. R.R." -> "Am. American R.R. Railroad": the short form stays, as it may be how the data has it."""
    for short, word in _SHORT_FORMS:
        name = short.sub(lambda m: f"{m.group(0)} {word}", name)
    return name


def _initials(plain):
    return "".join(w[0] for w in re.findall(r"[a-z]+", plain)
                   if w not in {"of", "the", "and", "v", "for", "in", "on", "ex", "rel", "a", "an"})


def names_agree(cited, actual, common=frozenset()):
    """True unless the cited name and the real name share nothing that identifies a case.

    Lenient on purpose: abbreviations ("Nat'l"), acronyms ("NRDC"), short forms ("Chevron"), spelling and
    OCR variants all count as agreement. A word found in many case names (`common`: "Fire", "Bank",
    "Smith") is weak evidence on its own: two of them must match, so "Parker v. Blauvelt Volunteer
    Fire Co." does not match "Mount Vernon Fire Insurance".
    """
    cited_clean = _spelled_out(_strip_leading_junk(_strip_court_tail(cited)))
    cited_t, actual_t = name_tokens(cited_clean), name_tokens(actual)
    if not cited_t or not actual_t:
        return True  # nothing to compare
    cited_joined = [cited_t[i] + cited_t[i + 1] for i in range(len(cited_t) - 1)]
    actual_joined = {actual_t[i] + actual_t[i + 1] for i in range(len(actual_t) - 1)}
    actual_set = set(actual_t)
    plain = re.sub(r"['’]", "", _fold(actual))  # "Ass'n" -> "assn"
    initials = _initials(plain)
    matched = [c for c in cited_t if any(_same_word(c, a) for a in actual_t)
               or c in actual_joined
               or (len(c) >= 3 and c.isalpha() and c in initials)]
    joined_hits = [j for j in cited_joined if j in actual_set]
    weak = common | _agencies(cited_clean)
    if any(c not in weak for c in matched + joined_hits):
        return True  # a distinctive word in common: "Varghese", "Chevron", "NRDC"
    matched += [c for c in cited_t if c not in matched and _agency_acronym(c, plain)]
    # Only common words, or an agency, match. Then each party named in the citation must match something:
    # "Smith v. EPA" is not "Ohio v. EPA", "Daly v. City of New York" is not every New York case whose caption says "City of New York", and "United States v.
    # Smith" is not "United States v. Jones".
    hits = set(matched) | set(joined_hits)
    # (a parallel cite read into the name is no party: "Hartford Fire Ins. Co. v. United States, 31 CIT -, -")
    parties = re.split(r",\s*\d+\s+[A-Z]", cited_clean)[0]
    sides = [name_tokens(x) for x in re.split(r"\s+v\.?\s+", parties) if x.strip()]
    if len(sides) == 2 and all(sides) and not all(any(t in hits or any(t in j for j in joined_hits) for t in side)
                                                   for side in sides):
        return False
    # Enough common words still identify the case ("City of Chicago v. Morales");
    # one alone does not ("Parker v. Blauvelt Volunteer Fire Co." vs "Mount Vernon Fire Insurance").
    effective_cited = max(1, len(set(cited_t)) - len(joined_hits))
    return len(set(matched) | set(joined_hits)) >= min(2, effective_cited)


def shares_agency(cited, actual):
    """The cited name and the real one have an agency in common ("Smith v. EPA", "Ohio v. Environmental Protection
    Agency"), whatever the other party is."""
    plain = re.sub(r"['’]", "", _fold(actual))
    initials = [_initials(side) for side in re.split(r"\bv\b", plain)]
    return any(re.search(rf"\b{w}\b", plain) or any(w in i for i in initials) or _agency_acronym(w, plain)
               for w in _agencies(cited))


_CAPTION = re.compile(r"\b(?:In re|Ex parte|In the Matter of|Matter of|ex rel\.)", re.I)


def is_caption(name):
    """"In re Lupron Mktg. Litig." or "United States ex rel. Newell": the data names such cases by their
    parties, so a mismatch in name proves nothing."""
    return bool(_CAPTION.search(name or ""))


def _cited_name(text, cite, start):
    """The words before the citation, back to the previous citation boundary."""
    window = text[max(0, start - 160):start].replace("*", "").replace("_", " ")
    # A short parenthetical inside a party's name is not a boundary: "Standard Oil Co. (Indiana) v. ...",
    # "United States v. Jick (USA) Industries Corp." (no digits, so never a court-and-year parenthetical).
    window = re.sub(r"\s\([A-Z][A-Za-z.]{1,20}\)(?=\s+(?:v\.|[A-Z]))", "", window)
    cut = max(window.rfind(";"), window.rfind(")"), window.rfind("("), window.rfind("\n"))
    window = window[cut + 1:] if cut >= 0 else window
    if not re.search(r",[\s*_]*$", window):
        return ""  # "...established in BMW v. Gore. 312 F.3d 998": the name belongs to another sentence
    window = re.sub(r"\s+", " ", window).strip(" ,.")
    joined = list(re.finditer(r"\d[\d\-–]*\)?,?\s+(?:and|or)\s+", window))
    if joined:  # "Brown, 334 F.3d 1161, and United States v. Turner": the name starts after "and"
        window = window[joined[-1].end():]
    at = max(window.rfind(" v. "), window.rfind(" v "))
    if at < 0:
        m = re.search(r"\b(?:In re|Ex parte|Matter of|In the Matter of)\s.*$", window)
        return m.group(0)[-140:] if m else ""  # prose, not a case name
    if re.search(r"\.\s+\.|\d+\.\s+[A-Z][a-z]{2,}", window[at:]):
        return ""  # sentence break after "v.": that "v." belonged to an earlier citation
    # Walk back from "v." over the plaintiff's name: capitalised words and the small words inside names.
    left, kept = window[:at].split(" "), []
    for word in reversed(left):
        bare = word.strip(",.;:()\"'")
        if word.rstrip(",").endswith(".") and not _abbreviation(word.rstrip(",")) and kept:
            break  # "...the Clean Water Act. Southwestern Elec. Power Co. v. EPA": the sentence ended
        if bare and (bare[0].isupper() or bare[0].isdigit() or bare.lower() in _JOINERS) and len(kept) < 8:
            kept.append(word)
        else:
            break
    while kept and kept[-1].strip(",.").lower() in _JOINERS | _SIGNALS:
        kept.pop()  # a name does not start with "of" or "See"
    raw = (" ".join(reversed(kept)) + window[at:])[-140:].strip(" ,.")
    return _strip_leading_junk(_strip_court_tail(raw))


_SHORT_NAME = re.compile(r"([A-Z][\w.'’&\- ]{1,60}?)[\s*_]*,\s*$")
_LEADING_SIGNALS = re.compile(r"^(?:(?:see|also|cf|accord|e\.g|but|compare|contra)[.,]?\s+)+", re.I)


def _short_name(text, start):
    """The short case name right before a citation: "Fowler, 344 F.3d at 1211" -> "Fowler"."""
    window = re.sub(r"\s+", " ", text[max(0, start - 80):start])
    window = window.replace("*", "").replace("_", "")
    m = _SHORT_NAME.search(window)
    if not m:
        return ""
    name = m.group(1).strip()
    # "Village of Barrington, Illinois, 636 F.3d at 659": take the segment before the last comma too
    before = window[:m.start()].rstrip()
    if before.endswith(","):
        prev = re.search(r"([A-Z][\w.'’&\- ]{1,60}?)\s*,$", before)
        if prev and not _LEADING_SIGNALS.fullmatch(prev.group(1) + " ") and not prev.group(1).endswith("."):
            name = f"{prev.group(1).strip()}, {name}"
    name = _LEADING_SIGNALS.sub("", name).strip(" ,")
    words = name.split(" ")  # keep only the last sentence: "States may not execute them. Atkins" -> "Atkins"
    for i in range(len(words) - 1, 0, -1):
        # a sentence ends on a lowercase word ("them."); "ARW Expl. Corp." is one name
        if words[i - 1].endswith(".") and words[i - 1][:1].islower() and words[i][:1].isupper():
            name = " ".join(words[i:])
            break
    if " v. " in name or len(re.sub(r"[^A-Za-z]", "", name)) < 4 or not name[:1].isupper():
        return ""
    if any(w.isalpha() and w.islower() and w not in _JOINERS for w in name.replace(",", " ").split()):
        return ""  # prose, not a name: "the Federal Circuit affirmed, 148 F.3d 1343"
    if name.split()[0].lower() in {"id", "ibid", "supra", "the", "this", "that", "in", "as", "under", "and", "we",
                                   "our", "it", "they", "he", "she", "its", "their", "his", "her", "court"}:
        return ""
    return name


# Services that give each decision a number, not a page: courts write the docket number between it and the name.
_DATABASE = re.compile(r"^WL$|LEXIS$")
_AFTER_LINE_NUMBER = re.compile(r"\s+(\d{2,5})(?=\s*[,(\[;])(?!\s*,?\s*\d+\s+[A-Z])(?:\s*,\s*(\d{1,5})\b)?")


def extract(text):
    """Every case citation in `text`, in order: full citations and short forms that name a volume
    ("Fowler, 344 F.3d at 1211"). "Id." and "supra" are skipped: they carry no volume or page."""
    found = []
    if not text or not text.strip():
        return found  # eyecite raises on empty input
    flat = re.sub(r"\s", " ", text)  # same length, so spans still point into the original text
    for c in get_citations(flat):
        short = isinstance(c, ShortCaseCitation)
        if not isinstance(c, FullCaseCitation) and not short:
            continue
        start, end = c.span()
        reporter = c.corrected_reporter() or c.groups.get("reporter", "")
        after = flat[end:end + 80]
        m = _YEAR.match(after)
        if m and (re.search(r"\d{3,}", m.group(1)) or re.search(r"U\.\s?S\.|S\.\s?Ct|L\.\s?Ed|\bat\b|\bNos?\.", m.group(1))
                  or m.group(1).rstrip().endswith("-")):
            m = None  # "(citing Graham, 490 U.S. at 395, 109 S.Ct. 1865)": 1865 is a page, not a year
        year = int(m.group(2)) if m else None
        court = m.group(1).strip(" ,") if m else ""
        pin = c.metadata.pin_cite or ""
        pin_page = int(re.match(r"\D*(\d+)", pin).group(1)) if re.match(r"\D*(\d+)", pin) else None
        page, matched = c.groups.get("page") or "", c.matched_text()
        moved = _AFTER_LINE_NUMBER.match(after) if not short and page.isdigit() and int(page) <= 28 else None
        if moved:  # "140 S. Ct.  23 1721, 1723": 23 is a line number of pleading paper, 1721 the page
            matched, page = matched[:matched.rfind(page)].rstrip() + " " + moved.group(1), moved.group(1)
            end += moved.end()
            pin = moved.group(2) or ""
            pin_page = int(pin) if pin else None
        name, docket = "" if short else _cited_name(flat, c, start), ""
        if not short and _DATABASE.search(reporter):  # "Doe v. Roe, No. 19-cv-1234 (ABC), 2020 WL 1234567, at *3 (S.D.N.Y. Jan. 3, 2020)"
            before, docket = before_number(flat[max(0, start - 300):start])
            name = _cited_name(before, None, len(before)) or name
            place, decided, _ = after_number(after + flat[end + 80:end + 170])
            court, year = place or court, decided or year
        found.append({
            "text": matched,
            "span": [start, end],
            "volume": int(c.groups["volume"]) if str(c.groups.get("volume", "")).isdigit() else None,
            "reporter": reporter,
            "page": int(page) if page.isdigit() else None,
            "page_text": page,
            "pin": pin_page,
            "year": year,
            "court": court,
            "name": name,
            "docket": docket,
            "short_name": _short_name(flat, start),
            "short": short,
            # eyecite's reading of the parties; used only to be more lenient when matching names
            # (joined with "v." so names_agree can ask that each party match, as for the name Redline read)
            "parties": "" if short else " v. ".join(x for x in (c.metadata.plaintiff, c.metadata.defendant) if x),
        })
    taken = [tuple(f["span"]) for f in found]
    for p in phantom_series(flat, taken):
        m = _YEAR.match(flat[p["span"][1]:p["span"][1] + 80])
        p.update({"page_text": str(p["page"]), "pin": None, "year": int(m.group(2)) if m else None,
                  "court": m.group(1).strip(" ,") if m else "", "name": _cited_name(flat, None, p["span"][0]), "parties": "",
                  "short_name": "", "short": False, "docket": ""})
        found.append(p)
    found.sort(key=lambda c: c["span"][0])
    return found
