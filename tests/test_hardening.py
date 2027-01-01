"""Input as people really send it. Each case here once made Redline skip a citation without a word, crash, or call a
real case fabricated."""
import time
import io
import zipfile
from pathlib import Path

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls, qn

from redline import cli, markup, pages, service
from redline.citations import both_parties, extract, name_tokens, names_agree, party_missing
from redline.quotes import pattern
from redline.verify import companions

FAKE = "Varghese v. China S. Airlines Co., 925 F.3d 1339 (11th Cir. 2019)"
REAL = "J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019)"


def checked(text):
    return [(c["text"], c["verdict"]) for c in service.check_text(text, suggest=False)["citations"]]


# ---- typed and pasted text ----------------------------------------------------------------------------

TYPED = {
    "two spaces": lambda s: s.replace(" ", "  "),
    "Windows line end": lambda s: s.replace(" F.3d", "\r\nF.3d"),
    "indented wrap": lambda s: s.replace(" F.3d", "\n      F.3d"),
    "page break": lambda s: s.replace("F.3d ", "F.3d\n\n"),
    "zero-width space": lambda s: s.replace(" F.3d", "\u200b F.3d"),
    "soft hyphen": lambda s: s.replace("F.3d", "F.\u00ad3d"),
    "direction mark": lambda s: s.replace("925", "\u200e925"),
    "non-breaking spaces": lambda s: s.replace(" ", "\u00a0"),
    "HTML italics": lambda s: "<em>" + s.replace(", 925", "</em>, 925"),
    "full-width digits": lambda s: s.replace("925", "９２５"),
    "lower case": lambda s: s.replace("F.3d", "f.3d"),
    "3rd": lambda s: s.replace("F.3d", "F.3rd"),
    "Fed. 3d": lambda s: s.replace("F.3d", "Fed. 3d"),
    "no space before the page": lambda s: s.replace("F.3d ", "F.3d"),
    "capitals": lambda s: s.split(",")[0].upper() + s[len(s.split(",")[0]):],
    "vs.": lambda s: s.replace(" v. ", " vs. "),
}


@pytest.mark.parametrize("how", TYPED)
def test_a_citation_is_read_however_it_was_typed(how):
    for cite, verdict in ((REAL, "VERIFIED"), (FAKE, "FABRICATED")):
        text = f"The court agreed. See {TYPED[how](cite)}. That is settled."
        found = extract(text)
        assert [(c["volume"], c["reporter"], c["page"]) for c in found] == [(925, "F.3d", int(cite.split("F.3d ")[1][:4]))]
        a, b = found[0]["span"]
        assert text[a:b].strip()[0] in "9９" and text[a:b].rstrip()[-1] in "0123456789"
        assert checked(text)[0][1] == verdict


def test_a_citation_reads_the_same_when_read_again():
    """A proof record holds the citation's text and reads it again on a rerun."""
    for how in TYPED.values():
        for c in extract(how(FAKE)):
            (again,) = extract(c["text"])
            assert [again[k] for k in ("text", "volume", "reporter", "page")] == [c[k] for k in ("text", "volume", "reporter", "page")]


def test_a_statute_is_not_read_as_a_case():
    assert extract("Under 28 U.S.C. 1331 and 18 U.S.C. § 3, the 410 us 113 of them agreed.") == []


def test_a_page_break_after_at_does_not_lend_the_next_line_s_number():
    assert extract("protected from recurrence. 745 F.3d at\n\n\n7 In the immigration context") == []


def test_names_in_a_table_of_authorities_leave_out_the_page_numbers_above_them():
    text = "Cases\n\nBauer v. Becerra,\n858 F.3d 1216 (9th Cir. 2017) ......... 5, 6\nFyock v. Sunnyvale,\n779 F.3d 991 (9th Cir. 2015) ..... 7"
    assert [c["name"] for c in extract(text)] == ["Bauer v. Becerra", "Fyock v. Sunnyvale"]


def test_a_citation_that_runs_into_the_next_name():
    text = "J.D. v. Azar, 925 F.3d 1291 Ashcroft v. Iqbal, 556 U.S. 662 (2009)."
    assert [c["name"] for c in extract(text)] == ["J.D. v. Azar", "Ashcroft v. Iqbal"]


def test_invisible_characters_do_not_split_the_words_of_a_quotation():
    assert pattern("con\u00adtract\u200b law") == pattern("contract law")


# ---- names --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("cite", [
    "United States v. Lee, No. 13-1976, 760 F.3d 692 (7th Cir. 2014)",
    "United States v. Johnson, 7 Cir., 1941, 123 F.2d 111, 119, rev'd on other grounds, 319 U.S. 503 (1943)",
    "the evidence was sufficient under FACE, United States v. Wilson, 73 F.3d 675 (7th Cir. 1995)",
    "United States v. DiRe, 332 U.S. 581 (1948)",
    "Jones v. SEPTA, 796 F.3d 323 (3d Cir. 2015)",
    "United States v. Al–Moayad, 545 F.3d 139 (2d Cir. 2008)",
    "Amtrak v. Morgan, 536 U.S. 101 (2002)",
    "State of N.Y. v. United States, 505 U.S. 144 (1992)",
    "L.A. v. Lyons, 461 U.S. 95 (1983)",
    "Alberts v. California, 354 U.S. 476 (1957)",
])
def test_a_real_case_named_another_way_is_verified(cite):
    last = service.check_text(f"It was shown. See {cite}.", suggest=False)["citations"][-1]
    assert (last["verdict"], last["warnings"]) == ("VERIFIED", []), last["reason"]


def test_initials_and_states():
    assert names_agree("K. E. S. v. State of Ga", "K. E. S. v. State", frozenset({"state"}))
    assert not names_agree("R. T. L. v. State of Ga", "K. E. S. v. State", frozenset({"state"}))
    assert name_tokens("S.E.C. v. Murphy") == name_tokens("S. E. C. v. Murphy") == ("sec", "murphy")


def test_one_party_right_is_a_question_and_no_party_right_is_an_accusation():
    one, none = service.check_text("See Michaels v. Allen, 344 U.S. 443 (1953). See United States v. Garrett, 760 F.3d 692 (7th Cir. 2014).",
                                   suggest=False)["citations"]
    assert (one["verdict"], one["reason_code"]) == ("UNVERIFIABLE", "name_differs") and "Brown v. Allen" in one["reason"]
    assert (none["verdict"], none["problem"]) == ("FABRICATED", "wrong_name")


def test_a_verified_case_with_another_party_carries_a_warning():
    assert party_missing("Page v. State", "Andrews v. State") == "Page"
    assert party_missing("Roe v. Wade", "Roe v. Wade") is None
    assert party_missing("I.C. v. StockX, LLC", "I. C. v. StockX, LLC") is None


def test_the_list_of_companion_cases():
    listed = companions()
    assert listed["US:384:436"] == ["Vignera v. New York", "Westover v. United States", "California v. Stewart"]
    assert all(" v. " in n and not n.startswith("No.") for names in listed.values() for n in names)
    assert listed["US:270:568"] == []  # Nos. 762 and 763: the name of the second is not in the text


# ---- Word files ---------------------------------------------------------------------------------------

def run(text):
    return f'<w:r><w:t xml:space="preserve">{text}</w:t></w:r>'


HALF = FAKE.split("F.3d")
WORD = {
    "tracked insertion": f'<w:ins w:id="5" w:author="A">{run(FAKE)}</w:ins>',
    "half inserted": run(HALF[0]) + f'<w:ins w:id="5" w:author="A">{run("F.3d 1339")}</w:ins>' + run(HALF[1][5:]),
    "moved here": f'<w:moveTo w:id="5" w:author="A">{run(FAKE)}</w:moveTo>',
    "content control": f"<w:sdt><w:sdtContent>{run(FAKE)}</w:sdtContent></w:sdt>",
    "smart tag": f'<w:smartTag w:element="x">{run(FAKE)}</w:smartTag>',
    "field": f'<w:fldSimple w:instr="REF x">{run(FAKE)}</w:fldSimple>',
    "linked citation": run("Varghese v. China S. Airlines Co., ") + f'<w:hyperlink w:anchor="x">{run("925 F.3d 1339")}</w:hyperlink>',
}


def word_file(inner):
    d = docx.Document()
    d.element.body.insert(0, parse_xml(f"<w:p {nsdecls('w')}>{run('See ')}{inner}{run(' End.')}</w:p>"))
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def words(data, take):
    """The text once Redline's own changes are all accepted, or all rejected."""
    out = ""
    for e in docx.Document(io.BytesIO(data)).element.body.iter(qn("w:t"), qn("w:delText")):
        ours = next((a.tag for a in e.iterancestors(qn("w:ins"), qn("w:del")) if a.get(qn("w:author")) == "Redline"), None)
        if ours != qn("w:del" if take == "accepted" else "w:ins"):
            out += e.text
    return out


@pytest.mark.parametrize("where", WORD)
def test_a_citation_is_found_and_marked_wherever_word_keeps_it(where):
    data = word_file(WORD[where])
    assert "925 F.3d 1339" in markup.read_brief(data, "a.docx") and "925 F.3d 1339" in pages.read(data, "a.docx").text
    marked, summary = markup.markup_docx(data)
    assert (summary["fabricated"], summary["comments"], summary["deletions"]) == (1, 1, 1)
    assert words(marked, "rejected") == words(data, "rejected") and "1339" not in words(marked, "accepted")


def test_deleted_text_is_not_checked():
    data = word_file(f'<w:del w:id="5" w:author="A"><w:r><w:delText>{FAKE}</w:delText></w:r></w:del>')
    assert markup.markup_docx(data)[1]["citations"] == 0


def test_a_text_box_is_checked_once():
    box = f"<w:txbxContent><w:p>{run(FAKE)}</w:p></w:txbxContent>"
    data = word_file('<w:r><mc:AlternateContent xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006">'
                     f'<mc:Choice Requires="wps">{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback></mc:AlternateContent></w:r>')
    assert markup.markup_docx(data)[1]["citations"] == 1


# ---- files --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("encoding", ["utf-8-sig", "utf-16", "cp1252"])
def test_text_files_from_windows_programs(encoding, client, tmp_path, capsys):
    data = f"“Quoted” § 5. {FAKE}.\r\n".encode(encoding)
    assert markup.read_brief(data, "a.txt").startswith("“Quoted” § 5.")
    for url in ("/api/markup", "/api/record/file", "/api/toa"):
        assert client.post(url, files={"file": ("a.txt", data)}).status_code == 200, url
    (tmp_path / "a.txt").write_bytes(data)
    with pytest.raises(SystemExit) as stop:
        cli.main(["check", str(tmp_path / "a.txt")])
    assert stop.value.code == 1 and "FABRICATED" in capsys.readouterr().out


@pytest.mark.parametrize("name,data", [("a.docx", b""), ("a.docx", b"PK\x03\x04 cut short"), ("a.docx", b"%PDF-1.4"), ("a.pdf", b"PK"),
                                       ("a.txt", b"\0" * 50), ("a.doc", b"\xd0\xcf\x11\xe0")])
def test_a_damaged_file_is_refused_not_a_crash(name, data, client):
    for url in ("/api/markup", "/api/record/file", "/api/certificate/preview", "/api/toa", "/api/toa/file"):
        assert client.post(url, files={"file": (name, data)}).status_code == 422, url


def test_numbers_too_large_for_the_store_are_refused(client):
    assert client.get("/api/page", params={"volume": "US:410", "page": 10**20}).status_code == 422
    assert client.get("/api/page", params={"volume": "US:410", "page": -1}).status_code == 422


@pytest.mark.parametrize("args", [["query", "NOT SQL"], ["query", "DELETE FROM printed"], ["authority", "notice", "--as-of", "soon"],
                                  ["what-if", "US:410:113", "--brief", "missing.txt"], ["markup", "bad.docx"], ["toa", "empty.txt"]])
def test_the_command_line_explains_a_mistake_in_one_line(args, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "bad.docx").write_bytes(b"PK")
    (tmp_path / "empty.txt").write_text("")
    with pytest.raises(SystemExit) as stop:
        cli.main(args)
    assert stop.value.code == 2 and capsys.readouterr().err.startswith("redline: ")


def test_what_if_reads_a_word_brief(tmp_path, capsys):
    (tmp_path / "b.docx").write_bytes(word_file(run("Roe v. Wade, 410 U.S. 113 (1973).")))
    with pytest.raises(SystemExit) as stop:
        cli.main(["what-if", "US:467:837", "--brief", str(tmp_path / "b.docx")])
    assert stop.value.code == 0 and "brief:" in capsys.readouterr().out


# ---- what the pages say -------------------------------------------------------------------------------

def test_no_page_promises_that_a_case_is_good_law():
    """The data knows expressly overruled Supreme Court decisions, not every reversal: "good law" would say too much."""
    root = Path(__file__).parents[1]
    for page in ("web/app.html", "web/extension.html", "extension/README.md"):
        assert "good law" not in (root / page).read_text(encoding="utf-8").lower(), page


def test_the_command_line_says_no_overruling_found(tmp_path, capsys):
    (tmp_path / "a.txt").write_text(REAL.replace("1291 (D.C. Cir. 2019)", "1291") + " Ashcroft v. Iqbal, 556 U.S. 662 (2009).")
    with pytest.raises(SystemExit):
        cli.main(["check", str(tmp_path / "a.txt")])
    assert "no overruling found" in capsys.readouterr().out


def test_the_extension_to_download_is_the_one_in_the_repository():
    root = Path(__file__).parents[1]
    with zipfile.ZipFile(root / "web/redline-lens.zip") as z:
        for name in z.namelist():
            assert z.read(name) == (root / "extension" / name).read_bytes(), f"{name}: run scripts/pack_extension.sh and copy the zip to web/"


# ---- both parties of a name ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,cite", [
    ("W. Virginia v. Env’t Prot. Agency", "597 U.S. 697 (2022)"), ("Garland v. Aleman Gonzalez", "596 U.S. 543 (2022)"),
    ("United States v. State of La.", "339 U.S. 699 (1950)"), ("Southern Railroad Co. v. United States", "222 U.S. 20 (1911)"),
    ("Texas v. Mitchell", "400 U.S. 112 (1970)"), ("Miranda v. Arizone", "384 U.S. 436 (1966)"),
    ("Blanchette v. Connecticut General Insurance Corps.", "419 U.S. 102 (1974)")])
def test_a_real_name_written_another_way_is_verified(name, cite):
    assert [v for _, v in checked(f"See {name}, {cite}.")] == ["VERIFIED"]


@pytest.mark.parametrize("name,cite", [("Fabricated v. Wade", "410 U.S. 113 (1973)"), ("Perfect 10, Inc. v. Google", "508 F.3d 1146 (9th Cir. 2007)")])
def test_one_party_of_two_is_not_a_verified_name(name, cite):
    found = service.check_text(f"See {name}, {cite}.", suggest=False)["citations"][0]
    assert (found["verdict"], found["reason_code"]) == ("UNVERIFIABLE", "name_differs")


def test_a_wrong_name_is_still_called_fabricated():
    assert checked("See Bell v. City of Milwaukee, 384 U.S. 436 (1966).") == [("384 U.S. 436", "FABRICATED")]


def test_a_decision_the_brief_calls_unpublished_is_not_called_fabricated():
    found = service.check_text("Smith v. Jones, 410 U.S. 113 (table) (1973).", suggest=False)["citations"][0]
    assert (found["verdict"], found["reason_code"]) == ("UNVERIFIABLE", "unpublished")


@pytest.mark.parametrize("cited,names,fits", [
    ("Bell v. City of Milwaukee", ("Smith v. City of Chicago",), False), ("Smith v. EPA", ("Ohio v. EPA",), False),
    ("Jones v. Smith", ("Smith v. Jones",), True), ("In re Bell", ("Smith v. Jones",), True),
    ("United States v. $125,938.62", ("United States v. $12,126.00",), False),
    ("Kwikset Corp. v. Superior Ct.", ("Kwikset Corp. v. Superior Court",), True)])
def test_each_party_must_fit_a_party_of_its_own(cited, names, fits):
    assert both_parties(cited, names, frozenset({"smith", "city"})) is fits


def test_a_short_name_may_hold_a_number_and_a_quotation_ends_the_sentence():
    assert checked("Perfect 10, 508 F.3d at 1175.")[0][1] == "VERIFIED"
    assert extract("It is “barred by [Egan].” Palmieri v. United States, 896 F.3d 579 (D.C. Cir. 2018).")[0]["name"] == "Palmieri v. United States"


# ---- errors left in the benchmark's second run --------------------------------------------------------

def test_an_earlier_citation_is_no_part_of_the_name():
    text = "(Griffin v. Illinois, 351 U. S. 12, Edwards v. California, 314 U. S. 160; Shapiro v. Thompson, 394 U. S. 618)"
    assert [c["name"] for c in extract(text)] == ["Griffin v. Illinois", "Edwards v. California", "Shapiro v. Thompson"]
    text = "United States v. Shipp, 203 U. S., 563, United States v. United Mine Workers of America, 330 U. S., 258"
    assert [c["name"] for c in extract(text)][1] == "United States v. United Mine Workers of America"


def test_an_old_reporter_after_the_new_one_is_not_the_page():
    assert [(c["volume"], c["page"]) for c in extract("Thompson v. Whitman, 85 U. S. 18 Wall. 457")] == [(85, 457)]


@pytest.mark.parametrize("text", ["Presiding Justice Foster, then an Associate Justice, 272 App. Div. 210.",
                                  "Citizens for Better Forest ry v. U.S. Dep’t of Ag., 341 F.3d 961 (9th Cir. 2003).",
                                  "He quotes Indus. Chems., 315 U.S. 373, 375-76.", "United States v. I. C. C., 337 U.S. 426 (1949)."])
def test_nothing_is_called_fabricated_on_half_a_name(text):
    assert "FABRICATED" not in [v for _, v in checked(text)]


# ---- the page the text was copied from ----------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Green v. Throckmorton, -4- Case No. 23-3620, Marriott v. Persing 681 F.3d 853, 859 (6th Cir. 2012)",
    "THE OHIO HOUSE, LLC V. CITY OF COSTA MESA 27 F.3d 1125, 1137 (9th Cir. 2015)",
    "Reed v. Muskogee, 119 F.3d 98 Nos. 18-1498, et al. 837 (10th Cir. 1997)",
    "Evitt v. Durland, 243 F.3d 388 *2 (10th Cir. 2000)", "Hope v. Pelzer, 536 U.S.     40 No. 24-2104 730, 741 (2002)"])
def test_a_page_header_or_page_number_is_no_proof_of_a_fake(text):
    assert "FABRICATED" not in [v for _, v in checked(text)]


def test_the_page_after_a_page_number_is_the_one_cited():
    found = extract("ACLU v. Mukasey, 534 F.3d 39 181, 197 (3d Cir. 2008)")[0]
    assert (found["page"], found["pin"]) == (181, 197)


def test_initials_with_an_ampersand():
    assert names_agree("United States v. PG&E", "United States v. Pacific Gas & Electric", frozenset({"electric", "gas"}))


def test_a_long_word_in_capitals_does_not_hang_the_check():
    began = time.monotonic()
    service.check_text("In re INTERNATIONALBUSINESSMACHINESCORPORATION HOLDING, 123 P.2d 456 (Cal. 1942).")
    assert time.monotonic() - began < 5  # it took hours: each letter doubled the time
