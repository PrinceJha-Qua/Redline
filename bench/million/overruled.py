"""Track 4: cases that courts themselves say were overruled. Does Redline know? (docs/BENCHMARK_PROTOCOL.md)

    python bench/million/overruled.py find      # read the volumes of Track 1 for "overruled by"
    python bench/million/overruled.py check     # ask Redline about each case found

Redline's list of overruled cases comes from one official table of Supreme Court decisions. This asks a different
source: opinions that write "Smith v. Jones, 1 F.3d 1 (1st Cir. 1993), overruled by Doe v. Roe, 2 F.3d 2 (1st Cir. 1995)".
"""
import collections
import concurrent.futures
import io
import json
import re
import sys
import zipfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
import real  # noqa: E402

FOUND = pool.SCRATCH / "overruled-found.json"
REP = r"(?:U\. ?S\.|F\. ?(?:2d|3d)|F\. ?Supp\. ?(?:2d|3d)|[NS]\. ?[EW]\. ?(?:2d|3d)|So\. ?(?:2d|3d)|P\. ?(?:2d|3d)|A\. ?(?:2d|3d)|A\. ?D\. ?(?:2d|3d)?|Cal\. ?(?:2d|3d|4th)|N\. ?Y\. ?(?:2d|3d)|Ga\. ?App\.)"
SAID = re.compile(r"(?P<vol>\d{1,3}) (?P<rep>" + REP + r") (?P<page>\d{1,4})\b(?P<mid>(?:[^;.()]|\.(?! [A-Z][a-z]+ [a-z]))*\([^()]*\d{4}\)),? "
                  r"(?P<how>overruled(?: in part)?(?:,? on (?:other|unrelated|different) grounds?)?,? (?:by|in)|abrogated(?: in part)?(?: on (?:other|unrelated|different) grounds?)? by) "
                  r"(?P<by>[^;()]{8,160})")


def read(job):
    slug, folder = job.split("~")
    z = zipfile.ZipFile(io.BytesIO(real.get(f"{real.BASE}/{slug}/{folder}.zip")))
    out = []
    for name in z.namelist():
        if re.search(r"(^|/)json/[^/]+\.json$", name):
            case = json.loads(z.read(name))
            text = " ".join(" ".join(o.get("text") or "" for o in (case.get("casebody") or {}).get("opinions") or []).split())
            for m in SAID.finditer(text):
                out.append({"cite": f"{m['vol']} {m['rep']} {m['page']}", "how": m["how"], "by": m["by"], "in": f"{job}~{Path(name).stem}",
                            "context": text[max(0, m.start() - 120):m.end()]})
    return out


def find():
    with concurrent.futures.ProcessPoolExecutor(3) as p:
        rows = [x for r in p.map(read, sorted(real.draw())) for x in r]
    FOUND.write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    print(len(rows), collections.Counter(re.sub(r",? (by|in)$", "", r["how"]) for r in rows).most_common(8))


def job(store, name):
    from redline.verify import check
    rows, seen = [], {}
    for x in json.loads(FOUND.read_text()):
        cites = check(store, x["context"])["citations"]
        c = next((c for c in cites if c["text"].replace(" ", "") == x["cite"].replace(" ", "")), None)
        if c:
            key = c["reporter"], c["volume"], c["page"]
            seen.setdefault(key, {"reporter": c["reporter"], "cite": c["text"], "name": c["name"], "verdict": c["verdict"], "status": c["status"], "said": []})
            seen[key]["said"].append([x["how"], x["by"], x["in"]])
    rows = list(seen.values())
    return {"n": len(rows), "rows": rows}


if __name__ == "__main__":
    if sys.argv[1] == "find":
        find()
    else:
        pool.run("overruled-first-run", ["all"], job, workers=1)
