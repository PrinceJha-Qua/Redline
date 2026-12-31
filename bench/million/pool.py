"""Runs Redline's real `check()` over many jobs at once.

Each worker opens the store itself: it is one file, read from disk as needed. Courts cite the same cases over and over, so a
worker keeps the answers the store has given it.

Each job writes one file. A run that is stopped starts again where it left off.
"""
import functools
import gzip
import json
import multiprocessing as mp
import os
import queue
import random
import re
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ENGINE = Path(os.getenv("REDLINE_ENGINE") or ROOT)  # a checkout of the Redline under test, when it is not this one
sys.path.insert(0, str(ENGINE))
import redline  # noqa: E402
from redline.store import Store  # noqa: E402  (now, so that no later import can find another copy)
STORE = Path(os.getenv("REDLINE_BENCH_STORE") or ROOT / "data" / "redline-us-all.sqlite")
SCRATCH = ROOT / "data" / "scratch" / "million"


AUDIT = 50


class Remembering(Store):
    """A store that keeps the answers it has given: it is read-only, so an answer never goes stale."""

    def __init__(self, path, limit=250_000):
        super().__init__(path)
        self.limit, self.seen = limit, {}

    def query(self, query, params=None):
        key = (query, tuple(sorted(params.items())) if params else None)
        if key not in self.seen:
            if len(self.seen) >= self.limit:
                self.seen.clear()
            self.seen[key] = super().query(query, params)
        return [dict(r) for r in self.seen[key]]


def _quick_syllables():
    """The engine's `citations._syllables` builds a regular expression for every run of words in a party, half the running
    time. The expression can only match when the first letters of the run are all in the word and it starts with the first,
    so other runs are skipped. One call in 50 is also answered by the engine's own function; a difference stops the job."""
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


def _quick_slips():
    """`verify._mistyped` looks at some 100 places one digit away and asks two things of each case there, the slow one first: nine
    tenths of the time a fake takes. Both must hold, so the order cannot change the answer. This asks the quick one first. One
    call in 50 is also answered by the engine's own function; a difference stops the job."""
    import inspect

    from redline import verify
    own = getattr(verify, "_mistyped", None)
    slow, fast = "not any(_agree(x, _names(c), common) for x in _readings(cite))", 're.search(r"\\sv\\.?\\s", name) and not same_parties(name, c["name"])'
    source = inspect.getsource(own) if own else ""
    if f"{slow} or {fast}" not in source:
        return
    exec(source.replace(f"{slow} or {fast}", f"({fast}) or {slow}").replace("def _mistyped", "def _mistyped_quick"), vars(verify))
    quick, rng = verify._mistyped_quick, random.Random(3)

    def both(store, cite):
        answer = quick(store, cite)
        if rng.randrange(AUDIT) == 0 and own(store, cite) != answer:
            raise AssertionError(f"quick _mistyped differs from the engine: {cite['text']} {cite['name']}")
        return answer
    verify._mistyped = both


def _remember_words():
    """The engine reads the same case names over and over. These functions depend on their words alone, so an answer is kept."""
    from redline import agent, citations, verify
    if hasattr(citations._fold, "cache_info"):
        return  # the engine does so itself since c2664f7
    for name in ("_fold", "_same_word", "_spelled_out", "_letters", "_agency_acronym", "_strip_leading_junk", "_strip_court_tail"):
        if own := getattr(citations, name, None):
            kept = functools.lru_cache(maxsize=400_000)(own)
            for module in (citations, verify, agent):
                if getattr(module, name, None) is own:
                    setattr(module, name, kept)
    own = citations.name_tokens
    kept = functools.lru_cache(maxsize=400_000)(lambda text: tuple(own(text)))
    for module in (citations, verify, agent):
        if getattr(module, "name_tokens", None) is own:
            module.name_tokens = lambda text: list(kept(text))


def _worker(path, jobs, done, fn, out):
    import eyecite.helpers
    _quick_syllables()
    _quick_slips()
    _remember_words()
    re._MAXCACHE = re._MAXCACHE2 = 100_000  # Python keeps 512 compiled patterns; eyecite builds more than that and compiles them again
    eyecite.helpers.get_court_by_paren = functools.lru_cache(maxsize=None)(eyecite.helpers.get_court_by_paren)
    store = Remembering(path)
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
    jobs_q, done_q = ctx.Queue(1), ctx.Queue()
    procs = [ctx.Process(target=_worker, args=(store, jobs_q, done_q, fn, out), daemon=True) for _ in range(workers)]
    for p in procs:
        p.start()
    started, counted = time.time(), [0, 0]

    def feed():
        for j in todo:
            if time.time() - started > minutes * 60:
                break
            jobs_q.put(j)
        for _ in procs:
            jobs_q.put(None)

    threading.Thread(target=feed, daemon=True).start()
    while any(p.is_alive() for p in procs) or not done_q.empty():
        try:
            job, n, problem = done_q.get(timeout=1)
        except queue.Empty:
            continue
        if n is None:
            print("FAILED", job, problem, flush=True)
        else:
            counted[0] += 1
            counted[1] += n
    s = time.time() - started
    left = len([j for j in jobs if not (out / f"{j}.json.gz").exists()])
    print(f"{name}: {counted[0]} jobs, {counted[1]:,} citations in {s:.0f}s ({counted[1] / max(s, 1):.0f}/s), {left} left", flush=True)
    return left == 0


def results(name):
    for p in sorted((SCRATCH / name).glob("*.json.gz")):
        with gzip.open(p, "rt", encoding="utf-8") as f:
            yield p.name[:-8], json.load(f)
