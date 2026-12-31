"""The text of opinions, kept on this machine, so a quotation can be compared with the words the court wrote.

The stores hold where every case is printed, not what it says. The words live beside them in SQLite
files under data/opinions/ (or REDLINE_OPINIONS), one row per case, keyed by the same case id:

    core.sqlite    committed: the Supreme Court cases courts cite most, and how many use each word
    local.sqlite   written by `redline opinions add 925 F.3d`; not in git

Files are opened read-only, and nothing here touches the network. Fetching text is a separate command
(ingest/opinions.py) that downloads whole volumes, never the one case a brief cites.
"""
import bz2
import json
import os
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS opinions (id TEXT PRIMARY KEY, source TEXT NOT NULL, sha256 TEXT NOT NULL, body BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS volumes (key TEXT PRIMARY KEY, opinions INTEGER NOT NULL, added TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS words (word TEXT PRIMARY KEY, cases INTEGER NOT NULL) WITHOUT ROWID;
"""

# Marks inside an opinion's text. They are control characters, so they never collide with a court's words.
PAGE, END, CITE, CITED = "\x01", "\x02", "\x03", "\x04"  # PAGE 555 END ...  CITE 355 U. S. 41 CITED


def directory():
    return Path(os.getenv("REDLINE_OPINIONS") or Path(__file__).resolve().parents[1] / "data" / "opinions")


def pack(parts):
    return bz2.compress(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


class Shelf:
    """Every opinion this machine holds the text of."""

    def __init__(self, path=None):
        self.path = Path(path) if path else directory()

    def _query(self, sql, params=()):
        # Opened per query: the API answers on several threads, and a volume added while the server runs is seen
        # at once. Opening takes microseconds beside unpacking an opinion.
        for f in sorted(self.path.glob("*.sqlite")):
            with closing(sqlite3.connect(f"{f.resolve().as_uri()}?mode=ro", uri=True)) as db:
                yield from db.execute(sql, params)

    def get(self, case_id):
        """{"id", "source", "sha256", "parts"} for one case, or None when its text is not here."""
        for source, sha, body in self._query("SELECT source, sha256, body FROM opinions WHERE id = ?", (case_id,)):
            return {"id": case_id, "source": source, "sha256": sha, "parts": json.loads(bz2.decompress(body))}
        return None

    def quoted(self, case_id):
        """How other opinions quote a case: [(the words, normalized as quotes.normal does, how many opinions)], from court_quotes.db
        (ingest/court_quotes.py). A second reading of an opinion whose copy may be misprinted, or which is not here at all."""
        path = self.path / "court_quotes.db"
        if not path.exists():
            return []
        reporter, volume, page = case_id.split(":")[:3]
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            row = db.execute("SELECT q.body, s.words FROM quoted q, shared s WHERE q.k = ?", (f"{volume} {reporter} {page}",)).fetchone()
        if not row:
            return []
        lines = zlib.decompressobj(-15, row[1]).decompress(row[0]).decode().split("\n") if row[1] else zlib.decompress(row[0], -15).decode().split("\n")
        return [(words, int(n)) for n, *words in (line.split(" ") for line in lines)]

    def word_cases(self, word):
        """How many of the core cases use a word: a scanning error ("tbe") is far rarer than the word it hides."""
        return max((n for n, in self._query("SELECT cases FROM words WHERE word = ?", (word,))), default=0)

    def has_volume(self, key):
        return any(True for _ in self._query("SELECT 1 FROM volumes WHERE key = ?", (key,)))

    def count(self):
        return sum(n for n, in self._query("SELECT count(*) FROM opinions"))
