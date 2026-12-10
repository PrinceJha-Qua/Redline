"""Tests for the 401-reporter registry (data/reporters_all.json and ingest/reporters_all.py)."""
from ingest import reporters_all
from redline.citations import extract


def test_prefixes_are_unique_and_alphanumeric():
    rows = reporters_all.load()
    assert len(rows) == 401
    prefixes = [r["prefix"] for r in rows]
    assert len(prefixes) == len(set(prefixes))
    for p in prefixes:
        assert p and p.isalnum(), f"Invalid prefix: {p!r}"


def test_core_reporters_map_as_before():
    cov = reporters_all.covered()
    assert cov["U.S."] == "US"
    assert cov["F.3d"] == "F3d"
    assert cov["F.2d"] == "F2d"


def test_a_reporter_proves_fakes_only_with_a_clean_false_alarm_benchmark():
    """No reporter may call a citation FABRICATED unless a false-alarm run on real citations to it,
    committed under bench/results/, shows 0 Redline errors (U.S. and F.3d: the standard runs)."""
    import json
    from pathlib import Path
    rows = reporters_all.load()
    proving = {r["slug"] for r in rows if r["proves"]}
    assert proving == reporters_all.PROVES_SLUGS
    results = Path(__file__).resolve().parents[1] / "bench" / "results"
    for r in rows:
        if not r["proves"] or r["slug"] in ("us", "f3d"):
            continue
        run = json.loads((results / f"false_alarms-{r['prefix']}.json").read_text())
        assert run["redline_errors"] == 0 and run["citations"] >= 1500, r["prefix"]


def test_every_parsed_unambiguous_reporter_samples_resolve_to_own_prefix():
    cov = reporters_all.covered()
    for r in reporters_all.load():
        if not r["parsed"] or r.get("ambiguous"):
            continue
        assert r["samples"], f"No samples for {r['slug']}"
        for s in r["samples"]:
            cites = extract(s)
            assert cites, f"{r['slug']}: sample {s!r} failed to extract"
            rep = cites[0]["reporter"]
            assert cov.get(rep) == r["prefix"], (
                f"{r['slug']}: sample {s!r} extracted reporter {rep!r} -> {cov.get(rep)!r}, "
                f"expected {r['prefix']!r}"
            )


def test_ambiguous_eyecite_names_stay_excluded_from_covered():
    rows = reporters_all.load()
    cov = reporters_all.covered()
    for r in rows:
        if r.get("ambiguous"):
            assert r["eyecite"] not in cov
