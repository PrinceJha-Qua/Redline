"""Open every court's document again and check that Redline's quotes are still in it, word for word.

    python scripts/check_court_rules.py [id ...]        # needs pdftotext (poppler-utils) and network access

Run it before changing "checked" in data/court_rules/rules.json. Exits 1 when a document changed, is gone, or no
longer contains a quote: read that document again by hand. Nothing is written.
"""
import hashlib
import html
import json
import re
import subprocess
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from redline.rules import normalise  # noqa: E402


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; court-rule-reader)"})
    for last in (False, False, True):  # court servers drop connections now and then
        try:
            with urllib.request.urlopen(request, timeout=60) as r:
                return r.read()
        except OSError:
            if last:
                raise
            time.sleep(3)


def text_of(data):
    if data[:4] == b"%PDF":
        text = subprocess.run(["pdftotext", "-layout", "-", "-"], input=data, capture_output=True, check=True).stdout.decode()
        return re.sub(r"(?m)^[ \f]*\d{1,2}(?= |$)", "", text)  # pleading line numbers and page numbers
    return html.unescape(re.sub(r"<[^>]+>", "", data.decode("utf-8", "replace")))


def check(rule):
    source = rule["source"]
    if not source["read"]:
        return "never read"
    if source["kind"] == "script":
        return "OPEN IN A BROWSER: the page is built by a script"
    try:
        data = fetch(rule["url"])
    except OSError as e:
        return f"COULD NOT OPEN: {e}"
    if source.get("sha256") == hashlib.sha256(data).hexdigest():
        return "same document"
    text = normalise(text_of(data))
    missing = [q for q in rule["quote"] if normalise(q) not in text]
    if missing:
        return f"CHANGED: no longer says “{missing[0][:90]}…”"
    return "quotes still there" if source["kind"] == "page" else "CHANGED: new document, but the quotes are still in it"


def main(only):
    rules = json.loads((ROOT / "data" / "court_rules" / "rules.json").read_text(encoding="utf-8"))["rules"]
    rules = [r for r in rules if not only or r["id"] in only]
    bad = 0
    with ThreadPoolExecutor(8) as pool:
        for rule, result in zip(rules, pool.map(check, rules)):
            bad += result[0].isupper()
            print(f"{rule['id']:<22} {result}{'' if result[0].islower() and result != 'never read' else ': ' + rule['url']}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(set(sys.argv[1:])))
