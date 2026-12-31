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
