"""Phase 1: the committed store holds the facts the checker depends on."""
import sqlite3

import pytest

from redline.store import Store


@pytest.fixture(scope="module")
def store():
    s = Store()
    yield s
    s.close()


def one(store, q, **params):
    rows = store.query(q, params)
    assert len(rows) == 1, rows
    return rows[0]


def test_reporters_cover_full_runs(store):
    rows = {r["abbr"]: r for r in store.query("SELECT abbr, first_vol AS first, last_vol AS last, volumes, complete FROM reporters")}
    assert rows["U.S."] == {"abbr": "U.S.", "first": 1, "last": 608, "volumes": 608, "complete": True}
    assert rows["F.3d"] == {"abbr": "F.3d", "first": 1, "last": 999, "volumes": 999, "complete": True}


def test_varghese_page_belongs_to_another_case(store):
    # Mata v. Avianca: "Varghese v. China Southern Airlines, 925 F.3d 1339 (11th Cir. 2019)" was invented.
    hit = one(store, "SELECT name, court FROM cases WHERE volume = 'F3d:925' AND :p BETWEEN first_page AND last_page", p=1339)
    assert hit == {"name": "J.D. v. Azar", "court": "D.C. Cir."}
    none = one(store, "SELECT count(*) AS n FROM cases WHERE volume = 'F3d:925' AND lower(name) LIKE '%varghese%'")
    assert none["n"] == 0


def test_volume_knows_its_last_page(store):
    v = one(store, "SELECT last_page AS last, cases FROM volumes WHERE key = 'F3d:925'")
    assert v == {"last": 1384, "cases": 116}


@pytest.mark.parametrize("overruled, overruling", [
    ("US:410:113", "Dobbs v. Jackson Women's Health Organization"),
    ("US:467:837", "Loper Bright Enterprises v. Raimondo"),
    ("US:163:537", "Brown v. Board of Education"),
])
def test_overrulings(store, overruled, overruling):
    row = one(store, "SELECT a.name AS by, b.status FROM walked w JOIN overrules o ON o.old = w.n JOIN every_case a ON a.n = o.new "
                     "JOIN every_case b ON b.n = o.old WHERE w.id = :id", id=overruled)
    assert row == {"by": overruling, "status": "overruled"}


def test_parallel_citation_resolves(store):
    row = one(store, "SELECT c.id FROM parallels p JOIN every_case c ON c.n = p.printed WHERE p.text = '93 S.Ct. 705'")
    assert row["id"] == "US:410:113"


def test_appeals_courts_rest_on_chevron(store):
    row = one(store, "SELECT count(*) AS n FROM walked w JOIN cites r ON r.cited = w.n JOIN every_case a ON a.n = r.citing "
                     "WHERE w.id = 'US:467:837' AND a.volume LIKE 'F3d:%'")
    assert row["n"] > 4000


def test_store_is_read_only(store):
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        store.query("DELETE FROM printed")


# ---- cases the scans of the U.S. Reports lack (ingest/missing_us.py)

FILLED = [("Bivens v. Six Unknown Named Agents", "403 U.S. 388", 1971), ("Reynolds v. Sims", "377 U.S. 533", 1964),
          ("Massiah v. United States", "377 U.S. 201", 1964), ("Wyman v. Bowens", "397 U.S. 49", 1970),
          ("United States v. Dixon", "509 U.S. 688", 1993), ("Buckley v. Valeo", "424 U.S. 1", 1976)]


def _say(store, text):
    from redline.citations import extract
    from redline.verify import verify
    return verify(store, extract(text)[0])


@pytest.mark.parametrize("name, cite, year", FILLED)
def test_cases_the_scans_lack_are_verified_and_prove_no_fake(store, monkeypatch, name, cite, year):
    monkeypatch.setenv("REDLINE_DIRECTORY", "none")
    v = _say(store, f"{name}, {cite} ({year}).")
    assert v["verdict"] == "VERIFIED" and v["case"]["cluster"] and not v["warnings"], v["reason"]
    # another name at that page: the scan is known to be wrong here, so nothing is proved
    volume, page = cite.split(" U.S. ")
    assert _say(store, f"Harrington v. Pemberton Mills, {cite} ({year}).")["verdict"] == "UNVERIFIABLE"
    if name != "Wyman v. Bowens":  # one page long: the scan has the case after it, and that one can prove a fake
        assert _say(store, f"Harrington v. Pemberton Mills, {volume} U.S. {int(page) + 1} ({year}).")["verdict"] == "UNVERIFIABLE"


def test_a_pin_deep_inside_a_filled_case_is_no_mistake(store):
    v = _say(store, "United States v. Dixon, 509 U.S. 688, 696 (1993).")  # the scan starts the case at page 690
    assert v["verdict"] == "VERIFIED" and not v["warnings"]


def test_a_filled_case_carries_its_overruling(store):
    v = _say(store, "Strawbridge v. Curtiss, 7 U.S. 267 (1806).")
    assert v["verdict"] == "VERIFIED" and v["status"].startswith("overruled"), v


def test_filled_cases_leave_existing_ids_alone(store):
    import json
    from ingest.build_store import MISSING
    for m in json.loads(MISSING.read_text(encoding="utf-8")):
        rows = store.query("SELECT id, name, cluster FROM cases WHERE volume = :v AND first_page = :p ORDER BY n", {"v": f"US:{m['volume']}", "p": m["page"]})
        ours = [r for r in rows if r["cluster"] == m["cluster"]]
        assert len(ours) == 1 and len({r["id"] for r in rows}) == len(rows), (m, rows)
        assert all(int((r["id"].split(".") + ["1"])[1]) < int((ours[0]["id"].split(".") + ["1"])[1]) for r in rows if not r["cluster"])
