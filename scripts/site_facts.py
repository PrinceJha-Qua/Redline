"""Write web/data/facts.json: numbers the landing page shows that come from the repository itself.

    python scripts/site_facts.py

tests: how many tests pytest collects. Run it after adding or removing tests.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    out = subprocess.run([sys.executable, "-m", "pytest", "--collect-only", "-q"], cwd=ROOT,
                         capture_output=True, text=True).stdout
    m = re.search(r"(\d+) tests? collected", out)
    if not m:
        sys.exit("pytest did not report a test count:\n" + out[-2000:])
    facts = {"tests": int(m.group(1))}
    path = ROOT / "web" / "data" / "facts.json"
    path.write_text(json.dumps(facts, indent=1) + "\n")
    print(f"{path.relative_to(ROOT)}: {facts}")


if __name__ == "__main__":
    main()
