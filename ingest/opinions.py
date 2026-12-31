"""Put the text of opinions on this machine, for quote checking.

    redline opinions add 925 F.3d            one volume, from the Caselaw Access Project
    redline opinions add --brief brief.docx  every volume a brief cites
    python -m ingest.opinions core           rebuild data/opinions/core.sqlite (the committed file)

Text comes from static.case.law, the same Harvard Law School Library source as Redline's page maps, a whole
volume at a time. Checking a brief never calls this: it is a separate command that you run.
"""
import argparse
import hashlib
import io
import json
import re
import sqlite3
import sys
import tempfile
import zipfile
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import date
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path

from redline import opinions as shelf
from redline.opinions import CITE, CITED, END, PAGE

from .build_store import _parse_volume
from .fetch_cap import BASE, _get

CORE_CASES = 1_000        # the most-cited Supreme Court cases, committed to git
_BLOCKS = {"p", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6", "li", "aside", "section", "article", "div", "br", "tr"}


class _Opinion(HTMLParser):
    """CAP's HTML for one case -> its parts: the head matter, then each opinion, with page numbers and
    citations marked, and footnotes kept apart from the text they interrupt."""

    def __init__(self, first=0, last=10**9):
        super().__init__(convert_charrefs=True)
        self.pages = range(first, last + 1)  # some volumes also mark the pages of a parallel reporter
        self.parts, self.part, self.note, self.page = [], None, None, None
        self.skip, self.anchors, self.author, self.note_pages = 0, [], False, {}

    def _write(self, text):
        if self.part is not None:
            (self.note if self.note is not None else self.part)["text"].append(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        kind = a.get("class") or ""
        if tag == "section" and "head-matter" in kind:
            self.part = {"type": "head", "author": "", "text": [], "notes": []}
            self.parts.append(self.part)
        elif tag == "article":
            self.part = {"type": a.get("data-type") or "majority", "author": "", "text": [], "notes": []}
            self.parts.append(self.part)
        elif tag == "aside" and self.part is not None:
            self.note = {"label": a.get("data-label") or "", "page": self.note_pages.get(a.get("id"), self.page), "text": []}
            self.part["notes"].append(self.note)
        if tag == "p" and kind == "author":
            self.author = True
        if tag == "a":
            what = ("page" if "page-label" in kind else "mark" if "footnotemark" in kind or (a.get("href") or "").startswith("#ref_footnote")
                    else "cite" if "citation" in kind else "")
            self.anchors.append(what)
            if what == "page" and a.get("data-citation-index", "1") == "1" and (a.get("data-label") or "").isdigit() \
                    and int(a["data-label"]) in self.pages:
                self.page = int(a["data-label"])
                self._write(f"{PAGE}{self.page}{END}")
            if what == "mark":
                self.note_pages[(a.get("href") or "").lstrip("#")] = self.page
            if what in ("page", "mark"):
                self.skip += 1
            if what == "cite":
                self._write(CITE)
        elif tag in _BLOCKS:
            self._write("\n")

    def handle_endtag(self, tag):
        if tag == "a" and self.anchors:
            what = self.anchors.pop()
            if what in ("page", "mark"):
                self.skip -= 1
            if what == "cite":
                self._write(CITED)
        elif tag == "aside":
            self.note = None
        elif tag in _BLOCKS:
            self._write("\n")
        if tag == "p":
            self.author = False

    def handle_data(self, data):
        if self.skip:
            return
        if self.author and self.part is not None and self.note is None:
            self.part["author"] += data
        self._write(data)


def _tidy(chunks):
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[^\S\n]+", " ", "".join(chunks))).strip()


def _numbered(parts, first, last):
    """Does the text mark most of its pages? Some scans lost them, and then a page number would be a guess."""
    seen = {int(m) for p in parts for m in re.findall(f"{PAGE}(\\d+){END}", "".join(p["text"]))}
    last = last if last < 10**9 else max(seen, default=first)
    return last - first < 3 or len(seen) >= 0.6 * (last - first)


def parse(markup):
    """The parts of one case: [{"type", "author", "first_page", "text", "notes": [{"label", "page", "text"}]}]."""
    ends = re.search(r'data-firstpage="(\d+)[^>]*data-lastpage="(\d+)', markup)
    if ends:
        start, stop = map(int, ends.groups())
        stop = stop if stop >= start else 10**9  # a few volumes give the last page as 0
    p = _Opinion(start, stop) if ends else _Opinion()
    p.feed(markup)
    p.close()
    page, out = start if ends else None, []
    if ends and not _numbered(p.parts, start, stop):
        page = None
        for part in p.parts:
            part["text"] = [t for t in part["text"] if not t.startswith(PAGE)]
            for n in part["notes"]:
                n["page"] = None
    for part in p.parts:
        text = _tidy(part["text"])
        notes = [{"label": n["label"], "page": n["page"] or page, "text": _tidy(n["text"])} for n in part["notes"]]
        out.append({"type": part["type"], "author": " ".join(part["author"].split())[:120], "first_page": page,
                    "text": text, "notes": [n for n in notes if n["text"]]})
        for m in re.finditer(f"{PAGE}(\\d+){END}", text):
            page = int(m.group(1))
    return [x for x in out if x["text"]]


@lru_cache(maxsize=1)
def reporters():
    """Reporter prefix ("F3d") -> what is needed to read its volumes from CAP."""
    rows = json.loads((Path(__file__).resolve().parents[1] / "data" / "reporters_all.json").read_text(encoding="utf-8"))
    return {r["prefix"]: {"slug": r["slug"], "abbr": r["eyecite"], "prefix": r["prefix"], "min_words": 300 if r["slug"] == "us" else 0}
            for r in rows if r["parsed"] and r["eyecite"] and not r.get("ambiguous")}


def volume(key):
    """Download one volume (key such as "F3d:925") and yield (case id, source link, parts)."""
    prefix, _, number = key.partition(":")
    spec = reporters().get(prefix)
    if not spec or not number.isdigit():
        raise LookupError(f"The Caselaw Access Project has no reporter Redline knows as {prefix}.")
    data, status = _get(f"{BASE}/{spec['slug']}/{number}.zip")
    if data is None:
        raise LookupError(f"The Caselaw Access Project has no text for volume {number} of {spec['abbr']} ({status}). "
                          "Its volumes end between 2014 and 2020.")
    with zipfile.ZipFile(io.BytesIO(data)) as z, tempfile.TemporaryDirectory() as tmp:
        meta = z.read("metadata/CasesMetadata.json")
        (Path(tmp) / f"{number}.json").write_bytes(meta)
        _, cases, _ = _parse_volume(int(number), [Path(tmp) / f"{number}.json"], spec)  # the ids the store uses
        files = {r["id"]: r["file_name"] for r in json.loads(meta)}
        for cap_id, case in cases:
            try:
                markup = z.read(f"html/{files[cap_id]}.html").decode("utf-8")
            except KeyError:
                continue
            yield case["id"], f"{BASE}/{spec['slug']}/{number}/html/{files[cap_id]}.html", parse(markup)


def _open(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(shelf.SCHEMA)
    return db


def _put(db, case_id, source, parts):
    text = json.dumps(parts, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    db.execute("INSERT OR REPLACE INTO opinions VALUES (?, ?, ?, ?)",
               (case_id, source, hashlib.sha256(text.encode("utf-8")).hexdigest(), shelf.pack(parts)))


def add(keys, path=None, say=print):
    """Add whole volumes to local.sqlite. Returns the number that could not be added."""
    failed, have = 0, shelf.Shelf()
    with closing(_open(path or shelf.directory() / "local.sqlite")) as db:
        for key in keys:
            if have.has_volume(key):
                say(f"{key}: already here")
                continue
            try:
                n = 0
                with db:  # a volume is added whole or not at all
                    for case_id, source, parts in volume(key):
                        if parts:
                            _put(db, case_id, source, parts)
                            n += 1
                    db.execute("INSERT OR REPLACE INTO volumes VALUES (?, ?, ?)", (key, n, date.today().isoformat()))
                say(f"{key}: {n} opinions added")
            except (LookupError, zipfile.BadZipFile) as e:
                failed += 1
                say(f"{key}: {e}")
    return failed


def build_core(out=None, limit=CORE_CASES, workers=6):
    """The committed file: the text of the Supreme Court cases that courts cite most."""
    from redline.store import Store
    rows = Store().query("SELECT c.id AS id FROM cases c JOIN volumes v ON v.key = c.volume LEFT JOIN cited t ON t.n = c.n "
                         "WHERE v.reporter = 'U.S.' AND v.vol <= 572 ORDER BY coalesce(t.times, 0) DESC, c.id LIMIT :n", {"n": limit})
    wanted = {r["id"] for r in rows}
    keys = sorted({i.rsplit(":", 1)[0] for i in wanted}, key=lambda k: int(k.split(":")[1]))
    out = out or shelf.directory() / "core.sqlite"
    out.unlink(missing_ok=True)
    seen, n = Counter(), 0
    with closing(_open(out)) as db, ThreadPoolExecutor(workers) as pool, db:
        for found in pool.map(lambda k: [x for x in volume(k) if x[0] in wanted], keys):
            for case_id, source, parts in found:
                _put(db, case_id, source, parts)
                n += 1
                seen.update({w for p in parts for w in re.findall(r"[a-z]+", p["text"].lower())})
        db.executemany("INSERT INTO words VALUES (?, ?)", sorted((w, c) for w, c in seen.items() if c > 1))
    with closing(sqlite3.connect(out)) as db:
        db.execute("VACUUM")
    print(f"{out}: {n:,} of {len(wanted):,} cases, {out.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("core",))
    ap.add_argument("--limit", type=int, default=CORE_CASES)
    a = ap.parse_args()
    sys.exit(build_core(limit=a.limit))
