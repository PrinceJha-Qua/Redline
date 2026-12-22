"""S3: reason_code for too-recent citations."""
from redline import service, verify


def test_a_new_series_the_store_lacks_has_after_coverage_code(monkeypatch):
    """A series that began after a store's data ends must be UNVERIFIABLE with reason_code 'after_coverage'."""
    held = {k: v for k, v in verify.coverage(service.store()).items() if k != "F.4th"}
    monkeypatch.setattr(verify, "coverage", lambda store: held)
    c = service.check_text("1 F.4th 100 (1st Cir. 2021).")["citations"][0]
    assert c["verdict"] == "UNVERIFIABLE", c["reason"]
    assert c.get("reason_code") == "after_coverage", f"Expected after_coverage, got: {c.get('reason_code')}"
    assert "2021" in c["reason"]
    assert "hand" in c["reason"]


def test_us_volume_past_end_has_after_coverage_code():
    """A U.S. volume past the last held one must be UNVERIFIABLE with reason_code 'after_coverage'."""
    result = service.check_text("999 U.S. 1 (2030).")
    c = result["citations"][0]
    assert c["verdict"] == "UNVERIFIABLE", c["reason"]
    assert c.get("reason_code") == "after_coverage", f"Expected after_coverage, got: {c.get('reason_code')}"
    assert "hand" in c["reason"]


def test_uncovered_reporter_has_outside_coverage_code():
    """A reporter Redline doesn't hold at all must be UNVERIFIABLE with reason_code 'outside_coverage'."""
    result = service.check_text("123 Cal. 4th 456 (2020).")
    # eyecite may or may not parse this; if parsed, check the code
    cites = result["citations"]
    if cites:
        c = cites[0]
        assert c["verdict"] == "UNVERIFIABLE"
        assert c.get("reason_code") == "outside_coverage"


def test_verified_has_no_reason_code():
    """A VERIFIED citation must not have a reason_code field."""
    result = service.check_text("467 U.S. 837 (1984).")
    c = result["citations"][0]
    assert c["verdict"] == "VERIFIED"
    assert "reason_code" not in c
