"""Many workers, one job each at a time. With the SQLite lookup file, the default, each worker opens the file itself.

The rest of this page is about the graph store (BENCH_STORE=data/packs/redline-us-all-hybrid): one copy, shared by every worker.

The all-cases store takes about 6 GB of memory, so a machine that could hold two copies can only run two checks at
once. Here one process opens the store and answers queries; the workers run Redline's real `check()` and send it their
queries. The workers call the same code with the same Cypher, and remember answers they have already been given (the
store is read-only, so an answer never goes stale).

Four of Redline's queries read one volume's lists and keep the rows for a page or a word. Asked a million times, that is
most of the running time, so a worker fetches a volume's lists once and keeps the rows itself. One such answer in 50 is
also asked of the store in Redline's own Cypher, and any difference stops the job. The count is in the results.

Each job writes one file. A run that is stopped starts again where it left off.
"""
import functools
import gzip
import json
import multiprocessing as mp
import os
import random
import sys
import time
from multiprocessing.connection import wait
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = Path(os.getenv("REDLINE_ENGINE") or ROOT)  # a checkout of the Redline under test, when it is not this one
sys.path.insert(0, str(ENGINE))
import redline  # noqa: E402,F401  (now, so that no later import can find another copy)
STORE = Path(os.getenv("BENCH_STORE") or ROOT / "data" / "lookup" / "redline-us-all.sqlite")  # python -m ingest.lookup, once
SCRATCH = ROOT / "data" / "scratch" / "million"


LISTS = "ids names titles courts years starts ends clusters attested sure vol reporter".split()
_WHOLE = "MATCH (v:Volume {key: $key}) RETURN " + ", ".join(f"v.{c} AS {c}" for c in LISTS)
AUDIT = 50


class SharedStore:
    """What redline.verify needs of a store: `query`, answered by the process that holds it."""

    def __init__(self, conn, limit=250_000):
        from redline import verify as v
        self.conn, self.limit, self.seen, self.volumes, self.audited = conn, limit, {}, {}, 0
        self.short = {v._AT_PAGE_HYBRID: self._at_page, v._NAMED_IN_VOLUME_HYBRID: self._named,
                      v._NAMED_IN_VOLUME_PAGES_HYBRID: self._named_pages}
        self.rng = random.Random(1)

    def ask(self, cypher, params=None):
        self.conn.send((cypher, params))
        answer = self.conn.recv()
        if isinstance(answer, Exception):
            raise answer
        return answer

    def query(self, cypher, params=None):
        key = (cypher, tuple(sorted(params.items())) if params else None)
        if key not in self.seen:
            quick = self.short.get(cypher)
            answer = quick(**params) if quick else self.ask(cypher, params)
            if quick and self.rng.randrange(AUDIT) == 0:
                self.audited += 1
                if self.ask(cypher, params) != answer:
                    raise AssertionError(f"shortcut differs from the store: {params}")
            if len(self.seen) >= self.limit:
                self.seen.clear()
            self.seen[key] = answer
        return [dict(r) for r in self.seen[key]]

    def _volume(self, key):
        if key not in self.volumes:
            if len(self.volumes) >= 400:
                self.volumes.pop(next(iter(self.volumes)))
            got = self.ask(_WHOLE, {"key": key})
            rows = []
            if got:
                g = got[0]
                for i in range(len(g["starts"] or [])):
                    rows.append({"id": g["ids"][i], "name": g["names"][i], "title": g["titles"][i] or None,
                                 "cite": f"{g['vol']} {g['reporter']} {g['starts'][i]}", "court": g["courts"][i], "year": g["years"][i],
                                 "first_page": g["starts"][i], "last_page": g["ends"][i], "stub": None,
                                 "cluster": g["clusters"][i] if g["clusters"] and g["clusters"][i] > 0 else None,
                                 "attested": g["attested"][i] if g["clusters"] and g["clusters"][i] == 0 else None,
                                 "sure_last": g["sure"][i] if g["sure"] else None})
            self.volumes[key] = rows
        return self.volumes[key]

    def _at_page(self, key, page):
        rows = [r for r in self._volume(key) if r["first_page"] <= page <= r["last_page"]]
        return sorted(sorted(rows, key=lambda r: r["id"]), key=lambda r: -r["first_page"])

    def _with(self, key, word):
        return sorted((r for r in self._volume(key) if word in r["name"].lower()), key=lambda r: (r["first_page"], r["name"]))

    def _named(self, key, word):
        return [{"name": r["name"], "cite": r["cite"]} for r in self._with(key, word)[:3]]

    def _named_pages(self, key, word):
        return [{k: r[k] for k in ("name", "title", "cite", "first_page", "last_page")} for r in self._with(key, word)[:10]]


class OwnFile:
    """A lookup file (SQLite) takes little memory, so each worker opens it for itself. Answers already given are remembered."""

    def __init__(self, path, limit=250_000):
        from functools import lru_cache

        from redline.lookup import LookupStore
        self.store, self.limit, self.seen, self.audited = LookupStore(path), limit, {}, 0
        self.store._volume = lru_cache(maxsize=400)(self.store._read_volume)

    def query(self, cypher, params=None):
        key = (cypher, tuple(sorted(params.items())) if params else None)
        if key not in self.seen:
            if len(self.seen) >= self.limit:
                self.seen.clear()
            self.seen[key] = self.store.query(cypher, params)
        return [dict(r) for r in self.seen[key]]


def _quick_syllables():
    """The engine's `citations._syllables` builds a regular expression for every run of words in a party, half the running
    time. The expression can only match when the first letters of the run are all in the word and it starts with the first,
    so other runs are skipped. One call in 50 is also answered by the engine's own function; a difference stops the job."""
    import re

    from redline import citations
    own = getattr(citations, "_syllables", None)
    if own is None:
        return
    rng = random.Random(2)

    @functools.lru_cache(maxsize=200_000)
    def quick(word, party):
        if len(word) < 4:
            return False
        letters = set(word)
        starts = [w[0] in letters for w in party]
        spans = (party[i:i + n] for i in range(len(party)) if party[i][0] == word[0] for n in range(3, len(word)) if i + n <= len(party) and all(starts[i:i + n]))
        return any(re.fullmatch("".join(w[0] + "".join(f"{ch}?" for ch in w[1:]) for w in span), word) for span in spans)

    def both(word, party):
        answer = quick(word, tuple(party))
        if rng.randrange(AUDIT) == 0 and own(word, party) != answer:
            raise AssertionError(f"quick _syllables differs from the engine: {word} {party}")
        return answer
    citations._syllables = both


def _worker(conn, jobs, done, fn, out, path=None):
    import eyecite.helpers
    _quick_syllables()
    eyecite.helpers.get_court_by_paren = functools.lru_cache(maxsize=None)(eyecite.helpers.get_court_by_paren)
    store = OwnFile(path) if path else SharedStore(conn)
    while (job := jobs.get()) is not None:
        t = time.time()
        try:
            result = fn(store, job)
        except Exception as e:  # reported and retried on the next run, never counted
            done.put((job, None, repr(e)))
            continue
        result["audited"], store.audited = store.audited, 0
        tmp = out / f"{job}.part"
        with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=4) as f:
            json.dump(result, f, ensure_ascii=False)
        tmp.rename(out / f"{job}.json.gz")
        done.put((job, result.get("n", 0), time.time() - t))
    done.put(None)
    conn.close()


def run(name, jobs, fn, workers=4, store=STORE, minutes=9):
    """Run fn(store, job) for every job without a result yet. Stops handing out work after `minutes`."""
    out = SCRATCH / name
    out.mkdir(parents=True, exist_ok=True)
    todo = [j for j in jobs if not (out / f"{j}.json.gz").exists()]
    print(f"engine: {Path(redline.__file__).parent}")
    print(f"{name}: {len(jobs)} jobs, {len(todo)} to do", flush=True)
    if not todo:
        return True
    ctx = mp.get_context("fork")
    own = Path(store) if str(store).endswith(".sqlite") else None
    jobs_q, done_q, conns, procs = ctx.Queue(1), ctx.Queue(), [], []
    for _ in range(workers):
        mine, theirs = ctx.Pipe()
        p = ctx.Process(target=_worker, args=(theirs, jobs_q, done_q, fn, out, own), daemon=True)
        p.start()
        theirs.close()
        conns.append(mine)
        procs.append(p)
    import threading
    started, failed, counted = time.time(), [], [0, 0]

    def feed():
        for j in todo:
            if time.time() - started > minutes * 60:
                break
            jobs_q.put(j)
        for _ in procs:
            jobs_q.put(None)

    def report():
        ended = 0
        while ended < len(procs):
            m = done_q.get()
            if m is None:
                ended += 1
            elif m[1] is None:
                failed.append(m)
                print("FAILED", m[0], m[2], flush=True)
            else:
                counted[0] += 1
                counted[1] += m[1]
    if own is None:
        import relate
        from redline.store import _plain
        cur = relate.connect(str(store), read_only=True).cursor()  # in this thread: redline.store.Store hands each query to another

    def answer(cypher, params):
        cur.execute(cypher, params or {})
        return [{k: _plain(v) for k, v in dict(r).items()} for r in cur.fetchall()]
    threads = [threading.Thread(target=t, daemon=True) for t in (feed, report)]
    for t in threads:
        t.start()
    while conns:
        for c in wait(conns):
            try:
                cypher, params = c.recv()
            except (EOFError, ConnectionResetError):
                conns.remove(c)
                continue
            try:
                c.send(answer(cypher, params))
            except Exception as e:
                c.send(e)
    threads[1].join(timeout=30)
    s = time.time() - started
    left = len([j for j in jobs if not (out / f"{j}.json.gz").exists()])
    print(f"{name}: {counted[0]} jobs, {counted[1]:,} citations in {s:.0f}s ({counted[1] / max(s, 1):.0f}/s), {left} left", flush=True)
    return left == 0


def results(name):
    for p in sorted((SCRATCH / name).glob("*.json.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            yield p.name[:-8], json.load(f)
