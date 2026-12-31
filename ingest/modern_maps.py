"""Build page maps for the volumes the Caselaw Access Project does not reach, from CourtListener.

    python -m ingest.modern_maps     # -> data/modern/<prefix>.json.gz, applied to a store by ingest/extend_store.py

For each volume Redline needs to know which case starts on which page, and how far each case certainly runs.

Starts come from two places:
* CourtListener's citation table, which names the case printed at a page;
* the courts themselves (ingest/attest.py): when at least 3 opinions from at least 2 courts cite the same name at
  a page CourtListener does not have, that case is added and marked `attested` with the number of opinions.

Pages a case certainly covers (`sure`) are a lower bound, never a guess at the last page. A page is inside a case
only if it lies before the next page where any case is known or cited to start, and
* the reporter's own page numbers, where CourtListener has them in the text, go that far, or
* the opinion is long enough to reach it, at the densest printing measured for that reporter, or
* two opinions cite that page, or a later one, inside that case.

Anything courts cite as a start that does not become a case is kept in `cited_starts`: Redline never calls a
citation to it fabricated.
"""
import argparse
import gzip
import json
import re
import statistics
import time
from bisect import bisect_right
from collections import Counter, defaultdict
from pathlib import Path

from ingest.attest import LONGEST
from ingest.courtlistener import RAW, RELEASE, REPORTERS, table
from redline.citations import name_tokens, names_agree

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "modern"
OVERRULINGS = ROOT / "data" / "overrulings.json"

# First volume taken from CourtListener. The Caselaw Access Project holds the earlier ones (F. Supp. 3d is
# rebuilt whole, so that the store committed to git covers the series). A volume a store already has is kept.
FROM = {"F4th": 1, "FSupp3d": 1, "US": 573, "SCt": 134, "F3d": 936, "FAppx": 739, "BR": 590, "FedCl": 135,
        "A3d": 200, "NE3d": 115, "NW2d": 920, "NW3d": 1, "P3d": 430, "SE2d": 820, "So3d": 260, "SW3d": 565,
        "NYS3d": 91, "CalRptr3d": 240, "AD3d": 157, "NY3d": 30, "CalApp5th": 1, "Cal5th": 1}
NAMES = {"F4th": "Federal Reporter, Fourth Series", "F3d": "Federal Reporter, Third Series",
         "FSupp3d": "Federal Supplement, Third Series", "FAppx": "Federal Appendix", "BR": "Bankruptcy Reporter",
         "FedCl": "Federal Claims Reporter", "US": "United States Reports", "SCt": "Supreme Court Reporter",
         "A3d": "Atlantic Reporter, Third Series", "NE3d": "North Eastern Reporter, Third Series",
         "NW2d": "North Western Reporter, Second Series", "NW3d": "North Western Reporter, Third Series",
         "P3d": "Pacific Reporter, Third Series", "SE2d": "South Eastern Reporter, Second Series",
         "So3d": "Southern Reporter, Third Series", "SW3d": "South Western Reporter, Third Series",
         "NYS3d": "New York Supplement, Third Series", "CalRptr3d": "California Reporter, Third Series",
         "AD3d": "Appellate Division Reports, Third Series", "NY3d": "New York Reports, Third Series",
         "CalApp5th": "California Appellate Reports, Fifth Series", "Cal5th": "California Reports, Fifth Series"}

# What it takes for citations alone to establish a case. The opinions must come from separate lawsuits: one invented
# citation, copied through the orders of a single case, is one witness.
ATTEST_OPINIONS, ATTEST_COURTS, ATTEST_SHARE = 3, 2, 0.8
PROTECT_AT = 2          # opinions citing a page as a start before it is protected from "fabricated"
MISPLACED = 5           # the same case is cited this many times more often at another page: a repeated typo
DENSITY_QUANTILE = 0.9  # words a page can hold: measured per reporter, from the densest tenth
MAX_PAGE = 3000
VOLUME_GAP = 12         # a volume this far past the one before it is not in print: "2020 U.S. Dist. LEXIS", "991 A.3d" for A.2d
YEARS_APART = 3         # a case this far from its volume's year is another series: "799 F. App'x 413 (2015)" for 799 F.3d
FLOOD = 0.3             # more of a volume than this from other years: another series was entered under its number
FEDERAL = {"US", "SCt", "F3d", "F4th", "FSupp3d", "FAppx", "BR", "FedCl"}
ORDER_WORDS = 300       # Supreme Court entries shorter than this are orders ("certiorari denied"), as in build_store.py
# Court abbreviations written as the Caselaw Access Project writes them, so one court has one name in a store.
COURTS = {"SCOTUS": "U.S.", "3rd Cir.": "3d Cir.", "NY": "N.Y.", "2nd Cir.": "2d Cir."}
# Reporters that print one court's decisions: what else an opinion writes there is a district or a date.
ONE_COURT = {"US": "U.S.", "SCt": "U.S.", "AD3d": "N.Y. App. Div.", "NY3d": "N.Y.", "Cal5th": "Cal.", "CalApp5th": "Cal. Ct. App.",
             "FedCl": "Fed. Cl."}
_MONTH = r"\s*\b(?:Jan|Feb|Mar|Apr|May|June?|July?|Aug|Sept?|Oct|Nov|Dec)[a-z]*\.?(?: \d{1,2},?)?$"
_DISTRICTS = [(r"^(?:Oh|Ohio)\.? (?:Ct\. )?App\..*", "Ohio Ct. App."), (r"^Tex\. App\..*", "Tex. App."), (r"^Mo\. App\..*|^Mo\. Ct\. (?:of )?App.*", "Mo. Ct. App."),
              (r"^Mo\. banc$|^Mo\. en banc$", "Mo."), (r"^Ky\. App\.$", "Ky. Ct. App."), (r"^Ill\. App\..*", "Ill. App. Ct."),
              (r"^Cal\. Ct\. App\..*", "Cal. Ct. App."), (r"^Fla\. (?:\d\w+ DCA|Dist\. Ct\. App\.).*", "Fla. Dist. Ct. App."),
              (r"^La\. App\..*|^La\. Ct\. App\..*", "La. Ct. App.")]


def _name(text):
    """CourtListener's caption, with the docket shorthand of a few courts written out ("Com. v. Reed, S.")."""
    text = re.sub(r"\s*\bRevisions?: .*$", "", text)  # "Murthy v. Missouri Revisions: 6/27/24"
    return re.sub(r"\bCom\.(?= v\. )|(?<= v\. )Com\.$", "Commonwealth", text)


_LINE = r"(?:^|(?<=\s))\d{1,2}\s+"  # pleading paper prints line numbers, and some land inside a name: "County of 4 Sacramento"


def spelling(names):
    """The commonest spelling of a case name, without a docket number or a pleading's line number."""
    names = Counter(re.sub(r"(?<=\w), No\. \S*\d.*$|,? supra$", "", n) for n in names)
    top = names.most_common(1)[0][0]
    clean = Counter({n: c for n, c in names.items() if not re.search(_LINE, n)})
    if re.search(_LINE, top) and clean:  # "Pier 1 Imports" keeps its number: every opinion writes it
        plain = _key(re.sub(_LINE, "", top))
        return next((n for n, _ in clean.most_common() if _key(n) == plain), top)
    return top


def last_volume(volumes):
    """The last volume in print: the end of the run, before any gap of more than VOLUME_GAP."""
    last = min(volumes)
    for v in sorted(volumes):
        if v - last > VOLUME_GAP:
            break
        last = v
    return last


def _num(s):
    return int(s) if s.isdigit() else None


def _court(text):
    text = COURTS.get(text, text)
    for pattern, court in _DISTRICTS:
        text = re.sub(pattern, court, text)
    return text


def court_of_case(prefix, decided, cited, known):
    """The court's abbreviation. `decided` is CourtListener's; `cited` is what opinions write, used when it names a court."""
    if prefix in ONE_COURT:
        return ONE_COURT[prefix]
    cited = _court(re.sub(_MONTH, "", cited or ""))
    for court in (decided, cited if cited in known else ""):
        # CourtListener files 1,300 decisions of the federal district court in Washington under the appeals court
        if court and court.endswith("Cir.") == (prefix in ("F3d", "F4th", "FAppx")) or court and prefix not in ("F3d", "F4th", "FAppx", "FSupp3d"):
            return court
    return "D.D.C." if prefix == "FSupp3d" and decided == "D.C. Cir." else ""


def court_names(held, agreed, clusters, courts):
    """{court id: abbreviation}, the way courts write it: CourtListener has "D. Maryland", every opinion "D. Md."."""
    written = defaultdict(Counter)
    for key, pages in held.items():
        if key[0] in ("F4th", "F3d", "FSupp3d"):
            for p, ids in pages.items():
                a = agreed.get(key, {}).get(p)
                if a and a["court"] and len(ids) == 1 and ids[0] in clusters:
                    written[clusters[ids[0]]["court"]][a["court"]] += 1
    out = {cid: _court(cite) for cid, (cite, _) in courts.items()}
    for cid, seen in written.items():
        top, n = seen.most_common(1)[0]
        if n >= 5 and n > 0.6 * sum(seen.values()):
            out[cid] = _court(top)
    return out


def read_citations(release):
    """{(prefix, vol): {page: [cluster]}} for the volumes in scope, and every citation of those clusters."""
    held, by_cluster = defaultdict(lambda: defaultdict(list)), defaultdict(set)
    parallels = defaultdict(set)
    for vol, rep, page, cluster in table("citations", ("volume", "reporter", "page", "cluster_id"), release):
        prefix, v, p = REPORTERS.get(rep), _num(vol), _num(page)
        if rep in ("S. Ct.", "L. Ed. 2d", "L. Ed."):
            parallels[cluster].add(f"{vol} {rep} {page}")
        if not prefix or v is None or not p or p > MAX_PAGE or v < FROM[prefix]:
            continue
        if cluster not in held[prefix, v][p]:
            held[prefix, v][p].append(cluster)
        by_cluster[cluster].add((prefix, v, p))
    return held, by_cluster, parallels


def read_clusters(wanted):
    """{cluster: {name, title, date, court}} for the wanted clusters."""
    out = {}
    with gzip.open(RAW / "clusters.tsv.gz", "rt") as f:
        for line in f:
            cid, filed, name, full, short, docket, court = line.rstrip("\n").split("\t")
            if cid in wanted:
                out[cid] = {"name": _name(name or full or short)[:160], "title": full, "date": filed, "court": court, "docket": docket}
    return out


def read_lengths(wanted):
    """{cluster: words}, {cluster: [(first, last) page numbers printed in the text]}. A cluster often holds one combined
    opinion and its parts again: count the text once."""
    combined, parts, printed = Counter(), Counter(), defaultdict(list)
    with gzip.open(RAW / "opinions.tsv.gz", "rt") as f:
        for line in f:
            row = line.rstrip("\n").split("\t")
            if len(row) > 4 and row[1] in wanted:
                if row[2].startswith("010"):
                    combined[row[1]] = max(combined[row[1]], int(row[4]))
                else:
                    parts[row[1]] += int(row[4])
                if len(row[5]) > 2:
                    printed[row[1]] += json.loads(row[5]).values()
    return {c: combined[c] or parts[c] for c in wanted if combined[c] or parts[c]}, printed


def printed_reach(page, spans):
    """The last page number printed inside an opinion that starts on `page`. An opinion can carry the numbers of
    several reporters: the right ones begin on the page after its first."""
    return max((last for first, last in spans if page < first <= page + 2 and last < page + LONGEST), default=page)


def read_attested():
    """{(prefix, vol): {page: [(name, court, year, pins, citing cluster)]}}"""
    out = defaultdict(lambda: defaultdict(list))
    with gzip.open(RAW / "attested.tsv.gz", "rt") as f:
        for line in f:
            rep, vol, page, name, court, year, pins, citing = line.rstrip("\n").split("\t")
            prefix, v, p = REPORTERS[rep], int(vol), int(page)
            if v >= FROM[prefix] and 0 < p <= MAX_PAGE:
                out[prefix, v][p].append((name, court, year, tuple(map(int, pins.split(","))) if pins else (), citing))
    return out


def _key(name):
    return " ".join(name_tokens(name))


def consensus(cites, court_of, docket_of):
    """The case most opinions name at a page: {name, court, year, opinions, courts, share, pins}, or None."""
    one_each = {}
    for c in cites:  # an opinion counts once
        one_each.setdefault(c[4], c)
    cites = [c for c in one_each.values() if _key(c[0])]
    if not cites:
        return None
    keys = Counter(_key(c[0]) for c in cites)
    top = keys.most_common(1)[0][0]
    name = Counter(c[0] for c in cites if _key(c[0]) == top).most_common(1)[0][0]
    same = {k: k == top or names_agree(k, name) and names_agree(name, k) for k in keys}
    agree = [c for c in cites if same[_key(c[0])]]
    year = Counter(c[2] for c in agree if c[2]).most_common(1)
    court = Counter(c[1] for c in agree if c[1] and not re.fullmatch(r"[\d ]*", c[1])).most_common(1)
    name = spelling([name] * len(agree) + [c[0] for c in agree])
    rivals = defaultdict(set)  # other names, by the lawsuits that use them
    for c in cites:
        if not same[_key(c[0])]:
            rivals[_key(c[0])].add(docket_of.get(c[4]) or c[4])
    return {"name": name, "rivals": max(map(len, rivals.values()), default=0), "year": int(year[0][0]) if year else 0, "court": court[0][0] if court else "",
            "opinions": len(agree), "courts": len({court_of.get(c[4]) or "?" for c in agree}),
            "lawsuits": len({docket_of.get(c[4]) or c[4] for c in agree}),
            "share": len(agree) / len(cites), "pins": [max(c[3]) for c in agree if c[3]],
            "names": [n for n, _ in Counter(c[0] for c in agree).most_common(3)]}


def typical_year(decided, cited):
    """The year most cases of a volume were decided: from CourtListener's dates, or the courts' where it has too few."""
    years = [int(y) for y in decided if y]
    years = years if len(years) >= 3 else years + [y for y in cited if y]
    return statistics.median(years) if years else None


def volume_years(held, agreed, clusters):
    """{(prefix, vol): year}: the middle of the years of the volumes around it. A volume's own cases are no guide: CourtListener lists 232
    cases of 978 F.2d (1992) under 978 F.3d (2020), more than belong there, and 602 F.3d (2010) under 602 F. Supp. 3d (2022)."""
    own, out = defaultdict(dict), {}
    for prefix, vol in set(held) | set(agreed):
        year = typical_year([clusters[c]["date"][:4] for ids in held.get((prefix, vol), {}).values() for c in ids if c in clusters],
                            [a["year"] for a in agreed.get((prefix, vol), {}).values() if a and a["opinions"] >= PROTECT_AT])
        if year:
            own[prefix][vol] = year
    for prefix, years in own.items():
        for vol in years:
            near = [years[v] for v in range(vol - 3, vol + 4) if v in years]
            if len(near) >= 3:
                out[prefix, vol] = statistics.median(near)
    return out


def density(held, words, barriers):
    """Words a printed page holds, by reporter, from the densest tenth of cases with a known next start."""
    seen = defaultdict(list)
    for (prefix, vol), pages in held.items():
        marks = barriers[prefix, vol]
        for page, clusters in pages.items():
            i = bisect_right(marks, page)
            if len(clusters) == 1 and i < len(marks) and clusters[0] in words and marks[i] - page >= 4:
                seen[prefix].append(words[clusters[0]] / (marks[i] - page))
    out = {}
    for prefix, xs in seen.items():
        if len(xs) >= 50:
            out[prefix] = statistics.quantiles(xs, n=100)[int(DENSITY_QUANTILE * 100) - 1]
    return out


def build(release=RELEASE):
    t0 = time.time()

    def say(text):
        print(f"  {text} ({time.time() - t0:.0f}s)", flush=True)
    held, cites_of, parallels = read_citations(release)
    attested = read_attested()
    citing = {c[4] for pages in attested.values() for cs in pages.values() for c in cs}
    say(f"{len(cites_of):,} clusters in {len(held):,} volumes; {len(citing):,} citing opinions")
    clusters = read_clusters(set(cites_of) | citing)
    courts = {cid: (cite, full) for cid, cite, full in table("courts", ("id", "citation_string", "full_name"), release)}
    court_id, docket_id = ({cid: c[k] for cid, c in clusters.items()} for k in ("court", "docket"))
    words, printed = read_lengths(set(cites_of))
    say(f"{len(clusters):,} clusters, {len(words):,} opinion lengths")

    agreed = {key: {p: consensus(cs, court_id, docket_id) for p, cs in pages.items()} for key, pages in attested.items()}
    court_name = court_names(held, agreed, clusters, courts)
    known = {c for c in court_name.values() if c}
    around = volume_years(held, agreed, clusters)
    dropped, copied = Counter(), defaultdict(set)
    for key, pages in held.items():
        odd = [(p, c) for p, ids in pages.items() for c in ids
               if c in clusters and key in around and abs(int(clusters[c]["date"][:4] or around[key]) - around[key]) > YEARS_APART]
        flood = len(odd) > FLOOD * sum(map(len, pages.values()))
        for p, c in odd:
            said = any(names_agree(x[0], f"{clusters[c]['name']} {clusters[c]['title']}") for x in attested.get(key, {}).get(p, ()))
            if said and not flood:
                continue  # printed late: United States v. Washington (1987) is at 18 F. Supp. 3d 1123
            pages[p].remove(c)  # a slip in CourtListener's citation: "881 S.E.2d 906" (2022) for 381 S.E.2d 906 (1989)
            cites_of[c].discard((*key, p))
            dropped[key] += 1
            if said or not flood:
                copied[key].add(p)  # an opinion makes the same slip, or it was printed late after all: never called fabricated
    say(f"{sum(dropped.values())} listings left out, whose year is not their volume's: " + ", ".join(f"{k[0]} {k[1]} ({n})" for k, n in sorted(dropped.items(), key=lambda x: -x[1])))
    elsewhere = defaultdict(list)  # (prefix, name key) -> places it is cited at, to recognise repeated typos
    for (prefix, vol), pages in agreed.items():
        for p, a in pages.items():
            if a:
                elsewhere[prefix, _key(a["name"])].append((a["opinions"], vol, p, a["year"]))
    for cluster, places in cites_of.items():
        if cluster in clusters:
            for prefix, vol, p in places:
                elsewhere[prefix, _key(clusters[cluster]["name"])].append((10 ** 6, vol, p, int(clusters[cluster]["date"][:4] or 0)))

    def misplaced(prefix, vol, p, a):
        """The same case, far better known at a page one slip away: "523 F. Supp. 3d 101" for 532."""
        for n, v2, p2, year in elsewhere[prefix, _key(a["name"])]:
            if (v2, p2) != (vol, p) and n >= MISPLACED * a["opinions"] and (v2 == vol or p2 == p) \
                    and (not a["year"] or not year or abs(year - a["year"]) <= 1):
                return True
        return False

    keys = sorted(set(held) | set(agreed))
    chosen, barriers = {}, {}
    stats = Counter()
    for key in keys:
        prefix, vol = key
        cases, protect, conflicts, orders = {}, set(copied[key]), 0, set()
        for p, ids in held.get(key, {}).items():
            named = [c for c in ids if c in clusters and clusters[c]["name"]]
            if prefix in ("US", "SCt"):
                opinions = [c for c in named if words.get(c, 0) >= ORDER_WORDS]
                if len(opinions) < len(named):
                    orders.add(p)
                named = opinions
            elif any(words.get(c, 0) < ORDER_WORDS for c in named):
                orders.add(p)  # state reporters print several orders to a page
            unique = []
            for c in named:  # the same case entered twice
                if not any(names_agree(clusters[c]["name"], clusters[u]["name"]) for u in unique):
                    unique.append(c)
            if unique:
                cases[p] = [{"cluster": c} for c in unique]
        typical = typical_year([clusters[c["cluster"]]["date"][:4] for cs in cases.values() for c in cs],
                               [a["year"] for a in agreed.get(key, {}).values() if a and a["opinions"] >= ATTEST_OPINIONS])
        for p, a in agreed.get(key, {}).items():
            if not a:
                continue
            if a["rivals"] >= PROTECT_AT:
                protect.add(p)  # appeals decided together: "Ozturk v. Hyde" and "Mahdawi v. Trump" share 155 F.4th 187
            here = cases.get(p, [])
            if here:
                match = [c for c in here if names_agree(a["name"], f"{clusters[c['cluster']]['name']} {clusters[c['cluster']]['title']}")]
                if match:
                    match[0]["attest"] = a
                elif a["opinions"] >= PROTECT_AT:
                    protect.add(p)  # courts name another case here
                    conflicts += a["lawsuits"] >= ATTEST_OPINIONS and a["courts"] >= ATTEST_COURTS
                continue
            if (a["lawsuits"] >= ATTEST_OPINIONS and a["courts"] >= ATTEST_COURTS and a["share"] >= ATTEST_SHARE
                    and " v. " in a["name"] + " v. " * a["name"].lower().startswith(("in re", "ex parte", "matter of", "in the matter"))
                    and (not a["year"] or not typical or abs(a["year"] - typical) <= YEARS_APART)
                    and not misplaced(prefix, vol, p, a)):
                cases[p] = [{"attest": a}]
                if prefix not in FEDERAL:
                    orders.add(p)  # it may be one of several orders: Redline has not seen its length
                stats["attested"] += 1
            elif a["opinions"] >= PROTECT_AT:
                protect.add(p)
        chosen[key] = (cases, protect, conflicts, orders)
        barriers[key] = sorted(set(cases) | protect | orders)
    for prefix in FROM:
        vols = [v for p, v in keys if p == prefix and chosen[p, v][0]]
        end = last_volume(vols) if vols else 0
        for key in [k for k in chosen if k[0] == prefix and k[1] > end]:
            chosen[key][0].clear()
    page_words = density(held, words, barriers)
    say("words a page holds: " + ", ".join(f"{k} {v:.0f}" for k, v in sorted(page_words.items())))

    volumes = defaultdict(list)
    for key in keys:
        prefix, vol = key
        cases, protect, conflicts, orders = chosen[key]
        if not cases:
            continue
        marks, starts = barriers[key], sorted(cases)
        v = {"vol": vol, "cited_starts": sorted(protect), "order_pages": sorted(orders), "conflicts": conflicts, "starts": [], "ends": [], "sure": [],
             "names": [], "titles": [], "courts": [], "years": [], "dates": [], "clusters": [], "attested": []}
        for p in starts:
            i, j = bisect_right(marks, p), bisect_right(starts, p)
            barrier = marks[i] if i < len(marks) else None
            for c in cases[p]:
                a, cl = c.get("attest"), clusters.get(c.get("cluster"))
                reach = p
                if cl and words.get(c["cluster"]) and page_words.get(prefix) and len(cases[p]) == 1:
                    reach = p + int(words[c["cluster"]] / page_words[prefix])
                if cl and len(cases[p]) == 1:
                    reach = max(reach, printed_reach(p, printed.get(c["cluster"], ())))
                pins = sorted((a or {}).get("pins", ()), reverse=True)
                if len(pins) >= 2 and len(cases[p]) == 1:
                    reach = max(reach, pins[1])
                sure = min(reach, barrier) if barrier else reach
                name = cl["name"] if cl else a["name"]
                full = " ".join(dict.fromkeys(x for x in ([cl["title"]] if cl else []) + (a["names"] if a else []) if x and x != name))
                v["starts"].append(p)
                v["ends"].append(starts[j] if j < len(starts) else sure)
                v["sure"].append(sure)
                v["names"].append(name)
                v["titles"].append(full[:400])
                v["courts"].append(court_of_case(prefix, court_name.get(cl["court"], "") if cl else "", a and a["court"], known))
                v["years"].append(int(cl["date"][:4]) if cl else a["year"])
                v["dates"].append(cl["date"] if cl else "")
                v["clusters"].append(int(c["cluster"]) if cl else 0)
                v["attested"].append(a["opinions"] if a else 0)
                stats["cases"] += 1
        volumes[prefix].append(v)
    names = {}
    for cid, (cite, full) in sorted(courts.items(), key=lambda x: len(x[0])):  # the whole court before its districts
        if cite:
            names.setdefault(court_name[cid], full)

    relies = overruled_edges(volumes, clusters, release)
    OUT.mkdir(parents=True, exist_ok=True)
    abbr = {p: r for r, p in REPORTERS.items()}
    for prefix, vs in volumes.items():
        used = {c for v in vs for c in v["courts"]}
        mine = {str(c) for v in vs for c in v["clusters"] if c}
        body = {"release": release, "prefix": prefix, "abbr": abbr[prefix], "name": NAMES[prefix],
                "words_per_page": round(page_words.get(prefix, 0)), "courts": {c: names[c] for c in sorted(used) if c in names},
                "volumes": vs, "relies": {c: relies[c] for c in sorted(mine) if c in relies},
                "parallel": {c: sorted(parallels[c]) for c in sorted(mine) if prefix == "US" and c in parallels}}
        raw = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode()
        (OUT / f"{prefix}.json.gz").write_bytes(gzip.compress(raw, 9, mtime=0))
        n = sum(len(v["starts"]) for v in vs)
        print(f"  {abbr[prefix]:14} {len(vs):4} volumes {n:7,} cases, {sum(a > 0 and not c for v in vs for a, c in zip(v['attested'], v['clusters'])):6,} from citations alone")
    say(f"{stats['cases']:,} cases, {stats['attested']:,} known from citations alone")


def overruled_edges(volumes, clusters, release):
    """{citing cluster: [[overruled U.S. case id, times cited]]}: what a caution verdict needs."""
    targets = {(r["overruled"]["vol"], r["overruled"]["page"]) for r in json.loads(OVERRULINGS.read_text())["rows"] if r["overruled"]["page"]}
    by_cluster = {}
    for vol, rep, page, cluster in table("citations", ("volume", "reporter", "page", "cluster_id"), release):
        if rep == "U.S." and (_num(vol), _num(page)) in targets:
            by_cluster[cluster] = f"US:{vol}:{page}"
    mine = {str(c) for vs in volumes.values() for v in vs for c in v["clusters"] if c}
    target_op, citing_op = {}, {}
    with gzip.open(RAW / "opinions.tsv.gz", "rt") as f:
        for line in f:
            row = line.rstrip("\n").split("\t", 2)
            if row[1] in by_cluster:
                target_op[row[0]] = by_cluster[row[1]]
            if row[1] in mine:
                citing_op[row[0]] = row[1]
    out = defaultdict(Counter)
    for depth, cited, by in table("citation-map", ("depth", "cited_opinion_id", "citing_opinion_id"), release):
        if cited in target_op and by in citing_op:
            out[citing_op[by]][target_op[cited]] += int(depth)
    return {c: sorted(t.items()) for c, t in out.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", default=RELEASE)
    build(ap.parse_args().release)
