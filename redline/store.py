"""Open a Redline store read-only and run queries on it.

A store is one SQLite file (ingest/store_file.py writes it and lists its tables). It is read from disk as needed, so checking
a brief against all 6.7 million cases takes little memory. The tables are plain SQL: `redline query "SELECT ..."` or the
sqlite3 command reruns any query behind a verdict.

`hypothetical` runs a function against a copy of the store in memory. A what-if ("overrule this case, then check the brief")
writes to the copy, uses the production code, and throws the copy away.
"""
import contextlib
import contextvars
import functools
import hashlib
import json
import lzma
import os
import shutil
import sqlite3
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STORE = ROOT / "data" / "redline-us.sqlite"  # unpacked from the .xz beside it, which is in git, on first use
EVERY_CASE = ROOT / "data" / "redline-us-all.sqlite"

sqlite3.register_converter("FLAG", lambda b: b != b"0")
sqlite3.register_converter("LIST", json.loads)

# The list that `recording` fills, for the thread or task that opened it.
_LOG = contextvars.ContextVar("redline_query_log", default=None)


@contextlib.contextmanager
def recording():
    """Collect every parameterised query run in this context as (sql, params, rows).

    Queries without parameters read the store's own metadata, which Redline caches after the first
    call; they are left out so a recording is the same on the first check and the thousandth.
    """
    log = []
    token = _LOG.set(log)
    try:
        yield log
    finally:
        _LOG.reset(token)


def is_recording():
    """Whether queries are being collected: an answer from a cache would then hide the query behind it."""
    return _LOG.get() is not None


def log_query(query, params, rows):
    """Note a parameterised lookup for `recording`, whichever file answered it."""
    log = _LOG.get()
    if log is not None and params:
        log.append((query, params, rows))


def store_path():
    return Path(os.getenv("REDLINE_STORE") or DEFAULT_STORE)


def research_store_path():
    """The store for find_authority, related and what-if: the one that gives verdicts, unless that is the store of every case, which
    is too large to copy for a what-if, or REDLINE_RESEARCH_STORE names another."""
    own = store_path()
    return Path(os.getenv("REDLINE_RESEARCH_STORE") or (DEFAULT_STORE if own.name == EVERY_CASE.name else own))


def _unpacked(path):
    """`path`, unpacked from `path`.xz if that is newer or the only one there. A folder that cannot be written to gets its copy in
    the temporary folder."""
    packed = path.with_name(path.name + ".xz")
    if not packed.exists() or path.exists() and path.stat().st_mtime >= packed.stat().st_mtime:
        return path
    if not os.access(path.parent, os.W_OK):
        s = packed.stat()
        path = Path(tempfile.gettempdir()) / f"redline-{os.getuid() if hasattr(os, 'getuid') else 0}-{s.st_size}-{int(s.st_mtime)}.sqlite"
        if path.exists():
            return path
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name, delete=False) as out:
        with lzma.open(packed) as f:
            shutil.copyfileobj(f, out, 1 << 20)
    os.replace(out.name, path)  # two processes may unpack at once: each puts a whole file in place
    return path


class Store:
    def __init__(self, path=None):
        self.path = Path(path) if path else store_path()
        file = _unpacked(self.path)
        if not file.is_file():
            old = " It is a folder: an older Relate store, which Redline no longer reads." if file.is_dir() else ""
            raise FileNotFoundError(f"No Redline store at {self.path}.{old} Run `make data` to build it.")
        self._file, self._fingerprint = file, None
        self._local, self._copying = threading.local(), threading.Lock()
        self.meta  # a file that is no store fails here, not in the middle of a brief

    def _open(self, uri):
        db = sqlite3.connect(uri, uri=True, detect_types=sqlite3.PARSE_DECLTYPES)
        db.row_factory = sqlite3.Row
        db.create_function("lower", 1, lambda s: s.lower() if s else s, deterministic=True)  # SQLite's own knows only A to Z
        return db

    @property
    def _db(self):
        db = getattr(self._local, "db", None)
        if db is None:
            db = self._local.db = self._open(f"{self._file.resolve().as_uri()}?mode=ro&immutable=1")
        return db

    @functools.cached_property
    def meta(self):
        """What the store says of itself: pack, built, cases, sources, common_words."""
        try:
            return {k: json.loads(v) for k, v in self._db.execute("SELECT name, value FROM meta")}
        except sqlite3.DatabaseError as e:
            raise ValueError(f"{self.path} is not a Redline store: {e}") from None

    def query(self, query, params=None):
        rows = [dict(r) for r in self._db.execute(query, params or {})]
        log_query(query, params, rows)
        return rows

    def fingerprint(self):
        """SHA-256 of the file: two stores with one fingerprint hold the same bytes."""
        if self._fingerprint is None:
            with open(self._file, "rb") as f:
                self._fingerprint = hashlib.file_digest(f, "sha256").hexdigest()
        return self._fingerprint

    def hypothetical(self, writes, fn):
        """Apply `writes` (a list of (sql, params)) to a copy in memory, return fn() run against the copy, and drop it."""
        with self._copying:  # one copy at a time: it is as large as the file
            own, copy = self._db, self._open("file::memory:")
            try:
                own.backup(copy)
                for q, p in writes:
                    copy.execute(q, p)
                self._local.db = copy
                return fn()
            finally:
                self._local.db = own
                copy.close()

    def close(self):
        db = getattr(self._local, "db", None)
        if db is not None:
            db.close()
            self._local.db = None
