"""Build a Redline store: one Relate file holding reporters, volumes, cases and what cites what.

    python -m ingest.build_store                    # core store   -> data/redline-us/
    python -m ingest.build_store --pack federal     # federal pack -> data/packs/redline-federal/

Stores are written as Relate directory stores. A single .rl file of the same graph is about eight
times larger, because it keeps the space its write log and earlier snapshots once used.
`relate clone data/redline-us data/redline-us.rl` writes a compact single file from it.

Graph
    (:Reporter)-[:HAS_VOLUME]->(:Volume)-[:CONTAINS]->(:Case)-[:DECIDED_BY]->(:Court)
    (:Case)-[:CITES {weight, parenthetical}]->(:Case)
    (:Case)-[:OVERRULES {partial, topic, source}]->(:Case)
    (:Citation {text})-[:CITATION_OF]->(:Case)       parallel citations (S. Ct., L. Ed.)

The core store carries every case's page range for both reporters, the Supreme Court citation
network, and each appeals-court citation to a Supreme Court case. The federal pack adds the
citations between appeals-court cases.
"""
import argparse
import gzip
import json
import re
import resource
import shutil
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

import relate

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "cap"
OVERRULINGS = ROOT / "data" / "overrulings.json"
AUDIT = ROOT / "data" / "pagemap_audit.json"  # from bench/pagemap_audit.py
UNTRUSTED_AT = 2       # court-cited start pages that fall inside another case before a volume is untrusted
UNTRUSTED_ORPHANS = 10  # court-cited start pages with no case at all: the volume is missing cases

REPORTERS = {
    # min_words: U.S. Reports volumes list thousands of one-line orders ("certiorari denied").
    # Those are kept as order pages on the volume, not as cases.
    "us": {"abbr": "U.S.", "prefix": "US", "name": "United States Reports", "min_words": 300, "level": "supreme"},
    "f3d": {"abbr": "F.3d", "prefix": "F3d", "name": "Federal Reporter, Third Series", "min_words": 0, "level": "appeals"},
    # proves=False: verified and good-law answers only, never FABRICATED. Older citation style ("Smith v.
    # United States, 5 Cir., 1960", "Van Buskirk" for "VanBuskirk") made 21 false alarms in 9,404 F.2d
    # citations (bench/results/false_alarms-f2d.json). Turned on when that benchmark shows none.
    "f2d": {"abbr": "F.2d", "prefix": "F2d", "name": "Federal Reporter, Second Series", "min_words": 0, "level": "appeals",
            "proves": False},
}
PACKS = {
    # parens: which citations keep the court's parenthetical, e.g. "(deferring to the agency's reading)".
    "core": {"out": ROOT / "data" / "redline-us", "edges": {("us", "us"), ("f3d", "us")},
             "parens": {("us", "us"), ("f3d", "us")}},
    "federal": {"out": ROOT / "data" / "packs" / "redline-federal",
                "edges": {("us", "us"), ("f3d", "us"), ("f3d", "f3d"), ("us", "f3d")},
                "parens": {("us", "us"), ("f3d", "us"), ("f3d", "f3d"), ("us", "f3d")}},
    "federal-brute": {"out": ROOT / "data" / "packs" / "redline-federal-brute",
                      "edges": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")},
                      "parens": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")}},
    # The lean graph (docs/SCALING_RELATE.md): the same cases and the same verdicts, holding only what the verdict
    # queries read. CITES edges are kept only into overruled cases (STANDS_ON reads nothing else), no
    # DECIDED_BY edges (the court is a case property), no HITS scores, and the common-word list the name
    # check needs is computed here instead of at every startup. Research tools use the core store.
    "federal-lean": {"out": ROOT / "data" / "packs" / "redline-federal-lean", "lean": True,
                     "edges": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")},
                     "parens": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")}},
    "federal-lean-diet": {"out": ROOT / "data" / "packs" / "redline-federal-lean-diet", "lean": True, "diet": True,
                          "edges": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")},
                          "parens": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")}},
    "federal-lean-novolume": {"out": ROOT / "data" / "packs" / "redline-federal-novolume",
                              "lean": True, "diet": True, "novolume": True,
                              "edges": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")},
                              "parens": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")}},
    "federal-hybrid": {"out": ROOT / "data" / "packs" / "redline-federal-hybrid", "hybrid": True,
                       "edges": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")},
                       "parens": {(a, b) for a in ("us", "f3d", "f2d") for b in ("us", "f3d", "f2d")}},
    "us-all-hybrid": {"out": ROOT / "data" / "packs" / "redline-us-all-hybrid", "hybrid": True, "all_reporters": True},
}
BATCH = 5000
PAREN_MAX = 200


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


def _vol_files(directory):
    by_vol = {}
    for p in directory.glob("[0-9]*.json"):
        by_vol[_vol_num(p)] = p
    for p in directory.glob("[0-9]*.json.gz"):
        by_vol.setdefault(_vol_num(p), p)
    return [by_vol[k] for k in sorted(by_vol)]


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


def read_reporter(slug):
    """Return (cases, volumes, raw citation lists) for one reporter, reading one volume at a time."""
    spec = REPORTERS[slug]
    cases, volumes, raw_cites = {}, {}, {}
    for vol, paths in _vol_groups(RAW / slug):
        v, vol_cases, vol_cites = _parse_volume(vol, paths, spec)
        for cap_id, c in vol_cases:
            cases[cap_id] = c
        raw_cites.update(vol_cites)
        volumes[v["key"]] = v
    return cases, volumes, raw_cites


def hits(nodes, edges, rounds=30):
    """Authority and hub scores (Kleinberg), as Fowler and Jeon applied them to Supreme Court precedent."""
    out_, in_ = defaultdict(list), defaultdict(list)
    for s, t in edges:
        out_[s].append(t)
        in_[t].append(s)
    hub = dict.fromkeys(nodes, 1.0)
    auth = dict.fromkeys(nodes, 0.0)
    for _ in range(rounds):
        for n in in_:
            auth[n] = sum(hub[s] for s in in_[n])
        top = max(auth.values()) or 1.0
        for n in in_:
            auth[n] /= top
        for n in out_:
            hub[n] = sum(auth[t] for t in out_[n])
        top = max((hub[n] for n in out_), default=1.0) or 1.0
        for n in nodes:
            hub[n] = hub[n] / top if n in out_ else 0.0
    return auth, hub, {n: len(v) for n, v in in_.items()}


def _size(path):
    """Bytes on disk: a single .rl file, or every file in a directory store."""
    if path.is_dir():
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    return path.stat().st_size


def _slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60]


def add_indexes(run):
    """Full-text indexes: case names, and the parentheticals courts write about the cases they cite
    ("holding that temporal proximity alone is insufficient"), which an agent searches for authority."""
    run("CREATE FULLTEXT INDEX case_name IF NOT EXISTS FOR (c:Case) ON EACH [c.name]")
    run("CREATE FULLTEXT INDEX cites_parenthetical IF NOT EXISTS FOR ()-[r:CITES]-() ON EACH [r.parenthetical]")


def _proves(abbr):
    """May volumes of this reporter prove a citation fabricated? (REPORTERS[...]["proves"], default yes)"""
    return next((r.get("proves", True) for r in REPORTERS.values() if r["abbr"] == abbr), True)


def _overruled_ids(cases):
    """Store ids of every case the overruling list marks overruled: the only CITES targets a verdict reads."""
    data = json.loads(OVERRULINGS.read_text()) if OVERRULINGS.exists() else {"rows": []}
    ids = {c["id"] for c in cases.values()}
    return {f"US:{r['overruled']['vol']}:{r['overruled']['page']}" for r in data["rows"]
            if r["overruled"]["page"]} & ids


def build(pack="core", out=None, reporters=("us", "f3d")):
    spec = PACKS[pack]
    if spec.get("hybrid"):
        return build_hybrid(pack, out, reporters)
    out = Path(out).resolve() if out else spec["out"]
    t0 = time.time()

    cases, volumes, slug_of, raw = {}, {}, {}, {}
    for slug in reporters:
        c, v, rc = read_reporter(slug)
        cases.update(c)
        volumes.update(v)
        raw.update(rc)
        slug_of.update(dict.fromkeys(c, slug))
        print(f"  read {slug}: {len(c):,} cases in {len(v):,} volumes ({time.time() - t0:.0f}s)", flush=True)

    lean = spec.get("lean", False)
    diet = spec.get("diet", False)
    novolume = spec.get("novolume", False)
    keep = _overruled_ids(cases) if lean else None
    edges, cited_by_all, total = {}, defaultdict(int), 0
    for src, cites in raw.items():
        s = cases[src]["id"]
        mine = {}
        for ids, weight, paren in cites:
            for tid in ids:
                if tid not in cases or tid == src or (slug_of[src], slug_of[tid]) not in spec["edges"]:
                    continue
                e = mine.setdefault(cases[tid]["id"], [0, ""])
                e[0] += weight
                if (slug_of[src], slug_of[tid]) in spec["parens"]:
                    e[1] = e[1] or paren[:PAREN_MAX]
        total += len(mine)
        for t, e in mine.items():
            cited_by_all[t] += 1
            if keep is None or t in keep:
                edges[(s, t)] = e
    del raw
    print(f"  {total:,} citations, {len(edges):,} kept ({time.time() - t0:.0f}s)", flush=True)

    by_id = {c["id"]: c for c in cases.values()}
    overrulings, source = [], ""
    if OVERRULINGS.exists():
        data = json.loads(OVERRULINGS.read_text())
        source = data["source"]
        for row in data["rows"]:
            pair = []
            for d in (row["overruling"], row["overruled"]):
                cid = f"US:{d['vol']}:{d['page']}" if d["page"] else f"US:{d['vol']}:slip:{_slug(d['name'])}"
                if cid not in by_id:  # decided after CAP's last volume (Dobbs, Loper Bright): name and citation only
                    by_id[cid] = {"id": cid, "name": d["name"], "cite": f"{d['vol']} U.S. {d['page'] or '___'}",
                                  "reporter": "U.S.", "vol": d["vol"], "first_page": d["page"] or 0,
                                  "last_page": d["page"] or 0, "date": "", "year": d["year"], "court": "U.S.",
                                  "court_name": "Supreme Court of the United States", "words": 0, "vkey": None,
                                  "parallel": [], "stub": True}
                pair.append(cid)
            overrulings.append({"s": pair[0], "t": pair[1], "partial": row["partial"], "topic": row["topic"], "source": source})
    status = {}
    for o in overrulings:
        if status.get(o["t"]) != "overruled":
            status[o["t"]] = "overruled in part" if o["partial"] else "overruled"

    if lean:
        auth, cited_by = {}, cited_by_all
    else:
        auth, hub, cited_by = hits(list(by_id), list(edges))
        print(f"  scores done ({time.time() - t0:.0f}s)", flush=True)

    out.parent.mkdir(parents=True, exist_ok=True)
    if out.is_dir():
        shutil.rmtree(out)
    elif out.exists():
        out.unlink()
    db = relate.Database(str(out))

    def run(query, rows=None):
        if rows is None:
            db.execute(query, {})
            return
        for i in range(0, len(rows), BATCH):
            db.execute(query, {"rows": rows[i:i + BATCH]})

    for q in ("CREATE CONSTRAINT case_id IF NOT EXISTS FOR (c:Case) REQUIRE c.id IS UNIQUE",
              "CREATE CONSTRAINT volume_key IF NOT EXISTS FOR (v:Volume) REQUIRE v.key IS UNIQUE",
              "CREATE CONSTRAINT reporter_abbr IF NOT EXISTS FOR (r:Reporter) REQUIRE r.abbr IS UNIQUE",
              "CREATE CONSTRAINT court_id IF NOT EXISTS FOR (k:Court) REQUIRE k.id IS UNIQUE",
              "CREATE CONSTRAINT citation_text IF NOT EXISTS FOR (x:Citation) REQUIRE x.text IS UNIQUE",
              "CREATE INDEX case_status IF NOT EXISTS FOR (c:Case) ON (c.status)"):
        run(q)
    if novolume:
        run("CREATE INDEX case_vkey IF NOT EXISTS FOR (c:Case) ON (c.vkey)")

    rep_rows = []
    for slug in reporters:
        r = REPORTERS[slug]
        vs = [v for v in volumes.values() if v["reporter"] == r["abbr"]]
        rep_rows.append({"abbr": r["abbr"], "prefix": r["prefix"], "name": r["name"],
                         "first_vol": min(v["vol"] for v in vs), "last_vol": max(v["vol"] for v in vs),
                         "volumes": len(vs), "first_year": min(v["first_year"] for v in vs),
                         "last_year": max(v["last_year"] for v in vs), "complete": True,
                         "proves": r.get("proves", True),
                         "source": "Caselaw Access Project, Harvard Law School Library"})
    run("UNWIND $rows AS r CREATE (x:Reporter) SET x = r", rep_rows)
    audit = json.loads(AUDIT.read_text())["volumes"] if AUDIT.exists() else {}
    if not audit:
        print("  no page-map audit found: run `python bench/pagemap_audit.py` first; every volume is untrusted")

    def _volume_row(v):
        orphans = audit.get(v["key"], [])
        audit_ok = bool(audit) and sum(1 for o in orphans if o["inside"]) < UNTRUSTED_AT and len(orphans) < UNTRUSTED_ORPHANS
        return {"key": v["key"], "reporter": v["reporter"], "vol": v["vol"], "first_page": v["first_page"] or 0,
                "last_page": v["last_page"], "cases": v["cases"], "order_pages": v["order_pages"],
                # pages courts cite as a case's start where the data has none: never called fabricated
                "cited_starts": sorted(o["page"] for o in orphans),
                "audit_ok": audit_ok,
                # complete: the page map agrees with how courts cite this volume, so it can prove a fake
                "complete": audit_ok and _proves(v["reporter"]),
                "proves": _proves(v["reporter"])}

    run("UNWIND $rows AS r CREATE (v:Volume) SET v = r", [_volume_row(v) for v in volumes.values()])
    run("UNWIND $rows AS r MATCH (x:Reporter {abbr: r.reporter}), (v:Volume {key: r.key}) CREATE (x)-[:HAS_VOLUME]->(v)",
        [{"reporter": v["reporter"], "key": v["key"]} for v in volumes.values()])

    courts = {}
    for c in by_id.values():
        if c["court"]:
            level = "supreme" if c["court"] == "U.S." else "appeals"
            courts.setdefault(c["court"], {"id": c["court"], "name": c["court_name"] or c["court"], "level": level})
    run("UNWIND $rows AS r CREATE (k:Court) SET k = r", list(courts.values()))

    case_rows = []
    for c in by_id.values():
        if diet:
            fields = ("id", "name", "cite", "first_page", "last_page", "year", "court")
            if novolume and c.get("vkey"):
                fields = fields + ("vkey",)
        elif lean:
            fields = ("id", "name", "cite", "first_page", "last_page", "date", "year", "court")
        else:
            fields = ("id", "name", "cite", "reporter", "vol", "first_page", "last_page", "date", "year", "court")
        row = {k: c[k] for k in fields}
        if c.get("title") and c["title"].lower() != c["name"].lower():
            row["title"] = c["title"]
        if not lean:
            row["authority"] = round(auth.get(c["id"], 0.0), 4)
        if not diet:
            row["cited_by"] = cited_by.get(c["id"], 0)
        if c["id"] in status:
            row["status"] = status[c["id"]]
        if c.get("stub"):
            row["stub"] = True
        case_rows.append(row)
    run("UNWIND $rows AS r CREATE (c:Case) SET c = r", case_rows)
    print(f"  wrote {len(case_rows):,} cases ({time.time() - t0:.0f}s)", flush=True)
    if not novolume:
        run("UNWIND $rows AS r MATCH (v:Volume {key: r.v}), (c:Case {id: r.c}) CREATE (v)-[:CONTAINS]->(c)",
            [{"v": c["vkey"], "c": c["id"]} for c in by_id.values() if c["vkey"]])
    if not lean:
        run("UNWIND $rows AS r MATCH (c:Case {id: r.c}), (k:Court {id: r.k}) CREATE (c)-[:DECIDED_BY]->(k)",
            [{"c": c["id"], "k": c["court"]} for c in by_id.values() if c["court"]])
    par = defaultdict(list)
    for c in by_id.values():
        for text in c["parallel"]:
            par[text].append(c["id"])
    run("UNWIND $rows AS r CREATE (x:Citation {text: r.text})", [{"text": t} for t in par])
    run("UNWIND $rows AS r MATCH (x:Citation {text: r.text}), (c:Case {id: r.c}) CREATE (x)-[:CITATION_OF]->(c)",
        [{"text": t, "c": cid} for t, ids in par.items() for cid in ids])
    print(f"  wrote structure ({time.time() - t0:.0f}s)", flush=True)

    plain = [{"s": s, "t": t, "w": w} for (s, t), (w, p) in edges.items() if not p]
    noted = [{"s": s, "t": t, "w": w, "p": p} for (s, t), (w, p) in edges.items() if p]
    run("UNWIND $rows AS r MATCH (a:Case {id: r.s}), (b:Case {id: r.t}) CREATE (a)-[:CITES {weight: r.w}]->(b)", plain)
    run("UNWIND $rows AS r MATCH (a:Case {id: r.s}), (b:Case {id: r.t}) "
        "CREATE (a)-[:CITES {weight: r.w, parenthetical: r.p}]->(b)", noted)
    run("UNWIND $rows AS r MATCH (a:Case {id: r.s}), (b:Case {id: r.t}) "
        "CREATE (a)-[:OVERRULES {partial: r.partial, topic: r.topic, source: r.source}]->(b)", overrulings)
    print(f"  wrote {len(edges):,} citations, {len(overrulings)} overrulings ({time.time() - t0:.0f}s)", flush=True)

    add_indexes(run)
    meta = {}
    if novolume:
        meta["shape"] = "novolume"
    elif diet:
        meta["shape"] = "lean-diet"
    elif lean:
        meta["shape"] = "lean"
    if lean:
        from redline.verify import common_words_of
        meta["common_words"] = sorted(common_words_of([r["name"] for r in case_rows]))
    db.execute("CREATE (m:Meta) SET m = $m", {"m": {**meta,
        "pack": pack, "built": date.today().isoformat(), "cases": len(case_rows), "citations": total,
        "citations_stored": len(edges),
        "overrulings": len(overrulings), "volumes": len(volumes),
        "sources": ["Caselaw Access Project, Harvard Law School Library (static.case.law)", source]}})
    db.flush()
    db.close()
    size = _size(out) / 1e6
    shown = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    print(f"{shown}: {len(case_rows):,} cases, {len(edges):,} citations, "
          f"{len(overrulings)} overrulings, {size:.1f} MB, built in {time.time() - t0:.0f}s")


def _rss_gb():
    kb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return (kb / 1e9) if sys.platform == "darwin" else (kb / 1e6)


def _hybrid_reporters(spec, reporters):
    if not spec.get("all_reporters"):
        ordered = sorted(reporters, key=lambda s: (0 if s == "us" else 1, s))
        return [(slug, REPORTERS[slug]) for slug in ordered]
    from ingest.reporters_all import load
    out = []
    for r in load():
        slug = r["slug"]
        if not r["parsed"] or r.get("ambiguous") or not r["eyecite"]:
            continue
        if not _vol_groups(RAW / slug):
            continue
        out.append((slug, {
            "abbr": r["eyecite"],
            "prefix": r["prefix"],
            "name": r["full_name"],
            "min_words": 300 if slug == "us" else 0,
            "level": "supreme" if slug == "us" else ("appeals" if slug in ("f3d", "f2d") else "other"),
            "proves": bool(r["proves"]),
        }))
    # Always process 'us' first so the overruled CAP ids are known before streaming other reporters.
    out.sort(key=lambda kv: (0 if kv[0] == "us" else 1, kv[0]))
    return out


def build_hybrid(pack="federal-hybrid", out=None, reporters=("us", "f3d", "f2d")):
    """Streaming hybrid builder: Volume nodes hold parallel lists; only walked cases become Case nodes."""
    from redline.citations import name_tokens
    from redline.verify import COMMON_SHARE

    spec = PACKS[pack]
    out = Path(out).resolve() if out else spec["out"]
    t0 = time.time()
    rep_specs = _hybrid_reporters(spec, reporters)
    all_reporters = spec.get("all_reporters", False)
    allowed_edges = spec.get("edges")
    allowed_parens = spec.get("parens")

    # 1. Read overrulings.json
    overrulings, source = [], ""
    overruling_ids, overruled_ids = set(), set()
    overruling_meta = {}
    if OVERRULINGS.exists():
        data = json.loads(OVERRULINGS.read_text())
        source = data["source"]
        for row in data["rows"]:
            pair = []
            for d in (row["overruling"], row["overruled"]):
                cid = f"US:{d['vol']}:{d['page']}" if d["page"] else f"US:{d['vol']}:slip:{_slug(d['name'])}"
                overruling_meta.setdefault(cid, d)
                pair.append(cid)
            overruling_ids.add(pair[0])
            overruled_ids.add(pair[1])
            overrulings.append({"s": pair[0], "t": pair[1], "partial": row["partial"], "topic": row["topic"], "source": source})
    status = {}
    for o in overrulings:
        if status.get(o["t"]) != "overruled":
            status[o["t"]] = "overruled in part" if o["partial"] else "overruled"

    # 2. Read 'us' first (29k cases) to resolve CAP numeric case ids -> store ids for overruled + us cases.
    us_spec = dict(rep_specs[0][1])
    assert rep_specs[0][0] == "us", "us must be the first reporter"
    us_cap_to_cid = {}
    for vol, paths in _vol_groups(RAW / "us"):
        _, vol_cases, _ = _parse_volume(vol, paths, us_spec)
        for cap_id, c in vol_cases:
            us_cap_to_cid[cap_id] = c["id"]
    overruled_cap_ids = {cap_id: cid for cap_id, cid in us_cap_to_cid.items() if cid in overruled_ids}
    walked_fixed = overruled_ids | overruling_ids
    print(f"  us pre-scan: {len(us_cap_to_cid):,} cases, {len(overruled_cap_ids)} overruled CAP ids ({time.time() - t0:.0f}s)", flush=True)

    # 3. Open Relate database and create constraints/indexes
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.is_dir():
        shutil.rmtree(out)
    elif out.exists():
        out.unlink()
    db = relate.Database(str(out))

    def run(query, rows=None):
        if rows is None:
            db.execute(query, {})
            return
        for i in range(0, len(rows), BATCH):
            db.execute(query, {"rows": rows[i:i + BATCH]})

    for q in ("CREATE CONSTRAINT case_id IF NOT EXISTS FOR (c:Case) REQUIRE c.id IS UNIQUE",
              "CREATE CONSTRAINT volume_key IF NOT EXISTS FOR (v:Volume) REQUIRE v.key IS UNIQUE",
              "CREATE CONSTRAINT reporter_abbr IF NOT EXISTS FOR (r:Reporter) REQUIRE r.abbr IS UNIQUE",
              "CREATE CONSTRAINT court_id IF NOT EXISTS FOR (k:Court) REQUIRE k.id IS UNIQUE",
              "CREATE CONSTRAINT citation_text IF NOT EXISTS FOR (x:Citation) REQUIRE x.text IS UNIQUE",
              "CREATE INDEX case_status IF NOT EXISTS FOR (c:Case) ON (c.status)"):
        run(q)

    audit = json.loads(AUDIT.read_text())["volumes"] if AUDIT.exists() else {}
    if not audit:
        print("  no page-map audit found: run `python bench/pagemap_audit.py` first; every volume is untrusted")

    name_counts = Counter()
    total_cases = 0
    total_vols = 0
    total_cites = 0
    stored_cites = 0
    walked_count = 0
    seen_walked = set()
    courts = {}
    par = defaultdict(list)
    cited_by_us = defaultdict(int)
    rep_rows = []
    has_vol_edges = []

    vol_buf, case_buf, contains_buf, edge_plain_buf, edge_noted_buf = [], [], [], [], []

    def flush_buffers(force=False, flush_cites=True):
        flush_plain = flush_cites and edge_plain_buf and (len(edge_plain_buf) >= BATCH or force)
        flush_noted = flush_cites and edge_noted_buf and (len(edge_noted_buf) >= BATCH or force)
        flush_contains = bool(contains_buf) and (len(contains_buf) >= BATCH or force)
        need_cases = bool(case_buf) and (len(case_buf) >= BATCH or force or flush_plain or flush_noted or flush_contains)
        need_vols = bool(vol_buf) and (len(vol_buf) >= 10 or force or flush_contains)
        if need_vols:
            for i in range(0, len(vol_buf), 10):
                chunk = vol_buf[i:i + 10]
                try:
                    db.execute("UNWIND $rows AS r CREATE (v:Volume) SET v = r", {"rows": chunk})
                except Exception as exc:
                    if "64 MiB" not in str(exc) or len(chunk) == 1:
                        raise
                    for row in chunk:
                        db.execute("UNWIND $rows AS r CREATE (v:Volume) SET v = r", {"rows": [row]})
            vol_buf.clear()
        if need_cases:
            run("UNWIND $rows AS r CREATE (c:Case) SET c = r", case_buf)
            case_buf.clear()
        if flush_contains:
            run("UNWIND $rows AS r MATCH (v:Volume {key: r.v}), (c:Case {id: r.c}) CREATE (v)-[:CONTAINS]->(c)", contains_buf)
            contains_buf.clear()
        if flush_plain:
            run("UNWIND $rows AS r MATCH (a:Case {id: r.s}), (b:Case {id: r.t}) CREATE (a)-[:CITES {weight: r.w}]->(b)", edge_plain_buf)
            edge_plain_buf.clear()
        if flush_noted:
            run("UNWIND $rows AS r MATCH (a:Case {id: r.s}), (b:Case {id: r.t}) "
                "CREATE (a)-[:CITES {weight: r.w, parenthetical: r.p}]->(b)", edge_noted_buf)
            edge_noted_buf.clear()

    # Create stub Case nodes for post-CAP overruled/overruling cases before streaming CITES edges.
    us_cids = set(us_cap_to_cid.values())
    for cid in sorted(walked_fixed):
        if cid not in us_cids:
            d = overruling_meta[cid]
            row = {"id": cid, "name": d["name"], "cite": f"{d['vol']} U.S. {d['page'] or '___'}",
                   "first_page": d["page"] or 0, "last_page": d["page"] or 0, "date": "",
                   "year": d["year"], "court": "U.S.", "cited_by": 0, "stub": True}
            if cid in status:
                row["status"] = status[cid]
            courts.setdefault("U.S.", {"id": "U.S.", "name": "Supreme Court of the United States", "level": "supreme"})
            case_buf.append(row)
            seen_walked.add(cid)
            walked_count += 1
            total_cases += 1
            for w in set(name_tokens(row["name"])):
                name_counts[w] += 1
    flush_buffers(force=True)

    # 4. Stream every reporter volume-by-volume in parallel batches of 100 volumes
    with ThreadPoolExecutor(8) as pool:
        for r_idx, (slug, rspec) in enumerate(rep_specs, 1):
            if _rss_gb() > 18.0:
                raise MemoryError(f"Build RSS {_rss_gb():.2f} GB exceeded 18 GB before {slug}; stopping.")
            groups = _vol_groups(RAW / slug)
            if not groups:
                continue
            proves = rspec.get("proves", True)
            rep_first_vol, rep_last_vol = None, None
            rep_first_year, rep_last_year = 9999, 0
            rep_vols = 0
            can_cite_us = (allowed_edges is None) or ((slug, "us") in allowed_edges)
            keep_parens_us = (allowed_parens is None) or ((slug, "us") in allowed_parens)

            for b_start in range(0, len(groups), 100):
                if _rss_gb() > 18.0:
                    raise MemoryError(f"Build RSS {_rss_gb():.2f} GB exceeded 18 GB during {slug}; stopping.")
                batch_groups = groups[b_start:b_start + 100]
                parsed_vols = list(pool.map(lambda vp: _parse_volume(vp[0], vp[1], rspec), batch_groups))
                for v, vol_cases, vol_cites in parsed_vols:
                    rep_vols += 1
                    total_vols += 1
                    rep_first_vol = v["vol"] if rep_first_vol is None else min(rep_first_vol, v["vol"])
                    rep_last_vol = v["vol"] if rep_last_vol is None else max(rep_last_vol, v["vol"])
                    if v["first_year"] <= v["last_year"]:
                        rep_first_year = min(rep_first_year, v["first_year"])
                        rep_last_year = max(rep_last_year, v["last_year"])

                    # Sort cases deterministically by (first_page, id) for parallel list storage.
                    vol_cases.sort(key=lambda item: (item[1]["first_page"], item[1]["id"]))
                    starts, ends, ids, names, titles, courts_l, years, dates = [], [], [], [], [], [], [], []

                    for cap_id, c in vol_cases:
                        total_cases += 1
                        for w in set(name_tokens(c["name"])):
                            name_counts[w] += 1
                        if c["court"]:
                            lvl = "supreme" if c["court"] == "U.S." else rspec.get("level", "appeals")
                            courts.setdefault(c["court"], {"id": c["court"], "name": c["court_name"] or c["court"], "level": lvl})

                        starts.append(c["first_page"])
                        ends.append(c["last_page"])
                        ids.append(c["id"])
                        names.append(c["name"])
                        has_title = bool(c.get("title") and c["title"].lower() != c["name"].lower())
                        titles.append(c["title"] if has_title else "")
                        courts_l.append(c["court"])
                        years.append(c["year"])
                        dates.append(c["date"])

                        # Inspect citations made by this case
                        mine_ov = {}
                        seen_targets = set()
                        for tids, weight, paren in vol_cites.get(cap_id, ()):
                            for tid in tids:
                                if tid == cap_id:
                                    continue
                                if tid in us_cap_to_cid:
                                    tcid = us_cap_to_cid[tid]
                                    if tcid not in seen_targets:
                                        seen_targets.add(tcid)
                                        cited_by_us[tcid] += 1
                                if can_cite_us and tid in overruled_cap_ids:
                                    tcid = overruled_cap_ids[tid]
                                    e = mine_ov.setdefault(tcid, [0, ""])
                                    e[0] += weight
                                    if keep_parens_us:
                                        e[1] = e[1] or paren[:PAREN_MAX]
                        total_cites += len(vol_cites.get(cap_id, ()))

                        is_walked = (slug == "us") or (c["id"] in walked_fixed) or bool(mine_ov)
                        if is_walked and c["id"] not in seen_walked:
                            seen_walked.add(c["id"])
                            walked_count += 1
                            crow = {
                                "id": c["id"], "name": c["name"], "cite": c["cite"],
                                "first_page": c["first_page"], "last_page": c["last_page"],
                                "date": c["date"], "year": c["year"], "court": c["court"],
                                "cited_by": 0,
                            }
                            if has_title:
                                crow["title"] = c["title"]
                            if c["id"] in status:
                                crow["status"] = status[c["id"]]
                            case_buf.append(crow)
                            contains_buf.append({"v": v["key"], "c": c["id"]})
                            if slug == "us" or not all_reporters:
                                for pt in c["parallel"]:
                                    par[pt].append(c["id"])

                        for tcid, (w, p) in mine_ov.items():
                            stored_cites += 1
                            if p:
                                edge_noted_buf.append({"s": c["id"], "t": tcid, "w": w, "p": p})
                            else:
                                edge_plain_buf.append({"s": c["id"], "t": tcid, "w": w})

                    orphans = audit.get(v["key"], [])
                    audit_ok = bool(audit) and sum(1 for o in orphans if o["inside"]) < UNTRUSTED_AT and len(orphans) < UNTRUSTED_ORPHANS
                    vol_buf.append({
                        "key": v["key"], "reporter": v["reporter"], "vol": v["vol"],
                        "first_page": v["first_page"] or 0, "last_page": v["last_page"],
                        "cases": v["cases"], "order_pages": v["order_pages"],
                        "cited_starts": sorted(o["page"] for o in orphans),
                        "audit_ok": audit_ok,
                        "complete": audit_ok and proves,
                        "proves": proves,
                        "starts": starts, "ends": ends, "ids": ids, "names": names,
                        "titles": titles, "courts": courts_l, "years": years, "dates": dates,
                        "names_text": "\n".join(names),
                    })
                    has_vol_edges.append({"reporter": v["reporter"], "key": v["key"]})
                # Flush Case nodes and Volume nodes; defer CITES if still reading 'us' until all 'us' nodes are flushed.
                flush_buffers(flush_cites=(slug != "us"))

            if slug == "us":
                flush_buffers(force=True)
            rep_rows.append({
                "abbr": rspec["abbr"], "prefix": rspec["prefix"], "name": rspec["name"],
                "first_vol": rep_first_vol or 0, "last_vol": rep_last_vol or 0, "volumes": rep_vols,
                "first_year": rep_first_year if rep_first_year <= rep_last_year else 0,
                "last_year": rep_last_year, "complete": True, "proves": proves,
                "source": "Caselaw Access Project, Harvard Law School Library",
            })
            if not all_reporters or r_idx % 25 == 0 or r_idx == len(rep_specs):
                print(f"  streamed {r_idx}/{len(rep_specs)} ({slug}): {total_cases:,} cases, {walked_count:,} nodes, "
                      f"{stored_cites:,} CITES, RSS={_rss_gb():.2f} GB ({time.time() - t0:.0f}s)", flush=True)

    flush_buffers(force=True)

    # 5. Reporters, HAS_VOLUME, Courts, Citations, OVERRULES, cited_by on U.S. nodes, indexes, Meta
    run("UNWIND $rows AS r CREATE (x:Reporter) SET x = r", rep_rows)
    run("UNWIND $rows AS r MATCH (x:Reporter {abbr: r.reporter}), (v:Volume {key: r.key}) CREATE (x)-[:HAS_VOLUME]->(v)",
        has_vol_edges)
    run("UNWIND $rows AS r CREATE (k:Court) SET k = r", list(courts.values()))
    run("UNWIND $rows AS r CREATE (x:Citation {text: r.text})", [{"text": t} for t in par])
    run("UNWIND $rows AS r MATCH (x:Citation {text: r.text}), (c:Case {id: r.c}) CREATE (x)-[:CITATION_OF]->(c)",
        [{"text": t, "c": cid} for t, ids in par.items() for cid in ids])
    run("UNWIND $rows AS r MATCH (a:Case {id: r.s}), (b:Case {id: r.t}) "
        "CREATE (a)-[:OVERRULES {partial: r.partial, topic: r.topic, source: r.source}]->(b)", overrulings)
    if cited_by_us:
        run("UNWIND $rows AS r MATCH (c:Case {id: r.id}) SET c.cited_by = r.n",
            [{"id": cid, "n": n} for cid, n in cited_by_us.items()])

    run("CREATE FULLTEXT INDEX volume_names IF NOT EXISTS FOR (v:Volume) ON EACH [v.names_text]")
    run("CREATE FULLTEXT INDEX cites_parenthetical IF NOT EXISTS FOR ()-[r:CITES]-() ON EACH [r.parenthetical]")

    floor = COMMON_SHARE * total_cases
    cw = sorted(w for w, n in name_counts.items() if n >= floor)
    db.execute("CREATE (m:Meta) SET m = $m", {"m": {
        "shape": "hybrid", "pack": pack, "built": date.today().isoformat(),
        "cases": total_cases, "case_count": total_cases, "node_cases": walked_count,
        "citations": total_cites, "citations_stored": stored_cites,
        "overrulings": len(overrulings), "volumes": total_vols,
        "common_words": cw,
        "sources": ["Caselaw Access Project, Harvard Law School Library (static.case.law)", source],
    }})
    db.flush()
    db.close()
    size = _size(out) / 1e6
    shown = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    print(f"{shown}: {total_cases:,} cases ({walked_count:,} nodes), {stored_cites:,} citations, "
          f"{len(overrulings)} overrulings, {size:.1f} MB, built in {time.time() - t0:.0f}s (peak RSS {_rss_gb():.2f} GB)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--pack", choices=PACKS, default="core")
    ap.add_argument("--out")
    ap.add_argument("--reporters", default=None,
                    help="Comma-separated reporter slugs. Defaults to all slugs whose edges appear in the pack.")
    a = ap.parse_args()
    if a.reporters:
        reporters = tuple(a.reporters.split(","))
    elif PACKS[a.pack].get("all_reporters"):
        reporters = ()
    else:
        # Derive reporters from the pack's edge set so the user doesn't have to repeat them.
        slugs = sorted({s for pair in PACKS[a.pack]["edges"] for s in pair})
        reporters = tuple(slugs)
    build(a.pack, a.out, reporters)
