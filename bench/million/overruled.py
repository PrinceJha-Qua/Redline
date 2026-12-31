"""Track 4: cases that courts themselves say were overruled. Does Redline know? (docs/BENCHMARK_PROTOCOL.md)

    python bench/million/overruled.py find      # read the volumes of Track 1 for "overruled by"
    python bench/million/overruled.py check     # ask Redline about each case found
    python bench/million/overruled.py find-since-2020 held_out.jsonl.gz     # the same, in opinions no part of Redline was built from
    python bench/million/overruled.py check overruled-since-2020
    REDLINE_DIRECTORY=data/directory python bench/million/overruled.py check overruled-since-2020-directory   # with the optional citation directory

Redline's list of overruled cases comes from one official table of Supreme Court decisions. This asks a different
source: opinions that write "Smith v. Jones, 1 F.3d 1 (1st Cir. 1993), overruled by Doe v. Roe, 2 F.3d 2 (1st Cir. 1995)".
"""
import collections
import concurrent.futures
import gzip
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


def find_since(path):
    rows = []
    with gzip.open(path, "rt", encoding="utf-8") as f:
        for line in f:
            if "overruled" not in line and "abrogated" not in line:
                continue
            o = json.loads(line)
            text = " ".join(o["text"].split())
            rows += [{"cite": f"{m['vol']} {m['rep']} {m['page']}", "how": m["how"], "by": m["by"], "in": o["cluster"],
                      "context": text[max(0, m.start() - 120):m.end()]} for m in SAID.finditer(text)]
    (pool.SCRATCH / "overruled-since-2020-found.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    print(len(rows), len({r["cite"] for r in rows}), collections.Counter(re.sub(r",? (by|in)$", "", r["how"]) for r in rows).most_common(8))


def job(store, name):
    from redline.verify import check
    rows, seen = [], {}
    for x in json.loads((FOUND if name == "all" else pool.SCRATCH / f"{name.removesuffix('-directory')}-found.json").read_text()):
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
    elif sys.argv[1] == "find-since-2020":
        find_since(sys.argv[2])
    elif len(sys.argv) > 2:
        pool.run(sys.argv[2], [sys.argv[2]], job, workers=1)
    else:
        pool.run("overruled-first-run", ["all"], job, workers=1)
