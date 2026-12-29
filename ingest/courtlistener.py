"""Download CourtListener's quarterly bulk data and reduce it to what a page map needs.

    python -m ingest.courtlistener fetch           # the small tables (about 9 GB) -> data/raw/courtlistener/
    python -m ingest.courtlistener clusters        # one row per case: name, date and court -> clusters.tsv.gz
    python -m ingest.courtlistener opinions        # stream the 55 GB opinions file once, keep about 5 GB of it

Source: Free Law Project's public bucket, https://www.courtlistener.com/help/api/bulk-data/, free of known
copyright restrictions. The opinions file is never stored whole: it is read as a stream, and for each opinion
Redline keeps its cluster, its length in words and the page numbers printed inside it. The text of opinions
since 2020 is kept locally for the false-alarm benchmark and never leaves data/raw/.

`lbzip2` (apt or brew install lbzip2) makes both steps several times faster; without it Python's bz2 is used.
"""
import argparse
import bz2
import csv
import gzip
import html
import io
import json
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "courtlistener"
BASE = "https://com-courtlistener-storage.s3-us-west-2.amazonaws.com/bulk-data"
RELEASE = "2026-09-30"
TABLES = ("courts", "citations", "unmatched-citations", "opinion-clusters", "dockets", "citation-map")
CHUNK = 32 << 20
TEXT_SINCE = "2020-01-01"

# Reporters whose page maps are rebuilt from CourtListener: how it writes them -> Redline's prefix.
REPORTERS = {
    "F.4th": "F4th", "F.3d": "F3d", "F. Supp. 3d": "FSupp3d", "F. App'x": "FAppx", "B.R.": "BR", "Fed. Cl.": "FedCl",
    "U.S.": "US", "S. Ct.": "SCt",
    "A.3d": "A3d", "N.E.3d": "NE3d", "N.W.2d": "NW2d", "N.W.3d": "NW3d", "P.3d": "P3d", "S.E.2d": "SE2d",
    "So. 3d": "So3d", "S.W.3d": "SW3d", "N.Y.S.3d": "NYS3d", "Cal. Rptr. 3d": "CalRptr3d",
    "A.D.3d": "AD3d", "N.Y.3d": "NY3d", "Cal. App. 5th": "CalApp5th", "Cal. 5th": "Cal5th",
}

csv.field_size_limit(1 << 30)


def url(table, release=RELEASE):
    return f"{BASE}/{table}-{release}.csv.bz2"


def _get(u, first=None, last=None, tries=8):
    headers = {"User-Agent": "redline-ingest"}
    if first is not None:
        headers["Range"] = f"bytes={first}-{last}"
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers=headers), timeout=120) as r:
                body = r.read()
            if first is None or len(body) == last - first + 1:
                return body
        except OSError:
            if attempt == tries - 1:
                raise
        time.sleep(min(60, 2 ** attempt))
    raise OSError(f"{u}: short read at byte {first} after {tries} tries")


def _size(u):
    req = urllib.request.Request(u, method="HEAD", headers={"User-Agent": "redline-ingest"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return int(r.headers["Content-Length"])


def stream(u, workers=6, start=0):
    """The bytes of `u` in order, fetched as parallel ranges, each retried on its own."""
    total = _size(u)
    offsets = iter(range(start, total, CHUNK))
    with ThreadPoolExecutor(workers) as pool:
        waiting = deque()
        for _ in range(workers):
            o = next(offsets, None)
            if o is not None:
                waiting.append(pool.submit(_get, u, o, min(o + CHUNK, total) - 1))
        while waiting:
            yield waiting.popleft().result()
            o = next(offsets, None)
            if o is not None:
                waiting.append(pool.submit(_get, u, o, min(o + CHUNK, total) - 1))


def fetch(release=RELEASE, tables=TABLES):
    RAW.mkdir(parents=True, exist_ok=True)
    for table in tables:
        u, out = url(table, release), RAW / f"{table}-{release}.csv.bz2"
        size = _size(u)
        if out.exists() and out.stat().st_size == size:
            print(f"  {out.name}: have it", flush=True)
            continue
        part = out.with_name(out.name + ".part")
        done = part.stat().st_size // CHUNK * CHUNK if part.exists() else 0
        with open(part, "r+b" if done else "wb") as f:
            f.truncate(done)
            f.seek(done)
            for block in stream(u, start=done):
                f.write(block)
        if part.stat().st_size != size:
            raise OSError(f"{table}: {part.stat().st_size:,} bytes, expected {size:,}")
        part.rename(out)
        print(f"  {out.name}: {size / 1e6:,.0f} MB", flush=True)


def _decompressed(blocks):
    """A binary file of the decompressed bytes of an iterable of bz2 blocks."""
    if shutil.which("lbzip2"):
        p = subprocess.Popen(["lbzip2", "-dc"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=1 << 20)
        failed = []

        def feed():
            try:
                for b in blocks:
                    p.stdin.write(b)
            except Exception as e:  # noqa: BLE001 - reported by check() below, on the reading thread
                failed.append(e)
            finally:
                p.stdin.close()
        threading.Thread(target=feed, daemon=True).start()

        def check():
            if failed:
                raise failed[0]
            if p.wait() != 0:
                raise OSError(f"lbzip2 exited with {p.returncode}: the file is truncated or damaged")
        return p.stdout, check

    class _Reader(io.RawIOBase):
        def __init__(self):
            self.d, self.buf, self.it = bz2.BZ2Decompressor(), b"", iter(blocks)

        def readable(self):
            return True

        def readinto(self, b):
            while not self.buf:
                block = self.d.unused_data if self.d.eof else b""
                if self.d.eof:
                    self.d = bz2.BZ2Decompressor()
                block = block or next(self.it, b"")
                if not block:
                    return 0
                self.buf = self.d.decompress(block)
            n = min(len(b), len(self.buf))
            b[:n], self.buf = self.buf[:n], self.buf[n:]
            return n
    return io.BufferedReader(_Reader(), 1 << 20), lambda: None


def _file_blocks(path):
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            yield block


def rows(source, columns):
    """Yield the named columns of a bulk CSV (Postgres COPY: quotes escaped with a backslash)."""
    raw, check = _decompressed(_file_blocks(source) if isinstance(source, Path) else source)
    reader = csv.reader(io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline=""),
                        doublequote=False, escapechar="\\")
    header = next(reader)
    at = [header.index(c) for c in columns]
    width, bad = len(header), 0
    for row in reader:
        if len(row) != width:
            bad += 1
            continue
        yield [row[i] for i in at]
    check()
    if bad:
        print(f"  skipped {bad:,} malformed rows", file=sys.stderr, flush=True)


def table(name, columns, release=RELEASE):
    return rows(RAW / f"{name}-{release}.csv.bz2", columns)


def clusters(release=RELEASE):
    """Join opinion clusters to their courts, which CourtListener keeps on the docket -> clusters.tsv.gz, and list
    every lawsuit with its number -> dockets.tsv.gz."""
    t0 = time.time()
    columns = ("id", "date_filed", "case_name", "case_name_full", "case_name_short", "docket_id")
    kept, dockets = [], {}
    for row in table("opinion-clusters", columns, release):
        kept.append("\t".join([row[0], row[1], *(re.sub(r"\s+", " ", x).strip()[:300] for x in row[2:5]), row[5]]))
        dockets[row[5]] = ""
    print(f"  {len(kept):,} clusters ({time.time() - t0:.0f}s)", flush=True)
    lawsuits = RAW / "dockets.tsv.gz"  # every lawsuit: whether it has an opinion, court, number, name, filed, ended
    with gzip.open(str(lawsuits) + ".part", "wt", compresslevel=1) as f:
        columns = ("id", "court_id", "docket_number", "case_name", "case_name_full", "date_filed", "date_terminated")
        for docket, court, number, name, full, filed, ended in table("dockets", columns, release):
            if docket in dockets:
                dockets[docket] = court
            if number.strip():
                text = [re.sub(r"\s+", " ", x).strip() for x in (number[:200], (name or full)[:160])]
                f.write(f"{docket}\t{int(docket in dockets)}\t{court}\t{text[0]}\t{text[1]}\t{filed}\t{ended}\n")
    Path(str(lawsuits) + ".part").rename(lawsuits)
    out = RAW / "clusters.tsv.gz"
    with gzip.open(str(out) + ".part", "wt", compresslevel=1) as f:
        for line in kept:
            f.write(f"{line}\t{dockets[line.rpartition(chr(9))[2]]}\n")
    Path(str(out) + ".part").rename(out)
    print(f"  {out.name}: courts for {sum(map(bool, dockets.values())):,} of {len(dockets):,} dockets ({time.time() - t0:.0f}s)")


_STAR = re.compile(r'<span[^>]*class="star-pagination"[^>]*>|<page-number[^>]*>')
_STAR_LABEL = re.compile(r'label="(\d+)"')
_STAR_INDEX = re.compile(r'citation-index="(\d+)"')
_STAR_TEXT = re.compile(r'class="star-pagination"[^>]*>\s*\*\s*(\d+)')
_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</(?:p|div|blockquote|h\d|li|pre)>|<br\s*/?>", re.I)


def star_pages(markup):
    """{citation index: [first, last]} of the page numbers printed inside an opinion's text."""
    out = {}
    for tag in _STAR.finditer(markup):
        label = _STAR_LABEL.search(tag.group())
        if label:
            index = _STAR_INDEX.search(tag.group())
            page, key = int(label.group(1)), index.group(1) if index else "1"
        else:
            m = _STAR_TEXT.match(markup, tag.start() + tag.group().find("class="))
            if not m:
                continue
            page, key = int(m.group(1)), "1"
        span = out.setdefault(key, [page, page])
        span[0], span[1] = min(span[0], page), max(span[1], page)
    return out


def to_text(markup):
    return html.unescape(_TAG.sub("", _BLOCK.sub("\n", _STAR_SPAN.sub(" ", markup))))


_STAR_SPAN = re.compile(r'<span[^>]*class="star-pagination"[^>]*>[^<]*</span>|<page-number[^>]*>[^<]*</page-number>')


# A Westlaw or Lexis number: "2019 WL 1234567", "2020 U.S. Dist. LEXIS 98765".
DATABASE = re.compile(r"\b((?:19|20)\d\d)\s+(WL|(?:[A-Z][\w.']*\.?\s*){1,5}?LEXIS)\s+(\d{1,8})\b")


def around(text, m, before=300, after=170):
    """A database citation with the words that name its case: [year, database, number, before, after]."""
    flat = [re.sub(r"\s+", " ", x) for x in (text[max(0, m.start() - before):m.start()], text[m.end():m.end() + after])]
    return [int(m.group(1)), re.sub(r"\s+", " ", m.group(2)), int(m.group(3)), *flat]


def opinions(release=RELEASE, source=None):
    """One pass over the opinions file -> opinions.tsv.gz (every opinion), texts.jsonl.gz (since 2020) and
    database_cites.jsonl.gz (the Westlaw and Lexis numbers older opinions cite, with the words around them)."""
    t0 = time.time()
    mapped = {r[1] for r in table("citations", ("reporter", "cluster_id"), release) if r[0] in REPORTERS}
    recent = {cid for cid, filed in table("opinion-clusters", ("id", "date_filed"), release)
              if filed >= TEXT_SINCE}  # every court, reported or not: these opinions attest what others cite
    print(f"  {len(mapped):,} clusters in mapped reporters, {len(recent):,} from any court since {TEXT_SINCE} ({time.time() - t0:.0f}s)", flush=True)
    columns = ("id", "cluster_id", "type", "page_count", "plain_text", "html_with_citations")
    index, texts = RAW / "opinions.tsv.gz", RAW / "texts.jsonl.gz"
    numbers = RAW / "database_cites.jsonl.gz"
    n = 0
    with gzip.open(str(index) + ".part", "wt", compresslevel=1) as fi, gzip.open(str(texts) + ".part", "wt", compresslevel=1) as ft, \
            gzip.open(str(numbers) + ".part", "wt", compresslevel=1) as fn:
        for oid, cluster, kind, pages, plain, marked in rows(source or stream(url("opinions", release)), columns):
            n += 1
            if n % 500_000 == 0:
                print(f"  {n:,} opinions ({time.time() - t0:.0f}s)", flush=True)
            if cluster not in recent and (" WL " in plain or " WL " in marked or "LEXIS" in plain or "LEXIS" in marked):
                body = plain if plain.strip() else to_text(marked)
                found = [around(body, m) for m in DATABASE.finditer(body)]
                if found:
                    fn.write(json.dumps({"cluster": cluster, "cites": found}) + "\n")
            if cluster not in mapped and cluster not in recent:
                fi.write(f"{oid}\t{cluster}\n")
                continue
            text = plain if plain.strip() else to_text(marked)
            fi.write(f"{oid}\t{cluster}\t{kind}\t{pages}\t{len(text.split())}\t{json.dumps(star_pages(marked))}\n")
            if cluster in recent:
                ft.write(json.dumps({"id": oid, "cluster": cluster, "type": kind, "text": text}) + "\n")
    Path(str(index) + ".part").rename(index)
    Path(str(texts) + ".part").rename(texts)
    Path(str(numbers) + ".part").rename(numbers)
    print(f"  {n:,} opinions in {time.time() - t0:.0f}s")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("fetch", "clusters", "opinions"))
    ap.add_argument("--release", default=RELEASE)
    a = ap.parse_args()
    {"fetch": fetch, "clusters": clusters, "opinions": opinions}[a.step](a.release)
