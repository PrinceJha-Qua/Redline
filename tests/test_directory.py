"""The citation directory: reading docket numbers and database numbers out of a brief, and looking them up."""
import json
import sqlite3

import pytest

from ingest.directory import SCHEMA, SUITS
from redline import directory as d
from redline import verify as v
from redline.citations import extract
from redline.record import build, rerun


@pytest.fixture
def book(tmp_path, monkeypatch):
    """A directory with a few cases, as ingest/directory.py lays them out."""
    db = sqlite3.connect(tmp_path / "citations.sqlite")
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO series VALUES (?, ?)", [(1, "WL"), (2, "Ohio"), (3, "IL App (1st)"), (4, "P.2d"), (5, "L. Ed. 2d")])
    db.executemany("INSERT INTO courts VALUES (?, ?)", [(1, "S.D.N.Y."), (2, "Ohio"), (3, "Ill. App. Ct."), (4, "Cal."), (5, "U.S.")])
    db.executemany("INSERT INTO cases VALUES (?, ?, ?, ?, ?)", [
        (101, "Hartwell v. Quimby Shipping Co.", 1, 20200103, None), (102, "State v. Abernathy", 2, 20210412, None),
        (103, "People v. Zielinski", 3, 20210630, None), (104, "Roe v. Wade", 5, 19730122, "US:410:113"),
        (-1, "Delacroix v. Pemberton", 1, 20180611, None)])
    db.executemany('INSERT INTO entries VALUES (?, ?, ?, ?, ?)', [
        (1, 2020, 1234567, 101, 0), (2, 2021, 1234, 102, 0), (3, 2021, "200123-U", 103, 0), (5, 35, 147, 104, 0), (1, 2018, 7654321, -1, 3)])
    db.commit(), db.close()
    db = sqlite3.connect(tmp_path / "lawsuits.sqlite")
    db.executescript(SUITS)
    db.execute("INSERT INTO courts VALUES (1, 'nysd', 'S.D.N.Y.', 1)")
    db.execute("INSERT INTO written VALUES ('sdny', 1)")
    db.executemany("INSERT INTO suits VALUES (1, ?, ?, ?, ?)", [("19-cv-1234", "1", "Okonkwo v. Trellis Capital LLC", 2019),
                                                                  ("19-cv-1234", "7", "Marchetti v. Village of Suffern", 2019)])
    db.commit(), db.close()
    monkeypatch.setenv("REDLINE_DIRECTORY", str(tmp_path))
    d.directory.cache_clear()
    yield d.directory()
    d.directory.cache_clear()


def one(store, text):
    [c] = extract(text)
    return v.verify(store, c)


@pytest.mark.parametrize("before, name, docket", [
    ("See Smith v. Jones, No. 19-cv-1234 (ABC), ", "Smith v. Jones, ", [("", "19-cv-1234")]),
    ("Smith v. Jones, No. 1:19-cv-01234-ABC, 2020 U.S. Dist. LEXIS 9876, ", "Smith v. Jones, ", [("1", "19-cv-1234")]),
    ("Doe v. Roe, 19 Civ. 1234 (JPO) (SN), ", "Doe v. Roe, ", [("", "19-cv-1234")]),
    ("Doe v. Roe, No. CV 19-1234-PHX-DLR, ", "Doe v. Roe, ", [("", "19-cv-1234")]),
    ("Doe v. Roe, Nos. 19-1234, 19-1235, ", "Doe v. Roe, ", [("", "19-1234"), ("", "19-1235")]),
    ("Doe v. Roe, No. 05-19-00123-CV, ", "Doe v. Roe, ", [("", "5-19-123-cv")]),
    ("Doe v. Roe, ", "Doe v. Roe, ", []),
])
def test_reads_the_docket_number_between_name_and_number(before, name, docket):
    text, number = d.before_number(before)
    assert text.endswith(name)
    assert d.docket_keys(number) == docket


def test_extract_reads_name_docket_court_and_year_of_a_westlaw_citation():
    [c] = extract("See Hartwell v. Quimby Shipping Co., No. 19-cv-1234 (ABC), 2020 WL 1234567, at *3 (S.D.N.Y. Jan. 3, 2020).")
    assert (c["name"], c["court"], c["year"]) == ("Hartwell v. Quimby Shipping Co", "S.D.N.Y.", 2020)
    assert d.docket_keys(c["docket"]) == [("", "19-cv-1234")]


def test_a_listed_westlaw_number_is_verified_with_its_courtlistener_page(core_store, book):
    r = one(core_store, "Hartwell v. Quimby Shipping Co., No. 19-cv-1234, 2020 WL 1234567, at *3 (S.D.N.Y. Jan. 3, 2020)")
    assert (r["verdict"], r["case"]["cluster"], r["case"]["court"]) == ("VERIFIED", 101, "S.D.N.Y.")


def test_a_number_known_from_opinions_says_so_and_links_no_copy(core_store, book):
    r = one(core_store, "Delacroix v. Pemberton, 2018 WL 7654321 (S.D.N.Y. June 11, 2018)")
    assert r["verdict"] == "VERIFIED" and r["case"]["attested"] == 3 and "cluster" not in r["case"]
    assert "from 3 later opinions" in r["reason"]


def test_official_state_numbers(core_store, book):
    assert one(core_store, "State v. Abernathy, 2021-Ohio-1234, ¶ 5")["verdict"] == "VERIFIED"
    assert one(core_store, "People v. Zielinski, 2021 IL App (1st) 200123-U, ¶ 12")["verdict"] == "VERIFIED"


def test_another_case_at_the_number_is_reported_and_not_called_fabricated(core_store, book):
    r = one(core_store, "Varghese v. China Southern Airlines, 2020 WL 1234567 (S.D.N.Y. 2020)")
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "name_differs")
    assert "Hartwell v. Quimby Shipping Co." in r["reason"]


def test_a_parallel_citation_takes_its_status_from_the_graph(core_store, book, monkeypatch):
    c = {**extract("Roe v. Wade, 35 L. Ed. 2d 147 (1973)")[0]}
    unknown = v._unverifiable(c, "not matched", reason_code="outside_coverage")
    monkeypatch.setattr(v, "_from_graph", lambda *a: unknown)
    r = v.verify(core_store, c)
    assert (r["verdict"], r["status"], r["case"]["id"]) == ("VERIFIED", "overruled", "US:410:113")


def test_the_lawsuit_is_real_but_the_decision_is_not_listed(core_store, book):
    r = one(core_store, "Okonkwo v. Trellis Capital LLC, No. 19-cv-1234, 2021 WL 999999 (S.D.N.Y. Mar. 3, 2021)")
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "lawsuit_found")


def test_the_docket_number_belongs_to_another_lawsuit(core_store, book):
    r = one(core_store, "Varghese v. China Southern Airlines, No. 1:19-cv-01234, 2021 WL 999999 (S.D.N.Y. Mar. 3, 2021)")
    assert r["reason_code"] == "docket_differs" and "Okonkwo" in r["reason"] and "Marchetti" not in r["reason"]


def test_a_record_reruns_directory_lookups(core_store, book):
    record = build(core_store, "Hartwell v. Quimby Shipping Co., No. 19-cv-1234, 2020 WL 1234567 (S.D.N.Y. Jan. 3, 2020).")
    assert record["citations"][0]["verdict"] == "VERIFIED"
    assert any("entries" in s["cypher"] for s in record["citations"][0]["steps"])
    assert rerun(core_store, json.loads(json.dumps(record)))["counts"]["reproduced"] == 1


def test_no_directory_changes_nothing(core_store, tmp_path, monkeypatch):
    monkeypatch.setenv("REDLINE_DIRECTORY", str(tmp_path / "none"))
    d.directory.cache_clear()
    assert one(core_store, "Hartwell v. Quimby Shipping Co., 2020 WL 1234567 (S.D.N.Y. 2020)")["reason_code"] == "outside_coverage"
    d.directory.cache_clear()


@pytest.mark.parametrize("written, key", [
    ("2:12cv231-KS-MTP", ("2", "12-cv-231")), ("C16-0331 RSL", ("", "16-cv-331")), ("3:03CV1685 (JBA)", ("3", "03-cv-1685")),
    ("2-06-383-CV", ("", "2-6-383-cv")), ("ADC- 17-3343", ("", "17-3343")), ("CV H-18-1412", ("", "18-cv-1412")),
    ("318CV00442GPCRBB", ("3", "18-cv-442")), ("18- 0660V", ("", "18-660")), ("106,877", ("", "106877")),
])
def test_docket_numbers_as_courts_really_write_them(written, key):
    if key[1] == "2-6-383-cv":  # the same as the clerk's own form
        assert d.docket_keys(written) == d.docket_keys("02-06-00383-CV")
    else:
        assert d.docket_keys(written) == [key]


@pytest.mark.parametrize("after, court, date", [
    (" (S.D.N.Y. July 13, 20 2020)", "S.D.N.Y.", "2020-07-13"), (" at *3 (E.D. 17 Cal. 2020)", "E.D. Cal.", ""),
    (" (C.D. Cal. Novem- ber 12, 2020)", "C.D. Cal.", "2020-11-12"), (" (2d Cir. Jan. 2, 2020)", "2d Cir.", "2020-01-02"),
    (" (Ohio App. 9th Dist. 2020)", "Ohio App. 9th Dist.", ""),
])
def test_line_numbers_and_dates_are_not_part_of_the_court(after, court, date):
    assert d.after_number(after) == (court, 2020, date)


def test_a_line_number_is_not_a_westlaw_number():
    from redline.citations import extract
    [c] = extract("Smith v. Findlay, No. 2:24-cv-01226, 2025 WL  24\n 1234567, at *3 (D. Nev. Jan. 2, 2025)")
    assert (c["text"], c["page"], c["name"], c["court"]) == ("2025 WL 1234567", 1234567, "Smith v. Findlay", "D. Nev.")


def test_a_social_security_ruling_is_not_the_case_before_it():
    from redline.citations import extract
    assert extract("Cooper v. Astrue applied SSR 12-2p, 2012 WL 3104869 (July 25, 2012).")[0]["name"] == ""


def test_a_docket_number_belongs_to_its_own_citation():
    from redline.citations import extract
    a, b = extract("United States v. Barbour, No. 10 Cr. 69, 2021 WL 4991589 (W.D. Va. Oct. 27, 2021); United States v. Faison, No. 19 Cr. 27, "
                   "2020 WL 815699, at *8 (D. Md. Feb. 18, 2020).")
    assert (a["docket"], b["docket"]) == ("10 Cr. 69", "19 Cr. 27")
    a, b = extract("Doe v. Raimondo, No. 18-cv-12, 2022 WL 17039193, at *3 (D.D.C. Nov. 17, 2022), vacated, 2024 WL 324103 (D.C. Cir. 2024)")
    assert b["docket"] == ""


def test_a_short_mention_takes_the_docket_number_of_the_full_citation():
    from redline.citations import extract
    a, b = extract("Smith v. Sandoz, Inc., No. 19 Civ. 4080, 2025 WL 3470502, at *4 (S.D.N.Y. Aug. 13, 2025). As in Sandoz, Inc., 2025 WL 3470502, at *6.")
    assert (b["docket"], b["court"], b["name"]) == (a["docket"], a["court"], a["name"])


def test_a_page_header_is_not_a_case_name():
    from redline.citations import extract
    [c] = extract("Case: 21-1 Page: 16 Filed: 10/04/2021 16 HYUNDAI ELECTRIC v. US, 407 F.3d 1211, 1215 (Fed. Cir. 2005)")
    assert c["name"] == "" and "Filed" not in c["parties"]


def test_a_blank_page_is_not_the_next_volume():
    from redline.citations import extract
    found = extract("California v. Texas, 593 U.S. , 141 S. Ct. 2104 (2021)")
    assert found[-1]["text"] == "141 S. Ct. 2104" and all(c["page"] != 141 for c in found)


def test_names_split_across_lines_and_s_f():
    from redline.citations import extract, names_agree
    assert extract("United States v. See- ger, 380 U.S. 163, 184 (1965)")[0]["name"] == "United States v. Seeger"
    assert names_agree("City & Cty. of S.F. v. United States", "City & County of San Francisco v. United States")


def test_one_party_of_the_name_is_not_enough(core_store, book):
    r = one(core_store, "Hartwell v. Castellano, 2020 WL 1234567 (S.D.N.Y. 2020)")
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "name_differs")


def test_a_lawsuit_that_shares_one_party_is_not_the_one_named(core_store, book):
    r = one(core_store, "Okonkwo v. Castellano, No. 1:19-cv-01234, 2021 WL 5555555 (S.D.N.Y. 2021)")
    assert (r["verdict"], r["reason_code"]) == ("UNVERIFIABLE", "outside_coverage")


@pytest.mark.parametrize("cited, listed, same", [
    ("Oregon v. Schoen", "State v. Schoen", True), ("Com. v. Finley", "Commonwealth v. Finley", True), ("People v. Allen", "v. Allen", True),
    ("Oregon v. Schoen", "State v. Miller", False), ("Smith v. Schoen", "State v. Schoen", False), ("Oregon v. Kansas", "State v. Schoen", False),
])
def test_a_state_goes_by_many_names(cited, listed, same):
    assert v._is_listed([cited], {"name": listed}, frozenset()) is same
