"""The same answers as the graph, from one SQLite file: what checking a brief needs, and no more.

The all-cases graph takes 6 GB of memory, because Relate keeps it all there. Checking a brief asks it about a dozen kinds of
question, each about one volume or one case, so a file on disk can answer them with almost no memory. ingest/lookup.py
writes that file from the graph, and bench/sqlite_store.py compares the two, answer by answer.

A question is still the graph's: `query` takes the Cypher text and gives the rows the graph gives for it, so a proof record
names the same steps whichever answered. Anything else (find_authority, related, what-if, your own Cypher) needs a graph.
Set REDLINE_STORE to the .sqlite file to use it.
"""
import hashlib
import json
import re
import sqlite3
import threading
import zlib
from functools import lru_cache
from pathlib import Path

from . import agent, service, status, verify as v
from .store import log_query

LISTS = ("starts", "ends", "ids", "names", "titles", "courts", "years", "dates", "clusters", "attested", "sure")
SLOT = 1 << 16  # a case's row in the name index: its volume's number times SLOT, plus its place in the volume
MATCHES = 5000  # names looked at for one search, at most: the best known first


def _flat(query):
    """A query on one line, as an answer's evidence and a proof record write it."""
    return " ".join(query.split())


class LookupStore:
    """Answers the questions of a brief check. It knows each one by its text and refuses all others."""

    def __init__(self, path):
        self.path = Path(path)
        if not self.path.exists():
            raise FileNotFoundError(f"No lookup file at {self.path}. Run `make lookup` to build it.")
        self._local = threading.local()
        self._fingerprint = None
        # one volume answers several questions about one citation, and briefs cite a few volumes again and again
        self._volume = lru_cache(maxsize=64)(self._read_volume)
        beside = {v._BESIDE_HYBRID.format(op=op, order=order, columns=v._CASE_COLUMNS): self._beside(op) for op, order in (("<", "DESC"), (">", "ASC"))}
        answers = {
            v._VOLUME: self.volume, v._SPANS["hybrid"]: self.spans, v._AT_PAGE_HYBRID: self.at_page, v._BY_ID: self.case, v._BY_ID_HYBRID: self.case_in_volume,
            v._PARALLEL: self.parallel, v._NAMED_IN_VOLUME_PAGES_HYBRID: self.named_pages, v._NAMED_IN_VOLUME_HYBRID: self.named, **beside,
            status._OVERRULED_BY: self.overruled_by, status.STANDS_ON: self.stands_on,
            service._CASE_NODE: self.case_node, service._CASE_HYBRID: self.case_page, service._OVERRULES: self.overrules,
            service._HYBRID_SEARCH: self.search, agent._VOLUME_BY_NAME: self.by_name}
        self._answers = {_flat(q): answer for q, answer in answers.items()}

    @property
    def _db(self):
        db = getattr(self._local, "db", None)
        if db is None:
            db = self._local.db = sqlite3.connect(f"{self.path.resolve().as_uri()}?mode=ro&immutable=1", uri=True)
        return db

    def query(self, query, params=None):
        flat = _flat(query)
        if flat in self._answers:
            rows = self._answers[flat](**(params or {}))
        else:  # a question about the store itself, answered when the file was made
            kept = None if params else self._db.execute("SELECT rows FROM meta WHERE query = ?", (flat,)).fetchone()
            if not kept:
                raise ValueError("This is a lookup file for checking briefs. It cannot run other queries: set REDLINE_STORE or "
                                 "REDLINE_RESEARCH_STORE to a Relate store for that.")
            rows = json.loads(kept[0])
        log_query(query, params, rows)
        return rows

    def hypothetical(self, writes, fn):
        raise ValueError("What-if needs a Relate store. Set REDLINE_RESEARCH_STORE to one.")

    def fingerprint(self):
        """SHA-256 of the file: two copies with one fingerprint hold the same bytes."""
        if self._fingerprint is None:
            with open(self.path, "rb") as f:
                self._fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
        return self._fingerprint

    def close(self):
        db = getattr(self._local, "db", None)
        if db is not None:
            db.close()
            self._local.db = None

    # ---- volumes

    def _read_volume(self, key):
        r = self._db.execute("SELECT about, cases FROM volumes WHERE key = ?", (key,)).fetchone()
        return (json.loads(r[0]), json.loads(zlib.decompress(r[1]))) if r else ({}, {})

    @staticmethod
    def _listed(about, x, i):
        def at(k):
            return x[k][i] if x.get(k) else None
        cluster = at("clusters")
        return {"id": at("ids"), "name": at("names"), "title": at("titles") or None, "cite": f"{about['vol']} {about['reporter']} {x['starts'][i]}",
                "court": at("courts"), "year": at("years"), "first_page": x["starts"][i], "last_page": x["ends"][i], "stub": None,
                "cluster": cluster if cluster and cluster > 0 else None, "attested": at("attested") if cluster == 0 else None, "sure_last": at("sure")}

    def volume(self, key):
        a = self._volume(key)[0]
        return [{k: a.get(k) for k in ("last_page", "cases", "order_pages", "cited_starts", "complete", "proves", "audit_ok", "open_ended")}] if a else []

    def spans(self, key):
        x = self._volume(key)[1]
        return [{"a": a, "b": b} for a, b in zip(x.get("starts") or [], x.get("ends") or [])]

    def at_page(self, key, page):
        a, x = self._volume(key)
        found = [self._listed(a, x, i) for i, (s, e) in enumerate(zip(x.get("starts") or [], x.get("ends") or [])) if s <= page <= e]
        return sorted(sorted(found, key=lambda r: r["id"]), key=lambda r: -r["first_page"])

    def _beside(self, op):
        def answer(key, page):
            a, x = self._volume(key)
            starts = [s for s in x.get("starts") or [] if (s < page if op == "<" else s > page)]
            if not starts:
                return []
            at = max(starts) if op == "<" else min(starts)
            row = min((self._listed(a, x, i) for i, s in enumerate(x["starts"]) if s == at), key=lambda r: r["id"])
            return [{k: y for k, y in row.items() if k not in ("title", "stub")}]
        return answer

    def named_pages(self, key, word, limit=10, fields=("name", "title", "cite", "first_page", "last_page")):
        a, x = self._volume(key)
        found = [self._listed(a, x, i) for i, n in enumerate(x.get("names") or []) if word in (n or "").lower()]
        return [{k: r[k] for k in fields} for r in sorted(found, key=lambda r: (r["first_page"], r["name"]))[:limit]]

    def named(self, key, word):
        return self.named_pages(key, word, 3, ("name", "cite"))

    def case_in_volume(self, vkey, id):
        a, x = self._volume(vkey)
        return [self._listed(a, x, i) for i, c in enumerate(x.get("ids") or []) if c == id]

    def case_page(self, vkey, id):
        a, x = self._volume(vkey)
        out = []
        for i, c in enumerate(x.get("ids") or []):
            if c == id:
                r = self._listed(a, x, i)
                out.append({"id": r["id"], "name": r["name"], "title": x["titles"][i] if x.get("titles") else None, "cite": r["cite"], "court": r["court"], "year": r["year"],
                            "date": x["dates"][i] if x.get("dates") else None, "first_page": r["first_page"], "last_page": r["last_page"],
                            "court_name": self._court(r["court"])})
        return out

    def _court(self, id):
        r = self._db.execute("SELECT name FROM courts WHERE id = ?", (id,)).fetchone()
        return r[0] if r else None

    # ---- cases with a node of their own: the Supreme Court's, and those a later case touches

    def _node(self, id):
        r = self._db.execute("SELECT row FROM cases WHERE id = ?", (id,)).fetchone()
        return json.loads(r[0]) if r else None

    def case(self, id):
        r = self._node(id)
        return [{k: r.get(k) for k in ("id", "name", "title", "cite", "court", "year", "first_page", "last_page", "stub")}] if r else []

    def case_node(self, id):
        r = self._node(id)
        return [{"case": r, "court_name": self._court(r.get("court"))}] if r else []

    def parallel(self, text):
        return [self.case(c)[0] for (c,) in self._db.execute('SELECT "case" FROM citations WHERE text = ? ORDER BY rowid', (text,))]

    def overruled_by(self, id):
        rows = [{**{k: self._node(o).get(k) for k in ("id", "name", "cite", "year")}, "partial": p if p is None else bool(p), "topic": t}
                for o, p, t in self._db.execute("SELECT new, partial, topic FROM overrules WHERE old = ? ORDER BY rowid", (id,))]
        return sorted(rows, key=lambda r: r["year"])

    def overrules(self, id):
        return [{**{k: self._node(o).get(k) for k in ("id", "name", "cite", "year")}, "partial": p if p is None else bool(p)}
                for o, p in self._db.execute("SELECT old, partial FROM overrules WHERE new = ? ORDER BY rowid", (id,))]

    def stands_on(self, id):
        r = self._db.execute("SELECT rows FROM stands WHERE id = ?", (id,)).fetchone()
        return json.loads(r[0]) if r else []

    # ---- names

    def _names(self, match, keep):
        """The cases whose names match, best known first. The graph looks in the 300 likeliest volumes; this looks in all."""
        rows = []
        for (at,) in self._db.execute("SELECT names.rowid FROM names LEFT JOIN known ON known.at = names.rowid WHERE names MATCH ? ORDER BY known.cited_by DESC LIMIT ?", (match, MATCHES)).fetchall():
            key = self._db.execute("SELECT key FROM volumes WHERE n = ?", (at // SLOT,)).fetchone()[0]
            a, x = self._volume(key)
            i = at % SLOT
            if keep((x["names"][i] or "").lower()):
                r = self._listed(a, x, i)
                node = self._node(r["id"]) or {}
                rows.append({**{k: r[k] for k in ("id", "name", "cite", "court", "year")}, "status": node.get("status"), "cited_by": node.get("cited_by") or 0})
        return sorted(rows, key=lambda r: -r["cited_by"])

    def search(self, q, words, all, limit):
        match = (" AND " if all else " OR ").join(f'"{w}"*' for w in words)
        have = min if all else max
        return [{**r, "score": 1.0} for r in self._names(match, lambda name: have(w in name for w in words))[:limit]]

    def by_name(self, q, prefixes):
        return self._names(" AND ".join(f'"{p}"*' for p in prefixes if re.fullmatch(r"\w+", p)), lambda name: min(p in name for p in prefixes))
