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

FILLED = [("Bivens v. Six Unknown Named Agents", "403 U.S. 388", 1971), 
          ("Wyman v. Bowens", "397 U.S. 49", 1970),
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
    from ingest.renumber import MOVED
    moved = {(key, page) for key, cases in json.loads(MOVED.read_text(encoding="utf-8")).items() for _, _, page, *_ in cases}
    for m in json.loads(MISSING.read_text(encoding="utf-8")):
        if (f"US:{m['volume']}", m["page"]) in moved:
            continue  # the scan has it too, on another page: one case, which is now at the right one
        rows = store.query("SELECT id, name, cluster FROM cases WHERE volume = :v AND first_page = :p ORDER BY n", {"v": f"US:{m['volume']}", "p": m["page"]})
        ours = [r for r in rows if r["cluster"] == m["cluster"]]
        assert len(ours) == 1 and len({r["id"] for r in rows}) == len(rows), (m, rows)
        assert all(int((r["id"].split(".") + ["1"])[1]) < int((ours[0]["id"].split(".") + ["1"])[1]) for r in rows if not r["cluster"])


@pytest.mark.parametrize("name, cite, year, scan", [
    ("Johnson v. M'Intosh", "21 U.S. 543", 1823, "US:21:240"), ("Page v. Lloyd", "30 U.S. 304", 1831, "US:30:195"),
    ("Murray v. Schooner Charming Betsy", "6 U.S. 64", 1804, "US:6:34"), ("Reynolds v. Sims", "377 U.S. 533", 1964, "US:377:665"),
    ("Linkletter v. Walker", "381 U.S. 618", 1965, "US:381:632"), ("Belmontes v. Woodford", "350 F.3d 861", 2003, "F3d:350:809"),
    ("Knowles v. Shinseki", "571 F.3d 1167", 2009, "F3d:571:1147"), ("Gopets Ltd. v. Hise", "657 F.3d 1024", 2011, "F3d:657:1010")])
def test_cases_stand_at_the_page_courts_cite_and_not_the_page_of_the_scan(store, monkeypatch, name, cite, year, scan):
    monkeypatch.setenv("REDLINE_DIRECTORY", "none")
    v = _say(store, f"{name}, {cite} ({year}).")
    assert v["verdict"] == "VERIFIED" and v["case"]["cite"] == cite and v["case"]["id"] == scan and not v["warnings"], v["reason"]
    assert len(store.query("SELECT id FROM cases WHERE volume = :v AND first_page = :p AND name = :n", {"v": ":".join(scan.split(":")[:2]), "p": v["case"]["first_page"], "n": v["case"]["name"]})) == 1


def test_moving_cases_twice_changes_nothing(tmp_path):
    import json
    import shutil
    import sqlite3
    from ingest.renumber import MOVED, apply
    from redline.store import DEFAULT_STORE
    copy = tmp_path / "store.sqlite"
    shutil.copy(DEFAULT_STORE, copy)
    db = sqlite3.connect(copy)
    before = db.execute("SELECT * FROM volumes WHERE key IN ('US:21', 'US:381', 'F3d:350')").fetchall()
    assert apply(db, json.loads(MOVED.read_text(encoding="utf-8"))) == 0
    assert db.execute("SELECT * FROM volumes WHERE key IN ('US:21', 'US:381', 'F3d:350')").fetchall() == before


def test_the_pages_of_a_moved_opinion_follow_its_citation():
    from redline.quotes import texts
    case = {"id": "F3d:571:1147", "first_page": 1167, "last_page": 1170}
    part = {"type": "majority", "author": "", "first_page": 1147, "text": "one two \x011148\x02three", "notes": []}
    assert texts({"parts": [part]}, case)[0].page == [1167, 1167, 1168]
    assert texts({"parts": [part | {"first_page": 1167, "text": "one \x011168\x02two"}]}, case)[0].page == [1167, 1168]  # its text had the right numbers
    assert texts({"parts": [part]}, case | {"id": "US:21:240", "first_page": 543, "last_page": 605})[0].page == [None] * 3  # another printing
