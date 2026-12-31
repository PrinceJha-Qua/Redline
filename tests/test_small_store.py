"""The store on a handful of cases: its tables, page lookups, verdicts, search, and the packed copy."""
import os

import pytest

from ingest import store_file
from redline import service
from redline.agent import did_you_mean
from redline.status import status_of
from redline.store import DEFAULT_STORE, EVERY_CASE, Store, research_store_path
from redline.verify import _AT_PAGE, by_id, check, common_words, coverage

from .stores import case, volume, write


@pytest.fixture(scope="module")
def small_store(tmp_path_factory):
    return write(tmp_path_factory.mktemp("small") / "store.sqlite", [
        volume("U.S.", 100, [case(1, 29, "Alpha v. Beta", "U.S.", 1950, status="overruled"),
                             case(30, 60, "Gamma Corp. v. Delta", "U.S.", 1950, "Gamma Corporation v. Delta LLC")]),
        volume("F.2d", 200, [case(10, 20, "Epsilon v. Zeta", "2d Cir.", 1980),
                             case(20, 35, "Kestrel Aviation v. Harbor Transit", "2d Cir.", 1980, "Kestrel Aviation Inc. v. Harbor Transit Co."),
                             case(20, 50, "Lambda v. Mu", "2d Cir.", 1980, id="F2d:200:20.2")]),
        volume("F.2d", 201, [], complete=False),
        volume("F. Supp.", 300, [case(5, 15, "Orion Maritime v. Polaris Dock", "S.D.N.Y.", 1985)], audit_ok=False, complete=False, proves=False),
    ], stubs=[case(100, 100, "Overruler v. World", "U.S.", 2020, id="US:600:100", cite="600 U.S. 100")],
        overrules=[("US:600:100", "US:100:1", False)], cites=[("F2d:200:10", "US:100:1", 4, "holding alpha applies")])


def test_a_store_of_every_case_leaves_research_to_the_smaller_one(monkeypatch, small_store):
    monkeypatch.delenv("REDLINE_RESEARCH_STORE", raising=False)
    monkeypatch.setenv("REDLINE_STORE", str(EVERY_CASE))
    assert research_store_path() == DEFAULT_STORE  # a what-if copies its store into memory
    monkeypatch.setenv("REDLINE_STORE", str(small_store.path))
    assert research_store_path() == small_store.path


def test_the_packed_copy_is_unpacked_once_and_again_when_it_is_newer(tmp_path, small_store):
    path = tmp_path / "store.sqlite"
    path.write_bytes(small_store.path.read_bytes())
    packed = store_file.pack(path)
    path.unlink()
    assert Store(path).meta == small_store.meta and Store(path).fingerprint() == small_store.fingerprint()
    path.write_bytes(b"an older build")
    os.utime(path, (1, 1))
    assert Store(path).fingerprint() == small_store.fingerprint()
    made = path.stat().st_mtime_ns
    Store(path)
    assert path.stat().st_mtime_ns == made and [p.name for p in tmp_path.iterdir() if p != path] == [packed.name]


@pytest.mark.parametrize("make, says", [(lambda p: None, "No Redline store"), (lambda p: p.mkdir(), "older Relate store"),
                                        (lambda p: p.write_bytes(b"not a database" * 99), "not a Redline store")])
def test_a_missing_old_or_broken_store_says_so(tmp_path, make, says):
    make(tmp_path / "store")
    with pytest.raises((FileNotFoundError, ValueError), match=says):
        Store(tmp_path / "store")


def test_the_store_says_what_it_is_and_which_cases_are_on_a_page(small_store):
    assert common_words(small_store) == frozenset()
    assert set(coverage(small_store)) == {"U.S.", "F.2d", "F. Supp."}
    assert small_store.meta["cases"] == 7
    # Page 20 is in three cases: the later first page comes first, then the id
    rows = small_store.query(_AT_PAGE, {"key": "F2d:200", "page": 20})
    assert [r["id"] for r in rows] == ["F2d:200:20", "F2d:200:20.2", "F2d:200:10"]
    assert rows[0]["title"] == "Kestrel Aviation Inc. v. Harbor Transit Co."
    assert rows[1]["title"] is None
    assert rows[1]["stub"] is None
    assert rows[0]["cite"] == "200 F.2d 20"
    assert small_store.query(_AT_PAGE, {"key": "F2d:201", "page": 1}) == []


def test_a_case_is_found_by_its_id(small_store):
    # Known by name alone, in no volume here
    stub = by_id(small_store, "US:600:100")
    assert len(stub) == 1 and stub[0]["stub"] is True

    # Cited in the store
    walked = by_id(small_store, "US:100:1")
    assert len(walked) == 1 and walked[0]["cite"] == "100 U.S. 1"

    # Only on its page
    non_node = by_id(small_store, "F2d:200:20")
    assert len(non_node) == 1
    assert non_node[0]["name"] == "Kestrel Aviation v. Harbor Transit"
    assert non_node[0]["cite"] == "200 F.2d 20"
    assert non_node[0]["stub"] is None


def test_verdicts_and_status(small_store):
    # Overruled
    r_us = check(small_store, "Alpha v. Beta, 100 U.S. 1.")["citations"][0]
    assert r_us["verdict"] == "VERIFIED" and r_us["status"] == "overruled"

    # Rests on an overruled case -> caution
    r_walked = check(small_store, "Epsilon v. Zeta, 200 F.2d 10.")["citations"][0]
    assert r_walked["verdict"] == "VERIFIED" and r_walked["status"] == "caution"

    # Cites nothing held here -> VERIFIED + good law
    r_list = check(small_store, "Kestrel Aviation v. Harbor Transit, 200 F.2d 20.")["citations"][0]
    assert r_list["verdict"] == "VERIFIED" and r_list["status"] == "good law"
    assert status_of(small_store, {"id": "F2d:200:20"})["status"] == "good law"

    # Fabricated F.2d inside other case -> executable evidence query
    r_fab = check(small_store, "Totally Fake v. Nobody, 200 F.2d 25.")["citations"][0]
    assert r_fab["verdict"] == "FABRICATED"
    ev_q = r_fab["evidence"]["query"]
    assert small_store.query(ev_q["sql"], ev_q["params"])[0]["id"] == "F2d:200:20"

    # Non-CORE reporter resolved via Reporter.prefix (FSupp) with proves=False
    r_fsupp_ok = check(small_store, "Orion Maritime v. Polaris Dock, 300 F. Supp. 5.")["citations"][0]
    assert r_fsupp_ok["verdict"] == "VERIFIED" and r_fsupp_ok["status"] == "good law"
    r_fsupp_unprov = check(small_store, "Fake v. Party, 300 F. Supp. 7.")["citations"][0]
    assert r_fsupp_unprov["verdict"] == "UNVERIFIABLE"
    assert r_fsupp_unprov.get("reason_code") == "unproven_series"


def test_suggestions_search_and_case_pages(small_store):
    hits = did_you_mean(small_store, "Kestrel Aviation v. Harbor Transit")
    assert hits and hits[0]["id"] == "F2d:200:20"

    prev_s, prev_rs = service._store, service._research_store
    try:
        service._store = small_store
        service._research_store = small_store
        s_hits = service.search("Kestrel Harbor")
        assert s_hits and s_hits[0]["id"] == "F2d:200:20"

        or_hits = service.search("Kestrel UnmatchedToken")
        assert or_hits and or_hits[0]["id"] == "F2d:200:20"

        detail = service.get_case("F2d:200:20")
        assert detail is not None
        assert detail["case"]["name"] == "Kestrel Aviation v. Harbor Transit"
        assert detail["case"]["court_name"] == "United States Court of Appeals for the Second Circuit"
        assert detail["status"] == "good law"
    finally:
        service._store = prev_s
        service._research_store = prev_rs
