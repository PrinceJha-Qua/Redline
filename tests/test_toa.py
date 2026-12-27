"""The table of authorities: which page each authority is on, what is wrong with a table already in the brief,
and the Word file that comes out."""
import io
import json
import re

import docx
import pytest
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fpdf import FPDF

from redline import service
from redline.cli import main

PAGE_1 = ("INTRODUCTION\nThis Court has jurisdiction under 28 U.S.C. § 1331. A complaint must be plausible. Bell Atlantic Corp. v. Twombly, "
          "550 U.S. 544, 570 (2007). Conclusions are not enough. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). Id. at 679.")
PAGE_2 = ("ARGUMENT\nSummary judgment was proper. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986). The claim is not plausible. "
          "Twombly, 550 U.S. at 556. Rule 12(b)(6) applies. Fed. R. Civ. P. 12(b)(6). It should be dismissed.")
TABLE = """TABLE OF AUTHORITIES
Cases
Ashcroft v. Iqbal, 556 U.S. 662 (2009) .......... 1
Bell Atlantic Corp. v. Twombly, 550 U.S. 544 (2007) .......... 1, 2
Celotex Corp. v. Catrett, 477 U.S. 317 (1986) .......... 2
Statutes
28 U.S.C. § 1331 .......... 1
Rules
Fed. R. Civ. P. 12(b)(6) .......... 2"""


def brief(table=TABLE, *body):
    pages = ([table + "\n\ni"] if table else []) + [f"{p}\n\n{i}" for i, p in enumerate(body or (PAGE_1, PAGE_2), 1)]
    return "\f".join(pages).encode()


def shifted(by):
    """TABLE, with every page number too high by the same amount."""
    return "\n".join(entry + dots + re.sub(r"\d+", lambda n: str(int(n[0]) + by), pages)
                     for entry, dots, pages in (line.partition(" .......... ") for line in TABLE.split("\n")))


def toa(data, name="brief.txt", **more):
    return service.table_of_authorities(data, name, **more)


def rows(result):
    return {a["name"] or a["cite"]: a["pages"] for a in result["authorities"]}


def problems(result, level=None):
    return [(p["kind"], p["entry"]) for p in result["problems"] if level in (None, p["level"])]


def pdf(pages, footer=str):
    out = FPDF()
    out.set_auto_page_break(False)
    out.set_font("Helvetica", size=11)
    for i, text in enumerate(pages, 1):
        out.add_page()
        out.multi_cell(0, 6, text)
        out.set_y(-15)
        out.cell(0, 6, footer(i), align="C")
    return bytes(out.output())


def word(*pages, table=None):
    """A Word brief whose pages are broken where Word last broke them."""
    d = docx.Document()
    for line in (table or "").split("\n") if table else []:
        d.add_paragraph(line)
    for i, page in enumerate(pages):
        for j, line in enumerate(page.split("\n")):
            p = d.add_paragraph(line)
            if j == 0 and (i or table):
                p.runs[0]._r.insert(0, OxmlElement("w:lastRenderedPageBreak"))
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def codes(data):
    body = docx.Document(io.BytesIO(data)).element.body
    return ["".join(t.text or "" for t in p.iter(qn("w:instrText"))) for p in body.iter(qn("w:p"))]


# ---- building ----------------------------------------------------------------------------------------

def test_lists_every_authority_with_its_pages():
    r = toa(brief(None))
    assert rows(r) == {"Ashcroft v. Iqbal": ["1"], "Bell Atlantic Corp. v. Twombly": ["1", "2"], "Celotex Corp. v. Catrett": ["2"],
                       "28 U.S.C. § 1331": ["1"], "Fed. R. Civ. P. 12(b)(6)": ["2"]}
    assert [a["category"] for a in r["authorities"]] == ["Cases"] * 3 + ["Statutes", "Rules"]
    assert r["table"] is None and r["ok"]


def test_a_case_that_does_not_exist_is_named():
    r = toa(brief(None, "It was tolled. Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019)."))
    assert problems(r, "error") == [("fabricated", "Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019)")]
    assert "J.D. v. Azar" in r["problems"][0]["message"]


def test_id_and_supra_count_as_citations():
    r = toa(brief(None, PAGE_1, "Id. at 680. The rule is settled. Twombly, supra, at 555."))
    assert rows(r)["Ashcroft v. Iqbal"] == ["1", "2"]
    assert rows(r)["Bell Atlantic Corp. v. Twombly"] == ["1", "2"]


def test_id_after_a_record_cite_is_not_the_case():
    r = toa(brief(None, "Ashcroft v. Iqbal, 556 U.S. 662 (2009). Smith Decl. ¶ 4.", "Id. ¶ 5."))
    assert rows(r)["Ashcroft v. Iqbal"] == ["1"]


def test_parallel_citations_are_one_authority():
    r = toa(brief(None, "Bell Atl. Corp. v. Twombly, 550 U.S. 544, 127 S. Ct. 1955 (2007)."))
    assert len(r["authorities"]) == 1


def test_an_acronym_after_a_section_is_not_a_subsection():
    assert "15 U.S.C. § 45b" in rows(toa(brief(None, "The Consumer Review Fairness Act, 15 U.S.C. § 45b (CRFA), applies.")))


def test_lists_of_sections_are_separate_authorities():
    assert set(rows(toa(brief(None, "See 28 U.S.C. §§ 1331, 1332(a) and 1367.")))) == {"28 U.S.C. § 1331", "28 U.S.C. § 1332(a)", "28 U.S.C. § 1367"}


def test_a_citation_split_over_a_page_is_on_the_page_where_it_starts():
    r = toa(brief(None, "The rule is settled. See Ashcroft v.", "Iqbal, 556 U.S. 662 (2009)."))
    assert rows(r) == {"Ashcroft v. Iqbal": ["1"]}


def test_a_brief_with_no_pages_gives_no_page_numbers():
    r = toa(PAGE_1.encode())
    assert not r["pages"]["known"] and all(not a["pages"] for a in r["authorities"])


# ---- page numbers ------------------------------------------------------------------------------------

LONG = [PAGE_1, PAGE_2, "More argument follows here.", "It ends."]


@pytest.mark.parametrize("footer", [str, lambda i: f"- {i} -", lambda i: f"-{i}- Case No. 3:21-cv-05685-SI", lambda i: f"Page {i}"])
def test_pdf_pages_are_the_printed_ones(footer):
    front = ["Motion to dismiss. " * 9, "TABLE OF CONTENTS\n" + "Argument .......... 1\n" * 4]
    data = pdf(front + [p.replace("§", "\xa7") for p in LONG], lambda i: ("", "i")[i - 1] if i < 3 else footer(i - 2))
    r = toa(data, "brief.pdf")
    assert r["pages"]["source"] == "printed"
    assert rows(r)["Bell Atlantic Corp. v. Twombly"] == ["1", "2"]


def test_pdf_with_no_printed_numbers_is_counted():
    r = toa(pdf(LONG, lambda i: ""), "brief.pdf")
    assert r["pages"]["source"] == "counted" and rows(r)["Celotex Corp. v. Catrett"] == ["2"]


def test_unprinted_numbers_never_accuse_the_table():
    """A table that disagrees with pages Redline only counted says nothing about the table."""
    table = shifted(10)
    r = toa(pdf([table] + LONG, lambda i: ""), "brief.pdf")
    assert r["table"]["entries"] and problems(r) == [("not_compared", "The whole table")] and r["ok"]


def test_word_pages_come_from_words_own_breaks():
    r = toa(word(PAGE_1, PAGE_2), "brief.docx")
    assert r["pages"]["source"] == "word" and rows(r)["Bell Atlantic Corp. v. Twombly"] == ["1", "2"]


@pytest.mark.parametrize("data, name", [(b"%PDF-1.4 broken", "a.pdf"), (b"not a zip", "a.docx"), (b"text", "a.xlsx"), (pdf([" "]), "scan.pdf")])
def test_unreadable_files_are_refused(data, name):
    with pytest.raises(ValueError):
        toa(data, name)


# ---- checking the table in the brief -----------------------------------------------------------------

def test_a_right_table_has_no_problems():
    r = toa(brief())
    assert r["problems"] == [] and r["ok"]
    assert (r["table"]["count"], r["table"]["matched"], r["table"]["pages_checked"], r["table"]["pages_right"]) == (5, 5, 6, 6)


IQBAL, TWOMBLY, CELOTEX = TABLE.split("\n")[2:5]


@pytest.mark.parametrize("old, new, kind", [
    (IQBAL + "\n", "", "missing"),
    (CELOTEX, CELOTEX + "\nErie R.R. Co. v. Tompkins, 304 U.S. 64 (1938) .......... 2", "never_cited"),
    (". 1, 2", ". 1", "wrong_pages"),
    (". 1, 2", ". 1, 2, 9", "wrong_pages"),
    ("477 U.S. 317", "477 U.S. 371", "cite_differs"),
    ("(1986)", "(1987)", "year_differs"),
    ("Ashcroft v. Iqbal", "Adams v. Stone", "name_differs"),
    (IQBAL, IQBAL + "\n" + IQBAL, "duplicate"),
])
def test_each_mistake_is_found_alone(old, new, kind):
    assert old in TABLE
    r = toa(brief(TABLE.replace(old, new)))
    assert [k for k, _ in problems(r)] == [kind] and not r["ok"]


def test_order_and_passim_are_only_for_a_look():
    r = toa(brief(TABLE.replace(f"{IQBAL}\n{TWOMBLY}", f"{TWOMBLY}\n{IQBAL}")))
    assert [k for k, _ in problems(r)] == ["order"] and r["ok"]
    r = toa(brief(TABLE.replace(". 1, 2", ". passim")))
    assert [k for k, _ in problems(r)] == ["passim"] and r["ok"]


def test_a_table_off_by_one_throughout_is_one_problem():
    table = shifted(1)
    assert problems(toa(brief(table))) == [("shifted", "The whole table")]


def test_a_passage_running_on_may_list_both_pages():
    """Offices that mark the whole passage list the page it ends on as well."""
    body = (PAGE_1, PAGE_2.replace(" It should be dismissed.", "") + " Ashcroft v. Iqbal, 556 U.S. 662 (2009)", "(a complaint must be plausible).")
    assert problems(toa(brief(TABLE.replace(IQBAL, IQBAL + ", 2, 3"), *body))) == []


def test_a_case_cited_only_inside_another_is_only_for_a_look():
    body = (PAGE_1, PAGE_2 + " Johnson v. City of Shelby, 574 U.S. 10 (2014) (quoting Swierkiewicz v. Sorema N. A., 534 U.S. 506 (2002)).")
    r = toa(brief(TABLE.replace("Statutes\n28", "Johnson v. City of Shelby, 574 U.S. 10 (2014) .......... 2\nStatutes\n28"), *body))
    assert [(p["kind"], p["level"]) for p in r["problems"]] == [("missing", "look")]


def test_a_table_whose_pages_came_apart_is_not_accused():
    cases = ["Ashcroft v. Iqbal,\n556 U.S. 662 (2009)", "Bell Atlantic Corp. v. Twombly,\n550 U.S. 544 (2007)", "Celotex Corp. v. Catrett,\n477 U.S. 317 (1986)",
             "Erie R.R. Co. v. Tompkins,\n304 U.S. 64 (1938)", "Marbury v. Madison,\n5 U.S. 137 (1803)", "Brown v. Board of Education,\n347 U.S. 483 (1954)"]
    table = "TABLE OF AUTHORITIES\nCases\nAnderson v. Liberty Lobby, Inc., 477 U.S. 242 (1986) .......... 2\n" + "".join(f"{a}\n{b}\n1, 2\n" for a, b in zip(cases[::2], cases[1::2])) + "28 U.S.C. § 1331 .......... 1\nFed. R. Civ. P. 12(b)(6) 2"
    r = toa(pdf([table.replace("§", "\xa7")] + LONG, lambda i: "i" if i == 1 else str(i - 1)), "brief.pdf")
    assert problems(r) == [("not_compared", "The whole table")]


# ---- the Word file -----------------------------------------------------------------------------------

def test_a_word_brief_comes_back_marked_with_its_table():
    out, _, done = service.table_of_authorities_file(word(PAGE_1, PAGE_2), "brief.docx")
    text = "\n".join(codes(out))
    assert done == "added"
    assert text.count("TA \\") >= 6  # five authorities, and the second Twombly
    assert [n for n in ("1", "2", "4") if f'TOA \\h \\c "{n}"' in text] == ["1", "2", "4"]
    before, after = (" ".join(p.text for p in docx.Document(io.BytesIO(d)).paragraphs) for d in (word(PAGE_1, PAGE_2), out))
    for line in (PAGE_1 + "\n" + PAGE_2).split("\n"):
        assert line in before and line in after  # not a word of the brief changed


def test_running_it_twice_leaves_one_table():
    once, _, _ = service.table_of_authorities_file(word(PAGE_1, PAGE_2), "brief.docx")
    twice, _, done = service.table_of_authorities_file(once, "brief.docx")
    assert done == "replaced"
    assert sorted(filter(None, codes(once))) == sorted(filter(None, codes(twice)))


def test_a_table_never_filled_in_is_reported():
    out, _, _ = service.table_of_authorities_file(word(PAGE_1, PAGE_2), "brief.docx")
    assert problems(toa(out, "brief.docx"), "error") == [("not_updated", "The whole table")]


def test_other_files_give_a_new_word_table():
    out, _, done = service.table_of_authorities_file(brief(), "brief.txt")
    text = [p.text for p in docx.Document(io.BytesIO(out)).paragraphs]
    assert done == "new" and "Bell Atlantic Corp. v. Twombly, 550 U.S. 544 (2007)\t1, 2" in text


def test_nothing_to_list_is_refused():
    with pytest.raises(ValueError, match="No authorities"):
        service.table_of_authorities_file(b"Nothing is cited here.", "a.txt")


# ---- the surfaces ------------------------------------------------------------------------------------

def test_api(client):
    r = client.post("/api/toa", files={"file": ("brief.txt", brief())})
    assert r.status_code == 200 and r.json()["ok"] and r.json()["document"] == "brief.txt"
    r = client.post("/api/toa/file", files={"file": ("brief.docx", word(PAGE_1, PAGE_2))}, data={"passim": "true"})
    assert r.status_code == 200 and json.loads(r.headers["X-Redline-Summary"])["done"] == "added"
    assert 'filename="brief.toa.docx"' in r.headers["Content-Disposition"]
    assert client.post("/api/toa", files={"file": ("a.pdf", b"nope")}).status_code in (400, 422)
    assert client.post("/api/toa", files={"file": ("a.txt", b"\xff\xfe\xfa")}).status_code == 422


def test_command_line(tmp_path, capsys, monkeypatch):
    def run(*args):
        monkeypatch.setattr("sys.argv", ["redline", "toa", *map(str, args)])
        try:
            return main() or 0
        except SystemExit as e:
            return e.code or 0
    good, bad, out = tmp_path / "good.txt", tmp_path / "bad.txt", tmp_path / "out.docx"
    good.write_bytes(brief())
    bad.write_bytes(brief(TABLE.replace(IQBAL + "\n", "")))
    assert run(good, "-o", out) == 0 and out.exists()
    assert run(bad) == 1
    assert "the table does not list it" in capsys.readouterr().out
