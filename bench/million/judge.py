"""Judge every accusation Track 1 produced: is the text really wrong, or is Redline? (docs/BENCHMARK_PROTOCOL.md)

This reads the raw court records, not Redline's store, and shares no name-matching code with Redline.

    python bench/million/judge.py [--name first-run]    # -> data/scratch/million/<name>-judged.jsonl, and what is left to read
"""
import argparse
import collections
import difflib
import gzip
import json
import pickle
import re
import sys
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parents[1])]
import pool  # noqa: E402
import synthetic as syn  # noqa: E402

SERIES = {"us": "U.S.", "f2d": "F.2d", "f3d": "F.3d", "f-supp": "F. Supp.", "f-supp-2d": "F. Supp. 2d", "f-supp-3d": "F. Supp. 3d",
          "ad": "A.D.", "ad2d": "A.D.2d", "ad3d": "A.D.3d", "ga-app": "Ga. App.", "so": "So.", "so2d": "So. 2d", "so3d": "So. 3d",
          "sw2d": "S.W.2d", "sw3d": "S.W.3d"}
FAMILY = [["F.2d", "F.3d"], ["F. Supp.", "F. Supp. 2d", "F. Supp. 3d"], ["A.D.", "A.D.2d", "A.D.3d"], ["So.", "So. 2d", "So. 3d"],
          ["S.W.2d", "S.W.3d"]]
COMMON = {"united", "states", "people", "state", "matter", "city", "county", "york", "texas", "georgia", "florida", "commonwealth"}
HAND = Path(__file__).parent / "read_by_hand.json"


def sides(name):
    """The distinctive words of each party."""
    name = re.sub(r"[’']", "", (name or "").lower())
    out = [{w for w in re.findall(r"[a-z]{3,}", side) if w not in syn.GENERIC and w not in COMMON} for side in re.split(r"\bvs?\b\.?", name)[:2]]
    return [s for s in out if s]


def same_word(a, b):
    return a == b or (min(len(a), len(b)) >= 4 and (a.startswith(b) or b.startswith(a)))


def same_case(cited, record):
    """Every party of the cited name that has a distinctive word shares one with the record."""
    ours, theirs = sides(cited), sides(record)
    everything = set().union(*theirs) if theirs else set()
    return bool(ours) and all(any(same_word(a, b) for a in side for b in everything) for side in ours)


def surely_same(cited, record):
    """The same, for evidence in Redline's favour: a word counts as another's beginning only where the text cuts it short
    with a full stop or a hyphen ("Colum." for Columbia, not "Wood" for Woodall)."""
    theirs = set().union(*sides(record)) if sides(record) else set()
    cut = {w.lower() for w in re.findall(r"([A-Za-z]{3,})[.-]", cited + ("." if len(cited) else ""))}
    return same_case(cited, record) and all(any(a == b or (a in cut and len(a) >= 4 and b.startswith(a)) for a in side for b in theirs) for side in sides(cited))


def digit_slip(a, b):
    """One digit changed, added or dropped, or two neighbours swapped."""
    a, b = str(a), str(b)
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        return len(diff) == 1 or (len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]])
    s, l = sorted((a, b), key=len)
    return len(l) == len(s) + 1 and any(l[:i] + l[i + 1:] == s for i in range(len(l)))


class Records:
    """The raw court records, by volume and by first page."""

    def __init__(self):
        self.vol, self.page = {}, collections.defaultdict(list)
        for slug, rep in SERIES.items():
            for v, cases in syn.load(slug).items():
                self.vol[rep, v] = cases
                for c in cases:
                    self.page[rep, c[0]].append((v, c))

    def one_slip(self, f):
        """The named case, at a citation that differs from the flagged one in one thing only."""
        name, rep, vol, page, year = f["name"] or f["short_name"], f["reporter"], f["volume"], f["page"], f["year"]
        found = []
        near = lambda c: not year or not c[3] or abs(c[3] - year) <= 1
        for c in self.vol.get((rep, vol), ()):
            ok = c[0] <= (f["page"] or 0) <= c[1]
            if not ok and near(c) and surely_same(name, c[2]):
                found.append((digit_slip(page, c[0]), "page", f"{c[2]}, {vol} {rep} {c[0]} ({c[3]})", f"{vol} {rep} {c[0]}"))
        for v, c in self.page.get((rep, page), ()):
            if v != vol and near(c) and surely_same(name, c[2]):
                found.append((digit_slip(vol, v), "volume", f"{c[2]}, {v} {rep} {page} ({c[3]})", f"{v} {rep} {page}"))
        for fam in FAMILY:
            for r in fam if rep in fam else ():
                for c in self.vol.get((r, vol), ()) if r != rep else ():
                    if c[0] == page and near(c) and surely_same(name, c[2]):
                        found.append((True, "series", f"{c[2]}, {vol} {r} {page} ({c[3]})", f"{vol} {r} {page}"))
        return sorted(found, reverse=True)


squash = lambda s: re.sub(r"[\s.]", "", s).lower()
letters = lambda s: re.sub(r"[^a-z]", "", s.lower())


SHORT = [(r"\bCom(?:m(?:w|onw)?)?\.", "Commonwealth"), (r"\bN\. ?Y\.", "New York"), (r"\b(?:State|People|Commonwealth) of (?!the State)(?=[A-Z])", ""), (r"\bUnited States of America\b", "United States"),
         (r",\s*(?:Ky|Mo|Tenn|Tex|Ark|Ga|Fla)\.?(?:\s*App\.?)?$", ""), (r"\bU\. ?S\.(?: A\.)?(?= v|$)", "United States"), (r"\bN\. ?L\. ?R\. ?B\.", "National Labor Relations Board")]


def spelled_out(name):
    for short, full in SHORT:
        name = re.sub(short, full, name)
    return name


def last_name(name):
    """The case name nearest the citation, without a docket number, earlier history or a word that ran into it."""
    name = re.split(r",\s*(?:Nos?\.|\d+(?:st|nd|rd|d|th)? Cir)", name)[0]
    m = re.search(r"^(.*)\bv(?:s?\.|\s)", name)
    if m and "," in m[1]:
        head = m[1].rsplit(",", 1)[1].strip()
        if head[:1].isupper() and len(head) > 3 and not re.match(r"(Inc|LLC|Ltd|Co|Corp|L\.|N\.|P\.|Jr|Sr)\b", head):
            name = head + " " + name[len(m[1]):]
    return name.strip(" ,")


def at_the_page(f, records):
    """What the raw records print at the flagged citation itself, compared with the name in the text."""
    given = f["name"] or f["short_name"]
    for name in dict.fromkeys((given, last_name(given), spelled_out(given), spelled_out(last_name(given)))):
        for c in records.vol.get((f["reporter"], f["volume"]), ()):
            if c[0] != f["page"]:
                continue
            where = f"{c[2]}, {f['volume']} {f['reporter']} {c[0]} ({c[3]})"
            a, b = letters(name), letters(c[2])
            if a and b and (a == b or (min(len(a), len(b)) > 5 and (a.startswith(b) or b.startswith(a) or a.endswith(b)))):
                return "redline", "the records have this case at this page", where
            if len(sides(name)) and same_case(name, c[2]) and len(sides(c[2])) == len(sides(name)):
                return "redline", "the records have this case at this page", where
            near = [difflib.SequenceMatcher(None, letters(x), letters(y)).ratio()
                    for x, y in zip(re.split(r"\bvs?\b\.?", name, maxsplit=1), re.split(r"\bv\b\.?", c[2], maxsplit=1))]
            if len(near) == 2 and min(near) >= 0.5 and max(near) >= 0.75:
                return "name", "right page, name misspelled in the text", where
    return None


def judge(f, records):
    """(verdict, rule, evidence). Verdict: "text" (the citation is wrong as written), "name" (the right page, with the name
    misspelled by the court or the scanner), "redline" (Redline is wrong), or "read" (it has to be read)."""
    if f["problem"] == "no_such_series":
        return "text", "series never printed", f["reason"][:160]
    if f["problem"] == "series_not_in_print":
        return "text", "series did not exist in the year cited", f["reason"][:160]
    if here := at_the_page(f, records):
        return here
    name = f["name"] or f["short_name"]
    if re.search(r"\d+ [A-Z][\w. ]{0,14} \d+", name):
        return "redline", "an earlier citation of the case was read as part of its name", f["reason"][:160]
    if re.search(re.escape(f["citation"]) + r"\. ?c\.", f["context"]):
        return "redline", "\"l. c.\" (loc. cit.) was read as page 1", f["reason"][:160]
    if re.search(re.escape(f["citation"]) + r" (?:How|Wall|Pet|Cranch|Wheat|Dall|Black)\. \d", f["context"]):
        return "redline", "an old reporter's volume (\"60 U.S. 19 How. 393\") was read as the page", f["reason"][:160]
    if not f["year"] and (y := re.search(re.escape(f["citation"]) + r"[^()\[\];]{0,40}[(\[][^()\[\]]{0,30}?\b(1[789]\d\d|20\d\d)[)\]]", f["context"])):
        f = {**f, "year": int(y[1])}  # New York writes the year in brackets
    for slip, what, evidence, where in records.one_slip(f):
        if squash(where) in squash(f["context"]):
            return "read", "the right citation is beside it", evidence  # Redline may have given it the wrong name
        if slip or (f["year"] and len(sides(name)) == 2) or (f["year"] and what != "page"):
            return "text", f"one slip: {what}", evidence
    for text, other, year in f["others"]:
        m = re.match(r"(\d+)\s+(.+?)\s+(\d+)$", text)
        if m and squash(text) not in squash(f["context"]) and surely_same(name, other):
            v, r, p = int(m[1]), squash(m[2]), int(m[3])
            if (v == f["volume"]) + (p == f["page"]) + (r == squash(f["reporter"])) == 2 and (digit_slip(v, f["volume"]) or digit_slip(p, f["page"]) or r != squash(f["reporter"])):
                return "text", "one slip: cited right elsewhere in the opinion", f"{other}, {text}"
    if f["pin"] and len(str(f["pin"])) == len(str(f["page"])) and f["pin"] < f["page"] and not f["short"]:
        return "text", "its own pin cite is before its first page", f"{f['citation']}, {f['pin']}"
    return "read", "", ""


def other_courts(path, flags):
    """What other opinions since 2020 print, for accusations in volumes the raw records do not reach. The file has one
    citation a line: reporter, volume, page, name, court, year, pins, opinion. {index of the flag: [(difference, evidence)]}"""
    where = collections.defaultdict(set)
    for i, f in enumerate(flags):
        r, v, p = squash(f["reporter"]), str(f["volume"]), str(f["page"])
        for k in ((r, v, ""), (r, "", p), ("", v, p)):
            where[k].add(i)
    seen = collections.defaultdict(set)
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            c = line.rstrip("\n").split("\t")
            r, v, p = squash(c[0]), c[1], c[2]
            for i in where.get((r, v, ""), set()) | where.get((r, "", p), set()) | where.get(("", v, p), set()):
                f = flags[i]
                name = f["name"] or f["short_name"]
                if len(sides(name)) and surely_same(name, c[3]) and not (f["year"] and c[5].isdigit() and abs(int(c[5]) - f["year"]) > 1):
                    seen[i, c[0], v, p].add((c[7], c[3]))
    out = collections.defaultdict(list)
    for (i, rep, v, p), who in seen.items():
        f = flags[i]
        diff = [what for what, a, b in (("series", squash(rep), squash(f["reporter"])), ("volume", v, str(f["volume"])), ("page", p, str(f["page"]))) if a != b]
        n = len({w for w, _ in who})
        out[i].append((n, diff, f"{min(x for _, x in who)}, {v} {rep} {p}: cited there by {n} other opinion{'s' * (n > 1)}"))
    return {i: sorted(v, key=lambda x: -x[0]) for i, v in out.items()}


def judge_slip(f, records):
    """Is a "typing slip, it is really at X" right? (verdict, evidence): "right", "wrong" (the citation was right as printed), or "read"."""
    here = at_the_page(f, records)
    if here and here[0] == "redline":
        return "wrong", here[2]
    name, m = f["name"] or f["short_name"], re.match(r"(\d+)\s+(.+?)\s+(\d+)$", f["correction"])
    rep = next((r for r in SERIES.values() if m and squash(r) == squash(m[2])), None)
    for c in records.vol.get((rep, int(m[1])), ()) if rep else ():
        if c[0] == int(m[3]) and (same_case(name, c[2]) or letters(name) == letters(c[2])) and not (f["year"] and c[3] and abs(c[3] - f["year"]) > 1):
            return "right", f"{c[2]}, {f['correction']} ({c[3]})"
    return "read", ""


def slips(name, records, hand):
    """Every correction of a real citation -> <name>-slips.jsonl"""
    counts = collections.Counter()
    with open(pool.SCRATCH / f"{name}-slips.jsonl", "w") as w:
        for job, res in pool.results(name):
            for o in res.get("opinions") or []:
                for f in o.get("slips") or []:
                    key = f"{job}~{o['id']}~{f['citation']}~slip"
                    verdict, evidence = judge_slip(f, records)
                    if verdict == "read" and key in hand:
                        verdict, evidence = hand[key]["verdict"], hand[key]["evidence"]
                    counts[verdict] += 1
                    w.write(json.dumps({"key": key, "opinion": o["name"], "date": o["date"], "verdict": verdict, "evidence": evidence,
                                        **{k: v for k, v in f.items() if k != "others"}}, ensure_ascii=False) + "\n")
    if counts:
        print("corrections of real citations:", dict(counts))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--name", default="first-run")
    ap.add_argument("--attested", type=Path, help="citations read in other opinions since 2020 (Track 1b)")
    a = ap.parse_args()
    saved = pool.SCRATCH / "records.pickle"
    if saved.exists():
        records = pickle.loads(saved.read_bytes())
    else:
        records = Records()
        saved.write_bytes(pickle.dumps(records))
    hand = json.loads(HAND.read_text()) if HAND.exists() else {}
    left, courts = [], {}
    if a.attested:
        for job, res in pool.results(a.name):
            for o in res.get("opinions") or []:
                left += [{**f, "at": (job, o["id"], i)} for i, f in enumerate(o["flags"]) if judge(f, records)[0] == "read"]
        courts = {left[i]["at"]: v for i, v in other_courts(a.attested, left).items()}
    out, counts = pool.SCRATCH / f"{a.name}-judged.jsonl", collections.Counter()
    with open(out, "w") as w:
        for job, res in pool.results(a.name):
            for o in res.get("opinions") or []:
                for i, f in enumerate(o["flags"]):
                    key = f"{job}~{o['id']}~{f['citation']}"
                    verdict, rule, evidence = judge(f, records)
                    said = courts.get((job, o["id"], i), [])
                    if verdict == "read" and (here := [x for x in said if not x[1]]) and here[0][0] >= max([x[0] for x in said if x[1]], default=0):
                        verdict, rule, evidence = "redline", "other courts cite this case at this page", here[0][2]
                    elif verdict == "read" and said and said[0][0] >= 2 and said[0][1]:
                        verdict, rule, evidence = "text", f"other courts cite it with another {said[0][1][0]}", said[0][2]
                    if re.search(r"\s{2,}\d+$", f["citation"]) and rule != "one slip: volume":
                        verdict, rule, evidence = "redline", "the opinion's own page number was read as the cited page", f["reason"][:160]
                    if verdict == "read" and key in hand:
                        verdict, rule, evidence = hand[key]["verdict"], "read by hand", hand[key]["evidence"]
                    counts[verdict, rule] += 1
                    f = {k: v for k, v in f.items() if k != "others"}
                    w.write(json.dumps({"key": key, "opinion": o["name"], "date": o["date"], "verdict": verdict, "rule": rule,
                                        "evidence": evidence, **f}, ensure_ascii=False) + "\n")
    for k, n in counts.most_common():
        print(f"{n:6} {k[0]:8} {k[1]}")
    slips(a.name, records, hand)


if __name__ == "__main__":
    main()
