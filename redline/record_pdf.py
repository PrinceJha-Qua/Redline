"""The proof record as a PDF: a document a lawyer can read, print and keep with the filing, that carries
the full JSON record inside it as an attachment. `redline rerun` reads either file.

Everything is drawn in memory; nothing is written to disk.
"""
import io
import json
import logging
from functools import lru_cache
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import MethodReturnValue, XPos, YPos
from fpdf.fonts import FontFace

logging.getLogger("fontTools").setLevel(logging.ERROR)
logging.getLogger("fpdf").setLevel(logging.ERROR)
logging.getLogger("pypdf").setLevel(logging.CRITICAL)

FONTS = Path(__file__).parent / "fonts"
ATTACHMENT = "redline-record.json"
CERTIFICATE = "redline-certificate.json"  # what a certificate PDF carries instead; the record is inside it
MAX_ATTACHMENT = 40 * 1024 * 1024

INK, MUTED, RULE = (20, 18, 16), (96, 88, 78), (190, 182, 170)
RED, AMBER, GREEN, GREY = (178, 30, 22), (138, 83, 0), (13, 106, 59), (90, 82, 72)
RED_SOFT, PAPER = (252, 228, 224), (247, 243, 235)

NOT_SHOWN = (
    "It does not show that a case supports the point it is cited for, or that a quotation is accurate.",
    "“Good law” means no overruling found in Redline's data. That data tracks Supreme Court decisions that were "
    "expressly overruled and the cases that rely on them. It does not track reversals or other negative treatment.",
    "Citations listed as not checked are not verified and not accused. A person has to look them up.",
    "The record ID is a hash of the contents, not a signature. The date comes from the computer that made the "
    "record. What makes the record worth trusting is that anyone can run it again.",
    "It is not legal advice, and it is not a certification. The person who signs a filing is still responsible for it.",
)


@lru_cache(maxsize=1)
def _glyphs():
    from fontTools.ttLib import TTFont
    sets = [set(TTFont(FONTS / f"IBMPlex{n}.ttf").getBestCmap()) for n in ("Serif-Regular", "Serif-Bold", "Serif-Italic", "Mono-Regular")]
    return set.intersection(*sets)


def _t(value):
    """Text the fonts can draw: control characters become spaces, and unknown letters a visible mark."""
    glyphs = _glyphs()
    return "".join(c if ord(c) in glyphs else " " if c.isspace() or not c.isprintable() else "?"
                   for c in str("" if value is None else value))


class _Page(FPDF):
    def __init__(self, title, label):
        super().__init__(unit="pt", format="Letter")
        self.label = label
        self.set_margins(64, 60, 64)
        self.set_auto_page_break(True, 66)
        for style, name in (("", "Serif-Regular"), ("B", "Serif-Bold"), ("I", "Serif-Italic")):
            self.add_font("Serif", style, FONTS / f"IBMPlex{name}.ttf")
        self.add_font("Mono", "", FONTS / "IBMPlexMono-Regular.ttf")
        self.set_title(title)
        self.set_creator("Redline")
        self.set_lang("en-US")

    def footer(self):
        self.set_y(-44)
        self.face("Mono", 7.5, MUTED)
        self.cell(0, 10, self.label)
        self.set_x(self.l_margin)
        self.cell(0, 10, f"Page {self.page_no()} of {{nb}}", align="R")

    # ---- small drawing helpers
    def face(self, family="Serif", size=10.5, colour=INK, style=""):
        self.set_font(family, style, size)
        self.set_text_color(*colour)

    def para(self, text, size=10.5, colour=INK, style="", family="Serif", after=6, lead=1.42, link="", align="L", indent=0):
        self.face(family, size, colour, style)
        self.set_x(self.l_margin + indent)
        self.multi_cell(self.epw - indent, size * lead, _t(text), align=align, link=link, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(after)

    def height_of(self, text, size, width=None, style="", family="Serif", lead=1.42):
        self.face(family, size, INK, style)
        return self.multi_cell(width or self.epw, size * lead, _t(text), dry_run=True, output=MethodReturnValue.HEIGHT)

    def room(self, height):
        """Start a new page unless `height` points are left on this one."""
        if self.get_y() + height > self.page_break_trigger and self.get_y() > self.t_margin + 1:
            self.add_page()

    def heading(self, text, note=None, keep=110):
        self.ln(10)
        self.room(keep)
        self.start_section(_t(text))
        self.para(text, 15, style="B", after=3, lead=1.25)
        if note:
            self.para(note, 9.5, MUTED, after=8)


def _cited(c):
    """The citation as the brief gives it: name, citation, pin, court and year."""
    q = c["cited"]
    name = q["name"] or q["short_name"]
    pin = f", {q['pin']}" if q["pin"] and q["pin"] != q["page"] and not q["short"] else ""
    where = " ".join(str(x) for x in (q["court"], q["year"]) if x)
    return f"{name + ', ' if name else ''}{q['text']}{pin}{f' ({where})' if where else ''}"


def _real(case):
    where = " ".join(str(x) for x in (case.get("court") if case.get("court") != "U.S." else "", case.get("year")) if x)
    return f"{case['name']}, {case['cite']}{f' ({where})' if where else ''}"


def _pages(case):
    if case.get("sure_last"):
        return f"pages {case['first_page']} to at least {case['sure_last']}"
    return f"pages {case['first_page']}–{case['last_page']}"


def _strip(pdf, page_map, cited_page):
    """The stretch of the volume around the cited page: who owns which pages, and where the citation lands."""
    on = next((c for c in page_map["on"] if c["first_page"] < cited_page < (c["last_page"] or 0)), page_map["on"][0])
    boxes = [(page_map["before"], 0.24), (on, 0.52), (page_map["after"], 0.24)]
    x, y, h = pdf.l_margin, pdf.get_y() + 20, 42
    for case, share in boxes:
        w = pdf.epw * share
        real = case is on
        pdf.set_draw_color(*(INK if real else RULE))
        pdf.set_line_width(1.4 if real else 0.7)
        pdf.set_fill_color(*((255, 255, 255) if real else PAPER))
        pdf.rect(x, y, w, h, style="DF")
        if case:
            pdf.face("Serif", 9.5 if real else 8, INK if real else MUTED, "B" if real else "")
            name = _t(case["name"])
            while pdf.get_string_width(name) > w - 14 and len(name) > 4:
                name = name[:-2].rstrip(" .,") + "…"
            pdf.text(x + 7, y + 17, name)
            pdf.face("Mono", 7.5, INK if real else MUTED)
            pdf.text(x + 7, y + 32, _pages(case))
        x += w
    # the cited page, at its true position inside the case that owns it
    left, width = pdf.l_margin + pdf.epw * 0.24, pdf.epw * 0.52
    span = max(1, (on.get("sure_last") or on["last_page"]) - on["first_page"])
    at = left + width * min(max((cited_page - on["first_page"]) / span, 0.0), 1.0)
    label = f"cited: page {cited_page}"
    pdf.set_draw_color(*RED)
    pdf.set_line_width(1.8)
    pdf.line(at, y - 5, at, y + h + 5)
    pdf.face("Mono", 8, RED)
    w = pdf.get_string_width(label)
    pdf.text(min(max(at - w / 2, pdf.l_margin), pdf.l_margin + pdf.epw - w), y - 9, label)
    pdf.set_y(y + h + 14)


def _fabricated(pdf, c):
    title = f"{c['n']}.  {_cited(c)}"
    has_map = bool(c.get("page_map") and c["page_map"]["on"])
    pdf.room(pdf.height_of(title, 11.5, style="B") + pdf.height_of(c["reason"], 10.5) + (90 if has_map else 20) + 30)
    pdf.para(title, 11.5, style="B", after=4)
    if has_map:
        _strip(pdf, c["page_map"], c["cited"]["page"])
    pdf.para(c["reason"], after=5)
    if c["real_case"]:
        pdf.para(f"On that page: {_real(c['real_case'])}", style="B", after=1)
        if c["real_case"].get("link"):
            pdf.para(c["real_case"]["link"], 8.5, MUTED, family="Mono", after=5, link=c["real_case"]["link"])
        elif c["real_case"].get("attested"):
            pdf.para(f"Known from {c['real_case']['attested']:,} later opinions that cite it by name at this place.", 9.5, MUTED, after=5)
    if c["same_name"]:
        pdf.para("Real cases with the cited name, to compare with what the brief meant:", 9.5, MUTED, after=1)
        for s in c["same_name"]:
            pdf.para(_real(s), 9.5, after=1, indent=12, link=s.get("link") or "")
    pdf.ln(12)


def _attention(pdf, c):
    title = f"{c['n']}.  {_cited(c)}"
    pdf.room(pdf.height_of(title, 11, style="B") + pdf.height_of(c["reason"], 10.5) + 24)
    pdf.para(title, 11, style="B", after=3)
    pdf.para(c["reason"], after=3)
    for w in c["warnings"]:
        pdf.para(w, colour=AMBER, after=3)
    # The reason already names what overruled the case, or the first overruled case it relies on.
    for i, ch in enumerate(c["stands_on"][:3] if c["status"] == "caution" else []):
        words = (ch.get("parenthetical") or "").strip(" \"“”")
        said = f" The court's words when citing it: “{words}”" if words else ""
        if i == 0:
            if said:
                pdf.para(said.strip(), 9.5, MUTED, after=2, indent=12)
            continue
        pdf.para(f"Also relies on {ch['case']['name']}, {ch['case']['cite']} ({ch['case']['year']}), overruled by "
                 f"{ch['overruled_by']['name']}, {ch['overruled_by']['cite']} ({ch['overruled_by']['year']}).{said}",
                 9.5, MUTED, after=2, indent=12)
    pdf.ln(9)


def _table(pdf, heads, widths, rows):
    pdf.face("Serif", 9)
    pdf.set_draw_color(*RULE)
    pdf.set_line_width(0.6)
    pdf.set_fill_color(255, 255, 255)
    with pdf.table(col_widths=widths, line_height=12.5, padding=(4, 5), text_align="LEFT", first_row_as_headings=True,
                   headings_style=FontFace(emphasis="BOLD", color=INK, fill_color=PAPER)) as table:
        for row in (heads, *rows):
            r = table.row()
            for text in row:
                r.cell(_t(text))
    pdf.ln(8)


def render(record):
    """The record as PDF bytes, with the JSON record attached."""
    pdf = _Page("Citation proof record", f"Redline proof record {record['id'][:16]}")
    draw(pdf, record)
    attach(pdf, record, ATTACHMENT, "The Redline proof record, for redline rerun")
    return bytes(pdf.output())


def attach(pdf, value, name, about):
    pdf.embed_file(bytes=json.dumps(value, ensure_ascii=False, indent=1).encode("utf-8", "replace"), basename=name,
                   mime_type="application/json", desc=about)


def draw(pdf, record, attachment=ATTACHMENT, file="this-record.pdf"):
    """The record's pages, starting on a new one."""
    pdf.add_page()
    s, doc, data = record["summary"], record["document"], record["data"]
    cs = record["citations"]
    fake = [c for c in cs if c["verdict"] == "FABRICATED"]
    unknown = [c for c in cs if c["verdict"] == "UNVERIFIABLE"]
    real = [c for c in cs if c["verdict"] == "VERIFIED"]
    look = [c for c in real if c["status"] != "good law" or c["warnings"]]
    fine = [c for c in real if c not in look]

    pdf.para("Citation proof record", 25, style="B", after=8, lead=1.15)
    pdf.para("Each case citation in the document named below, checked against the published case reporters. For every "
             "citation that cannot be right, this record names the real case printed on the cited page. "
             "No AI model decided any answer here, and every answer can be run again.", 11, MUTED, after=12)
    facts = [("Document", doc["name"] or "Pasted text"),
             ("Law as of", f"{doc['as_of']}, the filing year given" if doc["as_of"] else "The date of this record"),
             ("Checked", record["created"].replace("T", " at ").replace("Z", " UTC")),
             ("Checked against", f"{data['cases']:,} published US cases (Redline data built {data['built']})"
              if isinstance(data["cases"], int) else f"Redline data built {data['built']}")]
    for k, v in facts:
        pdf.face("Serif", 10, MUTED)
        y = pdf.get_y()
        pdf.cell(104, 15, k)
        pdf.set_xy(pdf.l_margin + 104, y)
        pdf.face("Serif", 10)
        pdf.multi_cell(pdf.epw - 104, 15, _t(v), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(14)

    tiles = [(len(fake), "cannot be right", RED), (len(look), "exist, read before relying", AMBER),
             (len(fine), "exist as cited", GREEN), (len(unknown), "not checked, look up by hand", GREY)]
    w, y = pdf.epw / 4, pdf.get_y()
    for i, (n, label, colour) in enumerate(tiles):
        x = pdf.l_margin + i * w
        pdf.set_draw_color(*colour)
        pdf.set_line_width(2)
        pdf.line(x, y, x + w - 12, y)
        pdf.set_xy(x, y + 7)
        pdf.face("Serif", 24, colour, "B")
        pdf.cell(w - 12, 28, f"{n:,}")
        pdf.set_xy(x, y + 36)
        pdf.face("Serif", 9.5)
        pdf.multi_cell(w - 14, 12.5, label, align="L")
    pdf.set_y(y + 70)

    if not cs:
        pdf.para("No case citations were found in the document.", after=8)
    if fake:
        pdf.heading("Cannot be right", "The cited page belongs to a different case, or the reporter series does not "
                    "exist or was not yet in print. The red line marks where the citation lands in the volume.", keep=240)
        for c in fake:
            _fabricated(pdf, c)
    if look:
        pdf.heading("Exist, but read before relying on them", "The case is real. Something about the citation or the "
                    "law it rests on needs a look.")
        for c in look:
            _attention(pdf, c)
    if unknown:
        pdf.heading("Not checked: look these up by hand", "Redline could not prove these either way. The blank columns are "
                    "for the person who looks each one up.")
        _table(pdf, ("No.", "Citation", "Why Redline could not check it", "Source used", "Initials, date"), (7, 31, 34, 15, 13),
               [(c["n"], _cited(c), _short_reason(c), "", "") for c in unknown])
    if fine:
        pdf.heading("Exist as cited", "The cited page belongs to this case, and the name agrees wherever the document gives one. Redline's data shows "
                    f"no overruling{' by ' + str(doc['as_of']) if doc['as_of'] else ''}.")
        _table(pdf, ("No.", "Citation in the document", "Case in the reporter"), (7, 46, 47),
               [(c["n"], _cited(c), _real(c["real_case"])) for c in fine])

    pdf.heading("Run this record again", keep=190)
    pdf.para("The complete record, with every query and its result, is attached to this PDF as "
             f"{attachment}. Anyone can repeat the check with Redline, which is free and open source "
             "(github.com/PrinceJha-Qua/Redline). Put the file on the Rerun page of a Redline server, or run:", after=5)
    pdf.para(f"redline rerun {file} --brief the-brief.docx", 9.5, family="Mono", after=5, indent=12)
    pdf.para("Redline reads each citation afresh, asks the same questions, and reports any answer that differs. With the "
             "brief, it also confirms that the list above is complete.", after=8)
    for k, v in (("Record ID", record["id"]), ("Data fingerprint", data["fingerprint"]), ("Rules", record["engine"]["rules"]),
                 ("Document text", doc["text_sha256"])):
        pdf.face("Serif", 8.5, MUTED)
        pdf.cell(88, 12, k)
        pdf.face("Mono", 7.6)
        pdf.cell(0, 12, _t(v), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.para("SHA-256 hashes. The document's own text is not in this record.", 8.5, MUTED, after=4)

    pdf.heading("What this record does not show", keep=130)
    for line in NOT_SHOWN:
        pdf.face("Serif", 10)
        pdf.cell(12, 14, "•")
        pdf.multi_cell(pdf.epw - 12, 14, _t(line), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(3)


def _short_reason(c):
    if c.get("reason_code") == "after_coverage":
        return "Newer than the data this copy of Redline holds."
    if c.get("reason_code") == "outside_coverage":
        return f"{c['cited']['reporter'] or 'This reporter'} is not in the data this copy of Redline holds."
    return c["reason"]


def attached_record(data):
    """The JSON inside a proof-record or certificate PDF."""
    from pypdf import PdfReader

    from .record import RecordError
    try:
        files = PdfReader(io.BytesIO(data)).attachments
        found = files.get(CERTIFICATE) or files.get(ATTACHMENT)
    except Exception:  # pypdf raises many kinds of error on a broken file
        raise RecordError("This PDF could not be read.") from None
    if not found:
        raise RecordError("This PDF has no proof record inside it. Printing or merging a PDF can drop its "
                          "attachments; use the original file or the .json record.")
    if len(found[0]) > MAX_ATTACHMENT:
        raise RecordError("The proof record in this PDF is too large.")
    return found[0]
