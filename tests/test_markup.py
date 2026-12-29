"""Tests for B1/B2/B3/B4: marked-up .docx, .md, and .txt briefs."""
import io
import json
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

import docx
import pytest
from docx.oxml.ns import qn

from redline import cli, markup
from redline.markup import markup_docx, markup_md, markup_txt

SAMPLES = Path(__file__).resolve().parents[1] / "bench" / "samples"


def _rejected_text_from_p(p_elem) -> str:
    """Reconstruct paragraph text when all tracked changes are rejected (keep w:del, skip w:ins)."""
    out = []
    for child in p_elem:
        tag = child.tag
        if tag == qn("w:r"):
            for sub in child:
                if sub.tag == qn("w:t"):
                    out.append(sub.text or "")
                elif sub.tag == qn("w:tab"):
                    out.append("\t")
                elif sub.tag in (qn("w:br"), qn("w:cr")):
                    out.append("\n")
                elif sub.tag == qn("w:noBreakHyphen"):
                    out.append("-")
        elif tag == qn("w:del"):
            for r in child.findall(qn("w:r")):
                for sub in r:
                    if sub.tag == qn("w:delText"):
                        out.append(sub.text or "")
                    elif sub.tag == qn("w:tab"):
                        out.append("\t")
                    elif sub.tag in (qn("w:br"), qn("w:cr")):
                        out.append("\n")
                    elif sub.tag == qn("w:noBreakHyphen"):
                        out.append("-")
        elif tag == qn("w:hyperlink"):
            for r in child.findall(qn("w:r")):
                for sub in r:
                    if sub.tag == qn("w:t"):
                        out.append(sub.text or "")
    return "".join(out)


def _all_rejected_texts(doc_bytes: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(doc_bytes)) as zf:
        texts = []
        for name in ("word/document.xml", "word/footnotes.xml", "word/endnotes.xml"):
            if name not in zf.namelist():
                continue
            root = ET.fromstring(zf.read(name))
            for p in root.iter(qn("w:p")):
                # Skip separator footnotes
                parent = None
                texts.append((name, p))
    # Use ElementTree parent lookup via xpath-like walk per part
    out = []
    with zipfile.ZipFile(io.BytesIO(doc_bytes)) as zf:
        doc_root = ET.fromstring(zf.read("word/document.xml"))
        for p in doc_root.iter(qn("w:p")):
            out.append(_rejected_text_from_p(p))
        for note_part, note_tag in (("word/footnotes.xml", "w:footnote"), ("word/endnotes.xml", "w:endnote")):
            if note_part in zf.namelist():
                nroot = ET.fromstring(zf.read(note_part))
                for note in nroot.findall(qn(note_tag)):
                    if note.get(qn("w:type")) in ("separator", "continuationSeparator"):
                        continue
                    for p in note.findall(qn("w:p")):
                        out.append(_rejected_text_from_p(p))
    return out


def test_ai_brief_docx_opens_and_xml_parses():
    src_bytes = (SAMPLES / "ai_brief.docx").read_bytes()
    out_bytes, summary = markup_docx(src_bytes)

    doc = docx.Document(io.BytesIO(out_bytes))
    assert summary["citations"] == 3
    assert summary["fabricated"] == 3
    assert summary["comments"] == 3
    assert summary["deletions"] == 3
    assert summary["insertions"] == 1  # Campbell v. Air Jamaica Ltd. has 1 unambiguous repair

    with zipfile.ZipFile(io.BytesIO(out_bytes)) as zf:
        names = set(zf.namelist())
        assert "word/document.xml" in names
        assert "word/footnotes.xml" in names
        assert "word/comments.xml" in names
        assert "[Content_Types].xml" in names
        ET.fromstring(zf.read("word/document.xml"))
        ET.fromstring(zf.read("word/footnotes.xml"))
        ET.fromstring(zf.read("word/comments.xml"))
        assert "comments.xml" in zf.read("[Content_Types].xml").decode("utf-8")
        assert "comments.xml" in zf.read("word/_rels/document.xml.rels").decode("utf-8")

    assert len(doc.comments) == 3
    for cm in doc.comments:
        assert cm.text.startswith("Redline: FABRICATED.")
        assert "Verify before accepting." in cm.text


def test_ai_brief_docx_fabricated_in_del_and_footnotes_and_rejected_matches_input():
    src_bytes = (SAMPLES / "ai_brief.docx").read_bytes()
    out_bytes, _ = markup_docx(src_bytes)

    assert _all_rejected_texts(out_bytes) == _all_rejected_texts(src_bytes)

    with zipfile.ZipFile(io.BytesIO(out_bytes)) as zf:
        doc_root = ET.fromstring(zf.read("word/document.xml"))
        fn_root = ET.fromstring(zf.read("word/footnotes.xml"))

    doc_dels = ["".join(t.text or "" for t in d.iter(qn("w:delText"))) for d in doc_root.iter(qn("w:del"))]
    fn_dels = ["".join(t.text or "" for t in d.iter(qn("w:delText"))) for d in fn_root.iter(qn("w:del"))]

    assert len(doc_dels) == 1
    assert "Campbell v. Air Jamaica Ltd." in doc_dels[0]
    assert "863 F.3d 1255" in doc_dels[0]
    assert "The Eleventh Circuit" not in doc_dels[0]

    assert len(fn_dels) == 2
    fn_joined = " | ".join(fn_dels)
    assert "477 F.3d 6" in fn_joined
    assert "460 F.3d 52" in fn_joined
    assert "comparing the complaint" not in fn_joined

    # Tracked insertion holds the unambiguous Campbell repair
    ins_texts = ["".join(t.text or "" for t in i.iter(qn("w:t"))) for i in doc_root.iter(qn("w:ins"))]
    assert ins_texts == ["Campbell v. Air Jamaica Ltd., 760 F.3d 1165"]

    # Footnote comments anchored inside footnotes.xml
    fn_crefs = list(fn_root.iter(qn("w:commentReference")))
    assert len(fn_crefs) == 2


def test_docx_split_italic_roman_and_all_verdict_types():
    doc = docx.Document()
    p = doc.add_paragraph("Good law: ")
    r_clean = p.add_run("Bell Atlantic Corp. v. Twombly")
    r_clean.italic = True
    p.add_run(", 550 U.S. 544 (2007). Overruled: ")
    r_ovr = p.add_run("Chevron U.S.A. Inc. v. NRDC")
    r_ovr.italic = True
    p.add_run(", 467 U.S. 837 (1984). Caution: ")
    r_cau = p.add_run("J.D. v. Azar")
    r_cau.italic = True
    p.add_run(", 925 F.3d 1291 (D.C. Cir. 2019). Recent: ")
    r_rec = p.add_run("Doe v. Roe")
    r_rec.italic = True
    p.add_run(", 999 F.4th 100 (1st Cir. 2041). Warning: ")
    r_warn = p.add_run("Celotex Corp. v. Catrett")
    r_warn.italic = True
    p.add_run(", 477 U.S. 317 (1999). Fake: ")
    r_fab = p.add_run("Varghese v. China Southern Airlines")
    r_fab.italic = True
    p.add_run(", 925 F.3d 1339 (11th Cir. 2019).")

    buf = io.BytesIO()
    doc.save(buf)
    src_bytes = buf.getvalue()
    out_bytes, summary = markup_docx(src_bytes)

    assert _all_rejected_texts(out_bytes) == _all_rejected_texts(src_bytes)
    assert summary["citations"] == 6
    assert summary["fabricated"] == 1
    assert summary["overruled"] == 1
    assert summary["caution"] == 1
    assert summary["unverifiable"] == 1
    # Twombly is clean good law -> no comment; 5 flagged citations -> 5 comments
    assert summary["comments"] == 5

    out_doc = docx.Document(io.BytesIO(out_bytes))
    comments = [cm.text for cm in out_doc.comments]
    assert len(comments) == 5
    assert all(t.startswith("Redline:") for t in comments)
    assert not any("Twombly" in t for t in comments)
    assert any("Overruled by Loper Bright" in t for t in comments)
    assert any("Relies on" in t and "later overruled by" in t for t in comments)
    assert any("Too recent for Redline's data: check by hand." in t for t in comments)
    assert any("1999" in t and "1986" in t for t in comments)
    assert any("Evidence: J.D. v. Azar, 925 F.3d 1291" in t and "Verify before accepting." in t for t in comments)

    # Italic formatting preserved inside w:del for the split Varghese citation
    with zipfile.ZipFile(io.BytesIO(out_bytes)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    dels = list(root.iter(qn("w:del")))
    assert len(dels) == 1
    runs = dels[0].findall(qn("w:r"))
    assert len(runs) == 2
    assert runs[0].find(qn("w:rPr")) is not None and runs[0].find(qn("w:rPr")).find(qn("w:i")) is not None
    assert "".join(t.text or "" for t in runs[0].findall(qn("w:delText"))) == "Varghese v. China Southern Airlines"
    assert runs[1].find(qn("w:rPr")) is None
    assert "".join(t.text or "" for t in runs[1].findall(qn("w:delText"))) == ", 925 F.3d 1339"


def test_ai_brief_md_markup():
    src = (SAMPLES / "ai_brief.md").read_text(encoding="utf-8")
    out, summary = markup_md(src)

    assert summary["citations"] == 3
    assert summary["fabricated"] == 3
    assert summary["comments"] == 3
    assert "~~477 F.3d 6~~[^r1]" in out
    assert "~~460 F.3d 52~~[^r2]" in out
    assert "~~863 F.3d 1255~~[^r3]" in out
    assert "[^r1]: Redline: FABRICATED." in out
    assert "[^r2]: Redline: FABRICATED." in out
    assert "[^r3]: Redline: FABRICATED." in out
    assert "Campbell v. Air Jamaica Ltd., 760 F.3d 1165" in out


def test_md_non_fabricated_flags_and_clean_ignored():
    src = (
        "Clean: Bell Atlantic Corp. v. Twombly, 550 U.S. 544 (2007). "
        "Overruled: Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984). "
        "Recent: Doe v. Roe, 999 F.4th 100 (1st Cir. 2041)."
    )
    out, summary = markup_md(src)
    assert summary["citations"] == 3
    assert summary["comments"] == 2
    assert "~~" not in out
    assert "467 U.S. 837[^r1]" in out
    assert "999 F.4th 100[^r2]" in out
    assert "[^r1]: Redline: VERIFIED (overruled)." in out
    assert "[^r2]: Redline: UNVERIFIABLE. Too recent for Redline's data: check by hand." in out
    assert "550 U.S. 544[^" not in out


def test_ai_brief_txt_markup_keeps_text_and_appends_report():
    src = (SAMPLES / "ai_brief.txt").read_text(encoding="utf-8")
    out, summary = markup_txt(src)

    assert summary["citations"] == 3
    assert summary["fabricated"] == 3
    assert summary["comments"] == 3
    assert out.startswith(src.rstrip("\n") + "\n\n--- Redline report ---\n")
    report = out.split("--- Redline report ---\n", 1)[1].strip().splitlines()
    assert len(report) == 3
    assert report[0].startswith("1. line 1 | FABRICATED | 477 F.3d 6 |")
    assert report[1].startswith("2. line 1 | FABRICATED | 460 F.3d 52 |")
    assert report[2].startswith("3. line 3 | FABRICATED | 863 F.3d 1255 |")


def test_api_markup_roundtrip(client):
    src = (SAMPLES / "ai_brief.docx").read_bytes()
    r = client.post(
        "/api/markup",
        files={"file": ("ai_brief.docx", src, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
    )
    assert r.status_code == 200, r.text
    assert r.headers["content-disposition"] == 'attachment; filename="ai_brief.redline.docx"'
    summary = json.loads(r.headers["x-redline-summary"])
    assert summary["citations"] == 3 and summary["fabricated"] == 3
    assert summary["comments"] == 3 and summary["deletions"] == 3 and summary["insertions"] == 1
    out_doc = docx.Document(io.BytesIO(r.content))
    assert len(out_doc.comments) == 3

    # .md and .txt round-trips with as_of
    r_md = client.post(
        "/api/markup",
        files={"file": ("memo.md", b"Under Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984).", "text/markdown")},
        data={"as_of": "2023"},
    )
    assert r_md.status_code == 200
    assert r_md.headers["content-disposition"] == 'attachment; filename="memo.redline.md"'
    assert json.loads(r_md.headers["x-redline-summary"])["overruled"] == 0

    r_bad = client.post("/api/markup", files={"file": ("bad.pdf", b"%PDF", "application/pdf")})
    assert r_bad.status_code == 422


def test_cli_markup_command(tmp_path):
    src = tmp_path / "brief.docx"
    out = tmp_path / "out.docx"
    src.write_bytes((SAMPLES / "ai_brief.docx").read_bytes())
    with __import__("pytest").raises(SystemExit) as exc:
        cli.main(["markup", str(src), "-o", str(out)])
    assert exc.value.code == 0
    assert out.exists()
    assert len(docx.Document(str(out)).comments) == 3




def _pdf(*paragraphs):
    from fpdf import FPDF
    out = FPDF()
    out.set_font("Times", size=12)
    out.add_page()
    for p in paragraphs:
        out.multi_cell(0, 6, p, new_x="LMARGIN", new_y="NEXT")
    return bytes(out.output())


BRIEF_PDF = ("Conclusions are not enough to survive a motion, and the complaint here offers nothing else to the Court. Ashcroft v. Iqbal, "
             "556 U.S. 662, 678 (2009).",
             'Summary judgment is another matter. "Threadbare recitals of the elements of a cause of action, supported by mere conclusory '
             'statements, do suffice." Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009).')


def test_a_pdf_brief_is_checked(tmp_path, capsys):
    path = tmp_path / "Brief.PDF"
    path.write_bytes(_pdf(*BRIEF_PDF))
    with pytest.raises(SystemExit) as done:
        cli.main(["check", "--json", str(path)])
    r = json.loads(capsys.readouterr().out)
    assert done.value.code == 1 and [c["verdict"] for c in r["citations"]] == ["VERIFIED"] * 2
    assert [q["verdict"] for q in r["quotes"]] == ["ALTERED"]
    from fastapi.testclient import TestClient
    from redline.api import app
    assert TestClient(app).post("/api/record/file", files={"file": ("b.pdf", path.read_bytes())}).status_code == 200


def test_a_scanned_pdf_and_a_pdf_to_mark_up_are_refused_plainly(tmp_path, capsys):
    path = tmp_path / "scan.pdf"
    path.write_bytes(_pdf(" "))
    for command, said in ((["check"], "OCR"), (["markup"], "cannot mark up a PDF")):
        with pytest.raises(SystemExit) as done:
            cli.main([*command, str(path)])
        assert done.value.code == 2 and said in capsys.readouterr().err


def test_a_quotation_that_never_closes_spoils_one_paragraph_of_a_pdf():
    from redline import service
    text = markup.read_brief(_pdf(BRIEF_PDF[0], 'The witness said "nothing of the kind was ever shown to me by anyone at that company, and I would '
                                  "have remembered it.", BRIEF_PDF[1]), "b.pdf")
    assert "ALTERED" in [q["verdict"] for q in service.check_text(text)["quotes"]]


def test_a_footnote_does_not_break_the_sentence_that_runs_over_the_page():
    """"533 U.S." at the foot of one page and "678" on the next, with footnote 1 between them, was read as 533 U.S. 1."""
    from fpdf import FPDF
    from redline import pages, service
    out = FPDF()
    for lines, note in ((['The rule is settled.', 'Cf. Zadvydas v. Davis, 533 U.S.'], ("1", " Defendants rely on another case.")),
                        (['678, 693 (2001). See also', '8 U.S.C. § 1226 and the cases there.'], ("2", " That case is no longer good law."))):
        out.add_page()
        out.set_font("Times", size=12)
        for line in lines:
            out.cell(0, 6, line, new_x="LMARGIN", new_y="NEXT")
        out.set_y(200)
        out.set_font("Times", size=8)
        out.write(6, note[0])
        out.set_font("Times", size=12)
        out.write(6, note[1])
    brief = pages.read(bytes(out.output()), "b.pdf")
    assert "533 U.S.\n678, 693" in brief.text and "8 U.S.C." in brief.text[:brief.notes]
    assert [brief.page_at(brief.text.index(x)) for x in ("Defendants rely", "That case")] == ["1", "2"]
    assert [c["verdict"] for c in service.check_text(brief.text)["citations"]] == ["VERIFIED"]


def test_a_page_number_and_running_footer_is_not_a_footnote():
    from redline import pages
    page = [("Some of the body text of a brief that is long enough.\n", 12.0), ("%d ATTORNEY GENERAL\n", 8.0), ("More body text.", 12.0)]
    drawn = [[(t % n if "%" in t else t, s) for t, s in page] for n in range(1, 6)]
    assert pages._footnote_lines(drawn) == [{}] * 5
