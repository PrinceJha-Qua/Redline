"""Download Caselaw Access Project metadata for whole reporters.

CAP (Harvard Law School Library) publishes one CasesMetadata.json per reporter volume at
static.case.law/<reporter>/<volume>/. Each record carries the case name, court, date, first and
last page, parallel citations, and the citations the opinion makes, already resolved to case ids.

    python -m ingest.fetch_cap us f3d        # resumable; skips volumes already on disk
    python -m ingest.fetch_cap --all         # all 401 CAP reporters from VolumesMetadata.json
"""
import argparse
import gzip
import http.client
import json
import shutil
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BASE = "https://static.case.law"
RAW = Path(__file__).resolve().parents[1] / "data" / "raw" / "cap"
UA = {"User-Agent": "redline-ingest/0.1"}
MIN_FREE_BYTES = 15 * 1024**3  # stop if free disk falls below 15 GiB


def _get(url, tries=4):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r:
                return r.read(), 200
        except urllib.error.HTTPError as e:
            if e.code == 404 or attempt == tries - 1:
                return None, f"HTTP {e.code}"
            time.sleep(1 + attempt)
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, ConnectionError) as e:
            if attempt == tries - 1:
                return None, repr(e)
            time.sleep(1 + attempt)
    return None, "unknown error"


class LowDiskError(RuntimeError):
    pass


def _dir_size(path):
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def fetch_reporter(slug, workers=8, folders=None):
    out = RAW / slug
    out.mkdir(parents=True, exist_ok=True)
    if shutil.disk_usage(out).free < MIN_FREE_BYTES:
        raise LowDiskError(f"Low disk space (< 15 GiB free) before {slug}; stopping.")
    if folders is None:
        vols_file = out / "_volumes.json"
        if not vols_file.exists():
            body, status = _get(f"{BASE}/{slug}/VolumesMetadata.json")
            if body is None:
                print(f"{slug}: failed to fetch VolumesMetadata.json ({status})", flush=True)
                return {"slug": slug, "volumes": 0, "downloaded": 0, "failed": [("_volumes.json", status)], "bytes": 0}
            vols_file.write_bytes(body)
        folders = sorted({v["volume_folder"] for v in json.loads(vols_file.read_text())}, key=lambda f: (len(f), f))
    todo = [f for f in folders if not (out / f"{f}.json.gz").exists() and not (out / f"{f}.json").exists()]
    print(f"{slug}: {len(folders)} volumes, {len(todo)} to download", flush=True)

    def one(folder):
        if shutil.disk_usage(out).free < MIN_FREE_BYTES:
            raise LowDiskError(f"Low disk space (< 15 GiB free) while fetching {slug}; stopping.")
        body, status = _get(f"{BASE}/{slug}/{folder}/CasesMetadata.json")
        if body is None:
            return folder, status
        try:
            json.loads(body)  # refuse to keep a truncated download
        except Exception as e:
            return folder, f"JSONDecodeError: {e}"
        tmp = out / f"{folder}.json.gz.part"
        with gzip.open(tmp, "wb") as gz:
            gz.write(body)
        tmp.rename(out / f"{folder}.json.gz")
        return folder, None

    failed = []
    downloaded = 0
    with ThreadPoolExecutor(workers) as pool:
        for n, (folder, err) in enumerate(pool.map(one, todo), 1):
            if err is not None:
                failed.append((folder, err))
                print(f"  FAILED {slug}/{folder}: {err}", flush=True)
            else:
                downloaded += 1
            if n % 100 == 0:
                print(f"  {slug}: {n}/{len(todo)}", flush=True)
    sz = _dir_size(out)
    print(f"{slug}: done (vols={len(folders)}, new={downloaded}, failed={len(failed)}, size_mb={sz/1e6:.1f})", flush=True)
    return {"slug": slug, "volumes": len(folders), "downloaded": downloaded, "failed": failed, "bytes": sz}


def fetch_all(workers=8):
    RAW.mkdir(parents=True, exist_ok=True)
    all_vols_file = RAW / "_all_volumes.json"
    if not all_vols_file.exists():
        body, status = _get(f"{BASE}/VolumesMetadata.json")
        if body is None:
            raise RuntimeError(f"Failed to download VolumesMetadata.json: {status}")
        all_vols_file.write_bytes(body)
    vols_data = json.loads(all_vols_file.read_text())
    by_slug = defaultdict(list)
    for v in vols_data:
        slug = v.get("reporter_slug")
        folder = v.get("volume_folder")
        if slug and folder:
            by_slug[slug].append(folder)
    slugs = sorted(by_slug)
    print(f"ALL: {len(vols_data)} volume records across {len(slugs)} reporters", flush=True)

    t0 = time.time()
    cum_vols = 0
    total_failed = []
    for idx, slug in enumerate(slugs, 1):
        folders = sorted(set(by_slug[slug]), key=lambda f: (len(f), f))
        try:
            res = fetch_reporter(slug, workers=workers, folders=folders)
        except LowDiskError as e:
            print(f"STOP: {e}", flush=True)
            break
        cum_vols += res["volumes"]
        for folder, err in res["failed"]:
            total_failed.append((slug, folder, err))
        if idx % 50 == 0 or idx == len(slugs):
            total_bytes = _dir_size(RAW)
            free_gb = shutil.disk_usage(RAW).free / 1e9
            elapsed = time.time() - t0
            print(
                f"CHECKPOINT {idx}/{len(slugs)} reporters: volumes={cum_vols:,} "
                f"raw_gb={total_bytes/1e9:.3f} elapsed_s={elapsed:.1f} free_gb={free_gb:.2f} "
                f"failed_total={len(total_failed)}",
                flush=True,
            )


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("reporters", nargs="*", help="Reporter slugs (defaults to us f3d unless --all is given)")
    ap.add_argument("--all", action="store_true", help="Fetch all CAP reporters from VolumesMetadata.json")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()
    if args.all:
        fetch_all(workers=args.workers)
    else:
        for reporter in args.reporters or ["us", "f3d"]:
            fetch_reporter(reporter, workers=args.workers)
