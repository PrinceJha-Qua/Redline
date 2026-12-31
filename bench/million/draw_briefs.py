"""Track 5, the sample: court filings drawn at random from the public RECAP archive.

Nobody picks a brief here. Case numbers are drawn at random in ten federal trial courts; where the archive has the case,
twelve
document numbers from 5 to 60 are tried, and if any is there, all of them. A document is kept only if it is a lawyer's filing that argues
law (decided by the fixed rule in `is_brief`, which never looks at what Redline says).

    python bench/million/draw_briefs.py     # -> data/scratch/million/briefs/*.pdf
"""
import concurrent.futures
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import pool  # noqa: E402

SEED, CASES, DOCS, PER_CASE = int(os.getenv("BRIEFS_SEED", "20261229")), 900, 12, 4  # another seed draws fresh filings
COURTS = {"cand": (350000, 440000), "nysd": (480000, 630000), "txsd": (1400000, 1950000), "ilnd": (340000, 470000),
          "flsd": (550000, 680000), "dcd": (200000, 285000), "mad": (200000, 280000), "cod": (180000, 240000),
          "wawd": (270000, 340000), "njd": (400000, 560000)}
OUT = pool.SCRATCH / ("briefs" if SEED == 20261229 else f"briefs-{SEED}")
OLD = pool.SCRATCH / "briefs" if SEED != 20261229 else None  # cases of the first draw are left out
FILING = re.compile(r"memorandum (?:of|in)|brief in|motion (?:to|for)|opposition to|reply (?:in|to|brief|memorandum)|response (?:to|in)", re.I)
BY_THE_COURT = re.compile(r"so ordered|it is (?:hereby )?ordered|report and recommendation|united states (?:district|magistrate) judge\s*$|opinion and order|memorandum opinion|"
                          r"order (?:granting|denying)", re.I | re.M)
CITATION = re.compile(r"\b\d{1,4} (?:U\. ?S\.|S\. ?Ct\.|F\. ?(?:2d|3d|4th)|F\. ?Supp\. ?(?:2d|3d)?|[A-Z][A-Za-z.]{0,6} ?(?:2d|3d|4th|5th))\s+\d{1,4}\b")


def url(court, case, doc):
    stem = f"gov.uscourts.{court}.{case}"
    return f"https://storage.courtlistener.com/recap/{stem}/{stem}.{doc}.0.pdf"


ASKED = OUT / "asked.tsv"  # what the archive has answered, so a stopped draw goes on where it was
_known, _lock = {}, threading.Lock()


def has(where):
    if not _known and ASKED.exists():
        _known.update(line.rstrip("\n").split("\t") for line in open(ASKED))
    if where not in _known:
        answer = "yes" if get(where, "HEAD") else "no"
        with _lock, open(ASKED, "a") as f:
            f.write(f"{where}\t{answer}\n")
            _known[where] = answer
    return _known[where] == "yes"


def get(where, method="GET"):
    """The file, or None when the archive says it has none (it answers 403). Any other failure is tried again, then stops the run:
    a sample with silent holes would not be a random one."""
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(where, method=method, headers={"User-Agent": "redline-bench/1"}), timeout=60) as r:
                return r.read() if method == "GET" else True
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return None
            why = e
        except Exception as e:
            why = e
        time.sleep(60 * (attempt + 1) if getattr(why, "code", 0) == 429 else 2 ** attempt)  # 429: we were asked to slow down
    raise RuntimeError(f"the archive did not answer for {where}: {why!r}")


def is_brief(text):
    """A lawyer's filing with an argument: named as one on its first pages, not signed by a judge, with 8 or more case citations."""
    return bool(FILING.search(text[:5000])) and not BY_THE_COURT.search(text[:6000]) and not BY_THE_COURT.search(text[-2500:]) \
        and len(CITATION.findall(text)) >= 8


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rng, tries = random.Random(SEED), []
    for _ in range(CASES * 14):
        court = rng.choice(sorted(COURTS))
        tries.append((court, rng.randint(*COURTS[court])))
    docs = {t: rng.sample(range(5, 61), DOCS) for t in dict.fromkeys(tries)}
    if OLD:
        seen = {tuple(f.stem.split(".")[:2]) for f in OLD.glob("*.pdf")}
        docs = {t: d for t, d in docs.items() if (t[0], str(t[1])) not in seen}
    with concurrent.futures.ThreadPoolExecutor(int(os.getenv("BRIEFS_THREADS", "3"))) as p:
        found = [t for t, ok in zip(docs, p.map(lambda t: has(url(*t, 1)), docs)) if ok][:CASES]
        print(f"{len(docs)} case numbers drawn, {len(found)} in the archive", flush=True)
        want = [(*t, d) for t in found for d in docs[t]]
        rich = {w[:2] for w, ok in zip(want, p.map(lambda w: has(url(*w)), want)) if ok}
        print(f"{len(rich)} of them have more than a complaint", flush=True)
        want = [(*t, d) for t in found if t in rich for d in range(5, 61)]
        there = [w for w, ok in zip(want, p.map(lambda w: has(url(*w)), want)) if ok]
        print(f"{len(there)} documents in those", flush=True)
        for w, body in zip(there, p.map(lambda w: (OUT / "{}.{}.{}.pdf".format(*w)).exists() or get(url(*w)), there)):
            path = OUT / "{}.{}.{}.pdf".format(*w)
            if body and body is not True:
                path.write_bytes(body)
    chosen = pick()
    print(len(chosen), "briefs chosen")


def pick():
    """The briefs among the documents saved, at most four from one case, drawn at random."""
    import json
    from redline import markup
    texts = OUT / "texts.json"
    if not texts.exists():
        got = {}
        for f in sorted(OUT.glob("*.pdf")):
            try:
                t = markup.read_brief(f.read_bytes(), "x.pdf")
            except Exception:  # a scan with no text, or a damaged file
                continue
            if is_brief(t):
                got[f.stem] = t
        texts.write_text(json.dumps(got, ensure_ascii=False))
    by = {}
    for stem in json.loads(texts.read_text()):
        by.setdefault(stem.rsplit(".", 1)[0], []).append(stem)
    rng = random.Random(SEED)
    return [s for case in sorted(by) for s in sorted(rng.sample(by[case], min(PER_CASE, len(by[case]))))]


if __name__ == "__main__":
    main()
