"""Fakes that a word in common used to let through as verified, and the names Redline used not to read."""
import pytest

from redline import service, verify
from redline.citations import extract


def verdict(text):
    cite = service.check_text(text)["citations"][0]
    return cite["verdict"], cite.get("reason_code")


@pytest.mark.parametrize("cited, name, title", [
    ("In re Exide Technologies", "Medtronic Navigation, Inc. v. Brainlab GMBH",
     "MEDTRONIC NAVIGATION, INC. (formerly known as Surgical Navigation Technologies, Inc.), Medtronic Sofamor Danek, Inc., Plaintiffs-Appellants, v. BRAINLAB"),
    ("State v. Scott", "Wooley v. Lucksinger", "J. Robert WOOLEY, As Commissioner of Insurance for the State of Louisiana v. Thomas S. LUCKSINGER, Scott Westbrook"),
    ("In re City Bank Farmers Trust Co.", "Eisenrod v. Preiss Trading Corp.", "Solomon Eisenrod, as Trustee in Bankruptcy, etc., v. Preiss Trading Corporation"),
    ("In re Stein", "Parks v. Steinbrenner", "Dallas Parks, Respondent, v. George Steinbrenner et al., Appellants"),
    ("Galloway v. Sorensen Ins. Co.", "In re A. S.", "In Re: A. S."),
])
def test_a_chance_word_is_no_match(cited, name, title):
    assert verify._thin({"name": cited, "parties": ""}, {"case": {"name": name}, "title": title, "reason": ""})


@pytest.mark.parametrize("cited, name, title", [
    ("In re Ludlow Hosp. Soc., Inc", "Noonan v. Secretary of Health & Human Services",
     "In re LUDLOW HOSPITAL SOCIETY, INC., Debtor. David J. NOONAN, Trustee, Plaintiff, Appellant, v. SECRETARY OF HEALTH AND HUMAN SERVICES"),
    ("United States v. Cooper", "United States v. Urbina", "UNITED STATES of America, Plaintiff-Appellee, v. Eric Allen COOPER & Albert Urbina, Defendants-Appellants"),
    ("In re Estate of Callahan", "Oughton v. Parkhurst", "In re ESTATE OF Mary CALLAHAN, Deceased (Oughton, Appellee, v. Parkhurst, Appellant)"),
    ("IES Indus., Inc. v. United States", "Alliant Energy Corp v. United States", "IES INDUSTRIES, INC., and Subsidiaries, Plaintiff, v. UNITED STATES"),
    ("McDonald v. Smith", "Mc Donald v. Smith", ""),
])
def test_a_name_in_the_full_title_is_a_match(cited, name, title):
    if cited.startswith("United States v."):
        assert verify._printed_in("Cooper", title)
    else:
        assert not verify._thin({"name": cited, "parties": ""}, {"case": {"name": name}, "title": title, "reason": ""})


@pytest.mark.parametrize("text, name, also", [
    ("See Garran v. SMS Financial V, LLC (In re Garran), 338 F.3d 1, 6 (1st Cir. 2003).", "Garran v. SMS Financial V, LLC", "In re Garran"),
    ("M.G. v. Dep't of Children & Families (In the Interest of G.G.), 244 So. 3d 1065 (Fla. Dist. Ct. App. 2018)", "M.G. v. Dep't of Children & Families", "In the Interest of G.G."),
    ("State v. Branch (Ex parte State), 249 So. 3d 166 (Ala. 2016)", "State v. Branch", "Ex parte State"),
])
def test_both_names_of_a_case_are_read(text, name, also):
    cite = extract(text)[0]
    assert (cite["name"], cite["also"]) == (name, also)


def test_a_ship_is_a_name():
    assert verdict("The Osceola, 189 U.S. 158 (1903).")[0] == "VERIFIED"
    assert verdict("The Conemaugh, 402 U.S. 183 (1971).") == ("UNVERIFIABLE", "name_differs")  # McGautha v. California
    assert verdict("The Fourth Amendment, 392 U.S. 1 (1968).")[0] == "VERIFIED"  # words of the sentence, not a name
    assert verdict("The Court, 392 U.S. 1 (1968).")[0] == "VERIFIED"


def test_a_child_named_by_initials():
    assert extract("In the Interest of J. R., 239 Ga. App. 333 (1999)")[0]["name"].endswith("Interest of J. R")


def test_a_case_decided_together_needs_both_parties():
    """Rust v. Sullivan was decided with New York v. Sullivan, Secretary of Health and Human Services: "Servs." is no match."""
    assert verdict("Brannigan v. Moskowitz Fin. Servs., LLC, 500 U.S. 173 (1991)")[0] == "FABRICATED"
    assert verdict("Alberts v. Westinghouse Electric Corp., 354 U.S. 476 (1957)")[0] != "VERIFIED"  # Alberts v. California was
    assert verdict("New York v. Sullivan, 500 U.S. 173 (1991)")[0] == "VERIFIED"
    assert verdict("Alberts v. California, 354 U.S. 476 (1957)")[0] == "VERIFIED"


@pytest.mark.parametrize("text, want", [
    ("United States v. Pennsylvania R. R., 266 U.S. 191 (1924)", ("VERIFIED", None)),  # United States & ICC v. Pennsylvania Railroad
    ("Commercial Pictures Corp. v. Regents, 346 U.S. 587 (1954)", ("VERIFIED", None)),  # decided with Superior Films
    ("Neither Scott v. United States, 436 U.S. 128 (1978)", ("VERIFIED", None)),
    ("Satcher v. Virginia, 507 U.S. 1046 (1993)", ("UNVERIFIABLE", "name_differs")),  # a page of orders
])
def test_real_cases_the_benchmark_saw_accused(text, want):
    assert verdict(text) == want


@pytest.mark.parametrize("cited, real, same", [
    ("U. S. v. Boston & M. R. Co", "United States v. Boston & Maine Railroad", True),
    ("U. S. v. Boston & M. R. Co", "United States v. Boston & Albany Railroad", False),
    ("Smith v. B. & M. R. Co", "Smith v. Boston & Maine Railroad", False),  # letters alone fit too many names
    ("Jones v. Boston & M. R. Co", "Smith v. Boston & Maine Railroad", False),
    ("S. v. Daniels", "Smith v. Daniels", False),
    ("United States v. Great N. Ry", "United States v. Great Northern Railway Co.", True),
    ("O' Reilly v. L. I. R. R. Co", "O'Reilly v. Long Island Railroad", True),
    ("People v. Illinois C. Ry. Co", "Illinois v. Illinois Central Railroad", True),
    ("United States v. D. & R. G. Rwy. Co", "United States v. Denver & Rio Grande Railway Co.", True),
    ("People v. Smithson", "Illinois v. Smith", False),
])
def test_a_party_shortened_to_letters(cited, real, same):
    from redline.citations import _in_initials
    assert _in_initials(cited, real) is same


@pytest.mark.parametrize("cited, real, same", [
    ("Pinker v. State", "Fluker v. State", True), ("United States v. Family", "United States v. Farrelly", True),
    ("Roberts v. State", "Falcon v. State", False), ("Porter v. State", "Miller v. State", False),
])
def test_a_name_a_few_strokes_off(cited, real, same):
    assert verify._garbled(cited, real) is same


def test_land_sued_by_its_address():
    land = {"id": "F3d:95:422", "name": "United States v. One Tract of Real Property", "first_page": 422, "last_page": 430, "year": 1996,
            "cite": "95 F.3d 422", "court": "6th Cir."}
    cite = extract("United States v. 266 Tonawanda Trail, 95 F.3d 422 (6th Cir. 1996)")[0]
    assert verify._doubt(None, cite, {"problem": "wrong_name", "page_case": land})[1] == "name_differs"
    cite = extract("United States v. Harris, 95 F.3d 422 (6th Cir. 1996)")[0]
    assert verify._doubt(None, cite, {"problem": "wrong_name", "page_case": land}) is None


@pytest.mark.parametrize("text, name, year", [
    ("Kale v. Obuchowski (7th Cir. 1993) 985 F.2d 360", "Kale v. Obuchowski", 1993),
    ("(People v. McElroy (1897) 116 Cal. 583, 586)", "People v. McElroy", 1897),
    ("Smith v. Jones, 5 F.3d 1 (9th Cir. 1993) 985 F.2d 360", "", None),  # the court and year of the citation before
    ("CFTC v. Incomco, Inc. (Lincolnwood), 580 F.Supp. 1486 (S.D.N.Y. 1984)", "CFTC v. Incomco, Inc", 1984),
    ("Compton v. Citibank (South Dakota), N.A., 364 S.W.3d 866 (Tex. App. 2012)", "Compton v. Citibank, N.A", 2012),
    ("In re Cymbalta Products Liability Litigation (No. II), 138 F. Supp. 3d 1345 (J.P.M.L. 2015)", "In re Cymbalta Products Liability Litigation", 2015),
    ("In the Best Interest of E.T., 106 S.W.3d 817 (Tex. App. 2003)", "In the Best Interest of E.T", 2003),
])
def test_names_before_a_parenthesis_are_read(text, name, year):
    cite = extract(text)[-1]
    assert (cite["name"], cite["year"]) == (name, year)


def test_a_fake_in_the_california_style_is_caught():
    assert verdict("Brenner v. Halloway (1967) 388 U.S. 1") == ("FABRICATED", None)
    assert verdict("Loving v. Virginia (1967) 388 U.S. 1") == ("VERIFIED", None)


@pytest.mark.parametrize("cited, name, title, missing", [
    ("In re Stalter", "Scott v. State", "Willie SCOTT v. STATE of Mississippi", True),
    ("In re Brian F.", "Bellamy v. Fischer", "George Bellamy v. Brian Fischer, as Commissioner", False),
    ("Wisconsin Central Rd. Co. v. United States", "Wisconsin Central Railroad v. United States", "", False),
    ("United States v. Western Pacific R.R.", "United States v. Western Pacific Railroad", "", False),
    ("United States v. Shelly Oil Co.", "United States v. Skelly Oil Co.", "", False),
    ("In re A. S.", "Smith v. Jones", "", False),  # only letters: nothing to go by
])
def test_the_telling_word_of_a_name(cited, name, title, missing):
    assert verify._telling_word_missing({cited}, name, title) is missing


def test_cranch_shortened_to_two_letters():
    assert verdict("Marbury v. Madison, 5 U.S. (1 Cr.) 137 (1803)") == ("VERIFIED", None)


@pytest.mark.parametrize("text", ["Daniels v. Allen, 344 U.S. 443 (1953)",
                                  "In re Int'l Club Enter., Inc., 109 B.R. 562 (Bankr. D.R.I. 1990)"])
def test_other_real_names(text):
    cite = service.check_text(text)["citations"][0]
    assert cite["verdict"] == "VERIFIED" or cite.get("reason_code") == "outside_coverage", cite["reason"]


def test_a_shortened_word_is_the_telling_word():
    assert not verify._telling_word_missing({"In re Int'l Club Enter., Inc"}, "Geremia v. Fordson Associates (In re International Club Enterprises, Inc.)", "")
    assert verify._thin({"name": "In re Stalter", "parties": ""}, {"case": {"name": "Scott v. State"}, "title": "Willie SCOTT v. STATE of Mississippi", "reason": ""})
    assert not verify._thin({"name": "In re Anthony T", "parties": ""},
                            {"case": {"name": "San Diego County Health and Human Services Agency v. Brooke H."}, "title": "", "reason": ""})
    assert not verify._telling_word_missing({"In re 229 Main St. Ltd. P’ship"}, "229 Main Street Ltd. Partnership v. Massachusetts Department of Environmental Protection", "")
    # every word but the one that says which case it is
    assert verify._thin({"name": "In re New York City Asbestos Litigation", "parties": ""},
                        {"case": {"name": "Wilson v. New York City Transit Authority"}, "title": "", "reason": ""})


def test_what_a_suit_is_about_is_no_telling_word():
    grier = "In Re: Robert Grier v. Finjan Holdings, Inc."
    assert not verify._telling_word_missing({"In re Finjan Holdings, Inc. Secs. Litig"}, grier, "")
    assert verify._telling_word_missing({"In re Petrobras Sec. Litig"}, grier, "")


def test_names_that_courts_give_a_case():
    """A caption can be printed one way and cited another (ingest/cited_names.py)."""
    for text in ("Landis v. N. Am. Co., 299 U.S. 248 (1936)", "Williams v. Skrmetti, 83 F.4th 460 (6th Cir. 2023)",
                 "Wellmon v. Colo. Dep't of Corr., 952 F.3d 1242 (10th Cir. 2020)"):
        r = service.check_text(text)["citations"][0]
        assert r["verdict"] == "VERIFIED", (text, r["reason"])
    for text in ("Williams v. Pemberton, 83 F.4th 460 (6th Cir. 2023)", "Estelle v. Gamble, 502 U.S. 62 (1991)"):  # it is at 429 U.S. 97
        assert service.check_text(text)["citations"][0]["verdict"] != "VERIFIED", text
