"""Track 1: does Redline accuse citations that judges wrote? (docs/BENCHMARK_PROTOCOL.md)

    python bench/million/real.py            # run, about 9 minutes at a time; run again to go on
"""
import collections
import io
import json
import random
import re
import sys
import time
import urllib.request
import zipfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402

BASE = "https://static.case.law"
SEED, PER_PROVING, OTHERS = 20261229, 25, 225
RUNS = [20261229, 20261230, 20261231, 20270101, 20270102, 20270104, 20270106, 20270107]  # the seeds of our runs, in order
FRAME = pool.SCRATCH / "volumes.json"
TUNED = pool.SCRATCH / "tuned.json"


def get(url):
    for attempt in range(5):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "redline-bench/1"}), timeout=180) as r:
                return r.read()
        except Exception:
            if attempt == 4:
                raise
            time.sleep(2 ** attempt)


def registry():
    return json.loads((pool.ROOT / "data" / "reporters_all.json").read_text())


def proving():
    """What eyecite calls each reporter where Redline proves fakes in the volumes of the Caselaw Access Project."""
    return {r["slug"]: r["eyecite"] for r in registry() if r.get("proves")}


def draw(seed=SEED):
    """The volumes to read, "slug~folder". A later seed of ours leaves out every volume of our earlier runs, and any
    other seed leaves out those of the first."""
    earlier = RUNS[:RUNS.index(seed)] if seed in RUNS else RUNS[:1]
    old = {v for s in earlier for v in draw(s)}
    if seed != SEED and seed != RUNS[1]:  # volumes the fixes after the second run were tried on
        old |= set((Path(__file__).parent / "tuned_volumes.txt").read_text().split())
    if not FRAME.exists():
        FRAME.parent.mkdir(parents=True, exist_ok=True)
        FRAME.write_bytes(get(f"{BASE}/VolumesMetadata.json"))
    by = collections.defaultdict(set)
    for v in json.loads(FRAME.read_text()):
        if v.get("reporter_slug") and v.get("volume_folder"):
            by[v["reporter_slug"]].add(v["volume_folder"])
    rng, jobs = random.Random(seed), []
    for slug in sorted(proving()):
        folders = sorted(f for f in by[slug] if f"{slug}~{f}" not in old)
        jobs += [f"{slug}~{f}" for f in rng.sample(folders, min(PER_PROVING, len(folders)))]
    rest = sorted(f"{s}~{f}" for s, fs in by.items() if s not in proving() for f in fs if f"{s}~{f}" not in old)
    jobs += rng.sample(rest, OTHERS)
    rng.shuffle(jobs)  # so a part of the run is itself a random sample
    return jobs


def tuned():
    """Opinions the earlier samples used while Redline's rules were being written."""
    if not TUNED.exists():
        import false_alarms as fa
        seen = [list(c[:3]) for seed in (20261117, 20261118) for c in fa.pick_seed(seed)]
        fa.SAMPLE = {"f2d": 200}
        seen += [list(c[:3]) for c in fa.pick_seed(20261129)]
        TUNED.write_text(json.dumps(seen))
    return {tuple(x) for x in json.loads(TUNED.read_text())}


def why(r):
    """A short code for the reason a citation was sent for checking."""
    if r["verdict"] != "UNVERIFIABLE":
        return ""
    s = r["reason"]
    for start, code in (("Courts cite a case starting", "courts_cite_page"), ("Redline has no page map", "volume_not_held"),
                        ("No case in Redline's data begins", "gap_in_map")):
        if s.startswith(start):
            return code
    for part, code in (("disagrees with how courts cite", "volume_not_trusted"), ("Without a case name", "no_name"),
                       ("it may be a short name", "short_name"), ("is the last page of", "shared_page"),
                       ("short order", "order_page"), ("after the last opinion", "after_last"),
                       ("parallel Supreme Court citation", "parallel"), ("parallel citation of", "parallel_differs")):
        if part in s:
            return code
    return r.get("reason_code") or "other"


def opinion(check, store, text):
    """Every citation in one opinion, and the words around each one called fabricated."""
    cites = check(store, text)["citations"]
    rows, flags, slips = [], [], []
    for c in cites:
        rows.append([c["reporter"], c["volume"], c["page"], c["verdict"][0], why(c), int(c["short"]), c["status"] or ""])
        if c["verdict"] == "FABRICATED" or c.get("correction"):
            a, b = c["span"]
            same = [[o["text"], o["name"], o["year"]] for o in cites if o is not c and not o["short"]
                    and o["volume"] and o["page"] and o["reporter"]]
            (flags if c["verdict"] == "FABRICATED" else slips).append({"citation": c["text"], "reporter": c["reporter"], "volume": c["volume"], "page": c["page"],
                          "year": c["year"], "name": c["name"], "short_name": c["short_name"], "short": c["short"],
                          "pin": c["pin"], "problem": c.get("problem"), "reason": c.get("reason"),
                          "context": " ".join(text[max(0, a - 220):b + 120].split()), "others": same,
                          **({"correction": c["correction"]["cite"], "corrected_name": c["correction"]["name"]} if c.get("correction") else {})})
    return {"rows": rows, "flags": flags, "slips": slips} if cites else None


def check_volume(store, job):
    from redline.verify import check
    slug, folder = job.split("~")
    skip = {n for s, f, n in _tuned if s == slug and f == folder}
    z = zipfile.ZipFile(io.BytesIO(get(f"{BASE}/{slug}/{folder}.zip")))
    out, n = [], 0
    for name in sorted(x for x in z.namelist() if re.search(r"(^|/)json/[^/]+\.json$", x)):
        stem = Path(name).stem
        if stem in skip:
            continue
        case = json.loads(z.read(name))
        text = "\n\n".join(o.get("text") or "" for o in (case.get("casebody") or {}).get("opinions") or [])
        if not text.strip():
            continue
        if found := opinion(check, store, text):
            n += len(found["rows"])
            out.append({"id": stem, "name": case.get("name_abbreviation"), "date": case.get("decision_date"), **found})
    return {"n": n, "job": job, "opinions": out}


if __name__ == "__main__":
    _tuned = tuned()
    pool.run("real", draw(), check_volume, workers=5)
