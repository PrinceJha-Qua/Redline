"""Does a quotation appear in the case it is credited to?

    MATCHES       the words are in the opinion, allowing for changes the brief marks ("[t]he", ". . .")
    ALTERED       the passage is there, but the words differ and the brief does not say so
    WRONG_CASE    the words are not in the cited case; they are in another case the brief cites
    NOT_FOUND     the words are not in Redline's copy of the opinion
    NOT_CHECKED   Redline cannot tell: no copy of the opinion, or no certainty about which case is quoted

When the brief also names a page, `pin` says whether the words are on it: ON_PAGE, WRONG_PAGE (with the page they are
on), NO_PAGE, or NOT_CHECKED with the reason.

This is a comparison of words, not a judgment. No language model takes part, and whether the case supports the
point is a different question that Redline does not answer. As with citations, a wrong accusation is worse than a
miss: NOT_FOUND needs the quotation to be tied to one case by the way the sentence is written.

Capitals, punctuation, spacing and hyphens are not compared. Everything else is.
"""
import re
import unicodedata
from bisect import bisect_right
from difflib import SequenceMatcher

from .citations import _NOISE, without_margin
from .opinions import CITE, CITED, END, PAGE
from .slip import note_numbers, over_a_page, running, with_citations_marked, without_page_ends

MIN_WORDS = 5          # a shorter phrase that is missing proves little: it may not be a quotation of the case at all
MIN_SHARE = 0.6        # of the quotation's words, found in order in one passage, before it is called ALTERED
UNSURE_SHARE = 0.8     # the same, when the sentence does not make clear which case is quoted
SKIP = 400             # the most opinion words one ellipsis may stand for
MAX_QUOTE_WORDS = 600
FULL_PAGE = 700        # letters: a printed page has 2,000 or more, so a copy with fewer for each of the case's pages is not the whole opinion

# ---- reading quotations out of a brief --------------------------------------------------------------------

_PARAGRAPH = re.compile(r"\n[^\S\n]*\n")


def _paragraphs(text):
    at = 0
    for m in _PARAGRAPH.finditer(text):
        yield at, m.start()
        at = m.end()
    yield at, len(text)


def quotations(text):
    """[start, end] of the words inside each pair of double quotation marks. A mark that never closes in its
    paragraph is skipped, so one stray mark cannot turn the rest of the brief inside out."""
    out = []
    for a, b in _paragraphs(text):
        opened, depth = None, 0
        for m in re.finditer(r'[“”"]', text[a:b]):
            i, mark = a + m.start(), m.group()
            before, after = text[i - 1:i] if i > a else " ", text[i + 1:i + 2] if i + 1 < b else " "
            if mark == '"':
                opens = bool(re.match(r"[\s(\[—–\-‘'*_]", before)) and not after.isspace()
                if opened is not None and (not opens or after in ".,;:)"):
                    mark = "”"
                elif opened is None and opens:
                    mark = "“"
                else:
                    continue
            if mark == "“":
                if opened is None:
                    opened, depth = i + 1, 1
                elif text[opened - 1] == "“" and m.group() == "“":
                    depth += 1
            elif opened is not None:
                depth -= 1
                if depth <= 0:
                    if text[opened:i].strip():
                        out.append((opened, i))
                    opened = None
    return out


# ---- which case a quotation is credited to -----------------------------------------------------------------

_SIGNAL = r"(?:see|also|e\.g\.|cf\.|accord|but|quoting|citing|in|and|or|id\.|generally)"
_ONLY_PUNCTUATION = re.compile(rf"[\s.,;:!?’'”\")\]*_—–-]*(?:\d{{1,3}}(?=\s))?(?:\s*\((?:emphas|citation|internal|alteration|footnote|quotation|omission|cleaned)[^)]*\)[\s.,;]*)*"
                               rf"(?:{_SIGNAL}[\s,.*_]*)*", re.I)
_ID = re.compile(r"\b(?:Id|Ibid)\s?\.(?:,?\s*at\s+(?P<pin>\d+(?:\s*[-–—]\s*\d+)?))?", re.I)
# Something other than a case that a quotation may come from: statutes, rules, records, briefs, books.
_OTHER_SOURCE = re.compile(r"\bU\.\s?S\.\s?C|\bC\.\s?F\.\s?R|§|¶|\bFed\.\s?R\b|\bConst\.|\bStat\.|\bCong\.|\bRestatement\b|\bL\.\s?Rev\b|\bL\.\s?J\.|\bDictionary\b"
                           r"|\b(?:Compl|Dkt|Doc|ECF|Ex|Exh|Decl|Dep|Aff|Tr|App|Br|Mot|Mem|Opp|Reg)s?\.\s?(?:Nos?\.?\s?)?(?:[A-Z]\b|\d|at\b)|\bECF\b|\bJ\.?A\.?\s\d|\bDE\s\d|\bPage\s?ID\b|\bWL\s+\d|\bOpp['’]n\b")
_SENTENCE_END = re.compile(r"[a-z\])”\"’]{2}[.?!][”\"’)]*\s+(?=[A-Z“\"])")
# Words that say the quotation is someone else's: a party, a witness, a filing.
_SOMEONE_ELSE = re.compile(r"\b(?:testif\w+|acknowledg\w+|alleg\w+|argu\w+|contend\w*|claims? that|assert\w*|plaintiffs?|defendants?|petitioners?|respondents?|"
                           r"appell\w+|expert|complaint|statute|contract|agreement|policy|email|letter)\b[^.]{0,60}$", re.I)
_COURT_SAID = re.compile(r"[\s,]*(?:(?:in which|where|and)\s+)?(?:(?:the|this|our)\s+(?:\w+\s+){0,3}(?:court|circuit|justices|majority|panel)|(?:chief\s+)?justice\s+\w+|it)\s+(?:\w+\s+){0,2}"
                   r"(?:held|holds|holding|explain(?:s|ed|ing)|stat(?:es|ed|ing)|wr(?:ote|ites|iting)|reason(?:s|ed|ing)|observ(?:es|ed|ing)|said|says|"
                   r"not(?:es|ed|ing)|conclud(?:es|ed|ing)|found|finding|rul(?:es|ed|ing)|recogniz(?:es|ed|ing)|describ(?:es|ed|ing)|instruct(?:s|ed|ing)|"
                   r"caution(?:s|ed|ing)|emphasiz(?:es|ed|ing)|declar(?:es|ed|ing)|warn(?:s|ed|ing)|defin(?:es|ed|ing)|requir(?:es|ed|ing)|quoting|"
                   r"reaffirm(?:s|ed|ing)|announc(?:es|ed|ing)|stress(?:es|ed|ing)|clarif(?:ies|ied|ying)|put it)\b[^.;()]{0,80}", re.I)
_PARALLEL_GAP = re.compile(r"(?:,\s*(?:at\s+)?[\d\s,&*–—-]*(?:\s*n{1,2}\.\s?\d+)?)?[\s,]*")
_QUOTING = re.compile(r"\b(?:quoting|citing|cited in|quoted in)\s+(?:\w+\s+)?$", re.I)
# "aff'd, 561 U.S. 358 (2010)": what follows is still about the case before.
_HISTORY = re.compile(r"(?:\b(?:aff|rev)['’]d|\b(?:affirmed|reversed|vacated|remanded|overruled|abrogated|superseded|modified|amended|cert\.|certiorari|recognized))\b[^()“”\"]{0,80}$", re.I)
# "262 F. Supp. 3d 943 (N.D. Cal. 2017), aff'd, 745 F. App'x 8": the words may be from either opinion
_ON_APPEAL = re.compile(r"^[\s,;]*(?:\w+\s+){0,3}?(?:(?:aff|rev)['’]d|affirmed|reversed|vacated|remanded|modified|amended|opinion after)\b(?![^()]*\bcert)", re.I)
_IN_PARENS = re.compile(r"[\s,.;]*(?:\([^()]*\)[\s,.]*)*\([^()“\"]*[“\"]?")
_WEAK_SIGNAL = re.compile(r"\b(?:in|cf|also|accord|but|e\.g|generally|compare)\b", re.I)
_YEAR_PAREN = re.compile(r"[^()\n]{0,40}\((?:[^()]*?)\b(?:1[6-9]|20)\d\d\)")


# "..." In re Smith, 2021 WL 3116331 (citing Roe): the case named right after the words is the one they are from.
_NAMED_NEXT = re.compile(r"[\s.,;:!?’'”\")\]*_]*(?:\((?:citations?|internal|emphasis|footnotes?|cleaned)[^)]*\)[\s.,;]*)?(?:See,?\s+(?:e\.g\.,\s+)?)?"
                         r"(?:In\s+re\s+[A-Z]|[A-Z][^\s;()“”\"]*\s+(?:[^\s;()“”\"]+\s+){0,9}?v\.\s+[A-Z])")
# "Article I of the Constitution states that '...'", "Under that regulation, '...'": the words are those of the law.
_LAW_SAYS = re.compile(r"(?:\b(?:Constitution|Amendment|Clause|Rule|Section|statute|regulation|Act|Code|Article)\b[^.;“”]{0,60}(?:[“(][^“”()]*[”)]+[^.;“”]{0,20})?"
                       r"\b(?:states?|provides?|says?|reads?|declares?)(?:\s+(?:in\s+\w+\s+part|that))*"
                       r"|\b(?:under|in)\s+(?:that|this)\s+(?:regulation|statute|section|rule|act))[\s,:]*[“\"]?\s*$", re.I)


# "Rule 37(e) applies when information '...'": a rule whose words courts do not often put in their own. Not Rule 8, 9, 12 or 56: what a brief
# quotes about those is usually a case.
_A_RULE = re.compile(r"\b(?:Rule|Fed\.\s?R\.\s?(?:Civ|Crim|Evid|App|Bankr)\.?\s?(?:P\.)?)\s?(?!(?:8|9|12|56)\b)\d{1,4}(?:\.\d+)?(?:\(\w{1,3}\))*[^.;“”\"]{0,70}[“\"]?\s*$")
# What joins the citations of one string: "; see also", ". Accord", " (quoting"
_STRING = re.compile(r"[\s;.,)]*(?:\((?:[^()“”\"]|\([^()]*\))*\)[\s;.,]*)*(?:\(?(?:see|also|accord|cf|e\.g|and|quoting|citing|in turn|internal|quotation marks omitted|alterations? in original)\b[\s.,;]*)*", re.I)


def _beside(text, event, events):
    """The citations that stand in one string with the one a quotation is credited to: "..." Garcia; see also Arizona Dream Act. Also the one
    after "quoting". The words before such a string may be from any of them."""
    out, last = [], event
    for e in events[events.index(event) + 1:]:
        gap = text[last["end"]:e["start"]]
        if not _STRING.fullmatch(gap) or re.search(r"\.\s+(?:See|Cf\.)\s+(?!also)", gap):  # a new sentence
            break
        if e["cite"] is not None and e["cite"] != event["cite"]:
            out.append(e["cite"])
        last = e
    return out


def _events(text, citations):
    """The case citations in order, each with where its name starts and where its year ends, and every "Id." tied to
    the citation it repeats. A parallel citation ("127 S. Ct. 1955") belongs to the one before it. A citation inside
    another's parenthetical, or after "quoting", is `nested`: "Id." never refers to it."""
    out = []
    for i, c in enumerate(citations):
        a, b = c["span"]
        year = _YEAR_PAREN.match(text, b)
        end = year.end() if year else b
        if out and _PARALLEL_GAP.fullmatch(text[out[-1]["bare"]:a]):
            last = out[-1]
            last["bare"], last["end"] = b, end
            if not citations[last["cite"]].get("case") and c.get("case"):
                last["cite"], last["pins"], last["notes"] = i, _pins(_after_page(text, c)), _footnotes(_after_page(text, c))
            continue
        name = c.get("name") or c.get("short_name") or ""
        at = text.rfind(name, max(0, a - len(name) - 40), a) if name else -1
        if at < 0 and " v. " in name:  # the name wraps over a line in the brief
            m = list(re.finditer(re.escape(name.split(" v. ")[0]).replace(r"\ ", r"\s+") + r"\s+v\.\s", text[max(0, a - 200):a]))
            at = max(0, a - 200) + m[-1].start() if m else -1
        out.append({"start": at if at >= 0 else a, "end": end, "bare": b, "cite": i, "id": False,
                    "pins": _pins(_after_page(text, c)), "notes": _footnotes(_after_page(text, c))})
    for m in _ID.finditer(text):
        if any(e["start"] <= m.start() < e["end"] for e in out):
            continue
        out.append({"start": m.start(), "end": m.end(), "cite": None, "id": True, "pins": _pins(text[m.start("pin"):m.end() + 60]) if m.group("pin") else [],
                    "notes": _footnotes(text[m.start("pin"):m.end() + 60]) if m.group("pin") else [],
                    "record": bool(re.match(r"\s*,?\s*(?:¶|§|\d)", text[m.end():m.end() + 5].split("\n\n")[0]))})
    out.sort(key=lambda e: e["start"])
    last, prior = None, None  # the last citation "Id." could mean, and the event just before
    for e in out:
        between = text[prior["end"]:e["start"]] if prior else ""
        e["nested"] = bool(prior and "\n\n" not in between
                           and (between.count("(") > between.count(")") or _QUOTING.search(between)
                                or prior["nested"] and ")" not in between and re.fullmatch(r"[\s;,]*(?:and\s*)?", between)))
        history = bool(prior and "\n\n" not in between and _HISTORY.search(between))
        if history and not e["id"] and prior["cite"] is not None and _ON_APPEAL.match(between):
            prior["later"] = e["cite"]
        e["nested"] = e["nested"] or history
        e["sure"] = not e["id"] and not history
        e["quoted"] = bool(prior and "\n\n" not in between and _QUOTING.search(between))
        if e["id"] and last is not None and last["cite"] is not None and not e["record"] \
                and not _OTHER_SOURCE.search(text[last["end"]:e["start"]]) and _within(e["pins"], citations[last["cite"]]):
            e["cite"] = last["cite"]
            e["sure"] = last is prior and last["sure"] and bool(e["pins"]) and "\n\n" not in text[last["end"]:e["start"]]
            # "Id. at 136 ... Id. at 138 ... after Lyons, 461 U.S. 95 (1983), ... Id. at 137": the report quoted all along, not Lyons
            if e["pins"] and any(o["id"] and o["cite"] is None and o["start"] < last["start"] and last["start"] - o["start"] < 3000
                                 and any(abs(x - y) <= 5 for x, _ in o["pins"] for y, _ in e["pins"]) for o in out):
                e["sure"] = False
        if not e["nested"]:
            last = e
        prior = e
    return out


def _within(pins, cite):
    """ "Id. at 664" cannot repeat a citation to a case that ends on page 82."""
    case = cite.get("case")
    if not pins or not case or not case.get("last_page"):
        return True
    return all(case["first_page"] <= a <= case["last_page"] for a, _ in pins)


def _sentence(before):
    """The start of the sentence that a quotation interrupts."""
    return before[max((m.end() for m in _SENTENCE_END.finditer(before)), default=0):]


def _after_page(text, cite):
    """What follows "550 U.S. 544" or "550 U.S. at": the span of a citation may already hold part of the page numbers."""
    a, b = cite["span"]
    if cite.get("short"):
        m = re.search(r"\bat\b", text[a:b])
        return text[a + m.end():b + 60] if m else ""
    last = list(re.finditer(rf"\b{re.escape(str(cite.get('page') or ''))}\b", text[a:b])) if cite.get("page") else []
    return text[a + last[0].end():b + 60] if last else text[b:b + 60]


_BOOK = re.compile(r"[A-Z][A-Za-z]{0,5}\.")


def _pins(after):
    """The pages a citation points to: ", 555-57, 570 (2007)" -> [(555, 557), (570, 570)]."""
    after = re.sub(r"\s*\bnn?\.\s?\d+(?:\s*[-–—]\s*\d+)?", "", after)  # "at 243 n.13"
    stop = re.search(r"[(;A-Za-z]", after)
    out = []
    pages = after[:stop.start()] if stop else after
    if stop and _BOOK.match(after, stop.start()):  # "at 83, 123 S.Ct. 588": 123 is a volume, not a page
        pages = re.sub(r"\d+\s*$", "", pages)
    for m in re.finditer(r"(\d+)(?:\s*[-–—]\s*(\d+))?", pages):
        first, last = m.group(1), m.group(2)
        last = first[:len(first) - len(last)] + last if last and len(last) < len(first) else last or first
        out.append((int(first), max(int(first), int(last))))
    return out


def _footnotes(after):
    """The footnotes a citation points to: ", 193 n. 12 (1976)" -> ["12"]."""
    stop = re.search(r"[(;]|[A-Z]", after)
    return re.findall(r"\bn{1,2}\.\s?(\d+)", after[:stop.start()] if stop else after)


def _closes(gap):
    """Whether a parenthesis that was open before `gap` ends in it, even if others open after: `...") (citing `."""
    depth = 0
    for ch in gap:
        depth += (ch == "(") - (ch == ")")
        if depth < 0:
            return True
    return False


def _attribute(text, a, b, events, bounds):
    """(event, certain): the citation a quotation at [a, b] is credited to, and whether the sentence leaves no doubt.
    `certain` is None when the sentence says that the words are from somewhere else: nothing is held against the brief then."""
    event, certain = _nearest(text, a, b, events, bounds)
    if event:
        told = _LAW_SAYS.search(" ".join(text[max(bounds[0], a - 200):a].split()))
        named = _NAMED_NEXT.match(text, b, min(len(text), b + 200))
        if told or not certain and named and not any(named.start() <= e["start"] < named.end() + 5 for e in events):
            certain = None
    return event, certain


def _nearest(text, a, b, events, bounds):
    lo, hi = bounds
    before = [e for e in events if lo <= e["start"] and e["end"] <= a]
    after = next((e for e in events if e["start"] >= b), None)
    inside = [e for e in events if e["start"] < b and e["end"] > a]
    if inside or re.search(r"\sv\.\s[^.;]{2,60}$", text[a:b].rstrip(" ,.")):
        return None, False  # the quotation holds the citation, or the case name before it: someone is writing about the case
    if before:
        gap = text[before[-1]["end"]:a]
        if _IN_PARENS.fullmatch(gap) and not _OTHER_SOURCE.search(gap):
            # Smith v. Jones, 1 U.S. 1 (1990) (unlike Roe, which held that "..." Roe, 2 U.S. at 5)
            if after and "(" in gap and not after["id"] and after["cite"] != before[-1]["cite"] and re.fullmatch(r"[\s.,!?’'”\"*_]*", text[b:after["start"]]):
                return after, after["sure"]
            # Smith v. Jones, 1 U.S. 1 (1990) (dismissing claims that Amazon "misled millions." Compl. ¶ 2)
            if _OTHER_SOURCE.search(re.split(r"\)(?![^(]*\))", text[b:min(hi, b + 30)])[0]):
                return before[-1], False
            # Smith v. Jones, 1 U.S. 1 (1990) (holding that "..."). After "Smith, quoting Roe (...)" the words may be either's.
            return before[-1], before[-1]["sure"] and not before[-1]["quoted"]
    gap = text[b:after["start"]] if after else ""
    # Smith v. Jones, 1 U.S. 1 (1990) (vacating where "..." an arbitrator "..."), citing Roe v. Doe: still Smith's words
    since = text[before[-1]["end"]:a] if before else ""
    enclosed = _closes(gap) and any(s.count("(") > s.count(")") for s in (text[lo:a], since))
    if after and after["start"] <= hi + 2 and not enclosed:
        if _ONLY_PUNCTUATION.fullmatch(gap):
            # "..." A; B: the words may be from either
            k = events.index(after) + 1
            string = k < len(events) and re.fullmatch(r"\s*;\s*", text[after["end"]:events[k]["start"]])
            subject = re.match(r"\s+(?!and\b|or\b)[a-z]", text[after["end"]:after["end"] + 12])  # "..." Smith, 1 U.S. 1 (1990) shows why
            return after, after["sure"] and not string and not subject and not _WEAK_SIGNAL.search(gap) and not _SOMEONE_ELSE.search(_sentence(text[lo:a]))  # "..." Smith v. Jones, 1 U.S. 1 (1990)
        body = gap.lstrip(" .,;:!?”\"’')\n")
        if not _SENTENCE_END.search(" xx" + gap.rstrip() + " ") and not _SENTENCE_END.search(gap) and not _OTHER_SOURCE.search(gap) and len(body) < 400 \
                and not re.match(r"[”\"’)]*[.?!][”\"’)]*\s+[A-Z“\"]", text[b - 1:b + 6] if text[b - 1] in ".?!" else gap):
            return after, False      # both "..." and "..." come before the citation
    if before and not _OTHER_SOURCE.search(text[before[-1]["end"]:a]) and not _OTHER_SOURCE.search(text[b:min(hi, b + 25)]):
        gap, tail = text[before[-1]["end"]:a], text[b:min(hi, b + 120)]
        followed = re.match(r"[\s.,;”\"’')]*(?:\(|[A-Z]{2,}\b|[A-Z]\w*\.)", tail) or after and after["start"] < min(hi, b + 250)
        return before[-1], bool(before[-1]["sure"] and not before[-1]["nested"] and _COURT_SAID.fullmatch(gap)
                                and not followed and not _OTHER_SOURCE.search(tail))
    return None, False


# ---- words ---------------------------------------------------------------------------------------------------

_WORD = re.compile(r"[^\W_]+(?:[.,](?=\d)\d+)*|[§&$%]")
_SAME = {"&": "and", "§": "section"}
_BRACKET = re.compile(r"(?:(?<=\w)(?=\[)|(?=\[\w*\]\w))\[(\w*)\]")
# "court's", "gov't", "O'Connor". Longer on both sides ("speech'under") is two words and a stray mark from the scan.
_APOSTROPHE = re.compile(r"(?<=\w)['’‘](?=\w{1,2}\b)|(?<=\b\w)['’‘](?=\w)|(?<=\b\w\w)['’‘](?=\w)")
_STRAY_BRACKET = re.compile(r"(?<=[a-z])\](?=[a-z]{2})")  # "c]ear": the scan read an l as a bracket


def _plain(word):
    word = unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode().lower().replace(",", "") or word.lower()
    return _SAME.get(word, word)


_GAP = re.compile(r"(?:\.\s*){3,}|…|(?:\*\s*){3,}")
_NOTE = re.compile(r"[(\[](?:internal |some |second |first )?(?:citations?|quotation marks?|quotations?|footnotes?|emphasis|sic|cleaned up)\b[^)\]]*[)\]]", re.I)


_LOST = re.compile(r"(?<=[a-z])\?(?=[a-z])|(?<=[A-Za-z])[^\x00-\u02ff]{1,2}(?=[A-Za-z])|(?<![^\W_])[^\x00-\u02ff](?=[a-z])")


def _tokens(quote):
    """A quotation as the words to look for: ("word", w, raw), ("part", start, end, raw) for a word the brief altered
    in brackets ("[T]he", "claim[s]"), and ("gap", most, raw) for an ellipsis or bracketed words."""
    # A PDF can hold a joined "Th" or "ft" as a character that means nothing: "\u0e60e right" is "[?]e right".
    quote = _LOST.sub(lambda m: "[?]" if m.group() == "?" or unicodedata.category(m.group()[0]) in ("Cn", "Co") else m.group(), quote)
    quote = _APOSTROPHE.sub("", re.sub(r"(?<=\])['’]s\b", "", _NOTE.sub(" ", _NOISE.sub("", quote))))
    quote = re.sub(r"(?<=\])\d{1,2}\b", "", quote)  # "composition[]6": the number of a footnote
    quote = re.sub(r"\[(\w+)\)", r"[\1]", quote)  # "[including)": the scan read the closing bracket as a parenthesis
    quote = re.sub(r"\[([^\s\[\]]+)(?=[^\[\]]*(?:\[|$))", r"[\1]", quote)  # "[plaintiff's integrity": the bracket is never closed
    quote = re.sub(r"(?<=\w)\[[?!.;:]\](?=\W|$)", "", quote)  # "multiple jurisdictions[?]": only the punctuation is the brief's
    out, at = [], 0

    def gap(most, raw):
        if out and out[-1][0] == "gap":
            most, raw = max(most, out.pop()[1]), raw
        out.append(("gap", most, raw))

    token = re.compile(rf"(?P<gap>{_GAP.pattern})|(?P<mixed>[^\W_]*(?:\[[^\[\]]*\][^\W_]*)+)|(?P<word>{_WORD.pattern})")
    while m := token.search(quote, at):
        at = m.end()
        if m.group("gap"):
            gap(SKIP, m.group().strip())
        elif m.group("mixed"):
            raw = m.group()
            outside = re.split(r"\[[^\[\]]*\]", raw)
            inside = re.findall(r"\[([^\[\]]*)\]", raw)
            if not "".join(outside):  # "[the defendant]" stands for words of the brief's own
                gap(SKIP if _GAP.search(inside[0]) else 15, raw)
            elif re.fullmatch(r"[^\W_]+\[,\]", raw):  # "statement of facts[,] have" for "facts that they have"
                out.append(("word", _plain(outside[0]), outside[0]))
                gap(3, raw)
            elif not "".join(inside).strip() and outside[0] and outside[-1]:  # "can[]not": the space was taken out
                out.append(("word", _plain("".join(outside)), "".join(outside)))
            elif re.search(r"\w\s+\w", inside[0]) and outside[0]:  # "abridg[e a defendant's] right"
                out.append(("part", _plain(outside[0]), "", outside[0]))
                gap(15, raw)
            else:
                out.append(("part", _plain(outside[0]) if outside[0] else "", _plain(outside[-1]) if outside[-1] else "", raw))
                if not outside[-1] and not "".join(inside).strip():  # "specific[ ] facts" for "specifically plead facts"
                    gap(4, raw)
        else:
            out.append(("word", _plain(m.group()), m.group()))
    return out


def pattern(quote):
    """The tokens of a quotation, without an ellipsis or bracketed words before the first word or after the last."""
    out = _tokens(quote)
    while out and out[0][0] == "gap":
        out.pop(0)
    while out and out[-1][0] == "gap":
        out.pop()
    return out


_OPENS = re.compile(r"(?:(?<=[\s(\[—–-])|^)[‘“'\"](?=[\w\[(.…])")
_SHUTS = re.compile(r"(?<=\S)[’”'\"](?=[\s.,;:)\]—–-]|$)")


def _inner(quote):
    """The words inside quotation marks within the quotation, where there are words outside them too."""
    out, at = [], 0
    while m := _OPENS.search(quote, at):
        end = _SHUTS.search(quote, m.end())
        at = end.end() if end else len(quote)
        out.append(quote[m.end():end.start() if end else at])
    return out if sum(len(x) for x in out) < len(quote) - 8 else []


class _Text:
    """The words of one part of an opinion (or one footnote), with the page each is on."""

    def __init__(self, text, page, part, note=None):
        self.part, self.note, self.marks = part, note, None  # marks: in a court's own PDF, the numbers of its footnotes
        self.words, self.raw, self.cited, self.page, self.at = [], [], [], [], []
        citing, last = False, 0
        flat, starts, shift = [], [0], [0]
        # The marks are taken out first, so a word broken by a page number is whole again.
        marks, size = [], 0
        for m in re.finditer(f"{PAGE}(\\d+){END}|{CITE}|{CITED}", text):
            flat.append(text[last:m.start()])
            size += m.start() - last
            marks.append((size, m.group()[0], int(m.group(1)) if m.group(1) else 0))
            last = m.end()
        flat.append(text[last:])
        self.flat = "".join(flat)
        n = 0
        # same length, so places still match: an apostrophe or an editor's bracket inside a word does not end it
        searched = _BRACKET.sub(lambda m: "\x00" + m.group(1) + "\x00", _APOSTROPHE.sub("\x00", self.flat))
        searched = _STRAY_BRACKET.sub(lambda m: "]" if "[" in searched[max(0, m.start() - 80):m.start()] else "l", searched)
        for m in re.finditer(r"[^\W_]+(?:\x00+[^\W_]+)*(?:[.,](?=\d)\d+)*|[§&$%]", searched):
            while n < len(marks) and marks[n][0] <= m.start():
                _, kind, number = marks[n]
                page, citing = (number, citing) if kind == PAGE else (page, kind == CITE)
                n += 1
            self.words.append(_plain(m.group().replace("\x00", "")))
            self.raw.append(self.flat[m.start():m.end()])
            self.cited.append(citing)
            self.page.append(page)
            self.at.append((m.start(), m.end()))
        self.where = {}
        for i, w in enumerate(self.words):
            self.where.setdefault(w, []).append(i)

    def hyphenated(self, i):
        """Whether only a hyphen stands between word i and the next: a line end of the printed page ("gov-ernment")."""
        return i + 1 < len(self.at) and self.flat[self.at[i][1]:self.at[i + 1][0]] == "-"

    def passage(self, a, b):
        return " ".join(self.flat[self.at[a][0]:self.at[b][1]].split())


def _moved(opinion, case):
    """What to add to the page numbers in an opinion's text to get the pages courts cite. A few volumes were numbered wrongly when they were
    scanned: the store has the right pages (ingest/renumber.py), and the case's id still has the scan's. None when no number does it."""
    scan = re.match(r"[^:]+:\d+:(\d+)", case["id"]) if case else None
    by = case["first_page"] - int(scan[1]) if scan and case.get("first_page") else 0
    if not by:
        return 0
    pages = [int(p) for part in opinion["parts"] for p in (part["first_page"], *re.findall(f"{PAGE}(\\d+){END}", part["text"])) if p]
    return next((x for x in (0, by) if pages and case["first_page"] <= min(pages) + x and max(pages) + x <= case["last_page"]), None)


def texts(opinion, case=None):
    """The parts of an opinion in the order they should be searched: the court's own words before a dissent's,
    text before footnotes, and the syllabus last because it is not part of the opinion."""
    rank = {"majority": 0, "head": 9}
    out = []
    for part in sorted(opinion["parts"], key=lambda p: rank.get(p["type"], 1)):
        pdf = PAGE not in part["text"] and CITE not in part["text"] and not part["notes"]  # a court's own PDF
        marked = with_citations_marked(part["text"], CITE, CITED) if pdf else part["text"]
        out.append(_Text(marked, part["first_page"], part))
        out += [_Text(n["text"], n["page"], part, n["label"]) for n in part["notes"]]
        if pdf:
            numbers = note_numbers(part["text"])
            out += [_Text(with_citations_marked(text, CITE, CITED), part["first_page"], part) for text in running(part["text"]) or () if text]
            for text in out:
                text.marks = numbers if text.part is part else text.marks
    if (by := _moved(opinion, case)) != 0:
        for text in out:
            text.page = [p + by if p and by else None for p in text.page]
    return out


# ---- finding and aligning -------------------------------------------------------------------------------------

# "[i]s" for "was", "a[]" for "an": the bracket says the word was changed, and these have few letters in common.
_FORMS = [{"is", "was", "are", "were", "be", "been"}, {"has", "had", "have"}, {"do", "does", "did"}, {"a", "an"}]


def _fits(token, word):
    if token[0] == "word":
        return token[1] == word
    _, start, end, raw = token
    if "[?]" in raw:  # letters the PDF lost: "[?]e" for "The"
        return word.startswith(start) and word.endswith(end) and 1 <= len(word) - len(start + end) <= 3
    whole = _plain(raw.replace("[", "").replace("]", ""))
    kept = _plain(re.sub(r"\[\w*\]", "", raw))  # "tak[es]" for "taking", "[A]llow[ing]" for "allow"
    if len(kept) >= 3 and raw.endswith("]") and word[:len(kept) + 1].find(kept[:-1] if kept[-1] == "e" and len(kept) > 3 else kept) in (0, 1) \
            and len(word) <= len(kept) + 4 or kept == "use" and word == "using":
        return True
    if any(whole in forms and word in forms for forms in _FORMS):
        return True
    return word in (whole, start + end) or (len(start + end) >= 2 and word.startswith(start) and word.endswith(end) and len(word) >= len(start + end)) \
        or (not start and len(word) > len(end) >= 1 and word.endswith(end) and len(word) - len(end) <= 1)


def _exact(pat, text):
    """Every place the whole pattern is found without a difference, each as its word indexes."""
    def walk(i, k, at):
        while i < len(pat):
            if pat[i][0] == "gap":
                for j in range(k, min(len(text.words), k + pat[i][1] + 1)):
                    if _fits(pat[i + 1], text.words[j]) and (done := walk(i + 1, j, at)):
                        return done
                return None
            if k >= len(text.words) or not _fits(pat[i], text.words[k]):
                return None
            at = at + [k]
            i, k = i + 1, k + 1
        return at
    if pat[0][0] == "word":
        starts = text.where.get(pat[0][1], ())
    else:
        starts = range(len(text.words))
    return (found for k in starts if _fits(pat[0], text.words[k]) and (found := walk(0, k, [])))


def _windows(pat, text):
    """(votes, start, end) of the places in the text that most of the quotation's three-word runs point to."""
    votes, offset, reach = {}, [], 0
    for t in pat:
        offset.append(reach)
        reach += t[1] if t[0] == "gap" else 1
    for i in range(len(pat) - 2):
        a, b, c = pat[i:i + 3]
        if a[0] == b[0] == c[0] == "word":
            for p in text.where.get(a[1], ()):
                if text.words[p + 1:p + 3] == [b[1], c[1]]:
                    votes.setdefault((p - i) // 40, []).append((p, i))
    if not votes and len(pat) < 12:  # a short quotation with every third word changed: use its rarest word
        anchors = [(len(text.where[t[1]]), i) for i, t in enumerate(pat) if t[0] == "word" and len(t[1]) > 3 and t[1] in text.where]
        if anchors:
            i = min(anchors)[1]
            votes = {p: [(p, i)] for p in text.where[pat[i][1]][:4]}
    out = []
    for group in votes.values():
        p, i = group[0]
        out.append((len(group), max(0, p - offset[i] - i - 5), min(len(text.words), p + (reach - offset[i]) + len(pat) - i + 60)))
    return out


_FAR = 1e9


def _align(pat, text, lo, hi):
    """The cheapest way to lay the quotation over text[lo:hi] as steps. Each step is (pattern index or None,
    word index or None). A run of words the brief leaves out costs little more than one, so an omission stays in one
    piece; words skipped at an ellipsis cost nothing."""
    words, m = text.words[lo:hi], hi - lo
    # best[j]: the pattern so far ends at word j. skip[j]: the same, inside a run of words the brief left out.
    best, skip, back, before = [0.0] * (m + 1), [_FAR] * (m + 1), [], None
    for n, t in enumerate(pat):
        if t[0] == "gap":
            new, frm, held = [_FAR] * (m + 1), [0] * (m + 1), (_FAR, 0)
            for j in range(m + 1):
                here = min(best[j], skip[j])
                if here <= held[0] or j - held[1] > t[1]:
                    held = (here, j)
                new[j], frm[j] = held
            back.append(("gap", frm, None))
            best, skip, before = new, [_FAR] * (m + 1), None
            continue
        new, how = [_FAR] * (m + 1), [""] * (m + 1)
        new[0], how[0] = best[0] + 1.1, "+"
        for j in range(1, m + 1):
            was = min(best[j - 1], skip[j - 1])
            # a changed word costs a little more than an omission: "do suffice" for "do not suffice" drops a word
            c, h = (was, "=") if _fits(t, words[j - 1]) else (was + 1.1, "x")
            add = min(best[j], skip[j]) + 1.1
            if add < c:
                c, h = add, "+"
            if h != "=" and t[0] == "word":  # "fact finding" and "factfinding", or a word split at the end of a line
                if j > 1 and t[1] == words[j - 2] + words[j - 1] and (two := min(best[j - 2], skip[j - 2])) < c:
                    c, h = two, "2"
                elif before and pat[n - 1][1] + t[1] == words[j - 1] and before[j - 1] < c:
                    c, h = before[j - 1], "m"
            new[j], how[j] = c, h
        skipped, run = [_FAR] * (m + 1), [False] * (m + 1)
        for j in range(1, m + 1):
            opened, longer = new[j - 1] + 1.0, skipped[j - 1] + 0.02
            skipped[j], run[j] = (longer, True) if longer < opened else (opened, False)
        back.append(("word", how, (new, run, skipped)))
        before = [min(a, b) for a, b in zip(best, skip)] if t[0] == "word" else None
        best, skip = new, skipped
    j = min(range(m + 1), key=lambda x: (best[x], -x))
    steps, inside = [], False
    i = len(pat)
    while i > 0:
        i -= 1
        kind, how, extra = back[i]
        if kind == "gap":
            j = how[j]
        else:
            new, run, skipped = extra
            if skipped[j] < new[j] and inside:
                while True:
                    steps.append((None, lo + j - 1))
                    j -= 1
                    if not run[j + 1]:
                        break
            step = how[j]
            if step == "+":
                steps.append((i, None))
            elif step == "2":
                steps += [(i, lo + j - 1), (None, lo + j - 2)]
                j -= 2
            elif step == "m":
                steps += [(i, lo + j - 1), (i - 1, None)]
                i, j = i - 1, j - 1
            else:
                steps.append((i, lo + j - 1))
                j -= 1
        inside = True
    return steps[::-1]


# Letters that scanned books confuse. Two words that fold to the same shape may be one word, misread.
_LOOKALIKE = str.maketrans({"b": "h", "e": "c", "o": "c", "l": "i", "1": "i", "t": "i", "f": "i", "j": "i", "u": "n", "a": "n", "0": "c", "5": "s"})


def _shape(word):
    return word.replace("rn", "m").replace("vv", "w").replace("cl", "d").translate(_LOOKALIKE)


# The pen strokes that letters break up into in a scan: "his" and "Ms", "which" and "wMch" leave the same ones.
_STROKES = str.maketrans({**dict.fromkeys("aceo", "o"), **dict.fromkeys("iltfjr1", "l"), **dict.fromkeys("nuh", "ll"), "m": "lll", "d": "ol", "b": "lo", "w": "vv"})


def _broken(brief, scan, ours, theirs):
    """The opinion's word is no word, or a far rarer one with the same strokes: "lohen" for "when", "conelusory" for "conclusory".
    Never for a number, and never when the opinion only has more letters: "noninfringing" is a word, however rare."""
    if not (brief.isalpha() and scan.isalpha()) or brief in scan or ours < 30:
        return False
    a, b = brief.translate(_STROKES), scan.translate(_STROKES)
    if theirs == 0:
        return brief.endswith(scan) and len(scan) >= 4 or max(SequenceMatcher(None, brief, scan).ratio(), SequenceMatcher(None, a, b).ratio()) >= 0.65
    # a word that the core cases use: the strokes must be the same, and the letters nearly the same or no word at all ("Ms")
    alike = SequenceMatcher(None, brief, scan).ratio() >= 0.8 or len(scan) == 2 and len(brief) == 3
    return a == b and (alike and ours >= 15 * theirs or len(scan) == 1 and scan not in "ai") or (brief, scan) == ("harm", "ham")


def _misread(brief, scan, shelf):
    """The opinion's word looks like a scanning error for the brief's: it has the same outline and is far rarer, or it is
    no word any core case uses. Never when one word contains the other: "applicable" is not a misread "inapplicable"."""
    if _shape(brief) == _shape(scan) or _shape(brief) == _shape(scan.replace("in", "m")):  # "it" and "if": both are words, so the note shows the reader the two of them
        return not (brief.isdigit() and scan.isdigit())
    if scan[1:2] == "j" and scan[:1] + scan[2:] == brief:  # "[wjhether": the scan read "[w]hether"
        return True
    ours, theirs = shelf.word_cases(brief), shelf.word_cases(scan)
    if _broken(brief, scan, ours, theirs):
        return True
    if (len(brief) == len(scan) <= 4 and brief[0] == scan[0] or len(brief) == len(scan) == 2 and brief[1] == scan[1]) and ours > 0 and theirs == 0:  # "oto" for "own"
        return True
    return ours > 0 and theirs == 0 and brief not in scan and scan not in brief and SequenceMatcher(None, brief, scan).ratio() >= 0.7


_IN_A_CITATION = {"v", "of", "the", "in", "re", "ex", "rel", "and", "see", "also", "eg", "e", "g", "cf", "quoting", "citing", "accord", "id", "ibid",
                  "at", "supra", "infra", "ante", "post", "n", "nn", "internal", "quotation", "marks", "omitted", "citations", "citation", "emphasis", "added", "section",
                  "et", "al", "seq", "per", "curiam", "plurality", "opinion", "j", "c", "jj", "dissenting", "concurring", "slip", "op", "cir", "ed", "but", "to", "for", "pp", "p", "en", "banc", "order", "amended", "by", "hereinafter", *"abdefghiklm"}


# Two spellings of one word: the brief modernized it, or the court did not.
_SPELLINGS = {"wilful": "willful", "wilfully": "willfully", "wilfulness": "willfulness", "judgement": "judgment", "judgements": "judgments",
              "acknowledgement": "acknowledgment", "defence": "defense", "offence": "offense", "offences": "offenses", "subpena": "subpoena",
              "employe": "employee", "employes": "employees"}
_SIGNALS = {"see", "cf", "accord", "quoting", "citing", "id", "eg"}


def _is_citation(text, run):
    """The words left out are a citation the brief dropped, which quotations usually do without saying so."""
    unmarked = any(text.words[i] == "v" for i in run) and any(text.words[i].isdigit() for i in run)  # its reporter was misread: "4 Dali. 8"
    # "See 18 U.S.C. 2701(c)(1)", "see Fed. Rule Civ. Proc. 12(b)(1)"
    unmarked = unmarked or text.words[run[0]] in _SIGNALS and any(text.words[i].isdigit() for i in run)
    if not (unmarked or any(text.cited[i] for i in run) or any(text.words[i] in ("id", "ibid", "supra", "ante", "post") for i in run)):
        return False
    return all(text.cited[i] or text.words[i] in _IN_A_CITATION or re.match("[a-z]?[A-Z]|[$]", text.raw[i]) or text.words[i][:1].isdigit() for i in run)


def _cites(text, run):
    """The words left out begin with a citation and end inside one or its parentheses. Only where the brief says "(citation omitted)"."""
    words = [text.raw[k] for k in run]
    said = text.passage(run[0], run[-1])
    return words[0][:1].isupper() and bool(re.match(r"[^.;]{2,120}?\bv\. |[^.;()]{0,120}?\b\d+ [A-Z][\w. ]{0,14} \d+", said)) \
        and bool(re.search(r"\d(?:\w)?\W*$|et seq\W*$|\)\W*$", text.flat[text.at[run[0]][0]:text.at[run[-1]][1] + 3].rstrip()))


_NUMBERS = {w: str(n) for n, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split(), 1)}
_SMALL = {"a", "an", "the", "of", "to", "that", "in", "for", "on"}
# "Pl.'s Opp'n [50] at 3", "ECF No. 12", "[Citation.]": what courts put between two sentences to say where a fact is from
_RECORD = {"citation", "citations", "pl", "pls", "def", "defs", "oppn", "mot", "mem", "br", "ecf", "dkt", "doc", "no", "ex", "compl", "decl", "tr", "at", "p", "pp", "s"}


# A number that is part of the sentence, not the mark of a footnote: "(2)", "Rule 9(b)", "section 2254", "within 3 years", "3 U.S.C."
_COUNTS = re.compile(r"[(\[$§.,-]\s?\x00|\b(?:sections?|rules?|title|part|chapter|articles?|nos?\.|factors?|prongs?|counts?|elements?|within|than|of|the|a|and|or|to|at|by|for|in)\s\x00"
                     r"|\x00(?:[()\]%,:-]|\s(?:years?|months?|weeks?|days?|hours?|minutes?|percent|million|billion|thousand|feet|miles|times|or|to|and|of)\b|\sU\.)", re.I)


def _harmless(mine, real, a, b, theirs, text, by_gap):
    """Why a difference is none of the brief's making, or None. `by_gap`: next to an ellipsis or words in brackets."""
    words = [text.words[k] for k in theirs]
    if len(mine) == 1 and mine[0].isdigit() and int(mine[0]) <= 28 and (not theirs or by_gap and not any(w.isdigit() for w in words)):
        return "line"  # the number of a line on pleading paper, or of a footnote
    if len(mine) == len(theirs) == 1:
        if len(a) == len(b) and re.search(r"[a-z]\d[a-z]", a) and SequenceMatcher(None, a, b).ratio() >= 0.8:
            return "ocr"  # "histo1y": the brief itself was scanned
        if len(b) >= 3 and b.isalpha() and re.fullmatch(re.escape(b) + r"\.?\d{1,2}", a):
            return "line"  # "declarations1", "trial.15"
        if _NUMBERS.get(a, a) == _NUMBERS.get(b, b) or (a, b) == ("s", "section"):
            return "spelling"
        if by_gap and (a.rstrip("s") == b.rstrip("s") or a in _SMALL and b in _SMALL):
            return "bracket"  # "Rules [4(f)(1-2)]" where the opinion has "Rule 4(f)(2)"
        if (m := re.fullmatch(r"([A-Za-z])\[\w+\]", mine[0])) and b.startswith(m[1].lower()):
            return "bracket"  # "c[ould]" for "can"
    if not mine and text.marks is not None and theirs[0] and theirs[-1] + 1 < len(text.at) and over_a_page(text.flat[text.at[theirs[0] - 1][1]:text.at[theirs[-1] + 1][0]]):
        return "mark"
    if not mine and len(theirs) == 1 and b in (text.marks or ()) and not _COUNTS.search(text.flat[:text.at[theirs[0]][0]][-12:] + "\x00" + text.flat[text.at[theirs[0]][1]:][:12]):
        return "mark"  # "the burden is 8 on the defendant": the number of a footnote of the opinion
    if by_gap and len(mine) + len(theirs) == 1 and {a or b} <= _SMALL:
        return "bracket"  # "the incentive of [the plaintiff] to produce"
    if not mine and len(theirs) == 1 and len(b) == 1 and text.flat[text.at[theirs[0]][0] - 1:text.at[theirs[0]][1] + 1] == f"({b})":
        return "bracket"  # "may consider (a) documents attached": the mark of a list
    if by_gap and not mine and words[0] in _SIGNALS and any(text.cited[k] for k in theirs):
        return "citation"  # "are forfeited [and] that": a string of citations, with what they say in parentheses, stood there
    if not mine and (words in (["s"], ["sic"]) or all(w in _RECORD or w.isdigit() for w in words) and any(w in _RECORD and len(w) > 2 for w in words)):
        return "citation" if words not in (["s"], ["sic"]) else "bracket"
    return None


def _numbered(brief, k, text):
    """"(1) ... (2) ... (8) ... (4)": the scan read the 3 as an 8."""
    def marks(lo, hi):
        return [text.words[i] for i in range(max(0, lo), min(hi, len(text.words))) if text.flat[text.at[i][0] - 1:text.at[i][1] + 1] == f"({text.raw[i]})"]
    if not (brief.isdigit() and text.words[k].isdigit() and marks(k, k + 1)):
        return False
    return marks(k - 80, k)[-1:] == [str(int(brief) - 1)] and marks(k + 1, k + 80)[:1] == [str(int(brief) + 1)]


def _compare(pat, text, steps, shelf, omitted, ends=(False, False)):
    """What the alignment shows: words matched, unmarked differences, and notes about harmless ones."""
    differences, notes, matched, run, streak, last = [], [], 0, [], 0, -1

    def near_gap(ours):
        # a word only the opinion has stands after the last word of the brief that was matched
        around = [ours[0] - 1, ours[-1] + 1] if ours else [last, last + 1]
        if ends[0] and around[0] < 0 or ends[1] and around[-1] >= len(pat):
            return True
        # "violat[ed] their rights" for "violation of their rights": the bracket changed more than a capital
        return any(0 <= i < len(pat) and (pat[i][0] == "gap" or pat[i][0] == "part" and pat[i][1]) for i in around)

    def at_ellipsis(ours, theirs):
        """The words only the opinion has stand where the brief put its dots: it said that it left something out."""
        def dots(i):
            return 0 <= i < len(pat) and pat[i][0] == "gap" and pat[i][1] >= SKIP
        # ". . . [T]he 'bare allegation'": the word after the dots may be the "the" before the omission or the one after it
        if not ours:
            return dots(last + 1) or dots(last - 1) and _fits(pat[last], text.words[theirs[-1]])
        return len(ours) == 1 < len(theirs) and dots(ours[0] - 1) and _fits(pat[ours[0]], text.words[theirs[-1]])

    def settle():
        nonlocal matched
        if not run:
            return
        ours = [i for i, _ in run if i is not None]
        theirs = [k for _, k in run if k is not None]
        mine, real = [pat[i][-1] for i in ours], [text.raw[k] for k in theirs]
        a, b = "".join(_plain(x.replace("[", "").replace("]", "")) for x in mine), "".join(text.words[k] for k in theirs)
        if at_ellipsis(ours, theirs):
            pass  # the dots stand for more than SKIP words
        elif a == b:
            matched += len(ours)  # "decision making" / "decision-making"
        elif len(theirs) == 1 and _SPELLINGS.get(a, a) == _SPELLINGS.get(b, b):
            notes.append("spelling")
        elif not mine and [text.words[k] for k in theirs] == ["and"] and all(text.words[k].isdigit() for k in (theirs[0] - 1, theirs[0] + 1) if 0 <= k < len(text.words)):
            pass  # "§§ 102-103" for "§§ 102 and 103"
        elif not mine and (_is_citation(text, theirs) or omitted and (text.words[theirs[0]] in _SIGNALS or _cites(text, theirs))):
            notes.append("citation")
        elif len(mine) == 1 and (len(theirs) == 1 or len(theirs) == 2 and text.hyphenated(theirs[0])) and _misread(a, b, shelf):
            notes.append(f"scan:{mine[0]}:{text.passage(theirs[0], theirs[-1])}")
        elif len(ours) == len(theirs) == 1 and _numbered(a, theirs[0], text) or len(ours) != len(theirs) and len(a.replace(".", "")) == len(b) >= 6 and not b.isdigit() and _shape(a.replace(".", "")) == _shape(b) \
                or len(theirs) == 1 and len(ours) == 1 and theirs[0] and text.words[theirs[0] - 1] == b:  # "actual and and" for "actual and imminent"
            notes.append(f"scan:{' '.join(mine)}:{text.passage(theirs[0], theirs[-1])}")
        elif why := _harmless(mine, real, a, b, theirs, text, near_gap(ours)):
            notes.append(why)
        else:
            k = theirs[0] if theirs else None
            differences.append({"brief": " ".join(mine), "opinion": text.passage(theirs[0], theirs[-1]) if theirs else "",
                                "page": text.page[k] if k is not None else None})
        run.clear()

    for i, k in steps + [(None, None)]:
        if i is not None and k is not None and _fits(pat[i], text.words[k]):
            settle()
            last = i
            streak += 1
            continue
        matched += streak if streak > 1 else 0  # a lone word in common is no evidence
        streak = 0
        if i is not None or k is not None:
            run.append((i, k))
    settle()
    return matched, differences, sorted(set(notes))


def _on(pins, found):
    """Whether any of the pages the brief names holds some of the words. Where the source skips a page number, the
    words may be on any page in between."""
    a, b = found["span"]
    return a is None or any(x <= b and y >= a for x, y in pins)


def _span(text, a, b):
    """The first and last page words a to b can be on. A footnote may run on to the next page."""
    first, last = text.page[a], text.page[b]
    if first is None:
        return None, None
    then = next((p for p in text.page[b:] if p != last), None)
    if then is not None and then != last + 1:
        first, last = min(first, then), max(last, then - 1)
    return first, last + (text.note is not None)


def locate(quote, parts, shelf, omitted=False, exact=False, pins=(), only_pins=False):
    """The best place for `quote` in an opinion read by `texts`, or None: {"share", "differences", "notes", ...}.
    `omitted`: the brief says citations were left out. `exact`: look only for the words without a difference.
    `pins`: the pages the brief names. When the words are in several places, one of those pages is preferred."""
    pat, whole = pattern(quote), _tokens(quote)
    ends = (whole[0][0] == "gap", whole[-1][0] == "gap") if whole else (False, False)
    size = sum(t[0] != "gap" for t in pat)
    if not size or size > MAX_QUOTE_WORDS:
        return None

    def result(text, at, matched, differences, notes):
        return {"share": min(1.0, matched / size), "differences": differences, "notes": notes, "first_page": text.page[at[0]],
                "last_page": text.page[at[-1]], "span": _span(text, at[0], at[-1]), "passage": text.passage(at[0], at[-1]), "part": text.part["type"],
                "author": text.part["author"].strip(" ,.:"), "footnote": text.note,
                "marked": text.flat[:text.at[at[0]][0]].rstrip("[( ")[-1:] in "“‘\"'"}

    first = None
    for text in parts if not only_pins else ():
        for at in _exact(pat, text):  # a phrase the opinion repeats: prefer the page the brief points to
            here = result(text, at, size, [], [])
            if not pins or _on(pins, here):
                return here
            first = first or here
    if first:
        return first
    if size < 3 or exact:
        return None
    places_found = []
    places = [(votes, -n, lo, hi) for n, text in enumerate(parts) for votes, lo, hi in _windows(pat, text)
              if not only_pins or _on(pins, {"span": _span(text, lo, max(lo, hi - 1))})]
    for _, n, lo, hi in sorted(places, reverse=True)[:4]:
        text = parts[-n]
        steps = _align(pat, text, lo, hi)
        at = [k for i, k in steps if i is not None and k is not None]
        if not at:
            continue
        places_found.append(result(text, at, *_compare(pat, text, steps, shelf, omitted, ends)))
    if only_pins:
        places_found = [f for f in places_found if _on(pins, f)]
    if not places_found:
        return None
    best = max(places_found, key=lambda f: (not f["differences"], f["share"], -len(f["differences"])))
    if pins and not _on(pins, best):  # the opinion says nearly the same thing twice, and the brief points to one of them
        there = [f for f in places_found if _on(pins, f) and f["share"] >= best["share"] - 0.1 and bool(f["differences"]) == bool(best["differences"])]
        best = max(there, key=lambda f: f["share"], default=best)
    return best


def _broken_up(quote, parts):
    """(page, the words in the way) when the passage stands in the opinion whole, and the brief's text has runs of other words in the middle
    of it: the footnotes or the footer of a page of the brief, as a PDF's text has them. Or None."""
    pat = pattern(quote)
    if len(pat) < 14:
        return None
    for text in parts:
        for k in range(len(text.words)) if pat[0][0] != "word" else text.where.get(pat[0][1], ()):
            i, at, found, strange = 0, k, 0, []
            while i < len(pat):
                n = 0
                while i + n < len(pat) and at + n < len(text.words) and pat[i + n][0] != "gap" and _fits(pat[i + n], text.words[at + n]):
                    n += 1
                found += n
                if i + n == len(pat):
                    one = len(strange) == 1
                    # one interruption needs no number in it, where much of the quotation stands on both sides of it
                    if strange and found >= 10 and (all(re.search(r"\d", x) for x in strange) or one and len(pat) >= 19 and n >= 8 and i - len(strange[0].split()) >= 7):
                        return text.page[k], " ".join(strange)
                    break
                if n < (5 if not strange else 3) or len(strange) == 6:
                    break
                # where the opinion goes on, after at least four words that it does not have
                for before in (n, n - 1):
                    go = next((m for m in range(i + before + 4, len(pat) - 2) if all(at + before + x < len(text.words) and pat[m + x][0] != "gap"
                                                                                      and _fits(pat[m + x], text.words[at + before + x]) for x in range(min(5, len(pat) - m)))), None)
                    if go:
                        break
                else:
                    break
                strange.append(" ".join(t[-1] for t in pat[i + before:go]))
                found -= n - before
                i, at = go, at + before
    return None


# ---- how other courts quote the same words ---------------------------------------------------------------------

def normal(text):
    """The words of a quotation as the file of other courts' quotations holds them."""
    return [_plain(w) for w in _WORD.findall(_APOSTROPHE.sub("", re.sub(r"\[(\w*)\]", r"\1", text).replace("’", "'")))]


def _side(rows, quote, passage, near=3):
    """Whose words other courts print where the brief and Redline's copy differ: ("brief", n) when all of the differences
    are misprints in the copy, ("copy", n) when the brief changed the words, (None, 0) when courts do not say. `n`: how many
    opinions, at the least, print the winning words."""
    def said(run):
        size = len(run)
        return max((n for words, n in rows if any(words[i:i + size] == run for i in range(len(words) - size + 1))), default=0), \
            sum(n for words, n in rows if any(words[i:i + size] == run for i in range(len(words) - size + 1)))

    a, b, votes = normal(quote), normal(passage), []
    for tag, i, j, x, y in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if rows else ():
        if tag != "equal":
            before, after = a[i - min(near, i, x):i], a[j:j + min(near, len(a) - j, len(b) - y)]
            votes.append((said(before + a[i:j] + after), said(before + b[x:y] + after)))
    if votes and all(brief[1] >= 2 and brief[1] >= 5 * copy[1] for brief, copy in votes):
        return "brief", min(brief[0] for brief, _ in votes)
    confirmed = [copy[0] for brief, copy in votes if copy[1] >= 2 and copy[1] > brief[1]]
    return ("copy", max(confirmed)) if confirmed else (None, 0)


_CUT = re.compile(r"(?:\.\s*){3,}|…|\*\s*\*\s*\*|\[[^\]]*\s[^\]]*\]|\[\]")


def _elsewhere(shelf, case):
    """How other courts quote the case, under the page they cite, which is not always the one in its id."""
    return shelf.quoted(":".join([*case["id"].split(":")[:2], str(case["first_page"])]) if case.get("first_page") else case["id"])


def _quoted_by(rows, quote):
    """How many other opinions, at the least, quote these very words from the case. 0 when courts mostly print that stretch of words
    another way, or when the quotation is too short to say."""
    def has(words, run):
        return any(words[i:i + len(run)] == run for i in range(len(words) - len(run) + 1))

    pieces, best = [w for p in _CUT.split(quote) if len(w := normal(p)) >= 3] if rows else [], None
    if sum(map(len, pieces)) < MIN_WORDS:
        return 0
    for run in pieces:
        ends = min(3, len(run) // 2)
        same = [n for words, n in rows if has(words, run)]
        alike = sum(n for words, n in rows if len(words) >= 0.6 * len(run) and has(words, run[:ends]) and has(words, run[-ends:]))
        if len(run) >= 5 and sum(same) < 0.3 * alike:
            return 0
        best = min(max(same, default=0), 10**9 if best is None else best)
    return best


# ---- the verdict -----------------------------------------------------------------------------------------------

def _pages(found):
    a, b = found["first_page"], found["last_page"]
    return None if a is None else f"page {a}" if a == b or b is None else f"pages {a} to {b}"


def _where(found):
    place = _pages(found) or "an unnumbered page"
    return f"in footnote {found['footnote']} on {place}" if (found["footnote"] or "").isdigit() else f"on {place}"


def _label(case):
    return f"{case['name']}, {case['cite']}"


def _notes(found, after):
    """Things a reader should know about a quotation that is there."""
    out = []
    kind = found["part"]
    if kind == "head":
        out.append("The words are in the syllabus or headnotes, which are not part of the court's opinion.")
    elif "dissent" in kind and "dissent" not in after.lower():
        out.append("The words are from a dissent" + (f" ({found['author']})" if found["author"] else "") + ", and the brief does not say so.")
    elif kind.startswith("concurr") and "concurr" not in after.lower():
        out.append("The words are from a separate concurring opinion" + (f" ({found['author']})" if found["author"] else "")
                   + ", and the brief does not say so.")
    if "citation" in found["notes"]:
        out.append("The brief leaves out a citation that the opinion has inside the quoted words.")
    if "spelling" in found["notes"]:
        out.append("The opinion spells a word another way (“wilful” for “willful”, “2” for “two”).")
    if "ocr" in found["notes"]:
        out.append("The brief has a digit inside a word, as a scan leaves it (“histo1y” for “history”).")
    if "bracket" in found["notes"]:
        out.append("Next to words in brackets or an ellipsis, a small word differs from the opinion.")
    if "mark" in found["notes"]:
        out.append("Redline's copy of the opinion has a footnote, its number or the end of a page inside these words.")
    if "line" in found["notes"]:
        out.append("A number that the opinion does not have stands inside the quotation. Redline takes it for a line or footnote number of the brief.")
    for _, brief, scan in (n.split(":") for n in found["notes"] if n.startswith("scan:")):
        out.append(f"Redline's copy of the opinion has “{scan}” for “{brief}”. It treats that as a scanning error; read the opinion to be sure.")
    return out


def _listed(pins):
    """[(555, 557), (570, 570)] -> "pages 555-557 and 570" """
    each = [str(a) if a == b else f"{a}-{b}" for a, b in pins]
    return ("page " if len(pins) == 1 and pins[0][0] == pins[0][1] else "pages ") + " and ".join(filter(None, [", ".join(each[:-1]), each[-1]]))


def _pin(found, event, certain, cite, case, size, near, syllabus=False):
    """Whether the words are on the page the brief names. WRONG_PAGE is an accusation, so it needs a sentence that ties
    the quotation to this citation, pages numbered as in the reporter the brief cites, and enough words to be sure
    that this is the passage meant. `near`: the closest words on the page the brief names, if any."""
    pins = event["pins"]
    page = {"cited": [list(p) for p in pins], "found": [found["first_page"], found["last_page"]]}

    def said(verdict, reason=None):
        return {"verdict": verdict, "reason": reason, **page}

    if found["first_page"] is None:
        return said("NOT_CHECKED", "Redline's copy of the opinion has no page numbers.")
    if not pins:
        return said("NO_PAGE")
    if (cite.get("reporter") or "").replace(" ", "") != case["cite"].split(" ", 1)[1].rsplit(" ", 1)[0].replace(" ", ""):
        return said("NOT_CHECKED", "The brief's page is from another reporter than the one Redline has the page numbers of.")
    if _on(pins, found) or found["footnote"] in event["notes"]:
        return said("ON_PAGE")
    if syllabus:
        return said("NOT_CHECKED", f"The brief points to {_listed(pins)}, the reporter's syllabus before the opinion begins. In the opinion the words are on {_pages(found)}.")
    if not certain:
        return said("NOT_CHECKED", f"The words are on {_pages(found)}, but the brief does not clearly tie them to the citation to {_listed(pins)}.")
    if size < MIN_WORDS:
        return said("NOT_CHECKED", f"The words are on {_pages(found)}, but a phrase this short may be from another passage.")
    if found["share"] < UNSURE_SHARE:
        return said("NOT_CHECKED", f"The closest passage is on {_pages(found)}, but its words differ too much to be sure it is the one meant.")
    if near and near["share"] >= UNSURE_SHARE:
        return said("NOT_CHECKED", f"The words are on {_pages(found)}, and nearly the same words are on {_listed(pins)}.")
    return said("WRONG_PAGE", f"The brief cites {_listed(pins)}. The words are on {_pages(found)}.")


def _describe(d):
    if not d["opinion"]:
        return f"the opinion does not have “{d['brief']}”"
    if not d["brief"] and " " not in d["opinion"]:
        return f"the word “{d['opinion']}” was dropped"
    if not d["brief"]:
        return f"the brief leaves out “{d['opinion']}” without an ellipsis"
    return f"the brief has “{d['brief']}” where the opinion has “{d['opinion']}”"


def _case(c):
    return {k: c.get(k) for k in ("id", "name", "cite", "court", "year")}


def _judge(quote, event, certain, citations, after, shelf, opinions, beside=(), law=False):
    """The verdict on one quotation, given the citation it is credited to. `beside`: the other citations of the same string. `law`: the sentence
    names a court rule that the words may be from."""
    def text_of(case):
        if case["id"] not in opinions:
            opinion = shelf.get(case["id"])
            opinions[case["id"]] = {**opinion, "words": texts(opinion, case)} if opinion else None
        return opinions[case["id"]]

    def unchecked(code, reason, case=None):
        return {"verdict": "NOT_CHECKED", "reason_code": code, "reason": reason, "case": _case(case) if case else None, "pin": None}

    cite = citations[event["cite"]]
    case = cite.get("case")
    if cite["verdict"] == "FABRICATED":
        return unchecked("fabricated_citation", "The citation is fabricated, so there is no opinion to compare the words with.")
    if not case:
        return unchecked("case_not_verified", "Redline could not verify the cited case, so it has no opinion to compare the words with.")
    size = sum(t[0] != "gap" for t in pattern(quote))
    if size > MAX_QUOTE_WORDS:
        return unchecked("too_long", f"The quotation is longer than {MAX_QUOTE_WORDS} words. Check it by hand.", case)
    opinion = text_of(case)
    omitted = bool(re.search(r"omitted|cleaned up", after, re.I))
    found = locate(quote, opinion["words"], shelf, omitted, pins=event["pins"]) if opinion else None

    def answer(verdict, reason, where, found, source, **more):
        return {"verdict": verdict, "reason_code": None, "reason": reason, "case": _case(where),
                "page": found["first_page"] if found else None, "part": found["part"] if found else None,
                "passage": found["passage"] if found else None, "differences": found["differences"] if found else [], "pin": None,
                "source": {"url": source["source"], "sha256": source["sha256"]}, **more}

    # The brief names a page before the opinion begins: the reporter's syllabus, which Redline does not hold.
    opens = min((p["first_page"] for p in opinion["parts"] if p["type"] != "head" and p["first_page"]), default=0) if opinion else 0
    opens += opens and (_moved(opinion, case) or 0)
    syllabus = " U.S. " in case["cite"] and bool(event["pins"]) and all(case.get("first_page", 0) <= x and y < opens for x, y in event["pins"])
    near = None
    if found and event["pins"] and not _on(event["pins"], found):
        near = locate(quote, opinion["words"], shelf, omitted, pins=event["pins"], only_pins=True)
        if near and not near["differences"]:  # there too, but for a word the scan broke in two
            found = near
    pin = _pin(found, event, certain, cite, case, size, near, syllabus) if found else None
    where = f"{_where(found)}" + (f", not {_listed(event['pins'])} as the brief says" if pin["verdict"] == "WRONG_PAGE" else "") if found else ""
    if found and not found["differences"]:
        return answer("MATCHES", f"These words are in {_label(case)}, {where}.", case, found, opinion, pin=pin,
                      notes=_notes(found, after))
    if syllabus and size >= MIN_WORDS and not (found and found["share"] >= 0.9 and len(found["differences"]) == 1):
        return unchecked("syllabus", f"The brief cites {_listed(event['pins'])} of {_label(case)}. That is the reporter's syllabus, before the opinion begins "
                                     "on page " + str(opens) + ", and Redline does not hold it.", case)
    if opinion and (inner := _inner(quote)) and sum(len(pattern(x)) for x in inner) >= MIN_WORDS:
        # 'A plaintiff must show "..."' (quoting Smith): the words around the inner quotation are those of a later case
        there = [locate(x, opinion["words"], shelf, omitted) for x in inner if len(pattern(x)) >= 2]
        # the opinion has the same inner marks: the brief quotes it directly, and the words around them are the opinion's too
        both = found and any(re.search(r"[“‘\"'][\W_]*" + r"[\W_]+".join(re.escape(t[2]) for t in pattern(x)[:2]), found["passage"], re.I)
                             for x in inner if len(pattern(x)) >= 2 and all(t[0] == "word" for t in pattern(x)[:2]))
        if there and not both and all(f and not f["differences"] and not f["marked"] for f in there):
            return unchecked("unclear_source", f"The words inside the inner quotation marks are in {_label(case)}, {_where(there[0])}. The words around them are not, "
                                               "so the brief may be quoting a later case that quotes it.", case)
    # "rights under the Copyright Act": a few common words after a citation, with one of them different, are not shown to be a quotation of it
    close = found and found["share"] >= (MIN_SHARE if certain else UNSURE_SHARE) and size >= (MIN_WORDS if certain else MIN_WORDS + 2)
    if close and size == MIN_WORDS and [d["brief"] for d in found["differences"]] == [pattern(quote)[0][-1]]:
        close = False  # "Thus, unsupported by probable cause": the brief's own first word, and four words that are the court's
        size -= 1
    unheld = False
    if size >= MIN_WORDS and not close and event.get("later") is not None:
        appeal = citations[event["later"]]
        theirs = text_of(appeal["case"]) if appeal.get("case") else None
        there = locate(quote, theirs["words"], shelf, omitted) if theirs else None
        if there and not there["differences"]:
            return answer("MATCHES", f"These words are in the later opinion the brief gives with the citation, {_label(appeal['case'])}, {_where(there)}.",
                          appeal["case"], there, theirs, notes=[])
        unheld = not theirs
    if opinion and (not close or re.search(r"\d", quote)) and (apart := _broken_up(quote, opinion["words"])):
        return unchecked("page_layout", f"The passage is in {_label(case)}{f', on page {apart[0]}' if apart[0] else ''}, but the brief's text has more words in the "
                                        f"middle of it: “{apart[1][:120]}{'...' if len(apart[1]) > 120 else ''}”. They look like a footnote or a footer of the brief's "
                                        "page. Check this quotation by hand.", case)
    unread = []  # the cases of the string that Redline has no text of
    if size >= MIN_WORDS and not close:
        for other in (citations[i] for i in beside if citations[i]["verdict"] != "FABRICATED"):
            theirs = text_of(other["case"]) if other.get("case") else None
            there = locate(quote, theirs["words"], shelf, omitted) if theirs else None
            if there and not there["differences"]:
                return answer("MATCHES", f"These words are in {_label(other['case'])}, {_where(there)}, which the brief cites together with {_label(case)}.",
                              other["case"], there, theirs, notes=[f"The brief cites {_label(case)} first, and these words are not in Redline's copy of it."])
            unread += [other["text"]] if not theirs else []
        if law and opinion:
            return unchecked("unclear_source", f"These words are not in {_label(case)}. They may be from the court rule that the sentence names. Check them by hand.", case)
    # A vacated opinion can be held as the one-page order that replaced it, and a long one as its dissent alone
    pages = case["last_page"] - case["first_page"] if opinion and case.get("last_page") and case.get("first_page") else 0
    partial = pages >= 3 and sum(len(p["text"]) for p in opinion["parts"]) < FULL_PAGE * pages
    # Exactly these words in another case the brief cites: the quotation is real, its citation is not.
    if size >= MIN_WORDS and not close:
        for other in {c["case"]["id"]: c["case"] for c in citations if c.get("case") and c["case"]["id"] != case["id"]}.values():
            theirs = text_of(other)
            there = locate(quote, theirs["words"], shelf, exact=True) if theirs else None
            if there and there["part"] != "head":
                if not certain or not opinion or unheld or partial:
                    return answer("MATCHES", f"These words are in {_label(other)}, {_where(there)}.", other, there, theirs, notes=[])
                return answer("WRONG_CASE", f"These words are not in {_label(case)}. They are in {_label(other)}, {_where(there)}.",
                              other, there, theirs)
    if unheld:
        return unchecked("later_opinion", f"The brief cites {_label(case)} together with a later opinion in the same case, {appeal['text']}. Redline does not "
                                          "have that opinion's text, and the words may be from it. Check them by hand.", case)
    if not opinion:
        key = ":".join(case["id"].split(":")[:2])
        if shelf.has_volume(key):
            none, more = f"Redline's source has no text for {_label(case)}.", {}
        else:
            none, more = f"The text of {_label(case)} is not on this machine.", {"volume": key}
        many = _quoted_by(_elsewhere(shelf, case), quote)
        return {**unchecked("no_text", none + (f" But {many:,} or more other opinions quote these same words from this case." if many else ""), case),
                **more, **({"quoted_by": many} if many else {})}
    if partial and not close and size >= MIN_WORDS:
        return unchecked("partial_text", f"Redline's copy of {_label(case)} is much shorter than the opinion, which covers {pages + 1} pages, so the words may be in "
                                         "the part it lacks. Check them by hand.", case)
    if certain is None and (close or size >= MIN_WORDS):
        return unchecked("unclear_source", f"The brief credits these words to another source, so Redline did not hold them against {_label(case)}.", case)
    if close:
        d = found["differences"]
        side, many = _side(_elsewhere(shelf, case), quote, found["passage"])
        if side == "brief":  # "tlie", "2265" for 2255: the copy is misprinted, and so is no evidence against the brief
            return answer("MATCHES", f"These words are in {_label(case)}, {where}.", case, {**found, "differences": []}, opinion, pin=pin,
                          notes=[f"Against Redline's copy, {_describe(d[0])}. But {many:,} or more other opinions quote this case as the brief does, so "
                                 "Redline takes the difference for a misprint in its copy.", *_notes(found, after)])
        more = f"; {len(d) - 3} more differences" if len(d) > 3 else ""
        return answer("ALTERED", f"The passage is in {_label(case)}, {where}{', and' if pin['verdict'] == 'WRONG_PAGE' else ', but'} the words differ: "
                      + "; ".join(_describe(x) for x in d[:3]) + more + "."
                      + (" Redline's copy is a scan, which can misread a number: check it against the printed opinion."
                         if any(re.search(r"\d", x["brief"]) and re.search(r"\d", x["opinion"]) and len(x["opinion"]) <= 12 for x in d[:3]) else "")
                      + (f" {many:,} or more other opinions quote it as the opinion has it." if side == "copy" and many > 1 else ""), case, found, opinion, pin=pin, notes=_notes(found, after))
    if size < MIN_WORDS:
        return unchecked("too_short", f"“{quote.strip()}” is not in {_label(case)}, but a phrase this short may not be a quotation from it.", case)
    if not certain:
        return unchecked("unclear_source", f"These words are not in {_label(case)}, the nearest citation, but the brief does not clearly "
                                           "credit them to it.", case)
    if many := _quoted_by(_elsewhere(shelf, case), quote):
        return {**unchecked("quoted_by_courts", f"These words are not in Redline's copy of {_label(case)}, but {many:,} or more other opinions quote them from this "
                                                "case, so the copy may be incomplete. Read the opinion before relying on them.", case), "quoted_by": many}
    return answer("NOT_FOUND", f"These words are not in Redline's copy of {_label(case)}. Read the opinion before relying on them."
                  + (f" The brief also cites {', '.join(unread[:3])} here, which Redline has no text of." if unread else ""),
                  case, found if found and found["share"] >= 0.35 else None, opinion, differences=[], page=None, part=None)


VERDICTS = ("MATCHES", "ALTERED", "WRONG_CASE", "NOT_FOUND", "NOT_CHECKED")


def summary_line(s):
    """ "9 quotations: 6 match, 1 altered, 2 not checked" """
    said = [("matches", "match"), ("altered", "altered"), ("wrong_case", "from another case"), ("not_found", "not found"), ("not_checked", "not checked")]
    return f"{s['quotes']} quotation{'' if s['quotes'] == 1 else 's'} credited to a case: " + ", ".join(f"{s[k]} {w}" for k, w in said if s[k]) \
        + (f"; {s['wrong_page']} on another page than the brief says" if s["wrong_page"] else "")


FLAGGED = ("ALTERED", "WRONG_CASE", "NOT_FOUND")


def wrong_page(q):
    return bool(q.get("pin")) and q["pin"]["verdict"] == "WRONG_PAGE"


def comment(q):
    """The margin comment for a quotation, or None when there is nothing the author must look at."""
    if q["verdict"] in FLAGGED:
        words = {"ALTERED": "QUOTATION ALTERED", "WRONG_CASE": "QUOTATION FROM ANOTHER CASE", "NOT_FOUND": "QUOTATION NOT FOUND"}[q["verdict"]]
        court = f" The opinion says: “{q['passage']}”" if q["verdict"] == "ALTERED" else ""
        if wrong_page(q):
            words += ", WRONG PAGE"
        return " ".join([f"Redline: {words}. {q['reason']}{court}", *(q.get("notes") or [])])
    if wrong_page(q):
        return " ".join([f"Redline: QUOTATION MATCHES, WRONG PAGE. {q['reason']}", *(q.get("notes") or [])])
    return f"Redline: QUOTATION MATCHES, with a note. {' '.join(q['notes'])}" if q.get("notes") else None


def check_quotes(text, citations, shelf):
    """Every quotation in `text` that is credited to a case, compared with the opinion. `citations` are the results of
    verify.check for the same text."""
    typed, text = text, without_margin(text)
    events = _events(text, citations)
    paragraphs = list(_paragraphs(text))
    starts = [a for a, _ in paragraphs]
    out, opinions, unattributed = [], {}, 0
    for a, b in quotations(text):
        event, certain = _attribute(text, a, b, events, paragraphs[bisect_right(starts, a) - 1])
        if event is None or event["cite"] is None:
            unattributed += 1
            continue
        ahead = event["start"] >= b  # the words stand before the string of citations, or right before "(quoting Smith)"
        string = _beside(text, event, events) if ahead else [e["cite"] for e in events if e["start"] >= b and e["cite"] not in (None, event["cite"])
                                                             and re.fullmatch(r"[\s.,’'”\")]*\(?(?:quoting|citing)\s+(?:\w+\s+)?", text[b:e["start"]], re.I)][:1]
        law = bool(_A_RULE.search(_sentence(text[max(paragraphs[bisect_right(starts, a) - 1][0], a - 200):a])))
        r = _judge(without_page_ends(text[a:b]), event, certain, citations, text[event["end"]:event["end"] + 80], shelf, opinions, string, law)
        out.append({"text": typed[a:b], "span": [a, b], "citation": event["cite"], **r})
    summary = {v.lower(): sum(q["verdict"] == v for q in out) for v in VERDICTS}
    return out, {"quotes": len(out), **summary, "wrong_page": sum(map(wrong_page, out)), "unattributed": unattributed}
