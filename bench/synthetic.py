"""200,000 citations with known answers, built from the raw court data and checked by Redline.

No model is involved anywhere: every label comes from the Caselaw Access Project metadata Redline was
built from (data/raw/cap), and every fake is confirmed fake against that same metadata before it is used.

For each of the reporters where Redline proves fabrication:

  real            a case exactly as CAP records it: "Name, vol Rep page (court year)". Must not be flagged.
  wrong_page      the right name and volume, a page that belongs to a different case in that volume
  wrong_volume    the right name and page, a volume a few numbers off
  swapped_name    a real citation carrying the name of an unrelated case from the same reporter
  invented_name   a made-up party name on a real citation (the Mata v. Avianca pattern)
  phantom_series  the right name and numbers in a reporter series that was never printed (F.5th)

And two kinds where only the year is wrong. The case exists on that page, so the right answer is VERIFIED
with a year warning, not a fake:

  wrong_year      a real citation dated a few years off
  impossible_year a real citation dated before its reporter series began

A fake is used only if no case in the cited volume whose pages cover the cited page shares a
distinctive party word with the cited name: what a lawyer would accept as "that case, that page".

    python bench/synthetic.py data/packs/redline-us-all-hybrid [--per 10000] [--seed 7] [--workers 2]
        -> bench/results/synthetic.json, bench/results/synthetic_sample.jsonl (first 50 of each kind)
"""
import argparse
import collections
import concurrent.futures
import functools
import gzip
import json
import multiprocessing
import random
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
RAW = ROOT / "data" / "raw" / "cap"
OUT = ROOT / "bench" / "results" / "synthetic.json"
SAMPLE = ROOT / "bench" / "results" / "synthetic_sample.jsonl"
FAKE_KINDS = ("wrong_page", "wrong_volume", "swapped_name", "invented_name", "phantom_series")
YEAR_KINDS = ("wrong_year", "impossible_year")  # the case is real: a warning, never a fake
REAL_KINDS = ("real",) + YEAR_KINDS
NEVER_PRINTED = {"us": "U.S.2d", "f3d": "F.5th", "f-supp-2d": "F. Supp. 5th", "f-supp-3d": "F. Supp. 5th",
                 "ad": "A.D.5th", "ad2d": "A.D.5th",
                 "ad3d": "A.D.5th", "ga-app": "Ga. App. 3d", "so3d": "So. 5th", "sw2d": "S.W.5th", "sw3d": "S.W.5th"}
GENERIC = {"inc", "corp", "corporation", "company", "insurance", "mutual", "services", "national", "united",
           "states", "america", "american", "county", "city", "state", "board", "people", "matter", "estate",
           "commonwealth", "department", "commission", "bank", "association", "assn", "group", "holdings",
           "the", "and", "llc", "ltd", "dept", "federal", "york", "texas", "florida", "georgia", "town",
           "village", "district", "school", "authority", "trust", "nat'l", "ins.", "co.", "re", "ex", "rel"}
SURNAMES = ("Halvorsen", "Quintrell", "Abernathy", "Delacroix", "Vantongeren", "Moskowitz", "Ferreira", "Okonkwo",
            "Castellano", "Lindqvist", "Brannigan", "Thibodeaux", "Kowalczyk", "Ashworth", "Pemberton", "Yablonski",
            "Marchetti", "Galloway", "Sorensen", "Whitcombe", "Iversen", "Dunmore", "Ravensworth", "Szymanski")
ENTITIES = ("Holdings, Inc.", "Logistics Corp.", "Realty, LLC", "Ins. Co.", "Mfg. Co.", "Partners, L.P.",
            "Health Sys., Inc.", "Transit Auth.", "Constr. Co.", "Fin. Servs., LLC")


def words(name):
    return {w for w in re.findall(r"[a-z][a-z']{3,}", (name or "").lower()) if w not in GENERIC}


def page(text, last=False):
    nums = re.findall(r"\d+", str(text or ""))
    return int(nums[-1 if last else 0]) if nums else None


def load(slug):
    """{volume: [(first, last, name, year, court)]} from the raw CAP files, by the store's rules."""
    out = collections.defaultdict(list)
    seen = set()
    for p in sorted((RAW / slug).glob("[0-9]*.json*")):
        stem = p.name.split(".json")[0]
        if stem in seen:
            continue
        seen.add(stem)
        vol = int(re.match(r"\d+", stem).group())
        with (gzip.open(p, "rt", encoding="utf-8") if p.suffix == ".gz" else open(p, encoding="utf-8")) as f:
            for r in json.load(f):
                first, last = page(r.get("first_page")), page(r.get("last_page"), last=True)
                if first is None:
                    continue
                if slug == "us" and ((r.get("analysis") or {}).get("word_count") or 0) < 300:
                    continue  # U.S. Reports order lists, not cases (the store's rule)
                year = int(r["decision_date"][:4]) if r.get("decision_date") else None
                out[vol].append((first, max(last or first, first), r.get("name_abbreviation") or r.get("name") or "",
                                 year, (r.get("court") or {}).get("name_abbreviation") or ""))
    return out


def covering(vol_cases, pg):
    return [c for c in vol_cases if c[0] <= pg <= c[1]]


def is_fake(vols, vol, pg, name):
    """True when no case covering that page of that volume shares a distinctive word with the name."""
    w = words(name)
    return bool(w) and not any(w & words(c[2]) for c in covering(vols.get(vol, ()), pg))


def cite(name, vol, rep, pg, court, year):
    paren = f"({year})" if rep == "U.S." else f"({court} {year})"
    return f"{name}, {vol} {rep} {pg} {paren}"


def build(slug, rep, first_year, last_year, per, rng):
    vols = load(slug)
    allc = [(v, c) for v, cs in vols.items() for c in cs if c[3] and words(c[2])]
    vol_nums = sorted(vols)
    items = []
    for v, c in rng.sample(allc, min(per, len(allc))):
        items.append({"kind": "real", "text": cite(c[2], v, rep, c[0], c[4], c[3])})
    n_each = per // len(FAKE_KINDS)
    tries = collections.Counter()
    for kind in FAKE_KINDS + ("impossible_year",):
        made = 0
        while made < n_each and tries[kind] < n_each * 40:
            tries[kind] += 1
            v, c = rng.choice(allc)
            name, pg, vol, year = c[2], c[0], v, c[3]
            r = rep
            if kind == "wrong_page":
                others = [o for o in vols[v] if not (words(o[2]) & words(name))]
                if not others:
                    continue
                o = rng.choice(others)
                pg = rng.randint(o[0], o[1])
            elif kind == "wrong_volume":
                vol = v + rng.choice([-1, 1]) * rng.randint(1, 15)
                if vol not in vols:
                    continue
            elif kind == "swapped_name":
                v2, c2 = rng.choice(allc)
                name = c2[2]
            elif kind == "invented_name":
                name = f"{rng.choice(SURNAMES)} v. {rng.choice(SURNAMES)} {rng.choice(ENTITIES)}"
            elif kind == "phantom_series":
                r = NEVER_PRINTED[slug]
            elif kind == "impossible_year":
                if not first_year:
                    continue
                year = first_year - rng.randint(5, 40)
            if kind in ("wrong_page", "wrong_volume", "swapped_name", "invented_name") and not is_fake(vols, vol, pg, name):
                continue  # by chance a real case: not a fake, so not used
            items.append({"kind": kind, "text": cite(name, vol, r, pg, c[4], year)})
            made += 1
    for v, c in rng.sample(allc, min(n_each, len(allc))):
        shift = rng.choice([-1, 1]) * rng.randint(3, 8)
        if (first_year and c[3] + shift < first_year) or (last_year and c[3] + shift > last_year):
            shift = -shift  # outside the series' years would be an impossible year, a different kind
        if (first_year and c[3] + shift < first_year) or (last_year and c[3] + shift > last_year):
            continue
        items.append({"kind": "wrong_year", "text": cite(c[2], v, rep, c[0], c[4], c[3] + shift)})
    return items, len(allc)


def _open(path):
    """One worker: its store, and eyecite's court lookup remembered (it is most of the running time, and courts repeat)."""
    import eyecite.helpers
    from redline.store import Store
    global _store
    _store = Store(path)
    eyecite.helpers.get_court_by_paren = functools.lru_cache(maxsize=None)(eyecite.helpers.get_court_by_paren)


def run_reporter(slug, prefix, eyecite_name, per, seed):
    from redline.verify import check
    rep = _store.query("MATCH (r:Reporter {prefix: $p}) RETURN r.abbr AS abbr, r.first_year AS first_year, "
                       "r.last_year AS last_year", {"p": prefix})[0]
    rep_abbr = rep["abbr"]
    t0 = time.time()
    items, pool = build(slug, eyecite_name, rep["first_year"], rep["last_year"], per, random.Random(f"{seed} {slug}"))
    built = time.time() - t0
    samples, examples = [], collections.defaultdict(list)
    by = collections.defaultdict(collections.Counter)
    t1 = time.time()
    for it in items:
        res = check(_store, it["text"])
        cs = res["citations"]
        verdict = cs[0]["verdict"] if cs else "NOT_FOUND"
        warned = bool(cs and any("Cited as" in w for w in cs[0].get("warnings") or []))
        by[it["kind"]][verdict] += 1
        if verdict == "UNVERIFIABLE":
            why = cs[0].get("reason_code") or ("unaudited_volume" if "page map" in cs[0]["reason"] else
                                               "after_last_opinion" if "after the last opinion" in cs[0]["reason"]
                                               else "no_readable_name" if "Without a case name" in cs[0]["reason"]
                                               else "other")
            by[it["kind"]]["why:" + why] += 1
        by[it["kind"]]["n"] += 1
        if it["kind"] in YEAR_KINDS:
            by[it["kind"]]["warned"] += warned
        wrong = (verdict == "FABRICATED") if it["kind"] in REAL_KINDS else (verdict != "FABRICATED")
        cap = 200 if it["kind"] in REAL_KINDS else 8  # every one of these is listed for review
        if wrong and len(examples[it["kind"]]) < cap:
            examples[it["kind"]].append({"text": it["text"], "verdict": verdict,
                                         "reason": (cs[0]["reason"] if cs else "")[:200]})
        if sum(1 for s in samples if s["kind"] == it["kind"]) < 5:
            samples.append({"reporter": rep_abbr, "kind": it["kind"], "text": it["text"], "verdict": verdict})
    result = {"cases_in_pool": pool, "build_seconds": round(built, 1), "check_seconds": round(time.time() - t1, 1),
              "kinds": {k: dict(v) for k, v in by.items()}}
    return rep_abbr, result, samples, dict(examples)


def main():
    a = argparse.ArgumentParser()
    a.add_argument("store")
    a.add_argument("--per", type=int, default=10000, help="real citations per reporter (fakes: the same number)")
    a.add_argument("--seed", type=int, default=7)
    a.add_argument("--only", nargs="*")
    a.add_argument("--workers", type=int, default=2, help="reporters checked at once; each opens the store, 6 GB")
    a.add_argument("--out", type=Path, default=OUT, help="the sample is written only with the default")
    args = a.parse_args()
    registry = [r for r in json.loads((ROOT / "data" / "reporters_all.json").read_text())
                if r.get("proves") and (not args.only or r["slug"] in args.only)]
    results, samples, examples = {}, [], {}
    started = time.time()
    with concurrent.futures.ProcessPoolExecutor(args.workers, multiprocessing.get_context("spawn"), _open,
                                                (args.store,)) as workers:
        jobs = {r["slug"]: workers.submit(run_reporter, r["slug"], r["prefix"], r["eyecite"], args.per, args.seed)
                for r in registry}
        for slug, job in jobs.items():
            rep_abbr, result, sample, wrong = job.result()
            results[rep_abbr] = result
            samples += sample
            examples.update({f"{slug} {kind}": v for kind, v in wrong.items()})
            by, n = result["kinds"], sum(v["n"] for v in result["kinds"].values())
            fakes = sum(by[k]["n"] for k in FAKE_KINDS if k in by)
            caught = sum(by[k].get("FABRICATED", 0) for k in FAKE_KINDS if k in by)
            print(f"{rep_abbr:<12} real {by['real']['n']:>6}  false alarms {by['real'].get('FABRICATED', 0):>3}  "
                  f"fakes {fakes:>6} caught {caught:>6} ({caught / max(fakes, 1):.1%})  "
                  f"{1000 * result['check_seconds'] / max(n, 1):.2f} ms/cite", flush=True)
    checked = sum(v["n"] for r in results.values() for v in r["kinds"].values())
    check_seconds = sum(r["check_seconds"] for r in results.values())
    tot = collections.Counter()
    for v in results.values():
        for k, c in v["kinds"].items():
            for kk, n in c.items():
                tot[f"{k}:{kk}"] += n
    fakes_n = sum(tot[f"{k}:n"] for k in FAKE_KINDS)
    fakes_caught = sum(tot[f"{k}:FABRICATED"] for k in FAKE_KINDS)
    summary = {
        "real": tot["real:n"], "real_false_alarms": tot["real:FABRICATED"],
        "real_verified": tot["real:VERIFIED"], "real_unverifiable": tot["real:UNVERIFIABLE"],
        "fakes": fakes_n, "fakes_caught": fakes_caught,
        "fakes_caught_rate": round(fakes_caught / max(fakes_n, 1), 4),
        "by_kind": {k: {"n": tot[f"{k}:n"], "fabricated": tot[f"{k}:FABRICATED"],
                        "unverifiable": tot[f"{k}:UNVERIFIABLE"], "verified": tot[f"{k}:VERIFIED"]}
                    for k in REAL_KINDS[:1] + FAKE_KINDS + YEAR_KINDS},
        "wrong_year_warned": tot["wrong_year:warned"], "impossible_year_warned": tot["impossible_year:warned"],
        "unverifiable_why": {f"{k.split(':')[0]} {k.split(':')[2]}": n for k, n in sorted(tot.items()) if ":why:" in k},
        "citations_checked": checked, "check_seconds": round(check_seconds, 1),
        "ms_per_citation": round(1000 * check_seconds / max(checked, 1), 3),
        "wall_seconds": round(time.time() - started, 1),
    }
    out = {"benchmark": "Synthetic citations with known answers, from the raw CAP metadata (bench/synthetic.py)",
           "store": str(args.store), "seed": args.seed, "per_reporter": args.per, "summary": summary,
           "by_reporter": results,
           "wrong_examples": examples}
    args.out.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    if args.out == OUT:
        SAMPLE.write_text("\n".join(json.dumps(s, ensure_ascii=False) for s in samples) + "\n")
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
