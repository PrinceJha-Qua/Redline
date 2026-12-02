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


def test_proves_only_for_us_and_f3d():
    proving = {r["slug"] for r in reporters_all.load() if r["proves"]}
    assert proving == {"us", "f3d"}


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
