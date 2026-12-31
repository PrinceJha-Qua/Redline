"""Run both tracks, one store, until done. Stop it at any time and start it again: finished parts are kept.

    python bench/million/run.py [--minutes 600] [--workers 5]
    REDLINE_ENGINE=../redline-new python bench/million/run.py --seed 20261230 --name second-run    # a later engine, fresh sample
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import planted  # noqa: E402
import pool  # noqa: E402
import real  # noqa: E402


def job(store, name):
    return real.check_volume(store, name) if name.count("~") == 1 else planted.job(store, name)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=float, default=600)
    ap.add_argument("--workers", type=int, default=5)
    ap.add_argument("--store", type=Path, default=pool.STORE)
    ap.add_argument("--name", default="first-run", help="where the results go: data/scratch/million/<name>")
    ap.add_argument("--seed", type=int, default=real.SEED, help="another seed draws a fresh sample")
    a = ap.parse_args()
    planted._seed = a.seed
    real._tuned = real.tuned()
    volumes, fakes = real.draw(a.seed), planted.jobs()
    order = []  # mixed, in proportion, so any part of the run says something about both tracks
    while volumes or fakes:
        order += [volumes.pop(0)] if volumes else []
        order += [fakes.pop(0) for _ in range(min(len(fakes), 3))]
    ok = pool.run(a.name, order, job, workers=a.workers, store=a.store, minutes=a.minutes)
    sys.exit(0 if ok else 1)
