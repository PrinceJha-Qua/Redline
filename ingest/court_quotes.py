"""The wordings that several courts quote from a case, small enough to ship: data/opinions/court_quotes.db.

The full file, table q(k, w, n), is read out of CourtListener's public opinions: a case ("550 US 544"), words two or more opinions
put in quotation marks and credit to it, and how many opinions. This keeps the wordings of 3 or more opinions for the Supreme Court
and the cases whose text Redline ships, and of 6 or more for the rest.

    python -m ingest.court_quotes FULL.sqlite
"""
import sqlite3
import sys
import zlib
from collections import Counter
from contextlib import closing
from itertools import groupby
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "data" / "opinions" / "court_quotes.db"


def write(rows, out):
    """rows: (case, words, how many opinions), sorted by case. Each case is one compressed row, with a shared dictionary of common words."""
    cases = [(k, "\n".join(f"{n} {w}" for _, w, n in sorted(g, key=lambda r: (-r[2], r[1])))) for k, g in groupby(rows, key=lambda r: r[0])]
    grams = Counter()
    for _, text in cases:
        for line in text.split("\n"):
            words = line.split(" ")[1:]
            grams.update(" ".join(words[i:i + 4]) for i in range(0, len(words) - 3, 2))
    shared = " ".join(g for g, _ in reversed(grams.most_common(1500))).encode()[-32000:]
    Path(out).unlink(missing_ok=True)
    with closing(sqlite3.connect(out)) as db:
        db.execute("CREATE TABLE shared (words BLOB NOT NULL)")
        db.execute("CREATE TABLE quoted (k TEXT PRIMARY KEY, body BLOB NOT NULL) WITHOUT ROWID")
        db.execute("INSERT INTO shared VALUES (?)", (shared,))
        for k, text in cases:
            z = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_DEFAULT_STRATEGY, shared) if shared else zlib.compressobj(9, zlib.DEFLATED, -15)
            db.execute("INSERT INTO quoted VALUES (?, ?)", (k, z.compress(text.encode()) + z.flush()))
        db.commit()
        db.execute("VACUUM")
    return len(cases)


def main(full):
    with closing(sqlite3.connect(f"{(OUT.parent / 'core.sqlite').as_uri()}?mode=ro", uri=True)) as db:
        core = {"{1} {0} {2}".format(*i.split(":")[:3]) for i, in db.execute("SELECT id FROM opinions")}
    with closing(sqlite3.connect(f"{Path(full).resolve().as_uri()}?mode=ro", uri=True)) as db:
        rows = [r for r in db.execute("SELECT k, w, n FROM q WHERE n >= 3 ORDER BY k") if r[2] >= 6 or r[0] in core or r[0].split(" ")[1] == "US"]
    print(f"{len(rows):,} wordings of {write(rows, OUT):,} cases, {OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main(sys.argv[1])
