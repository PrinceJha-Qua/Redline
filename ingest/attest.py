"""Read what courts cite: every full citation to a mapped reporter in the opinions since 2020.

    python -m ingest.attest          # data/raw/courtlistener/texts.jsonl.gz -> attested.tsv.gz

CourtListener does not hold every reported case, but the courts that cite the missing ones say what they are:
"Brown v. Acme, 553 F. Supp. 3d 101 (S.D.N.Y. 2021)" in three unrelated opinions fixes a name, a first page, a
court and a year. ingest/modern_maps.py turns agreement between opinions into cases, and never lets a page that
courts cite as a case's start be used to call a citation fabricated.

Two kinds of opinion are left out:
* opinions that discuss invented citations, since they quote the fakes ("no such case exists");
* one opinion in 20, chosen by its id, which bench/false_alarms_modern.py uses to test the finished maps.
"""
import argparse
import gzip
import json
import multiprocessing as mp
import re
import time
import zlib

from ingest.courtlistener import RAW, REPORTERS
from redline.citations import _cited_name

HOLDOUT_OF = 20
_AI = ("hallucinat", "chatgpt", "chat gpt", "generative ai", "generative artificial", "artificial intelligence")
_INVENTED = ("fabricated", "fictitious", "fictional", "fake", "bogus", "nonexistent", "non-existent", "phantom", "made-up", "invented")
_ABSENT = ("not exist", "n't exist", "appear to exist", "unable to locate", "unable to find", "not locate", "not find", "cannot locate", "cannot find")
_WORKS = r"(?:case|citation|cite|authorit|quotation|quote|decision|opinion|precedent)"
_INVENTED_RE = re.compile(r"(?:" + "|".join(_INVENTED) + r")\s+(?:\w+\s+){0,2}" + _WORKS)
_ABSENT_RE = re.compile(_WORKS + r"\w*\s+(?:\w+\s+){0,4}(?:do(?:es)? not|did not|don't|doesn't)\s+(?:appear to )?exist|"
                        r"(?:unable to|could not|cannot|can not)\s+(?:locate|find)\s+(?:\w+\s+){0,3}" + _WORKS)


def about_fakes(text):
    """Does this opinion discuss invented citations? (plain substring tests first: most opinions pass none)"""
    low = text.lower()
    return (any(w in low for w in _AI)
            or any(w in low for w in _INVENTED) and bool(_INVENTED_RE.search(low))
            or any(w in low for w in _ABSENT) and bool(_ABSENT_RE.search(low)))


def _pattern(name):
    """"F. Supp. 3d" also as "F.Supp.3d" or "F. Supp.3d", across a line break."""
    parts = re.findall(r"[A-Za-z']+\.?|\d+[a-z]+", name)
    return r"\s*".join(re.escape(p).replace("'", "['’]") for p in parts)


_BY_KEY = {re.sub(r"[\s.’']", "", name).lower(): name for name in REPORTERS}
CITE = re.compile(r"(?<![\d.])(\d{1,4})\s+(" + "|".join(_pattern(n) for n in sorted(REPORTERS, key=len, reverse=True))
                  + r")\s+(\d{1,5})(?![\d\-–]*\d*\s*(?:U\.\s?S\.|F\.|S\.\s?Ct))\b")


_PINS = re.compile(r"^((?:,\s*(?:at\s+)?\d{1,5}(?:\s*[-–—]\s*\d{1,5})?(?:\s*(?:&\s*)?nn?\.\s*\d+)?(?=\s*(?:[,(;.&]|$)))+)")
_AT = re.compile(r"(?<![\d.])(\d{1,4})\s+(" + "|".join(_pattern(n) for n in sorted(REPORTERS, key=len, reverse=True))
                 + r"),?\s+at\s+\*?(\d{1,5})\b")
# "(S.D.N.Y. 2021)" after the citation, its pins and any parallel citation, but not after another case's name
_COURT_YEAR = re.compile(r"^(?:(?! v\. )[^();]){0,70}\(([^()]{0,40}?),?\s*((?:19|20)\d\d)\)")
_PARALLEL_TAIL = re.compile(r",\s*\d+\s+[A-Z][^,]*\s\d+.*$")
LONGEST = 400  # pages: a pin further than this from the first page is a typo


def held_out(cluster):
    """Opinions kept back from the maps, for the false-alarm benchmark."""
    return zlib.crc32(str(cluster).encode()) % HOLDOUT_OF == 7


def _reporter(text):
    return _BY_KEY[re.sub(r"[\s.’']", "", text).lower()]


def citations(text):
    """(reporter, volume, page, name, court, year, pins) for each full citation in `text` that names its case.
    `pins` are the pages the opinion cites inside the case, in this citation or later ("553 F. Supp. 3d at 130")."""
    cites, starts = {}, {}
    for m in CITE.finditer(text):
        start, end = m.span()
        before = re.sub(r"\s+", " ", text[max(0, start - 260):start])
        name = _PARALLEL_TAIL.sub("", _cited_name(before, None, len(before)))
        rep, vol, page = _reporter(m.group(2)), int(m.group(1)), int(m.group(3))
        tail = re.sub(r"\s+", " ", text[end:end + 140])
        pins = _PINS.match(tail)
        pins = {int(p) for p in re.findall(r"(?<![-–—\d.])(?<!n\. )\d+", pins.group(1))} if pins else set()
        starts.setdefault((rep, vol), set()).add(page)
        if not name:
            continue
        after = _COURT_YEAR.match(tail)
        court, year = (re.sub(r"\s\d+$", "", after.group(1)).strip(" ,"), after.group(2)) if after else ("", "")
        if re.search(r"\d{3,}", court):
            court, year = "", ""
        c = cites.setdefault((rep, vol, page), [name, court, year, set()])
        c[3] |= pins
    for m in _AT.finditer(text):
        rep, vol, pin = _reporter(m.group(2)), int(m.group(1)), int(m.group(3))
        if len(starts.get((rep, vol), ())) == 1:  # one case cited in that volume, so the pin is to it
            c = cites.get((rep, vol, next(iter(starts[rep, vol]))))
            if c:
                c[3].add(pin)
    for (rep, vol, page), (name, court, year, pins) in cites.items():
        yield rep, vol, page, name, court, year, sorted(p for p in pins if page < p < page + LONGEST)


def _read(line):
    """The citations of one opinion; the opinion itself, unread, when it is held out; None when it is about fakes."""
    r = json.loads(line)
    if held_out(r["cluster"]):
        return line
    if about_fakes(r["text"]):
        return None
    return "\n".join("\t".join([rep, str(vol), str(page), name.replace("\t", " "), court.replace("\t", " "), year,
                               ",".join(map(str, pins)), r["cluster"]])
                     for rep, vol, page, name, court, year, pins in citations(r["text"]))


def main(workers):
    t0, n, skipped, found = time.time(), 0, 0, 0
    out = RAW / "attested.tsv.gz"
    with gzip.open(RAW / "texts.jsonl.gz", "rt") as f, gzip.open(str(out) + ".part", "wt", compresslevel=1) as w, \
            gzip.open(RAW / "held_out.jsonl.gz", "wt", compresslevel=3) as kept, mp.Pool(workers) as pool:
        for block in pool.imap(_read, f, chunksize=200):
            n += 1
            if block is None:
                skipped += 1
            elif block.startswith("{"):
                kept.write(block)
                skipped += 1
            elif block:
                w.write(block + "\n")
                found += block.count("\n") + 1
            if n % 200_000 == 0:
                print(f"  {n:,} opinions, {found:,} named citations ({time.time() - t0:.0f}s)", flush=True)
    (RAW / "attested.tsv.gz.part").rename(out)
    print(f"{n:,} opinions read, {skipped:,} held out or about invented citations; {found:,} named citations "
          f"in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=mp.cpu_count())
    main(ap.parse_args().workers)
