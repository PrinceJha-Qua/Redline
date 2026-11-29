"""S3: reason_code for too-recent citations."""
import pytest
from redline import service


def test_f4th_is_unverifiable_with_after_coverage_code():
    """F.4th (2021 onward) must be UNVERIFIABLE with reason_code 'after_coverage'."""
    result = service.check_text("1 F.4th 100 (1st Cir. 2021).")
    c = result["citations"][0]
    assert c["verdict"] == "UNVERIFIABLE", c["reason"]
    assert c.get("reason_code") == "after_coverage", f"Expected after_coverage, got: {c.get('reason_code')}"
    assert "2021" in c["reason"]
    assert "F.3d" in c["reason"]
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
