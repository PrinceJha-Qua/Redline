"""The store as a file: its tables, and the one writer that every build uses.

printed     every case: where it is printed, its name, court and date. Its number n is its row; the cases of a volume have the
            numbers volumes.first_case to volumes.last_case, in page order
volumes     every volume, and whether it can prove a citation fake
cases       (view) the cases of a volume, with the citation and id spelled out: look it up by `volume`
every_case  (view) the same for any case, by n, with the few known by name alone (stub), which are in no volume held here
walked      id -> n for the cases that cite or are cited in this store, and all of the Supreme Court's
cites       case n cites case n, how often (weight), and the court's own words about it
overrules   case n overrules case n
cited       how many cases cite case n
parallels   "93 S.Ct. 705" -> case n
names, said full-text indexes of case names and of the parentheticals

    python -m ingest.store_file      # data/redline-us.sqlite -> data/redline-us.sqlite.xz, the copy that is in git
"""
import json
import lzma
import os
import shutil
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
CREATE TABLE reporters (abbr TEXT PRIMARY KEY, prefix TEXT, name TEXT, first_vol INTEGER, last_vol INTEGER, first_year INTEGER, last_year INTEGER,
    volumes INTEGER, complete FLAG, proves FLAG, source TEXT) WITHOUT ROWID;
CREATE TABLE courts (id TEXT PRIMARY KEY, name TEXT, level TEXT) WITHOUT ROWID;
CREATE TABLE volumes (n INTEGER PRIMARY KEY, key TEXT UNIQUE, reporter TEXT, vol INTEGER, first_page INTEGER, last_page INTEGER, cases INTEGER,
    order_pages LIST, cited_starts LIST, audit_ok FLAG, complete FLAG, proves FLAG, open_ended FLAG, source TEXT, first_case INTEGER, last_case INTEGER);
CREATE TABLE printed (n INTEGER PRIMARY KEY, volume INTEGER, first_page INTEGER, last_page INTEGER, name TEXT, title TEXT, court TEXT, year INTEGER,
    date TEXT, cluster INTEGER, attested INTEGER, sure_last INTEGER, status TEXT, id TEXT, cite TEXT, stub FLAG);
CREATE TABLE walked (id TEXT PRIMARY KEY, n INTEGER) WITHOUT ROWID;
CREATE TABLE cites (n INTEGER PRIMARY KEY, citing INTEGER, cited INTEGER, weight INTEGER, parenthetical TEXT);
CREATE TABLE overrules (n INTEGER PRIMARY KEY, new INTEGER, old INTEGER, partial FLAG, topic TEXT, source TEXT);
CREATE TABLE cited (n INTEGER PRIMARY KEY, times INTEGER);
CREATE TABLE parallels (n INTEGER PRIMARY KEY, text TEXT, printed INTEGER);
CREATE VIRTUAL TABLE names USING fts5(name, content='', detail='none', columnsize=0, prefix='4');
CREATE VIRTUAL TABLE said USING fts5(parenthetical, content='cites', content_rowid='n');
CREATE VIEW cases AS SELECT c.n AS n, v.key AS volume, coalesce(c.id, v.key || ':' || c.first_page) AS id, c.name AS name, c.title AS title,
    coalesce(c.cite, v.vol || ' ' || v.reporter || ' ' || c.first_page) AS cite, c.court AS court, c.year AS year, c.date AS date, c.first_page AS first_page,
    c.last_page AS last_page, c.stub AS stub, c.cluster AS cluster, c.attested AS attested, c.sure_last AS sure_last, c.status AS status
    FROM volumes v CROSS JOIN printed c ON c.n BETWEEN v.first_case AND v.last_case;
CREATE VIEW every_case AS SELECT c.n AS n, v.key AS volume, coalesce(c.id, v.key || ':' || c.first_page) AS id, c.name AS name, c.title AS title,
    coalesce(c.cite, v.vol || ' ' || v.reporter || ' ' || c.first_page) AS cite, c.court AS court, c.year AS year, c.date AS date, c.first_page AS first_page,
    c.last_page AS last_page, c.stub AS stub, c.cluster AS cluster, c.attested AS attested, c.sure_last AS sure_last, c.status AS status
    FROM printed c LEFT JOIN volumes v ON v.n = c.volume;
"""
INDEXES = """
CREATE INDEX citing ON cites (citing, cited);
CREATE INDEX cited_in ON cites (cited);
CREATE INDEX overruled ON overrules (old);
CREATE INDEX overruling ON overrules (new);
CREATE INDEX parallel ON parallels (text);
"""
_VOLUME = ("key", "reporter", "vol", "first_page", "last_page", "cases", "order_pages", "cited_starts", "audit_ok", "complete", "proves", "open_ended", "source")
_CASE = ("first_page", "last_page", "name", "title", "court", "year", "date", "cluster", "attested", "sure_last", "status", "id", "cite", "stub")
_REPORTER = ("abbr", "prefix", "name", "first_vol", "last_vol", "first_year", "last_year", "volumes", "complete", "proves", "source")


def _insert(table, columns):
    return f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({', '.join('?' * len(columns))})"


class Writer:
    """Writes a store beside `out` and puts it in place when it is whole. With `extend`, starts from a copy of that store."""

    def __init__(self, out, extend=None):
        self.out = Path(out).resolve()
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.work = self.out.with_name(self.out.name + ".part")
        self.work.unlink(missing_ok=True)
        self.db = sqlite3.connect(self.work)
        self.db.execute("PRAGMA page_size = 8192")
        if extend:
            old = sqlite3.connect(f"{Path(extend).resolve().as_uri()}?mode=ro", uri=True)
            old.backup(self.db)
            old.close()
        self.db.executescript("PRAGMA journal_mode = OFF; PRAGMA synchronous = OFF;")
        if not extend:
            self.db.executescript(SCHEMA)
        self.next = self.one("SELECT coalesce(max(n), 0) + 1 FROM printed")

    def one(self, query, params=()):
        r = self.db.execute(query, params).fetchone()
        return r[0] if r else None

    def volume(self, about, cases):
        """Add a volume and its cases, given in page order. Returns the number of the first case."""
        first = self.next
        n = self.db.execute(_insert("volumes", (*_VOLUME, "first_case", "last_case")),
                            [json.dumps(about[k]) if k in ("order_pages", "cited_starts") else about.get(k) for k in _VOLUME] + [first, first + len(cases) - 1]).lastrowid
        rows = []
        for c in cases:
            c = dict(c)
            if c.get("id") == f"{about['key']}:{c['first_page']}":
                c["id"] = None
            rows.append((self.next, n, *(c.get(k) or None if k == "title" else c.get(k) for k in _CASE)))
            self.next += 1
        self.db.executemany(_insert("printed", ("n", "volume", *_CASE)), rows)
        self.db.executemany("INSERT INTO names (rowid, name) VALUES (?, ?)", ((r[0], r[4] or "") for r in rows))
        return first

    def stub(self, c):
        """A case known by its name and citation alone: an overruling newer than the data."""
        n, self.next = self.next, self.next + 1
        self.db.execute(_insert("printed", ("n", *_CASE)), (n, *({**c, "stub": True}.get(k) for k in _CASE)))
        self.walk(c["id"], n)
        return n

    def replace_stub(self, case_id, n):
        """The case itself is here now, under number n."""
        old = self.one("SELECT w.n FROM walked w JOIN printed c ON c.n = w.n WHERE w.id = ? AND c.stub", (case_id,))
        if old:
            self.db.execute("UPDATE printed SET status = (SELECT status FROM printed WHERE n = ?) WHERE n = ?", (old, n))
            for table, column in (("overrules", "new"), ("overrules", "old"), ("cites", "citing"), ("cites", "cited"), ("walked", "n"), ("parallels", "printed")):
                self.db.execute(f"UPDATE {table} SET {column} = ? WHERE {column} = ?", (n, old))
            self.db.execute("DELETE FROM cited WHERE n = ?", (old,))
            self.db.execute("DELETE FROM printed WHERE n = ?", (old,))

    def walk(self, case_id, n):
        self.db.execute("INSERT OR IGNORE INTO walked VALUES (?, ?)", (case_id, n))

    def cites(self, rows):
        """(citing n, cited n, weight, parenthetical or None)"""
        self.db.executemany("INSERT INTO cites (citing, cited, weight, parenthetical) VALUES (?, ?, ?, ?)", rows)

    def overrules(self, new, old, partial, topic, source):
        self.db.execute("INSERT INTO overrules (new, old, partial, topic, source) VALUES (?, ?, ?, ?, ?)", (new, old, partial, topic, source))

    def cited(self, counts):
        self.db.executemany("INSERT OR REPLACE INTO cited VALUES (?, ?)", counts)

    def parallels(self, rows):
        self.db.executemany("INSERT INTO parallels (text, printed) VALUES (?, ?)", rows)

    def reporter(self, row):
        self.db.execute(_insert("reporters", _REPORTER).replace("INSERT", "INSERT OR REPLACE"), [row.get(k) for k in _REPORTER])

    def courts(self, rows):
        self.db.executemany("INSERT OR IGNORE INTO courts VALUES (?, ?, ?)", rows)

    def finish(self, meta):
        self.db.executemany("INSERT OR REPLACE INTO meta VALUES (?, ?)", ((k, json.dumps(v)) for k, v in sorted(meta.items())))
        self.db.executescript(INDEXES.replace("CREATE INDEX", "CREATE INDEX IF NOT EXISTS"))
        self.db.execute("INSERT INTO said (said) VALUES ('delete-all')")
        self.db.execute("INSERT INTO said (rowid, parenthetical) SELECT n, parenthetical FROM cites WHERE parenthetical IS NOT NULL")
        for index in ("names", "said"):
            self.db.execute(f"INSERT INTO {index} ({index}) VALUES ('optimize')")
        self.db.commit()
        self.db.execute("VACUUM")
        self.db.close()
        self.work.replace(self.out)
        return self.out.stat().st_size / 1e6


def pack(path):
    """Compress a store for git. Redline unpacks it on first use (redline/store.py)."""
    path = Path(path)
    packed = path.with_name(path.name + ".xz")
    with open(path, "rb") as f, lzma.open(packed, "wb", preset=9) as out:
        shutil.copyfileobj(f, out, 1 << 20)
    made = path.stat().st_mtime
    os.utime(packed, (made, made))  # as old as the store, which therefore needs no unpacking here
    return packed


if __name__ == "__main__":
    done = pack(Path(__file__).resolve().parents[1] / "data" / "redline-us.sqlite")
    print(f"{done}: {done.stat().st_size / 1e6:.1f} MB")
