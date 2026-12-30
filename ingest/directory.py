"""Build the citation directory: which case is at a citation, for every citation the graph does not answer.

    python -m ingest.directory cites      # Westlaw and Lexis numbers in court opinions -> database_attested.tsv.gz
    python -m ingest.directory build      # -> data/directory/citations.sqlite
    python -m ingest.directory lawsuits   # -> data/directory/lawsuits.sqlite

The Caselaw Access Project scanned one reporter for each case, so the graph knows "20 Cal. 2d 1" but not the same case at
"123 P.2d 456". CourtListener lists 18 million citations: parallel reporters, Westlaw and Lexis numbers, the numbers
states give their own opinions, and 600 smaller reporters. This file holds the ones the graph has no case for.

An entry only ever helps to verify a citation. It is a row in a SQLite file, read from disk by key, so it costs a
hosted copy no memory.
"""
import argparse
import gzip
import json
import multiprocessing as mp
import os
import re
import sqlite3
import subprocess
import time
from collections import Counter, defaultdict
from itertools import groupby
from pathlib import Path

import relate

from ingest.attest import _pattern, about_fakes, held_out
from ingest.courtlistener import DATABASE, RAW, RELEASE, around, table
from ingest.modern_maps import _court, _key, _name
from redline.citations import _cited_name, name_tokens, names_agree
from redline.directory import DEFAULT, after_number, before_number, court_key, docket_keys, not_a_case, number_forms, page_key, past_line_number, plain_name
from redline.verify import common_words_of

ROOT = Path(__file__).resolve().parents[1]
STORE = ROOT / "data" / "packs" / "redline-us-all-hybrid"


# ---- what courts write next to a Westlaw or Lexis number

def _squash(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def named(cites):
    """(year, database, number, name, docket, court, date) for each number that comes with a case name."""
    for year, database, number, before, after in cites:
        number, taken = past_line_number(number, after)
        if number is None or not_a_case(before):
            continue
        after = after[taken:]
        text, docket = before_number(before)
        name = plain_name(_cited_name(text, None, len(text)))
        court, decided, date = after_number(after)
        if name or docket:
            yield year, database, number, name, docket, court, date or (str(decided) if decided else "")


# State and special reporters whose recent volumes neither source lists in full. ingest/attest.py reads the main ones.
OTHERS = ("Ala. App.|Ariz.|Ark.|Ark. App.|Conn.|Conn. App.|Conn. Supp.|Ga.|Ga. App.|Haw.|Idaho|I. & N. Dec.|Kan.|Kan. App. 2d|M.J.|M.S.P.R.|"
          "Mass.|Mass. App. Ct.|Md.|Md. App.|Mich.|Mich. App.|Misc. 3d|Mont.|N.C.|N.C. App.|N.H.|N.J.|N.J. Super.|N.J. Tax|Neb.|Neb. Ct. App.|Neb. App.|"
          "Nev.|Ohio St. 3d|Or.|Or. App.|S.C.|T.C.|V.I.|Va.|Va. App.|Vet. App.|Vt.|W. Va.|Wash. 2d|Wn.2d|Wash. App. 2d|Wn. App. 2d|Wis. 2d|F.R.D.|"
          "NY Slip Op|N.L.R.B.|NLRB No.|F.T.C.|T.C.M.").split("|")
_SPELLED = {"Wn.2d": "Wash. 2d", "Wn. App. 2d": "Wash. App. 2d", "Neb. App.": "Neb. Ct. App."}
_BY_KEY = {_squash(n): _SPELLED.get(n, n) for n in OTHERS}
_OTHER = re.compile(r"(?<![\d.\-])(\d{1,4})\s+(" + "|".join(_pattern(n) for n in sorted(OTHERS, key=len, reverse=True)) + r")\s+(\d{1,5})(?![\d\-–]*\d*\s*[A-Z][\w.]*\s+\d)\b")


# The numbers states give their own opinions, where CourtListener's list has holes: "2009-Ohio-593", "2021 IL App (1st) 200123".
_OFFICIAL = re.compile(r"(?<![\d.\-])((?:19|20)\d\d)(?:\s+|-)(Ohio|IL App \((?:1st|2d|3d|4th|5th)\)|IL|WI App|WI|UT App|UT|ND|SD|S\.D\.|MT|ME|VT|WY|CO|COA|"
                       r"NMSC|NMCA|OK CIV APP|OK CR|OK|Ark\. App\.|Ark\.|N\.H\.|CIT|MSPB|T\.C\. Memo\.)(?:\s+|-)(\d{1,6}(?:-[A-Z])?)\b(?!\s*(?:U\.S|F\.|P\.|N\.))")


def others(text):
    """The same for the reporters in OTHERS and official numbers: (volume, reporter, page, name, "", court, year)."""
    for m in _OFFICIAL.finditer(text):
        before = re.sub(r"\s+", " ", text[max(0, m.start() - 260):m.start()])
        name = plain_name(_cited_name(before, None, len(before)))
        if name:
            yield int(m.group(1)), m.group(2), m.group(3), name, "", "", m.group(1)
    for m in _OTHER.finditer(text):
        before = re.sub(r"\s+", " ", text[max(0, m.start() - 260):m.start()])
        name = plain_name(_cited_name(before, None, len(before)))
        if name:
            court, year, _ = after_number(text[m.end():m.end() + 170])
            yield int(m.group(1)), _BY_KEY[_squash(m.group(2))], int(m.group(3)), name, "", court, str(year or "")


def _read(line):
    r = json.loads(line)
    if held_out(r["cluster"]):
        return ""
    more = ()
    if "text" in r:
        if about_fakes(r["text"]):
            return ""
        r["cites"] = [around(r["text"], m) for m in DATABASE.finditer(r["text"])]
        more = others(r["text"])
    return "".join("\t".join(re.sub(r"\s+", " ", str(x)) for x in row) + f"\t{r['cluster']}\n" for row in dict.fromkeys([*named(r["cites"]), *more]))


def cites(workers):
    t0, n, found = time.time(), 0, 0
    out = RAW / "database_attested.tsv.gz"
    with gzip.open(str(out) + ".part", "wt", compresslevel=1) as w, mp.Pool(workers) as pool:
        for source in ("texts.jsonl.gz", "database_cites.jsonl.gz"):
            with gzip.open(RAW / source, "rt") as f:
                for block in pool.imap(_read, f, chunksize=200):
                    n += 1
                    w.write(block)
                    found += block.count("\n")
    Path(str(out) + ".part").rename(out)
    print(f"{n:,} opinions, {found:,} named database citations in {time.time() - t0:.0f}s")


# ---- the citation directory

ALONE_BEFORE = "2023-01-01"  # one opinion is enough to know a citation only if it was written before chatbots could invent it


def witnesses():
    """Each case name courts put next to a citation: (series, volume, page, name, court, decided, citing cluster)."""
    with gzip.open(RAW / "attested.tsv.gz", "rt") as f:
        for line in f:
            rep, vol, page, name, court, year, _, citing = line.rstrip("\n").split("\t")
            yield rep, int(vol), int(page), plain_name(name), _court(court), year, int(citing)
    with gzip.open(RAW / "database_attested.tsv.gz", "rt") as f:
        for line in f:
            year, database, number, name, docket, court, date, citing = line.rstrip("\n").split("\t")
            if name:
                yield database, int(year), page_key(number), name, _court(court), date, int(citing)


def attest(db, series, courts, starts, say):
    """Add the cases courts name next to a citation, and count the lawsuits that confirm the ones already there. When
    CourtListener has a decision of that name, year and court, that is the case, and one opinion is enough."""
    spelled = {_squash(s): s for s in series}  # "US App LEXIS" is "U.S. App. LEXIS"
    citing, wanted, n = set(), set(), 0
    listing = RAW / "witnesses.tsv"  # sorted on disk: 20 million rows do not fit in memory
    with open(listing, "w") as f:
        for name_, vol, page, name, court, date, by in witnesses():
            name_ = spelled.setdefault(_squash(name_), name_)
            if in_graph(starts.get((name_, vol), {}).get(page), name):
                continue  # the graph answers this one
            sid = series.setdefault(name_, len(series) + 1)
            f.write(f"{sid} {vol} {page}\t{name}\t{court}\t{date}\t{by}\n")
            citing.add(by)
            n += 1
            if date:
                wanted.add(hash((_key(name), date[:4])))
    subprocess.run(["sort", "-S", "2G", "-T", str(RAW), "-o", str(listing), str(listing)], check=True, env={**os.environ, "LC_ALL": "C"})
    say(f"{n:,} citations written by {len(citing):,} opinions, to places the graph has no case for")
    lawsuit, written = {}, {}
    decided = defaultdict(list)  # (name, year) -> CourtListener's decisions
    with gzip.open(RAW / "clusters.tsv.gz", "rt") as f:
        for line in f:
            row = line.rstrip("\n").split("\t")
            if int(row[0]) in citing:
                lawsuit[int(row[0])], written[int(row[0])] = row[5], row[1]
            at = (_key(row[2] or row[3]), row[1][:4])
            if hash(at) in wanted:
                decided[at].append((int(row[0]), row[6], row[1], row[2] or row[3]))
    court_name = {cid: _court(cite) for cid, cite in table("courts", ("id", "citation_string"))}

    def decision(name, court, date):
        """CourtListener's decision of this name and year, if there is only one in that court (or on that day)."""
        found = decided.get((_key(name), date[:4]), [])
        found = [d for d in found if _squash(court_name.get(d[1], "")) == _squash(court)] or ([] if court else found)
        if len(date) == 10 and len(found) > 1:
            found = [d for d in found if d[2] == date]
        return found[0] if len(found) == 1 else None
    del wanted
    next_id, stats, new_cases, new_entries, confirmed, linked = -1, Counter(), [], [], [], []

    def places():
        with open(listing) as f:
            for place, rows in groupby((line.rstrip("\n").split("\t") for line in f), key=lambda r: r[0]):
                yield tuple(map(page_key, place.split())), [(name, court, date, int(by)) for _, name, court, date, by in rows]
    for (sid, year, number), seen in places():
        here = db.execute('SELECT e."case", c.name FROM entries e JOIN cases c ON c.id = e."case" WHERE series=? AND vol=? AND page=?',
                          (sid, year, number)).fetchall()
        parties = []  # [names, courts, dates, lawsuits, first written]
        for name, court, date, by in seen:
            for g in parties:
                top = g[0].most_common(1)[0][0]
                if names_agree(name, top) and names_agree(top, name):
                    break
            else:
                g = [Counter(), Counter(), Counter(), set(), "9999"]
                parties.append(g)
            g[0][name] += 1
            g[1][court] += bool(court)
            g[2][date] += bool(date)
            g[3].add(lawsuit.get(by, by))
            g[4] = min(g[4], written.get(by, "9999"))
        for names, where, when, suits, first in parties:
            name = names.most_common(1)[0][0]
            same = next((c for c, real in here if names_agree(name, real)), None)
            if same is not None:
                confirmed.append((min(len(suits), 999), sid, year, number, same))
                stats["confirm a case CourtListener lists"] += 1
            elif name_tokens(name) and +when and (d := decision(name, where.most_common(1)[0][0] if +where else "", when.most_common(1)[0][0])):
                linked.append((d[0], _name(d[3])[:120], courts.get(court_name.get(d[1], "")), _day(d[2])))
                new_entries.append((sid, year, number, d[0], min(len(suits), 999)))
                stats["matched to a decision in CourtListener"] += 1
            elif not name_tokens(name) or len(suits) < 2 and first >= ALONE_BEFORE:
                stats["left out"] += 1
            else:
                court = where.most_common(1)[0][0] if +where else ""
                date = when.most_common(1)[0][0] if +when else str(year)
                new_cases.append((next_id, name[:120], courts.setdefault(court, len(courts) + 1) if court else None, _day(date)))
                new_entries.append((sid, year, number, next_id, min(len(suits), 999)))
                next_id -= 1
                stats["new, from one lawsuit" if len(suits) < 2 else "new, from several lawsuits"] += 1
    db.executemany('UPDATE entries SET seen=? WHERE series=? AND vol=? AND page=? AND "case"=?', confirmed)
    db.executemany("INSERT INTO cases VALUES (?, ?, ?, ?, NULL)", new_cases)
    db.executemany("INSERT OR IGNORE INTO cases VALUES (?, ?, ?, ?, NULL)", linked)
    db.executemany("INSERT OR IGNORE INTO entries VALUES (?, ?, ?, ?, ?)", new_entries)
    listing.unlink()
    say(f"courts' own words: {dict(stats)}")

SCHEMA = """
CREATE TABLE series (id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE courts (id INTEGER PRIMARY KEY, cite TEXT UNIQUE NOT NULL);
CREATE TABLE cases (id INTEGER PRIMARY KEY, name TEXT NOT NULL, court INTEGER, decided INTEGER, graph TEXT);
CREATE TABLE entries (series INTEGER, vol INTEGER, page, "case" INTEGER, seen INTEGER,
                      PRIMARY KEY (series, vol, page, "case")) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""


def graph_starts(path):
    """{(reporter, volume): {first page: [(case id, name)]}} of the graph. Read in a process of its own, which gives the
    graph's 6 GB back when it ends."""
    with mp.get_context("spawn").Pool(1) as pool:
        return pool.apply(_graph_starts, (str(path),))


def _graph_starts(path):
    con = relate.connect(path, read_only=True)
    cur = con.cursor()
    out = {}
    cur.execute("MATCH (r:Reporter) RETURN r.abbr AS abbr")
    for abbr in [r["abbr"] for r in map(dict, cur.fetchall())]:
        cur.execute("MATCH (v:Volume {reporter: $r}) RETURN v.vol AS vol, v.starts AS starts, v.ids AS ids, v.names AS names", {"r": abbr})
        for v in map(dict, cur.fetchall()):
            pages = out[abbr, v["vol"]] = {}
            for p, i, n in zip(v["starts"] or [], v["ids"] or [], v["names"] or []):
                pages.setdefault(p, []).append((i, n))
    con.close()
    return out


def in_graph(here, name):
    """The id of the graph's case on a page that has this name. Several short cases can share a page."""
    key = _key(name)
    return next((i for i, n in here or () if _key(n) == key), None) or next((i for i, n in here or () if names_agree(name, n)), None)


def _day(text):
    digits = text.replace("-", "")[:8]
    return int(digits) if digits.isdigit() else None


def build(store=STORE, release=RELEASE, listed_only=False):
    t0 = time.time()

    def say(text):
        print(f"  {text} ({time.time() - t0:.0f}s)", flush=True)
    DEFAULT.mkdir(parents=True, exist_ok=True)
    out = DEFAULT / "citations.sqlite"
    work = out.with_suffix(".part")
    work.unlink(missing_ok=True)
    db = sqlite3.connect(work)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-400000;" + SCHEMA)
    starts = graph_starts(store)
    say(f"{len(starts):,} volumes in the graph")

    db.execute("ATTACH ':memory:' AS mem")
    db.execute("CREATE TABLE mem.names (id INTEGER PRIMARY KEY, name TEXT)")
    with gzip.open(RAW / "clusters.tsv.gz", "rt") as f:
        db.executemany("INSERT INTO mem.names VALUES (?, ?)", ((int(x[0]), _name(x[2] or x[3] or x[4])[:120])
                                                              for x in (line.rstrip("\n").split("\t") for line in f)))
    say("case names read")
    series, rows, graph, stats, batch = {}, 0, {}, Counter(), []

    def put(rep, vol, page, case, seen):
        nonlocal rows, batch
        batch.append((series.setdefault(rep, len(series) + 1), vol, page, case, seen))
        rows += 1
        if len(batch) >= 200_000:
            db.executemany("INSERT OR IGNORE INTO entries VALUES (?, ?, ?, ?, ?)", batch)
            batch = []
    listed = set()
    for vol, rep, page, cluster in table("citations", ("volume", "reporter", "page", "cluster_id"), release):
        if not vol.isdigit() or not page.strip():
            stats["no volume"] += 1
            continue
        v, p, c = int(vol), page_key(page), int(cluster)
        here = starts.get((rep, v), {}).get(p)
        name = db.execute("SELECT name FROM mem.names WHERE id = ?", (c,)).fetchone() if here else None
        known = in_graph(here, name[0]) if name else None
        if known:  # the graph has this case here: keep only the way back to it
            graph.setdefault(c, known)
            stats["in the graph"] += 1
            continue
        put(rep, v, p, c, 0)
        listed.add(c)
    db.execute("DROP TABLE mem.names")
    say(f"{rows:,} citations the graph lacks, of {len(listed):,} cases; {dict(stats)}")

    courts, court_id = {}, {}
    for cid, cite, full in table("courts", ("id", "citation_string", "full_name"), release):
        name = _court(cite) or full
        court_id[cid] = courts.setdefault(name, len(courts) + 1)

    with gzip.open(RAW / "clusters.tsv.gz", "rt") as f:
        def cases():
            for line in f:
                cid, filed, name, full, short, docket, court = line.rstrip("\n").split("\t")
                c = int(cid)
                if c in listed:
                    yield c, _name(name or full or short)[:120], court_id.get(court), _day(filed), graph.get(c)
        db.executemany("INSERT OR IGNORE INTO cases VALUES (?, ?, ?, ?, ?)", cases())
    db.executemany("INSERT OR IGNORE INTO entries VALUES (?, ?, ?, ?, ?)", batch)
    say("cases written")
    if not listed_only:
        attest(db, series, courts, starts, say)
    db.executemany("INSERT INTO series VALUES (?, ?)", ((i, s) for s, i in series.items()))
    db.executemany("INSERT INTO courts VALUES (?, ?)", ((i, c) for c, i in courts.items()))
    n = db.execute("SELECT count(*) FROM entries").fetchone()[0]
    m = db.execute("SELECT count(*) FROM cases").fetchone()[0]
    db.executemany("INSERT INTO meta VALUES (?, ?)", [("release", release), ("entries", str(n)), ("cases", str(m)), ("source",
                   "CourtListener bulk data, Free Law Project, and the citations courts write")])
    db.commit()
    say("rows written")
    db.execute("VACUUM")
    db.close()
    work.rename(out)
    say(f"{n:,} citations of {m:,} cases in {len(series):,} series; {out.stat().st_size / 1e6:,.0f} MB")


# ---- lawsuits by docket number

SUITS = """
CREATE TABLE courts (id INTEGER PRIMARY KEY, key TEXT UNIQUE NOT NULL, cite TEXT, district INTEGER);
CREATE TABLE written (text TEXT, court INTEGER, PRIMARY KEY (text, court)) WITHOUT ROWID;
CREATE TABLE suits (court INTEGER, number TEXT, office TEXT, name TEXT, filed INTEGER,
                    PRIMARY KEY (court, number, office, name)) WITHOUT ROWID;
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);
"""
_MINOR = re.compile(r"-(?:mj|po|mc|bk|sf|sw|at|md|gj|pt|cr)-", re.I)


def lawsuits(release=RELEASE):
    """Lawsuits by court and docket number. Bankruptcies and minor federal matters (petty offences, warrants) are left
    out unless a judge wrote an opinion: nobody cites them, and most name a private person in trouble."""
    t0, n, batch, stats = time.time(), 0, [], Counter()
    DEFAULT.mkdir(parents=True, exist_ok=True)
    out = DEFAULT / "lawsuits.sqlite"
    work = out.with_suffix(".part")
    work.unlink(missing_ok=True)
    db = sqlite3.connect(work)
    db.executescript("PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF; PRAGMA cache_size=-1500000;" + SUITS)
    courts = {}
    for cid, cite, full, kind in table("courts", ("id", "citation_string", "full_name", "jurisdiction"), release):
        courts[cid] = (len(courts) + 1, cite or full, kind)
    skip = {c for c, (_, _, kind) in courts.items() if kind in ("FB", "FBP")} | {"jpml"}
    insert = "INSERT OR IGNORE INTO suits VALUES (?, ?, ?, ?, ?)"
    with gzip.open(RAW / "dockets.tsv.gz", "rt") as f:
        for line in f:
            docket, written, court, number, name, filed, ended = line.rstrip("\n").split("\t")
            if not name or court not in courts or written == "0" and (court in skip or _MINOR.search(number)):
                stats["left out"] += 1
                continue
            for office, key in docket_keys(number)[:6]:
                batch.append((courts[court][0], key, office, _name(name)[:80], int(filed[:4]) if filed else None))
            if len(batch) >= 500_000:
                db.executemany(insert, sorted(batch, key=lambda r: r[:4]))
                n, batch = n + len(batch), []
    db.executemany(insert, batch)
    db.executemany("INSERT INTO courts VALUES (?, ?, ?, ?)", ((i, k, c, kind == "FD") for k, (i, c, kind) in courts.items()))
    print(f"  {n + len(batch):,} docket numbers; {dict(stats)} ({time.time() - t0:.0f}s)", flush=True)
    db.commit()
    learn_courts(db)
    n = db.execute("SELECT count(*) FROM suits").fetchone()[0]
    db.execute("INSERT INTO meta VALUES ('lawsuits', ?)", (str(n),))
    db.commit()
    print(f"  courts learned ({time.time() - t0:.0f}s)", flush=True)
    db.execute("VACUUM")
    db.close()
    work.rename(out)
    print(f"  {n:,} lawsuits, {out.stat().st_size / 1e6:,.0f} MB ({time.time() - t0:.0f}s)")


def learn_courts(db, sample=1_500_000):
    """Which court "Tex. App.—Dallas" or "D. Md." means, learned from the lawsuits themselves: the court that has a
    lawsuit of that number and name, for most of the citations written that way."""
    seen, total = defaultdict(Counter), Counter()
    # "State v. Smith" must not match every "State v."
    common = common_words_of([name for (name,) in db.execute("SELECT name FROM suits WHERE number > '2' LIMIT 3000000")][::10])
    db.execute("DELETE FROM written")
    db.execute("CREATE INDEX by_number ON suits (number, court, name)")
    with gzip.open(RAW / "database_attested.tsv.gz", "rt") as f:
        for n, line in enumerate(f):
            _, _, _, name, docket, court, _, _ = line.rstrip("\n").split("\t")
            text = court_key(court)
            if not (name and docket and text) or total[text] >= 100:
                continue
            keys = docket_keys(docket)[:2]
            if not keys:
                continue
            total[text] += 1
            numbers = [x for _, k in keys for x in number_forms(k)]
            words = [w for w in name_tokens(name) if len(w) > 3 and w not in common]  # a quick test first: a number can be in use in 90 courts
            for c in {c for c, real in db.execute(f"SELECT court, name FROM suits WHERE number IN ({','.join('?' * len(numbers))})", numbers)
                      if any(w in low for low in [real.lower()] for w in words) and names_agree(name, real, common)}:
                seen[text][c] += 1
            if n > sample:
                break
    for text, votes in seen.items():
        top, count = votes.most_common(1)[0]
        for c, k in votes.items():
            if k >= 3 and k >= 0.25 * total[text] and k >= 0.6 * count:
                db.execute("INSERT OR IGNORE INTO written VALUES (?, ?)", (text, c))
    db.execute("DROP INDEX by_number")
    db.commit()


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("cites", "build", "lawsuits"))
    ap.add_argument("--workers", type=int, default=mp.cpu_count())
    ap.add_argument("--store", default=STORE, help="the graph whose cases are left out")
    ap.add_argument("--listed-only", action="store_true", help="leave out what is known only from court opinions")
    a = ap.parse_args()
    {"cites": lambda: cites(a.workers), "build": lambda: build(a.store, listed_only=a.listed_only), "lawsuits": lawsuits}[a.step]()
