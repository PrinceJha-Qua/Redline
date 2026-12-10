"""Tests for A1: Volume.audit_ok and benchmark-only REDLINE_TRY_PROVES override."""
from pathlib import Path

import pytest

from redline.store import Store
from redline.verify import check


@pytest.fixture(scope="module")
def try_proves_store(tmp_path_factory):
    import relate

    db_path = tmp_path_factory.mktemp("try_proves") / "store.rl"
    db = relate.Database(str(db_path))
    for q in (
        "CREATE CONSTRAINT case_id IF NOT EXISTS FOR (c:Case) REQUIRE c.id IS UNIQUE",
        "CREATE CONSTRAINT volume_key IF NOT EXISTS FOR (v:Volume) REQUIRE v.key IS UNIQUE",
        "CREATE CONSTRAINT reporter_abbr IF NOT EXISTS FOR (r:Reporter) REQUIRE r.abbr IS UNIQUE",
        "CREATE CONSTRAINT court_id IF NOT EXISTS FOR (k:Court) REQUIRE k.id IS UNIQUE",
        "CREATE CONSTRAINT citation_text IF NOT EXISTS FOR (x:Citation) REQUIRE x.text IS UNIQUE",
    ):
        db.execute(q, {})

    db.execute(
        "UNWIND $rows AS r CREATE (x:Reporter) SET x = r",
        {"rows": [
            {"abbr": "U.S.", "prefix": "US", "name": "United States Reports",
             "first_vol": 100, "last_vol": 100, "volumes": 1, "first_year": 1950, "last_year": 1950,
             "complete": True, "proves": True, "source": "test"},
            {"abbr": "F.2d", "prefix": "F2d", "name": "Federal Reporter, Second Series",
             "first_vol": 200, "last_vol": 201, "volumes": 2, "first_year": 1980, "last_year": 1980,
             "complete": True, "proves": False, "source": "test"},
            {"abbr": "F. Supp.", "prefix": "FSupp", "name": "Federal Supplement",
             "first_vol": 300, "last_vol": 300, "volumes": 1, "first_year": 1985, "last_year": 1985,
             "complete": True, "proves": False, "source": "test"},
        ]},
    )
    db.execute(
        "UNWIND $rows AS r CREATE (v:Volume) SET v = r",
        {"rows": [
            {
                "key": "US:100", "reporter": "U.S.", "vol": 100, "first_page": 1, "last_page": 50,
                "cases": 1, "order_pages": [], "cited_starts": [], "audit_ok": True, "complete": True, "proves": True,
                "starts": [1], "ends": [50], "ids": ["US:100:1"],
                "names": ["Alpha v. Beta"], "titles": [""],
                "courts": ["U.S."], "years": [1950], "dates": ["1950-01-01"],
                "names_text": "Alpha v. Beta",
            },
            {
                "key": "F2d:200", "reporter": "F.2d", "vol": 200, "first_page": 10, "last_page": 50,
                "cases": 1, "order_pages": [], "cited_starts": [], "audit_ok": True, "complete": False, "proves": False,
                "starts": [10], "ends": [50], "ids": ["F2d:200:10"],
                "names": ["Kestrel Aviation v. Harbor Transit"], "titles": [""],
                "courts": ["2d Cir."], "years": [1980], "dates": ["1980-03-01"],
                "names_text": "Kestrel Aviation v. Harbor Transit",
            },
            {
                "key": "F2d:201", "reporter": "F.2d", "vol": 201, "first_page": 10, "last_page": 50,
                "cases": 1, "order_pages": [], "cited_starts": [], "audit_ok": False, "complete": False, "proves": False,
                "starts": [10], "ends": [50], "ids": ["F2d:201:10"],
                "names": ["Delta v. Epsilon"], "titles": [""],
                "courts": ["2d Cir."], "years": [1980], "dates": ["1980-04-01"],
                "names_text": "Delta v. Epsilon",
            },
            {
                "key": "FSupp:300", "reporter": "F. Supp.", "vol": 300, "first_page": 5, "last_page": 25,
                "cases": 1, "order_pages": [], "cited_starts": [], "audit_ok": True, "complete": False, "proves": False,
                "starts": [5], "ends": [25], "ids": ["FSupp:300:5"],
                "names": ["Orion Maritime v. Polaris Dock"], "titles": [""],
                "courts": ["S.D.N.Y."], "years": [1985], "dates": ["1985-05-01"],
                "names_text": "Orion Maritime v. Polaris Dock",
            },
        ]},
    )
    db.execute("CREATE FULLTEXT INDEX volume_names IF NOT EXISTS FOR (v:Volume) ON EACH [v.names_text]", {})
    db.execute("CREATE FULLTEXT INDEX cites_parenthetical IF NOT EXISTS FOR ()-[r:CITES]-() ON EACH [r.parenthetical]", {})
    db.execute(
        "CREATE (m:Meta) SET m = $m",
        {"m": {
            "shape": "hybrid", "pack": "test-try-proves", "built": "2026-12-02",
            "cases": 4, "case_count": 4, "node_cases": 0,
            "citations": 0, "citations_stored": 0, "overrulings": 0, "volumes": 4,
            "common_words": [], "sources": ["test"],
        }},
    )
    db.flush()
    db.close()
    return Store(Path(db_path))


def test_try_proves_unset_keeps_product_behavior(try_proves_store, monkeypatch):
    monkeypatch.delenv("REDLINE_TRY_PROVES", raising=False)
    r_inside = check(try_proves_store, "Totally Fake v. Nobody, 200 F.2d 25 (2d Cir. 1980).")["citations"][0]
    assert r_inside["verdict"] == "UNVERIFIABLE"
    assert r_inside.get("reason_code") == "unproven_series"

    r_year = check(try_proves_store, "Totally Fake v. Nobody, 200 F.2d 25 (2d Cir. 1910).")["citations"][0]
    assert r_year["verdict"] == "UNVERIFIABLE"
    assert r_year.get("reason_code") == "unproven_series"


def test_try_proves_enables_proof_only_for_listed_prefixes_with_audit_ok(try_proves_store, monkeypatch):
    monkeypatch.setenv("REDLINE_TRY_PROVES", "F2d")

    r_ok = check(try_proves_store, "Kestrel Aviation v. Harbor Transit, 200 F.2d 10 (2d Cir. 1980).")["citations"][0]
    assert r_ok["verdict"] == "VERIFIED"

    r_inside = check(try_proves_store, "Totally Fake v. Nobody, 200 F.2d 25 (2d Cir. 1980).")["citations"][0]
    assert r_inside["verdict"] == "FABRICATED" and r_inside["problem"] == "inside_other_case"

    r_wrong = check(try_proves_store, "Totally Fake v. Nobody, 200 F.2d 10 (2d Cir. 1980).")["citations"][0]
    assert r_wrong["verdict"] == "FABRICATED" and r_wrong["problem"] == "wrong_name"

    r_year = check(try_proves_store, "Totally Fake v. Nobody, 200 F.2d 25 (2d Cir. 1910).")["citations"][0]
    assert r_year["verdict"] == "FABRICATED" and r_year["problem"] == "series_not_in_print"

    # Volume with audit_ok=False remains UNVERIFIABLE even when prefix is in REDLINE_TRY_PROVES
    r_bad_vol = check(try_proves_store, "Totally Fake v. Nobody, 201 F.2d 25 (2d Cir. 1980).")["citations"][0]
    assert r_bad_vol["verdict"] == "UNVERIFIABLE"
    assert "disagrees with how courts cite it" in r_bad_vol["reason"]

    # Unlisted prefix stays unproven_series
    r_unlisted = check(try_proves_store, "Totally Fake v. Nobody, 300 F. Supp. 12 (S.D.N.Y. 1985).")["citations"][0]
    assert r_unlisted["verdict"] == "UNVERIFIABLE"
    assert r_unlisted.get("reason_code") == "unproven_series"


def test_try_proves_comma_separated_prefixes(try_proves_store, monkeypatch):
    monkeypatch.setenv("REDLINE_TRY_PROVES", "F2d, FSupp")
    r_fsupp = check(try_proves_store, "Totally Fake v. Nobody, 300 F. Supp. 12 (S.D.N.Y. 1985).")["citations"][0]
    assert r_fsupp["verdict"] == "FABRICATED" and r_fsupp["problem"] == "inside_other_case"
