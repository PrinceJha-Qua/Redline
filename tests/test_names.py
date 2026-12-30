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
