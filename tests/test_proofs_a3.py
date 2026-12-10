"""Unit tests for A3 name rules in redline/citations.py built from real F.2d examples."""
import pytest

from redline import service
from redline.citations import extract, names_agree


@pytest.mark.parametrize("cited, actual", [
    # 1. Court inside the name
    ("United States v. Gardner, 7 Cir., 1965", "United States v. Gardner"),
    ("Smith v. United States, 5 Cir. 1960", "Smith v. United States"),
    ("Miller v. United States, Ct.Cl.", "Miller v. United States"),
    ("Grand Rapids Refrigerator Co. v. Stevens, C.C.A.", "Grand Rapids Refrigerator Co. v. Stevens"),
    ("United States v. Baker, D.C.Cir.", "United States v. Baker"),
    ("United States v. Hill, 8 Cir., 1933", "United States v. Hill"),
    ("United States v. Hill, D.Conn.", "United States v. Hill"),
    ("United States v. Reeves, C.C.W.D.Tex.1889", "United States v. Reeves"),
    # 2. Spacing in names
    ("Van Buskirk v. United States", "VanBuskirk v. United States"),
    ("VanBuskirk v. United States", "Van Buskirk v. United States"),
    ("United States v. DeWitt", "United States v. De Witt"),
    ("United States v. De Witt", "United States v. DeWitt"),
    ("DeFilippis v. United States", "De Filippis v. United States"),
    # 3. Junk before the name
    ("I. B. Interpretation of the Guideline In United States v. Martinez", "United States v. Martinez"),
    ("Court in Lee v. United States, 5 Cir.", "Lee v. United States"),
    ("Compare Smith v. United States, 5 Cir. 1960", "Smith v. United States"),
    ("The court held otherwise. See United States v. Williams, 8 Cir. 1973", "United States v. Williams"),
])
def test_a3_names_agree(cited, actual):
    # Include common-word pressure so extra junk/court words cannot ride along unnoticed.
    common = frozenset({"gardner", "smith", "miller", "stevens", "baker", "hill", "reeves",
                        "martinez", "lee", "williams"})
    assert names_agree(cited, actual, common)


def test_a3_extract_strips_court_and_junk():
    txt1 = "The majority cites United States v. Gardner, 7 Cir., 1965, 347 F.2d 405."
    assert extract(txt1)[0]["name"] == "United States v. Gardner"

    txt2 = "defendant cites Miller v. United States, Ct.Cl., 331 F.2d 854."
    assert extract(txt2)[0]["name"] == "Miller v. United States"

    txt3 = "criminal history should have been category I. B. Interpretation of the Guideline In United States v. Martinez, 905 F.2d 251 (9th Cir.1990)."
    assert extract(txt3)[0]["name"] == "United States v. Martinez"

    txt4 = "Lee v. United States, 5 Cir., 91 F.2d 326, 330-331. . The charge on insanity in this case, copied as appendix A, 229 F.2d 608, et seq."
    cites4 = extract(txt4)
    assert cites4[1]["text"] == "229 F.2d 608"
    assert cites4[1]["name"] == ""


def test_a3_names_disagree_still_rejects_wrong_case():
    common = frozenset({"smith", "jones", "hill"})
    assert not names_agree("Smith v. Jones, 5 Cir. 1960", "United States v. Hill", common)
    assert not names_agree("Varghese v. China Southern Airlines", "J.D. v. Azar", common)


def test_a3_short_at_cite_with_unclear_antecedent_stays_unverifiable():
    # Rule 4: short 'at' cites stay UNVERIFIABLE when the antecedent is unclear.
    c = service.check_text("the claimed apparatus. Fowler, 344 F.3d at 1211.")["citations"][0]
    assert c["verdict"] == "UNVERIFIABLE"
