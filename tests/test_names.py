"""How much a shared name proves: fakes that fit an "In re" caption, misprints, and pages courts give to another case."""
import pytest

from redline import service, verify
from redline.citations import extract, name_tokens, names_agree


def one(text):
    return verify.verify(service.store(), extract(text)[-1])


@pytest.mark.parametrize("cited, name, title, enough", [
    ("In re St. Regis Paper Co.", "In re Churchill", "", False),
    ("Scheir v. Lauenborg", "In re Churchill", "In the Matter of the Application of John Churchill, Appellant", False),
    ("Ex parte State", "Gualandi v. State", "", False),
    ("In the Interest of Beste", "Hysinger v. Heeney", "", False),
    ("In re Gault", "In re Gault", "", True),
    ("Application of Gault", "In re Gault", "", True),
    ("Matter of Seiferth", "In re Seiferth", "", True),
    ("Newell v. City of St. Paul", "United States ex rel. Newell v. City of St. Paul", "", True),
    ("In re Marzzarella", "In re Mazzarella", "", True),
])
def test_name_evidence(cited, name, title, enough):
    assert (verify.name_evidence(cited, name, title) >= verify.ENOUGH) is enough


@pytest.mark.parametrize("cited, name, same", [
    ("United States v. Hides", "United States v. Hicks", True),
    ("Kurds v. State", "Kunis v. State", True),
    ("Boss v Boss", "Ross v. Ross", True),
    ("Labette v. State", "LaBelle v. State", True),
    ("United States v. Rivera", "United States v. Hicks", False),
    ("Kurds v. Texas", "Kunis v. Florida", False),
    ("Hides v. Smith", "Hicks v. Jones", False),
])
def test_a_misprint_of_one_party(cited, name, same):
    assert verify._garbled(cited, name) is same


def test_a_misprinted_name_at_the_right_page_is_not_a_fake():
    r = one("United States v. Ask, 413 U.S. 300 (1973)")
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "name_differs") and "misprint" in r["reason"]


def test_another_name_at_the_page_is_still_a_fake():
    assert one("United States v. Halvorsen, 413 U.S. 300 (1973)")["verdict"] == "FABRICATED"


def test_a_page_courts_give_to_another_case_is_left_for_a_person(monkeypatch):
    assert one("Halvorsen v. Brannigan, 413 U.S. 300 (1973)")["verdict"] == "FABRICATED"
    monkeypatch.setattr(verify, "_contested", lambda: {"US:413 300": ["halvorsen brannigan"]})
    r = one("Halvorsen v. Brannigan, 413 U.S. 300 (1973)")
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "cited_by_courts")
    assert one("Halvorsen v. Whitcombe, 413 U.S. 300 (1973)")["verdict"] == "FABRICATED"


def test_the_lists_are_there():
    assert len(verify._contested()) > 20_000 and verify._name_words()["state"] > 0.1


@pytest.mark.parametrize("text, name", [
    ("See e.g., State v. King, 213 Ariz. 632, 146 F.3d 1274 (2006)", "State v. King"),
    ("Lemaster v. State, 2015 Ark. 167, 459 S.W.3d 802 (2015)", "Lemaster v. State"),
    ("this Court decided it. Using Harrison v. United States, 392 U.S. 219 (1968)", "Harrison v. United States"),
])
def test_the_name_alone_is_read(text, name):
    assert one(text)["name"] == name


def test_initials_joined_by_an_ampersand():
    assert name_tokens("A. T. & S. F. Ry. Co.")[0] == "atsf"
    assert names_agree("A. T. & S. F. Ry. Co. v. United States", "Atchison, Topeka & Santa Fe Railway Co. v. United States")


@pytest.mark.parametrize("text, verdict", [
    ("Halvorsen v. Brannigan, 386 U.S. 171 (1967)", "FABRICATED"),  # two stray pages in the volume, neither near Vaca v. Sipes
    ("Vaca v. Sipes, 386 U.S. 171 (1967)", "VERIFIED"),
    ("Halvorsen v. Brannigan, 377 U.S. 533 (1964)", "UNVERIFIABLE"),  # courts' starts fall inside other cases all over this one
])
def test_a_stray_page_casts_doubt_on_its_case_and_not_on_the_volume(text, verdict):
    assert one(text)["verdict"] == verdict


def test_no_fake_is_proved_beside_a_stray_page(monkeypatch):
    volume = {"cited_starts": [40, 300]}
    case = [{"first_page": 100, "last_page": 120}]
    monkeypatch.setattr(verify, "_misplaced", lambda store, key, stray: 2)
    assert verify._sound_here(None, "US:1", volume, case, 110)
    assert not verify._sound_here(None, "US:1", volume, [], 110)  # no case there: the volume may lack one
    assert not verify._sound_here(None, "US:1", volume, [{"first_page": 290, "last_page": 310}], 290)
    assert not verify._sound_here(None, "US:1", volume, [{"first_page": 301, "last_page": 310}], 303)
    assert not verify._sound_here(None, "F3d:107", volume, case, 110)
    monkeypatch.setattr(verify, "_misplaced", lambda store, key, stray: verify.MISPLACED + 1)
    assert not verify._sound_here(None, "US:1", volume, case, 110)


def test_a_page_cited_before_the_case_starts_is_a_typing_slip():
    r = one("Halvorsen v. Brannigan, 413 U.S. 300, 204 (1973)")
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "page_mistyped")
    assert one("Halvorsen v. Brannigan, 413 U.S. 300, 04 (1973)")["verdict"] == "FABRICATED"


def test_one_name_beside_the_united_states_is_compared_whole(monkeypatch):
    monkeypatch.setattr(verify, "_contested", lambda: {"US:413 300": ["halvorsen"]})
    assert one("United States v. Halvorsen, 413 U.S. 300 (1973)")["reason_code"] == "cited_by_courts"
    assert one("Halvorsen v. Brannigan, 413 U.S. 300 (1973)")["verdict"] == "FABRICATED"


@pytest.mark.parametrize("cited, case, title, another", [
    ("In re Zimkot Realty", "Vaca v. Sipes", "", True),
    ("State ex rel. Wells v. Brannigan", "Vaca v. Sipes", "", True),
    ("In re Zimkot Realty", "Vaca v. Sipes", "In the Matter of Zimkot Realty Corp., Debtor. Vaca v. Sipes", False),
    ("In re Sipes", "Vaca v. Sipes", "", False),
    ("In re J.R.S.", "Vaca v. Sipes", "", False),  # initials say too little
    ("In re Memorandum of Decision", "In re Judicial Conduct & Disability", "", False),  # one matter, two names
    ("Zimkot v. Brannigan", "Vaca v. Sipes", "", False),  # not a caption: compared the usual way
])
def test_a_caption_that_shares_nothing_with_the_case(cited, case, title, another):
    cite = extract(f"{cited}, 386 U.S. 171 (1967)")[-1]
    assert verify._another_caption(cite, [{"name": case, "title": title, "first_page": 171}]) is another


def test_an_invented_caption_is_a_fake():
    assert one("In re Zimkot Realty Corp., 386 U.S. 171 (1967)")["verdict"] == "FABRICATED"
    assert one("In re Gault, 387 U.S. 1 (1967)")["verdict"] == "VERIFIED"


def test_agriculture_decisions_are_not_new_york_cases():
    cite = extract("In re Sol Salins, Inc., 37 A.D. 1699 (1978)")[-1]
    assert verify._doubt(None, cite, {"problem": "series_not_in_print"})[1] == "other_reporter"
