"""The landing page states numbers that come from this repository; they must stay true."""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_stated_test_count_matches_the_suite():
    facts = json.loads((ROOT / "web" / "data" / "facts.json").read_text())
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=ROOT,
                         capture_output=True, text=True).stdout
    collected = int(re.search(r"(\d+) tests? collected", out).group(1))
    assert facts["tests"] == collected, "run: python scripts/site_facts.py"
    html = (ROOT / "web" / "index.html").read_text()
    assert f'<span id="box-tests">{collected}</span>' in html, "update the fallback count in web/index.html"
