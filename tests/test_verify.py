"""Phase 2: every fixture brief gets the verdicts a careful reader would give it."""
from pathlib import Path

import pytest

from redline import service
from redline.citations import extract, names_agree

BRIEFS = Path(__file__).parent / "fixtures" / "briefs"

# (citation text, verdict, status) in the order they appear
EXPECTED = {
    "mata.txt": [
        ("925 F.3d 1339", "FABRICATED", None),
        ("2013 IL App (1st) 111279-U", "UNVERIFIABLE", None),
        ("905 F. Supp. 2d 121", "UNVERIFIABLE", None),
        ("2019 WL 4639462", "UNVERIFIABLE", None),
        ("2017 WL 2418825", "UNVERIFIABLE", None),
        ("174 F.3d 366", "FABRICATED", None),
        ("516 U.S. 217", "VERIFIED", "good law"),
        ("525 U.S. 155", "VERIFIED", "good law"),
    ],
    "chevron.txt": [
        ("467 U.S. 837", "VERIFIED", "overruled"),
        ("569 U.S. 290", "VERIFIED", "caution"),
        ("920 F.3d 999", "VERIFIED", "caution"),
        ("935 F.3d 1148", "VERIFIED", "caution"),
        ("603 U.S. 369", "VERIFIED", "good law"),
    ],
    "mixed.txt": [
        ("477 U.S. 317", "VERIFIED", "good law"),
        ("163 U.S. 537", "VERIFIED", "overruled"),
        ("410 U.S. 113", "VERIFIED", "overruled"),
        ("93 S. Ct. 705", "VERIFIED", "overruled"),
        ("347 U.S. 483", "FABRICATED", None),
        ("925 F.3d 1500", "UNVERIFIABLE", None),
        ("14 Cal. 4th 155", "UNVERIFIABLE", None),
        ("603 U.S. 279", "VERIFIED", "good law"),
        ("477 U.S. 242", "VERIFIED", "good law"),
    ],
    "state.txt": [
        ("14 Cal. 4th 155", "UNVERIFIABLE", None),
        ("13 Cal. 3d 804", "UNVERIFIABLE", None),
        ("248 N.Y. 339", "UNVERIFIABLE", None),
        ("133 S.W.3d 217", "UNVERIFIABLE", None),
    ],
    "clean.txt": [
        ("550 U.S. 544", "VERIFIED", "good law"),
        ("556 U.S. 662", "VERIFIED", "good law"),
        ("516 U.S. 217", "VERIFIED", "good law"),
        ("477 U.S. 317", "VERIFIED", "good law"),
        ("174 F.3d 352", "VERIFIED", "good law"),
    ],
}


def by_text(result, text):
    return next(c for c in result["citations"] if c["text"] == text)


@pytest.mark.parametrize("brief", sorted(EXPECTED))
def test_fixture_verdicts(brief):
    result = service.check_text((BRIEFS / brief).read_text())
    got = [(c["text"], c["verdict"], c["status"]) for c in result["citations"]]
    assert got == EXPECTED[brief]


def test_varghese_reason_names_the_real_case():
    c = by_text(service.check_text((BRIEFS / "mata.txt").read_text()), "925 F.3d 1339")
    assert c["problem"] == "inside_other_case"
    assert "J.D. v. Azar" in c["reason"] and "1291 to 1349" in c["reason"]
    assert "No case named Varghese is in volume 925" in c["reason"]


def test_wrong_name_on_a_real_page():
    c = by_text(service.check_text((BRIEFS / "mixed.txt").read_text()), "347 U.S. 483")
    assert c["problem"] == "wrong_name" and "Brown v. Board of Education" in c["reason"]


def test_past_last_page_is_not_proof():
    # F.3d prints tables of unpublished decisions after the opinions ("McZeal v. Ocwen, 252 F.3d 1355")
    c = by_text(service.check_text((BRIEFS / "mixed.txt").read_text()), "925 F.3d 1500")
    assert c["verdict"] == "UNVERIFIABLE" and "page 1384" in c["reason"]


@pytest.mark.parametrize("text", [
    "These cases follow principles established in BMW v. Gore. 312 F.3d 998, 1013-14 (9th Cir.2002).",
    "in accord with our decisions in Nardello and Taylor v. United States, 495 U. S. 575 (1990).",
    "its willingness to reconsider. If Harris v. United States, 536 U.S. 545 (2002), falls",
    "the Juvenile Delinquency Act. United States v. JJ, 704 F.3d 1219 (9th Cir. 2013).",
    "Petitioners at 13, Kennecott, 88 F.3d 1191 (No. 93-1700).",
    "See Kasalo v. Harris & Harris, Ltd., 656 F.3d 557, 561 (7th Cir. 2011).",
])
def test_real_citations_from_unseen_opinions(text):
    assert service.check_text(text)["citations"][0]["verdict"] != "FABRICATED"


def test_caution_carries_the_chain():
    c = by_text(service.check_text((BRIEFS / "chevron.txt").read_text()), "920 F.3d 999")
    top = c["stands_on"][0]
    assert top["case"]["id"] == "US:467:837"
    assert top["overruled_by"]["name"].startswith("Loper Bright")
    assert {e["type"] for e in c["evidence"]["edges"]} == {"CITES", "OVERRULES"}


def test_case_that_rests_on_roe_and_casey():
    c = service.check_text("J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019).")["citations"][0]
    assert c["status"] == "caution"
    assert {ch["case"]["id"] for ch in c["stands_on"]} >= {"US:505:833", "US:410:113"}


def test_overruling_case_is_not_flagged_for_what_it_overruled():
    c = service.check_text("Brown v. Board of Education, 347 U.S. 483 (1954).")["citations"][0]
    assert c["status"] == "good law"


def test_pin_cite_outside_the_case_is_a_warning_not_a_fabrication():
    c = by_text(service.check_text((BRIEFS / "mixed.txt").read_text()), "477 U.S. 242")
    assert c["verdict"] == "VERIFIED" and any("Pin cite 900" in w for w in c["warnings"])


def test_short_forms_are_checked_against_the_page_they_name():
    text = "Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984). Id. at 842. Chevron, 467 U.S. at 843."
    assert [c["text"] for c in extract(text)] == ["467 U.S. 837", "467 U.S. at 843"]  # "Id." carries no volume
    short = service.check_text(text)["citations"][1]
    assert short["verdict"] == "VERIFIED" and short["case"]["id"] == "US:467:837"


def test_short_form_pointing_at_another_case():
    c = service.check_text("States may not execute them. Atkins, 536 U.S. 14.")["citations"][0]
    assert c["verdict"] == "FABRICATED" and "Atkins v. Virginia is 536 U.S. 304" in c["reason"]


def test_relator_matches_through_the_full_caption():
    # "Newell" is the relator in United States ex rel. Newell v. City of St. Paul; the short name drops him
    c = service.check_text("as the court held. Newell, 728 F.3d at 799.")["citations"][0]
    assert c["verdict"] == "VERIFIED" and c["case"]["id"] == "F3d:728:791"


def test_unmatched_short_name_is_not_called_fake():
    c = service.check_text("the claimed apparatus. Fowler, 344 F.3d at 1211.")["citations"][0]
    assert c["verdict"] == "UNVERIFIABLE"


def test_in_re_caption_is_not_called_fake():
    c = service.check_text("In re Lupron Mktg. & Sales Practices Litig., 677 F.3d 21, 38 (1st Cir. 2012).")["citations"][0]
    assert c["verdict"] == "VERIFIED"


@pytest.mark.parametrize("text, problem", [
    ("Smith v. Jones, 982 N.E.4th 701 (1st Cir. 1981).", "no_such_series"),
    ("Doe v. Roe, 475 F.3d 972 (8th Cir. 1983).", "series_not_in_print"),
])
def test_impossible_series(text, problem):
    c = service.check_text(text)["citations"][0]
    assert c["verdict"] == "FABRICATED" and c["problem"] == problem


@pytest.mark.parametrize("name", ["McLaurin v. Noble Drilling (US) Inc.", "McLaurin v. Noble Drilling (U.S.), Inc."])
def test_a_real_case_with_an_impossible_year_is_a_typo_not_a_fake(name):
    """Found by bench/synthetic.py: with "(U.S.)" in it the name cannot be read, and the real case was called fake."""
    c = service.check_text(f"{name}, 529 F.3d 285 (5th Cir. 1970).")["citations"][0]
    assert c["verdict"] == "VERIFIED" and "Cited as 1970; decided 2008." in c["warnings"]


def test_a_page_number_in_a_parenthetical_is_not_a_year():
    c = service.check_text("Fisher, 584 F.3d at 894 (citing Graham, 490 U.S. at 395, 109 S.Ct. 1865).")["citations"][0]
    assert c["verdict"] != "FABRICATED"


@pytest.mark.parametrize("cited, actual", [
    ("Chevron U.S.A. Inc. v. NRDC", "Chevron U. S. A. Inc. v. Natural Resources Defense Council, Inc."),
    ("Southwestern Elec. Power Co. v. EPA", "Southwestern Elec. Power Co. v. U.S. E.P.A."),
    ("Zicherman v. Korean Air Lines Co.", "Zicherman ex rel. Estate of Kole v. Korean Air Lines Co."),
    ("Perez-Sanchez v. U.S. Att'y Gen.", "Perez-Sanchez v. U.S. Attorney Gen."),
    ("", "Anything v. Anyone"),
])
def test_names_agree(cited, actual):
    assert names_agree(cited, actual)


@pytest.mark.parametrize("cited, actual", [
    ("Varghese v. China Southern Airlines", "J.D. v. Azar"),
    ("Smith v. Jones", "Chevron U. S. A. Inc. v. Natural Resources Defense Council, Inc."),
])
def test_names_disagree(cited, actual):
    assert not names_agree(cited, actual)


@pytest.mark.parametrize("text", ["", "   ", "\n\n", "No citations here at all."])
def test_text_without_citations(text):
    result = service.check_text(text)
    assert result.pop("quotes") == [] and set(result.pop("quote_summary").values()) == {0}
    assert result == {"summary": {"citations": 0, "verified": 0, "fabricated": 0, "unverifiable": 0,
                                  "overruled": 0, "caution": 0}, "as_of": None, "citations": []}


def test_a_passing_mention_is_not_reliance():
    # Lopez (Commerce Clause) cites Casey once, with no parenthetical: noted, not flagged.
    c = service.check_text("United States v. Lopez, 514 U.S. 549 (1995).")["citations"][0]
    assert c["status"] == "good law"
    assert "US:505:833" in {m["case"]["id"] for m in c["mentions"]}
    assert "passing" in c["reason"]


def test_reliance_rule():
    from redline.status import relies_on
    assert not relies_on("F3d:1:1", 3, None)            # one citation with its parallel cites
    assert relies_on("F3d:1:1", 6, None)                # cited twice
    assert not relies_on("US:1:1", 1, "quoting X")      # a parenthetical that says nothing
    assert relies_on("US:1:1", 1, "holding that agencies get deference")


# Each guard below keeps a real citation from being called fabricated when the data cannot prove it.
# The name is invented, so without the guard each would be FABRICATED (bench/mutations.py checks this).
@pytest.mark.parametrize("cite, says", [
    ("377 U.S. 500 (1964)", "disagrees with how courts cite it"),             # courts' starts fall inside other cases all over the volume
    ("2 U.S. 408 (1793)", "Courts cite a case starting on page 408"),          # a start page missing from the data
    ("1 U.S. 471 (1789)", "holds several short orders"),                       # order pages
    ("1 F.3d 1585 (9th Cir. 1993)", "is the last page of United States v. Adams"),  # a shared last page
])
def test_guards_keep_unprovable_citations_unverifiable(cite, says):
    c = service.check_text(f"Zzyzx Holdings v. Quorvane Corp., {cite}.", suggest=False)["citations"][0]
    assert c["verdict"] == "UNVERIFIABLE", c["reason"]
    assert says in c["reason"]


@pytest.mark.parametrize("text, cite", [
    ("Chevron U.S.A. Inc. v. Natural Res. Def. Council, Inc., 467 U.S. 837 (1984).", "467 U.S. 837"),
    ("Nat'l Cable & Telecomms. Ass'n v. Brand X Internet Servs., 545 U.S. 967 (2005).", "545 U.S. 967"),
    ("Campbell v. Air Jamaica Ltd., 760 F.3d 1165 (11th Cir. 2014).", "760 F.3d 1165"),
])
def test_a_correct_citation_is_verified_under_its_short_or_abbreviated_name(text, cite):
    c = service.check_text(text, suggest=False)["citations"][0]
    assert c["verdict"] == "VERIFIED" and c["case"]["cite"] == cite


def test_names_that_share_only_a_first_name_or_a_city_do_not_agree():
    """Found by bench/synthetic.py and the false-alarm gates: a short first name is not an abbreviation of a
    surname, and common words alone ("City of New York", "United States") do not make two cases the same case."""
    from redline.citations import names_agree
    common = frozenset({"city", "new", "york", "united", "states", "chicago", "realty"})
    assert not names_agree("Abernathy v. Moskowitz Realty, LLC", "Tuteur v. Crosley-Corcoran Amy TUTEUR, M.D.", common)
    assert not names_agree("Daly v. City of New York", "Metropolitan Credit Corp. v. Slade, City of New York", common)
    assert not names_agree("United States v. Smith", "United States v. Jones", common)
    # an OCR reading of a first name ("Brian" -> "bnan") is no abbreviation of a surname ("Brannigan")
    assert not names_agree("Kowalczyk v. Brannigan Realty, LLC",
                           "New Century Mortgage Corp. v. Corriette New Century Mortgage Corporation, Respondent, v. "
                           "Brian Corriette, Appellant, et al., Defendants", common)
    # abbreviations, short forms and common-word names that do identify the case still agree
    assert names_agree("Nat'l Ass'n of Mfrs. v. Taylor", "National Association of Manufacturers v. Taylor", common)
    assert names_agree("Acme Mgmt. Co. v. Cnty. of Erie", "Acme Management Company v. County of Erie", common)
    assert names_agree("City of Chicago v. Morales", "Chicago v. Morales", common)
    assert names_agree("United States v. Smith", "United States v. Smith", common)
    # a parallel cite read into the name is not a party
    assert names_agree("Hartford Fire Ins. Co. v. United States, 31 CIT -, -", "Hartford Fire Insurance v. United States",
                       common | {"hartford", "fire"})


@pytest.mark.parametrize("name", ["Davis v. United States DOJ", "Davis v. U.S. DOJ", "Davis v. DOJ"])
def test_an_agency_acronym_that_counts_of_is_the_agency(name):
    """610 F.3d 750 is Davis v. United States Department of Justice. "DOJ" was read as another party, so a real
    case was called fabricated."""
    r = service.check_text(f"See {name}, 610 F.3d 750 (D.C. Cir. 2010).")["citations"][0]
    assert r["verdict"] == "VERIFIED" and r["case"]["cite"] == "610 F.3d 750"


@pytest.mark.parametrize("name,where", [
    ("Smith v. DOJ", "610 F.3d 750 (D.C. Cir. 2010)"),
    ("Smith v. EPA", "12 F.3d 1330 (4th Cir. 1993)"),          # James City County v. EPA
    ("Smith v. E.P.A.", "12 F.3d 1330 (4th Cir. 1993)"),
    ("Idees v. FAA", "299 F.3d 260 (3d Cir. 2002)"),           # real: Ickes v. FAA, misread by the scan
])
def test_the_right_agency_with_another_party_is_neither_verified_nor_fabricated(name, where):
    """The same agency alone does not make a citation right. On the exact first page it does not prove a fake either:
    courts' own citations look like this when a name is abbreviated or misread."""
    r = service.check_text(f"See {name}, {where}.")["citations"][0]
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "agency_only")
    assert "Check that this is the case you mean" in r["reason"]


def test_the_right_agency_on_a_page_inside_another_case_is_fabricated():
    r = service.check_text("See Smith v. EPA, 12 F.3d 1332 (4th Cir. 1993).")["citations"][0]
    assert r["verdict"] == "FABRICATED"


@pytest.mark.parametrize("name", ["James City County v. EPA", "James City Cnty. v. E.P.A.",
                                  "James City County v. Environmental Protection Agency"])
def test_the_right_party_against_an_agency_is_verified(name):
    r = service.check_text(f"See {name}, 12 F.3d 1330 (4th Cir. 1993).")["citations"][0]
    assert r["verdict"] == "VERIFIED"


@pytest.mark.parametrize("cited,actual,same", [
    ("Hill v. DOL", "Hill v. United States Department of Labor", True),
    ("Smith v. BOP", "Smith v. Federal Bureau of Prisons", True),
    ("Smith v. VA", "Smith v. Department of Veterans Affairs", True),
    ("Bell v. USDA", "Bell v. Department of Agriculture", True),
    ("Hill v. DOI", "Hill v. Department of the Interior", True),
    ("Smith v. DOL", "Hill v. United States Department of Labor", False),
    ("Hill v. DOJ", "Hill v. United States Department of Labor", False),
    ("Hill v. VA", "Hill v. Department of Agriculture", False),
])
def test_agency_acronyms_in_names(cited, actual, same):
    common = frozenset("hill smith bell department labor justice federal bureau prisons veterans affairs interior agnculture".split())
    assert names_agree(cited, actual, common) is same


@pytest.mark.parametrize("text", [
    "Ass’n of Am. R.Rs. v. U.S. Dep’t of Transp., 721 F.3d 666, 670 (D.C. Cir. 2013)",
    "Ass'n of Am. R.R. v. DOT, 721 F.3d 666 (D.C. Cir. 2013)",
    "N. Am. Co. v. SEC, 327 U.S. 686 (1946)",
])
def test_bluebook_short_forms_of_american_and_railroad(text):
    """Real citations that were called fabricated: "Am." and "R.R." matched nothing in the full name."""
    assert service.check_text(f"See {text}.")["citations"][0]["verdict"] == "VERIFIED"
