"""Write web/data/coverage.json, the numbers on the coverage page, from bench/results/coverage.json.

    python scripts/site_coverage.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def row(name, x):
    return {"name": name, "citations": x["citations"], "verified": x["verified"], "lawsuit": round(x["answers"].get("lawsuit found", 0) / x["citations"], 4)}


def main():
    r = json.loads((ROOT / "bench" / "results" / "coverage.json").read_text())
    old = ROOT / "web" / "data" / "coverage.json"
    out = {"opinions": r["opinions"], "citations": r["citations"], "verified": r["verified"],
           "lawsuit": round(r["answers"].get("lawsuit found", 0) / r["citations"], 4), "flagged": len(r["flagged"]),
           "flagged_note": (json.loads(old.read_text()) if old.exists() else {}).get("flagged_note", ""),  # written by hand after reading them
           "kinds": [row(k, x) for k, x in r["by_kind"].items()], "reporters": [row(k, x) for k, x in list(r["by_reporter"].items())[:25]]}
    old.write_text(json.dumps(out, indent=1) + "\n")
    print(f"{out['verified']:.1%} of {out['citations']:,}")


if __name__ == "__main__":
    main()
