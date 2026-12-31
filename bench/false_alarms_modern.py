"""False alarms and missed fakes in the volumes added from CourtListener.

    python bench/false_alarms_modern.py --half tune --out /tmp/tune.json   # find and fix mistakes on this half
    python bench/false_alarms_modern.py      # the other half, reported once: -> bench/results/false_alarms_modern.json

Real citations: opinions since 2020 that ingest/attest.py held back (one in 20, chosen by id), so no citation
tested here helped to build the page maps. Every FABRICATED verdict on one is listed. It is counted as the court's own
slip only when the citation is shown to be wrong: the same two parties, in the same year, are in the store, in
CourtListener or in at least two other opinions at a citation that differs in one number or in the series, or the year
cited is before the series began. Anything else is counted as a Redline error.

Fakes: the same citations with the page or the volume changed, or with the name, court and year of another case.
"""
import argparse
import collections
import concurrent.futures
import functools
import gzip
import json
import multiprocessing as mp
import os
import random
import re
import subprocess
import sys
import time
import zlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ingest.attest import CITE, HOLDOUT_OF, _reporter, about_fakes  # noqa: E402
from ingest.courtlistener import RAW, REPORTERS, table  # noqa: E402

REVIEWS = ROOT / "bench" / "modern_reviews.json"
OUT = ROOT / "bench" / "results" / "false_alarms_modern.json"
SEED = 20261221
_store = None


def in_half(cluster, half):
    """The held-back opinions, split in two: "tune" to find mistakes with, "test" to report."""
    return (zlib.crc32(cluster.encode()) // HOLDOUT_OF % 2 == 1) == (half == "test")


def pick(volumes, target, half):
    """Held-out opinions, enough to give each reporter `target` citations into the new volumes."""
    rng, by_rep = random.Random(SEED), collections.defaultdict(list)
    with gzip.open(RAW / "held_out.jsonl.gz", "rt") as f:
        for line in f:
            cluster = re.search(r'"cluster": "(\d+)"', line[:200]).group(1)
            if not in_half(cluster, half):
                continue
            r = json.loads(line)
            if about_fakes(r["text"]):
                continue
            hits = collections.Counter()
            for m in CITE.finditer(r["text"]):
                prefix = REPORTERS[_reporter(m.group(2))]
                hits[prefix] += f"{prefix}:{int(m.group(1))}" in volumes
            for prefix, n in hits.items():
                if n:
                    by_rep[prefix].append((n, r["id"], r["cluster"], r["text"]))
    chosen, have = {}, collections.Counter()
    for prefix in sorted(by_rep, key=lambda p: len(by_rep[p])):
        pool = by_rep[prefix]
        rng.shuffle(pool)
        for n, oid, cluster, text in pool:
            if have[prefix] >= target:
                break
            chosen[oid] = (cluster, text)
            have[prefix] += n
    return chosen


def _open(path):
    """One worker: its store, and eyecite's court lookup remembered (it is half the running time, and courts repeat)."""
    global _store
    import eyecite.helpers
    eyecite.helpers.get_court_by_paren = functools.lru_cache(maxsize=None)(eyecite.helpers.get_court_by_paren)
    from redline.store import Store
    _store = Store(path)


def _slip(cite, problem):
    """Where the cited case really is, when that shows the court wrote a wrong volume or page."""
    from redline.agent import did_you_mean, same_parties
    from redline.verify import _named_in_volume_pages, reporter_prefixes
    if problem == "series_not_in_print":
        return "the series did not exist in the year cited"
    prefix = reporter_prefixes(_store).get(cite["reporter"])
    hits = did_you_mean(_store, cite["name"], limit=5)
    for word in sorted(re.findall(r"[a-z]{4,}", cite["name"].lower()), key=len, reverse=True)[:3]:
        hits += _named_in_volume_pages(_store, f"{prefix}:{cite['volume']}", word)
    for h in hits:
        m = re.fullmatch(r"(\d+) (.+) (\d+)", h["cite"])
        if not m or m.group(2) != cite["reporter"] or " v" not in cite["name"] or not same_parties(cite["name"], h["name"]):
            continue
        vol, page = int(m.group(1)), int(m.group(3))
        if (vol == cite["volume"]) != (page == cite["page"]) and abs((h.get("year") or cite["year"] or 0) - (cite["year"] or 0)) <= 1:
            return f"{h['name']} is {h['cite']}"
    return ""


def _one_slip(cite, vol, rep, page):
    """The citation differs from (vol, rep, page) in one thing only: the volume, the page or the series."""
    return (cite["volume"] == vol) + (cite["page"] == page) + (cite["reporter"] == rep) == 2


def _lines(path, words):
    """Lines of a gzipped table that mention one of the words (zgrep reads 10 million rows in about a minute)."""
    p = subprocess.Popen(["zgrep", "-iE", "|".join(sorted(words)), str(path)], stdout=subprocess.PIPE, text=True)
    yield from (line.rstrip("\n").split("\t") for line in p.stdout)
    p.wait()


def explain(flagged):
    """Look for each flagged case in all of CourtListener, and in how other opinions cite it. Where the same parties,
    in the same year, are found one slip away from the citation as written, the court wrote a wrong number."""
    from redline.agent import _GENERIC, same_parties

    def key(name):  # its most telling word
        return max((w for w in re.findall(r"[a-z]{4,}", name.lower()) if w not in _GENERIC), key=len, default="")
    by_word = collections.defaultdict(list)
    for x in flagged:
        x["name"] = re.sub(r"^.*?[.”\"]\s+(?=[A-Z][\w’'-]+ v\. )", "", x["name"])  # "the States.” Trump v. Anderson"
        if not x["slip"] and " v. " in x["name"] and key(x["name"]):
            by_word[key(x["name"])].append(x)
    if not by_word:
        return
    found = collections.defaultdict(list)
    for cid, filed, name, full, *_ in _lines(RAW / "clusters.tsv.gz", by_word):
        for x in (x for w, xs in by_word.items() if w in f"{name} {full}".lower() for x in xs):
            if same_parties(x["name"], name or full) and (not x["year"] or abs(int(filed[:4] or 0) - x["year"]) <= 1):
                found[cid].append((x, name or full))
    for vol, rep, page, cid in table("citations", ("volume", "reporter", "page", "cluster_id")):
        for x, name in found.get(cid, ()):
            if vol.isdigit() and page.isdigit() and _one_slip(x, int(vol), rep, int(page)):
                x["slip"] = f"{name} is {vol} {rep} {page} (CourtListener)"
    seen = collections.defaultdict(set)
    todo = [x for xs in by_word.values() for x in xs]
    for rep, vol, page, name, _, year, _, citing in _lines(RAW / "attested.tsv.gz", by_word):
        for i, x in enumerate(todo):
            if not x["slip"] and _one_slip(x, int(vol), rep, int(page)) and same_parties(x["name"], name) \
                    and (not x["year"] or not year or abs(int(year) - x["year"]) <= 1):
                seen[i, name, f"{vol} {rep} {page}"].add(citing)
    for (i, name, cite), by in sorted(seen.items(), key=lambda kv: len(kv[1])):
        if len(by) >= 2:
            todo[i]["slip"] = f"{name} is cited as {cite} by {len(by)} other opinions"


BEFORE, AFTER, LEAD = 1500, 400, 400  # characters of the opinion read around each citation


def _passages(text, volumes):
    """The parts of an opinion around its citations into the new volumes: (passage, first position that counts).
    A citation near the start of a passage may have lost the start of its case name, so it is not scored."""
    spans = []
    for m in CITE.finditer(text):
        if f"{REPORTERS[_reporter(m.group(2))]}:{int(m.group(1))}" in volumes:
            a, b = max(0, m.start() - BEFORE), min(len(text), m.end() + AFTER)
            if spans and a <= spans[-1][1]:
                spans[-1][1] = b
            else:
                spans.append([a, b])
    return [(text[a:b], LEAD if a else 0) for a, b in spans]


def _check(item):
    from redline.verify import verify
    from redline.citations import extract
    from redline.verify import listed_volumes
    oid, (cluster, whole) = item
    rng = random.Random(int(oid))
    real, fakes = [], []
    cites = [(c, text) for text, lead in _passages(whole, listed_volumes(_store)) for c in extract(text)
             if c["reporter"] in REPORTERS and c["volume"] and c["page"] and c["span"][0] >= lead]
    for c, text in cites:
        r = verify(_store, c)
        row = {"reporter": c["reporter"], "volume": c["volume"], "page": c["page"], "year": c["year"], "verdict": r["verdict"], "short": c["short"], "code": r.get("reason_code")}
        if r["verdict"] == "FABRICATED":
            a, b = c["span"]
            row.update(citation=c["text"], name=c["name"], problem=r["problem"], reason=r["reason"], opinion=cluster,
                       context=" ".join(text[max(0, a - 160):b + 80].split()), slip=_slip(c, r["problem"]))
        real.append(row)
        if r["verdict"] != "VERIFIED" or c["short"] or not c["name"]:
            continue
        others = [o for o, _ in cites if o["name"] and o["name"] != c["name"]]
        for kind in ("page", "volume", "name"):
            f = dict(c, parties="", short_name="", pin=None)
            if kind == "page":
                f["page"] = max(1, c["page"] + rng.choice((-1, 1)) * rng.randint(2, 300))
            elif kind == "volume":
                f["volume"] = max(1, c["volume"] + rng.choice((-1, 1)) * rng.randint(1, 20))
            elif others:
                other = rng.choice(others)
                f.update(name=other["name"], court=other["court"], year=other["year"] or c["year"])
            else:
                continue
            f["text"] = f"{f['volume']} {f['reporter']} {f['page']}"
            fakes.append({"reporter": c["reporter"], "volume": f["volume"], "kind": kind, "verdict": verify(_store, f)["verdict"],
                          "cite": f"{f['name']}, {f['text']}"})
    return real, fakes


def sanctioned(store, volumes):
    """Citations US courts found fabricated (bench/wild.py replay) that point into the new volumes."""
    from redline.verify import check
    replay = json.loads((ROOT / "bench" / "results" / "replay_all.json").read_text())
    out = []
    for f in replay["rows"]:
        for c in f["citations"]:
            found = [x for x in check(store, c["court_said"])["citations"] if x["text"] == c["citation"]]
            if found and f"{REPORTERS.get(found[0]['reporter'])}:{found[0]['volume']}" in volumes:
                out.append({"case": f["case"], "date": f["date"], "citation": c["citation"], "name": found[0]["name"],
                            "before": c["verdict"], "now": found[0]["verdict"], "reason": found[0]["reason"]})
    return out


def tally(flagged):
    """Court errors and Redline errors among the flags, after the reviews by hand in bench/modern_reviews.json."""
    reviews = {(r["citation"], r["name"]): r["evidence"] for r in json.loads(REVIEWS.read_text())["reviews"]}
    for x in flagged:
        if not x["slip"] and (x["citation"], x["name"]) in reviews:
            x.update(slip=reviews[x["citation"], x["name"]], reviewed=True)
    typos = sum(bool(x["slip"]) for x in flagged)
    return {"court_typos": typos, "redline_errors": len(flagged) - typos,
            "flagged": sorted(flagged, key=lambda x: (bool(x["slip"]), x["citation"]))}


def review(out):
    """Apply reviews written after a run to its results, without checking the citations again."""
    run = json.loads(Path(out).read_text())
    for prefix, row in run["reporters"].items():
        row.update(tally(row["flagged"]))
        print(f"  {row['reporter']:14} {row['citations']:6,} real, {row['court_typos']} court typos, {row['redline_errors']} errors")
    Path(out).write_text(json.dumps(run, indent=1, ensure_ascii=False))


def _survey(path):
    """The volumes under test, and the verdicts on fakes courts found. In a process of its own: a store's memory
    (6 GB for the all-cases store) comes back only when its process ends."""
    from redline.store import Store
    from redline.verify import listed_volumes
    s = Store(path)
    volumes = listed_volumes(s)
    return volumes, sanctioned(s, volumes)


def main(path, target, workers, out, half):
    os.environ["REDLINE_TRY_PROVES"] = ",".join(REPORTERS.values())
    t0 = time.time()
    spawn = mp.get_context("spawn")
    with concurrent.futures.ProcessPoolExecutor(1, spawn) as alone:
        volumes, courts_found = alone.submit(_survey, path).result()
    print("found fabricated by a court: " + str(dict(collections.Counter(x["now"] for x in courts_found))), flush=True)
    chosen = pick(volumes, target, half)
    print(f"{len(chosen):,} held-out opinions ({time.time() - t0:.0f}s)", flush=True)
    real, fakes, done = [], [], 0
    with concurrent.futures.ProcessPoolExecutor(workers, spawn, _open, (path,)) as pool:  # raises if a worker is killed
        for r, f in pool.map(_check, chosen.items(), chunksize=8):
            real += [x for x in r if f"{REPORTERS[x['reporter']]}:{x['volume']}" in volumes]
            fakes += [x for x in f if f"{REPORTERS[x['reporter']]}:{x['volume']}" in volumes]
            done += 1
            if done % 2000 == 0:
                print(f"{done:,} opinions, {len(real):,} citations ({time.time() - t0:.0f}s)", flush=True)
    explain([x for x in real if x["verdict"] == "FABRICATED"])
    result = {}
    for rep, prefix in REPORTERS.items():
        mine = [x for x in real if x["reporter"] == rep]
        if not mine:
            continue
        flagged = [x for x in mine if x["verdict"] == "FABRICATED"]
        counted = tally(flagged)
        kinds = {}
        for kind in ("page", "volume", "name"):
            fs = [x["verdict"] for x in fakes if x["reporter"] == rep and x["kind"] == kind]
            kinds[kind] = {"tested": len(fs), **collections.Counter(fs)}
        result[prefix] = {"reporter": rep, "citations": len(mine), "verdicts": dict(collections.Counter(x["verdict"] for x in mine)),
                          "passed_as_real": [x["cite"] for x in fakes if x["reporter"] == rep and x["verdict"] == "VERIFIED"][:12],
                          "fakes": kinds, **counted}
        n = len(mine)
        print(f"  {rep:14} {n:6,} real: verified {sum(x['verdict'] == 'VERIFIED' for x in mine) / n:5.1%}, "
              f"flagged {len(flagged)} ({counted['court_typos']} court typos, {counted['redline_errors']} errors) | fakes proved: "
              + ", ".join(f"{k} {v.get('FABRICATED', 0) / max(1, v['tested']):.0%} (passed {v.get('VERIFIED', 0) / max(1, v['tested']):.1%})"
                          for k, v in kinds.items()))
    Path(out).write_text(json.dumps({"store": Path(path).name, "seed": SEED, "half": half, "target": target, "opinions": len(chosen),
                                     "seconds": round(time.time() - t0), "sanctioned": courts_found, "reporters": result}, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--store", default=str(ROOT / "data" / "redline-us.sqlite"))
    ap.add_argument("--citations", type=int, default=3000)
    ap.add_argument("--workers", type=int, default=max(1, mp.cpu_count() - 1))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--half", choices=("tune", "test"), default="test")
    ap.add_argument("--review", action="store_true", help="only apply bench/modern_reviews.json to the results in --out")
    a = ap.parse_args()
    review(a.out) if a.review else main(a.store, a.citations, a.workers, a.out, a.half)
