"""Every published number of the million-citation benchmark, computed from the finished parts.

    python bench/million/report.py [--name first-run]    # -> bench/results/million-<name>.json and the lists behind it
"""
import argparse
import collections
import gzip
import json
import math
import random
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import planted  # noqa: E402
import pool  # noqa: E402
import real  # noqa: E402

RESULTS = pool.ROOT / "bench" / "results"
NEW = ("F.4th", "Cal. 5th", "Cal. App. 5th")  # prove fakes too, in volumes newer than the Caselaw Access Project


def beta_quantile(p, a, b):
    lo, hi = 0.0, 1.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if betainc(a, b, mid) < p else (lo, mid)
    return (lo + hi) / 2


def betainc(a, b, x):
    """The regularised incomplete beta function (continued fraction)."""
    if x <= 0 or x >= 1:
        return float(x >= 1)
    if x > (a + 1) / (a + b + 2):
        return 1 - betainc(b, a, 1 - x)
    front = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log1p(-x)) / a
    f, c, d = 1.0, 1.0, 0.0
    for i in range(1000):
        m = i // 2
        num = 1.0 if i == 0 else (m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m)) if i % 2 == 0
                                  else -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1)))
        d = 1 / max(1 + num * d, 1e-300) if 1 + num * d > 0 else 1 / (1 + num * d)
        c = 1 + num / c
        f *= c * d
        if abs(c * d - 1) < 1e-13:
            break
    return front * (f - 1)


def exact(k, n):
    """Clopper-Pearson, 95%."""
    if not n:
        return [None, None]
    return [0.0 if k == 0 else beta_quantile(0.025, k, n - k + 1), 1.0 if k == n else beta_quantile(0.975, k + 1, n - k)]


def rate(k, n):
    return {"k": k, "n": n, "rate": k / n if n else None, "ci95": exact(k, n)}


def by_opinion(pairs, rounds=2000):
    """95% interval of sum(k)/sum(n) when the opinion, not the citation, is drawn. pairs: [(k, n)]."""
    k, n = sum(p[0] for p in pairs), sum(p[1] for p in pairs)
    hits = [p for p in pairs if p[0]]
    if not hits:
        return [0.0, 3 / len(pairs)]
    rng, out, total = random.Random(1), [], len(pairs)
    for _ in range(rounds):  # opinions with an error are drawn a Poisson number of times; the denominator hardly moves
        s = 0
        for a, _b in hits:
            u, p, c = rng.random(), math.exp(-1), 0
            while u > p:
                u *= rng.random()
                c += 1
            s += a * c
        out.append(s / n)
    out.sort()
    return [out[int(rounds * 0.025)], out[int(rounds * 0.975)]]


def track1(name):
    proving = set(real.proving().values()) | set(NEW)
    judged = {}
    path = pool.SCRATCH / f"{name}-judged.jsonl"
    rows = [json.loads(line) for line in open(path)]
    per = collections.defaultdict(collections.Counter)
    for r in rows:
        job, op, _ = r["key"].split("~", 2) if r["key"].count("~") == 2 else (r["key"].rsplit("~", 2)[0], r["key"].rsplit("~", 2)[1], "")
        per[job, op][r["verdict"]] += 1
    tot, by_rep, whys, status, pairs, pairs_all, distinct = (collections.Counter(), collections.defaultdict(collections.Counter), collections.Counter(),
                                                             collections.Counter(), [], [], set())
    vols, audited = 0, 0
    for job, res in pool.results(name):
        if "opinions" not in res:
            continue
        vols += 1
        audited += res.get("audited", 0)
        for o in res["opinions"]:
            n_prove = 0
            for rep, vol, page, v, why, short, st in o["rows"]:
                tot["n"] += 1
                tot[v] += 1
                by_rep[rep]["n"] += 1
                by_rep[rep][v] += 1
                if rep in proving:
                    n_prove += 1
                    tot["prove:n"] += 1
                    tot["prove:" + v] += 1
                if v == "U":
                    whys[why] += 1
                if st:
                    status[st] += 1
                distinct.add((rep, vol, page))
            j = per.get((job, o["id"]), {})
            wrong = j.get("redline", 0) + j.get("read", 0)
            pairs.append((wrong, n_prove))
            pairs_all.append((wrong + j.get("name", 0), n_prove))
            tot["opinions"] += 1
    v = collections.Counter(r["verdict"] for r in rows)
    slips = pool.SCRATCH / f"{name}-slips.jsonl"
    slips = collections.Counter(json.loads(line)["verdict"] for line in open(slips)) if slips.exists() else {}
    wrong, harsh, n = v["redline"] + v["read"], v["redline"] + v["read"] + v["name"], tot["prove:n"]
    for r in rows:
        by_rep[r["reporter"]]["judged:" + r["verdict"]] += 1
    return {"volumes": vols, "opinions": tot["opinions"], "citations": tot["n"], "different_citations": len(distinct), "shortcut_answers_checked": audited,
            "verified": rate(tot["V"], tot["n"]), "sent_for_checking": rate(tot["U"], tot["n"]), "called_fabricated": rate(tot["F"], tot["n"]),
            "to_proving_reporters": {"n": n, "verified": tot["prove:V"], "sent_for_checking": tot["prove:U"], "called_fabricated": tot["prove:F"]},
            **({"corrections_of_real_citations": dict(slips)} if slips else {}),  # "a typing slip; the case is at ...": right, wrong, or not settled (read)
            "accusations": dict(v), "accusation_rules": dict(collections.Counter(f"{r['verdict']}: {r['rule']}" for r in rows).most_common()),
            "redline_errors": {**rate(wrong, n), "ci95_by_opinion": by_opinion(pairs)},
            "redline_errors_with_misspelled_names": {**rate(harsh, n), "ci95_by_opinion": by_opinion(pairs_all)},
            "why_sent_for_checking": dict(whys.most_common()), "status": dict(status),
            "by_reporter": {k: dict(c) for k, c in sorted(by_rep.items(), key=lambda kv: -kv[1]["n"])[:60]}}


def track2(name):
    kinds, reps, cells, whys, audited = (collections.defaultdict(collections.Counter), collections.defaultdict(collections.Counter),
                                         collections.defaultdict(collections.Counter), collections.Counter(), 0)
    for job, res in pool.results(name):
        if job.count("~") != 2:
            continue
        slug, kind, _ = job.split("~")
        audited += res.get("audited", 0)
        for _t, v, why, _r, warned, *slip in res["rows"]:
            if slip and slip[0]:  # since the fifth run: "a real case, mistyped", with the right citation (1) or a wrong one (-1)
                v, why = ("C" if slip[0] == 1 else "W"), "mistyped"
            for c in (kinds[kind], cells[f"{slug} {kind}"]) + ((reps[slug],) if kind in planted.FAKES else ()):
                c[v] += 1
                c["n"] += 1
            kinds[kind]["warned"] += warned
            if v == "U" and kind in planted.FAKES:
                whys[why] += 1

    def row(c):
        return {"n": c["n"], "proved": rate(c["F"], c["n"]), "sent_for_checking": rate(c["U"], c["n"]), "passed_as_real": rate(c["V"] + c["N"], c["n"]),
                **({"corrected": rate(c["C"], c["n"]), "wrongly_corrected": rate(c["W"], c["n"])} if c["C"] + c["W"] else {})}
    fakes = [kinds[k] for k in planted.FAKES if kinds[k]["n"]]
    total = sum(fakes, collections.Counter())
    cell = [cells[k] for k in cells if k.split()[1] in planted.FAKES]
    mean = lambda f: sum(f(c) / c["n"] for c in cell) / max(1, len(cell))
    return {"all": row(total), "plain_average_over_cells": {"proved": mean(lambda c: c["F"]), "sent_for_checking": mean(lambda c: c["U"]),
                                                          "passed_as_real": mean(lambda c: c["V"] + c["N"])},
            "by_kind": {k: row(kinds[k]) for k in planted.FAKES if kinds[k]["n"]}, "by_reporter": {k: row(c) for k, c in reps.items()},
            "by_reporter_and_kind": {k: [c["n"], c["F"], c["U"], c["V"] + c["N"]] for k, c in cells.items()},
            "controls": {k: {**row(kinds[k]), "year_warnings": kinds[k]["warned"]} for k in planted.CONTROL if kinds[k]["n"]},
            "why_sent_for_checking": dict(whys.most_common()), "shortcut_answers_checked": audited}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="first-run")
    ap.add_argument("--engine", default="b4e5412")
    ap.add_argument("--seed", type=int, default=real.SEED)
    a = ap.parse_args()
    out = {"benchmark": "docs/BENCHMARK_PROTOCOL.md", "run": a.name, "engine": a.engine, "seed": a.seed, "track1": track1(a.name), "track2": track2(a.name)}
    (RESULTS / f"million-{a.name}.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    # every accusation, with its judgement and the words around it
    with gzip.open(RESULTS / f"million-{a.name}-accusations.jsonl.gz", "wt", encoding="utf-8") as w, open(pool.SCRATCH / f"{a.name}-judged.jsonl") as r:
        w.write(r.read())
    t1, t2 = out["track1"], out["track2"]
    print(json.dumps({k: v for k, v in t1.items() if k not in ("by_reporter", "why_sent_for_checking")}, indent=1))
    print(json.dumps({"all": t2["all"], "avg": t2["plain_average_over_cells"], "controls": t2["controls"], "why": t2["why_sent_for_checking"]}, indent=1))


if __name__ == "__main__":
    main()
