"""Small stores for tests, written the way the build writes the real ones (ingest/store_file.py)."""
from ingest.store_file import Writer
from redline.store import Store

REPORTERS = {"U.S.": ("US", "United States Reports"), "F.2d": ("F2d", "Federal Reporter, Second Series"), "F. Supp.": ("FSupp", "Federal Supplement")}
COURTS = [("U.S.", "Supreme Court of the United States", "supreme"),
          ("2d Cir.", "United States Court of Appeals for the Second Circuit", "appeals"),
          ("S.D.N.Y.", "United States District Court for the Southern District of New York", "other")]


def case(first, last, name, court, year, title=None, **more):
    return {"first_page": first, "last_page": last, "name": name, "title": title, "court": court, "year": year, "date": f"{year}-01-01", **more}


def volume(reporter, vol, cases, **more):
    return {"key": f"{REPORTERS[reporter][0]}:{vol}", "reporter": reporter, "vol": vol, "first_page": min((c["first_page"] for c in cases), default=0),
            "last_page": max((c["last_page"] for c in cases), default=0), "cases": len(cases), "order_pages": [], "cited_starts": [],
            "audit_ok": True, "complete": True, "proves": True, **more}, cases


def write(path, volumes, stubs=(), overrules=(), cites=(), proves=("U.S.", "F.2d")):
    """`overrules` and `cites` start with the ids of two cases."""
    w, number = Writer(path), {}
    for about, cases in volumes:
        for n, c in enumerate(cases, w.volume(about, cases)):
            number[c.get("id") or f"{about['key']}:{c['first_page']}"] = n
    number.update((c["id"], w.stub(c)) for c in stubs)
    for new, old, partial in overrules:
        w.overrules(number[new], number[old], partial, "test", "test")
    w.cites([(number[a], number[b], weight, words) for a, b, weight, words in cites])
    for case_id in {x for row in (*overrules, *cites) for x in row[:2]}:
        w.walk(case_id, number[case_id])
    for abbr, (prefix, name) in REPORTERS.items():
        mine = [about for about, _ in volumes if about["reporter"] == abbr]
        years = [c["year"] for about, cases in volumes if about["reporter"] == abbr for c in cases]
        w.reporter({"abbr": abbr, "prefix": prefix, "name": name, "first_vol": min(v["vol"] for v in mine), "last_vol": max(v["vol"] for v in mine),
                    "volumes": len(mine), "first_year": min(years), "last_year": max(years), "complete": True, "proves": abbr in proves, "source": "test"})
    w.courts(COURTS)
    w.finish({"pack": "test", "built": "2026-11-30", "cases": len(number), "citations": len(cites), "citations_stored": len(cites),
              "overrulings": len(overrules), "volumes": len(volumes), "common_words": [], "sources": ["test"]})
    return Store(path)
