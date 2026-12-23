"""Write web/data/facts.json: numbers the landing page shows that come from the repository itself.

    python scripts/site_facts.py

tests:      how many tests pytest collects. Run this after adding or removing tests.
all_cases:  the scale of the all-cases store (cases, citations, volumes, overrulings, reporters, years).
            Read from the store's Meta node when data/packs/redline-us-all-hybrid is on this machine;
            otherwise the values already in facts.json are kept.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FACTS = ROOT / "web" / "data" / "facts.json"
ALL_CASES = ROOT / "data" / "packs" / "redline-us-all-hybrid"


def test_count():
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=ROOT,
                         capture_output=True, text=True).stdout
    m = re.search(r"(\d+) tests? collected", out)
    if not m:
        sys.exit("pytest did not report a test count:\n" + out[-2000:])
    return int(m.group(1))


def store_meta(path):
    sys.path.insert(0, str(ROOT))
    from redline.store import Store
    store = Store(path)
    meta = store.query("MATCH (m:Meta) RETURN m AS meta")[0]["meta"]
    facts = {k: meta[k] for k in ("cases", "citations", "volumes", "overrulings") if meta.get(k) is not None}
    return facts | store.query("MATCH (r:Reporter) RETURN count(r) AS reporters, min(r.first_year) AS first_year, "
                               "max(r.last_year) AS last_year")[0]


def main():
    old = json.loads(FACTS.read_text()) if FACTS.exists() else {}
    all_cases = dict(old.get("all_cases", {}))
    if ALL_CASES.exists():
        all_cases.update(store_meta(ALL_CASES))
    facts = {"tests": test_count(), "all_cases": all_cases}
    FACTS.write_text(json.dumps(facts, indent=1) + "\n")
    print(f"{FACTS.relative_to(ROOT)}: {facts}")


if __name__ == "__main__":
    main()
