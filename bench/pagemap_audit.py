"""Find pages that courts cite as the start of a case, where Redline's page map has no case starting.

Each opinion in the Caselaw Access Project lists the citations it makes, including ones CAP could not
link to a case. If two or more different courts cite "657 F.3d 1323" and no case in the data starts
on page 1323, a real case exists there that the data is missing or misplaces. Redline must never call
such a citation fabricated.

    python bench/pagemap_audit.py      # -> data/pagemap_audit.json, read by the store builder
"""
import collections
from concurrent.futures import ThreadPoolExecutor
import gzip
import json
import re
from pathlib import Path

import reporters_db

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "cap"
OUT = ROOT / "data" / "pagemap_audit.json"
REPORTERS_ALL = ROOT / "data" / "reporters_all.json"

REPORTERS = {
    "us": ("U.S.", "US"),
    "f3d": ("F.3d", "F3d"),
    "f2d": ("F.2d", "F2d"),
    "f-supp": ("F. Supp.", "FSupp"),
    "f-supp-2d": ("F. Supp. 2d", "FSupp2d"),
    "f-supp-3d": ("F. Supp. 3d", "FSupp3d"),
    "f-appx": ("F. App'x", "FAppx"),
    "so2d": ("So. 2d", "So2d"),
    "ad2d": ("A.D.2d", "AD2d"),
    "ad": ("A.D.", "AD"),
    "sw2d": ("S.W.2d", "SW2d"),
    "so3d": ("So. 3d", "So3d"),
    "ad3d": ("A.D.3d", "AD3d"),
    "nys": ("N.Y.S.", "NYS"),
    "ga-app": ("Ga. App.", "GaApp"),
    "sw3d": ("S.W.3d", "SW3d"),
    "nc": ("N.C.", "NC"),
}
CITE = re.compile(r"^(\d+)\s+(.+?)\s+(\d+)\s*$")
MIN_COURTS = 2


def _all_store_slugs():
    if not REPORTERS_ALL.exists():
        return set(REPORTERS)
    rows = json.loads(REPORTERS_ALL.read_text())
    return {
        r["slug"]
        for r in rows
        if r.get("parsed") and not r.get("ambiguous") and r.get("eyecite") and (RAW / r["slug"]).exists()
    }


ALL_SLUGS = _all_store_slugs()

# Per-target evidence sets: which reporter slugs may certify an orphan for that target prefix.
# U.S. and F.3d keep the citer set the false-alarm benchmark validated (us + f3d only).
# F.2d citers add pin-cite noise to U.S. volumes (e.g. "442 U.S. 78" inside Parker v. Randolph),
# so they must not count toward U.S. orphans. Candidate reporters use all opinions in the store.
EVIDENCE = {
    "US": {"us", "f3d"},
    "F3d": {"us", "f3d"},
    **{prefix: ALL_SLUGS for slug, (_, prefix) in REPORTERS.items() if slug not in ("us", "f3d")},
}


def norm(rep):
    return re.sub(r"[\s.]", "", rep).lower()


def _build_by_norm():
    # Keep U.S. and F.3d matching identical to the validated core audit.
    by_norm = {norm("U.S."): "US", norm("F.3d"): "F3d"}
    cand_by_norm = {norm(abbr): prefix for slug, (abbr, prefix) in REPORTERS.items() if slug not in ("us", "f3d")}
    by_norm.update(cand_by_norm)
    for entries in reporters_db.REPORTERS.values():
        for e in entries:
            for ed in e.get("editions") or {}:
                prefix = cand_by_norm.get(norm(ed))
                if not prefix:
                    continue
                by_norm.setdefault(norm(ed), prefix)
                for var, mapped in (e.get("variations") or {}).items():
                    if norm(mapped) == norm(ed):
                        by_norm.setdefault(norm(var), prefix)
    return by_norm


def _vol_num(path):
    m = re.match(r"\d+", path.name)
    return int(m.group())


def _vol_groups(directory):
    by_folder = {}
    if not directory.exists():
        return []
    for p in directory.glob("[0-9]*.json"):
        by_folder[p.name[:-5]] = p
    for p in directory.glob("[0-9]*.json.gz"):
        by_folder.setdefault(p.name[:-8], p)
    grouped = collections.defaultdict(list)
    for folder in sorted(by_folder, key=lambda f: (_vol_num(by_folder[f]), len(f), f)):
        p = by_folder[folder]
        grouped[_vol_num(p)].append(p)
    return [(vol, grouped[vol]) for vol in sorted(grouped)]


def _read_json(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(path.read_text())


def _scan_citer_file(args):
    slug, path, by_norm, allowed_prefixes = args
    hits = []
    for r in _read_json(path):
        rid = r["id"]
        for t in r.get("cites_to") or []:
            m = CITE.match(t.get("cite") or "")
            if not m:
                continue
            target_prefix = by_norm.get(norm(m.group(2)))
            if not target_prefix or target_prefix not in allowed_prefixes:
                continue
            hits.append((f"{target_prefix}:{m.group(1)}", int(m.group(3)), rid))
    return hits


def main():
    starts = collections.defaultdict(set)      # volume key -> first pages in the data
    ranges = collections.defaultdict(list)     # volume key -> (first, last, name)
    for slug, (_, prefix) in REPORTERS.items():
        for vol, paths in _vol_groups(RAW / slug):
            key = f"{prefix}:{vol}"
            for f in paths:
                for r in _read_json(f):
                    pages = re.findall(r"\d+", f"{r.get('first_page')} {r.get('last_page')}")
                    if pages:
                        first, last = int(pages[0]), int(pages[-1])
                        starts[key].add(first)
                        ranges[key].append((first, last, r.get("name_abbreviation", "")))
    print(f"Loaded page maps for {len(starts):,} volumes across {len(REPORTERS)} reporters", flush=True)

    by_norm = _build_by_norm()
    allowed_by_slug = {
        slug: {prefix for prefix, slugs in EVIDENCE.items() if slug in slugs}
        for slug in {s for slugs in EVIDENCE.values() for s in slugs}
    }

    # Stream citer files in small batches; track only counts for known starts and full sets for potential orphans.
    once = {}
    multi = {}
    checked_starts = set()

    tasks = []
    for slug in sorted(allowed_by_slug):
        allowed_prefixes = allowed_by_slug[slug]
        for _, paths in _vol_groups(RAW / slug):
            for f in paths:
                tasks.append((slug, f, by_norm, allowed_prefixes))

    with ThreadPoolExecutor(8) as pool:
        for i in range(0, len(tasks), 200):
            batch = tasks[i:i + 200]
            for hits in pool.map(_scan_citer_file, batch):
                for key, page, rid in hits:
                    if key not in starts:
                        continue
                    kp = (key, page)
                    if kp in checked_starts:
                        continue
                    if kp in multi:
                        s = multi[kp]
                        s.add(rid)
                        if len(s) >= MIN_COURTS and page in starts[key]:
                            del multi[kp]
                            checked_starts.add(kp)
                    elif kp in once:
                        first = once[kp]
                        if rid != first:
                            del once[kp]
                            if MIN_COURTS <= 2 and page in starts[key]:
                                checked_starts.add(kp)
                            else:
                                multi[kp] = {first, rid}
                    else:
                        once[kp] = rid
            if (i // 200) % 25 == 0 or i + 200 >= len(tasks):
                print(f"  streamed {min(i + 200, len(tasks)):,}/{len(tasks):,} citer files", flush=True)
    del once

    orphans = collections.defaultdict(list)
    checked_multi = 0
    for (key, page), who in multi.items():
        if len(who) >= MIN_COURTS:
            checked_multi += 1
            if page not in starts[key]:
                inside = next((n for a, b, n in ranges[key] if a <= page <= b), None)
                orphans[key].append({"page": page, "courts": len(who), "inside": inside})

    checked = len(checked_starts) + checked_multi
    total = sum(len(v) for v in orphans.values())
    inside = sum(1 for v in orphans.values() for o in v if o["inside"])
    report = {k: sorted(v, key=lambda o: o["page"]) for k, v in sorted(orphans.items())}
    OUT.write_text(json.dumps({
        "rule": f"a page cited as a case's first page by {MIN_COURTS}+ different courts, where the data has no case starting",
        "cited_pages_checked": checked,
        "orphan_pages": total, "orphans_inside_another_case": inside, "volumes": report}, indent=1))
    print(f"{checked:,} pages cited by {MIN_COURTS}+ courts; {total:,} have no case starting there "
          f"({inside:,} of them fall inside another case), in {len(orphans):,} volumes")
    worst = sorted(orphans.items(), key=lambda kv: -len(kv[1]))[:8]
    print("most affected volumes:", [(k, len(v)) for k, v in worst])
    for key in ("F3d:657", "F3d:21", "F3d:925", "F3d:174"):
        print(key, report.get(key, [])[:6])


if __name__ == "__main__":
    main()
