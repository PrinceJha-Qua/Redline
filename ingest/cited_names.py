"""Other names courts give a case: "Shapiro v. Department of Justice" for "Ryan Shapiro v. DOJ", 944 F.3d 940.

    python -m ingest.cited_names      # ingest/attest.py's list -> data/cited_names.txt.gz

A caption can be printed one way and cited another: an agency by its initials, a later party in place of the first, a person's given name.
Redline then sees that only one party fits and leaves the citation to a person. Here are the names that opinions in at least LAWSUITS separate
lawsuits give the case that starts at a page, when one party fits and the other does not. A name that courts use more at another page of the
reporter is left out: 502 U.S. 62 is Estelle v. McGuire, and the opinions that call it Estelle v. Gamble are mistaken. Names that share no party are in
data/contested.txt.gz, which verifies nothing.

Each line: a case id, a tab, and a name. It was read from opinions that do not discuss invented citations, and without the one opinion
in 20 kept for testing.
"""
import collections
import gzip
import re
from pathlib import Path

from ingest.courtlistener import RAW, REPORTERS
from redline.citations import is_caption, name_tokens, names_agree
from redline.service import store as open_store
from redline.verify import _one_party, _other_party, common_words, nearly

LAWSUITS = 3
_JUNK = re.compile(r"[\"“”:]|^\d|\.\s+(?:See|The|In)\b")  # words of the sentence before, or of a page header
OUT = Path(__file__).resolve().parents[1] / "data" / "cited_names.txt.gz"


def main():
    store = open_store()
    common = common_words(store)
    lawsuit = {}
    with gzip.open(RAW / "clusters.tsv.gz", "rt") as f:
        for line in f:
            x = line.split("\t")
            if x[1] >= "2020":
                lawsuit[x[0]] = x[5]
    said = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(set)))
    with gzip.open(RAW / "attested.tsv.gz", "rt") as f:
        for line in f:
            rep, vol, page, name, *_, citing = line.rstrip("\n").split("\t")
            if " v. " in name and not _JUNK.search(name) and not is_caption(name) and len(name) < 120:
                said[f"{REPORTERS[rep]}:{vol}"][int(page)][name].add(lawsuit.get(citing, citing))
    most = {}  # (reporter, name) -> the most lawsuits that cite it at one page: "Estelle v. Gamble" belongs at 429 U.S. 97
    for key, pages in said.items():
        for page, names in pages.items():
            for name, by in names.items():
                spelled = key.split(":")[0], " ".join(name_tokens(name))
                most[spelled] = max(most.get(spelled, (0,)), (len(by), key, page))
    kept = []
    for key in sorted(said):
        there = collections.defaultdict(list)
        for c in store.query("SELECT id, name, title, first_page FROM cases WHERE volume = :key", {"key": key}):
            there[c["first_page"]].append(c)
        for page, names in said[key].items():
            cases = there.get(page, ())
            if len(cases) != 1:  # several on a page: the other name may be another case's
                continue
            case = cases[0]
            groups = {}
            for name, by in names.items():
                tokens = " ".join(name_tokens(name))
                groups.setdefault(tokens, [name, set()])[1].update(by)
            for name, by in groups.values():
                best = most[key.split(":")[0], " ".join(name_tokens(name))]
                if len(by) < LAWSUITS or best[1:] != (key, page):
                    continue
                full = (case["name"], case["title"])
                agrees = names_agree(name, "\t".join(x for x in full if x), common)
                if (agrees and _other_party([name], case, common) or not agrees and _one_party([name], case)) and not nearly(name, full):
                    kept.append(f"{case['id']}\t{name}")
    with open(OUT, "wb") as raw, gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0, compresslevel=9) as f:
        f.write(("\n".join(sorted(kept)) + "\n").encode())
    print(f"{len(kept):,} names -> {OUT} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
