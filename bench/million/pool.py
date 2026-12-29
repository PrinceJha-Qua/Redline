"""One copy of the store, shared by every worker.

The all-cases store takes about 6 GB of memory, so a machine that could hold two copies can only run two checks at
once. Here one process opens the store and answers queries; the workers run Redline's real `check()` and send it their
queries. Nothing about a verdict changes: the workers call the same code with the same Cypher, and only remember
answers they have already been given (the store is read-only, so an answer never goes stale).

Each job writes one file. A run that is stopped starts again where it left off.
"""
import functools
import gzip
import json
import multiprocessing as mp
import sys
import time
from multiprocessing.connection import wait
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
STORE = ROOT / "data" / "packs" / "redline-us-all-hybrid"
SCRATCH = ROOT / "data" / "scratch" / "million"


class SharedStore:
    """What redline.verify needs of a store: `query`, answered by the process that holds it."""

    def __init__(self, conn, limit=250_000):
        self.conn, self.limit, self.seen = conn, limit, {}

    def query(self, cypher, params=None):
        key = (cypher, tuple(sorted(params.items())) if params else None)
        if key not in self.seen:
            self.conn.send((cypher, params))
            answer = self.conn.recv()
            if isinstance(answer, Exception):
                raise answer
            if len(self.seen) >= self.limit:
                self.seen.clear()
            self.seen[key] = answer
        return self.seen[key]


def _worker(conn, jobs, done, fn, out):
    import eyecite.helpers
    eyecite.helpers.get_court_by_paren = functools.lru_cache(maxsize=None)(eyecite.helpers.get_court_by_paren)
    store = SharedStore(conn)
    while (job := jobs.get()) is not None:
        t = time.time()
        try:
            result = fn(store, job)
        except Exception as e:  # reported and retried on the next run, never counted
            done.put((job, None, repr(e)))
            continue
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
    print(f"{name}: {len(jobs)} jobs, {len(todo)} to do", flush=True)
    if not todo:
        return True
    ctx = mp.get_context("fork")
    jobs_q, done_q, conns, procs = ctx.Queue(1), ctx.Queue(), [], []
    for _ in range(workers):
        mine, theirs = ctx.Pipe()
        p = ctx.Process(target=_worker, args=(theirs, jobs_q, done_q, fn, out), daemon=True)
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
    from redline.store import Store
    real = Store(store)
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
                c.send(real.query(cypher, params))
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
