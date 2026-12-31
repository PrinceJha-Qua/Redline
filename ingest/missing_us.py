"""Supreme Court cases that the Caselaw Access Project's volumes lack, found in CourtListener.

    python -m ingest.missing_us      # after ingest.courtlistener and ingest.attest -> data/us_missing.json

The scans lost some pages: 403 U.S. has no Bivens, 377 U.S. no Reynolds v. Sims. Others are there as one-line orders, which the build
leaves out because no one cites them, but a few are cited. A case is added when CourtListener lists it at that page of the U.S. Reports, and
two or more later opinions call it by that name there (or one does, where earlier courts cite a start the scan lacks), or it is
on Congress's table of overruled decisions.

ingest/build_store.py marks the last page of an added case as not certain, so the case can verify a citation and never prove one fake.
"""
import collections
import gzip
import json
import re
from pathlib import Path

from ingest.build_store import CORE, RAW as CAP, _parse_volume, _vol_groups
from ingest.courtlistener import RAW, RELEASE, table
from redline.citations import names_agree

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "us_missing.json"
LAST = 572  # the last volume of the Caselaw Access Project; the later ones come from CourtListener whole


def main():
    have, strays = collections.defaultdict(list), collections.defaultdict(set)
    years, orders, starts = {}, {}, collections.defaultdict(list)
    for vol, paths in _vol_groups(CAP / "us"):
        v, cases, _ = _parse_volume(vol, paths, CORE["us"])
        years[vol] = v["first_year"], v["last_year"]
        orders[vol] = set(v["order_pages"])
        for _, c in cases:
            have[vol, c["first_page"]].append(c)
    for key, pages in json.loads((ROOT / "data" / "pagemap_audit.json").read_text())["volumes"].items():
        if key.startswith("US:"):
            strays[int(key[3:])] = {p["page"] for p in pages}
    listed = collections.defaultdict(set)
    for vol, rep, page, cluster in table("citations", ("volume", "reporter", "page", "cluster_id"), RELEASE):
        if rep == "U.S." and vol.isdigit() and int(vol) <= LAST and page.isdigit():
            listed[cluster].add((int(vol), int(page)))
    found = collections.defaultdict(list)
    with gzip.open(RAW / "clusters.tsv.gz", "rt") as f:
        for line in f:
            cluster, day, short, full, _, _, court = line.rstrip("\n").split("\t")
            name = re.sub(r"\s+", " ", short or full)[:160]
            for vol, page in listed.get(cluster, ()) if court == "scotus" else ():
                starts[vol].append((page, name))
                if not any(names_agree(x, y) for x in (name, full) for c in have[vol, page] for y in (c["name"], c["title"])):
                    found[vol, page].append((int(cluster), name, day))
    said = collections.defaultdict(lambda: collections.defaultdict(set))
    with gzip.open(RAW / "attested.tsv.gz", "rt") as f:
        for line in f:
            rep, vol, page, name, *_, citing = line.rstrip("\n").split("\t")
            if rep == "U.S." and (int(vol), int(page)) in found:
                said[int(vol), int(page)][name].add(citing)
    table_names = collections.defaultdict(list)
    for line in (ROOT / "data" / "congress_overruled.tsv").read_text(encoding="utf-8").splitlines()[1:]:
        x = line.split("\t")
        for name, cite in ((x[0], x[1]), (x[4], x[5])):
            if m := re.fullmatch(r"(\d+) U\.S\. (\d+)", cite):
                table_names[int(m[1]), int(m[2])].append(name)
    rows = []
    for (vol, page), cases in sorted(found.items()):
        kept = []
        for cluster, name, day in sorted(cases):
            by = len(set().union(*(who for n, who in said[vol, page].items() if names_agree(n, name))))
            enough = by >= (1 if page in strays[vol] else 2) or any(names_agree(n, name) for n in table_names[vol, page])
            first, last = years[vol]
            if enough and first - 1 <= int(day[:4]) <= last + 1 and not any(names_agree(name, k["name"]) for k in kept):
                # The next case is the limit. The scan's own starts are no guide (in 377 U.S. they are shifted by a few pages), and neither
                # is a second listing of this case (United States v. Dixon, at 509 U.S. 688 and at 690).
                after = min([p for p, n in starts[vol] if p > page and not names_agree(n, name)] + [p for p in strays[vol] if p > page], default=page)
                kept.append({"volume": vol, "page": page, "last_page": page if page in orders[vol] else after, "name": name, "date": day, "cluster": cluster, "opinions": by})
        rows += kept
    OUT.write_text("[\n" + ",\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n]\n", encoding="utf-8")
    print(f"{len(rows)} cases -> {OUT}")


if __name__ == "__main__":
    main()
