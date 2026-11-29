"""F.2d is in COVERED but absent from the core store: every F.2d citation must be UNVERIFIABLE,
never FABRICATED, and the reason must say 'outside Redline's data', not 'after volume ?'.
"""
import pytest

from redline import service


@pytest.mark.parametrize("citation", [
    "1 F.2d 1",
    "123 F.2d 456",
    "999 F.2d 1",
    "500 F.2d 999",
])
def test_f2d_on_core_store_is_unverifiable_not_fabricated(citation):
    result = service.check_text(citation)
    c = result["citations"][0]
    assert c["verdict"] == "UNVERIFIABLE", f"Expected UNVERIFIABLE, got {c['verdict']}: {c['reason']}"
    assert "outside Redline's data" in c["reason"], (
        f"Expected 'outside Redline's data' in reason, got: {c['reason']}"
    )
    assert "after volume ?" not in c["reason"], (
        f"Got bad 'after volume ?' wording: {c['reason']}"
    )
