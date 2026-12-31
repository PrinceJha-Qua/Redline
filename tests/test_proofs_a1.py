"""Tests for A1: volumes.audit_ok and benchmark-only REDLINE_TRY_PROVES override."""
import pytest

from redline.verify import check

from .stores import case, volume, write


@pytest.fixture(scope="module")
def try_proves_store(tmp_path_factory):
    unproven = {"complete": False, "proves": False}
    return write(tmp_path_factory.mktemp("try_proves") / "store.sqlite", [
        volume("U.S.", 100, [case(1, 50, "Alpha v. Beta", "U.S.", 1950)]),
        volume("F.2d", 200, [case(10, 50, "Kestrel Aviation v. Harbor Transit", "2d Cir.", 1980)], **unproven),
        volume("F.2d", 201, [case(10, 50, "Delta v. Epsilon", "2d Cir.", 1980)], audit_ok=False, **unproven),
        volume("F. Supp.", 300, [case(5, 25, "Orion Maritime v. Polaris Dock", "S.D.N.Y.", 1985)], **unproven),
    ], proves=("U.S.",))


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
