"""Reporter registry across all 401 Caselaw Access Project (CAP) reporters.

    python -m ingest.reporters_all      # builds data/reporters_all.json from CAP metadata + samples

Provides:
- load(): returns every row in data/reporters_all.json
- covered(): returns {eyecite_name: prefix} for parsed, unambiguous reporters
"""
import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

from redline.citations import extract

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw" / "cap"
OUT = ROOT / "data" / "reporters_all.json"

FIXED_PREFIXES = {"us": "US", "f3d": "F3d", "f2d": "F2d"}
# Reporters that may prove a citation FABRICATED. Each passed a false-alarm benchmark on 1,500+ real
# citations to it with 0 Redline errors, every flag confirmed as the court's own typo by how the rest of
# CAP cites that case (bench/results/false_alarms-<prefix>.json; review 2026-12-03, F. Supp. 3d 2026-12-22). Others verify only.
PROVES_SLUGS = {'ad2d', 'f-supp-3d', 'so3d', 'ad', 'ga-app', 'sw2d', 'f-supp-2d', 'us', 'f3d', 'sw3d', 'ad3d'}
# Prefixes that may prove a fake in the volumes added from CourtListener (ingest/extend_store.py). Those page maps
# are a different source, so each needs its own clean run: bench/results/false_alarms_modern.json.
PROVES_MODERN = {"F4th", "F3d", "FSupp3d", "US", "So3d", "SW3d", "Cal5th", "CalApp5th"}

# Disambiguate slugs whose CAP short_name strips to the same alphanumeric string.
PREFIX_OVERRIDES = {
    "mass-app-div-annual": "MassAppDivAnnual",
    "us-ct-cl": "USCtCl",
    "wv-ct-cl": "WVCtCl",
}


def _norm(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _vol_num_key(path):
    stem = path.name.split(".")[0]
    parts = re.findall(r"\d+", stem)
    return (int(parts[0]) if parts else 0, len(stem), stem)


def _vol_files(directory):
    by_name = {}
    if not directory.exists():
        return []
    for p in directory.glob("*.json"):
        if not p.name.startswith("_"):
            by_name[p.name.split(".")[0]] = p
    for p in directory.glob("*.json.gz"):
        if not p.name.startswith("_"):
            by_name.setdefault(p.name.split(".")[0], p)
    return sorted(by_name.values(), key=_vol_num_key)


def _read_json(path):
    if path.suffix == ".gz":
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(path.read_text())


def _make_prefix(slug, short_name):
    if slug in FIXED_PREFIXES:
        return FIXED_PREFIXES[slug]
    if slug in PREFIX_OVERRIDES:
        return PREFIX_OVERRIDES[slug]
    return re.sub(r"[^A-Za-z0-9]", "", short_name)


def _first_case_cite(recs):
    for r in recs:
        cites = r.get("citations") or []
        official = [c["cite"] for c in cites if c.get("type") == "official" and c.get("cite")]
        if official:
            return official[0]
        any_cite = [c["cite"] for c in cites if c.get("cite")]
        if any_cite:
            return any_cite[0]
    return None


def build():
    reps_path = RAW / "_reporters.json"
    all_vols_path = RAW / "_all_volumes.json"
    if not reps_path.exists():
        from ingest.fetch_cap import BASE, _get
        body, status = _get(f"{BASE}/ReportersMetadata.json")
        if body is None:
            raise RuntimeError(f"Failed to download ReportersMetadata.json: {status}")
        reps_path.write_bytes(body)
    reps = json.loads(reps_path.read_text())

    vols_by_slug = defaultdict(set)
    if all_vols_path.exists():
        for v in json.loads(all_vols_path.read_text()):
            if v.get("reporter_slug") and v.get("volume_folder"):
                vols_by_slug[v["reporter_slug"]].add(v["volume_folder"])

    rows = []
    for rep in reps:
        slug = rep["slug"]
        short_name = rep["short_name"]
        prefix = _make_prefix(slug, short_name)
        files = _vol_files(RAW / slug)
        case_count = 0
        candidates = []
        for p in files:
            recs = _read_json(p)
            case_count += len(recs)
            cite = _first_case_cite(recs)
            if not cite:
                continue
            ext = extract(cite)
            if ext and ext[0]["volume"] is not None and ext[0]["page"] is not None:
                candidates.append((cite, ext[0]["reporter"]))
            else:
                candidates.append((cite, None))

        parsed_reps = [r for _, r in candidates if r is not None]
        if not parsed_reps:
            eyecite_name = None
            parsed = False
            samples = [c for c, _ in candidates[:3]]
        else:
            parsed = True
            target_norm = _norm(short_name)
            matching = [r for r in parsed_reps if _norm(r) == target_norm]
            if matching:
                eyecite_name = Counter(matching).most_common(1)[0][0]
            else:
                eyecite_name = Counter(parsed_reps).most_common(1)[0][0]
            samples = [c for c, r in candidates if r == eyecite_name][:3]

        rows.append({
            "slug": slug,
            "short_name": short_name,
            "full_name": rep["full_name"],
            "years": [rep.get("start_year"), rep.get("end_year")],
            "jurisdictions": [j["name"] for j in (rep.get("jurisdictions") or []) if j.get("name")],
            "prefix": prefix,
            "proves": slug in PROVES_SLUGS,
            "eyecite": eyecite_name,
            "parsed": parsed,
            "ambiguous": False,
            "samples": samples,
            "volumes_total": len(vols_by_slug.get(slug, ())) or len(files),
            "volumes_on_disk": len(files),
            "cases_on_disk": case_count,
        })

    # Mark eyecite strings shared by 2+ slugs as ambiguous so covered() excludes them.
    counts = Counter(r["eyecite"] for r in rows if r["parsed"] and r["eyecite"])
    for r in rows:
        if r["eyecite"] and counts[r["eyecite"]] > 1:
            r["ambiguous"] = True

    OUT.write_text(json.dumps(rows, indent=1, ensure_ascii=False))
    return rows


def load():
    return json.loads(OUT.read_text())


def covered():
    """Return {eyecite_name: prefix} for all parsed, unambiguous reporters."""
    return {
        r["eyecite"]: r["prefix"]
        for r in load()
        if r["parsed"] and not r.get("ambiguous") and r["eyecite"]
    }


if __name__ == "__main__":
    rows = build()
    cov = covered()
    ambig = [r for r in rows if r.get("ambiguous")]
    unparsed = [r for r in rows if not r["parsed"]]
    print(f"Reporters: {len(rows)}, covered (unambiguous): {len(cov)}, "
          f"ambiguous: {len(ambig)}, unparsed: {len(unparsed)}")
