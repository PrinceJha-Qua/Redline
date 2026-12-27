"""Write a table of authorities into a Word brief, or into a new Word file.

In a Word brief every citation gets Word's own table-of-authorities mark (a TA field, hidden text), and the
table is Word's own TOA field. Word fills in the page numbers when it opens the file and keeps them right as
the brief changes. The words of the brief are not touched.
"""
import io
import re
from copy import deepcopy

import docx
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_TAB_ALIGNMENT, WD_TAB_LEADER
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Inches, Pt
from docx.text.paragraph import Paragraph
from lxml import etree

from .markup import _run_pieces
from .toa import _BODY_HEAD, _TOA_HEAD, CATEGORIES

# Word's own category numbers for table-of-authorities fields.
NUMBERS = dict(zip(CATEGORIES, (1, 7, 2, 4, 6, 3)))
PENDING = "[update]"  # stands where a page number will be until Word fills it in
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
# What may follow w:updateFields in the settings part (its schema fixes the order).
_AFTER_UPDATE = ("hdrShapeDefaults", "footnotePr", "endnotePr", "compat", "docVars", "rsids", "mathPr", "attachedSchema", "themeFontLang",
                 "clrSchemeMapping", "doNotIncludeSubdocsInStats", "doNotAutoCompressPictures", "forceUpgrade", "captions", "readModeInkLockDown",
                 "smartTagType", "schemaLibrary", "shapeDefaults", "doNotEmbedSmartTags", "decimalSymbol", "listSeparator")


def _run(text=None, tag="w:t", italic=False, field=None):
    r = OxmlElement("w:r")
    if italic:
        props = OxmlElement("w:rPr")
        props.append(OxmlElement("w:i"))
        r.append(props)
    if field:
        el = OxmlElement("w:fldChar")
        el.set(qn("w:fldCharType"), field)
        r.append(el)
    if text is not None:
        el = OxmlElement(tag)
        el.set(_XML_SPACE, "preserve")
        el.text = text
        r.append(el)
    return r


def _quoted(text):
    """Text inside a field's quotation marks: a straight quote or a backslash would end it early."""
    return re.sub(r"[\x00-\x1f]", " ", text.replace("\\", "\\\\").replace('"', "”"))


def _mark(row, short, first):
    """The runs of a TA field. The first mark carries the entry as the table prints it."""
    runs = [_run(field="begin")]
    if first:
        runs.append(_run(' TA \\l "', "w:instrText"))
        if row["name"]:
            runs.append(_run(_quoted(row["name"]), "w:instrText", italic=True))
        runs.append(_run(_quoted((", " if row["name"] and row["cite"] else "") + row["cite"]) + '"', "w:instrText"))
        runs.append(_run(f' \\s "{_quoted(short)}" \\c {NUMBERS[row["category"]]} ', "w:instrText"))
    else:
        runs.append(_run(f' TA \\s "{_quoted(short)}" ', "w:instrText"))
    return runs + [_run(field="end")]


def _insert_after(records, offset, new):
    """Put runs into a paragraph right after the character before `offset`, splitting the run there and losing
    nothing in it."""
    i = next((i for i, (start, end, _) in enumerate(records) if start < offset <= end), None)
    if i is None:
        return
    start, end, r = records[i]
    if offset < end:
        right = OxmlElement("w:r")
        if r.find(qn("w:rPr")) is not None:
            right.append(deepcopy(r.find(qn("w:rPr"))))
        pos, cut = 0, offset - start
        for child in [c for c in r if c.tag != qn("w:rPr")]:
            size = _length(child)
            if pos >= cut:
                right.append(child)
            elif pos + size > cut:  # only w:t is longer than one character
                rest = OxmlElement("w:t")
                rest.text, child.text = child.text[cut - pos:], child.text[:cut - pos]
                for t in (rest, child):
                    t.set(_XML_SPACE, "preserve")
                right.append(rest)
            pos += size
        r.addnext(right)
        records[i:i + 1] = [(start, offset, r), (offset, end, right)]
    for x in reversed(new):
        r.addnext(x)


def _length(child):
    box = OxmlElement("w:r")
    box.append(deepcopy(child))
    return sum(len(v) for _, v in _run_pieces(box))


def _strip_old_marks(root):
    """Take out TA fields left by an earlier table, so that no citation is marked twice."""
    for p in root.iter(qn("w:p")):
        depth, field, is_mark = 0, [], False
        for r in list(p.iter(qn("w:r"))):
            char = r.find(qn("w:fldChar"))
            kind = char.get(qn("w:fldCharType")) if char is not None else None
            if kind == "begin":
                depth += 1
                if depth == 1:
                    field, is_mark = [], False
            if depth:
                field.append(r)
                said = "".join(t.text or "" for t in field[1].iter(qn("w:instrText"))) if len(field) == 2 else None
                if said is not None and depth == 1:
                    is_mark = bool(re.match(r"\s*TA\b", said))
            if kind == "end" and depth:
                depth -= 1
                if depth == 0 and is_mark:
                    for x in field:
                        x.getparent().remove(x)


def _styles(document):
    """Word's built-in table styles, added when the file does not define them yet."""
    names = {s.name.lower(): s for s in document.styles}
    entry, heading = names.get("table of authorities"), names.get("toa heading")
    section = document.sections[-1]
    width = Emu((section.page_width or Inches(8.5)) - (section.left_margin or Inches(1)) - (section.right_margin or Inches(1)))
    if entry is None:
        entry = document.styles.add_style("table of authorities", WD_STYLE_TYPE.PARAGRAPH, builtin=True)
        entry.base_style = document.styles["Normal"]
        fmt = entry.paragraph_format
        fmt.left_indent, fmt.first_line_indent, fmt.right_indent = Inches(0.25), Inches(-0.25), Inches(0.5)
        fmt.space_after, fmt.keep_together = Pt(6), True
        fmt.tab_stops.add_tab_stop(width, WD_TAB_ALIGNMENT.RIGHT, WD_TAB_LEADER.DOTS)
    if heading is None:
        heading = document.styles.add_style("toa heading", WD_STYLE_TYPE.PARAGRAPH, builtin=True)
        heading.base_style = document.styles["Normal"]
        heading.font.bold = True
        heading.paragraph_format.space_before, heading.paragraph_format.space_after = Pt(12), Pt(6)
        heading.paragraph_format.keep_with_next = True
    return entry.style_id, heading.style_id


def _paragraph(style, *runs):
    p, props, name = OxmlElement("w:p"), OxmlElement("w:pPr"), OxmlElement("w:pStyle")
    name.set(qn("w:val"), style)
    props.append(name)
    p.append(props)
    for r in runs:
        p.append(r)
    return p


def _entry(style, row, pages):
    tab = OxmlElement("w:r")
    tab.append(OxmlElement("w:tab"))
    runs = [_run(row["name"], italic=True)] if row["name"] else []
    rest = (", " if row["name"] and row["cite"] else "") + row["cite"]
    return _paragraph(style, *runs, *([_run(rest)] if rest else []), tab, _run(pages))


def _page_text(row, passim):
    return "passim" if passim and len(row["pages"]) >= 5 else ", ".join(row["pages"])


def _table(rows, styles, passim, live):
    """The table's paragraphs: one heading and one list for each kind of authority. `live` makes each a TOA field."""
    out = []
    for category in CATEGORIES:
        group = [r for r in rows if r["category"] == category]
        if not group:
            continue
        paragraphs = [_paragraph(styles[1], _run(category))]
        paragraphs += [_entry(styles[0], r, PENDING if live else _page_text(r, passim)) for r in group]
        if live:
            code = f' TOA \\h \\c "{NUMBERS[category]}"{" " + chr(92) + "p" if passim else ""} '
            for r in reversed([_run(field="begin"), _run(code, "w:instrText"), _run(field="separate")]):
                paragraphs[0].find(qn("w:pPr")).addnext(r)
            paragraphs[-1].append(_run(field="end"))
        out += paragraphs
    return out


def _update_on_open(document):
    settings = document.settings.element
    if settings.find(qn("w:updateFields")) is not None:
        settings.find(qn("w:updateFields")).set(qn("w:val"), "true")
        return
    el = OxmlElement("w:updateFields")
    el.set(qn("w:val"), "true")
    later = next((c for c in settings if etree.QName(c).localname in _AFTER_UPDATE), None)
    if later is not None:
        later.addprevious(el)
    else:
        settings.append(el)


def _balanced(paragraphs):
    """Whether removing these paragraphs keeps every field whole."""
    depth = 0
    for p in paragraphs:
        for c in p.iter(qn("w:fldChar")):
            depth += {"begin": 1, "end": -1}.get(c.get(qn("w:fldCharType")), 0)
            if depth < 0:
                return False
    return depth == 0


def _title():
    p = Paragraph(OxmlElement("w:p"), None)
    p.add_run("TABLE OF AUTHORITIES").bold = True
    p.paragraph_format.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.page_break_before = True
    return p._p


def _place(brief, zones, table):
    """Put the table where the old one was, else after the table of contents, else before the first heading of
    the brief. Returns what was done."""
    body = [p for p in brief.paragraphs if p["start"] < brief.notes]
    if zones["toa"]:
        start, end = zones["toa"]
        heads = [p for p in body if start <= p["start"] < end and _TOA_HEAD.match(brief.text[p["start"]:p["end"]].strip())]
        old = [p for p in body if start <= p["start"] < end and p not in heads[:1]]
        elements = [p["p"] for p in old]
        if heads and _balanced(elements) and not any(_in_table_cell(p) for p in elements):
            for new in reversed(table):
                heads[0]["p"].addnext(new)
            for p in elements:
                if p.find(f"{qn('w:pPr')}/{qn('w:sectPr')}") is not None:  # it also ends a section: keep the break
                    for child in [c for c in p if c.tag != qn("w:pPr")]:
                        p.remove(child)
                else:
                    p.getparent().remove(p)
            return "replaced"
    after = None
    if zones["toc"]:
        after = next((p["p"] for p in reversed(body) if p["start"] < zones["toc"][1]), None)
        while after is not None and after.getparent().tag != qn("w:body"):
            after = after.getparent()
        if after is not None:
            for new in reversed([_title(), *table]):
                after.addnext(new)
            _break_before(table[-1].getnext())
            return "added"
    heading = next((p["p"] for p in body if p["start"] >= (zones["toa"] or (0, 0))[1] and p["p"].getparent().tag == qn("w:body")
                    and _BODY_HEAD.match(brief.text[p["start"]:p["end"]].strip() or "-")), None)
    if heading is not None:
        for new in [_title(), *table]:
            heading.addprevious(new)
        _break_before(heading)
        return "added"
    last = brief.doc.element.body.find(qn("w:sectPr"))
    for new in [_title(), *table]:
        last.addprevious(new) if last is not None else brief.doc.element.body.append(new)
    return "end"


def _in_table_cell(p):
    return any(a.tag == qn("w:tc") for a in p.iterancestors())


def _break_before(p):
    """Start the brief itself on a new page after the table."""
    if p is not None and p.tag == qn("w:p"):
        Paragraph(p, None).paragraph_format.page_break_before = True


def into_brief(brief, result, work, passim=False):
    """Mark every citation in a Word brief and put the table in it. Returns (bytes, what was done)."""
    rows = dict(zip(work["keys"], result["authorities"]))
    document, reader = brief.doc, work["reader"]
    roots = [document.element.body, *brief.parts.values()]
    for root in roots:
        _strip_old_marks(root)
    front = work["toa"][1] if work["toa"] else 0
    refs = sorted((r for r in reader.refs if r["key"] in rows and r["start"] >= front and r["how"] not in ("parallel", "history")),
                  key=lambda r: r["start"])
    shorts, seen, marks = {}, set(), []
    for key, row in rows.items():
        shorts[key] = row["cite"].split(" (")[0][:80] if row["cite"] else row["name"][:80]
    clash = {s for s in shorts.values() if list(shorts.values()).count(s) > 1}
    for i, key in enumerate(shorts):
        if shorts[key] in clash:
            shorts[key] += f" [{i + 1}]"
    for r in refs:
        if (r["from"], r["key"]) in seen:
            continue
        marks.append((r, r["key"] not in {k for _, k in seen}))
        seen.add((r["from"], r["key"]))
    for r, first in reversed(marks):
        # After the citation's first word: a table gives the page where the citation starts.
        at = r["from"] + len(re.match(r"\S*", brief.text[r["from"]:])[0])
        p = next((p for p in brief.paragraphs if p["start"] <= r["from"] < p["end"]), None)
        if p:
            _insert_after(p["runs"], min(at, p["end"]), _mark(rows[r["key"]], shorts[r["key"]], first))
    done = _place(brief, work, _table(result["authorities"], _styles(document), passim, live=True))
    _update_on_open(document)
    for part, root in brief.parts.items():
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue(), done


def new_file(result, passim=False):
    """A Word file that holds only the table, with the page numbers read from the brief."""
    document = docx.Document()
    normal = document.styles["Normal"]
    normal.font.name, normal.font.size = "Times New Roman", Pt(12)
    for section in document.sections:
        section.left_margin = section.right_margin = Inches(1)
    head = document.add_paragraph()
    head.alignment = WD_ALIGN_PARAGRAPH.CENTER
    head.add_run("TABLE OF AUTHORITIES").bold = True
    for p in reversed(_table(result["authorities"], _styles(document), passim, live=False)):
        head._p.addnext(p)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()
