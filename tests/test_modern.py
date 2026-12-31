"""Volumes added from CourtListener: how citations are read, how maps are built, and what they may prove."""
import gzip
import json
import shutil

import pytest

from ingest import extend_store
from ingest.attest import about_fakes, citations
from ingest.courtlistener import star_pages, to_text
from ingest.modern_maps import consensus
from redline import service
from redline.store import Store
from redline.verify import check, coverage, listed_volumes, page_map

from .test_small_store import small_store  # noqa: F401


# ---- reading what courts cite -------------------------------------------------------------------------

def test_a_citation_is_read_with_its_name_court_year_and_pins():
    text = ("See Brown v. Acme Corp., 553 F.\n   Supp. 3d 101, 105, 107–08 & n.4 (S.D.N.Y. 2021). Later, Brown, 553 F. Supp. 3d "
            "at 130. Also Smith v. Jones, 45 Cal. App. 5th 12, 258 Cal. Rptr. 3d 100 (2020).")
    assert list(citations(text)) == [
        ("F. Supp. 3d", 553, 101, "Brown v. Acme Corp", "S.D.N.Y.", "2021", [105, 107, 130]),
        ("Cal. App. 5th", 45, 12, "Smith v. Jones", "", "2020", []),
        ("Cal. Rptr. 3d", 258, 100, "Smith v. Jones", "", "2020", [])]


def test_a_year_is_not_taken_from_the_next_case():
    first = next(iter(citations("Foo v. Bar, 10 F.4th 200; Baz v. Qux, 11 F.4th 300 (2d Cir. 2021).")))
    assert first[:6] == ("F.4th", 10, 200, "Foo v. Bar", "", "")


@pytest.mark.parametrize("text, expected", [
    ("Counsel admitted using ChatGPT.", True),
    ("The brief relied on several non-existent legal authorities.", True),
    ("The Court was unable to locate the cited case.", True),
    ("The case does not exist.", True),
    ("Defendant fabricated evidence. The motion is denied.", False),
    ("The parties do not dispute that a contract exists.", False),
])
def test_opinions_about_invented_citations_are_recognised(text, expected):
    assert about_fakes(text) is expected


def test_page_numbers_inside_an_opinion():
    marked = ('<p>a <span class="star-pagination" label="142" citation-index="1">*142</span> b '
              '<span citation-index="2" class="star-pagination" label="9"> \n *9 </span></p><page-number label="150">*150</page-number>')
    assert star_pages(marked) == {"1": [142, 150], "2": [9, 9]}
    assert "142" not in to_text(marked)


def _cites(*rows):
    return [(name, court, year, tuple(pins), str(i)) for i, (name, court, year, pins) in enumerate(rows)]


def test_consensus_counts_opinions_and_courts_that_agree():
    cites = _cites(("Brown v. Acme Corp", "S.D.N.Y.", "2021", [105]), ("Brown v. Acme Corporation", "S.D.N.Y.", "2021", [130]),
                   ("Brown v. Acme", "", "", []), ("Zelnick v. Porter", "D. Mass.", "2020", []))
    a = consensus(cites, {"0": "nysd", "1": "nysd", "2": "cand", "3": "mad"}, {"0": "77", "1": "77", "2": "80"})
    assert a["lawsuits"] == 2  # two of the three opinions belong to one case
    assert (a["opinions"], a["courts"], a["year"], a["court"], a["share"]) == (3, 2, 2021, "S.D.N.Y.", 0.75)
    assert sorted(a["pins"]) == [105, 130]


# ---- the finished store --------------------------------------------------------------------------------

VOLUME = {"vol": 12, "cited_starts": [340], "conflicts": 0,
          "starts": [100, 200, 300], "ends": [200, 300, 310], "sure": [140, 200, 310],
          "names": ["Kestrel Holdings v. Marlowe", "Quigley v. Overbrook Township", "Tamsin Freight v. Dunmore"],
          "titles": ["Kestrel Holdings LLC v. Ada Marlowe", "", ""], "courts": ["2d Cir.", "2d Cir.", "9th Cir."],
          "years": [2021, 2021, 2021], "dates": ["2021-08-01", "", "2021-08-09"], "clusters": [501, 0, 503],
          "attested": [4, 6, 0]}


@pytest.fixture(scope="module")
def modern_store(small_store, tmp_path_factory):  # noqa: F811
    """The store of test_small_store.py, extended with one F.4th volume and one it already has."""
    base = tmp_path_factory.mktemp("modern")
    maps, path = base / "maps", base / "store.sqlite"
    maps.mkdir()
    shutil.copy(small_store.path, path)

    def write(prefix, abbr, volumes, relies):
        body = {"release": "2026-09-30", "prefix": prefix, "abbr": abbr, "name": abbr, "courts": {"2d Cir.": "Second Circuit"},
                "volumes": volumes, "relies": relies, "parallel": {}}
        (maps / f"{prefix}.json.gz").write_bytes(gzip.compress(json.dumps(body).encode()))
    write("F4th", "F.4th", [VOLUME], {})
    write("F2d", "F.2d", [dict(VOLUME, vol=200), dict(VOLUME, vol=250, years=[1957] * 3)], {"501": [["US:100:1", 4]]})
    proves, load = extend_store.PROVES_MODERN, extend_store.load
    extend_store.PROVES_MODERN = {"F4th"}
    extend_store.load = lambda: [{"eyecite": "F. Supp.", "prefix": "FSupp", "proves": True}]
    try:
        extend_store.extend(path, maps)
    finally:
        extend_store.PROVES_MODERN, extend_store.load = proves, load
    s = Store(path)
    yield s
    s.close()


def one(store, text):
    (c,) = check(store, text)["citations"]
    return c


def test_a_case_from_courtlistener_is_verified_with_its_cluster(modern_store):
    c = one(modern_store, "Kestrel Holdings v. Marlowe, 12 F.4th 100, 120 (2d Cir. 2021).")
    assert c["verdict"] == "VERIFIED" and c["case"]["cluster"] == 501 and "attested" not in c["case"] and not c["warnings"]


def test_a_new_case_resting_on_an_overruled_one_gets_a_caution(modern_store):
    c = one(modern_store, "Kestrel Holdings v. Marlowe, 250 F.2d 100 (2d Cir. 1957).")
    assert c["status"] == "caution" and c["stands_on"][0]["case"]["id"] == "US:100:1"


def test_a_case_known_from_citations_alone_says_so(modern_store):
    c = one(modern_store, "Quigley v. Overbrook Township, 12 F.4th 200 (2d Cir. 2021).")
    assert c["verdict"] == "VERIFIED" and c["case"]["attested"] == 6 and "cluster" not in c["case"]
    assert "6 later opinions" in c["reason"]


def test_a_page_a_case_certainly_covers_proves_a_fake(modern_store):
    c = one(modern_store, "Varghese v. China Southern Airlines, 12 F.4th 120 (2d Cir. 2021).")
    assert c["verdict"] == "FABRICATED" and "at least to page 140" in c["reason"]
    assert c["page_case"]["sure_last"] == 140


def test_one_shared_party_does_not_stretch_a_case_past_its_known_pages(modern_store):
    c = one(modern_store, "Marlowe v. Overbrook Township, 12 F.4th 260 (2d Cir. 2021).")
    assert c["verdict"] == "UNVERIFIABLE", c["reason"]


@pytest.mark.parametrize("page", [140, 170, 199, 250, 310, 330, 900])
def test_a_page_no_case_is_sure_to_cover_proves_nothing(modern_store, page):
    c = one(modern_store, f"Varghese v. China Southern Airlines, 12 F.4th {page} (2d Cir. 2021).")
    assert c["verdict"] == "UNVERIFIABLE", c["reason"]


def test_a_page_courts_cite_as_a_start_proves_nothing(modern_store):
    c = one(modern_store, "Varghese v. China Southern Airlines, 12 F.4th 340 (9th Cir. 2021).")
    assert c["verdict"] == "UNVERIFIABLE" and "Courts cite a case starting on page 340" in c["reason"]


def test_another_name_on_a_first_page_is_a_fake(modern_store):
    c = one(modern_store, "Varghese v. China Southern Airlines, 12 F.4th 100 (9th Cir. 2021).")
    assert c["verdict"] == "FABRICATED" and c["problem"] == "wrong_name"


def test_a_pin_past_the_known_pages_is_not_a_warning_until_the_next_case(modern_store):
    assert not one(modern_store, "Kestrel Holdings v. Marlowe, 12 F.4th 100, 180 (2d Cir. 2021).")["warnings"]
    assert one(modern_store, "Kestrel Holdings v. Marlowe, 12 F.4th 100, 220 (2d Cir. 2021).")["warnings"]
    assert not one(modern_store, "Tamsin Freight v. Dunmore, 12 F.4th 300, 390 (9th Cir. 2021).")["warnings"]


def test_a_reporter_without_a_clean_run_never_proves_a_fake(modern_store):
    c = one(modern_store, "Varghese v. China Southern Airlines, 250 F.2d 100 (2d Cir. 1957).")
    assert c["verdict"] != "FABRICATED"


def test_volumes_the_store_already_had_are_left_alone(modern_store):
    assert listed_volumes(modern_store) == {"F4th:12", "F2d:250"}
    assert one(modern_store, "Epsilon v. Zeta, 200 F.2d 10 (2d Cir. 1980).")["verdict"] == "VERIFIED"
    assert (coverage(modern_store)["F.2d"]["first_vol"], coverage(modern_store)["F.2d"]["last_vol"]) == (200, 250)


def test_a_volume_outside_the_store_says_which_side(modern_store):
    assert "from volume 200" in one(modern_store, "Foo v. Bar, 100 F.2d 5 (2d Cir. 1938).")["reason"]
    assert "after volume 12" in one(modern_store, "Foo v. Bar, 90 F.4th 5 (2d Cir. 2024).")["reason"]


def test_page_map_shows_the_neighbours(modern_store):
    m = page_map(modern_store, "F4th:12", 120)
    assert [c["id"] for c in m["on"]] == ["F4th:12:100"] and m["after"]["id"] == "F4th:12:200" and m["before"] is None


def test_an_extended_store_is_not_extended_twice(modern_store, tmp_path):
    with pytest.raises(SystemExit):
        extend_store.extend(modern_store.path, tmp_path)


def test_every_modern_reporter_that_proves_has_a_clean_run():
    from ingest.reporters_all import PROVES_MODERN
    from ingest.modern_maps import ROOT
    run = json.loads((ROOT / "bench" / "results" / "false_alarms_modern.json").read_text())["reporters"]
    for prefix in PROVES_MODERN:
        assert run[prefix]["redline_errors"] == 0 and run[prefix]["citations"] >= 1500, prefix


def test_the_store_in_git_checks_new_cases():
    c = service.check_text("Dobbs v. Jackson Women's Health Org., 597 U.S. 215 (2022).")["citations"][0]
    assert c["verdict"] == "VERIFIED" and c["case"]["cluster"] and "data ends" not in c["reason"]


def test_the_reporters_own_page_numbers_show_how_far_a_case_runs():
    from ingest.modern_maps import printed_reach
    assert printed_reach(850, [(851, 858), (12, 20)]) == 858
    assert printed_reach(850, [(900, 910)]) == 850  # another reporter's numbers


@pytest.mark.parametrize("text, page, pin", [
    ("Lomax v. Ortiz-Marquez, 140 S. Ct.  23 1721, 1723 (2020)", 1721, 1723),  # line 23 of pleading paper
    ("Roe v. Wade, 410 U.S. 113, 120 (1973)", 113, 120),
    ("Foo v. Bar, 12 U.S. 5, 9 L. Ed. 200 (1810)", 5, None),
    ("Adams v. California, 487 F.3d 1 || 684, 689 (9th Cir. 2007)", 684, 689),  # with the two bars of the margin
    ("Taylor v. Sturgell, 553 2 || U.S. 880, 891 (2008)", 880, 891),
    ("Bell Atl. Corp.\n9 || v. Twombly, 550 U.S.\n10 || 544 (2007)", 544, None),
    ("| Roe v. Wade | 410 U.S. 23 || 1973 |", 23, None),  # a table: the bars end the cell
])
def test_line_numbers_are_not_read_as_pages(text, page, pin):
    from redline.citations import extract
    c = extract(text)[0]
    assert (c["page"], c["pin"]) == (page, pin)


def test_a_bare_line_number_proves_nothing(modern_store):
    c = one(modern_store, "Varghese v. China Southern Airlines, 100 U.S.    4 after the ruling.")
    assert c["verdict"] == "UNVERIFIABLE"


def test_one_party_in_common_is_not_proof(modern_store):
    c = one(modern_store, "Marlowe v. Tax Commissioner, 12 F.4th 100 (2d Cir. 2021).")
    assert c["verdict"] != "FABRICATED"


def test_a_parallel_cite_to_another_case_is_not_verified():
    c = service.check_text("Varghese v. China Southern Airlines, 93 S. Ct. 705 (1973).")["citations"][0]
    assert c["verdict"] != "VERIFIED" and "Roe v. Wade" in c["reason"]


def test_a_case_name_loses_line_numbers_and_docket_numbers():
    from ingest.modern_maps import spelling
    assert spelling(["Sanchez v. County of 4 Sacramento"] * 3 + ["Sanchez v. County of Sacramento"]) == "Sanchez v. County of Sacramento"
    assert spelling(["26 Safer Chemicals v. EPA"] * 2 + ["Safer Chemicals v. EPA"]) == "Safer Chemicals v. EPA"
    assert spelling(["In re Pier 1 Imports, Inc"] * 3) == "In re Pier 1 Imports, Inc"
    assert spelling(["Commonwealth v. Williams, No. 89 MAL 2019"]) == "Commonwealth v. Williams"
    assert spelling(["Yoder v. Good Will Steam Fire Engine Co. No. 1"]) == "Yoder v. Good Will Steam Fire Engine Co. No. 1"


def test_volumes_that_were_never_printed_are_left_out():
    from ingest.modern_maps import last_volume
    assert last_volume([573, 574, 607, 608, 2020]) == 574
    assert last_volume(list(range(573, 609)) + [641, 2020, 5387]) == 608
    assert last_volume([311, 315, 323, 326, 329]) == 329


def test_a_volumes_year_comes_from_courtlistener_where_it_has_enough_cases():
    from ingest.modern_maps import typical_year
    assert typical_year(["2020", "2020", "2021"], [1991]) == 2020
    assert typical_year(["2017"], [2021, 2021, 2021]) == 2021
    assert typical_year([], []) is None


def test_the_court_of_a_case_is_one_its_reporter_prints():
    from ingest.modern_maps import court_of_case
    known = {"D.D.C.", "9th Cir.", "S.D. Tex.", "Tex. App.", "Ohio Ct. App."}
    assert court_of_case("US", "", "C.D. Cal. Oct.", known) == "U.S."
    assert court_of_case("FSupp3d", "D.C. Cir.", "", known) == "D.D.C."
    assert court_of_case("FSupp3d", "", "S.D. Tex. Mar. 3", known) == "S.D. Tex."
    assert court_of_case("FSupp3d", "", "9th Cir.", known) == ""
    assert court_of_case("F4th", "", "9th Cir.", known) == "9th Cir."
    assert court_of_case("SW3d", "", "Tex. App.-Houston [14th Dist.]", known) == "Tex. App."
    assert court_of_case("NE3d", "", "Oh. Ct. App. 8th Dist. Cuyahoga", known) == "Ohio Ct. App."


def test_a_mistyped_year_is_a_warning_when_the_case_is_on_the_page(modern_store):
    """Four of ten court slips in the F.4th trial were real citations with the wrong year: never call those fake."""
    c = one(modern_store, "Kestrel Holdings v. Marlowe, 12 F.4th 100 (2d Cir. 2011).")
    assert c["verdict"] == "VERIFIED" and any("2011" in w for w in c["warnings"])
    assert one(modern_store, "Brannigan v. Osterhaus, 12 F.4th 100 (2d Cir. 2011).")["problem"] == "series_not_in_print"


def test_appeals_decided_together_have_more_than_one_name():
    from redline.verify import _same_side, _same_time_and_place
    case = {"name": "United States v. Rivera", "year": 2022, "court": "2d Cir."}
    assert _same_side(["United States v. Garrett"], case) and _same_side(["U.S. v. Garrett"], case)
    assert not _same_side(["Garrett v. Marlowe"], case)
    assert _same_time_and_place({"year": 2022, "court": "2d Cir."}, case)
    assert not _same_time_and_place({"year": 2022, "court": "9th Cir."}, case)
    assert not _same_time_and_place({"year": 2019, "court": ""}, case)


@pytest.mark.parametrize("name, unclear", [
    ("Petrucelli v. Meriden, 197 Conn. App. 1, 231 A.3d 231, cert. denied, 335 Conn. 923", True),
    ("2018 OK CR 14, 422 P.3d 782, LEE v. STATE Discussed 2018 OK CR 33", True),
    ("United No. 23-3466 United States v. Cervenak Page 5 States", True),
    ("State v. Dolloff, 2012 ME 130, ¶¶ 35-38, 58 A.3d 1032. 18 Osborn, 2023 ME 19", True),
    ("Varghese v. China Southern Airlines Co., Ltd", False), ("St. Louis v. Dr. Pepper Co", False),
    ("In re Granted Holdings", False), ("Tunnell v. State, 464 Md. 589", False)])
def test_a_name_that_ran_into_other_text_is_not_evidence(name, unclear):
    from redline.verify import _GARBLED
    assert bool(_GARBLED.search(name)) == unclear


def test_a_name_is_read_past_footnotes_and_line_breaks():
    from redline.verify import _clean_name
    assert _clean_name("19Rhomer v. State") == "Rhomer v. State"
    assert _clean_name("United States v. Per- ryman") == "United States v. Perryman"
    assert _clean_name("State v. Keel, 302 Kan. 560, 357 P.3d 251").startswith("State v. Keel")


def test_state_read_alone_agrees_with_no_case_in_particular(modern_store):
    text = "Appellant cited a non-existent decision 'Taylor v. State, 12 F.4th 150 (2d Cir. 2021)'; the actual Taylor decision is elsewhere."
    assert one(modern_store, text)["verdict"] != "VERIFIED"


def test_a_page_circuit_and_year_that_all_fit_are_not_called_fake(modern_store):
    """"Mahdawi v. Trump, 155 F.4th 187 (2d Cir. 2025)" is real: it was decided together with Ozturk v. Hyde."""
    c = one(modern_store, "Brannigan v. Osterhaus, 12 F.4th 100 (2d Cir. 2021).")
    assert (c["verdict"], c["reason_code"]) == ("UNVERIFIABLE", "name_differs")
    assert one(modern_store, "Brannigan v. Osterhaus, 12 F.4th 100 (9th Cir. 2021).")["problem"] == "wrong_name"


def test_extending_turns_on_a_reporter_that_passed_after_the_store_was_built(modern_store):
    (r,) = modern_store.query("SELECT proves FROM reporters WHERE abbr = 'F. Supp.'")
    (v,) = modern_store.query("SELECT proves, complete FROM volumes WHERE key = 'FSupp:300'")
    assert r["proves"] and v == {"proves": True, "complete": False}  # this volume has no clean page audit


def test_the_history_of_another_case_does_not_make_a_citation_fake(modern_store):
    c = check(modern_store, "Brannigan v. Osterhaus, 197 Conn. App. 1, 18, appeal denied, 12 F.4th 100 (9th Cir. 2021).")["citations"][-1]
    assert (c["verdict"], c["reason_code"]) == ("UNVERIFIABLE", "name_unclear")
    assert "could not read a clear case name" in c["reason"]


def test_a_page_that_ends_at_the_bar_of_a_margin_proves_nothing(modern_store):
    assert one(modern_store, "Varghese v. China Southern Airlines, 100 U.S. 4 | (1880).")["verdict"] == "UNVERIFIABLE"
    assert one(modern_store, "Varghese v. China Southern Airlines, 100 U.S. 4 (1880).")["verdict"] == "FABRICATED"


def test_a_case_of_another_series_is_not_in_a_recent_volume():
    """CourtListener lists 978 F.2d (1992) under 978 F.3d too, 602 F.3d (2010) under 602 F. Supp. 3d, and 381 S.E.2d 906 as volume 881."""
    from redline import service
    q = service.store().query
    for volume, since in (("F3d:978", 2019), ("FSupp3d:602", 2020), ("SE2d:881", 2020)):
        years = [r["year"] for r in q("SELECT year FROM cases WHERE volume = :v AND year > 0", {"v": volume})]
        assert years and min(years) >= since, volume


def test_an_old_decision_printed_late_stays():
    from redline import service
    r = service.check_text("United States v. Washington, 18 F. Supp. 3d 1123 (W.D. Wash. 1987).")["citations"][0]
    assert r["verdict"] == "VERIFIED", r["reason"]


def test_volume_years_come_from_the_volumes_around():
    from ingest.modern_maps import volume_years
    clusters = {str(v): {"date": f"{y}-01-01"} for v, y in ((1, 2020), (2, 1992), (3, 2020), (4, 2021))}
    held = {("F3d", v): {p: [str(v)] for p in (1, 9, 20)} for v in (1, 2, 3, 4)}
    assert volume_years(held, {}, clusters)["F3d", 2] == 2020
