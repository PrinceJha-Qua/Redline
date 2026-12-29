"""Read a brief as text that knows which page every character is on.

.pdf   the page number printed on each page, else the PDF's own page labels, else the PDF page count
.docx  the page breaks Word recorded when it last saved the file (another program may record none)
.txt   form feeds, which `pdftotext` writes between pages; without them there are no pages

Everything happens in memory.
"""
import io
import logging
import re
from bisect import bisect_right
from collections import Counter

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml.ns import qn

from .markup import _part_element, _run_pieces

logging.getLogger("pypdf").setLevel(logging.CRITICAL)

MAX_CHARS = 1_500_000
MAX_PDF_PAGES = 1_000

ROMAN = r"(?=[ivxl])(?:xc|xl|l?x{0,3})(?:ix|iv|v?i{0,3})"
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10, "l": 50, "c": 100}


def roman_value(text):
    total, last = 0, 0
    for ch in reversed(text.lower()):
        value = _ROMAN_VALUES[ch]
        total += value if value >= last else -value
        last = max(last, value)
    return total


def to_roman(n):
    out = ""
    for value, letters in ((100, "c"), (90, "xc"), (50, "l"), (40, "xl"), (10, "x"), (9, "ix"), (5, "v"), (4, "iv"), (1, "i")):
        while n >= value:
            out, n = out + letters, n - value
    return out


def label_order(label):
    """Front matter (i, ii, iii) before the brief's own pages (1, 2, 3)."""
    return (1, int(label)) if label.isdigit() else (0, roman_value(label))


class Brief:
    """`text`, and for each stretch of it the page it is on. `marks` is a sorted list of (offset, label).
    `notes` is where footnote text starts, when the file keeps footnotes apart from the body."""

    def __init__(self, text, marks=(), source=None, notes=None, page_count=None):
        if len(text) > MAX_CHARS:
            raise ValueError(f"The brief is {len(text):,} characters; the limit is {MAX_CHARS:,}.")
        self.text, self.marks, self.source = text, list(marks), source
        self.notes = len(text) if notes is None else notes
        self.page_count = page_count
        self._offsets = [m[0] for m in self.marks]

    def page_at(self, offset):
        i = bisect_right(self._offsets, offset) - 1
        return self.marks[i][1] if i >= 0 else None

    @property
    def paged(self):
        return bool(self.marks)


# ---- PDF ---------------------------------------------------------------------------------------------

# The stamp a court's filing system prints across the top: its "Page 7 of 30" is not the brief's page 7.
_STAMP = re.compile(r"\bDocument\b.*\b(?:Filed|Page)\b|\bDktEntry\b|\bDate Filed\b|\bFiled:?\s*\d\d?/\d\d?/\d+.*\bPage\b"
                    r"|USCA\s+Case|\bCase:?\s*\d.*\bPage:?\s*\d+", re.I)
_LONE = re.compile(rf"^[\s\-–—|•]*(?:page\s+)?(\d{{1,4}}|{ROMAN})(?:\s+of\s+\d+)?[\s\-–—|•]*$", re.I)
_DASHED = re.compile(rf"^\s*[-–—]\s?(\d{{1,4}}|{ROMAN})\s?[-–—](?=\s)", re.I)  # "-13- Case No. 3:21-cv-05685"
_EDGE_NUMBER = re.compile(r"^\s*(\d{1,4})\s+\D|\D\s*\b(\d{1,4})\s*$")


def _drop_line_numbers(lines):
    """Pleading paper prints 1 to 28 down the margin; a PDF gives them as a run of lines."""
    out, i = [], 0
    while i < len(lines):
        j, want = i, None
        while j < len(lines) and lines[j].strip().isdigit() and (want is None or int(lines[j]) == want):
            want = int(lines[j]) + 1
            j += 1
        if j - i >= 10:
            i = j
        else:
            out.append(lines[i])
            i += 1
    return out


def _numbering(pages):
    """The page number printed on each page, or None for all of them if no numbering can be read.

    Any number near an edge of a page may be its page number, a line number or a docket number. The page
    numbers are the ones that rise by one from page to page."""
    seen = []
    for lines in pages:
        full = [ln for ln in lines if ln.strip()]
        found = {}
        for ln in full:
            m = _LONE.match(ln)
            if m:
                found[m.group(1).lower()] = 3
        for ln in full[:4] + full[-4:]:
            m = _DASHED.match(ln)
            if m:
                found[m.group(1).lower()] = 3
            m = _EDGE_NUMBER.search(ln)
            if m:
                found.setdefault(m.group(1) or m.group(2), 1)
        seen.append(found)

    def value(label):
        return ("d", int(label)) if label.isdigit() else ("r", roman_value(label))
    votes = Counter()
    for i, found in enumerate(seen):
        for label, weight in found.items():
            kind, n = value(label)
            votes[kind, n - i] += weight
    out = []
    for i, found in enumerate(seen):
        options = [((votes[kind, n - i], weight), kind, n) for label, weight in found.items()
                   for kind, n in [value(label)] if votes[kind, n - i] >= 6 or len(pages) < 3 and weight == 3]
        out.append(max(options)[1:] if options else None)
    if sum(x is not None for x in out) < max(1, len(pages) // 3):
        return None
    # An unnumbered page (often the first) takes its number from the next one, else the last.
    for i in range(len(out) - 2, -1, -1):
        if out[i] is None and out[i + 1] and out[i + 1][1] > 1:
            out[i] = (out[i + 1][0], out[i + 1][1] - 1)
    for i in range(1, len(out)):
        if out[i] is None and out[i - 1]:
            out[i] = (out[i - 1][0], out[i - 1][1] + 1)
    return [None if x is None else str(x[1]) if x[0] == "d" else to_roman(x[1]) for x in out]


def _drop_running_lines(pages):
    """Take off page numbers, court stamps and the headers and footers repeated on most pages, so that a
    citation running over a page break reads as one."""
    def shape(line):
        line = re.sub(rf"(?:^|(?<=[\s\-–—|])){ROMAN}(?=$|[\s\-–—|])", "#", line.strip().lower())
        return re.sub(r"\s+", " ", re.sub(r"\d+", "#", line)).strip()
    edges = Counter(s for lines in pages for s in {shape(ln) for ln in lines} if s)
    often = {s for s, n in edges.items() if n >= 3 and n >= len(pages) * 0.4}
    out = []
    for lines in pages:
        edge = {id(ln) for ln in _edges(lines)}
        out.append([ln for ln in lines if not _STAMP.search(ln) and not shape(ln) in often and not (id(ln) in edge and _LONE.match(ln))])
    return out


class _Line(str):
    """A line with its own identity, so that two equal lines on a page stay two lines."""
    note = None  # "first" where a footnote starts, True on the lines after it


def _footnote_lines(pages):
    """For each page, the lines at its foot that are footnotes: {line number: starts a footnote}. `pages` holds the text
    pieces of each page with the height of their letters, as a PDF draws them.

    A footnote starts with the next footnote number, at the start of a line and smaller than the body text. "8 U.S.C.
    § 1357" at the start of a line has the size of the rest of the line."""
    sizes = Counter()
    for pieces in pages:
        for piece, size in pieces:
            sizes[size] += len(piece.strip())
    body = sizes.most_common(1)[0][0] if sizes else 0
    texts = ["".join(piece for piece, _ in pieces) for pieces in pages]
    # "5 ATTORNEY GENERAL OF WASHINGTON" on every page is a page number and a footer
    often = Counter(re.sub(r"\d+", "#", line.strip()) for text in texts for line in set(text.split("\n")))
    out, last = [], 0
    for text, pieces in zip(texts, pages):
        size_at = [size for piece, size in pieces for _ in piece]
        starts, at = {}, 0  # a number may also start a line as a reference in the body, so its last place counts
        lines = text.split("\n")
        for n, line in enumerate(lines):
            m = re.match(r"\s*(\d{1,3})(?=\s*[A-Za-z“\"‘§\[(])", line)
            if m and last < int(m.group(1)) <= last + 60 and size_at[at + m.start(1)] <= body * 0.85 \
                    and often[re.sub(r"\d+", "#", line.strip())] < 3:
                starts[int(m.group(1))] = n
            at += len(line) + 1
        found, want = [], last + 1
        while want in starts and (not found or starts[want] > found[-1]):
            found.append(starts[want])
            want += 1
        last = want - 1
        out.append({n: n in found for n in range(found[0], len(lines))} if found else {})
    return out


def _edges(lines):
    full = [ln for ln in lines if ln.strip()]
    return full[:5] + full[-5:]


def _from_pages(texts, labels=None, printed=True, feet=()):
    """`feet`: for each page, its footnote lines. They go after the body, as in a Word file, so that a sentence that runs
    over a page break stays whole."""
    pages = [[_Line(ln.rstrip()) for ln in t.split("\n")] for t in texts]
    for lines, foot in zip(pages, feet):
        for n, first in foot.items():
            lines[n].note = "first" if first else True
    pages = [_drop_line_numbers(lines) for lines in pages]
    stamped = [[ln for ln in lines if not _STAMP.search(ln)] for lines in pages]
    numbers, source = (_numbering(stamped) if printed else None), "printed"
    if not numbers and labels:
        numbers, source = labels, "labels"
    if not numbers:
        numbers, source = [str(i + 1) for i in range(len(pages))], "counted"
    text, marks, feet = "", [], []
    for lines, label in zip(_drop_running_lines(pages), numbers):
        marks.append((len(text), label))
        text += "\n".join(ln.strip() for ln in lines if ln.strip() and not ln.note) + "\n"
        if any(ln.note for ln in lines):
            feet.append((label, "".join(("\n\n" if ln.note == "first" else "\n") + ln.strip() for ln in lines if ln.note and ln.strip())))
    notes = len(text) if feet else None
    for label, foot in feet:
        marks.append((len(text), label))
        text += foot + "\n"
    return Brief(text, marks, source, notes, page_count=len(pages))


def _read_pdf(data):
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(data))
        if len(reader.pages) > MAX_PDF_PAGES:
            raise ValueError(f"The PDF has {len(reader.pages):,} pages; the limit is {MAX_PDF_PAGES:,}.")
        texts, drawn = [], []
        for page in reader.pages:
            pieces = []
            text = page.extract_text(visitor_text=lambda t, cm, tm, font, size: pieces.append(
                (t, round(abs(size * (tm[3] or tm[1]) * (cm[3] or 1)), 1)))) or ""
            texts.append(text)
            drawn.append(pieces if "".join(t for t, _ in pieces) == text else [])
        labels = [str(x).lower() for x in reader.page_labels] if "/PageLabels" in reader.trailer["/Root"] else None
    except ValueError:
        raise
    except Exception:  # pypdf raises many kinds of error on a broken or locked file
        raise ValueError("This PDF could not be read.") from None
    if sum(len(t.strip()) for t in texts) < 40 * len(texts):
        raise ValueError("This PDF holds little or no text; it looks like a scan. Use the PDF saved from Word, or run OCR first.")
    if labels and not all(re.fullmatch(rf"\d+|{ROMAN}", x) for x in labels):
        labels = None
    return _from_pages(texts, labels, feet=_footnote_lines(drawn))


def paragraphs(text):
    """The text of a PDF with a blank line between paragraphs, which a PDF does not record: a line that stops well short
    of the margin at the end of a sentence is the last of its paragraph. A quotation mark that never closes then spoils
    one paragraph, not the rest of the brief."""
    lines = text.split("\n")
    full = sorted(map(len, lines))[int(len(lines) * 0.9)]
    out = []
    for line, then in zip(lines, lines[1:] + [""]):
        out.append(line)
        if len(line) < full * 0.75 and re.search(r"[a-z\d)\]][.?!][”\"’)]*\d{0,2}$", line) and re.match(r"[A-Z“\"•]", then):
            out.append("")
    return "\n".join(out)


# ---- Word --------------------------------------------------------------------------------------------

def runs_of(p):
    """The runs of a paragraph that are in the document's current text: tracked insertions count and
    tracked deletions do not. Runs of a text box inside the paragraph belong to the box's paragraphs."""
    skip = {qn("w:del"), qn("w:moveFrom")}
    for r in p.iter(qn("w:r")):
        up = r.getparent()
        while up is not p and up.tag not in skip and up.tag != qn("w:p"):
            up = up.getparent()
        if up is p:
            yield r


def run_text(r):
    return "".join(value for _, value in _run_pieces(r))


class WordBrief(Brief):
    """A Brief that also remembers which paragraph and run each stretch of text came from."""
    doc = parts = paragraphs = None


def _sections(body):
    """For each section, in order: the number it starts at (or None) and whether it is numbered i, ii, iii."""
    out = []
    for s in body.iter(qn("w:sectPr")):
        if s.getparent().tag == qn("w:sectPrChange"):
            continue
        num, kind = s.find(qn("w:pgNumType")), s.find(qn("w:type"))
        start = num.get(qn("w:start")) if num is not None else None
        fmt = num.get(qn("w:fmt")) if num is not None else None
        out.append({"start": int(start) if start and start.isdigit() else None, "roman": (fmt or "").endswith("Roman"),
                    "continuous": kind is not None and kind.get(qn("w:val")) == "continuous"})
    return out or [{"start": None, "roman": False, "continuous": False}]


def _read_docx(data):
    try:
        document = docx.Document(io.BytesIO(data))
        body = document.element.body
    except Exception:  # python-docx raises zip, key and XML errors on a file that is not Word
        raise ValueError("This .docx file could not be read as a Word document.") from None
    parts, texts, marks, paragraphs, note_page = {}, [], [], [], {}
    paged = body.find(".//" + qn("w:lastRenderedPageBreak")) is not None
    sections, at = _sections(body), 0
    number, fresh = (1 if sections[0]["start"] is None else sections[0]["start"]), True
    length = 0

    def label():
        return to_roman(number) if sections[at]["roman"] and number > 0 else str(number)

    def mark():
        if paged and (not marks or marks[-1][1] != label()):
            marks.append((length, label()))

    for p in body.iter(qn("w:p")):
        start, records = length, []
        mark()
        for r in runs_of(p):
            for child in r:
                if child.tag == qn("w:lastRenderedPageBreak"):
                    if not fresh:
                        number += 1
                        mark()
                    fresh = False
                elif child.tag in (qn("w:footnoteReference"), qn("w:endnoteReference")):
                    note_page[child.tag, child.get(qn("w:id"))] = label()
            piece = run_text(r)
            if piece:
                fresh = fresh and not piece.strip()
                records.append((length, length + len(piece), r))
                texts.append(piece)
                length += len(piece)
        paragraphs.append({"p": p, "start": start, "end": length, "runs": records})
        texts.append("\n\n")
        length += 2
        end = p.find(f"{qn('w:pPr')}/{qn('w:sectPr')}")
        if end is not None and at + 1 < len(sections):
            at += 1
            nxt = sections[at]
            if not nxt["continuous"]:
                number, fresh = number + 1, True
            if nxt["start"] is not None:
                number = nxt["start"]
    notes = length
    for rel_type, item, ref in ((RT.FOOTNOTES, "w:footnote", "w:footnoteReference"), (RT.ENDNOTES, "w:endnote", "w:endnoteReference")):
        for rel in document.part.rels.values():
            if rel.reltype != rel_type:
                continue
            for note in _part_element(rel.target_part, parts).findall(qn(item)):
                page = note_page.get((qn(ref), note.get(qn("w:id"))))
                if note.get(qn("w:type")) in ("separator", "continuationSeparator") or paged and page is None:
                    continue
                if paged:
                    marks.append((length, page))
                for p in note.findall(qn("w:p")):
                    start, records = length, []
                    for r in runs_of(p):
                        piece = run_text(r)
                        if piece:
                            records.append((length, length + len(piece), r))
                            texts.append(piece)
                            length += len(piece)
                    paragraphs.append({"p": p, "start": start, "end": length, "runs": records})
                    texts.append("\n\n")
                    length += 2
    brief = WordBrief("".join(texts), marks, "word" if paged else None, notes,
                      len({m[1] for m in marks}) if paged else None)
    brief.doc, brief.parts, brief.paragraphs = document, parts, paragraphs
    return brief


def read(data, filename):
    """The brief in a .pdf, .docx, .txt or .md file."""
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext == "pdf":
        return _read_pdf(data)
    if ext == "docx":
        return _read_docx(data)
    if ext in ("txt", "md"):
        return from_text(data.decode("utf-8-sig"))
    raise ValueError(f"Unsupported file type '.{ext}'. Use a .pdf, .docx, .txt or .md file.")


def from_text(text):
    text = text.replace("\r\n", "\n").rstrip("\f\n ")
    return _from_pages(text.split("\f")) if "\f" in text else Brief(text)
