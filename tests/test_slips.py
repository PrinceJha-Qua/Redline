"""Real cases with a slip in the citation: Redline says where the case is, and never calls it fabricated."""
import pytest

from redline import service, verify
from redline.citations import extract, names_agree


def checked(text, i=0):
    return verify.verify(service.store(), extract(text)[i])


@pytest.mark.parametrize("text, right", [
    ("Celotex Corp. v. Catrett, 417 U.S. 317 (1986)", "477 U.S. 317"),            # a wrong digit in the volume
    ("Tellabs, Inc. v. Makor Issues & Rights, Ltd., 551 U.S. 808 (2007)", "551 U.S. 308"),  # and in the page
    ("Poller v. Columbia Broadcasting System, Inc., 386 U.S. 464 (1962)", "368 U.S. 464"),  # two digits swapped
    ("Chapman v. California, 388 U.S. 18, 87 S. Ct. 824 (1967)", "386 U.S. 18"),
])
def test_one_slip_away(text, right):
    r = checked(text)
    assert (r["verdict"], r["reason_code"], r["correction"]["cite"]) == ("UNVERIFIABLE", "mistyped", right)
    assert right in r["reason"]


@pytest.mark.parametrize("text", [
    "Halvorsen v. Brannigan, 417 U.S. 317 (1986)",
    "Celotex Corp. v. Brannigan, 417 U.S. 317 (1986)",       # one party of a nearby case is not the case
    "In re Zimkot Realty Corp., 417 U.S. 317 (1986)",
])
def test_an_invented_name_gets_no_correction(text):
    r = checked(text)
    assert r["verdict"] == "FABRICATED" and "correction" not in r


def test_one_slip():
    near = verify._one_slip(417)
    assert {477, 147, 471, 41, 17, 4170, 1417} <= set(near) and 417 not in near and 740 not in near


def test_parallel_citations_know_each_other():
    a, b, c = extract("Chapman v. California, 386 U.S. 18, 24, 87 S. Ct. 824, 17 L. Ed. 2d 705 (1967)")
    assert [x["reporter"] for x in a["beside"]] == ["S. Ct.", "L. Ed. 2d"] and a["beside_year"] == 1967
    assert all("beside" not in x for x in extract("Roe v. Wade, 410 U.S. 113 (1973); Terry v. Ohio, 392 U.S. 1 (1968)"))


def test_the_citation_beside_it_proves_the_case(monkeypatch):
    monkeypatch.setattr(verify, "_mistyped", lambda store, cite: None)
    r = checked("Chapman v. California, 388 U.S. 18, 87 S. Ct. 824 (1967)")
    assert (r["reason_code"], r["correction"]["cite"]) == ("mistyped", "386 U.S. 18")
    assert "beside it" in r["reason"]


@pytest.mark.parametrize("cited, real, same", [
    ("United States v. King", "United States v. Klug", True), ("Scatty v Scatty", "Scally v. Scally", True), ("Grade v. Grade", "Gracie v. Gracie", True),
    ("Motion v. State", "Mallon v. State", True), ("Farm v. State", "Fann v. State", True), ("Gutter v. Conrail", "Guller v. Consolidated Rail Corp.", True),
    ("Mori v. U.S", "Mort v. United States", True), ("D. R v. State", "D. P. v. State", True),
    ("Wright v. Central of Ga. Ry. Co", "Weight v. Central of Georgia Railway Co.", True), ("United States v. Due", "United States v. Wang Kun Lue", True),
    ("United States v. C.B", "United States v. C.R.", True), ("Parker v. Central of Ga. Ry. Co", "Weight v. Central of Georgia Railway Co.", False),
    ("Burning v. Commonwealth", "Bunning v. Kentucky", True), ("State v. Rug", "State v. Ruff", True), ("United States v. De Ri", "United States v. Di Re", True),
    ("State v. Day", "State v. Ruff", False), ("Burning v. Commonwealth", "Bunning v. Ohio", False),
    ("Wilson v. State", "Dixon v. State", False), ("Halvorsen v. Brannigan", "Vaca v. Sipes", False),
])
def test_a_scan_leaves_the_same_strokes(cited, real, same):
    assert verify._garbled(cited, real) is same


def test_no_name_is_never_a_fake():
    r = checked("the rule is stated in 130 Texas 71, 413 U.S. 300.", 1)
    assert not r["name"] and r["verdict"] == "UNVERIFIABLE"
    there = {"id": "US:413:300", "name": "United States v. Ash", "cite": "413 U.S. 300", "court": "U.S.", "year": 1973}
    for problem in ("wrong_name", "inside_other_case"):
        assert verify._doubt(None, r, {"problem": problem, "page_case": there})[1] == "name_unclear"


@pytest.mark.parametrize("text, code", [
    ("Halvorsen v. Brannigan, 413 U.S. 30.10 (1973)", "page_unclear"),
    ("Halvorsen v. Brannigan, 30 Vt. 314, 73 A. D. 309 (1858)", "other_reporter"),
])
def test_what_a_scan_or_another_reporter_hides(text, code):
    cite = extract(text)[-1]
    assert verify._doubt(None, cite, {"problem": "inside_other_case"})[1] == code


def test_a_page_number_spaced_out_by_a_pdf():
    assert [c["page"] for c in extract("Smith v. Jones, 736 F. Supp. 2d 3 9 1, 399 (S.D.N.Y. 2010)")] == [391]
    assert [c["page"] for c in extract("Smith v. Jones, 5 F.3d 60 (1st Cir. 1993)")] == [60]


@pytest.mark.parametrize("name, whole", [
    ("Wever v. Lincoln Cty., 388 F.3d 601, 606 Crandell", False), ("11th Amendment, 8 Will v. Michigan", False), ("Knapp, No. 98067-5 v. United States", False),
    ("3039 B St. Assocs. v. Lexington Ins. Co", True), ("Arce v. 1133 Building Corp", True), ("Local 1330 v. U.S. Steel", True),
])
def test_a_name_with_another_citation_in_it_is_not_whole(name, whole):
    assert (verify._HALF_A_NAME.search(name) is None) is whole


def test_the_correction_is_offered_as_a_repair():
    r = service.check_text("Celotex Corp. v. Catrett, 417 U.S. 317 (1986).")["citations"][0]
    assert [s["cite"] for s in r["suggestions"]] == ["477 U.S. 317"]


@pytest.mark.parametrize("missing", ["volume", "page"])
def test_a_number_that_could_not_be_read_is_no_slip(missing):
    cite = {**extract("Celotex Corp. v. Catrett, 417 U.S. 317 (1986)")[0], missing: None}
    assert verify._mistyped(service.store(), cite) is None
    assert verify.verify(service.store(), cite)["verdict"] == "UNVERIFIABLE"


@pytest.mark.parametrize("text", [
    "Thompson v. State, 425 S.W.3d 47 at 528; Robinson, 368 S.W.3d at 601.",
    "Panther Partners Inc. v. Ikanos Commc'ns Inc., 681 F.3d 36 In Macquarie, the Supreme Court held that a claim fails.",
    "Rivera v. P.R. Elec. Power Auth., 4 F. Supp. 3d 39 “a plaintiff who files a proposed class action cannot bind others.",
    "Baumgartner v. United States, 322 U.S. 34 January Term, 2022 665, 673-674 (1944).",
])
def test_a_page_number_of_the_document_is_no_page_of_the_reporter(text):
    cite = extract(text)[0]
    assert cite.get("header") or cite.get("cut")


def test_an_ordinary_low_page_is_read_as_before():
    for text in ("Roe v. Wade, 410 U.S. 13 (1973).", "Terry v. Ohio, 392 U.S. 1, 9 (1968).", "In Mapp v. Ohio, 367 U.S. 64 the Court"):
        cite = extract(text)[0]
        assert not cite.get("header") and not cite.get("cut")


def test_a_childs_initials_in_underscores_are_initials():
    assert names_agree("I. L. v. State", "In re of I_L_ v. State")


@pytest.mark.parametrize("text", ["Harrison v. Greyvan Lines, 331 U.S. 704 (1947)", "Smith v. United States, 327 U.S. 114 (1946)"])
def test_cases_decided_under_another_caption(text):
    assert service.check_text(text)["citations"][0]["verdict"] != "FABRICATED"


def test_a_page_redline_does_not_hold_is_no_slip(monkeypatch):
    """"Perry v. Farmer, 47 Ariz. 185, 54 P.2d 999" is right in both places; a store without that page of P.2d knows nothing against it."""
    cites = extract("Loving v. Virginia, 388 U.S. 1, 54 P.2d 999 (1967)")
    assert len(cites) == 2 and cites[1]["beside"]
    r = verify.verify(service.store(), cites[1])
    assert r["verdict"] == "UNVERIFIABLE" and r.get("reason_code") != "mistyped" and "correction" not in r
    assert "The case itself is real" in r["reason"] and "388 U.S. 1" in r["reason"]


def test_a_page_that_courts_cite_is_not_corrected():
    """Redline's data starts Dubois at page 1273. Two courts cite 1272, so Redline cannot say that 1272 is a slip."""
    r = checked("Dubois v. United States Department of Agriculture, 102 F.3d 1272 (1st Cir. 1996)")
    assert r["verdict"] == "UNVERIFIABLE" and "correction" not in r


def test_a_short_form_follows_the_slip_of_the_full_citation():
    full, short, other = service.check_text("Celotex Corp. v. Catrett, 417 U.S. 317 (1986). See Celotex, 417 U.S. at 323. But see Halloway, 417 U.S. at 324.")["citations"]
    assert [x["reason_code"] for x in (full, short)] == ["mistyped"] * 2 and short["correction"]["cite"] == "477 U.S. 317"
    assert other.get("reason_code") != "mistyped"


@pytest.mark.parametrize("ours, theirs, other", [
    ("Tex. App.", "Mo. Ct. App.", True), ("Ga. Ct. App.", "Ga.", False), ("N.C. Ct. App.", "N.D.", True), ("N.Y. App. Div.", "N.Y.", False),
    ("N.D. Ill.", "Ill. App. Ct.", False), ("S.D. Ohio", "N.D. Ohio", False), ("W. Va.", "Va.", True), ("9th Cir.", "Tex.", False), ("", "Tex.", False)])
def test_a_case_of_another_state_is_a_poor_suggestion(ours, theirs, other):
    assert verify._other_state(ours, theirs) is other


def test_a_matter_is_not_every_suit_with_that_name(monkeypatch):
    # "In re Hoffman" was answered with Hoffman v. Board of Zoning, one digit away
    def store(title):
        case = {"id": "US:387:18", "name": "Hoffenbacher v. Board of Zoning", "title": title, "first_page": 18, "last_page": 20, "year": 1967, "court": "U.S."}
        return type("S", (), {"query": lambda self, q, p=None: [dict(case)] if p == {"key": "US:387", "page": 18} else [], "meta": {"common_words": []}})()
    monkeypatch.setattr(verify, "reporter_prefixes", lambda s: {"U.S.": "US"})
    from redline.citations import extract
    cite = extract("In re Hoffenbacher, 386 U.S. 18 (1967).")[0]
    assert verify._mistyped(store("Hoffenbacher v. Board of Zoning"), cite) is None
    assert verify._mistyped(store("In the Matter of Hoffenbacher, Petitioner, v. Board of Zoning"), cite)["id"] == "US:387:18"


@pytest.mark.parametrize("name, between", [
    ("People v Gerace", True), ("People v. Zimmer", False), ("People v. Adams", False), ("Gerace v. Gerace", False)])
def test_a_short_ruling_that_the_records_may_lack(name, between):
    """55 A.D.2d 626 prints People v. Franklin and People v. Gely, and page 627 People v. Hepburn. The records lack People v. Gerace."""
    page = [{"name": "People v. Franklin", "first_page": 626}, {"name": "People v. Gely", "first_page": 626}, {"name": "People v. Hepburn", "first_page": 627}]
    store = type("S", (), {"query": lambda self, q, p=None: page})()
    assert verify._between(store, "AD2d:55", 626, name) is between


@pytest.mark.parametrize("text, verdict", [
    ("Westover v. United States, 384 U.S. 494 (1966)", "VERIFIED"),  # decided with Miranda v. Arizona, 384 U.S. 436
    ("People v. Smithson, 384 U.S. 494 (1966)", "FABRICATED"),
    ("Kent v. United States, supra, 383 U.S. 1. c. 561", "VERIFIED"),  # "l. c. 561", not page 1
    ("United States v. States of Louisiana, Texas, Mississippi, Alabama & Florida, 363 U.S. 1 (1960)", "UNVERIFIABLE"),
    ("beyond the scope of the COA. Miranda v. Arizona, 384 U.S. 436 (1966)", "VERIFIED"),
    ("Gilchrist v. Bale, 34 A. D., 471", "UNVERIFIABLE"),  # American Decisions
    ("U. S. vs. Tynen, 78 U. S., 11 Wall., 88", "VERIFIED"),  # 11 is the volume of Wallace's reports
    ("Very v. Levy, 54 U. S. 13 How., 345", "VERIFIED"),
    ("Pownall v. United States, 334 U. S. 742 (1948)", "VERIFIED"),  # decided with Lichter v. United States
    ("CharlesPaul v. United States, 371 U.S. 245 (1963)", "VERIFIED"),
    ("McDonnell Douglas and Texas Dep’t of Community Affairs v. Burdine. See 411 U.S. 792 (1973)", "UNVERIFIABLE"),
    ("United States v. $8,850.00, 461 U.S. 555 (1983)", "VERIFIED"),  # "Eight Thousand Eight Hundred & Fifty Dollars"
    ("United States v. $9,999.00, 460 U.S. 1 (1983)", "FABRICATED"),
    ("J. v. K., 460 U.S. 1 (1983)", "UNVERIFIABLE"),
    ("In re M., 460 U.S. 1 (1983)", "UNVERIFIABLE"),
    ("AT & T Corp. v. FCC, 525 U.S. 366 (1999)", "UNVERIFIABLE"),
    ("Briggs v. Elliott, 347 U.S. 483 (1954)", "VERIFIED"),  # decided with Brown v. Board of Education
    ("Giglio v. United States, 355 U.S. 339 (1958)", "VERIFIED"),  # with Lawn v. United States
    ("Relentless, Inc. v. Department of Commerce, 603 U.S. 369 (2024)", "VERIFIED"),  # with Loper Bright
    ("Quillfeather v. Ostrander, 347 U.S. 483 (1954)", "FABRICATED"),
    ("Goldsmith v. Zerbst, 270 U.S. 568 (1926)", "UNVERIFIABLE"),  # Tutun v. United States was decided with a case the records do not name
    ("In Mining Co. v. Rose, 114 U. S. 5 Sup. Ct. Rep. 1055", "UNVERIFIABLE"),  # no page: 5 is the volume of the next reporter
    ("Ostrander v. Quill, 520 U.S. 4 348, 117 S.Ct. 1027 (1997)", "UNVERIFIABLE"),
    ("Ostrander v. Quill, 460 S.W.3d 460 S.W.3d 579 (2015)", "UNVERIFIABLE"),
])
def test_ways_that_courts_cite(text, verdict):
    assert checked(text)["verdict"] == verdict


@pytest.mark.parametrize("cited, real, fits", [
    ("In re M.", "In re Marcus M.", True), ("In re A.S.", "In re Andrew S.", True), ("In re A. S.", "Department of Human Services v. A. S.", True),
    ("Matter of A.S.", "In re the Guardianship of Amy Smith, A.S., a Minor", True), ("In re M.", "Gutman v. Besharov", False),
    ("In re A.S.", "People v. Sandoval", False), ("In re M.", "Don Houston, M.D., Inc. v. Intermountain Health Care", False), ("In re A.", "In re B.", False)])
def test_initials_must_fit_the_case(cited, real, fits):
    assert verify._fits_initials(cited, (real,)) is fits


def test_a_reply_that_points_out_a_fake_case():
    """The citation is fabricated, and the brief that quotes it says so: it is not this brief's mistake."""
    fake = "Ravensworth v. Quintrell Constr. Co., 347 U.S. 483 (1954)"
    told, = service.check_text(f"Plaintiff relies on {fake}, a case that does not exist.")["citations"]
    assert told["verdict"] == "FABRICATED" and told["brief_says_so"]
    assert "brief_says_so" not in service.check_text(f"Plaintiff relies on {fake}.")["citations"][0]


@pytest.mark.parametrize("number, swapped", [(341, {431, 314}), (693, {963, 639}), (55, set())])
def test_two_digits_the_other_way_round(number, swapped):
    assert verify._swapped(number) == swapped
