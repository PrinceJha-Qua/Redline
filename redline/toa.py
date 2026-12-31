"""Build a brief's table of authorities, and check the table it already has.

    python: toa.analyse(store, pages.read(data, "brief.pdf"))
    shell:  redline toa brief.pdf

An authority is a case, statute, rule, regulation, constitutional provision or one of a few kinds of
secondary source. Every place the brief cites it counts: the full citation, parallel citations, short forms
("Twombly, 550 U.S. at 556"), "Id." and "supra". Naming a case without citing it does not.

Rules find the citations; database queries give each case its verdict. No model decides anything here. Where
the brief can be read two ways, the page is reported as one to look at and never as an error.
"""
import re
from bisect import bisect_right
from collections import defaultdict

from eyecite import get_citations
from eyecite.models import FullJournalCitation, FullLawCitation

from .citations import _cited_name, name_tokens, names_agree
from .pages import ROMAN, label_order, roman_value, to_roman
from .verify import check

CASES, CONST, STATUTES, RULES, REGS, OTHER = CATEGORIES = (
    "Cases", "Constitutional Provisions", "Statutes", "Rules", "Regulations", "Other Authorities")

# ---- where the tables are ----------------------------------------------------------------------------

_CONTINUED = r"(?:\s*[(\-–—]*\s*(?:continued|cont[.'’]?d?\.?)\s*\)?)?"
_TOA_HEAD = re.compile(r"^\W*(?:(?:table|index)\s+of\s+(?:cited\s+)?(?:authorities|citations|cases)(?:\s+cited)?|authorities\s+cited)"
                       + _CONTINUED + r"\s?\d?(?:\s+pages?(?:\(s\))?)?\W*$|^\W*t{1,2}able\s+of\s+authorities[a-z ]{0,30}$", re.I)
_TOC_HEAD = re.compile(r"^\W*(?:table\s+of\s+contents|contents)" + _CONTINUED + r"(?:\s+pages?(?:\(s\))?)?\W*$", re.I)
_BODY_HEAD = re.compile(r"^\W*(?:[IVX\d]+\.\s+)?(?:introduction|(?:preliminary|jurisdictional|introductory)\s+statement|statement\s+(?:of|regarding|with)\b.*"
                        r"|summary\s+of\b.*|arguments?|memorandum\b.*|glossary.*|notice\s+of\b.*|corporate\s+disclosure.*|questions?\s+presented.*"
                        r"|issues?\s+presented.*|background|opinions?\s+below|jurisdiction|to\s+the\s+honorable.*|to\s+all\s+parties.*)\W*$", re.I)
_CATEGORY_WORDS = (r"cases?|statut\w+|rules?|regulations?|constitution\w*|provisions?|authorities|treatises?|articles?|legislative|history|"
                   r"materials?|secondary|sources?|books?|journals?|law|reviews?|miscellaneous|codes?|legislation|acts?|periodicals?|publications?|"
                   r"restatements?|administrative|decisions?|orders?|agency|court|docketed|unpublished|opinions?|pages?|page\(s\)|filings")
_CATEGORY_HEAD = re.compile(rf"^\W*(?:(?:{_CATEGORY_WORDS}|federal|state|other|u\.?\s?s\.?|united|states|supreme|and|of|the|&|local|treaties|foreign|california|new|york)"
                            rf"[\s,:/]*)+{_CONTINUED}\W*$", re.I)
_CATEGORY_NEEDS = re.compile(rf"\b(?:{_CATEGORY_WORDS})", re.I)

_PAGE = rf"(?:\d{{1,4}}|\b{ROMAN}\b)(?:\s*n\.?\s*\d+|\s*&\s*n\.?\s*\d+)?"
_PAGES = rf"(?:passim|\[update\]|{_PAGE}(?:\s*(?:,|;|&|-|–|—|\band\b)\s*(?:passim|{_PAGE}))*)"
_LEADER = r"(?:(?:\s*\.){3,}|\s*…+|\s*_{3,}|\s*\t+|\s{2,})[\s.…]*"
_ENTRY_END = re.compile(rf"(?P<lead>{_LEADER})(?P<pages>{_PAGES}),?\W{{0,3}}$", re.I)
_LOOSE_END = re.compile(rf"(?:(?<=\))|(?<=\d))(?P<lead>\s+)(?P<pages>passim|\d{{1,3}}(?:\s*,\s*\d{{1,3}})*),?\s*$", re.I)
_CODE_HEAD = re.compile(r"^\s*(?:\d{1,2}\s+U\.?\s?S\.?\s?C\.?|\d{1,2}\s+C\.?\s?F\.?\s?R\.?|(?:United\s+States\s+Code,\s+)?Fed\.\s*R\.\s*[A-Z][a-z]+\.(?:\s*P\.)?"
                        r"|Federal\s+Rules\s+of\s+[A-Z][a-z]+(?:\s+Procedure)?)\s*:?\s*$")
_ONLY_PAGES = re.compile(rf"^\s*(?P<pages>{_PAGES})\s*,?\s*$", re.I)


def _lines(text, start=0, end=None):
    pos, end = start, len(text) if end is None else end
    while pos < end:
        stop = text.find("\n", pos, end)
        stop = end if stop < 0 else stop
        yield pos, stop, text[pos:stop]
        pos = stop + 1


def _zone(brief, head, other):
    """(start, end) of the table under a heading that matches `head`: from the heading to its last entry.
    None when no heading is followed by lines that end in page numbers."""
    text = brief.text
    for at, stop, line in _lines(text):
        if not head.match(line):
            continue
        last, quiet = None, 0
        for a, b, ln in _lines(text, stop + 1):
            if not ln.strip():
                continue
            if _ENTRY_END.search(ln) or last and _ONLY_PAGES.match(ln):
                last, quiet = b, 0
            elif head.match(ln) or _is_category(ln):
                quiet = max(0, quiet - 1)
            elif other.match(ln) or _BODY_HEAD.match(ln):
                break
            else:
                quiet += 1
                if quiet > 14:
                    break
        if last is None:  # a table whose dot leaders were lost
            for a, b, ln in _lines(text, stop + 1):
                if ln.strip() and _BODY_HEAD.match(ln):
                    break
                if _LOOSE_END.search(ln):
                    last = b
                elif last and text.count("\n", last, a) > 5:
                    break
            if last and sum(1 for _, _, ln in _lines(text, stop + 1, last) if _LOOSE_END.search(ln)) < 3:
                last = None
        if last is not None:
            return at, _front_end(brief, last, head, other)
    return None


def _front_end(brief, last, head, other):
    """The end of a table that seems to end at `last`. In a PDF the page numbers can come apart from the entries;
    the table then runs on to the end of the pages before page 1, or to the next heading."""
    label = brief.page_at(last - 1)
    if brief.source not in ("printed", "labels") or label and label.isdigit():
        return last
    end = next((at for at, page in brief.marks if at >= last and page and page.isdigit()), last)
    for a, _, ln in _lines(brief.text, brief.text.find("\n", last) + 1 or end, end):
        if other.match(ln) or _BODY_HEAD.match(ln):
            return max(last, a - 1)
    return end


def _is_category(line):
    return bool(_CATEGORY_HEAD.match(line) and _CATEGORY_NEEDS.search(line)) and len(line.strip()) < 70


def _category_of(line):
    low = line.lower()
    for word, category in (("constitution", CONST), ("regulation", REGS), ("administrative", REGS), ("rule", RULES), ("statut", STATUTES),
                           ("code", STATUTES), ("legislation", STATUTES), ("secondary", OTHER), ("other", OTHER), ("treatise", OTHER), ("case", CASES)):
        if word in low:
            return category
    return None


def _page_list(text):
    """"5, 7-9 & n.3, passim" -> (["5", "7", "8", "9"], True)"""
    text = re.sub(r"&?\s*n\.?\s*\d+", "", text.lower())
    passim, out = "passim" in text, []
    for a, b in re.findall(rf"\b(\d{{1,4}}|{ROMAN})\b(?:\s*[-–—]\s*(\d{{1,4}}|{ROMAN})\b)?", text.replace("passim", " ")):
        if not a:
            continue
        out.append(a)
        if b and a.isdigit() == b.isdigit():
            lo, hi = (int(a), int(b)) if a.isdigit() else (roman_value(a), roman_value(b))
            if 0 < hi - lo <= 200:
                out += [str(n) if a.isdigit() else to_roman(n) for n in range(lo + 1, hi + 1)]
    return sorted(set(out), key=label_order), passim


def _entries(text, zone):
    """The entries of a table: their text, the pages they list and the heading they are under."""
    found, category, start, code, heading = [], None, None, "", ""
    rows = [r for r in _lines(text, *zone)][1:]
    loose = not any(_ENTRY_END.search(ln) for _, _, ln in rows)
    for a, b, line in rows:
        if not line.strip() or _TOA_HEAD.match(line) or re.match(r"^\W*(?:continued)?\W*(?:pages?(?:\(s\))?)?\W*$", line, re.I):
            continue
        if _CODE_HEAD.match(line):  # "17 U.S.C." over a list of its sections
            code, start = line.strip(" :") + " ", None
            continue
        m = _ENTRY_END.search(line) or (_LOOSE_END.search(line) if loose else None)
        only = _ONLY_PAGES.match(line)
        if only and start is None and found:  # the page list ran on to the next line
            more, passim = _page_list(only["pages"])
            found[-1]["pages"] = sorted(set(found[-1]["pages"]) | set(more), key=label_order)
            found[-1]["passim"] |= passim
        elif m or only:
            begin = a if start is None else start
            cut = a + (m.start("lead") if m else 0)
            pages, passim = _page_list((m or only)["pages"])
            said = re.sub(r"\s+", " ", text[begin:cut]).strip(" .")
            said = said.lstrip("*† ").rstrip(" .,")
            if code and re.match(r"§|\d+[\w.\-–]*(?:\(|$)|Rules?\s+\d", said):
                said = code + re.sub(r"^Rules?\s+", "", said)
            else:
                code = ""
            if said:
                found.append({"text": said, "pages": pages, "passim": passim, "category": category, "heading": heading})
            start = None
        elif start is None and _is_category(line):
            category, code, heading = _category_of(line) or category, "", _fold(line).replace(" continued", "")
        elif start is None:
            start = a
    return found


# ---- statutes, rules and the rest --------------------------------------------------------------------

_SUB = r"\((?:[a-z]{1,2}|[A-Z]{1,2}|\d{1,4}|[ivxl]{1,6}|[IVXL]{1,6}|aaa|bbb|ccc|\d[a-zA-Z])\)"  # "(b)(6)", but not "(HIPAA)"
_SEC = rf"\d+[A-Za-z]{{0,4}}(?:[-–.:]\d+[A-Za-z]{{0,3}})*(?:\s?{_SUB})*(?![\w])"
_NOT_NEXT = r"(?!\s+(?:U\.|C\.|F\.|S\.|Fed|Cal|N\.|L\.|Stat|days|years|months|percent))"
_ITEM = rf"(?:{_SEC}|(?:{_SUB})+){_NOT_NEXT}"
_LIST = rf"{_SEC}(?:\s*(?:,\s*and\s+|,\s*or\s+|,\s*&\s*|,\s*|\s+and\s+|\s+or\s+|\s*&\s*)(?:§+\s*)?{_ITEM})*"
_MARK = r"(?P<mark>§§?|[Ss]ections?|[Ss]ecs?\.|[Pp]arts?|[Pp]ts?\.)?\s*"
_ET_SEQ = r"(?P<seq>,?\s+et\.?\s+seq\b\.?)?"

_USC = re.compile(rf"\b(?P<title>\d{{1,2}})\s+U\.?\s?S\.?\s?C\.?(?:\s?[AS]\.)?\s*(?:Ann\.\s*)?{_MARK}(?P<list>{_LIST}){_ET_SEQ}")
_CFR = re.compile(rf"\b(?P<title>\d{{1,2}})\s+C\.?\s?F\.?\s?R\.?\s*{_MARK}(?P<list>{_LIST}){_ET_SEQ}")
_CPLR = re.compile(rf"\b(?:N\.?\s?Y\.?\s+)?(?:C\.\s?P\.\s?L\.\s?R\.|CPLR)\s*{_MARK}(?P<list>{_LIST})")
_CONST = re.compile(r"\b(?P<who>U\.\s?S\.|United\s+States|(?:[A-Z][a-z]+\.?\s){0,1}[A-Z][a-z]+\.?|[A-Z]\.\s?[A-Z]\.)\s+Const(?:itution|\.)?,?\s+"
                    r"(?:(?P<pre>pmbl\.?|preamble)|(?P<kind>art(?:icle|\.)?|amend(?:ment|s|ments)?\.?)\s*(?P<num>[IVXL]+|\d+)\b)"
                    r"(?P<rest>(?:,?\s*(?:§+|sec(?:tion|\.)|cl(?:ause|\.))\s*[\dIVX]+(?:\([a-z0-9]+\))*)*)", re.I)
_RULE_SETS = {"civ": "Fed. R. Civ. P.", "crim": "Fed. R. Crim. P.", "app": "Fed. R. App. P.", "bankr": "Fed. R. Bankr. P.", "evid": "Fed. R. Evid."}
_RULE = re.compile(rf"\b(?:F(?:ed(?:eral|\.)?|\.)\s*R(?:ules?|\.)\s*(?:of\s+)?(?P<set>Civ|Crim|App|Bankr|Evid)[a-z]*\.?(?:\s*P(?:rocedure|ro\.|roc\.|\.))?|(?P<frcp>FRCP|FRE|FRAP))"
                   rf"\s*(?:[Rr]ules?\s*)?(?P<list>{_LIST})")
_LOCAL = re.compile(rf"\b(?P<name>(?:Civ(?:il|\.)\s+)?(?:Local\s+(?:Civ(?:il|\.)\s+)?R(?:ule|\.)|L\.\s?R\.|Civ\.\s?L\.\s?R\.)|Sup\.\s?Ct\.\s?R\.|(?:\d+(?:st|nd|rd|th|d)|D\.C\.)\s+Cir\.\s+R\.)"
                    rf"\s*(?P<list>{_SEC})")
_BARE_RULE = re.compile(rf"(?:\b(?P<before>[A-Z][\w.’']*)\s+)?\bRules?\s+(?P<list>{_LIST})")
_BARE_SECTION = re.compile(rf"(?P<mark>§§?|\bSections?\b)\s*(?P<list>{_LIST})")
_NOT_THE_FEDERAL_RULES = {"Local", "SEC", "Court", "Model", "Circuit", "Exchange", "Civil", "Criminal", "Bankruptcy", "Commission", "FINRA",
                          "Conduct", "Professional", "State", "Evidence", "Appellate", "Board", "Standing", "NASD", "Superior", "FTC", "FCC"}
_RESTATEMENT = re.compile(r"\bRestatement\s+(?:\((?P<ed>First|Second|Third|Fourth|2d|3d)\)\s+)?(?:of\s+)?(?:the\s+)?(?P<of>[A-Z][\w'’]*(?:(?:\s+(?:of|and|the|&)|:|,)?\s+[A-Z][\w'’]*)*)"
                          r"(?:\s+\((?P<ed2>Second|Third|Fourth)\))?\s*§+\s*(?P<num>\d+[A-Z]?(?:\.\d+)?)")
_TREATISE = re.compile(r"\b(?P<said>(?:\d+[A-Z]?\s+)?(?:(?:[A-Z][\w.'’\-]*|&|of|the|and|et|al\.|in|on),?\s+){2,14}?)§+\s*(?P<num>\d+(?:[.:]\d+)*[A-Z]?)")
_TREATISE_WORDS = re.compile(r"\b(?:Fed(?:eral|\.)\s+Prac|Treatise|Practice|on\s+[A-Z][a-z]+|ON\s+[A-Z]{4,}|Antitrust\s+Law)")
_REPORT = re.compile(r"\b(?P<who>H\.\s?R\.|S\.)\s?(?:(?P<conf>Conf)\.\s?)?Rept?\.\s?(?:No\.\s?)?(?P<num>\d+[-–]\d+)")
_PUBLIC_LAW = re.compile(r"\bPub(?:lic|\.)\s?L(?:aw|\.)\s?(?:No\.\s?)?(?P<num>\d+[-–]\d+)(?:,\s*(?:§+\s*[\w()]+,\s*)?\d+\s+Stat\.\s+[\d,]+)?")
_FED_REG = re.compile(r"\b(?P<vol>\d+)\s+Fed\.\s?Reg\.\s+(?P<page>\d{1,3}(?:,\d{3})+|\d+)")

_HISTORY_WORD = re.compile(r"\b(?:aff|rev|cert|vacat|reh|modif|as\s+amended|amend|remand|overrul|superseded|report\s+and|adopt|appeal|abrogat)", re.I)
_YEAR_PAREN = re.compile(r"[^();]{0,60}?\(([^()]*\b(?:1[6-9]|20)\d\d)\)")

_ID = re.compile(r"\b(?:[Ii]d\.|[Ii]bid\.?)(?P<tail>(?:,?\s*(?:at\s+)?(?P<what>¶|§§?|[Ee]x\.)?\s*(?P<sec>[\w.()\-–]+)?)?)")
_SUPRA = re.compile(r"(?P<name>[A-Z][\w.'’&\-]*(?:\s+(?:v\.|of|the|&|and|[A-Z][\w.'’&\-]*)){0,7}),?\s+supra\b")
_RECORD = re.compile(r"\b(?:ECF|Dkt\.?|Doc\.|Docket|Compl\.|FAC|SAC|TAC|Decl\.|Declaration|Tr\.|Dep\.|Ex(?:h|s|hs)?\.\s*[A-Z\d]|Exhibit\s+[A-Z\d]|J\.?A\.?\s*\d|R\.\s*(?:at\s*)?\d|App\.\s*\d"
                     r"|Pet\.\s*App|A\.?R\.?\s*\d|Mot\.\s*(?:at\s*)?\d|Opp\.\s*(?:at\s*)?\d|Br\.\s*(?:at\s*)?\d|Aff\.\s*¶)|¶+\s*\d")
_QUOTING = re.compile(r"\((?:[^()]{0,40}\s)?(?:quoting|citing|discussing|cited\s+in|quoted\s+in|cf\.|see)\b[^()]*(?:\([^()]*\)[^()]*)*$", re.I)
_NICKNAME = re.compile(r"[^();]{0,40}(?:\([^()“\"]*\d{4}\)\s*)?\((?:(?:the|hereinafter,?)\s+)?(?:[“\"‘'](?:the\s+)?([^“”\"()]{2,30}?)[.,]?[”\"’']|([A-Z]{2,7}))\)")
_HISTORY = re.compile(r"[\s,\d\-–*&n.at]*(?:\((?:[^()]|\([^()]*\))*\)\s*)*[\s,(]*(?:and\s+)?(?:report\s+and\s+rec\w*\.?\s+|R\s?&\s?R\s+)?(?:adopt|appeal|aff|rev|cert|vacat|reh|modif|as\s+amended|amend|remand|overrul|superseded|judgment|opinion|appeal|on\s+reh|sub\s+nom|abrogat|petition|mandamus)[^;]*$", re.I)


def _split_section(section):
    """"1332(a)(1)" -> ("1332", "(a)(1)")"""
    section = re.sub(r"(\([a-z]\))\(l\)", r"\1(1)", re.sub(r"\s+", "", section).replace("–", "-"))  # "12(b)(l)": a mistyped 1
    cut = section.find("(")
    return (section, "") if cut < 0 else (section[:cut], section[cut:])


def _split_list(text, plural):
    """"1331, 1332(a), (d) and 1367" -> [("1331", ""), ("1332", "(a)"), ("1332", "(d)"), ("1367", "")]. Without a
    plural mark only the first item is the citation's: "28 U.S.C. § 1331 and 3 more"."""
    out = []
    for m in re.finditer(rf"{_SEC}|(?:{_SUB})+", text):
        item = re.sub(r"\s+", "", m.group(0))
        if item.startswith("("):
            if not re.fullmatch(r"[\s,&§]*(?:and|or)?[\s§]*", text[last:m.start()]):
                break
            base, groups = out[-1][0], re.findall(r"\(\w+\)", out[-1][1])
            kind = [x[1].isdigit() for x in groups]  # "12(b)(1) and (6)" is 12(b)(6); "1332(a) and (d)" is 1332(d)
            at = max((i for i, digit in enumerate(kind) if digit == item[1].isdigit()), default=len(groups))
            out.append((base, "".join(groups[:at]) + item))
        else:
            if out and not plural and "(" not in item:
                break
            out.append(_split_section(item))
        last = m.end()
    return out


def _fold(text):
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


class _Reader:
    """One pass over a brief (or over its table), collecting authorities and the places that cite them."""

    def __init__(self, text, cases, notes, hints=(), brief=None):
        self.text, self.flat, self.notes = text, re.sub(r"\s", " ", text), notes
        self.page_at = brief.page_at if brief else lambda offset: None
        self.mixed = bool(brief and brief.source != "word")  # footnotes sit between the lines of the body
        self.nicknames = defaultdict(set)  # "(“UCL”)" after a citation: what the brief calls it from then on
        self.authorities = {}
        self.later = set()  # case keys seen only as another case's later history
        self.alias = {}  # case key -> authority key
        self.refs = []   # {"start", "end", "key", "how", "sure"}
        self.unplaced, self.slips = [], []
        self.hints = {k: a for k, a in hints}  # provisions known from the table, or from the brief when reading the table
        self.taken = []
        self._cases(cases)
        self._provisions()
        self._short_provisions()
        self._id_and_supra()
        for r in self.refs:
            before = self.flat[max(0, r["from"] - 400):r["from"]]
            r["aside"] |= r["how"] != "id" and bool(_QUOTING.search(before))
        self.refs.sort(key=lambda r: r["start"])

    # ---- bookkeeping
    def _add(self, key, **facts):
        return self.authorities.setdefault(key, {"key": key, **facts})

    def _ref(self, start, end, key, how, sure=True, name="", aside=False):
        """`from` is where the citation starts, case name included: that page is the one a table gives."""
        begin = start
        words = re.findall(r"[\w.'’&\-]+", name)[:3]
        if words:
            at = [m.start() for m in re.finditer(r"\W+".join(map(re.escape, words)), self.flat[max(0, start - 260):start])]
            begin = max(0, start - 260) + at[-1] if at else start
        nick = _NICKNAME.match(self.flat[end:end + 160]) if how == "full" else None
        if nick:
            self.nicknames[key].add(nick[1] or nick[2])
        nick = re.search(r"\(([A-Z]{2,7})\),\s*$", self.flat[max(0, start - 14):start])
        if nick:  # "Int'l News Serv. v. Associated Press (INS), 248 U.S. 215"
            self.nicknames[key].add(nick[1])
        self.refs.append({"start": start, "end": end, "from": begin, "key": key, "how": how, "sure": sure, "aside": aside})
        self.taken.append((start, end))

    def _free(self, start, end):
        return not any(a < end and start < b for a, b in self.taken)

    # ---- cases
    def _cases(self, cases):
        flat, previous, shorts = self.flat, None, []
        for c in cases:
            start, end = c["span"]
            if c["short"]:
                shorts.append(c)
                previous = ("short", end)
                continue
            page = c["page_text"]
            if c["reporter"] == "WL" and len(page) < 4:  # a page or line number fell between "WL" and its number
                more = re.match(r"\s*(\d{5,8})\b", flat[end:end + 12])
                if not more:
                    self.unplaced.append({"start": start, "text": re.sub(r"\s+", " ", f"{c['name']}, {c['text']}"), "why": "unreadable"})
                    self.taken.append((start, end))
                    previous = None
                    continue
                page, end = more[1], end + more.end()
                c = {**c, "page_text": page, "page": int(page), "text": f"{c['volume']} WL {page}"}
            own = ("case", c["volume"], c["reporter"], page)
            real = c.get("case") or None
            key = self.alias.get(own) or (real and self.alias.get(("id", real["id"])))
            between = flat[previous[1]:start] if previous else ""
            parallel = previous and re.fullmatch(r"[\s,\d\-–—&*n.]*(?:at\s[\d\-–\s,]*)?", between) and len(between) < 60
            history = previous and len(between) < 160 and _HISTORY.match(between) and " v. " not in between
            # "aff'd sub nom. Opati v. Republic of Sudan, 140 S. Ct. 1601": a case of its own, cited as history
            trailing = previous and not history and len(between) < 220 and bool(_HISTORY.match(between))
            if previous and previous[0] == "short":
                if parallel:  # "594 U.S. at 425, 141 S. Ct. 2190": counted with the short form
                    self.taken.append((start, end))
                    continue
                parallel = history = trailing = False
            if parallel or history:
                key = previous[0]
            name, docket = _split_docket(_tidy_name(c["name"]))
            if not name and not (parallel or history):
                name, docket = self._name_before_docket(start)
            name = self._whole_name(name, start)
            if key is None and not name and not (parallel or history) and c["short_name"]:
                key = self._slip(c)  # "Popcornflix.com, 2023 WL 571522" for 2023 WL 5715222
                if key:
                    self._ref(start, end, key, "short", name=c["short_name"])
                    previous = None
                    continue
            if key is None:
                key = own
                self._add(key, category=CASES, name=name, docket=docket, cites=[], paren="", history="", real=real, check=c)
            a = self.authorities[key]
            self.alias.setdefault(own, key)
            if history:
                self.later.add(own)
            if real and not history:
                self.alias.setdefault(("id", real["id"]), key)
            if name and not a["name"] and not (parallel or history):
                a["name"], a["docket"] = name, docket
            if c["verdict"] == "FABRICATED" and not history:
                a["check"] = c
            elif a["check"]["verdict"] == "UNVERIFIABLE" and c["verdict"] == "VERIFIED" and not history:
                a["check"], a["real"] = c, real
            if not history:
                if c["text"] not in a["cites"] and (not a["paren"] or parallel):
                    a["cites"].append(re.sub(r"\s+", " ", c["text"]))
                paren = _YEAR_PAREN.match(flat[end:end + 140]) or re.match(r"[\s,\d\-–*&n.at]*\(([A-Z][^()\d]{2,24}\.?)\),", flat[end:end + 90])
                if paren and not a["paren"]:
                    a["paren"] = re.sub(r"\s+", " ", paren.group(1)).strip()
            else:
                word = _HISTORY_WORD.search(between)
                paren = _YEAR_PAREN.match(flat[end:end + 140])
                said = re.sub(r"\s+", " ", f"{between[word.start():] if word else ''}{c['text']}").strip()
                if word and said not in a["history"] and len(a["history"]) + len(said) < 200:
                    a["history"] += f", {said}" + (f" ({re.sub(chr(92) + 's+', ' ', paren[1])})" if paren else "")
            self._ref(start, end, key, "history" if history else "parallel" if parallel else "full", name=self._read_name(c) if not history else "", aside=bool(trailing or history))
            previous = (key, end)
        by_volume = defaultdict(list)
        for own, key in self.alias.items():
            if own[0] == "case" and str(own[3]).isdigit():
                by_volume[own[1], own[2]].append((int(own[3]), key))
        for c in shorts:
            start, end = c["span"]
            real = c.get("case") or None
            options = by_volume.get((c["volume"], c["reporter"]), [])
            if c["short_name"]:
                named = [o for o in options if names_agree(c["short_name"], self._names(o[1]))]
                options = named or options
            before = [o for o in options if c["page"] is None or o[0] <= c["page"]]
            keys = {k for _, k in before} or {k for _, k in options}
            key = real and self.alias.get(("id", real["id"])) or (max(before)[1] if before else None)
            if key:
                self._ref(start, end, key, "short", sure=len(keys) == 1, name=c["short_name"])
            else:
                self.unplaced.append({"start": start, "text": f"{c['short_name']}, {c['text']}".lstrip(", "), "why": "short_only"})
                self.taken.append((start, end))

    def _whole_name(self, name, start):
        """The name with what reading it left off: the last period ("Co.") and a first particle ("De La Fuente")."""
        near = re.sub(r"\s+", " ", self.flat[max(0, start - 300):start])
        at = near.rfind(name) if name else -1
        if at < 0:
            return name
        before = re.search(r"\b(?:(?:De|Del|La|Le|Les|Du|Des|Da|Di|Van|Von|Den|Der|El|St\.) )+$", near[:at])
        return (before[0] if before else "") + name + ("." if near[at + len(name):][:1] == "." else "")

    def _read_name(self, c):
        return _tidy_name(c["name"]) or c["short_name"] or self._name_before_docket(c["span"][0])[0]

    def _name_before_docket(self, start):
        """"Mollman v. Zoetop Bus. Co., No. CV 22-4128 PA (GJSx), 2022 WL 17207103": the name when a docket number
        with a parenthesis stands between it and the citation."""
        window = self.flat[max(0, start - 300):start]
        m = re.search(r",\s*((?:Case\s+|Civ\S*\s+(?:Action\s+)?|C\.\s?A\.\s+|Crim\.\s+|Master\s+File\s+)?Nos?\.\s[^;]{2,60}?),\s*$", window)
        if not m:
            return "", ""
        head = window[:m.start()] + ", "
        return _tidy_name(_cited_name(head, None, len(head))), re.sub(r"\s+", " ", m[1])

    def _slip(self, c):
        """The authority a named citation must mean although its number does not match the full citation's."""
        tokens = set(name_tokens(c["short_name"]))
        fits = [k for k, a in self.authorities.items() if a["category"] == CASES and tokens and tokens <= set(name_tokens(self._names(k)))
                and k[1] == c["volume"] and k[2] == c["reporter"]]
        if len(fits) != 1 or not str(fits[0][3]).isdigit() or not c["page"]:
            return None
        if "WL" in c["reporter"] or "LEXIS" in c["reporter"] or c["page"] < int(fits[0][3]):
            self.slips.append({"start": c["span"][0], "key": fits[0], "text": f"{c['short_name']}, {c['text']}"})
        return fits[0]

    def _pin_fits(self, key, pin):
        """Whether a page can be in the case: True, False, or None when Redline cannot tell."""
        if key[0] != "case" or not str(key[3]).isdigit() or "WL" in key[2] or "LEXIS" in key[2]:
            return None
        starts = [(int(own[3]), own) for own, k in self.alias.items() if k == key and own[0] == "case" and str(own[3]).isdigit()]
        real = self.authorities[key]["real"] or {}
        last = real.get("last_page") if real.get("first_page") == int(key[3]) else None
        return any(first <= pin <= (last if last and own == key else first + 250) for first, own in starts)

    def _names(self, key):
        a = self.authorities[key]
        return f"{a.get('name') or ''} {(a.get('real') or {}).get('name') or ''}"

    # ---- statutes, rules, regulations, constitutions, secondary sources
    def _provision(self, m, kind, code, category, base, sub, label, how="full", sure=True):
        """`aside`: "§ 1983 claim" and "Rule 12 motion" may be only a manner of speaking."""
        key = (kind, code, base, sub)
        self._add(key, category=category, name="", text=label)
        self._ref(m.start(), m.end(), key, how, sure, aside=how == "short")

    def _listed(self, m, kind, code, category, prefix, sign="§ "):
        plural = (m.groupdict().get("mark") or "") in ("§§", "Sections", "sections", "Parts", "parts", "pts.", "secs.", "Secs.") or "(" in m["list"]
        seq = m.groupdict().get("seq")
        items = _split_list(m["list"], plural)
        for base, sub in items:
            wide = re.fullmatch(r"(\d+)-(\d+)", base)
            mark = "§§ " if sign == "§ " and wide and int(wide[2]) > int(wide[1]) else sign
            tail = " et seq." if seq and (base, sub) == items[-1] else ""
            self._provision(m, kind, code, category, base, sub + tail, f"{prefix} {mark}{base}{sub}{tail}")

    def _provisions(self):
        flat = self.flat
        for m in _USC.finditer(flat):
            self._listed(m, "usc", m["title"], STATUTES, f"{m['title']} U.S.C.")
        for m in _CFR.finditer(flat):
            self._listed(m, "cfr", m["title"], REGS, f"{m['title']} C.F.R.", "pt. " if (m["mark"] or "").lower().startswith("p") else "§ ")
        for m in _CPLR.finditer(flat):
            self._listed(m, "cplr", "ny", STATUTES, "N.Y. C.P.L.R.")
        for m in _RULE.finditer(flat):
            which = (m["set"] or {"FRCP": "civ", "FRE": "evid", "FRAP": "app"}[m["frcp"]]).lower()
            self._listed(m, "rule", which, RULES, _RULE_SETS[which], "")
        for m in _LOCAL.finditer(flat):
            if self._free(*m.span()):
                name = re.sub(r"\s+", " ", m["name"])
                self._listed(m, "local", _fold(re.sub(r"\bRule\b", "R", name)), RULES, name, "")
                self.refs[-1]["sure"] = False  # often in a signature block or a certificate, which tables leave out
        for m in _CONST.finditer(flat):
            who = "U.S." if _fold(m["who"]) in ("u s", "united states") else re.sub(r"\s+", " ", m["who"])
            if m["pre"]:
                self._provision(m, "const", who, CONST, "pmbl", "", f"{who} Const. pmbl.")
                continue
            num = m["num"].upper()
            num = to_roman(int(num)).upper() if num.isdigit() and who == "U.S." else num
            part = "art." if m["kind"].lower().startswith("art") else "amend."
            rest = "".join(f", {'§' if x[0] in '§sS' else 'cl.'} {n}" for x, n in
                           re.findall(r"(§+|sec\w*\.?|cl\w*\.?)\s*([\dIVX]+(?:\([a-z0-9]+\))*)", m["rest"], re.I))
            self._provision(m, "const", who, CONST, f"{part} {num}", rest, f"{who} Const. {part} {num}{rest}")
        for m in _RESTATEMENT.finditer(flat):
            ed = {"2d": "Second", "3d": "Third"}.get(m["ed"], m["ed"] or m["ed2"])
            of = re.sub(r"\s+", " ", m["of"])
            self._provision(m, "restatement", f"{ed} {_fold(of)}", OTHER, m["num"], "",
                            f"Restatement{f' ({ed})' if ed else ''} of {'the ' if of.startswith('Law') else ''}{of} § {m['num']}")
        for m in _REPORT.finditer(flat):
            house = "H.R." if m["who"].startswith("H") else "S."
            conf = " Conf." if m["conf"] else ""
            num = m["num"].replace("–", "-")
            self._provision(m, "report", house + conf, OTHER, num, "", f"{house}{conf} Rep. No. {num}")
        for m in _PUBLIC_LAW.finditer(flat):
            num = m["num"].replace("–", "-")
            self._provision(m, "publaw", "", STATUTES, num, "", re.sub(r"\s+", " ", m.group(0)))
        for m in _FED_REG.finditer(flat):
            page = m["page"].replace(",", "")
            self._provision(m, "fedreg", m["vol"], REGS, page, "", f"{m['vol']} Fed. Reg. {int(page):,}")
        for c in get_citations(flat):
            start, end = c.span()
            if isinstance(c, (FullLawCitation, FullJournalCitation)) and self._free(start, end):
                self._from_eyecite(c, start, end)
        for m in _TREATISE.finditer(flat):
            if self._free(*m.span()) and _TREATISE_WORDS.search(m["said"]) and not re.search(r"Plaintiff|Defendant|Court", m["said"]):
                said = re.sub(r"\s+", " ", m.group(0)).strip()
                said = re.sub(r"^(?:See|Accord|Cf\.|Compare|But|also|generally|,|\s)+(?=[A-Z\d])", "", said)
                words = [w for w in _fold(said).split() if len(w) > 3 and not w.isdigit()]
                self._provision(m, "treatise", words[-1] if words else "", OTHER, m["num"], "", said)

    def _from_eyecite(self, c, start, end):
        said = re.sub(r"\s+", " ", c.matched_text()).strip(" ,;")
        if isinstance(c, FullJournalCitation):
            name = _article(self.flat, start)
            key = ("journal", _fold(c.groups.get("reporter", "")), str(c.groups.get("volume")), str(c.groups.get("page")))
            year = re.match(r"[^();]{0,40}\(((?:[A-Z][a-z]+\.?\s)?\d{4})\)", self.flat[end:end + 70])
            self._add(key, category=OTHER, name="", text=(f"{name}, " if name else "") + said + (f" ({year[1]})" if year else ""))
            self._ref(start, end, key, "full")
            return
        section = str(c.groups.get("section") or "")
        if not section:
            return
        more = re.match(rf"(?:\s?{_SUB})+", self.flat[end:end + 40])
        sub = re.sub(r"\s", "", more.group(0)) if more else ""
        base, inner = _split_section(section.strip(" ,."))
        code = said[:said.rfind(section)].strip(" §,") if section in said else said
        regulation = re.search(r"\bRegs?\b|Admin", code)
        self._provision(_Span(start, end + (more.end() if more else 0)), "state", re.sub(r"\bl$", "law", _fold(code)), REGS if regulation else STATUTES, base,
                        inner + sub, said.strip(" .") + sub)

    def _short_provisions(self):
        """"Rule 12(b)(6)" and "§ 1983", read back to the provision they shorten."""
        rules, sections = defaultdict(set), defaultdict(set)
        known = {**self.hints, **self.authorities}
        for kind, code, base, _ in (k for k in known if len(k) == 4 and k[0] != "case"):
            if kind == "rule":
                rules[base].add(code)
            elif kind in ("usc", "cfr", "state", "cplr"):
                sections[base].add((kind, code))
        sets = {code for codes in rules.values() for code in codes}
        for m in _BARE_RULE.finditer(self.flat):
            if not self._free(m.start("list"), m.end("list")) or m["before"] and m["before"].rstrip(".’'s") in _NOT_THE_FEDERAL_RULES:
                continue
            for base, sub in _split_list(m["list"], "(" in m["list"] or "Rules" in m.group(0)):
                codes, sure = rules.get(base) or set(), True
                if not codes and base.isdigit():
                    codes, sure = {c for c in sets if (c == "evid") == (int(base) > 100)}, False
                if len(codes) == 1:
                    code = next(iter(codes))
                    self._provision(_Span(m.start("list") - 5, m.end("list")), "rule", code, RULES, base, sub, f"{_RULE_SETS[code]} {base}{sub}", "short", sure)
        for m in _BARE_SECTION.finditer(self.flat):
            if not self._free(*m.span()):
                continue
            for base, sub in _split_list(m["list"], m["mark"] in ("§§", "Sections")):
                homes = sections.get(base) or set()
                if len(homes) == 1:
                    kind, code = next(iter(homes))
                    like = next(a for k, a in known.items() if k[:3] == (kind, code, base))
                    label = like["text"][:like["text"].rfind(base) + len(base)] + sub
                    self._provision(m, kind, code, like["category"], base, sub, label, "short", m["mark"].startswith("§"))

    # ---- Id. and supra
    def _id_and_supra(self):
        flat = self.flat
        named = [(k, set(name_tokens(self._names(k)))) for k, a in self.authorities.items() if a["category"] == CASES]
        for m in _SUPRA.finditer(flat):
            words = m["name"].split(" ")
            for i in range(len(words)):  # "In Twombly, supra": drop words from the left until a case fits
                tokens = set(name_tokens(" ".join(words[i:])))
                fits = [k for k, have in named if tokens and tokens <= have]
                if fits:
                    if self._free(m.start(), m.end()):
                        self._ref(m.start(), m.end(), fits[0], "supra", sure=len(fits) == 1)
                    break
        # What each Id. points back to: the last authority or record cite before it, in the same run of text.
        points = sorted([(r["start"], r["end"], r) for r in self.refs if r["how"] not in ("history",)], key=lambda p: (p[0], p[1]))
        points += [(m.start(), m.end(), None) for m in _RECORD.finditer(flat) if self._free(m.start(), m.end())]
        points.sort(key=lambda p: p[0])
        ids = [m for m in _ID.finditer(flat) if self._free(m.start(), m.start() + 3)]
        starts, resolved = [p[0] for p in points], {}
        for m in ids:
            low = self.notes if m.start() >= self.notes else 0
            i = bisect_right(starts, m.start()) - 1
            previous = next((p for p in reversed(list(resolved.values())) if p[0] >= low), None)
            while i >= 0 and points[i][0] >= low:
                a, b, ref = points[i]
                if ref and _QUOTING.search(flat[max(low, a - 400):a]) and ")" in flat[b:m.start()]:
                    i -= 1  # "(quoting Conley v. Gibson, ...)": Id. means the case that did the quoting
                    continue
                break
            target = points[i] if i >= 0 and points[i][0] >= low else None
            if previous and (target is None or previous[0] > target[0]):
                target = previous
            if m["what"] and m["what"][0] in "¶Ee":
                resolved[m.start()] = (m.start(), m.end(), None)
                continue
            if not target or target[2] is None:
                resolved[m.start()] = (m.start(), m.end(), None)
                continue
            _, came_after, ref = target
            # Several authorities in a row, or a long way back: a reader would have to look.
            group = [p for p in points[max(0, i - 3):i] if p[2] and p[2]["key"] != ref["key"] and ";" in flat[p[1]:ref["start"]]
                     and "." not in re.sub(r"\b\w{1,6}\.", "", flat[p[1]:ref["start"]])]
            pin = re.match(r"\d+", m["sec"] or "") if not m["what"] else None
            fits = self._pin_fits(ref["key"], int(pin.group(0))) if pin else None
            if fits is False:  # "Id. at 882" after 808 F.2d 204 points to something Redline did not read
                resolved[m.start()] = (m.start(), m.end(), None)
                continue
            crosses = self.page_at(came_after) != self.page_at(m.start()) and self.mixed
            sure = ref["sure"] and not group and m.start() - came_after < 1500 and (fits or not crosses)
            end = m.start() + 3
            key = ref["key"]
            if m["what"] and m["what"][0] == "§" and m["sec"]:
                found = _split_list(m["sec"], False)
                if key[0] in ("usc", "cfr", "state") and found:
                    base, sub = found[0]
                    like = self.authorities[key]
                    label = like["text"][:like["text"].rfind(key[2])] + base + sub
                    self._add((key[0], key[1], base, sub), category=like["category"], name="", text=label)
                    key, end = (key[0], key[1], base, sub), m.end()
            new = {"start": m.start(), "end": end, "from": m.start(), "key": key, "how": "id", "sure": sure, "aside": False}
            self.refs.append(new)
            resolved[m.start()] = (m.start(), end, new)


class _Span:
    def __init__(self, start, end):
        self._at = (start, end)

    def start(self):
        return self._at[0]

    def end(self):
        return self._at[1]


def _tidy_name(name):
    name = re.sub(r"(?<=\w)- (?=\w)", "-", name or "")  # a hyphen at the end of a line
    name = re.sub(r"^(?:E\.\s?g\.|See|Cf\.|Accord)[,\s]+", "", re.sub(r"\s+", " ", name or "").strip(" ,"))
    if " v. " not in name and re.search(r"(?:\b[a-z]{3,}\b\s+){3}", name):
        return ""  # a sentence, not a name
    return re.split(r",\s*\d+\s+[A-Z][\w.]*\s?(?:[\w.]+\s)?\d", name)[0].strip(" ,")


def _split_docket(name):
    m = re.search(r",\s*(?:(?:Case|Civ(?:il|\.)(?:\s+Action)?|C\.A\.|Crim\.)\s*)?(?:Nos?\.|Case)\s*\S*\d.*$", name)
    return (name[:m.start()].strip(" ,"), m.group(0).strip(" ,")) if m else (name, "")


def _article(flat, start):
    """The author and title before a journal citation, back to the sentence or signal before it."""
    window = flat[max(0, start - 220):start].rstrip(" ,")
    cut = max([window.rfind(x) + len(x) for x in ("; ", " See ", " see ", ") ", " Cf. ", " Accord ", "(citing ", "(quoting ") if x in window] or [-1])
    window = re.sub(r"\s+", " ", window[cut:] if cut >= 0 else "").strip(" ,.")
    return window if 8 < len(window) < 200 and window[:1].isupper() else ""


# ---- putting the table together ----------------------------------------------------------------------

def _natural(text):
    return [(0, int(x), "") if x.isdigit() else (1, 0, x) for x in re.findall(r"\d+|[a-z]+", text.lower())]


def _alphabetical(name):
    return re.sub(r"[^a-z0-9 ]", "", name.lower().replace("&", "and"))


def _title(a):
    """An authority as the table prints it: (the part in italics, the rest)."""
    if a["category"] != CASES:
        return "", a["text"]
    name = a["name"] or (a["real"] or {}).get("name") or ""
    cite = ", ".join(x for x in (a["docket"], ", ".join(a["cites"])) if x) + (f" ({a['paren']})" if a["paren"] else "") + a["history"]
    return name, cite


def _joined(a):
    return ", ".join(x for x in _title(a) if x)


def _sort_key(a):
    name, rest = _title(a)
    return (CATEGORIES.index(a["category"]), _alphabetical(name) if name else "", _natural(rest))


def _masked(text, keep):
    """`text` with everything outside the kept stretches blanked, so that offsets do not move."""
    out, pos = [], 0
    for a, b in keep:
        out += [re.sub(r"[^\n]", " ", text[pos:a]), text[a:b]]
        pos = b
    return "".join(out + [re.sub(r"[^\n]", " ", text[pos:])])


_DOCKET_LETTERS = re.compile(r"(\bNos?\.\s[^,;()]{0,30}\d)\s([A-Z]{2,4})(?=[,\s(])")


def _check(store, text, as_of):
    """The case citations in `text`. The judge's initials in "No. CV 22-4128 PA, 2022 WL 17207103" are tied to the
    number first, or "4128 PA" reads as a page of the Pennsylvania reports and hides the real citation."""
    return check(store, _DOCKET_LETTERS.sub(r"\1_\2", text), as_of)["citations"]


def _keep_outside(length, zones):
    pos, keep = 0, []
    for a, b in sorted(z for z in zones if z):
        if a > pos:
            keep.append((pos, a))
        pos = max(pos, b)
    return keep + [(pos, length)]


def _pages(brief, refs, sure=None):
    found = {brief.page_at(r["from"]) for r in refs if sure is None or r["sure"] == sure}
    return sorted(found - {None}, key=label_order)


def analyse(store, brief, as_of=None):
    """The table of authorities of `brief`, and what is wrong with the table already in it (if there is one)."""
    text = brief.text
    if not text.strip():
        raise ValueError("There is no text in this file, so there is no table to build.")
    toa, toc = _zone(brief, _TOA_HEAD, _TOC_HEAD), _zone(brief, _TOC_HEAD, _TOA_HEAD)
    if toa and toc and toc[0] < toa[0] < toc[1]:
        toc = (toc[0], toa[0])
    body = _masked(text, _keep_outside(len(text), (toa, toc)))
    entries = _entries(text, toa) if toa else []
    listed = _read_entries(store, entries, as_of)
    read = _Reader(body, _check(store, body, as_of), brief.notes, _provisions_of(listed), brief)
    if any(not e["keys"] for e in entries):  # "Rule 12(b)(6)" alone, which the brief itself makes clear
        listed = _read_entries(store, entries, as_of, _provisions_of(read))
    front = toa[1] if toa else 0  # a citation on the cover or in a notice before the table is not the brief's
    refs = defaultdict(list)
    early = defaultdict(list)
    for r in read.refs:
        (refs if r["start"] >= front else early)[r["key"]].append(r)

    authorities = []
    for key, a in read.authorities.items():
        if not refs[key]:
            continue
        name, rest = _title(a)
        sure = _pages(brief, refs[key], True)
        row = {"category": a["category"], "name": name, "cite": rest, "text": ", ".join(x for x in (name, rest) if x),
               "pages": _pages(brief, refs[key]), "unsure_pages": [p for p in _pages(brief, refs[key], False) if p not in sure],
               "times": len({r["start"] for r in refs[key] if r["how"] != "parallel"}) or len(refs[key]), "verdict": None}
        if a["category"] == CASES:
            c = a["check"]
            row |= {"verdict": c["verdict"], "status": c["status"], "reason": c["reason"], "case": a["real"]}
        authorities.append((_sort_key(a), row, key))
    authorities.sort(key=lambda x: x[0])
    rows = [r for _, r, _ in authorities]
    result = {
        "pages": {"known": brief.paged, "source": brief.source, "count": brief.page_count},
        "authorities": rows,
        "unplaced": [{"text": u["text"], "page": brief.page_at(u["start"])} for u in read.unplaced if u["start"] >= front],
        "table": None,
        "problems": _case_problems(rows) + [_problem("cite_differs", "error", _joined(read.authorities[x["key"]]), f"The brief also cites this as {x['text']}"
                                            + (f", on page {brief.page_at(x['start'])}." if brief.page_at(x["start"]) else "."), pages=[]) for x in read.slips],
    }
    if toa:
        result["table"] = _check_table(brief, toa, entries, listed, read, refs, early, authorities, result)
    order = {"error": 0, "look": 1}
    result["problems"].sort(key=lambda p: order[p["level"]])
    result["ok"] = not any(p["level"] == "error" for p in result["problems"])
    return result, {"reader": read, "refs": refs, "toa": toa, "toc": toc, "keys": [k for _, _, k in authorities]}


def _problem(kind, level, entry, message, **more):
    return {"kind": kind, "level": level, "entry": entry, "message": message, **more}


def _case_problems(rows):
    out = []
    for r in rows:
        if r["verdict"] == "FABRICATED":
            out.append(_problem("fabricated", "error", r["text"], r["reason"], pages=r["pages"]))
        elif r.get("status") in ("overruled", "overruled in part"):
            out.append(_problem("overruled", "look", r["text"], r["reason"], pages=r["pages"]))
    return out


def _near_pages(brief, r):
    """The pages a citation touches. One that starts a page of a PDF may have begun on the page before, above
    the footnotes; then either page is right."""
    pages = [brief.page_at(r["from"]), brief.page_at(r["end"] - 1)]
    if brief.source != "word" and r["from"] > 3 and brief.page_at(r["from"] - 3) != pages[0]:
        pages.append(brief.page_at(r["from"] - 3))
    return pages


def _runs_on_to(brief, r):
    """The page after a citation's own, when what follows the citation in the same sentence runs on to it. Offices
    that mark the whole passage list both pages."""
    at = r["end"]
    paren = _YEAR_PAREN.match(brief.text[at:at + 140])
    stop = next((m[0] for m in brief.marks if m[0] >= at), None)
    if brief.source == "word" or stop is None or stop - at > 500:
        return None
    rest = brief.text[at + (paren.end() if paren else 0):stop]
    return None if re.search(r"[.?!][”\"’)\]]*(?:\s+[A-Z(]|\s*$)", rest) else brief.page_at(stop)


def _say(pages):
    return ("page " if len(pages) == 1 else "pages ") + ", ".join(pages)


def _covers(entry_key, key):
    """How closely a table entry's provision covers one cited in the brief: 0 (not at all), or more when closer."""
    if entry_key == key:
        return 1000
    if entry_key[0] != key[0] or entry_key[1] != key[1] or len(entry_key) != 4 or entry_key[0] in ("case", "journal"):
        return 0
    seq = "et seq." in entry_key[3]
    mine, its = entry_key[3].replace(" et seq.", ""), key[3].replace(" et seq.", "")
    wide = re.fullmatch(r"(\d+)-(\d+)", entry_key[2])
    number = re.match(r"\d+", key[2])
    if entry_key[2] == key[2]:
        return 100 + len(mine) if its.startswith(mine) else 50 if mine.startswith(its) else 0
    if seq and (key[2].startswith(entry_key[2]) or number and re.match(r"\d+", entry_key[2]) and 0 <= int(number[0]) - int(re.match(r"\d+", entry_key[2])[0]) <= 60):
        return 10
    if wide and number and int(wide[1]) <= int(number[0]) <= int(wide[2]):
        return 20
    return 0


def _provisions_of(reader):
    return [(k, a) for k, a in reader.authorities.items() if len(k) == 4 and k[0] in ("usc", "cfr", "state", "cplr", "rule")] if reader else []


def _read_entries(store, entries, as_of, hints=()):
    """Read each entry of a table as citations: its `keys`, first the authority it lists."""
    if not entries:
        return None
    text = ""
    for e in entries:
        e["at"] = (len(text), len(text) + len(e["text"]))
        text += e["text"] + " ;\n"
    listed = _Reader(text, _check(store, text, as_of), len(text), hints)
    for e in entries:
        inside = [r for r in listed.refs if e["at"][0] <= r["start"] < e["at"][1] and r["how"] != "id"]
        e["keys"] = list(dict.fromkeys(r["key"] for r in inside))
        e["reads"] = {k: listed.authorities[k] for k in e["keys"]}
    return listed


def _entry_name(e):
    """The case name an entry starts with, whether or not Redline could read its citation."""
    k = next((k for k in e["keys"] if e["reads"][k]["category"] == CASES), None)
    return k and e["reads"][k]["name"] or re.split(r",\s*(?=(?:Case\s+)?Nos?\.|\d)", e["text"])[0]


def _check_table(brief, zone, entries, listed, read, refs, early, authorities, result):
    problems = result["problems"]
    row_of = {key: row for _, row, key in authorities}
    scrambled = sum(1 for e in entries if sum(e["reads"][k]["category"] == CASES and k not in read.later for k in e["keys"]) > 1) >= 3

    whole = _fold(brief.text[zone[0]:zone[1]])

    # 1. Match every authority in the brief to the entry that covers it.
    entry_of, loose, matched = {}, set(), defaultdict(list)
    for key, row in row_of.items():
        a = read.authorities[key]
        if a["category"] == CASES:
            theirs = {listed.alias[own] for own, k in read.alias.items() if k == key and own in listed.alias}
            hit = next((e for e in entries if theirs & set(e["keys"][:1])), None) or next((e for e in entries if theirs & set(e["keys"])), None)
            if hit and (not theirs & set(hit["keys"][:1]) or hit["keys"][0] in read.later):
                loose.add(key)  # "overruled by Fogerty v. Fantasy" inside another case's entry
        else:
            best = max(((max((_covers(k, key) for k in e["keys"]), default=0), -i) for i, e in enumerate(entries)), default=(0, 0))
            hit = entries[-best[1]] if best[0] else None
            if best[0] and best[0] < 100:
                loose.add(key)
        if hit:
            entry_of[key] = hit
            matched[id(hit)].append(key)

    # 2. A case in the brief with no entry, and an entry with no citation, may be one case cited two ways.
    unmatched = [e for e in entries if not matched[id(e)]]
    for key, row in row_of.items():
        if key in entry_of or row["category"] != CASES or not row["name"]:
            continue
        for e in unmatched:
            if not matched[id(e)] and (e["category"] == CASES or " v. " in e["text"]) and _same_case_name(_entry_name(e), row["name"]):
                entry_of[key] = e
                matched[id(e)].append(key)
                problems.append(_problem("cite_differs", "error", e["text"], f"The table and the brief cite this case differently. The brief has {row['cite']}.",
                                         pages=row["pages"]))
                break

    _check_citation_text(entries, matched, loose, read, problems)

    # 3. Missing from the table, or never cited.
    for key, row in row_of.items():
        if key in entry_of:
            continue
        sure = [r for r in refs[key] if r["sure"]]
        if _mentioned_as_text(entries, row) or scrambled and _fold(row["cite"]) in whole:
            continue
        where = f" on {_say(row['pages'])}" if row["pages"] else ""
        if all(r["aside"] for r in refs[key]) and row["category"] == CASES:
            problems.append(_problem("missing", "look", row["text"], f"The brief cites this{where}, only inside another citation (\"quoting\", \"citing\", \"aff'd\"). "
                                     "The table does not list it; some offices leave these out.", pages=row["pages"]))
        elif any(not r["aside"] for r in sure) and (row["name"] or row["category"] != CASES):
            problems.append(_problem("missing", "error", row["text"], f"The brief cites this{where}, but the table does not list it.", pages=row["pages"]))
        else:
            problems.append(_problem("missing", "look", row["text"], f"The brief seems to cite this{where}, and the table does not list it.", pages=row["pages"]))
    flat_body = _fold(read.text)
    for e in entries:
        if matched[id(e)] or scrambled or any(e["keys"][:1] == x["keys"][:1] != [] for x in entries if matched[id(x)]):
            continue  # the second entry for the same authority
        words = _fold(e["text"]).split()
        if e["keys"] and any(early.get(k) for k in read.authorities if any(_covers(x, k) for x in e["keys"])):
            continue
        found = " ".join(words[:5]) in flat_body if len(words) >= 5 else False
        name = _entry_name(e) if " v. " in e["text"] else ""
        if e["keys"] and not name and e["reads"][e["keys"][0]]["category"] != CASES:
            problems.append(_problem("never_cited", "look", e["text"], "Redline finds no citation to this in the brief. The brief may use another name for it.", pages=e["pages"]))
        elif e["keys"] and not found and not (name and _fold(name) in flat_body):
            problems.append(_problem("never_cited", "error", e["text"], "The table lists this, but the brief never cites it.", pages=e["pages"]))
        elif e["keys"]:
            problems.append(_problem("never_cited", "look", e["text"], "The brief names this, but Redline found no citation to it.", pages=e["pages"]))
        elif found:
            pass  # a website or an article: named in the brief, and listed under "unread"
        else:
            problems.append(_problem("not_read", "look", e["text"], "Redline could not match this entry to the brief. Check it by hand.", pages=e["pages"]))

    # 4. The page numbers.
    counts = {"right": 0, "wrong": 0}
    if scrambled:
        problems.append(_problem("not_compared", "look", "The whole table", "In this PDF the table's page numbers come apart from its entries, so Redline could "
                                 "not compare the pages. The Word file works better."))
    elif brief.paged:
        _check_pages(brief, entries, matched, loose, read, refs, early, problems, counts)
    if not scrambled:
        _check_shape(entries, problems)
    e_rows = [{"text": e["text"], "pages": e["pages"], "passim": e["passim"], "category": e["category"], "matched": bool(matched[id(e)])} for e in entries]
    return {"entries": e_rows, "count": len(entries), "matched": sum(e["matched"] for e in e_rows), "pages_checked": counts["right"] + counts["wrong"],
            "pages_right": counts["right"], "unread": [e["text"] for e in entries if not e["keys"] and not matched[id(e)]]}


def _same_case_name(a, b):
    ta, tb = set(name_tokens(a)), set(name_tokens(b))
    return bool(ta and tb) and len(ta & tb) >= max(1, min(len(ta), len(tb)) * 0.6) and names_agree(a, b)


def _mentioned_as_text(entries, row):
    """An entry Redline could not read as a citation, but which contains this authority's text."""
    want = _fold(row["cite"])
    return any(not e["keys"] and want and want in _fold(e["text"]) for e in entries)


def _check_citation_text(entries, matched, loose, read, problems):
    """The year and the name in an entry, against the brief's own full citation."""
    for e in entries:
        for key in matched[id(e)]:
            a = read.authorities[key]
            k = next((k for k in e["keys"] if e["reads"][k]["category"] == CASES), None)
            if a["category"] != CASES or not k or key in loose:
                continue
            t = e["reads"][k]
            years = [re.search(r"\d{4}$", x["paren"]) for x in (t, a)]
            if all(years) and k == key and years[0][0] != years[1][0]:
                problems.append(_problem("year_differs", "error", e["text"], f"The table says {years[0][0]}; the brief says {years[1][0]}."))
            if k == key and t["name"] and a["name"] and not names_agree(t["name"], a["name"]) and not names_agree(a["name"], t["name"]):
                problems.append(_problem("name_differs", "error", e["text"], f"The brief calls the case at this citation {a['name']}."))


def _check_pages(brief, entries, matched, loose, read, refs, early, problems, counts):
    last = max((int(m[1]) for m in brief.marks if m[1] and m[1].isdigit()), default=0)
    work = []
    for e in entries:
        keys = matched[id(e)]
        if not keys:
            continue
        must = {p for k in keys if k not in loose for p in _pages(brief, [r for r in refs[k] if not r["aside"]], True)}
        near = [p for k in keys for r in refs[k] + early.get(k, []) for p in [*_near_pages(brief, r), _runs_on_to(brief, r)]]
        may = set(near) - {None}
        must -= {brief.page_at(r["from"]) for k in keys for r in refs[k] if len(_near_pages(brief, r)) > 2}
        work.append((e, must, may))
    # A table made before a late edit is often off by the same number of pages throughout.
    def score(shift):
        return sum(1 for e, _, may in work for p in e["pages"] if p.isdigit() and str(int(p) + shift) in may)
    total = sum(1 for e, _, _ in work for p in e["pages"] if p.isdigit())
    if brief.source in ("labels", "counted") and total >= 5 and score(0) < 0.6 * total:
        problems.append(_problem("not_compared", "look", "The whole table", "Redline could not find the page numbers printed on this brief, so it could not "
                                 "compare the pages. The Word file works better."))
        return
    best = max(range(-6, 7), key=lambda s: (score(s), -abs(s)))
    if best and total >= 5 and score(best) >= 0.7 * total and score(best) >= 1.5 * score(0) + 2:
        n = abs(best)
        problems.append(_problem("shifted", "error", "The whole table", f"The page numbers are {n} page{'s' if n > 1 else ''} too {'low' if best > 0 else 'high'} throughout. "
                                 "The table was probably made before the brief's page breaks moved. Update it, then check it again."))
        counts["wrong"] = total
        return
    names = {}
    for e, must, may in work:
        given = set(e["pages"])
        if not given and not e["passim"]:
            continue  # _check_shape reports a missing page list
        if e["passim"]:
            counts["right"] += len(given)
            if len(may) < 5:
                problems.append(_problem("passim", "look", e["text"], f"\"Passim\" covers only {_say(sorted(may, key=label_order))}. Many courts want the pages listed."
                                         if may else "\"Passim\" hides which pages cite this.", pages=sorted(may, key=label_order)))
            continue
        missing = sorted(must - given, key=label_order)
        extra = sorted(given - may, key=label_order)
        named = [p for p in extra if _named_on(brief, read, p, matched[id(e)], names, _entry_name(e) if " v. " in e["text"] else "")]
        wrong = [p for p in extra if p not in named]
        beyond = [p for p in wrong if p.isdigit() and int(p) > last]
        counts["right"] += len(given & may)
        counts["wrong"] += len(wrong) + len(missing)
        if not missing and not wrong:
            continue
        said = []
        if missing:
            said.append(f"The brief also cites this on {_say(missing)}.")
        if wrong:
            said.append(f"Redline finds no citation to it on {_say(wrong)}" + (f"; the brief ends at page {last}." if beyond else "."))
        # A statute is often called by its name ("the UCL") on pages that do not give its number.
        named_only = not missing and all(read.authorities[k]["category"] != CASES for k in matched[id(e)])
        if named_only:
            said.append("The brief may use another name for it there.")
        problems.append(_problem("wrong_pages", "look" if named_only else "error", e["text"], " ".join(said), listed=e["pages"], found=sorted(may, key=label_order),
                                 missing=missing, extra=wrong))


_COMMON_WORDS = frozenset("united states state city county town village board department dept commission company corp insurance bank national american "
                          "association assn school university court from with that this people commonwealth district center group services systems international "
                          "commc general federal health medical education labs technologies holdings partners plaintiff defendant motion brief".split())


def _named_on(brief, read, page, keys, cache, entry_name):
    """Whether a page names the authority without citing it, which some tables count."""
    if not cache:
        starts = [m[0] for m in brief.marks] + [len(brief.text)]
        for i, (_, label) in enumerate(brief.marks):
            cache[label] = cache.get(label, "") + " " + _fold(read.text[starts[i]:starts[i + 1]])
    on = f" {cache.get(page, '')} "
    for k in keys:
        a = read.authorities[k]
        if any(f" {_fold(n)} " in on for n in read.nicknames[k]):
            return True
        if a["category"] == CASES:
            words = set(re.findall(r"[a-z]{4,}", _fold(f"{_title(a)[0]} {entry_name}"))) - _COMMON_WORDS
            if any(f" {w} " in on for w in words):
                return True
        elif len(k) == 4 and f" {_fold(str(k[2]))} " in on:
            return True
    return False


def _check_shape(entries, problems):
    seen = {}
    if entries and all(not e["pages"] and not e["passim"] for e in entries):
        problems.append(_problem("not_updated", "error", "The whole table", "The page numbers have not been filled in yet. Open the brief in Word, "
                                 "select everything (Ctrl+A) and press F9."))
        return
    for e in entries:
        if len(e["keys"]) == 1 and e["reads"][e["keys"][0]]["category"] == CASES:
            if e["keys"][0] in seen:
                problems.append(_problem("duplicate", "error", e["text"], "The table lists this case twice."))
            seen[e["keys"][0]] = e
        if not e["pages"] and not e["passim"]:
            problems.append(_problem("no_pages", "error", e["text"], "The table gives no page for this."))
    free = re.compile(r"^(?:in re|ex parte|(?:in the )?matter of|united states|the |state|people|commonwealth|u\.?s\.? )", re.I)
    cases = [e for e in entries if e["category"] == CASES and e["keys"] and not free.match(e["text"])]
    for a, b in zip(cases, cases[1:]):
        spaced = [re.sub(r"[^a-z0-9]+", " ", t["text"].lower()) for t in (a, b)]  # offices differ on "G.S." and "A'Lor"
        if _alphabetical(a["text"])[:6] > _alphabetical(b["text"])[:6] and spaced[0][:6] > spaced[1][:6] and a["heading"] == b["heading"] and entries.index(b) == entries.index(a) + 1:
            problems.append(_problem("order", "look", b["text"], f"Out of alphabetical order: it comes after {_title(a['reads'][a['keys'][0]])[0] or a['text']}."))
