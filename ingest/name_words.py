"""How common the commonest words of case names are, for redline/verify.py to weigh a name by.

    python -m ingest.name_words      # the store of REDLINE_STORE, the all-cases one -> data/name_words.json

A word shared by a brief's name and a real one is worth log2(1 / its share of all cases) bits. Only words in at least
one case in 512 are listed: any other word is worth nine bits or more.
"""
import collections
import json
from pathlib import Path

from redline.citations import name_tokens
from redline.service import store

OUT = Path(__file__).resolve().parents[1] / "data" / "name_words.json"
RAREST = 1 / 512


def main():
    count, cases = collections.Counter(), 0
    source = store()
    for (key,) in map(dict.values, source.query("SELECT key FROM volumes")):
        for row in source.query("SELECT name, title FROM cases WHERE volume = :key", {"key": key}):
            cases += 1
            count.update(set(name_tokens(f"{row['name']} {row['title'] or ''}")))
    words = {w: round(n / cases, 5) for w, n in count.most_common() if n / cases >= RAREST}
    OUT.write_text(json.dumps({"cases": cases, "share": words}, indent=0) + "\n", encoding="utf-8")
    print(f"{cases:,} cases, {len(words)} words -> {OUT}")


if __name__ == "__main__":
    main()
