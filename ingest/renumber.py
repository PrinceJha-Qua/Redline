"""Right the page numbers of cases that the Caselaw Access Project numbers wrongly.

    python -m ingest.renumber [--store FILE]     # move the cases of a store to the pages courts cite

Each case in the project's metadata has a `first_page`, read from the scan, and an official citation. In some volumes the two part: 350 F.3d
is 52 pages off from page 132 on, and the scans of six early volumes of the U.S. Reports are of another printing, so that Johnson v.
M'Intosh, 21 U.S. 543, stood at page 240. data/renumbered.json lists, for each volume, the cases to move:
[first page in the scan, name, first page, last page, 1 if the last page is a guess].

A difference alone proves nothing: in 482 F.3d the scan is right and the citation wrong. So a case is on the list only when
- it is in a run of 5 or more that differ, with citations that rise along with them, and courts cite at least 4 of those new pages as the
  start of a case, and hardly ever an old one; for the U.S. Reports, whose old volumes few courts cite, each run was checked by hand; or
- two or more later opinions call it by its name at the new page, and none at the old one.
In 6 U.S. most of these citations are one page high, and the list has the page courts cite.
In 657 and 315 F.3d, 934 F.2d, 736 S.W.2d and 94 P.3d both numbers are wrong. There the pages courts cite show the shift on their own.

A case keeps its id, which other files use and which names the page of the scan. Running this twice changes nothing.
"""
import argparse
import json
import re
from pathlib import Path

from ingest.store_file import Writer
from redline.citations import names_agree

ROOT = Path(__file__).resolve().parents[1]
MOVED = ROOT / "data" / "renumbered.json"


def _merge(db, extra, n):
    """One case in two rows: everything that points at `extra` now points at `n`."""
    if not db.execute("SELECT 1 FROM printed WHERE n = ?", (extra,)).fetchone():
        return
    db.execute("UPDATE printed SET status = coalesce(status, (SELECT status FROM printed WHERE n = ?)) WHERE n = ?", (extra, n))
    for table, column in (("overrules", "new"), ("overrules", "old"), ("cites", "citing"), ("cites", "cited"), ("walked", "n"), ("parallels", "printed")):
        db.execute(f"UPDATE {table} SET {column} = ? WHERE {column} = ?", (n, extra))
    db.execute("INSERT INTO cited (n, times) SELECT ?, times FROM cited WHERE n = ? ON CONFLICT (n) DO UPDATE SET times = max(times, excluded.times)", (n, extra))
    db.execute("DELETE FROM cited WHERE n = ?", (extra,))
    db.execute("DELETE FROM printed WHERE n = ?", (extra,))


def apply(db, moved):
    """Move the cases in an open store. -> how many moved."""
    done = 0
    for key, cases in moved.items():
        volume = db.execute("SELECT n, first_case, last_case, order_pages, cited_starts FROM volumes WHERE key = ?", (key,)).fetchone()
        if not volume:
            continue
        n, a, b, orders, strays = volume
        here = db.execute("SELECT n, coalesce(id, ? || ':' || first_page), name, title, first_page, sure_last, cluster FROM printed WHERE n BETWEEN ? AND ?", (key, a, b)).fetchall()
        by_scan = {}
        for row in here:
            if row[6] is None:  # not one that ingest/missing_us.py added at its right page
                by_scan.setdefault((int(re.match(r"\d+", row[1].split(":")[2])[0]), row[2]), []).append(row)
        orders, left, added = set(json.loads(orders or "[]")), set(), set()
        for first, name, real, last, guess in cases:
            row = (by_scan.get((first, name)) or [None]).pop(0)
            if row is None:  # an order: the store has only its page
                left.add(first)
                added.update(range(real, last + 1))
                continue
            done += row[4] != real
            db.execute("UPDATE printed SET first_page = ?, last_page = ?, id = ?, sure_last = ? WHERE n = ?", (real, last, row[1], real if guess else None, row[0]))
            for other in here:  # added because the scan had this case on another page
                if other[6] is not None and other[4] == real and names_agree(other[2], f"{name}\t{row[3] or ''}"):
                    _merge(db, other[0], row[0])
        starts = {p for p, in db.execute("SELECT first_page FROM printed WHERE n BETWEEN ? AND ?", (a, b))}
        first, last, count = db.execute("SELECT min(first_page), max(last_page), count(*) FROM printed WHERE n BETWEEN ? AND ?", (a, b)).fetchone()
        orders = (orders - left) | added
        db.execute("UPDATE volumes SET first_page = ?, last_page = ?, cases = ?, order_pages = ?, cited_starts = ? WHERE n = ?",
                   (first, max([last, *orders]), count, json.dumps(sorted(orders)), json.dumps(sorted(set(json.loads(strays or "[]")) - starts)), n))
    return done


def main():
    ap = argparse.ArgumentParser(description="Move the cases that the source numbers wrongly to the pages courts cite.")
    ap.add_argument("--store", default=str(ROOT / "data" / "redline-us.sqlite"))
    args = ap.parse_args()
    w = Writer(args.store, extend=args.store)
    before = w.one("SELECT count(*) FROM printed")
    done = apply(w.db, json.loads(MOVED.read_text(encoding="utf-8")))
    meta = {k: json.loads(v) for k, v in w.db.execute("SELECT name, value FROM meta")}
    gone = before - w.one("SELECT count(*) FROM printed")
    size = w.finish({**meta, "cases": meta["cases"] - gone})
    print(f"{args.store}: {done:,} cases moved, {gone} listed twice, {size:.0f} MB")


if __name__ == "__main__":
    main()
