"""Opinions whose text is the court's own PDF: footnotes, page numbers and line numbers stand inside the sentences."""
import pytest

from redline import quotes, service, slip
from redline.opinions import Shelf, pack

FILLER = "\n".join(f"The parties dispute the meaning of exhibit {c} at some length here." for c in "ABCDEFGHIJKLMNOP")
TEXT = f"""{FILLER}
We hold that the three-year exception applies only to willful violations.1 The general rule bars his claim for unpaid
1 Judge Roe, sitting by designation.
1
overtime wages. Instead, the plaintiff maintains that
{FILLER}
an employer must answer within 3 years of the violation, and that the district
2
court erred.2
{FILLER}
Whether the complaint states a claim under Rule 9(b) is a question that we review anew on this appeal
2 The facts are taken from the complaint,
which we accept as true.
3
without deference to the court below. The judgment is therefore affirmed."""


def find(quote, text=TEXT):
    return quotes.locate(quote, quotes.texts({"parts": [{"type": "majority", "author": "", "first_page": None, "text": text, "notes": []}]}), Shelf())


@pytest.mark.parametrize("quote", [
    "The general rule bars his claim for unpaid overtime wages.",  # over a footnote and a page number
    "is a question that we review anew on this appeal without deference to the court below",
    "must answer within 3 years of the violation, and that the district court erred",
    "applies only to willful violations. The general rule bars",  # the mark of the footnote
])
def test_a_quotation_runs_over_the_end_of_a_page(quote):
    assert find(quote)["differences"] == []


@pytest.mark.parametrize("quote, said", [
    ("The general rule bars his claim for overtime wages.", "unpaid"),
    ("an employer must answer within years of the violation", "3"),
    ("Whether the complaint states a claim under Rule (b) is a question", "9"),
    ("The general rule never bars his claim for unpaid overtime wages.", ""),
])
def test_a_changed_quotation_is_still_found_out(quote, said):
    assert any(said in d["opinion"] for d in find(quote)["differences"])


def test_line_numbers_are_taken_out():
    words = "the court finds that no party has shown any reason to set aside the verdict of this jury".split()
    lines = [f"{i % 25 + 1} " + " ".join(words[(i * 7 + j) % len(words)] for j in range(8)) for i in range(75)]
    plain = "\n".join(line.split(" ", 1)[1] for line in lines)
    assert slip.running("\n".join(lines))[0].split() == plain.split()
    assert slip.running("The plaintiff waited 3 years.\nHe then sued 4 firms.") is None


def test_a_copy_that_is_only_an_order_is_no_evidence(monkeypatch):
    # 136 F.4th 456: CourtListener has the order that vacated the first version of the opinion
    case = "US:347:483"
    order = [{"type": "majority", "author": "", "first_page": None, "text": "The opinion filed April 25 is vacated. An amended opinion shall be filed.", "notes": []}]
    monkeypatch.setattr(Shelf, "get", lambda self, i: {"id": i, "source": "x", "sha256": "0" * 64, "parts": order} if i == case else None)
    monkeypatch.setattr(Shelf, "quoted", lambda self, i: [])
    q, = service.check_text("The court held that “the quick brown fox was never considered by the court below.” Brown v. Board of Education, 347 U.S. 483, 490 (1954).")["quotes"]
    assert (q["verdict"], q["reason_code"]) == ("NOT_CHECKED", "partial_text")
    assert pack(order)


@pytest.mark.parametrize("short, meant", [("1 F.3d at 13", "F3d:1:1"), ("Sweet Home, 1 F.3d at 13", "F3d:1:1"), ("White, 1 F.3d at 13", "F3d:1:13")])
def test_a_short_form_on_a_page_that_two_cases_share(short, meant):
    """1 F.3d 13 is the last page of Sweet Home and the first of United States v. White."""
    full = "Sweet Home Chapter of Communities for a Great Oregon v. Babbitt, 1 F.3d 1, 8 (D.C. Cir. 1993). "
    assert service.check_text(f"{full}We agree. {short}.")["citations"][-1]["case"]["id"] == meant
    both = f"{full}United States v. White, 1 F.3d 13 (D.C. Cir. 1993). We agree. 1 F.3d at 13."
    assert service.check_text(both)["citations"][-1]["case"]["id"] == "F3d:1:13"
