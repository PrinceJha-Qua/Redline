"""Recent opinions as one running text.

The text of an opinion since about 2018 comes from the court's own PDF, page by page. The end of each page stands in the middle of a sentence:
footnotes, the page's number, the header of the next page. Some courts also number every line. A quotation that runs over such a place is
right, and was called altered or missing. `running` takes these things out. It only ever adds a second reading of an opinion: the text as it
was printed is searched first (quotes.texts).
"""
import re
from collections import Counter

_NUMBER = re.compile(r"(?<!\S)(\d{1,2})(?:[^\S\n]+|(?=\n)|$)")
_BARE = re.compile(r"^\W*(\d{1,3})\W*$")
_RULE = re.compile(r"^\W*[_—–\-]{4,}\W*$")
_HEADER = re.compile(r"\bPage:? ?#|\bPg: ?#|\bDocument: ?#|\bDate Filed\b|^Nos?\. #-#\S*$|^Nos?\. #-#.* Page$|^(?:#-# )?Opinion of the Court(?: #-#)?$|^[A-Z][A-Z .,’'&-]+ V\. [A-Z .,’'&-]+$")
_CITATION = re.compile(r"\b\d{1,4}\s(?:U\. ?S\.|S\. ?Ct\.|L\. ?Ed\. ?2d|F\.(?: ?(?:2d|3d|4th)| ?App[’']x)?|F\. ?Supp\.(?: ?[23]d)?|[A-Z][\w.]{0,6}\.(?: ?[A-Z][\w.]{0,6}\.){0,2}(?: ?[2-5](?:d|th))?)"
                       r"(?:\sat)?\s\d{1,4}(?:(?:[-–]|, )\d{1,4})*\b")
_LONGEST_PAGE = 75  # lines


def _shape(line):
    """A line without its numbers, and without the page number on its left or right: "4 No. 21-1491" and "No. 21-1491 5" are one header."""
    return re.sub(r"^# | #$", "", re.sub(r"\d+", "#", line).strip())


def _without_line_numbers(text):
    """The text without the numbers 1, 2, 3 ... that the Second Circuit and others print beside each line. Eight of them in a row, a line apart."""
    words, runs, last = 0, [], {}  # last: number -> its place in runs
    end = 0
    for m in _NUMBER.finditer(text):
        words += text.count(" ", end, m.start()) + text.count("\n", end, m.start())
        end = m.start()
        k = int(m[1])
        before = last.get(k - 1)
        if before is not None and not 3 <= words - runs[before][0] <= 28:
            before = None
        runs.append((words, m, before, 1 + (runs[before][3] if before is not None else 0)))
        last[k] = len(runs) - 1
    gone = set()
    for i, (_, _, _, size) in enumerate(runs):
        if size >= 8:
            while i is not None and i not in gone:
                gone.add(i)
                i = runs[i][2]
    if len(gone) < 40:
        return text
    out, end = [], 0
    for i in sorted(gone):
        m = runs[i][1]
        out.append(text[end:m.start()])
        end = m.end()
    return "".join(out) + text[end:]


def _breaks(lines):
    """[(first, last)] of the lines that stand between one page's words and the next's: a page number, a header, a rule."""
    shapes = Counter(_shape(line) for line in lines)
    heads = {s for s, n in shapes.items() if n >= 2 and _HEADER.search(s)}
    heads |= {s for s, n in Counter(_shape(x) for x in lines if re.match(r"^\d+ |.* \d+$", x)).items()  # "TOVAR V. ZUCHOWSKI 15", "19-00005 Opinion of the Court"
              if n >= 3 and re.search(r"[A-Za-z]{2}", s) and len(s) < 90 and not re.search(r"\b(?:Id|at|See|v)\b\.?[^A-Z]*#?$", s)}
    plain = {s for s, n in shapes.items() if n >= 4 and re.search(r"[A-Za-z]{4}", s) and "#" not in s and len(s) < 80}
    headed = [i for i, line in enumerate(lines) if _shape(line) in heads]
    marked, page, since = set(headed), None, 0
    if len(headed) < 3 or len(headed) < len(lines) / _LONGEST_PAGE:
        for i, line in enumerate(lines):  # only the numbers of the pages themselves: 1, 2, 3 ... each about a page after the last
            m = _BARE.match(line)
            if m and ((page is None and int(m[1]) <= 3) or page is not None and int(m[1]) == page + 1 and i - since >= 12):
                page, since = int(m[1]), i
                marked.add(i)
    out = []
    for i in sorted(marked):
        a = b = i
        beside = lambda k: 0 <= k < len(lines) and (k in marked or _BARE.match(lines[k]) or not lines[k].strip() or _shape(lines[k]) in plain)
        while beside(a - 1):
            a -= 1
        while beside(b + 1):
            b += 1
        if not out or a > out[-1][1]:
            out.append((a, b))
    return out


def _opens(line, n, after):
    """Whether footnote n starts on this line: "2 Although the", or "2" alone above the note."""
    m = re.match(r"^\W{0,2}(\d{1,3})(?:\W*$|\s?(?=[“”\"‘’'(\[*§¶]|[A-Z]))", line)
    return bool(m) and int(m[1]) == n and (m.end() < len(line) or bool(re.match(r"\W*[A-Z]", after)))


def running(text):
    """The opinion's words without what stands between its pages, or None when nothing was found to take out."""
    plain = _without_line_numbers(text)
    bare = plain.split("\n")
    breaks = _breaks(bare)
    if len(breaks) < 2 and plain is text:
        return None
    out, notes, start, n = [], [], 0, 1
    for a, b in [*breaks, (len(bare), len(bare))]:
        page = bare[start:a]
        foot, first = len(page), n
        for i, line in enumerate(page):
            if _opens(line, n, page[i + 1] if i + 1 < len(page) else ""):
                foot = min(foot, i)
                n += 1
            elif i and re.match(r"^\W{0,2}\*+ ?[A-Z]", line):
                foot = min(foot, i)
        # "____" above a note that goes on from the page before, and so has no number
        foot = min(foot, next((i for i in range(len(page) - 1, len(page) // 4, -1) if start and _RULE.match(page[i])), foot))
        while 0 < foot < len(page) and (_RULE.match(page[foot - 1]) or not page[foot - 1].strip()):
            foot -= 1
        body = "\n".join(line for line in page[:foot] if not _RULE.match(line))
        for k in range(first, n):  # the notes' own marks: "willfulness.2 See". Never "within 3 years"
            marks = list(re.finditer(rf"(?<=[.,;:)”’\"])\s?{k}(?=\s|$)|(?<=[a-z]){k}(?=\s|$)|(?<=[a-z])\s{k}(?=\s[A-Z])", body))
            if len(marks) == 1:
                body = body[:marks[0].start()] + body[marks[0].end():]
        out.append(body)
        notes.append("\n".join(page[foot:]))
        start = b + 1
    return "\n".join(x for x in out if x), "\n\n".join(x for x in notes if x.strip())


def over_a_page(gap):
    """Whether what stands between two words of an opinion runs to the end of a page: it starts with a footnote, a page number
    or a header, and its last line is one of the last two."""
    first, *lines = gap.split("\n")
    lines = [x for x in lines if x.strip()]
    ends = lambda x: bool(_BARE.match(x) or _RULE.match(x) or _HEADER.search(_shape(x)))
    return gap[-1:] == "\n" and not re.search(r"[A-Za-z]", first) and bool(lines) and ends(lines[-1]) and (ends(lines[0]) or bool(re.match(r"\W{0,2}\d{1,3}\s?\W?[A-Z]|\*", lines[0])))


def without_page_ends(quote):
    """A quotation of the brief without the page number and the header that stand in it where the brief's own page ends:
    "the tone of voice of the / 8 / USCA11 Case: 19-10083 Date Filed: 03/10/2021 Page: 9 of 51 / police"."""
    lines = quote.split("\n")
    return "\n".join(line for i, line in enumerate(lines) if not (0 < i < len(lines) - 1 and (_BARE.match(line) or _HEADER.search(_shape(line)))))


def note_numbers(text):
    """The numbers of an opinion's footnotes: "3 The district court", or "3" alone above the note."""
    return set(re.findall(r"(?m)^\W{0,2}(\d{1,3})(?:\W*$|\s?(?=[“”\"‘(\[*§]|[A-Z]))", text))


def with_citations_marked(text, before, after):
    """The marks that opinions from other sources have around each citation."""
    return _CITATION.sub(lambda m: before + m.group() + after, text)
