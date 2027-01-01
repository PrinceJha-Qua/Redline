"""Quote checking: which case a quotation belongs to, and whether its words are in the opinion."""
import io
import json

import docx
import pytest

from ingest import court_quotes
from ingest import opinions as ingest_opinions
from redline import cli, markup, quotes, service
from redline.opinions import Shelf

TWOMBLY = "Bell Atlantic Corp. v. Twombly, 550 U.S. 544"
IQBAL = "Ashcroft v. Iqbal, 556 U.S. 662"
THREADBARE = "Threadbare recitals of the elements of a cause of action, supported by mere conclusory statements, do not suffice."


def check(text):
    return service.check_text(text, suggest=False)["quotes"]


def one(text):
    found = check(text)
    assert len(found) == 1, found
    return found[0]


@pytest.mark.parametrize("quote", [
    THREADBARE,
    "[t]hreadbare recitals of the elements of a cause of action . . . do not suffice",
    "Threadbare recitals of [each element], supported by mere conclusory statements, do not suffice",
    "threadbare recital[s] of the elements of a cause of action, supported by mere conclusory\nstatements, do not suffice",
    "\u0e60readbare recitals of the elements of a cause of action, supported by mere conclusory statements, do not suffice",  # a PDF that lost its joined "Th"
    "Threadbare recital[ ] elements of a cause of action, supported by mere conclusory statements, do not suffice",
])
def test_words_in_the_opinion_match(quote):
    q = one(f"The rule is settled. “{quote}” {IQBAL}, 678 (2009).")
    assert (q["verdict"], q["page"], q["case"]["id"]) == ("MATCHES", 678, "US:556:662")
    assert q["differences"] == [] and q["notes"] == [] and len(q["source"]["sha256"]) == 64


@pytest.mark.parametrize("quote, brief, opinion", [
    (THREADBARE.replace("do not", "do"), "", "not"),
    (THREADBARE.replace("mere", "merely"), "merely", "mere"),
    (THREADBARE.replace("conclusory statements", "conclusory legal statements"), "legal", ""),
])
def test_an_unmarked_change_is_altered(quote, brief, opinion):
    q = one(f"“{quote}” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "ALTERED"
    assert [(d["brief"], d["opinion"]) for d in q["differences"]] == [(brief, opinion)]
    assert "do not suffice" in q["passage"]


def test_a_short_phrase_after_a_citation_is_not_called_altered():
    q = one(f"See {IQBAL}, 678 (2009). But here the filing differs from \u201cclaims of a cause of action.\u201d")
    assert q["verdict"] == "NOT_CHECKED"


def test_words_from_another_cited_case():
    text = ("“against a party who fails to make a showing sufficient to establish the existence of an element essential to that "
            "party's case.” Anderson v. Liberty Lobby, Inc., 477 U.S. 242, 248 (1986). See Celotex Corp. v. Catrett, 477 U.S. 317 (1986).")
    q = one(text)
    assert q["verdict"] == "WRONG_CASE" and q["case"]["id"] == "US:477:317" and q["page"] == 322


def test_invented_words_are_not_found():
    q = one(f"“A plaintiff need only allege sympathy to survive a motion to dismiss.” {TWOMBLY}, 570 (2007).")
    assert q["verdict"] == "NOT_FOUND" and q["page"] is None and q["differences"] == []


@pytest.mark.parametrize("text, code", [
    ("“Tolling follows the flag of the carrier.” Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019).", "fabricated_citation"),
    ("“Care may not be denied to any minor in custody.” J.D. v. Azar, 925 F.3d 1291, 1300 (D.C. Cir. 2019).", "no_text"),
    (f"“wholly fanciful pleading” {TWOMBLY}, 570 (2007).", "too_short"),
    # the witness's words, and the case only supports the point
    (f"The expert acknowledged that “nobody had read the complaint before it was filed.” See {TWOMBLY}, 570 (2007).", "unclear_source"),
])
def test_no_accusation_without_certainty(text, code):
    q = one(text)
    assert (q["verdict"], q["reason_code"]) == ("NOT_CHECKED", code)


@pytest.mark.parametrize("text", [
    "The Act reaches “any person who willfully takes a protected species at sea.” 16 U.S.C. § 1372. " + TWOMBLY + " (2007) is not to the contrary.",
    "The so-called “plausibility” standard is familiar.",
    "He said “I never read any of the pleadings in this case.” (Compl. ¶ 4.)",
])
def test_quotations_of_other_things_are_left_alone(text):
    assert check(text) == []


def test_id_means_the_citing_case_not_the_quoted_one():
    """After "Iqbal (quoting Twombly)", "Id." is Iqbal."""
    text = f"A claim must be plausible. {IQBAL}, 678 (2009) (quoting {TWOMBLY}, 570 (2007)). “{THREADBARE}” Id."
    assert one(text)["case"]["id"] == "US:556:662"
    text = f"See {TWOMBLY}, 555 (2007). “Our cases have never said anything of the kind before today.” Id. at 912."
    assert check(text) == []  # Twombly ends on page 597


def test_a_parenthetical_quotes_the_case_before_it():
    text = f"See {IQBAL}, 678 (2009) (“{THREADBARE}”); {TWOMBLY}, 555 (2007)."
    assert (one(text)["verdict"], one(text)["case"]["id"]) == ("MATCHES", "US:556:662")


def test_history_and_string_cites_are_not_accused():
    history = f"Doe v. Roe, 12 F. Supp. 9999 (1930), overruled by {TWOMBLY} (2007) (“the moon is made entirely of green cheese”)."
    assert all(q["verdict"] == "NOT_CHECKED" for q in check(history))
    either = f"“{THREADBARE}” {TWOMBLY}, 555 (2007); {IQBAL}, 678 (2009)."
    assert (one(either)["verdict"], one(either)["case"]["id"]) == ("MATCHES", "US:556:662")


def test_a_wrong_page_is_named_with_the_right_one():
    q = one(f"“{THREADBARE}” {IQBAL}, 670 (2009).")
    assert q["verdict"] == "MATCHES" and q["notes"] == []
    assert q["pin"] == {"verdict": "WRONG_PAGE", "reason": "The brief cites page 670. The words are on page 678.",
                        "cited": [[670, 670]], "found": [678, 678]}
    assert q["reason"].endswith("on page 678, not page 670 as the brief says.")


def test_a_wrong_page_and_a_dropped_word_in_one_sentence():
    text = f"“{THREADBARE.replace('do not', 'do')}” {IQBAL}, 670 (2009)."
    q = one(text)
    assert (q["verdict"], q["pin"]["verdict"]) == ("ALTERED", "WRONG_PAGE")
    assert q["reason"].count("on page 678, not page 670 as the brief says, and the words differ: the word “not” was dropped.") == 1
    assert quotes.comment(q).startswith("Redline: QUOTATION ALTERED, WRONG PAGE.")
    assert service.check_text(text)["quote_summary"]["wrong_page"] == 1


@pytest.mark.parametrize("cite, verdict", [
    (f"{IQBAL}, 678 (2009)", "ON_PAGE"),
    (f"{IQBAL}, 677-79 (2009)", "ON_PAGE"),
    (f"{IQBAL}, 670, 678 (2009)", "ON_PAGE"),
    (f"{IQBAL}, 678, 129 S. Ct. 1937, 1949 (2009)", "ON_PAGE"),
    (f"{IQBAL}, 670, 678 S. Ct. 1937 (2009)", "WRONG_PAGE"),  # 678 is a volume here
    ("Iqbal, 556 U.S. at 679", "WRONG_PAGE"),  # one page off is off
    (f"{IQBAL} (2009)", "NO_PAGE"),
])
def test_which_pages_the_brief_names(cite, verdict):
    q = one(f"“{THREADBARE}” {cite}.")
    assert (q["verdict"], q["pin"]["verdict"]) == ("MATCHES", verdict)


def test_no_page_is_called_wrong_without_certainty():
    unclear = one(f"The panel noted “{THREADBARE}” and went on to cite more cases of that kind, {IQBAL}, 670 (2009).")
    assert unclear["pin"]["verdict"] == "NOT_CHECKED"
    assert one(f"“plausible on its face” {TWOMBLY}, 560 (2007).")["pin"]["verdict"] == "NOT_CHECKED"  # four words


def test_a_footnote_is_cited_by_its_number():
    """Hochfelder's note 12 starts on page 193, and the words are on 194."""
    said = "“a mental state embracing intent to deceive, manipulate, or defraud.” Ernst & Ernst v. Hochfelder, 425 U.S. 185, "
    assert one(said + "193 n.12 (1976).")["pin"]["verdict"] == "ON_PAGE"


def test_a_page_number_the_source_skips_is_not_held_against_the_brief():
    part = {"type": "majority", "author": "", "first_page": 5, "text": "The rule is plain. \x018\x02It holds.", "notes": []}
    found = quotes.locate("The rule is plain", quotes.texts({"parts": [part]}), Shelf())
    assert found["span"] == (5, 7) and quotes._on([(6, 6)], found) and not quotes._on([(8, 8)], found)


def test_words_a_scan_broke_in_two_are_found_on_the_cited_page():
    """Turner states its test on page 89 ("peno-logical" in the scan); the dissent repeats it on page 100."""
    q = one("“reasonably related to legitimate penological interests” Turner v. Safley, 482 U.S. 78, 89 (1987).")
    assert (q["page"], q["pin"]["verdict"], q["notes"]) == (89, "ON_PAGE", [])


def test_line_numbers_of_pleading_paper_are_not_words_of_the_quotation():
    margin = " ".join(f"{w} {i // 3 + 11} ||" if i % 3 == 2 else w for i, w in enumerate(THREADBARE.split()))
    text = f"“{margin}” {IQBAL}, 678 (2009)."
    q = one(text)
    assert q["verdict"] == "MATCHES" and q["text"] == margin and text[slice(*q["span"])] == margin


def test_a_note_on_a_dissent():
    dissent = next(p for p in Shelf().get("US:550:544")["parts"] if p["type"] == "dissent")
    words = next(s for s in dissent["text"].split(". ") if 12 < len(s.split()) < 30 and s.isascii() and '"' not in s and not any(c < " " for c in s))
    said = f"“{words}.” {TWOMBLY}, 575 (2007)"
    assert any("dissent" in n for n in one(said + ".")["notes"])
    assert not any("dissent" in n for n in one(said + " (Stevens, J., dissenting).")["notes"])


def test_a_stray_quotation_mark_does_not_turn_the_brief_inside_out():
    text = f'The 6" pipe burst.\n\n"{THREADBARE}" {IQBAL}, 678 (2009).'
    assert one(text)["verdict"] == "MATCHES"


def test_an_ordinary_word_is_never_excused_as_a_scanning_error():
    shelf = Shelf()
    assert quotes._misread("the", "tbe", shelf)
    for a, b in (("now", "not"), ("applicable", "inapplicable"), ("moral", "amoral"), ("may", "must")):
        assert not quotes._misread(a, b, shelf), (a, b)


def test_word_markup_comments_on_the_quotation():
    d = docx.Document()
    d.add_paragraph(f"“{THREADBARE.replace('do not', 'do')}” {IQBAL}, 678 (2009).")
    buf = io.BytesIO()
    d.save(buf)
    out, summary = markup.markup_docx(buf.getvalue())
    assert (summary["quotes"], summary["quotes_flagged"], summary["comments"], summary["tracked_changes"]) == (1, 1, 1, 0)
    marked = docx.Document(io.BytesIO(out))
    assert "QUOTATION ALTERED" in next(iter(marked.comments)).text
    assert marked.paragraphs[0].text == d.paragraphs[0].text  # commented, never rewritten


def test_word_markup_comments_on_a_wrong_page():
    text = f"“{THREADBARE}” {IQBAL}, 670 (2009)."
    out, summary = markup.markup_md(text)
    assert (summary["quotes_flagged"], summary["wrong_pages"], summary["comments"]) == (0, 1, 1)
    assert "QUOTATION MATCHES, WRONG PAGE" in out and "on page 678, not page 670" in out


def test_command_line_exit_code_and_missing_text(tmp_path, capsys):
    brief = tmp_path / "b.txt"
    brief.write_text(f"“{THREADBARE.replace('do not', 'do')}” {IQBAL}, 678 (2009).\n\n“Care may not be denied to any minor.” J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019).")
    with pytest.raises(SystemExit) as e:
        cli.main(["check", str(brief)])
    out = capsys.readouterr().out
    assert e.value.code == 1 and "ALTERED" in out and "redline opinions add F3d:925" in out


def test_api_returns_quotes(client):
    r = client.post("/api/check", json={"text": f"“{THREADBARE}” {IQBAL}, 678 (2009)."}).json()
    assert r["quote_summary"]["matches"] == 1 and r["quotes"][0]["citation"] == 0


# ---- the shelf ---------------------------------------------------------------------------------------------------

HTML = """<section class="casebody" data-firstpage="10" data-lastpage="12"><section class="head-matter"><p class="parties">A v. B</p></section>
<article class="opinion" data-type="majority"><p class="author">Justice Roe</p><p>The rule<a class="footnotemark" href="#footnote_1_1">1</a> is
<a class="page-label" data-label="11" data-citation-index="1">*11</a>plain, see <a class="citation" href="/us/1/0001-01">1 U.S. 1</a>, and it holds.</p>
<aside class="footnote" data-label="1" id="footnote_1_1"><a href="#ref_footnote_1_1">1</a><p>A note.</p></aside></article>
<article class="opinion" data-type="dissent"><p>I <a class="page-label" data-label="12" data-citation-index="1">*12</a>dissent.</p></article></section>"""


def test_parsing_keeps_pages_notes_and_who_wrote_what():
    head, majority, dissent = ingest_opinions.parse(HTML)
    assert (head["type"], majority["type"], dissent["type"]) == ("head", "majority", "dissent")
    assert "The rule is" in " ".join(majority["text"].split()) and "\x0111\x02plain" in majority["text"]
    assert majority["notes"] == [{"label": "1", "page": 10, "text": "A note."}]
    assert majority["author"] == "Justice Roe" and dissent["first_page"] == 11


def test_a_volume_is_added_once_and_used_at_once(tmp_path, monkeypatch):
    monkeypatch.setenv("REDLINE_OPINIONS", str(tmp_path))
    text = "“Care may not be denied to any minor.” J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019)."
    assert one(text)["volume"] == "F3d:925"
    part = {"type": "majority", "author": "", "first_page": 1291, "text": "Care may not be denied to any minor.", "notes": []}
    asked = []
    monkeypatch.setattr(ingest_opinions, "volume", lambda key: asked.append(key) or [("F3d:925:1291", "https://static.case.law/x", [part])])
    said = []
    assert ingest_opinions.add(["F3d:925"], say=said.append) == 0
    assert ingest_opinions.add(["F3d:925"], say=said.append) == 0
    assert asked == ["F3d:925"] and said[-1].endswith("already here")
    assert one(text)["verdict"] == "MATCHES"


def test_proof_records_do_not_hold_quotations():
    """A record promises not to contain the brief, and a misquotation is the brief's own words."""
    record = service.make_record(f"“{THREADBARE.replace('do not', 'do')}” {IQBAL}, 678 (2009).")
    assert "hreadbare" not in json.dumps(record)


# ---- flags that filed briefs showed to be false ----------------------------------------------------------------

def found(quote, opinion):
    parts = quotes.texts({"parts": [{"type": "majority", "author": "", "first_page": 1, "text": opinion, "notes": []}]})
    return quotes.locate(quote, parts, Shelf())


@pytest.mark.parametrize("quote, opinion", [
    ("to shut off discourse solely to protect others from hearing it", "to shut off discourse solely to protect others from hearing if"),
    ("the court is not aware of a case in which", "the court is not aware of a ease in which"),
    ("makes clear that supplemental jurisdiction may only be invoked", "makes c]ear that supplemental jurisdiction may only be invoked"),
    ("A function of free speech . . . is to invite dispute", "a function of free speech'under our system of government is to invite dispute"),
    ("instead of making such inquiry he willfully republishes", "instead of making such inquiry he wilfully republishes"),
    ("lies outside this limited jurisdiction, and the burden rests", "lies outside this limited jurisdiction, Turner v. Bank of North-America, "
                                                                     "4 Dali. 8, 11 (1799), and the burden rests"),
    ("and whether or not discovery will be permitted here", "and “[wjhether or not discovery will be permitted here"),
    ("statement from the government that dismissal is appropriate", "statement from the gov-eminent that dismissal is appropriate"),
    ("it [i]s unrealistic to expect police to distinguish", "it was unrealistic to expect police to distinguish"),
    ("he may tak[es], cop[ies], or use[s] the information in the database", "he may taking, copying, or using the information in the database"),
    ("[A]llow[ing] putative class members to seek a remedy", "allow putative class members to seek a remedy"),
    ("the subject matter described in 17 U.S.C. §§ 102-103", "the subject matter described in 17 U.S.C. §§ 102 and 103"),
    ("must allege their own reliance on the statements", "must allege their oto reliance on the statements"),
    ("wrongdoing and can[]not discover the claims with diligence", "wrongdoing and can not discover the claims with diligence"),
    ("information such as what LinkedIn profile pages are viewed", "information such as what Linkedln profile pages are viewed"),
    ("a case in which a[] [noncitizen] who received inadequate notice", "a case in which an alien who received inadequate notice"),
])
def test_scanning_errors_and_spellings_are_not_alterations(quote, opinion):
    assert found(quote, f"Before it. {opinion}. Then more.")["differences"] == []


@pytest.mark.parametrize("quote, opinion", [
    ("the plaintiff's jurisdictional assertions that were at odds", "the plaintiff's factual assertions that were at odds"),
    ("the award was for $1,100 in all and no more", "the award was for $1,700 in all and no more"),
    ("it is unrealistic to expect police to distinguish", "it was unrealistic to expect police to distinguish"),
    ("the rule applies [to all] and the officer reported it", "the rule never applies and the officer reported it"),
])
def test_real_changes_are_still_alterations(quote, opinion):
    assert found(quote, f"Before it. {opinion}. Then more.")["differences"]


def test_a_lookalike_word_is_shown_to_the_reader():
    q = one(f"“{THREADBARE.replace('cause', 'canse')}” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "MATCHES" and "“cause” for “canse”" in q["notes"][0]


def test_a_quotation_inside_a_parenthetical_is_not_from_the_case_cited_after_it():
    text = (f"A list item 1) and 2) come first. See {IQBAL}, 678 (2009) (rejecting “threadbare recitals of the elements” of a claim "
            f"and “mere conclusory statements” that “do not suffice at all in this court”), citing {TWOMBLY}, 555 (2007).")
    assert [q["verdict"] for q in check(text) if q["verdict"] in ("WRONG_CASE", "NOT_FOUND")] == []


def test_words_quoted_from_the_other_side_are_not_credited_to_a_case():
    text = f"The reliance on {IQBAL}, 678 (2009), is inapt. Far from upholding a “blanket ban on every such recital,” Opp’n 5, the Court did not."
    assert check(text) == []


def test_words_quoted_after_quoting_or_before_citing_are_not_pinned_on_the_wrong_case():
    text = (f"See Momot v. Mastro, 652 F.3d 982, 988 (9th Cir. 2011), quoting {TWOMBLY}, 555 (2007) (“delegating to the arbitrators the "
            f"authority to determine the validity of the clause”). See also {IQBAL}, 678 (2009) (the claim “need only be thinly pleaded in "
            f"every such case” without “any detail”) (emphasis added) (citing {TWOMBLY}, 555 (2007)).")
    assert not [q for q in check(text) if q["verdict"] in ("WRONG_CASE", "NOT_FOUND") and q["case"]["id"] == "US:550:544"]


def test_words_after_an_amended_opinion_may_be_from_the_first_one():
    text = (f"{IQBAL}, 678 (2009), amended, 550 U.S. 544 (2007) (“{THREADBARE}”).")
    assert [q["verdict"] for q in check(text)] == ["MATCHES"]


def test_a_citation_that_begins_the_next_sentence_is_not_the_source_of_the_words():
    text = f"The license allowed use on “one computer and no more at a time.” {TWOMBLY} (2007) shows why that matters."
    assert [q["verdict"] for q in check(text)] == ["NOT_CHECKED"]


def test_the_number_of_the_next_footnote_does_not_belong_to_id():
    text = f"2 {IQBAL}, 678 (2009), is clear. Id. at 678. The Court found that “{THREADBARE}” Id.\n\n3 See also the record."
    assert [q["verdict"] for q in check(text)] == ["MATCHES"]


@pytest.mark.parametrize("quote, note", [
    ("Threadbare recitals of the 14\nelements of a cause of action, supported by mere 15\nconclusory statements, do not suffice", "line or footnote number"),
    ("Threadbare recitals of the elements of a cause of action7, supported by mere conclusory statements, do not suffice", "line or footnote number"),
    ("Threadbare recitals of the elements of a cause of action, suppor7ed by mere conclusory statements, do not suffice", "digit inside a word"),
    ("Threadbare recitals of the elements to [such a claim], supported by mere conclusory statements, do not suffice", "in brackets"),
])
def test_what_the_page_or_the_brackets_explain_is_not_called_altered(quote, note):
    q = one(f"“{quote}” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "MATCHES" and any(note in n for n in q["notes"]), q


@pytest.mark.parametrize("quote", [THREADBARE.replace("elements", "40 elements"), THREADBARE.replace("elements", "2009 elements"),
                                   THREADBARE.replace("of a cause", "to a cause")])
def test_a_real_change_is_still_altered(quote):
    assert one(f"“{quote}” {IQBAL}, 678 (2009).")["verdict"] == "ALTERED"


INNER = "supported by mere conclusory statements, do not suffice"


@pytest.mark.parametrize("text", [
    # the words around the inner quotation belong to a later case that quotes Iqbal
    f"“A pleading that rests on slogans, ‘{INNER}.’” {IQBAL}, 678 (2009).",
    # the case named right after the words is one Redline cannot look up
    f"See {IQBAL}, 678 (2009). “Threadbare recitals of each element of a cause of action, {INNER}.” In re Biogen Litig., 2021 WL 3116331, at *3.",
    f"Under that regulation, “threadbare recitals of any element of a cause of action, {INNER}.” See {IQBAL}, 678 (2009).",
])
def test_words_said_to_be_from_somewhere_else_are_not_held_against_the_brief(text):
    assert [q["verdict"] for q in check(text)] == ["NOT_CHECKED"]


def test_an_altered_inner_quotation_is_still_altered():
    q = one(f"“Threadbare recitals of the elements of a cause of action, ‘{INNER.replace('mere', 'merely')}.’” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "ALTERED"


def test_a_page_of_the_syllabus_is_no_wrong_page():
    q = one(f"“{THREADBARE}” {IQBAL}, 663 (2009).")
    assert q["verdict"] == "MATCHES" and q["pin"]["verdict"] == "NOT_CHECKED" and "syllabus" in q["pin"]["reason"]


@pytest.mark.parametrize("quote, opinion", [
    ("could be compiled only at considerable expense to them", "could be compiled only qt considerable expense to them"),
    ("including (2) the savings effected; (3) the value held; and (4) the time", "including (2) the savings effected; (8) the value held; and (4) the time"),
    ("violat[ed] their rights of freedom of association", "violation of their rights of freedom of association"),
    ("may consider documents attached to the complaint", "may consider (a) documents attached to the complaint"),
    ("held not for all pur?oses under the statute", "held not for all purposes under the statute"),
    ("is as favored as service available under Rules [4(f)(1-2)]", "is as favored as service available under Rule 4(f)(1)"),
    ("that a court lacks jurisdiction may be raised by a party at any stage", "that a court lacks jurisdiction, see Fed. Rule Civ. Proc. 12(b)(1), may be raised by a party at any stage"),
])
def test_marked_changes_and_misprints_on_real_filings_are_not_alterations(quote, opinion):
    assert found(quote, opinion)["differences"] == []


@pytest.mark.parametrize("quote, opinion", [
    ("including (2) the savings effected; (3) the value held; and (5) the time", "including (2) the savings effected; (8) the value held; and (9) the time"),
    ("may consider documents attached to the complaint", "may consider a documents attached to the complaint"),
    ("he violated their rights of freedom of association", "he violated of their rights of freedom of association"),
])
def test_the_same_changes_without_a_mark_still_are(quote, opinion):
    assert found(quote, opinion)["differences"]


def test_words_left_out_at_an_ellipsis_are_not_held_against_the_brief():
    filler = " ".join(f"word{n}" for n in range(420))
    said = f"Bare statements do not carry the burden of proof, and the {filler} so the settled allegation of agency is insufficient here."
    q = found("Bare statements do not carry the burden of proof . . . [T]he settled allegation of agency is insufficient here", said)
    assert q["differences"] == []
    q = found("Bare statements do not carry the burden of proof the settled allegation of agency is insufficient here", said)
    assert q["differences"]


def test_a_bracket_closed_as_a_parenthesis_is_a_bracket():
    assert quotes.pattern("all circumstances [including) the context") == quotes.pattern("all circumstances [including] the context")


def test_the_briefs_own_first_word_and_four_of_the_courts_prove_nothing():
    q = one(f"The claim fails. “Thus, elements of a cause” {IQBAL}, 678 (2009).")
    assert q["verdict"] != "ALTERED"


@pytest.fixture
def courts(tmp_path, monkeypatch):
    """A shelf that also knows how other courts quote Iqbal."""
    import shutil
    shutil.copy(Shelf().path / "core.sqlite", tmp_path)
    court_quotes.write([(k, " ".join(quotes.normal(w)), n) for k, w, n in [
        ("556 US 662", THREADBARE, 40), ("556 US 662", "A claim has facial plausibility when the plaintiff pleads actual content", 9),
        ("556 US 662", "words that are missing from the copy on this machine", 5)]], tmp_path / "court_quotes.db")
    monkeypatch.setattr(service, "shelf", lambda: Shelf(tmp_path))


def test_other_courts_confirm_a_changed_word(courts):
    q = one(f"The rule is settled. “{THREADBARE.replace('mere', 'merely')}” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "ALTERED" and "40 or more other opinions quote it as the opinion has it." in q["reason"]


def test_other_courts_show_that_the_copy_is_misprinted(courts):
    """The opinion says "factual content". Suppose that were the scan's mistake, and nine opinions quote "actual"."""
    q = one(f"The rule is settled. “A claim has facial plausibility when the plaintiff pleads actual content” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "MATCHES" and "9 or more other opinions" in q["notes"][0]


def test_words_other_courts_quote_are_not_called_missing(courts):
    q = one(f"The rule is settled. “Words that are missing from the copy on this machine” {IQBAL}, 678 (2009).")
    assert (q["verdict"], q["reason_code"], q["quoted_by"]) == ("NOT_CHECKED", "quoted_by_courts", 5)
    q = one(f"The rule is settled. “Words that are absent from the copy on this machine” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "NOT_FOUND"


def test_courts_vouch_for_words_whose_opinion_is_not_here():
    rows = [("the state must show a compelling interest in the rule".split(), 8), ("must show a compelling interest".split(), 3)]
    assert quotes._quoted_by(rows, "the State must show a [compelling] interest in the rule") == 8
    assert quotes._quoted_by(rows, "the State must show a legitimate interest in the rule") == 0
    assert quotes._quoted_by(rows, "must show") == 0 and quotes._quoted_by([], "the state must show a compelling interest") == 0


def test_the_file_that_ships_is_read():
    rows = Shelf().quoted("US:556:662")
    assert max(n for words, n in rows if "threadbare" in words) >= 100 and Shelf().quoted("US:1:999") == []


def test_without_the_file_nothing_changes(tmp_path):
    assert Shelf(tmp_path).quoted("US:556:662") == [] and quotes._side([], "a b c", "a x c") == (None, 0)


def test_words_may_be_from_the_opinion_on_appeal():
    invented = "“the practice complained of falls within the scope of the consent the plaintiffs gave when they signed.”"
    q = one(f"The court held that {invented} {IQBAL}, 678 (2009), aff'd, 745 F. App'x 8, 9 (9th Cir. 2018).")
    assert (q["verdict"], q["reason_code"]) == ("NOT_CHECKED", "later_opinion") and "745 F. App'x 8" in q["reason"]
    q = one(f"The court held that {invented} {IQBAL}, 678 (2009), cert. denied, 745 F. App'x 8, 9 (9th Cir. 2018).")
    assert q["verdict"] == "NOT_FOUND"
    q = one(f"The court held that “{THREADBARE}” {TWOMBLY}, 555 (2007), aff'd, {IQBAL}, 678 (2009).")
    assert q["verdict"] == "MATCHES" and q["case"]["id"] == "US:556:662"


def test_id_may_go_back_to_the_report_cited_before_the_case():
    words = "“absent a showing that the invented harm is likely to come about”"
    report = "The committee said so. H.R. Rep. No. 102-242 at 135 (1991). “Police misconduct is a problem.” Id. at 680. "
    q = check(report + f"It reasoned that after {IQBAL} (2009), plaintiffs could not sue {words} Id. at 679.")[-1]
    assert (q["verdict"], q["reason_code"]) == ("NOT_CHECKED", "unclear_source")
    for before, sure in ((report, False), ("", True)):
        text = before + f"After {IQBAL} (2009), plaintiffs could not sue. {words} Id. at 679."
        assert quotes._events(text, service.check_text(text)["citations"])[-1]["sure"] is sure


@pytest.mark.parametrize("brief, scan, same", [
    ("his", "ms", True), ("which", "wmch", True), ("when", "lohen", True), ("harm", "ham", True), ("services", "sendees", True), ("all", "dll", True),
    ("familiarity", "iarity", True), ("conclusory", "conelusory", True), ("in", "m", True),
    ("tortious", "tortuous", False), ("causal", "casual", False), ("statute", "statue", False), ("infringing", "noninfringing", False),
    ("a", "the", False), ("13", "18", False)])
def test_letters_broken_by_a_scan(brief, scan, same):
    assert quotes._misread(brief, scan, Shelf()) is same


def test_changes_the_brief_marks_itself():
    assert quotes.pattern("in multiple jurisdictions[?]") == quotes.pattern("in multiple jurisdictions")
    q = one(f"“Threadbare recitals of the elements of a cause of action[,] by mere conclusory statements, do not suffice.” {IQBAL}, 678 (2009).")
    assert q["verdict"] == "MATCHES"


def test_a_footnote_in_the_middle_of_a_quotation():
    cut = THREADBARE.replace(", supported", ", 3 The parties signed it in May of that year, and nobody paid. Ex. 4 at 2. supported")
    q = one(f"“{cut}” {IQBAL}, 678 (2009).")
    assert (q["verdict"], q["reason_code"]) == ("NOT_CHECKED", "page_layout") and "The parties signed it" in q["reason"]


def test_a_changed_number_says_that_the_copy_is_a_scan():
    q = one("“At the time the FBI agents began questioning Westover, he had been in custody for over 18 hours and had been interrogated at length "
            "during that period.” Miranda v. Arizona, 384 U.S. 436 (1966).")
    assert q["verdict"] == "ALTERED" and "check it against the printed opinion" in q["reason"]


PLAUSIBLE = "the plausibility standard is not akin to a probability requirement"  # Iqbal, at 678


@pytest.mark.parametrize("text", [
    f"Courts agree that “{PLAUSIBLE}.” {TWOMBLY}, 570 (2007); see also {IQBAL}, 678 (2009).",
    f"Courts agree that “{PLAUSIBLE}.” {TWOMBLY}, 570 (2007). See also {IQBAL}, 678 (2009).",
    f"Courts agree that “{PLAUSIBLE}.” {TWOMBLY}, 570 (2007) (quoting {IQBAL}, 678 (2009)).",
])
def test_words_from_the_next_case_of_a_string(text):
    q = one(text)
    assert q["verdict"] == "MATCHES" and q["case"]["id"] == "US:556:662" and "Twombly, 550 U.S. 544 first" in q["notes"][0]


@pytest.mark.parametrize("text", [
    f"Courts agree that “{PLAUSIBLE}.” {TWOMBLY}, 570 (2007). That is not enough here. A complaint needs facts. {IQBAL}, 678 (2009).",
    f"Courts agree. {TWOMBLY}, 570 (2007) (“{PLAUSIBLE}”); {IQBAL}, 678 (2009).",
])
def test_words_credited_to_the_wrong_case_are_still_found_out(text):
    assert one(text)["verdict"] == "WRONG_CASE"


def test_words_of_a_court_rule_or_a_complaint():
    lost = "that should have been preserved in the anticipation or conduct of litigation is lost"
    assert one(f"Rule 37(e) applies when information “{lost}.” {IQBAL}, 678 (2009).")["reason_code"] == "unclear_source"
    assert one(f"Under Rule 12(b)(6), a court asks whether information “{lost}.” {IQBAL}, 678 (2009).")["verdict"] == "NOT_FOUND"
    assert one(f"See {IQBAL}, 678 (2009) (dismissing a claim that Amazon “misled millions of consumers into paying more,” Compl. ¶ 2).")["verdict"] == "NOT_CHECKED"


def test_footnotes_of_the_brief_in_the_middle_of_a_quotation():
    q = one("The rule is settled. “A claim has facial plausibility when\n1 Plaintiff disputes this.\n3\nthe plaintiff pleads factual content that allows the court to draw "
            f"the\n2 See Ex. B at 14.\n4\nreasonable inference that the defendant is liable for the misconduct alleged.” {IQBAL}, 678 (2009).")
    assert (q["verdict"], q["reason_code"]) == ("NOT_CHECKED", "page_layout")


def test_a_page_header_of_the_brief_in_the_middle_of_a_quotation():
    half = THREADBARE.replace("supported by mere", "supported by\n8\nCase 1:26-cv-00885 Document 21 Filed 12/30/26 Page 9 of 51\nmere")
    q = one(f"The rule is settled. “{half}” {IQBAL}, 678 (2009).")
    assert (q["verdict"], q["differences"]) == ("MATCHES", [])
