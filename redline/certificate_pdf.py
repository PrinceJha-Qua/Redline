"""The verification certificate as a PDF: the page to sign, then the proof record behind it, with the whole
certificate attached as JSON. Drawn in memory; the signature and date are always left blank."""
from fpdf.enums import XPos, YPos

from . import certificate as certificates
from .record_pdf import CERTIFICATE, GREEN, INK, MUTED, RED, RULE, _Page, _cited, _t, _table, attach, draw

LIMITS = (
    "Redline can miss a citation in a form it does not recognize. Compare the list in the proof record with the document.",
    "Redline checked case citations only. It did not check statutes, rules, regulations or secondary sources.",
    "It did not check that a case supports the point it is cited for, or that a quotation is accurate.",
    "The fingerprints are of the file that was checked. A later edit, or a conversion to PDF, gives a different file.",
    "No court has approved this form. Check your court's rule or the judge's standing order for what it requires.",
)


def _facts(pdf, rows, label=116):
    for k, v, colour in rows:
        pdf.face("Serif", 10, MUTED)
        pdf.room(16)
        y = pdf.get_y()
        pdf.cell(label, 15, k)
        pdf.set_xy(pdf.l_margin + label, y)
        pdf.face("Serif", 10, colour)
        pdf.multi_cell(pdf.epw - label, 15, _t(v), align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _hashes(pdf, rows):
    for k, v in rows:
        pdf.face("Serif", 8.5, MUTED)
        pdf.cell(104, 12.5, k)
        pdf.face("Mono", 7.6)
        pdf.cell(0, 12.5, _t(v), new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _when(value):
    return value.replace("T", " at ").replace("Z", " UTC")


def _checked(record):
    """What Redline found, in one paragraph of plain counts."""
    s = record["summary"]
    n = s["citations"]
    left = certificates.left_to_signer(record)
    fake, unknown = s["fabricated"], s["unverifiable"]
    look = len(left) - fake - unknown
    clean = n - len(left)
    said = [f"Redline found {n:,} case citation{'s' if n != 1 else ''} in the document."]
    if clean:
        said.append(f"{clean:,} {'match' if clean != 1 else 'matches'} a case printed at the cited place in the reporter, "
                    "with no overruling in Redline's data.")
    if look:
        said.append(f"{look:,} {'exist' if look != 1 else 'exists'} but need{'' if look != 1 else 's'} a look before being relied on.")
    if unknown:
        said.append(f"{unknown:,} could not be checked with Redline's data.")
    if fake:
        said.append(f"{fake:,} conflict{'' if fake != 1 else 's'} with Redline's data; the signer says where "
                    f"{'each was' if fake != 1 else 'it was'} found.")
    return " ".join(said)


def _signature(pdf, d):
    pdf.ln(22)
    x, w = pdf.l_margin, pdf.epw
    y = pdf.get_y() + 14
    pdf.set_draw_color(*INK)
    pdf.set_line_width(0.8)
    pdf.line(x, y, x + w * 0.62, y)
    pdf.line(x + w * 0.7, y, x + w, y)
    pdf.face("Serif", 8.5, MUTED)
    pdf.text(x, y + 12, "Signature")
    pdf.text(x + w * 0.7, y + 12, "Date")
    pdf.set_y(y + 20)
    for line in (d["signer"], f"Bar no. {d['bar_number']}" if d["bar_number"] else "", d["firm"]):
        if line:
            pdf.para(line, 10, after=0)


def render(certificate):
    """The certificate as PDF bytes."""
    d, record = certificate["details"], certificate["record"]
    doc, data = record["document"], record["data"]
    when = certificates.dated(certificate)
    pdf = _Page("Certificate of citation verification", f"Redline certificate {certificate['id'][:16]}")
    pdf.add_page()
    if d["court"]:
        pdf.para(d["court"], 11.5, style="B", after=2, align="C")
    caption = ", ".join(x for x in (d["case_name"], f"No. {d['case_number']}" if d["case_number"] else "") if x)
    if caption:
        pdf.para(caption, 10.5, after=2, align="C")
    if d["judge"]:
        pdf.para(d["judge"], 10.5, after=2, align="C")
    if d["court"] or caption or d["judge"]:
        pdf.ln(8)
        pdf.set_draw_color(*RULE)
        pdf.set_line_width(0.7)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.l_margin + pdf.epw, pdf.get_y())
        pdf.ln(14)
    pdf.para("Certificate of citation verification", 22, style="B", after=10, lead=1.15)

    stamped = {"valid": f"{_when(when.get('time', ''))}, signed by {when.get('authority')}",
               "invalid": f"Not valid. {when.get('reason')}",
               "none": "None. The time above comes from the computer that made this certificate."}[when["state"]]
    cases = f"{data['cases']:,} published US cases" if isinstance(data["cases"], int) else "Redline's data"
    rows = [("Document", d["title"], INK), ("File", doc["name"], INK),
            ("Law as of", str(doc["as_of"] or ""), INK), ("Checked", _when(record["created"]), INK),
            ("Independent time", stamped, {"valid": GREEN, "invalid": RED, "none": INK}[when["state"]]),
            ("Checked against", f"{cases}, data built {data['built']}", INK)]
    _facts(pdf, [r for r in rows if r[1]])

    pdf.heading("What was checked", keep=80)
    pdf.para(_checked(record))
    left = certificates.left_to_signer(record)
    if left:
        pdf.heading("For the signer to check", "Each of these needs a person. The signer looks it up and writes down "
                    "where.", keep=130)
        cited = {c["n"]: c for c in record["citations"]}
        _table(pdf, ("No.", "Citation", "Why", "Where the signer found it", "Initials"), (7, 30, 34, 20, 9),
               [(c["n"], _cited(cited[c["n"]]), c["why"], d["found_in"].get(str(c["n"]), ""), "") for c in left])

    # The statement and the signature line stay on one page.
    s = d["statement"]
    ai = {"none": "Generative AI was not used to prepare the document.",
          "used": f"Generative AI was used to prepare the document: {d['ai_detail']}", "": ""}[d["ai"]]
    source = f"Wording from {s['rule'] or 'the source'}{': ' + s['url'] if s['url'] else ''}" if s["rule"] or s["url"] else ""
    tall = sum(pdf.height_of(x, 11.5) + 10 for x in (s["text"], ai, source) if x) + 150
    pdf.heading("Signer's statement", keep=min(tall, 600))
    pdf.para(s["text"], 11.5, after=8)
    if ai:
        pdf.para(ai, 11.5, after=8)
    if source:
        pdf.para(source, 8.5, MUTED, after=0, link=s["url"])
    pdf.room(110)
    _signature(pdf, d)

    pdf.heading("Fingerprints", "Each is a SHA-256 hash. A changed file, record or data set gives a different one.", keep=130)
    _hashes(pdf, [("Document file", doc["file_sha256"] or "not a file"), ("Document words", doc["text_sha256"]),
                  ("Data", data["fingerprint"]), ("Proof record", record["id"]), ("This certificate", certificate["id"])])
    pdf.ln(6)
    pdf.para("To check this certificate, give this PDF and the document to Redline's Rerun page, or run: "
             "redline rerun this-certificate.pdf --brief the-document.docx. The proof record follows.", 9.5, MUTED)
    pdf.heading("What this certificate does not cover", keep=110)
    for line in LIMITS:
        pdf.face("Serif", 9.5)
        pdf.cell(12, 13.5, "•")
        pdf.multi_cell(pdf.epw - 12, 13.5, line, align="L", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.ln(2)

    draw(pdf, record, CERTIFICATE, "this-certificate.pdf")
    attach(pdf, certificate, CERTIFICATE, "The Redline certificate and its proof record, for redline rerun")
    return bytes(pdf.output())
