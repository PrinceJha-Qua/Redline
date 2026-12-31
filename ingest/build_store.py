"""Build a Redline store from Caselaw Access Project data: one SQLite file with reporters, volumes, cases and what cites what.

    python -m ingest.build_store                    # core store        -> data/redline-us.sqlite
    python -m ingest.build_store --pack all         # every reporter    -> data/redline-us-all.sqlite

ingest/store_file.py lists the tables. Both stores hold every case's page range, the Supreme Court citation network and each F.3d
citation to a Supreme Court case, with the court's parenthetical. The core store holds U.S. Reports and F.3d. The all-cases store holds
every reporter, and for the others the citations into overruled cases, which is what the good-law status reads.
"""
import argparse
import functools
import gzip
import json
import multiprocessing as mp
import re
import time
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

from ingest.store_file import Writer
from redline.citations import name_tokens
from redline.verify import COMMON_SHARE

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "cap"
OVERRULINGS = ROOT / "data" / "overrulings.json"
AUDIT = ROOT / "data" / "pagemap_audit.json"  # from bench/pagemap_audit.py
MISSING = ROOT / "data" / "us_missing.json"  # from ingest/missing_us.py
MOVED = ROOT / "data" / "renumbered.json"  # see ingest/renumber.py
UNTRUSTED_AT = 2       # court-cited start pages that fall inside another case before a volume is untrusted
UNTRUSTED_ORPHANS = 10  # court-cited start pages with no case at all: the volume is missing cases

CORE = {
    # min_words: U.S. Reports volumes list thousands of one-line orders ("certiorari denied").
    # Those are kept as order pages on the volume, not as cases.
    "us": {"abbr": "U.S.", "prefix": "US", "name": "United States Reports", "min_words": 300, "level": "supreme", "proves": True},
    "f3d": {"abbr": "F.3d", "prefix": "F3d", "name": "Federal Reporter, Third Series", "min_words": 0, "level": "appeals", "proves": True},
}
PACKS = {"core": ROOT / "data" / "redline-us.sqlite", "all": ROOT / "data" / "redline-us-all.sqlite"}
NETWORK = ("us", "f3d")  # their citations to the Supreme Court are kept whole; the research tools read them
PAREN_MAX = 200
SOURCE = "Caselaw Access Project, Harvard Law School Library"


def _page(text, last=False):
    nums = re.findall(r"\d+", str(text or ""))
    return int(nums[-1 if last else 0]) if nums else None


def _clean_cite(text):
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("U. S.", "U.S.").replace("S. Ct.", "S.Ct.").replace("L. Ed.", "L.Ed.")


def _vol_num(path):
    m = re.match(r"\d+", path.name)
    return int(m.group())


def _vol_groups(directory):
    """Group volume files in `directory` by leading volume number, preferring .json over .json.gz per folder."""
    by_folder = {}
    if not directory.exists():
        return []
    for p in directory.glob("[0-9]*.json"):
        by_folder[p.name[:-5]] = p
    for p in directory.glob("[0-9]*.json.gz"):
        by_folder.setdefault(p.name[:-8], p)
    grouped = defaultdict(list)
    for folder in sorted(by_folder, key=lambda f: (_vol_num(by_folder[f]), len(f), f)):
        p = by_folder[folder]
        grouped[_vol_num(p)].append(p)
    return [(vol, grouped[vol]) for vol in sorted(grouped)]


def _read_json(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(path.read_text())


def _parse_volume(vol, paths, spec):
    """Parse one volume (possibly split across multiple files like 138 and 138-2)."""
    v = {"key": f"{spec['prefix']}:{vol}", "reporter": spec["abbr"], "vol": vol, "first_page": None,
         "last_page": 0, "cases": 0, "order_pages": set(), "first_year": 9999, "last_year": 0}
    by_page = defaultdict(list)
    for path in paths:
        for r in _read_json(path):
            first, last = _page(r.get("first_page")), _page(r.get("last_page"), last=True)
            if first is None:
                continue
            last = max(last or first, first)
            v["first_page"] = first if v["first_page"] is None else min(v["first_page"], first)
            v["last_page"] = max(v["last_page"], last)
            year = int((r.get("decision_date") or "0")[:4] or 0)
            if year:
                v["first_year"], v["last_year"] = min(v["first_year"], year), max(v["last_year"], year)
            words = (r.get("analysis") or {}).get("word_count") or 0
            if words < spec["min_words"]:
                v["order_pages"].update(range(first, last + 1))
                continue
            by_page[first].append((words, r, last, year))
    vol_cases, vol_cites = [], {}
    for first, group in by_page.items():
        group.sort(key=lambda g: -g[0])  # the longest opinion on a page owns the plain id
        for n, (words, r, last, year) in enumerate(group):
            cid = f"{spec['prefix']}:{vol}:{first}" + (f".{n + 1}" if n else "")
            court = r.get("court") or {}
            cites = [_clean_cite(c["cite"]) for c in r.get("citations") or [] if c.get("type") in ("official", "parallel")]
            official = f"{vol} {spec['abbr']} {first}"
            name = (r.get("name_abbreviation") or r.get("name") or "")[:160]
            vol_cases.append((r["id"], {
                "id": cid, "name": name, "cite": official,
                "title": re.sub(r"\s+", " ", r.get("name") or "")[:300],
                "reporter": spec["abbr"], "vol": vol, "first_page": first, "last_page": last,
                "date": r.get("decision_date") or "", "year": year, "court": court.get("name_abbreviation") or "",
                "court_name": court.get("name") or "", "words": words, "vkey": v["key"],
                "parallel": sorted({c for c in cites if c != official and spec["abbr"] not in c}),
            }))
            vol_cites[r["id"]] = [(t.get("case_ids") or [], t.get("weight") or 1,
                                   next((p["parenthetical"] for p in t.get("pin_cites") or [] if p.get("parenthetical")), ""))
                                  for t in r.get("cites_to") or [] if t.get("case_ids")]
            v["cases"] += 1
    v["order_pages"] = sorted(v["order_pages"])
    return v, vol_cases, vol_cites


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]


def reporters(pack):
    """[(slug, spec)], the Supreme Court first: the other reporters' citations point at its cases."""
    if pack == "core":
        return list(CORE.items())
    from ingest.reporters_all import load
    out = [(r["slug"], {"abbr": r["eyecite"], "prefix": r["prefix"], "name": r["full_name"], "min_words": 300 if r["slug"] == "us" else 0,
                        "level": {"us": "supreme", "f3d": "appeals", "f2d": "appeals"}.get(r["slug"], "other"), "proves": bool(r["proves"])})
           for r in load() if r["parsed"] and not r.get("ambiguous") and r["eyecite"]]
    return sorted((x for x in out if _vol_groups(RAW / x[0])), key=lambda x: (x[0] != "us", x[0]))


def _overrulings():
    """[(id of the overruling case, id of the overruled one, partial, topic)], what the list says of each case, the statuses, the source."""
    if not OVERRULINGS.exists():
        return [], {}, {}, ""
    data = json.loads(OVERRULINGS.read_text())
    pairs, about, status = [], {}, {}
    for row in data["rows"]:
        ids = []
        for d in (row["overruling"], row["overruled"]):
            ids.append(f"US:{d['vol']}:{d['page']}" if d["page"] else f"US:{d['vol']}:slip:{_slug(d['name'])}")
            about.setdefault(ids[-1], d)
        pairs.append((*ids, bool(row["partial"]), row["topic"]))
        if status.get(ids[1]) != "overruled":
            status[ids[1]] = "overruled in part" if row["partial"] else "overruled"
    return pairs, about, status, data["source"]


_KNOWN = {}  # what the reading processes need: {"us": {CAP id: n}, "overruled": {n}}


@functools.lru_cache(maxsize=1)
def _missing():
    """volume -> the Supreme Court cases the scans lack (ingest/missing_us.py)."""
    out = defaultdict(list)
    for m in json.loads(MISSING.read_text(encoding="utf-8")) if MISSING.exists() else ():
        out[m["volume"]].append(m)
    return out


def _fill(v, cases):
    """Add the cases the scans of a volume of the U.S. Reports lack. Existing cases keep their ids.

    An added case is known to cover its first page only (sure_last), so it can verify a citation and never prove one fake: its page is
    either one of short orders or goes into `filled`, which joins the pages where courts cite a start the scan lacks."""
    orders, taken = set(v["order_pages"]), Counter(c["first_page"] for _, c in cases)
    v["filled"] = []
    for m in _missing().get(v["vol"], ()):
        page = m["page"]
        taken[page] += 1
        cases.append((None, {
            "id": f"{v['key']}:{page}" + (f".{taken[page]}" if taken[page] > 1 else ""), "name": m["name"], "title": m["name"],
            "first_page": page, "last_page": m["last_page"], "sure_last": page, "cluster": m["cluster"],
            "date": m["date"], "year": int(m["date"][:4]), "court": "U.S.", "court_name": "Supreme Court of the United States", "parallel": []}))
        v["cases"] += 1
        if page not in orders:
            v["filled"].append(page)


def _digest(job):
    """Read one volume: the volume, its cases in page order, and each case's citations to the Supreme Court."""
    vol, paths, spec, network = job
    v, cases, cites = _parse_volume(vol, paths, spec)
    if spec["prefix"] == "US":
        _fill(v, cases)
    cases.sort(key=lambda c: (c[1]["first_page"], c[1]["id"]))
    us, overruled = _KNOWN.get("us", {}), _KNOWN.get("overruled", ())
    rows, edges, cited, words, total = [], [], Counter(), Counter(), 0
    for cap_id, c in cases:
        mine = {}
        for targets, weight, paren in cites.get(cap_id, ()):
            for t in targets:
                n = us.get(t)
                if n is None or t == cap_id:
                    continue
                e = mine.setdefault(n, [0, ""])
                e[0] += weight
                e[1] = e[1] or paren[:PAREN_MAX]
        cited.update(mine.keys())
        total += len(mine) if spec["core"] else len(cites.get(cap_id, ()))
        edges.append([(n, w, p or None) for n, (w, p) in mine.items() if network or n in overruled])
        words.update(set(name_tokens(c["name"])))
        same = c["title"].lower() == c["name"].lower()
        rows.append({**{k: c[k] for k in ("id", "first_page", "last_page", "name", "court", "year", "date", "court_name", "parallel")},
                     "sure_last": c.get("sure_last"), "cluster": c.get("cluster"), "title": None if same else c["title"], "cap_id": cap_id})
    return v, rows, edges, cited, words, total


def _volume_row(v, audit, proves):
    orphans = audit.get(v["key"], [])
    audit_ok = bool(audit) and sum(1 for o in orphans if o["inside"]) < UNTRUSTED_AT and len(orphans) < UNTRUSTED_ORPHANS
    return {"key": v["key"], "reporter": v["reporter"], "vol": v["vol"], "first_page": v["first_page"] or 0, "last_page": v["last_page"],
            "cases": v["cases"], "order_pages": v["order_pages"],
            # pages courts cite as a case's start where the data has none: never called fabricated
            "cited_starts": sorted({o["page"] for o in orphans} | set(v.get("filled", ()))), "audit_ok": audit_ok,
            # complete: the page map agrees with how courts cite this volume, so it can prove a fake
            "complete": audit_ok and proves, "proves": proves, "open_ended": False}


def build(pack="core", out=None, workers=4):
    t0, core = time.time(), pack == "core"
    specs = reporters(pack)
    if specs[0][0] != "us":
        raise SystemExit(f"No U.S. Reports in {RAW}: run `make fetch` first.")
    pairs, about, status, source = _overrulings()
    audit = json.loads(AUDIT.read_text())["volumes"] if AUDIT.exists() else {}
    if not audit:
        print("  no page-map audit found: run `python bench/pagemap_audit.py` first; every volume is untrusted")
    w = Writer(out or PACKS[pack])
    number, us, cited, words = {}, {}, Counter(), Counter()   # number: id -> n for the Supreme Court's cases and those in the overruling list
    totals = Counter()
    # Rose v. Himely, 8 U.S. 241, stands at page 143 in the scan until ingest/renumber.py joins the two. What cites the one cites the other.
    moved = {(key, first, name): f"{key}:{real}" for key, cases in json.loads(MOVED.read_text(encoding="utf-8")).items() for first, name, real, *_ in cases
             } if MOVED.exists() else {}
    scanned = defaultdict(set)  # the id a case will have been joined to -> its numbers in the scan

    def read(slug, spec):
        """The digests of a reporter's volumes, in order. The workers start after _KNOWN is complete, so they inherit it."""
        jobs = [(vol, paths, {**spec, "core": core}, slug in NETWORK) for vol, paths in _vol_groups(RAW / slug)]
        if slug == "us" and not _KNOWN:
            yield from map(_digest, jobs)
        else:
            yield from pool.imap(_digest, jobs, chunksize=4)

    def add(slug, spec, found):
        """Write a reporter's volumes and cases, and return the citations its cases make."""
        years, vols, edges = [], [], []
        for v, rows, cites, counts, seen, total in found:
            first = w.volume(_volume_row(v, audit, spec["proves"]), [{**r, "status": status.get(r["id"])} for r in rows])
            vols.append(v["vol"])
            if v["first_year"] <= v["last_year"]:
                years += (v["first_year"], v["last_year"])
            w.courts({r["court"]: (r["court"], r["court_name"] or r["court"], "supreme" if r["court"] == "U.S." else spec["level"]) for r in rows if r["court"]}.values())
            words.update(seen)
            totals.update(cases=len(rows), citations=total)
            for n, (r, mine) in enumerate(zip(rows, cites), first):
                if slug == "us":
                    number[r["id"]] = n
                    if (page := moved.get((v["key"], r["first_page"], r["name"]))) and r["cap_id"]:
                        scanned[page].add(n)
                    if r["cap_id"]:
                        us[r["cap_id"]] = n
                if slug == "us" or core or mine or r["id"] in about:
                    w.walk(r["id"], n)
                if slug == "us" or core:
                    w.parallels([(text, n) for text in r["parallel"]])
                edges += [(n, *e) for e in mine]
            cited.update(counts)
        w.reporter({"abbr": spec["abbr"], "prefix": spec["prefix"], "name": spec["name"], "first_vol": min(vols), "last_vol": max(vols), "volumes": len(vols),
                    "first_year": min(years, default=0), "last_year": max(years, default=0), "complete": True, "proves": spec["proves"], "source": SOURCE})
        totals.update(volumes=len(vols))
        return edges

    _KNOWN.clear()
    slug, spec = specs[0]
    add(slug, spec, read(slug, spec))
    for case_id, d in sorted(about.items()):
        if case_id not in number:  # decided after CAP's last volume (Dobbs, Loper Bright): name and citation only
            number[case_id] = w.stub({"id": case_id, "name": d["name"], "cite": f"{d['vol']} U.S. {d['page'] or '___'}", "first_page": d["page"] or 0,
                                      "last_page": d["page"] or 0, "date": "", "year": d["year"], "court": "U.S.", "status": status.get(case_id)})
            words.update(set(name_tokens(d["name"])))
            totals.update(cases=1)
    for new, old, partial, topic in pairs:
        w.overrules(number[new], number[old], partial, topic, source)
    _KNOWN.update(us=us, overruled={number[old] for _, old, _, _ in pairs} | {n for _, old, _, _ in pairs for n in scanned[old]})
    print(f"  us: {len(us):,} cases ({time.time() - t0:.0f}s)", flush=True)
    totals["citations"] = 0
    with mp.get_context("fork").Pool(workers) as pool:
        first = {r: n for n, r in w.db.execute("SELECT first_case, key FROM volumes")}
        for v, _, cites, counts, _, total in read(slug, spec):  # again, now that every Supreme Court case has its number
            rows = [(n, *e) for n, mine in enumerate(cites, first[v["key"]]) for e in mine]
            w.cites(rows)
            cited.update(counts)
            totals.update(citations=total, stored=len(rows))
        for i, (slug, spec) in enumerate(specs[1:], 2):
            edges = add(slug, spec, read(slug, spec))
            w.cites(edges)
            totals.update(stored=len(edges))
            if core or i % 25 == 0 or i == len(specs):
                print(f"  {i}/{len(specs)} ({slug}): {totals['cases']:,} cases, {totals['stored']:,} citations kept ({time.time() - t0:.0f}s)", flush=True)
    w.cited(cited.items())
    size = w.finish({"pack": pack, "built": date.today().isoformat(), "cases": totals["cases"], "citations": totals["citations"], "citations_stored": totals["stored"],
                     "overrulings": len(pairs), "volumes": totals["volumes"], "sources": [f"{SOURCE} (static.case.law)", source],
                     # words too common in case names to tell cases apart (redline/verify.py)
                     "common_words": sorted(x for x, n in words.items() if n >= COMMON_SHARE * totals["cases"])})
    print(f"{w.out}: {totals['cases']:,} cases, {totals['stored']:,} citations, {len(pairs)} overrulings, {size:,.0f} MB, built in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", choices=PACKS, default="core")
    ap.add_argument("--out")
    ap.add_argument("--workers", type=int, default=4)
    a = ap.parse_args()
    build(a.pack, a.out, a.workers)
