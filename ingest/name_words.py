"""How common the commonest words of case names are, for redline/verify.py to weigh a name by.

    python -m ingest.name_words      # the all-cases store -> data/name_words.json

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
    graph = store()
    for key in [r["key"] for r in graph.query("MATCH (v:Volume) RETURN v.key AS key")]:
        for row in graph.query("MATCH (v:Volume {key: $key}) RETURN v.names AS names, v.titles AS titles", {"key": key}):
            names, titles = row["names"] or [], row["titles"] or []
            for i, name in enumerate(names):
                cases += 1
                count.update(set(name_tokens(f"{name} {titles[i] if i < len(titles) else ''}")))
    words = {w: round(n / cases, 5) for w, n in count.most_common() if n / cases >= RAREST}
    OUT.write_text(json.dumps({"cases": cases, "share": words}, indent=0) + "\n", encoding="utf-8")
    print(f"{cases:,} cases, {len(words)} words -> {OUT}")


if __name__ == "__main__":
    main()
