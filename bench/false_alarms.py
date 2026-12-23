"""How often does Redline call a real citation fabricated?

Takes a fixed random sample of published opinions from the Caselaw Access Project, checks every
citation the judges wrote, and lists every FABRICATED verdict for review. Citations in published
opinions are real, so each one is a false alarm unless the opinion's own text is wrong (an OCR error
or a typo by the court), which the review records.

    python bench/false_alarms.py            # 400 F.3d + 100 U.S. opinions -> bench/results/false_alarms.json
    python bench/false_alarms.py --holdout  # a different 500, never used to tune Redline
    python bench/false_alarms.py --reporter FSupp2d --citations 1500 --seed 20261202
"""
import argparse
import collections
import gzip
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from redline.reporters import series_dates  # noqa: E402
from redline.store import Store  # noqa: E402
from redline.verify import check  # noqa: E402

RAW = ROOT / "data" / "raw" / "cap"
TEXT = ROOT / "data" / "raw" / "cap-text"
REPORTERS_ALL = ROOT / "data" / "reporters_all.json"
HOLDOUT = "--holdout" in sys.argv  # a second sample with another seed, never used to tune Redline
F2D = "--f2d" in sys.argv
OUT = ROOT / "bench" / "results" / (
    "false_alarms-f2d.json" if F2D else ("false_alarms-holdout.json" if HOLDOUT else "false_alarms.json")
)
TEXT_ERRORS = {e["citation"]: e["evidence"]
               for e in json.loads((ROOT / "bench" / "text_errors.json").read_text())["errors"]}
SAMPLE = {"f2d": 200} if F2D else {"f3d": 400, "us": 100}
SEED = 20261129 if F2D else (20261118 if HOLDOUT else 20261117)
MIN_WORDS = 1500  # opinions long enough to cite things
REPORTER_ABBR = {"f3d": "F.3d", "f2d": "F.2d", "us": "U.S."}


def _vol_num(path):
    m = re.match(r"\d+", path.name)
    return int(m.group())


def _vol_folder(path):
    return path.name[:-8] if path.name.endswith(".json.gz") else path.name[:-5]


def _vol_files(directory):
    by_vol = {}
    for p in directory.glob("[0-9]*.json"):
        by_vol[_vol_num(p)] = p
    for p in directory.glob("[0-9]*.json.gz"):
        by_vol.setdefault(_vol_num(p), p)
    return [by_vol[k] for k in sorted(by_vol)]


def _all_vol_files(directory):
    by_folder = {}
    if not directory.exists():
        return []
    for p in directory.glob("[0-9]*.json"):
        by_folder[_vol_folder(p)] = p
    for p in directory.glob("[0-9]*.json.gz"):
        by_folder.setdefault(_vol_folder(p), p)
    return [by_folder[f] for f in sorted(by_folder, key=lambda k: (_vol_num(by_folder[k]), len(k), k))]


def _read_json(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(path.read_text())


def pick():
    rng = random.Random(SEED)
    chosen = []
    for slug, n in SAMPLE.items():
        pool = []
        for f in _vol_files(RAW / slug):
            vol = str(_vol_num(f))
            for r in _read_json(f):
                if (r.get("analysis") or {}).get("word_count", 0) >= MIN_WORDS and (slug != "us" or r["decision_date"] >= "1990"):
                    pool.append((slug, vol, r["file_name"], r["name_abbreviation"]))
        chosen += rng.sample(pool, n)
    if HOLDOUT and not F2D:  # disjoint from the tuning sample
        tuned = set(pick_seed(20261117))
        chosen = [c for c in chosen if c not in tuned]
    return chosen


def pick_seed(seed):
    rng, out = random.Random(seed), []
    for slug, n in SAMPLE.items():
        pool = []
        for f in _vol_files(RAW / slug):
            vol = str(_vol_num(f))
            for r in _read_json(f):
                if (r.get("analysis") or {}).get("word_count", 0) >= MIN_WORDS and (slug != "us" or r["decision_date"] >= "1990"):
                    pool.append((slug, vol, r["file_name"], r["name_abbreviation"]))
        out += rng.sample(pool, n)
    return out


def fetch(item):
    slug, folder, name, _ = item
    path = TEXT / slug / folder / f"{name}.json"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://static.case.law/{slug}/{folder}/cases/{name}.json"
        for attempt in range(4):
            try:
                body = urllib.request.urlopen(
                    urllib.request.Request(url, headers={"User-Agent": "redline-bench/0.1"}), timeout=120
                ).read()
                json.loads(body)
                tmp = path.with_suffix(".json.part")
                tmp.write_bytes(body)
                tmp.rename(path)
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
                if attempt == 3:
                    raise
                time.sleep(1 + attempt)
            except Exception:
                if attempt == 3:
                    raise
                time.sleep(1 + attempt)
    case = json.loads(path.read_text())
    return "\n\n".join(o.get("text", "") for o in case.get("casebody", {}).get("opinions", []))


def _pool_from_file(args):
    slug, path, min_date = args
    folder = _vol_folder(path)
    out = []
    for r in _read_json(path):
        if (r.get("analysis") or {}).get("word_count", 0) < MIN_WORDS:
            continue
        dt = r.get("decision_date") or ""
        if min_date and dt < min_date:
            continue
        out.append((slug, folder, r["file_name"], r.get("name_abbreviation") or ""))
    return out


def _jurisdiction_slugs(cand, all_rows):
    jurs = set(cand.get("jurisdictions") or [])
    if jurs == {"U.S."}:
        return [
            r["slug"]
            for r in all_rows
            if r["slug"] != cand["slug"]
            and r.get("parsed") and not r.get("ambiguous") and r.get("eyecite")
            and "U.S." in (r.get("jurisdictions") or [])
            and "Regional" not in (r.get("jurisdictions") or [])
            and (RAW / r["slug"]).exists()
        ]
    state_jurs = jurs - {"Regional", "U.S."}
    if not state_jurs:
        state_jurs = jurs
    return [
        r["slug"]
        for r in all_rows
        if r["slug"] != cand["slug"]
        and r.get("parsed") and not r.get("ambiguous") and r.get("eyecite")
        and (set(r.get("jurisdictions") or []) & state_jurs)
        and (RAW / r["slug"]).exists()
    ]


def run_reporter(prefix, target_citations=1500, seed=20261202, out_path=None, store=None, pool_cache=None):
    all_rows = json.loads(REPORTERS_ALL.read_text())
    cand = next((r for r in all_rows if r.get("prefix") == prefix and r.get("parsed") and not r.get("ambiguous")), None)
    if not cand:
        raise ValueError(f"Unknown or ambiguous candidate prefix: {prefix}")

    cand_slug = cand["slug"]
    cand_abbr = cand["eyecite"]
    other_slugs = sorted(_jurisdiction_slugs(cand, all_rows))
    dates = series_dates(cand_abbr)
    min_date = f"{dates[0] - 1}-01-01" if dates and dates[0] else ""

    def _get_slug_pool(slug):
        key = (slug, min_date)
        if pool_cache is not None and key in pool_cache:
            return pool_cache[key]
        files = [(slug, p, min_date) for p in _all_vol_files(RAW / slug)]
        with ThreadPoolExecutor(8) as pool:
            res = [item for chunk in pool.map(_pool_from_file, files) for item in chunk]
        res.sort()
        if pool_cache is not None:
            pool_cache[key] = res
        return res

    own_pool = list(_get_slug_pool(cand_slug))
    other_pool = [item for s in other_slugs for item in _get_slug_pool(s)]
    other_pool.sort()

    rng = random.Random(seed)
    rng.shuffle(own_pool)
    rng.shuffle(other_pool)

    # Interleave 2 from own reporter + 1 from same-jurisdiction reporters so both are represented.
    stream = []
    oi, xi = 0, 0
    while oi < len(own_pool) or xi < len(other_pool):
        for _ in range(2):
            if oi < len(own_pool):
                stream.append(own_pool[oi])
                oi += 1
        if xi < len(other_pool):
            stream.append(other_pool[xi])
            xi += 1

    os.environ["REDLINE_TRY_PROVES"] = prefix
    if store is None:
        store = Store()
    abbr_by_slug = {r["slug"]: r["eyecite"] for r in all_rows if r.get("eyecite")}
    verdicts, problems = collections.Counter(), collections.Counter()
    flagged = []
    opinions_checked = 0
    total = 0
    started = time.perf_counter()

    batch_size = 24
    with ThreadPoolExecutor(8) as pool:
        for i in range(0, len(stream), batch_size):
            if total >= target_citations:
                break
            batch = stream[i:i + batch_size]
            texts = list(pool.map(fetch, batch))
            for item, text in zip(batch, texts):
                if text is None:
                    continue
                slug, folder, name, title = item
                opinions_checked += 1
                result = check(store, text)
                for c in result["citations"]:
                    if c["reporter"] != cand_abbr:
                        continue
                    total += 1
                    verdicts[c["verdict"]] += 1
                    if c["verdict"] == "FABRICATED":
                        problems[c.get("problem")] += 1
                        a, b = c["span"]
                        flagged.append({
                            "opinion": f"{title}, {folder} {abbr_by_slug.get(slug, slug)} ({name})",
                            "citation": c["text"],
                            "problem": c.get("problem"),
                            "reason": c["reason"],
                            "context": " ".join(text[max(0, a - 130):b + 70].split()),
                            "text_error": TEXT_ERRORS.get(c["text"]),
                        })
                if total >= target_citations:
                    break

    seconds = time.perf_counter() - started
    text_errors = sum(1 for f in flagged if f["text_error"])
    redline_errors = len(flagged) - text_errors
    out = {
        "reporter": cand_abbr,
        "prefix": prefix,
        "slug": cand_slug,
        "same_jurisdiction_slugs": other_slugs,
        "min_decision_date": min_date or None,
        "seed": seed,
        "target_citations": target_citations,
        "opinions": opinions_checked,
        "citations": total,
        "verdicts": dict(verdicts),
        "fabricated": len(flagged),
        "fabricated_rate": round(len(flagged) / total, 5) if total else None,
        "by_problem": dict(problems),
        "text_errors": text_errors,
        "redline_errors": redline_errors,
        "redline_error_rate": round(redline_errors / total, 6) if total else None,
        "seconds": round(seconds, 1),
        "flagged": flagged,
    }
    target = Path(out_path) if out_path else (ROOT / "bench" / "results" / f"false_alarms-{prefix}.json")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"[{prefix}] {opinions_checked} opinions, {total:,} citations to {cand_abbr} in {seconds:.0f}s: {dict(verdicts)}")
    print(f"  called fabricated: {len(flagged)} ({out['fabricated_rate']:.3%}) {dict(problems)}")
    return out


def main(out_path=None):
    items = pick()
    with ThreadPoolExecutor(8) as pool:
        texts = list(pool.map(fetch, items))
    store = Store()
    verdicts, problems = collections.Counter(), collections.Counter()
    flagged = []
    started = time.perf_counter()
    for (slug, vol, name, title), text in zip(items, texts):
        if text is None:
            continue
        result = check(store, text)
        for c in result["citations"]:
            verdicts[c["verdict"]] += 1
            if c["verdict"] == "FABRICATED":
                problems[c.get("problem")] += 1
                a, b = c["span"]
                flagged.append({"opinion": f"{title}, {vol} {REPORTER_ABBR[slug]} ({name})",
                                "citation": c["text"], "problem": c.get("problem"), "reason": c["reason"],
                                "context": " ".join(text[max(0, a - 160):b + 60].split())})
    seconds = time.perf_counter() - started
    total = sum(verdicts.values())
    for f in flagged:
        f["text_error"] = TEXT_ERRORS.get(f["citation"])
    text_errors = sum(1 for f in flagged if f["text_error"])
    redline_errors = len(flagged) - text_errors
    out = {"sample": SAMPLE, "seed": SEED, "opinions": len(items), "citations": total, "verdicts": dict(verdicts),
           "fabricated": len(flagged), "fabricated_rate": round(len(flagged) / total, 5) if total else None,
           "by_problem": dict(problems), "text_errors": text_errors, "redline_errors": redline_errors,
           "redline_error_rate": round(redline_errors / total, 6) if total else None,
           "seconds": round(seconds, 1), "flagged": flagged}
    target = Path(out_path) if out_path else OUT
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"{len(items)} opinions, {total:,} citations checked in {seconds:.0f}s: {dict(verdicts)}")
    print(f"called fabricated: {len(flagged)} ({out['fabricated_rate']:.3%}) {dict(problems)}")
    print(f"  errors in the opinion text itself (OCR or typo, confirmed): {text_errors}")
    print(f"  Redline errors: {redline_errors} ({out['redline_error_rate']:.4%} of citations)")
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--holdout", action="store_true")
    ap.add_argument("--f2d", action="store_true")
    ap.add_argument("--reporter", default=None)
    ap.add_argument("--reporters", default=None)
    ap.add_argument("--citations", type=int, default=1500)
    ap.add_argument("--seed", type=int, default=20261202)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()
    if args.reporters:
        shared_store = Store()
        pool_cache = {}
        for p in [x.strip() for x in args.reporters.split(",") if x.strip()]:
            run_reporter(p, args.citations, args.seed, store=shared_store, pool_cache=pool_cache)
    elif args.reporter:
        run_reporter(args.reporter, args.citations, args.seed, args.out)
    else:
        main(args.out)
