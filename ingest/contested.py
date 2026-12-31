"""Pages where courts name another case than Redline's page map does.

    python -m ingest.contested attested.tsv.gz      # ingest/attest.py's list -> data/contested.txt.gz

Before Redline calls a citation fabricated it looks here. When two court opinions have cited a case by the same name at the
same page, the map may lack a case (a withdrawn opinion, two orders on a page) and the citation is left for a person. That
never verifies anything: courts copy each other's typing errors. The list was read from opinions that do not discuss invented
citations, and without the one opinion in 20 kept for testing. One opinion alone is not enough: it may quote a fake without saying
so, as one does with the "Miller v. United Airlines, 174 F.3d 366" of Mata v. Avianca.

Each line: a volume, a page, and the names courts gave as their words ("F3d:447 324 jordan alternative res").
"""
import collections
import gzip
import sys
from pathlib import Path

from ingest.courtlistener import REPORTERS
from redline.citations import is_caption, name_tokens, names_agree
from redline.service import store as open_store
from redline.verify import common_words, coverage

# Opinions that courts withdrew and replaced, so that the bound volume prints another case at the page they were cited at
WITHDRAWN = ["F3d:172 223 laborers local 17 health benefit fund philip morris", "F3d:186 102 gonzales national broadcasting",
             "F3d:846 1034 syed", "F3d:211 338 harter iowa grain", "F3d:659 495 juarez aguilar", "F3d:790 125 espinoza dimon"]
OUT = Path(__file__).resolve().parents[1] / "data" / "contested.txt.gz"


def main(path):
    store = open_store()
    common = common_words(store)
    proves = {r["prefix"] for r in store.query("SELECT prefix, proves FROM reporters") if r["proves"] is not False}
    said = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(set)))
    with gzip.open(path, "rt") as f:
        for line in f:
            rep, vol, page, name, *_, citing = line.rstrip("\n").split("\t")
            if REPORTERS.get(rep) in proves and (" v. " in name or is_caption(name)):
                said[f"{REPORTERS[rep]}:{vol}"][int(page)][name].add(citing)
    kept = []
    for key in sorted(said):
        there = collections.defaultdict(list)
        for c in store.query("SELECT name, title, first_page, last_page FROM cases WHERE volume = :key", {"key": key}):
            full, a = f"{c['name']}\t{c['title'] or ''}", c["first_page"]
            for p in range(a, min(c["last_page"], a + 400) + 1):
                if p in said[key]:
                    there[p].append((full, set(name_tokens(full))))
        for page, names in said[key].items():
            for words in {tuple(name_tokens(n)): n for n in names}.items():
                tokens, name = words
                if not tokens or not there[page] or any(sum(t in real and t not in common for t in tokens) for _, real in there[page]) \
                        or any(names_agree(name, full, common) for full, _ in there[page]):
                    continue
                if len(set().union(*(by for other, by in names.items() if other == name or names_agree(name, other, common)))) < 2:
                    continue
                kept.append(f"{key} {page} {' '.join(tokens[:12])}")
    with open(OUT, "wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=9) as f:
        f.write(("\n".join(sorted({*kept, *WITHDRAWN})) + "\n").encode())
    print(f"{len(set(kept)):,} names -> {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main(sys.argv[1])
