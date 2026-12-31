"""S1: two-store routing. With both REDLINE_STORE and REDLINE_RESEARCH_STORE set to the core store,
find_authority and check_text must still answer correctly.
"""
import os
import importlib
import pytest

CORE = str(__import__("pathlib").Path(__file__).resolve().parents[1] / "data" / "redline-us.sqlite")


def _reload_service():
    """Reload service (and its module-level singletons) with current env."""
    import redline.service as svc
    import redline.store as st
    import redline.verify as v
    svc._store = None
    svc._research_store = None
    # Clear lru_cache on common_words / coverage so they re-query the new store
    v.common_words.cache_clear()
    v.coverage.cache_clear()
    return svc


@pytest.fixture(autouse=True)
def _restore_env(monkeypatch):
    """Ensure env-vars and module singletons are cleaned up after every test."""
    yield
    import redline.service as svc
    import redline.verify as v
    svc._store = None
    svc._research_store = None
    v.common_words.cache_clear()
    v.coverage.cache_clear()


def test_check_text_works_with_both_vars_set(monkeypatch):
    monkeypatch.setenv("REDLINE_STORE", CORE)
    monkeypatch.setenv("REDLINE_RESEARCH_STORE", CORE)
    svc = _reload_service()
    result = svc.check_text("467 U.S. 837")
    assert result["citations"][0]["verdict"] == "VERIFIED"


def test_find_authority_works_with_both_vars_set(monkeypatch):
    monkeypatch.setenv("REDLINE_STORE", CORE)
    monkeypatch.setenv("REDLINE_RESEARCH_STORE", CORE)
    svc = _reload_service()
    result = svc.find_authority("agency deference")
    assert "authorities" in result


def test_same_store_object_when_paths_equal(monkeypatch):
    """When both vars point to the same path, only one Store is opened (identical object)."""
    monkeypatch.setenv("REDLINE_STORE", CORE)
    monkeypatch.setenv("REDLINE_RESEARCH_STORE", CORE)
    svc = _reload_service()
    _ = svc.store()
    _ = svc.research_store()
    assert svc._store is svc._research_store
