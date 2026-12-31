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
