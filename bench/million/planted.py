"""Track 2: does Redline let planted fakes through? (docs/BENCHMARK_PROTOCOL.md)

    python bench/million/planted.py         # run, about 9 minutes at a time; run again to go on
"""
import random
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
import synthetic as syn  # noqa: E402
from real import registry, why  # noqa: E402

SEED, PER_KIND, CONTROLS, PARTS = 20261229, 15000, 5000, 12
FAKES = ("wrong_page", "wrong_volume", "digit_typo", "swapped_name", "invented_name", "invented_case", "phantom_series")
CONTROL = ("real", "wrong_year")
_cache, _seed = {}, SEED
squash = lambda s: re.sub(r"[\s.]", "", s).lower()


def made_up(rng):
    return f"{rng.choice(syn.SURNAMES)} v. {rng.choice(syn.SURNAMES)} {rng.choice(syn.ENTITIES)}"


def one(kind, slug, rep, vols, allc, rng):
    """One citation of this kind and the place of the real case it was made from, or None when the draw did not give a usable one."""
    v, c = rng.choice(allc)
    first, _, name, year, court = c
    vol, page = v, first
    if kind == "wrong_page":
        o = rng.choice(vols[v])
        page = rng.randint(o[0], o[1])
    elif kind == "wrong_volume":
        vol = v + rng.choice((-1, 1)) * rng.randint(1, 15)
    elif kind == "digit_typo":
        digits = list(str(first))
        i = rng.randrange(len(digits))
        digits[i] = rng.choice([d for d in "0123456789" if d != digits[i]])
        page = int("".join(digits))
    elif kind == "swapped_name":
        name = rng.choice(allc)[1][2]
    elif kind == "invented_name":
        name = made_up(rng)
    elif kind == "invented_case":
        name = made_up(rng)
        page = rng.randint(1, max(x[1] for x in vols[v]))
    elif kind == "phantom_series":
        return syn.cite(name, vol, syn.NEVER_PRINTED[slug], page, court, year), f"{v} {rep} {first}"
    elif kind == "wrong_year":
        year += rng.choice((-1, 1)) * rng.randint(3, 8)
    if kind in FAKES and (vol not in vols or page < 1 or not syn.is_fake(vols, vol, page, name)):
        return None
    return syn.cite(name, vol, rep, page, court, year), f"{v} {rep} {first}" if kind not in ("swapped_name", "invented_name", "invented_case") else ""


def job(store, name):
    from redline.verify import check
    slug, kind, part = name.split("~")
    if slug not in _cache:
        _cache.clear()  # one reporter at a time in memory
        vols = syn.load(slug)
        _cache[slug] = vols, [(v, c) for v, cs in sorted(vols.items()) for c in cs if c[3] and syn.words(c[2])]
    vols, allc = _cache[slug]
    rep = {r["slug"]: r["eyecite"] for r in registry()}[slug]
    rng, want = random.Random(f"{_seed} {name}"), (PER_KIND if kind in FAKES else CONTROLS) // PARTS
    texts, tries = [], 0
    while len(texts) < want and tries < want * 40:
        tries += 1
        if t := one(kind, slug, rep, vols, allc, rng):
            texts.append(t)
    rows = []
    for t, true in sorted(texts, key=lambda x: x[0].split(", ")[-1]):  # by volume, so its page map is asked for once
        cites = check(store, t)["citations"]
        r = cites[0] if cites else {"verdict": "NOT_FOUND", "reason": "", "warnings": []}
        rows.append([t, r["verdict"][0], why(r), r["reason"][:240] if r["verdict"] != "FABRICATED" else "",
                     int(any("Cited as" in w for w in r.get("warnings") or [])),
                     # 1: Redline says it is a slip and names the case it was made from; -1: it names another case; 0: it names none
                     0 if not r.get("correction") else 1 if true and squash(r["correction"]["cite"]) == squash(true) else -1])
    return {"n": len(rows), "job": name, "tries": tries, "rows": rows}


def jobs():
    """Reporter by reporter, so each worker reads a reporter's records once."""
    slugs = sorted(r["slug"] for r in registry() if r.get("proves"))
    return [f"{s}~{k}~{p}" for s in slugs for k in FAKES + CONTROL for p in range(PARTS)]


if __name__ == "__main__":
    pool.run("planted", jobs(), job, workers=4)
