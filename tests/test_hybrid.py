"""Unit tests for the hybrid Relate store shape (Volume parallel lists + walked Case nodes)."""
from pathlib import Path
import pytest

from ingest.lookup import build
from redline import agent, service, status, verify
from redline.agent import did_you_mean
from redline.status import status_of
from redline.store import DEFAULT_STORE, Store, open_store, research_store_path, store_path
from redline.verify import at_page_query, by_id, check, common_words, coverage, store_shape


@pytest.fixture(scope="module")
def graph(tmp_path_factory):
    import relate

    db_path = tmp_path_factory.mktemp("hybrid") / "store.rl"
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
             "first_vol": 200, "last_vol": 200, "volumes": 1, "first_year": 1980, "last_year": 1980,
             "complete": True, "proves": True, "source": "test"},
            {"abbr": "F. Supp.", "prefix": "FSupp", "name": "Federal Supplement",
             "first_vol": 300, "last_vol": 300, "volumes": 1, "first_year": 1985, "last_year": 1985,
             "complete": False, "proves": False, "source": "test"},
        ]},
    )
    db.execute(
        "UNWIND $rows AS r CREATE (k:Court) SET k = r",
        {"rows": [
            {"id": "U.S.", "name": "Supreme Court of the United States", "level": "supreme"},
            {"id": "2d Cir.", "name": "United States Court of Appeals for the Second Circuit", "level": "appeals"},
            {"id": "S.D.N.Y.", "name": "United States District Court for the Southern District of New York", "level": "other"},
        ]},
    )
    db.execute(
        "UNWIND $rows AS r CREATE (v:Volume) SET v = r",
        {"rows": [
            {
                "key": "US:100", "reporter": "U.S.", "vol": 100, "first_page": 1, "last_page": 60,
                "cases": 2, "order_pages": [], "cited_starts": [], "complete": True, "proves": True,
                "starts": [1, 30], "ends": [29, 60],
                "ids": ["US:100:1", "US:100:30"],
                "names": ["Alpha v. Beta", "Gamma Corp. v. Delta"],
                "titles": ["", "Gamma Corporation v. Delta LLC"],
                "courts": ["U.S.", "U.S."], "years": [1950, 1950], "dates": ["1950-01-01", "1950-06-01"],
                "names_text": "Alpha v. Beta\nGamma Corp. v. Delta",
            },
            {
                "key": "F2d:200", "reporter": "F.2d", "vol": 200, "first_page": 10, "last_page": 50,
                "cases": 3, "order_pages": [], "cited_starts": [], "complete": True, "proves": True,
                "starts": [10, 20, 20], "ends": [20, 35, 50],
                "ids": ["F2d:200:10", "F2d:200:20", "F2d:200:20.2"],
                "names": ["Epsilon v. Zeta", "Kestrel Aviation v. Harbor Transit", "Lambda v. Mu"],
                "titles": ["", "Kestrel Aviation Inc. v. Harbor Transit Co.", ""],
                "courts": ["2d Cir.", "2d Cir.", "2d Cir."],
                "years": [1980, 1980, 1980],
                "dates": ["1980-02-01", "1980-03-01", "1980-04-01"],
                "names_text": "Epsilon v. Zeta\nKestrel Aviation v. Harbor Transit\nLambda v. Mu",
            },
            {
                "key": "F2d:201", "reporter": "F.2d", "vol": 201, "first_page": 0, "last_page": 0,
                "cases": 0, "order_pages": [], "cited_starts": [], "complete": False, "proves": True,
                "starts": [], "ends": [], "ids": [], "names": [], "titles": [],
                "courts": [], "years": [], "dates": [], "names_text": "",
            },
            {
                "key": "FSupp:300", "reporter": "F. Supp.", "vol": 300, "first_page": 5, "last_page": 15,
                "cases": 1, "order_pages": [], "cited_starts": [], "complete": False, "proves": False,
                "starts": [5], "ends": [15], "ids": ["FSupp:300:5"],
                "names": ["Orion Maritime v. Polaris Dock"],
                "titles": [""], "courts": ["S.D.N.Y."], "years": [1985], "dates": ["1985-05-01"],
                "names_text": "Orion Maritime v. Polaris Dock",
            },
        ]},
    )

    # Walked cases only: U.S. cases, post-CAP stub overruler, and F2d:200:10 (cites overruled US:100:1)
    db.execute(
        "UNWIND $rows AS r CREATE (c:Case) SET c = r",
        {"rows": [
            {"id": "US:100:1", "name": "Alpha v. Beta", "cite": "100 U.S. 1", "first_page": 1,
             "last_page": 29, "date": "1950-01-01", "year": 1950, "court": "U.S.",
             "cited_by": 42, "status": "overruled"},
            {"id": "US:100:30", "name": "Gamma Corp. v. Delta", "title": "Gamma Corporation v. Delta LLC",
             "cite": "100 U.S. 30", "first_page": 30, "last_page": 60, "date": "1950-06-01",
             "year": 1950, "court": "U.S.", "cited_by": 10},
            {"id": "US:600:100", "name": "Overruler v. World", "cite": "600 U.S. 100",
             "first_page": 100, "last_page": 100, "date": "", "year": 2020, "court": "U.S.",
             "cited_by": 0, "stub": True},
            {"id": "F2d:200:10", "name": "Epsilon v. Zeta", "cite": "200 F.2d 10",
             "first_page": 10, "last_page": 20, "date": "1980-02-01", "year": 1980,
             "court": "2d Cir.", "cited_by": 0},
        ]},
    )
    db.execute(
        "UNWIND $rows AS r MATCH (v:Volume {key: r.v}), (c:Case {id: r.c}) CREATE (v)-[:CONTAINS]->(c)",
        {"rows": [
            {"v": "US:100", "c": "US:100:1"},
            {"v": "US:100", "c": "US:100:30"},
            {"v": "F2d:200", "c": "F2d:200:10"},
        ]},
    )
    db.execute(
        "MATCH (a:Case {id: 'US:600:100'}), (b:Case {id: 'US:100:1'}) "
        "CREATE (a)-[:OVERRULES {partial: false, topic: 'test', source: 'test'}]->(b)",
        {},
    )
    db.execute(
        "MATCH (a:Case {id: 'F2d:200:10'}), (b:Case {id: 'US:100:1'}) "
        "CREATE (a)-[:CITES {weight: 4, parenthetical: 'holding alpha applies'}]->(b)",
        {},
    )
    db.execute("CREATE FULLTEXT INDEX volume_names IF NOT EXISTS FOR (v:Volume) ON EACH [v.names_text]", {})
    db.execute("CREATE FULLTEXT INDEX cites_parenthetical IF NOT EXISTS FOR ()-[r:CITES]-() ON EACH [r.parenthetical]", {})
    db.execute(
        "CREATE (m:Meta) SET m = $m",
        {"m": {
            "shape": "hybrid", "pack": "test-hybrid", "built": "2026-11-30",
            "cases": 6, "case_count": 6, "node_cases": 4,
            "citations": 1, "citations_stored": 1, "overrulings": 1, "volumes": 4,
            "common_words": [], "sources": ["test"],
        }},
    )
    db.flush()
    db.close()
    return Store(Path(db_path))


@pytest.fixture(scope="module")
def lookup(graph, tmp_path_factory):
    out = tmp_path_factory.mktemp("lookup") / "store.sqlite"
    build(graph.path, out)
    return open_store(out)


@pytest.fixture(params=["graph", "lookup"])
def hybrid_store(request):
    """Every test below runs on the graph and on the SQLite file made from it."""
    return request.getfixturevalue(request.param)


def test_the_file_gives_the_graphs_rows_for_every_question(graph, lookup):
    ids = ["US:100:1", "US:100:30", "US:600:100", "F2d:200:10", "F2d:200:20", "F2d:200:20.2", "nothing"]
    keys = ["US:100", "F2d:200", "F2d:201", "FSupp:300", "F2d:999"]
    pages = [{"key": k, "page": p} for k in keys for p in (1, 5, 10, 20, 29, 30, 35, 60, 99)]
    in_volume = [{"vkey": k, "id": i} for k in keys for i in ids]
    named = [{"key": k, "word": w} for k in keys for w in ("v.", "kestrel", "zz")]
    asked = {verify._VOLUME: [{"key": k} for k in keys], verify._SPANS["hybrid"]: [{"key": k} for k in keys], verify._AT_PAGE_HYBRID: pages, verify._BY_ID: [{"id": i} for i in ids],
             verify._BY_ID_HYBRID: in_volume, service._CASE_HYBRID: in_volume, verify._PARALLEL: [{"text": "93 S.Ct. 705"}],
             verify._NAMED_IN_VOLUME_PAGES_HYBRID: named, verify._NAMED_IN_VOLUME_HYBRID: named,
             status._OVERRULED_BY: [{"id": i} for i in ids], status.STANDS_ON: [{"id": i} for i in ids],
             service._CASE_NODE: [{"id": i} for i in ids], service._OVERRULES: [{"id": i} for i in ids],
             agent._VOLUME_BY_NAME: [{"q": "kest* AND harb*", "prefixes": ["kest", "harb"]}, {"q": "none*", "prefixes": ["none"]}]}
    asked = {" ".join(q.split()): params for q, params in asked.items()}
    search = " ".join(service._HYBRID_SEARCH.split())  # compared below, through the service
    beside = set(lookup._answers) - set(asked) - {search}  # the case before a page and the case after it
    assert len(beside) == 2 and set(asked) < set(lookup._answers)
    asked.update(dict.fromkeys(beside, pages))
    for query, params in asked.items():
        for p in params:
            assert lookup.query(query, p) == graph.query(query, p), (query, p)


def test_the_file_refuses_what_it_cannot_answer(lookup):
    for query in ("MATCH (c:Case) RETURN count(c)", "MATCH (c:Case) DETACH DELETE c"):
        with pytest.raises(ValueError, match="lookup file"):
            lookup.query(query)
    with pytest.raises(ValueError, match="What-if"):
        lookup.hypothetical([], lambda: None)


def test_research_uses_the_core_graph_when_verdicts_come_from_a_file(monkeypatch, lookup):
    monkeypatch.setenv("REDLINE_STORE", str(lookup.path))
    monkeypatch.delenv("REDLINE_RESEARCH_STORE", raising=False)
    assert store_path() == lookup.path and research_store_path() == DEFAULT_STORE


def test_hybrid_meta_and_page_lookup(hybrid_store):
    assert store_shape(hybrid_store) == "hybrid"
    assert common_words(hybrid_store) == frozenset()
    assert set(coverage(hybrid_store)) == {"U.S.", "F.2d", "F. Supp."}
    meta = hybrid_store.query("MATCH (m:Meta) RETURN m AS meta")[0]["meta"]
    assert meta["case_count"] == 6
    assert meta["node_cases"] == 4

    q = at_page_query(hybrid_store)
    # Boundary page 20 matches 3 cases: ORDER BY first_page DESC, id puts F2d:200:20 before 20.2 before 10
    rows = hybrid_store.query(q, {"key": "F2d:200", "page": 20})
    assert [r["id"] for r in rows] == ["F2d:200:20", "F2d:200:20.2", "F2d:200:10"]
    assert rows[0]["title"] == "Kestrel Aviation Inc. v. Harbor Transit Co."
    assert rows[1]["title"] is None
    assert rows[1]["stub"] is None
    assert rows[0]["cite"] == "200 F.2d 20"

    # Empty volume must not raise on UNWIND range(0, -1)
    assert hybrid_store.query(q, {"key": "F2d:201", "page": 1}) == []


def test_hybrid_by_id_node_wins_and_fallback(hybrid_store):
    # Stub Case node wins over Volume list
    stub = by_id(hybrid_store, "US:600:100")
    assert len(stub) == 1 and stub[0]["stub"] is True

    # Walked Case node returns its node properties
    walked = by_id(hybrid_store, "US:100:1")
    assert len(walked) == 1 and walked[0]["cite"] == "100 U.S. 1"

    # Non-node list-only F2d case falls back to Volume list
    non_node = by_id(hybrid_store, "F2d:200:20")
    assert len(non_node) == 1
    assert non_node[0]["name"] == "Kestrel Aviation v. Harbor Transit"
    assert non_node[0]["cite"] == "200 F.2d 20"
    assert non_node[0]["stub"] is None


def test_hybrid_verify_and_status(hybrid_store):
    # Overruled U.S. node
    r_us = check(hybrid_store, "Alpha v. Beta, 100 U.S. 1.")["citations"][0]
    assert r_us["verdict"] == "VERIFIED" and r_us["status"] == "overruled"

    # Walked F.2d citer -> caution
    r_walked = check(hybrid_store, "Epsilon v. Zeta, 200 F.2d 10.")["citations"][0]
    assert r_walked["verdict"] == "VERIFIED" and r_walked["status"] == "caution"

    # Non-node list-only F.2d -> VERIFIED + good law
    r_list = check(hybrid_store, "Kestrel Aviation v. Harbor Transit, 200 F.2d 20.")["citations"][0]
    assert r_list["verdict"] == "VERIFIED" and r_list["status"] == "good law"
    assert status_of(hybrid_store, {"id": "F2d:200:20"})["status"] == "good law"

    # Fabricated F.2d inside other case -> executable evidence query on hybrid store
    r_fab = check(hybrid_store, "Totally Fake v. Nobody, 200 F.2d 25.")["citations"][0]
    assert r_fab["verdict"] == "FABRICATED"
    ev_q = r_fab["evidence"]["query"]
    assert hybrid_store.query(ev_q["cypher"], ev_q["params"])[0]["id"] == "F2d:200:20"

    # Non-CORE reporter resolved via Reporter.prefix (FSupp) with proves=False
    r_fsupp_ok = check(hybrid_store, "Orion Maritime v. Polaris Dock, 300 F. Supp. 5.")["citations"][0]
    assert r_fsupp_ok["verdict"] == "VERIFIED" and r_fsupp_ok["status"] == "good law"
    r_fsupp_unprov = check(hybrid_store, "Fake v. Party, 300 F. Supp. 7.")["citations"][0]
    assert r_fsupp_unprov["verdict"] == "UNVERIFIABLE"
    assert r_fsupp_unprov.get("reason_code") == "unproven_series"


def test_hybrid_did_you_mean_and_service(hybrid_store, graph):
    hits = did_you_mean(hybrid_store, "Kestrel Aviation v. Harbor Transit")
    assert hits and hits[0]["id"] == "F2d:200:20"

    prev_s, prev_rs = service._store, service._research_store
    try:
        service._store = hybrid_store
        service._research_store = graph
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
