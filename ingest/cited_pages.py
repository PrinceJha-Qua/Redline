"""Find cases that the Caselaw Access Project puts on another page than its own citation says, and that courts cite at that other page.

    python -m ingest.cited_pages     # adds them to data/renumbered.json, which ingest/renumber.py applies

154 La. 271 is one: the scan's `first_page` is 272, the official citation says 271, and so do later opinions. Which of the two is right differs
from volume to volume, so later opinions decide, by the citations the project read in them (`cites_to`). A case is added when
- at least NEW opinions cite the page of its citation, and at least RATIO times as many as cite the page of the scan; and
- no other case of the volume has that page as its first, by scan and citation alike: the opinions may mean that one.

Volumes already in the list were checked by name or by hand (see ingest/renumber.py) and are left alone, and so are the U.S. Reports and F.3d.
"""
import json
import multiprocessing as mp
import re
from collections import Counter, defaultdict

from ingest.build_store import RAW, _page, _read_json, _vol_groups, reporters
from ingest.renumber import MOVED

NEW, RATIO = 2, 4
_CITE = re.compile(r"(\d+)\s+(.+?)\s+(\d+)")


def _place(cite):
    m = _CITE.fullmatch(cite.strip())
    return (int(m[1]), re.sub(r"[^a-z0-9]", "", m[2].lower()), int(m[3])) if m else None


def _differ(job):
    """The cases of a volume whose two pages differ, and the pages where the two agree that a case starts."""
    prefix, abbr, vol, paths = job
    rows, firm = [], set()
    for path in paths:
        for r in _read_json(path):
            first, last = _page(r.get("first_page")), _page(r.get("last_page"), last=True)
            at = next((_place(c["cite"]) for c in r.get("citations") or [] if c.get("type") == "official"), None)
            if first is None or not at or at[:2] != (vol, _place(f"{vol} {abbr} 1")[1]):
                continue
            if at[2] == first:
                firm.add(first)
            else:
                rows.append((f"{prefix}:{vol}", first, (r.get("name_abbreviation") or r.get("name") or "")[:160], at, max(last or first, first)))
    return [r for r in rows if r[3][2] not in firm]


def _count(paths):
    """How many opinions of a volume cite each of the pages in question."""
    seen = Counter()
    for path in paths:
        for r in _read_json(path):
            seen.update({p for c in r.get("cites_to") or [] if (p := _place(c["cite"])) in _WANTED})
    return seen


_WANTED = set()


def main():
    moved = json.loads(MOVED.read_text(encoding="utf-8"))
    volumes = [(spec["prefix"], spec["abbr"], vol, paths) for slug, spec in reporters("all") for vol, paths in _vol_groups(RAW / slug)]
    with mp.get_context("fork").Pool() as pool:
        rows = [r for found in pool.imap(_differ, (v for v in volumes if v[0] not in ("US", "F3d") and f"{v[0]}:{v[2]}" not in moved), chunksize=16) for r in found]
    for _, first, _, at, _ in rows:
        _WANTED.update((at, (*at[:2], first)))
    cited = Counter()
    with mp.get_context("fork").Pool() as pool:
        for seen in pool.imap_unordered(_count, (v[3] for v in volumes), chunksize=32):
            cited.update(seen)
    added = defaultdict(list)
    for key, first, name, at, last in rows:
        if cited[at] >= max(NEW, RATIO * cited[*at[:2], first]):
            shift = at[2] - first
            added[key].append([first, name, at[2], max(at[2], last + shift), int(abs(shift) > 1)])
    moved |= {key: sorted(cases) for key, cases in added.items()}
    MOVED.write_text("{\n" + ",\n".join(f"{json.dumps(k)}: {json.dumps(moved[k], ensure_ascii=False)}" for k in sorted(moved)) + "\n}\n", encoding="utf-8")
    print(f"{len(rows):,} cases on two pages; {sum(map(len, added.values())):,} in {len(added):,} volumes are cited at the page of the citation")


if __name__ == "__main__":
    main()
