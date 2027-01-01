"""Find case citations in a brief and read what each one claims: volume, reporter, page,
pin cite, year, court and case name.

eyecite (Free Law Project) finds the citations. Names, years and courts are read from the text
around each citation, because in a string of citations eyecite can attach one citation's year to
another.
"""
import functools
import logging
import re
from functools import lru_cache
import unicodedata
from bisect import bisect_left
from difflib import SequenceMatcher

import eyecite.helpers
from eyecite import get_citations
from eyecite.models import FullCaseCitation, ShortCaseCitation

from .directory import after_number, before_number, not_a_case, past_line_number, plain_name
from .reporters import phantom_series, unpunctuated

# eyecite compares the words in a citation's parentheses with every court it knows, each time. A brief names the same few
# courts over and over, so the answer is kept: this was four fifths of the time a check took.
if not hasattr(eyecite.helpers.get_court_by_paren, "cache_info"):
    eyecite.helpers.get_court_by_paren = functools.lru_cache(maxsize=2048)(eyecite.helpers.get_court_by_paren)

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


@lru_cache(maxsize=65536)
def _fold(text):
    """Drop accents and undo the commonest OCR swaps: "Muñiz" -> "muniz", "Cornejo" ~ "Camejo"."""
    text = re.sub("[‐-―−]", "-", text).replace("fñ", "ffi")  # "Al–Moayad" typed with a dash is "Al-Moayad"
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return text.lower().replace("rn", "m").replace("ri", "n")  # "Cornejo"/"Camejo", "Marin"/"Mann"


@lru_cache(maxsize=65536)
def name_tokens(text):
    text = re.sub(r"(?<![A-Za-z])([A-Z])_+", r"\1.", text or "")  # "I_L_ v. State": the child's initials
    text = re.sub(r"\bA\.? ?T\.? & T\b", "AT&T", text)
    text = re.sub(r"(?<=[A-Z])&(?=[A-Z]\b)", "", text)  # "PG&E" is "PGE", the initials of "Pacific Gas & Electric"
    text = re.sub(r"(?<=\b[A-Z]\.) ?& ?(?=[A-Z]\.)", " ", text)  # "A. T. & S. F. Ry." is "ATSF Ry."
    text = re.sub(r"\b(?!v\b)([A-Za-z])\.(?:(?=[A-Za-z]\b)|\s(?=(?!v\b)[A-Za-z](?:\.|$)))", r"\1", text)  # "J.J." and "J. J." -> "JJ."
    words = re.findall(r"[a-z0-9]+", _fold(text).replace("'", "").replace("’", ""))
    return tuple(w for w in words if w not in _STOP and not w.isdigit() and len(w) > 1)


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


@lru_cache(maxsize=65536)
def _same_word(c, a):
    if c == a or {c, a} == {"railroad", "railway"}:
        return True
    short, long = sorted((c, a), key=len)
    if _abbreviates(short, long):
        return True
    if len(c) >= 5 and len(c) == len(a) and c[1:] == a[1:]:
        return True  # an OCR'd first letter: Kasalo / Rasalo
    # spelling and OCR variants keep the first letter: Mazzarella/Marzzarella, Guernsey/Gurnsey
    return len(c) >= 4 and len(a) >= 4 and c[0] == a[0] and SequenceMatcher(None, c, a).ratio() >= 0.8


def comparable(name):
    return bool(name_tokens(name)) or bool(re.search(r"\sv\.? \$ ?\d", name or ""))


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
# "Skadal v. Brown, Mo., 351 S.W.2d 684": Missouri and Kentucky courts name the state before the volume
_TRAIL_STATE = re.compile(r"(?<=\w)\.?,\s*(?:Mo|Ky|Tex|Tenn|Ark|Ala|Fla|Ga|Miss|Okl|Okla|La|supra)(?:\.\s*(?:Civ\.\s*|Cr\.\s*|Com\.\s*)?App)?\.?\s*$")
_JUNK_SIGNAL = re.compile(r"\b(?:In|See|Also|Compare|Accord|Cf|Under|Following|Citing|Quoting|Contra|But|Neither|Nor|Unlike|Although|Whereas)\b\.?\s+(?=[A-Z])", re.I)


def _strip_court_tail(name):
    """Strip trailing court/year groups from an old-style case name ('Smith v. U.S., 5 Cir. 1960')."""
    out = (name or "").strip(" ,.")
    while True:
        nxt = _TRAIL_YEAR.sub("", out)
        nxt = _TRAIL_COURT.sub("", nxt)
        nxt = _TRAIL_STATE.sub("", nxt)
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
    marks = [m.end() for m in re.finditer(r":[’'”\"]?\s|(?<=[a-z])—(?=[A-Z])|(?:^|\s)['‘“\"]", head)]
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


@lru_cache(maxsize=65536)
def _agency_acronym(word, plain):
    """"DOJ" for "Department of Justice": initials that count "of", which most acronyms leave out. `plain` is the
    real name, folded. One agency is a party to hundreds of cases, so this never identifies a case on its own."""
    if word in _AGENCIES:
        return all(_fold(w) in plain for w in _AGENCIES[word])
    if len(word) < 3 or not word.isalpha():
        return False
    sides = [[w for w in re.findall(r"[a-z]+", side) if w not in {"the", "and", "for", "in", "on"}] for side in re.split(r"\bv\b", plain)]
    return any(word in "".join(w[0] for w in side) or _syllables(word, tuple(w for w in side if w != "of")) for side in sides)


@lru_cache(maxsize=65536)
def _syllables(word, party):
    """"SEPTA" for "SouthEastern Pennsylvania Transportation Authority": the first letter of every word of the party, in
    order, with a letter or two from inside them."""
    if len(word) < 4:
        return False
    firsts = [w[0] for w in party]
    spans = (party[i:i + n] for i in range(len(party) - 2) if firsts[i] == word[0]
             for n in range(3, min(len(word), len(party) - i + 1)) if firsts[i + n - 1] in word)
    return any(re.fullmatch("".join(w[0] + "".join(f"{ch}?" for ch in w[1:]) for w in span), word) for span in spans)


# Bluebook abbreviations too short, or too unlike the word, to be matched letter by letter.
_SHORT_FORMS = [(re.compile(r"\bR\. ?R(?:s?\.|$)|\bRR\b"), "Railroad"), (re.compile(r"\bEd\.?$"), "Education"), (re.compile(r"\bRys?\."), "Railway"), (re.compile(r"\bAm(?:\.|$)"), "American"),
                (re.compile(r"\bAmtrak\b", re.I), "National Railroad Passenger"), (re.compile(r"\bFannie Mae\b", re.I), "Federal National Mortgage"),
                (re.compile(r"\bFreddie Mac\b", re.I), "Federal Home Loan Mortgage"),
                (re.compile(r"\bTr\."), "Trust"), (re.compile(r"\bP['’]ship\b"), "Partnership"), (re.compile(r"^Ct\."), "Connecticut"), (re.compile(r"\bCt\b\.?"), "Court"), (re.compile(r"\bMfg\b\.?"), "Manufacturing"), (re.compile(r"\bS\.?[Ww]\."), "Southwest"), (re.compile(r"\bN\.?[Ww]\."), "Northwest"), (re.compile(r"\bGE\b"), "General Electric"),
                (re.compile(r"\bCHAMPUS\b"), "Civilian Health Medical Program Uniformed Services")]


_SHORT_FORMS += [(re.compile(rf"\b{short}"), word) for short, word in (
    (r"N\. ?Y\.?(?![\w.])", "New York"), (r"W\. ?V\.(?=\s+v\.)", "West Virginia"), (r"P\. ?R\.?(?![\w.])", "Puerto Rico"), (r"N\. ?J\.?(?![\w.])", "New Jersey"), (r"N\. ?H\.?(?![\w.])", "New Hampshire"), (r"N\. ?M(?:ex)?\.?(?![\w.])", "New Mexico"),
    (r"N\. ?C\.?(?![\w.])", "North Carolina"), (r"N\. ?D\.?(?![\w.])", "North Dakota"), (r"S\. ?C\.?(?![\w.])", "South Carolina"), (r"S\. ?D\.?(?![\w.])", "South Dakota"),
    (r"R\. ?I\.?(?![\w.])", "Rhode Island"), (r"D\. ?C\.?(?![\w.])", "District of Columbia"), (r"L\. ?A\.?(?![\w.])", "Los Angeles"), (r"S\. ?F\.?(?![\w.])", "San Francisco"), (r"W\. ?Va\.?(?!\w)", "West Virginia"),
    (r"Ga\.?(?!\w)", "Georgia"), (r"Ky\.?(?!\w)", "Kentucky"), (r"La(?:\.(?!\w)|$)", "Louisiana"), (r"Md\.?(?!\w)", "Maryland"), (r"Me(?:\.(?!\w)|$)", "Maine"), (r"Mo(?:\.(?!\w)|$)", "Missouri"),
    (r"Pa(?:\.(?!\w)|$)", "Pennsylvania"), (r"(?<!W\. )(?<!W\.)Va\.?(?!\w)", "Virginia"), (r"Vt\.?(?!\w)", "Vermont"))]
# "State of Ga." and "Commonwealth of Pennsylvania" are "State" and "Commonwealth" in many captions.
_STATE_OF = re.compile(r"\b(States?|Commonwealth|People) of (?:the State of )?[A-Z][\w.]*(?: (?:York|Jersey|Hampshire|Mexico|Carolina|Dakota|Island|Virginia|Y\.|J\.|H\.|M\.|C\.|D\.|I\.|Va\.?))?")


@lru_cache(maxsize=65536)
def _spelled_out(name):
    """"Am. R.R." -> "Am. American R.R. Railroad": the short form stays, as it may be how the data has it."""
    for short, word in _SHORT_FORMS:
        name = short.sub(lambda m: f"{m.group(0)} {word}", name)
    return name


def _initials(plain):
    return "".join(w[0] for w in re.findall(r"[a-z]+", plain)
                   if w not in {"of", "the", "and", "v", "for", "in", "on", "ex", "rel", "a", "an"})


_PEOPLE = frozenset(re.sub("[^a-z]", "", _fold(s)) for s in ("Illinois", "New York", "California", "Michigan", "Colorado"))  # they sue as "People"


@lru_cache(maxsize=65536)
def _letters(name):
    return re.sub(r"[^a-z]", "", _fold(name))


def names_agree(cited, actual, common=frozenset()):
    """Whether the cited name can be the real one, with "State of La." read as "State" and as "Louisiana"."""
    return _agree_as(_STATE_OF.sub(r"\1", cited), actual, common) or bool(_STATE_OF.search(cited)) and _agree_as(
        re.sub(r"\b(?:States?|Commonwealth|People) of (?:the State of )?(?=[A-Z])", "", cited), actual, common)


def _in_initials(cited, actual):
    """"United States v. Boston & M. R. Co." for "United States v. Boston & Maine Railroad": the same words in the same order,
    some of them only as a letter. One word of four letters or more must stand in full in the party that is shortened, or the
    other party must be the same: "O' Reilly v. L. I. R. R. Co." for "O'Reilly v. Long Island Railroad"."""
    drop = r"\b(?:and|the|of|co|company|corp|inc|rr|rwy|ry|rys|railroad|railway)\b|\br\.? ?r\b|\br\b\.?(?=\s*(?:co\b|$))"
    sides = [[re.findall(r"[a-z]+", re.sub(drop, " ", re.sub(r"(?<=\b[A-Z])[’'] ?(?=[A-Z])|\sex rel\..*", "", p).lower())) for p in re.split(r"\s+v\.?\s+", n)]
             for n in (re.sub(r"\bU\. ?S\.?(?=\s|$)", "United States", cited), actual.split("\t")[0])]
    if len(sides[0]) != 2 or len(sides[1]) != 2:
        return False
    short = False
    if sides[0][0] == ["people"] and _fold("".join(sides[1][0])) in _PEOPLE:
        sides[0][0] = sides[1][0]  # "People v. Illinois C. Ry. Co." for "Illinois v. Illinois Central Railroad"
    known = [a == b and len("".join(a)) >= 6 and a not in (["united", "states"], ["state"], ["people"], ["commonwealth"]) for a, b in zip(*sides)]  # "Smith" is too common to say which railroad
    for i, (ours, real) in enumerate(zip(*sides)):
        if ours == real:
            continue
        if len(ours) != len(real) or not all(a == b or len(a) == 1 and b[0] == a for a, b in zip(ours, real)) or max(map(len, ours), default=0) < 4 and not (known[1 - i] and len(ours) > 1 or len(ours) >= 3):
            return False
        short = True
    return short


def _agree_as(cited, actual, common):
    """True unless the cited name and the real name share nothing that identifies a case.

    Lenient on purpose: abbreviations ("Nat'l"), acronyms ("NRDC"), short forms ("Chevron"), spelling and
    OCR variants all count as agreement. A word found in many case names (`common`: "Fire", "Bank",
    "Smith") is weak evidence on its own: two of them must match, so "Parker v. Blauvelt Volunteer
    Fire Co." does not match "Mount Vernon Fire Insurance".
    """
    cited_clean = _spelled_out(_strip_leading_junk(_strip_court_tail(cited)))
    cited_t, actual_t = name_tokens(cited_clean), name_tokens(actual)
    if not cited_t and "$" in cited:  # "United States v. $9,999.00" is a suit against a sum of money, and not any case
        return bool(re.search(r"\$|\bdollars?\b|\bcurrency\b|\bmoney\b", actual, re.I))
    if not cited_t or not actual_t:
        return True  # nothing to compare
    if "$" not in cited and _letters(cited) == _letters(actual.split("\t")[0]):
        return True  # "D Amato" and "D'Amato", "J olivet" and "Jolivet", "AF.F" and "A.F.F."
    if _in_initials(cited, actual):
        return True
    cited_joined = [cited_t[i] + cited_t[i + 1] for i in range(len(cited_t) - 1)]
    actual_joined = {actual_t[i] + actual_t[i + 1] for i in range(len(actual_t) - 1)}
    raw = [w for w in re.findall(r"[a-z]+", _fold(actual)) if w != "v"]  # "DiRe" for "Di Re": "re" alone is no word of a name
    actual_joined |= {a + b for a, b in zip(raw, raw[1:]) if len(a + b) >= 4 and (len(a) < 4 or len(b) < 4)}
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
    # (counted before "La." became "La. Louisiana")
    effective_cited = max(1, len(set(name_tokens(_strip_leading_junk(_strip_court_tail(cited))))) - len(joined_hits))
    return len(set(matched) | set(joined_hits)) >= min(2, effective_cited)


def shares_agency(cited, actual):
    """The cited name and the real one have an agency in common ("Smith v. EPA", "Ohio v. Environmental Protection
    Agency"), whatever the other party is."""
    plain = re.sub(r"['’]", "", _fold(actual))
    initials = [_initials(side) for side in re.split(r"\bv\b", plain)]
    return any(re.search(rf"\b{w}\b", plain) or any(w in i for i in initials) or _agency_acronym(w, plain)
               for w in _agencies(cited))


def party_missing(cited, actual):
    """The party of "A v. B" that is nowhere in the real name, when the other one is there: "Page v. State" for "Andrews v.
    State". None when both are there, or when Redline cannot tell. Initials prove nothing."""
    if is_caption(cited) or is_caption(actual):
        return None
    clean = _spelled_out(re.split(r",\s*\d+\s+[A-Z]", _strip_leading_junk(_strip_court_tail(cited)))[0])
    shown = [x.strip() for x in re.split(r"\s+v\.?\s+", cited)]
    parties = re.split(r"\s+v\.?\s+", clean)
    if len(parties) != 2 or len(shown) != 2:
        return None
    plain, there = re.sub(r"['’]", "", _fold(actual)), name_tokens(actual)
    raw = [w for w in re.findall(r"[a-z]+", plain) if w != "v"]
    joined, initials = {a + b for a, b in zip(raw, raw[1:])}, _initials(plain)

    def present(party):
        words = name_tokens(party)
        return not words or any(any(_same_word(w, a) for a in there) or w in joined or len(w) >= 3 and w in initials
                                or _agency_acronym(w, plain) for w in words) or any(a + b in there for a, b in zip(words, words[1:]))
    gone = [s for s, p in zip(shown, parties) if not present(p)]
    return gone[0] if len(gone) == 1 and len(re.sub(r"[^A-Za-z]", "", gone[0])) > 3 and not re.fullmatch(r"(?:[A-Z]\.?\s?)+", gone[0]) else None


_NATION = re.compile(r"\b(?:united states|u\.?\s?s\.?(?=\W|$))", re.I)


def _party_fits(party, real, common):
    """Whether one party of a cited name can be this party of the real one. When it has a word of its own ("Fairbanks"), a
    word found in many names ("City", "Transit") is not enough."""
    words = name_tokens(party)
    if "$" in party:  # "United States v. $125,938.62 in U.S. Currency"
        own = re.findall(r"\d+", party)
        return own == re.findall(r"\d+", real)[:len(own)] or not re.search(r"\d", real) and "dollar" in real.lower()
    if not words:
        if _NATION.search(party):
            return bool(_NATION.search(real))
        own = re.findall(r"\d+", party)
        return not own or own == re.findall(r"\d+", real)[:len(own)]
    plain = re.sub(r"['’]", "", _fold(real))
    there = name_tokens(real)
    raw = re.findall(r"[a-z]+", plain)
    joined, initials = {a + b for a, b in zip(raw, raw[1:])}, _initials(plain)
    fits = [w for w in words if any(_same_word(w, a) for a in there) or w in joined or len(w) >= 3 and w in initials or _agency_acronym(w, plain)]
    if any(a + b in there for a, b in zip(words, words[1:])):
        return True
    if re.fullmatch(r"\W*(?:[A-Z]\W*){3,5}", party) and _letters(party) in initials:  # "W. P. A"
        return True
    acronym = _letters(real)  # "EPA" for "U.S. Env't Prot. Agency", "Usfws" for "U.S. Fish & Wildlife Serv."
    if len(there) == 1 and 3 <= len(acronym) <= 6 and acronym in _initials(re.sub(r"['’]", "", _fold(party))):
        return True
    if there and all(any(_same_word(w, a) for w in words) for a in there):  # "Aleman Gonzalez" where the data has "Gonzalez"
        return True
    return any(w not in common for w in fits) or bool(fits) and (len(fits) >= 2 or all(w in common for w in words))


def both_parties(cited, names, common=frozenset()):
    """Whether each party of "A v. B" can be a party of its own in the real case, in either order. `names` holds its short
    name and its full caption. True when there is nothing to compare: a caption without two parties."""
    if is_caption(cited):
        return True
    clean = _spelled_out(re.split(r",\s*\d\w*\s+[A-Z]", _strip_leading_junk(_strip_court_tail(cited)))[0])
    ours = re.split(r"\s+v\.?\s+", clean)
    if len(ours) != 2 or not all(x.strip() for x in ours):
        return True
    if "$" not in cited and _letters(cited) in map(_letters, filter(None, names)):  # sums of money differ only in their digits
        return True
    known = [sides for n in names if n and len(sides := re.split(r"\s+v\.?\s+", n)) == 2]
    return not known or any(_party_fits(ours[0], a, common) and _party_fits(ours[1], b, common)
                            for left, right in known for a, b in ((left, right), (right, left)))


def nearly(cited, names):
    """Each party reads almost like the real one: "United States v. Martinez-Madas" for "United States v. Martinez-Macias". A typing
    error, more likely than an invention."""
    ours = [_letters(x) for x in re.split(r"\s+v\.?\s+", _strip_court_tail(cited))]
    known = [[_letters(x) for x in re.split(r"\s+v\.?\s+", n)] for n in names if n]
    return len(ours) == 2 and any(len(k) == 2 and all(min(len(a), len(b)) >= 4 and a[0] == b[0] and (sorted(a) == sorted(b) or SequenceMatcher(None, a, b).ratio() >= 0.75)
                                                      for a, b in zip(ours, k)) for k in known)


_CAPTION = re.compile(r"\b(?:In re|Ex parte|In the Matter of|Matter of|In (?:the )?(?:Best )?Interests? of|Succession of|ex rel\b)", re.I)
# "Garran v. SMS Financial V, LLC (In re Garran), 305 F.3d 597": how bankruptcy and family cases are cited
_ALSO_CALLED = re.compile(r"\s*\(((?:In re|Ex parte|In the (?:Matter|Interest) of|Matter of)\s[^()\n]{2,140}?)\)(?=,?\s*$)", re.I)
# "The Conemaugh, 189 U.S. 158": a ship, at the start of a sentence or after a signal
_SHIP = re.compile(r"(?:^|[.;:(“\"]\s*|\b(?:[Ss]ee|[Ss]ee also|[Cc]f\.|[Ii]n|[Aa]ccord|[Cc]iting|[Qq]uoting|and)\s)(The (?!(?:\w+ )?(?:Court|Circuit|Amendment|Constitution|Congress|Act|Clause|Rule|Board|Commission|Government|State|Code|Statute|Commissioner|Secretary)s?\b)[“\"]?\s?[A-ZÆŒ][\w.'’]*(?: (?:[A-Z][\w.'’]*|&|of|de|del|la)){0,5}[”\"]?),\s*$")


def is_caption(name):
    """"In re Lupron Mktg. Litig." or "United States ex rel. Newell": the data names such cases by their
    parties, so a mismatch in name proves nothing."""
    return bool(_CAPTION.search(name or ""))


# "Smith vs. Jones" and "SMITH V. JONES", but not the initial in "John V. Smith"
_VERSUS = re.compile(r"\s+(?:[Vv][Ss]\.?|(?<=[A-Z]{2}\s)V\.?(?=\s+[A-Z][A-Z.'’&])|(?<=[A-Z]\.\s)V\.(?=\s+[A-Z]{2}))\s+")
# "Smith v. Jones 410 U.S. 113", with the comma forgotten: only names up to the volume, and no sentence end
_NO_COMMA = re.compile(r"\sv\.?\s+(?:[A-Z][\w'’&.\-]*,?\s+|(?:of|the|and|for|&|de|la)\s+)*[A-Z][\w'’&\-]*\w\s+$")


# "United States v. Lee, No. 13-1976, 760 F.3d 692": the docket number is not part of the name.
_DOCKET = re.compile(r",?\s*(?:\(?(?:Civ(?:il)?\.?|Crim(?:inal)?\.?|Case|Docket|Cause|C\.A\.)\s+(?:Action\s+|A\.\s*)?)?\bNos?\.\s*[\w:.\-–]*\d.*$")
_EARLIER_CITE = re.compile(r",\s*\d+\s+[A-Z].*$|,\s*\d{1,2}(?:st|nd|rd|th|d)?\s+Cir\b.*$")


def without_history(name):
    """"United States v. Johnson, 7 Cir., 1941, 123 F.2d 111, rev'd on other grounds" -> the parties alone."""
    return _EARLIER_CITE.sub("", name)


# "J.D. v. Azar, 925 F.3d 1291 Ashcroft v. Iqbal": nothing stands between one citation and the next name.
# "Griffin v. Illinois, 351 U.S. 12, Edwards v. California": or only a comma does.
_RUN_ON = re.compile(r"(?:^|,\s)\d+\s[A-Z][\w.' ]{0,20}?,?\s\d+(?:,\s[\d\-–]+)*,?\s(?=[A-Z](?:[^,;]|, (?:Inc|LLC|Ltd|L\.L\.C|N\.A|L\.P)\b)*\sv\.?\s)")


# "State v. King, 213 Ariz. 632, 146 F.3d 1274", "Lemaster v. State, 2015 Ark. 167, 459 S.W.3d 1": the same case in the state's own reports
OTHER_CITE = re.compile(r"(?<=[\w.)]),\s*\d{1,4}\s+[A-Z][A-Za-z.]{1,8}(?:\s?(?:[A-Z][a-z]{0,6}\.?|\d[a-z]+|\(\d[a-z]+\)))*,?\s*[DS]?\d{1,5}(?:,\s*(?:at\s+)?\d+(?:[-–]\d+)?)*$")


# "Kale v. Obuchowski (7th Cir. 1993) 985 F.2d 360", "People v. McElroy (1897) 116 Cal. 583": the California style, court and year first
_YEAR_FIRST = re.compile(r"(?<=[\w.'’\])])\s?\(((?:[A-Z0-9][^()]{1,40}?\s)?)(1[6-9]\d\d|20\d\d)\),?\s*$")
_ENDS_IN_CITE = re.compile(r"\d\s+[A-Z][\w.'’ ]{0,24}\s(?:at\s)?\d+(?:[,\-–\s]+\d+)*$")
# What stands before that, when no name could be read in it: "Graham's Appeal (1872) 82 U.S. 51", "The Grapeshot (1894) 152 U.S. 318"
_BEFORE_YEAR = re.compile(r"(?:^|[.;:(“\"]\s+|\b(?:[Ss]ee|[Ss]ee also|[Cc]f\.|[Ii]n|[Aa]ccord|[Cc]iting|[Qq]uoting)\s)((?!See\b|In\s(?!re\b|the\b))[A-Z][\w.'’]*(?:\s[^;“”]{1,140})?)$")
# "In re Cymbalta Litigation (No. II), 138 F. Supp. 3d", "Compton v. Citibank (South Dakota), N.A., 364 S.W.3d": part of the name, not a court and year
_IN_THE_NAME = re.compile(r"\s\((?![^()]*(?:\d{4}|\bv\.|\bJ\.|curiam|concurring|dissenting|opinion|Cir\.|\b(?:In re|Ex parte|Matter of)\b))(?:[A-Z]|[Nn][Oo]\. ?|\d)[^()]{0,60}\)"
                          r"(?=(?:[.,]?\s(?:N\.\s?A\.|Inc|Ltd|L\.?L\.?C|L\.?P|Co|Corp|Litig|Litigation|Cases?)(?!\w)[^()]{0,16})?,\s*$)")


def _cited_name(text, cite, start, paragraph=0):
    """The words before the citation, back to the previous citation boundary. `paragraph` is where the paragraph (or the
    page of a PDF) begins: a name may run over that, but nothing before a whole name is part of it."""
    if start - 160 < paragraph and re.search(r"\s[Vv][Ss]?\.?\s|\b(?:In re|Ex parte|Matter of)\b", text[paragraph:start]):
        text = " " * paragraph + text[paragraph:]
    if also := _ALSO_CALLED.search(text[max(0, start - 200):start]):
        text = text[:max(0, start - 200) + also.start()] + ", "
        start = len(text)
    window = text[max(0, start - 160):start].replace("*", "").replace("_", " ")
    # A short parenthetical inside a party's name is not a boundary: "Standard Oil Co. (Indiana) v. ...",
    # "United States v. Jick (USA) Industries Corp." (no digits, so never a court-and-year parenthetical).
    window = re.sub(r"\s\([A-Z][A-Za-z.]{1,20}\)(?=,?\s+(?:v\.|[A-Z]))", "", window)
    cut = max(window.rfind(";"), window.rfind(")"), window.rfind("("), window.rfind("\n"))
    window = window[cut + 1:] if cut >= 0 else window
    window = _VERSUS.sub(" v. ", window)
    window = re.sub(r",?\s+(?:et\s+al|etc)\b\.?,?(?=\s+v\.|\s*,)", "", window)
    if not re.search(r",[\s*_]*$", window) and not _NO_COMMA.search(window):
        return ""  # "...established in BMW v. Gore. 312 F.3d 998": the name belongs to another sentence
    window = re.sub(r"\s+", " ", window).strip(" ,.")
    joined = list(re.finditer(r"\d[\d\-–]*\)?,?\s+(?:and|or)\s+", window))
    if joined:  # "Brown, 334 F.3d 1161, and United States v. Turner": the name starts after "and"
        window = window[joined[-1].end():]
    if run_on := list(_RUN_ON.finditer(window)):
        window = window[run_on[-1].end():]
    at = max(window.rfind(" v. "), window.rfind(" v "))
    if at < 0:
        m = re.search(r"\b(?:In re|Ex parte|Matter of|In the Matter of|In (?:the )?(?:Best )?Interests? [oO]f:?|Succession of)\s.*$", window)
        return m.group(0)[-140:] if m else ""  # prose, not a case name
    if re.search(r"\.\s+\.|\d+\.\s+[A-Z][a-z]{2,}|[a-z]{2}[.?!][”\"](?:\s|$)", window[at:]):
        return ""  # sentence break after "v.": that "v." belonged to an earlier citation
    # Walk back from "v." over the plaintiff's name: capitalised words and the small words inside names.
    left, kept = window[:at].split(" "), []
    for word in reversed(left):
        bare = word.strip(",.;:()\"'“”‘’[]")
        if kept and re.search(r"[.?!]\]?[”\"’]$|[.?!]\]$", word):
            break  # "...barred by [Egan].” Palmieri v. United States": the quotation ended
        if word.rstrip(",").endswith(".") and not _abbreviation(word.rstrip(",")) and kept:
            break  # "...the Clean Water Act. Southwestern Elec. Power Co. v. EPA": the sentence ended
        if bare and (bare[0].isupper() or bare[0].isdigit() or bare.lower() in _JOINERS) and len(kept) < 8:
            kept.append(word)
        else:
            break
    while kept and kept[-1].strip(",.").lower() in _JOINERS | _SIGNALS:
        kept.pop()  # a name does not start with "of" or "See"
    if not kept:
        return ""  # "Better Forest ry v. U.S. Dep't of Ag.": half a name proves nothing
    if len(kept) > 1 and re.fullmatch(r"(?:Us|Follow|Cit|Apply|Quot|Discuss|Distinguish|Overrul|Interpret|Construe?)ing", kept[-1]):
        kept.pop()  # "Using Harrison v. United States"
    raw = (" ".join(reversed(kept)) + _DOCKET.sub("", window[at:]))[-140:].strip(" ,.")
    return _strip_leading_junk(_strip_court_tail(raw)).lstrip("“‘[")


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


# Characters nobody sees: soft hyphens, zero-width spaces and joiners, direction marks, stray control characters. Text
# pasted from a web page, a PDF or a chat window is full of them, and one inside a citation used to hide it.
INVISIBLE = "\u00ad\u180e\u200b-\u200f\u202a-\u202e\u2060-\u2064\u2066-\u206f\ufeff\x00-\x08\x0e-\x1b\x7f"
_TAG = r"</?(?:a|b|br|cite|em|font|i|mark|p|s|small|span|strong|sub|sup|u)(?:\s[^<>]{0,300})?/?>"
_NOISE = re.compile(rf"[{INVISIBLE}]|{_TAG}", re.I)
# The margin of numbered pleading paper, scanned into the text: "487 F.3d 1 || 684, 689" is page 684. A number that ends
# a cell ("410 U.S. 23 || 1973") stays: only a page that goes on like one, or a word, may follow the bars.
_MARGIN = re.compile(r"(?<=\s)(?:[1-9]|1\d|2[0-8])\s?\|\|(?=[”’\"]|\s+(?!\s|\d+(?![\d,(.;)]|\s\(|\s?[-–]\s?\d|\s(?:[A-Z][A-Za-z]*\.|nn?\.|&)))|\s*$)")
_BLANK = re.compile(rf"(?:\s|[{INVISIBLE}]|{_TAG})+", re.I)
_FULL_WIDTH = {c: chr(c - 0xFEE0) for c in range(0xFF01, 0xFF5F)}
# Reporters typed in ways eyecite does not know: "410 U.S 113", "410 U.S.113", "925 f.3d 1339", "925 F.3rd 1339".
_MISTYPED = [(re.compile(pattern), right) for pattern, right in (
    (r"(?<=\d )(?:U\. ?S\.?|u\. ?s\.?) ?(?=(?:at )?\d)(?!\d{1,2} (?:Pet|How|Wall|Cranch|Wheat|Dall|Black)\.?,? \d|\d{1,3} (?:S\. ?Ct|Sup\. ?Ct))", "U.S. "),
    (r"(?<=\d )U\. ?S\. ?(?=\d{1,3} (?:S\. ?Ct|Sup\. ?Ct))", "U.S. ___, "),  # "114 U. S. 5 Sup. Ct. Rep. 1055"
    (r"(?<=\d )U\. ?S\. ?, ?(?=\d+ S\. ?Ct)", "U.S. ___, "),  # the page left blank: "593 U.S. , 141 S. Ct. 2104"
    (r"(?<=\d )(?:F\.?|f\.|Fed\.) ?(?:2d|2nd)\.?,? ?(?=(?:at )?\d)", "F.2d "),
    (r"(?<=\d )(?:F\.?|f\.|Fed\.) ?(?:3d|3rd)\.?,? ?(?=(?:at )?\d)", "F.3d "),
    (r"(?<=\d )(?:F\.?|f\.|Fed\.) ?4th\.?,? ?(?=(?:at )?\d)", "F.4th "),
    (r"(?<=\d )(?:F|f)\.? ?(?:S|s)upp\.? ?(?:2d|2nd)\.? ?(?=(?:at )?\d)", "F. Supp. 2d "),
    (r"(?<=\d )(?:F|f)\.? ?(?:S|s)upp\.? ?(?:3d|3rd)\.? ?(?=(?:at )?\d)", "F. Supp. 3d "),
    (r"(?<=\d )(?:S\.? ?Ct|s\. ?ct)\.? ?(?=(?:at )?\d)", "S. Ct. "),
    (r"(?<=\(\d )Cr\.?(?=\) ?\d)", "Cranch"),  # "7 U.S. (3 Cr.) 267"
    # "493 S.W.2d 1. c. 35" and "287 U.S. 1. c. 446" are "l. c." (at the place cited), with an l read as a 1: never page 1
    (r"(?:(?<=\d S\.W\.[23]d)|(?<=\d S\. W\.[23]d)|(?<=\d U\.S\.)|(?<=\d U\. S\.)),? [1lI]\.? ?c\.(?= ?\d)", " at"),
    (r"(?<=\d )U\. ?S\.,? \d{1,2} (?:Pet|How|Wall|Cranch|Wheat|Dall|Black)\.?,? (?=\d)", "U.S. "),  # "32 U.S. 7 Pet. 404", "78 U. S., 11 Wall., 88"
    (r"(?<=\d U\.S\.)(?=, \d+ (?:S\. ?Ct|Sup\. ?Ct|L\. ?Ed))", " ___"),
    (r"(?<=\d )U\. S\.(?=, \d+ (?:S\. ?Ct|Sup\. ?Ct|L\. ?Ed))", "U.S. ___"))]  # "539 U.S., 123 S.Ct. 2472": the page was not known yet


def without_margin(text):
    """`text` with blanks for the line numbers of pleading paper, so that every place in it stays the same."""
    return _MARGIN.sub(lambda m: " " * len(m.group()), text) if "||" in text else text


def _readable(text):
    """(`text` as a reader sees it, where each of its characters stands in `text`, the gaps wider than one space).
    Runs of blanks and line ends become one space, a blank line becomes BREAK, and invisible characters and inline HTML
    tags go."""
    out, at, wide, last, size = [], [], {}, 0, 0

    def keep(piece, places):
        nonlocal size
        out.append(piece)
        at.extend(places)
        size += len(piece)
    for m in _BLANK.finditer(text):
        a, b = m.span()
        keep(text[last:a], range(last, a))
        blanks = [i for i in range(a, b) if text[i].isspace() and text[i] != "\r"] if b - a > 1 else [a] if text[a].isspace() else []
        inside = _TAG_ATTRIBUTES.sub("", m.group()) if "<" in m.group() else m.group()
        if any(ch.isspace() for ch in inside) or re.search(r"<(?:br|/?p)\b", m.group(), re.I):
            if len(blanks) > 1:
                wide[size] = len(blanks)
            keep(BREAK if sum(text[i] == "\n" for i in blanks) > 1 else " ", (a,))
        last = b
    keep(text[last:], range(last, len(text)))
    return "".join(out).translate(_FULL_WIDTH), at, wide


BREAK = "\u2029"  # Unicode's paragraph separator, which \s matches: a new paragraph, or a new page of a PDF
_TAG_ATTRIBUTES = re.compile(r"<[^<>]*>")


def _respell(flat, at, wide):
    """The reporters eyecite would miss, written the way it knows, and where that was done. Places still point into the
    original text."""
    edits = sorted((m.start(), m.end(), right) for pattern, right in _MISTYPED for m in pattern.finditer(flat) if m.group() != right)
    plain, reporter = unpunctuated()
    edits = sorted(edits + [(m.start(), m.end(), reporter[m.group()[:-1]] + " ") for m in plain.finditer(flat)])
    if not edits:
        return flat, at, wide, []
    out, places, gaps, last, size, respelled = [], [], {}, 0, 0, []
    for a, b, right in edits + [(len(flat), len(flat), "")]:
        if a < last:
            continue
        out.append(flat[last:a])
        places.extend(at[last:a])
        gaps.update({i + size - last: n for i, n in wide.items() if last <= i < a})
        size += a - last
        if right:
            respelled.append(size)
            out.append(right)
            places.extend(at[min(a + i, b - 1)] for i in range(len(right)))
            if b - 1 in wide:
                gaps[size + len(right) - 1] = wide[b - 1]
            size += len(right)
        last = b
    return "".join(out), places, gaps, respelled


def _typed(text, a, b):
    """text[a:b] as the brief shows it, on one line."""
    return " ".join(_NOISE.sub("", text[a:b]).split())


# "(unpublished table opinion)", "(table decision)", "[decided herewith]": the page maps do not hold these
_UNPRINTED = re.compile(r"[,\s]*(?:at\s)?\*\d|[^;“\"]{0,110}?[\[(](?:[^()\[\]]*\b)?(?:unpublished|unpub\.|table|decided herewith)\b", re.I)
_PAGES_BEFORE = re.compile(r"(\d{1,3})((?:, ?\d{1,3})*) (?=[A-Z])")
_TABLE_HEAD = re.compile(r"^.*\b(?:AUTHORITIES|CASES|Cases|Pages?|PAGES?|Page\(s\)) (?=[A-Z][^ ]* .*v\. )")


# The line printed at the top of a page, run into the text: "Page: 16 Filed: 10/04/2021 16 HYUNDAI ELECTRIC v. US".
_PAGE_HEADER = re.compile(r"\bPage:? \d|\bFiled:|\b\d\d/\d\d/\d{4}\b|\bStatement of [A-Z]|\bOpinions? of the Court\b|\bLAW JOURNAL\b|"
                          r"\b(?:JANUARY|FEBRUARY|MARCH|APRIL|MAY|JUNE|JULY|AUGUST|SEPTEMBER|OCTOBER|NOVEMBER|DECEMBER),? \d{4}\b")


_ONLY_PINS = re.compile(r"(?:\s*,\s*(?:at\s+)?\*?\d+(?:\s?[-–]\s?\d+)?(?:\s*(?:&\s*)?nn?\.\s?\d+(?:[-–]\d+)?)?){0,3}\s*,\s*")


def extract(text):
    """Every case citation in `text`, in order: full citations and short forms that name a volume
    ("Fowler, 344 F.3d at 1211"). "Id." and "supra" are skipped: they carry no volume or page."""
    found = []
    if not text or not text.strip():
        return found  # eyecite raises on empty input
    readable, at, wide = _readable(without_margin(text))
    # "745 F.3d at", a page break, "7 In the immigration context": the page never came, so eyecite must not take the 7
    spaced = re.sub(rf"(?<=\bat){BREAK}", ";", readable).replace(BREAK, " ")
    breaks = sorted(at[i] for i, ch in enumerate(readable) if ch == BREAK)
    flat, at, wide, respelled = _respell(spaced, at, wide)
    if not flat.strip():
        return found

    def named(start):
        name = _cited_name(flat, c, start, broken(start))
        if not name and (part := _IN_THE_NAME.search(flat[max(0, start - 200):start])):
            i = max(0, start - 200)
            whole = flat[:i + part.start()] + flat[i + part.end():start]
            name = _cited_name(whole, c, len(whole), broken(start))
        name = _TABLE_HEAD.sub("", name)
        page = _PAGES_BEFORE.match(name)  # in a table of authorities, the page numbers of the entry above
        if page and (page.group(2) or (i := flat.rfind(page.group(), 0, start)) >= 0 and text[at[i + page.end() - 1]] in "\r\n"):
            name = name[page.end():]
        return name

    def broken(start):  # where the paragraph that holds flat[start] begins, in flat
        i = bisect_left(breaks, at[start])
        return bisect_left(at, breaks[i - 1]) + 1 if i else 0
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
        unprinted = bool(_UNPRINTED.match(flat[end:end + 160]))
        # "THE OHIO HOUSE, LLC V. CITY OF COSTA MESA 27 F.3d 1125": the running header of a page, not the case cited
        header = not short and bool(re.search(r"\b[A-Z][A-Z.,'’&\- ]{4,} [Vv]\. [A-Z][A-Z.,'’&\- ]*[A-Z.]\s*$", flat[max(0, start - 160):start]))
        # "534 F.3d 98 Nos. 18-1498, et al. 837 (10th Cir. 1997)": 98 is the number of the page that ends there
        header = header or not short and len(c.groups.get("page") or "") < 3 and bool(re.match(
            r"\s(?:[“\"]?[A-Z][a-z]+ [a-zA-Z]+ [a-z]+|Nos?\. ?\d|Id\. at|Appellate Case|Case:? \d|USCA|[A-Z][A-Z.,'’&\- ]{3,} V\. |"
            r"[A-Z][a-z]* [A-Z][a-z]+,|[A-Z][a-z]+ Term, \d|[“\"][a-z]+ [a-z]+ [a-z]+|\[\d{2,},?\])", after))
        court = m.group(1).strip(" ,") if m else ""
        pin = c.metadata.pin_cite or ""
        pin_page = int(re.match(r"\D*(\d+)", pin).group(1)) if re.match(r"\D*(\d+)", pin) else None
        page, matched = c.groups.get("page") or "", c.matched_text()
        if any(start <= i < end for i in respelled):
            typed = _typed(text, at[start], at[end - 1] + 1)
            # the span of a short form may stop at "at" or run on over a range of pages
            matched = re.split(r"\bat\b", typed)[0] + matched[matched.rfind("at "):] if short and "at " in matched else typed
        if not short and page.isdigit() and len(page) < 3 and (gap := wide.get(end - len(page) - 1)):
            matched = matched[:-len(page)].rstrip() + " " * gap + page  # verify() asks whether 23 in "S. Ct.   23" is a line number
        broken_up = re.match(r"((?: \d){1,3})(?=,| ?\(\D|\.\s)", after) if not short and page.isdigit() and len(page) <= 2 else None
        if broken_up and len(page + broken_up.group(1).replace(" ", "")) <= 4:  # "736 F. Supp. 2d 3 9 1, 399": a PDF spaced out the digits
            joined = page + broken_up.group(1).replace(" ", "")
            matched, page = matched[:matched.rfind(page)] + joined, joined
            end += broken_up.end()
            after = flat[end:end + 80]
        moved = _AFTER_LINE_NUMBER.match(after) if not short and not _DATABASE.search(reporter) and page.isdigit() and int(page) < 100 else None
        if moved:  # "140 S. Ct.  23 1721, 1723": 23 is a line number of pleading paper, 1721 the page
            matched, page = matched[:matched.rfind(page)].rstrip() + " " + moved.group(1), moved.group(1)
            end += moved.end()
            pin = moved.group(2) or ""
            pin_page = int(pin) if pin else None
        if not short and _DATABASE.search(reporter) and page.isdigit() and int(page) <= 28:
            real, taken = past_line_number(page, flat[end:end + 40])
            if real:  # "2025 WL  24 1234567"
                matched, page = matched[:matched.rfind(page)].rstrip() + f" {real}", str(real)
                end += taken
                after = flat[end:end + 80]
        first = _YEAR_FIRST.search(flat[max(0, start - 60):start]) if not short else None
        if first and _ENDS_IN_CITE.search(flat[max(0, start - 100):max(0, start - 60) + first.start()]):
            first = None  # "Roe v. Wade, 410 U.S. 113 (1973) 93 S. Ct. 705": that year belongs to the citation before
        if first:
            head = max(0, start - 60) + first.start()
            name, docket = _cited_name(flat[:head] + ", ", c, head + 2, broken(start)), ""
            name = re.sub(r"^.*\d\], ", "", name)  # "[82 L.Ed.2d 530, 104 S.Ct. 3296], Segura v. United States (1984) 468 U.S. 796"
            unread = _BEFORE_YEAR.search(flat[max(0, head - 160, broken(start)):head]) if not name else None
            if name and not year:
                court, year = first[1].strip(" ,"), int(first[2])
        else:
            name, docket, unread = "" if short else named(start), "", None
        if not short and _DATABASE.search(reporter):  # "Doe v. Roe, No. 19-cv-1234 (ABC), 2020 WL 1234567, at *3 (S.D.N.Y. Jan. 3, 2020)"
            before, docket = before_number(flat[max(0, start - 300):start])
            name = "" if not_a_case(flat[max(0, start - 120):start]) else plain_name(_cited_name(before, None, len(before)) or name)
            place, decided, _ = after_number(after + flat[end + 80:end + 170])
            court, year = (place, decided) if decided else (court, year)
        name = "" if _PAGE_HEADER.search(name) else re.sub(r"(?<=[a-z])- (?=[a-z])", "", name)  # "See- ger", split across lines
        # In "Smith v. Jones (N.Y. App. Div. 1961) 12 A.D.2d 762" eyecite takes the court for a party
        parties = "" if short or first and name else " v. ".join(_DOCKET.sub("", x) for x in (c.metadata.plaintiff, c.metadata.defendant) if x)
        found.append({
            "text": matched,
            "span": [start, end],
            "volume": int(c.groups["volume"]) if str(c.groups.get("volume", "")).isdigit() else None,
            "reporter": reporter,
            "page": int(page) if page.isdigit() else None,
            "page_text": page,
            "pin": pin_page, **({"unprinted": True} if unprinted else {}), **({"header": True} if header else {}),
            **({"cut": True} if not short and (re.match(r"\.\d|\s?\|", after) or len(page) < 3 and pin_page and page.isdigit() and pin_page > int(page) + 400
                                             or len(page) < 3 and re.match(r" \d{2,4}, \d+ [A-Z]", after)
                                             or page == str(c.groups.get("volume")) and re.match(r" [A-Z][\w. ]{0,14} \d", after)) else {}),
            # "281 App. Div. 6.10", "425 S.W.3d 47 at 528", "487 F.3d 1 |", "520 U.S. 4 348, 117 S. Ct.", "460 S.W.3d 460 S.W.3d 579": the page number is broken
            "year": year,
            "court": court,
            "name": name,
            **({"also": m[1]} if name and not short and (m := _ALSO_CALLED.search(flat[max(0, start - 200):start])) else {}),
            **({"caption": m[1]} if not name and not short and (m := unread or _SHIP.search(flat[max(0, start - 90):start])) else {}),
            "docket": docket,
            "short_name": _short_name(flat, start),
            "short": short,
            # eyecite's reading of the parties; used only to be more lenient when matching names
            # (joined with "v." so names_agree can ask that each party match, as for the name Redline read)
            "parties": "" if _PAGE_HEADER.search(parties) else parties,
        })
    full = {(f["volume"], f["reporter"], f["page"]): f for f in reversed(found) if f["docket"] and f["name"]}
    for f in found:  # "Sandoz, 2025 WL 3470502, at *6": its docket number and court stand where the brief first cites it
        first = full.get((f["volume"], f["reporter"], f["page"]))
        if first and not f["short"] and not f["docket"] and (not f["name"] or f["name"] == first["name"]):
            f.update({k: first[k] for k in ("name", "docket")}, court=f["court"] or first["court"], year=f["year"] or first["year"])
    taken = [tuple(f["span"]) for f in found]
    for p in phantom_series(flat, taken):
        m = _YEAR.match(flat[p["span"][1]:p["span"][1] + 80])
        p.update({"page_text": str(p["page"]), "pin": None, "year": int(m.group(2)) if m else None,
                  "court": m.group(1).strip(" ,") if m else "", "name": _cited_name(flat, None, p["span"][0], broken(p["span"][0])), "parties": "",
                  "short_name": "", "short": False, "docket": ""})
        found.append(p)
    for f in found:
        a, b = f["span"]
        f["span"] = [at[a], at[b - 1] + 1]
    found.sort(key=lambda c: c["span"][0])
    cited = []
    for f in found:  # "162 S.W.2d at 215" is the case cited in full before it, whatever became of that citation's number
        if f["short"] and f["short_name"] and f["page"] and (whole := next((c for c in reversed(cited) if (c["volume"], c["reporter"]) == (f["volume"], f["reporter"])
                                                                         and c["page"] <= f["page"] and _letters(f["short_name"]) in _letters(c["name"])), None)):
            f["first"] = {k: whole.get(k) for k in ("text", "volume", "reporter", "page", "name", "parties", "short_name", "year", "short")}
        elif not f["short"] and f["page"] and f["name"]:
            cited.append(f)
    chain = []
    for f in [*found, None]:  # "388 U.S. 18, 87 S.Ct. 824, 17 L.Ed.2d 705 (1967)": one case, three citations
        if chain and (f is None or f["short"] or not _ONLY_PINS.fullmatch(text[chain[-1]["span"][1]:f["span"][0]])):
            for one in chain if len(chain) > 1 else ():
                one["beside"] = [{k: x[k] for k in ("text", "volume", "reporter", "page", "page_text")} for x in chain if x is not one]
                one["beside_year"] = chain[-1]["year"]
            chain = []
        if f and not f["short"]:
            chain.append(f)
    return found
