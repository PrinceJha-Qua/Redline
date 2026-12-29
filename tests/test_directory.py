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
    ("Doe v. Roe, No. 05-19-00123-CV, ", "Doe v. Roe, ", [("", "051900123CV")]),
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
