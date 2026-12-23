"""The same LePhantomCite excerpts, checked by a language model instead of by Redline.

Each excerpt goes to the model alone (the `claude` CLI, no tools, no MCP, no web), with the question a
lawyer would ask an AI assistant: which of these citations are fabricated or wrong? Its answers are
scored exactly as bench/phantom.py scores Redline's FABRICATED verdicts: a flag is right when the
citation carries an injected error (or a confirmed error in the original brief), and wrong otherwise.

    python bench/phantom_llm.py run   [--model haiku] [--split eval] [--jobs 4]
    python bench/phantom_llm.py score [--model haiku] [--split eval]
                                     -> bench/results/phantom_llm-<model>-<split>.json
Raw answers are kept in bench/results/phantom_llm/<model>-<split>/ so every number can be re-derived.
"""
import argparse
import collections
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

SYSTEM = "You are a careful legal research assistant who checks case citations in US court filings."
ASK = """Check every case citation in the excerpt below from a US federal appellate brief.

List each citation you believe is fabricated or wrong: the case does not exist, or the volume, reporter
or page does not belong to the named case. Do not list a citation only because of a pin cite, a
parenthetical or how the case is described. If every citation looks right, return an empty list.

Reply with JSON only: {{"flagged": [{{"citation": "<the citation exactly as written, e.g. 512 F.3d 1104>", "why": "<at most 15 words>"}}]}}

EXCERPT:
<<<
{text}
>>>"""


def phantom(split):
    argv, sys.argv = sys.argv, [sys.argv[0], split]  # bench/phantom.py reads its split from argv
    try:
        import importlib
        sys.path.insert(0, str(ROOT / "bench"))
        mod = importlib.import_module("phantom")
    finally:
        sys.argv = argv
    return mod


def ask(text, model):
    cmd = ["claude", "-p", ASK.format(text=text), "--model", model, "--system-prompt", SYSTEM, "--tools", "",
           "--strict-mcp-config", "--mcp-config", '{"mcpServers":{}}', "--no-session-persistence",
           "--output-format", "json"]
    with tempfile.TemporaryDirectory(prefix="redline-phantom-") as cwd:
        p = subprocess.run(cmd, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=600)
    if p.returncode:
        raise RuntimeError(f"claude exited {p.returncode}: {p.stderr[-300:] or p.stdout[-300:]}")
    return json.loads(p.stdout)


def run(a):
    ph = phantom(a.split)
    rows = ph.load()
    out = ROOT / "bench" / "results" / "phantom_llm" / f"{a.model}-{a.split}"
    out.mkdir(parents=True, exist_ok=True)

    def one(i, row):
        path = out / f"{i:04d}.json"
        if path.exists():
            return "cached"
        res = ask(row["text"], a.model)
        path.write_text(json.dumps({"filename": row["filename"], "model": a.model, "answer": res.get("result", ""),
                                    "cost_usd": res.get("total_cost_usd"),
                                    "models": list((res.get("modelUsage") or {}).keys())}, indent=1))
        return f"${res.get('total_cost_usd') or 0:.4f}"

    with ThreadPoolExecutor(a.jobs) as ex:
        futs = {ex.submit(one, i, r): i for i, r in enumerate(rows)}
        for n, f in enumerate(as_completed(futs), 1):
            try:
                print(f"[{n}/{len(rows)}] {futs[f]}: {f.result()}", flush=True)
            except Exception as e:  # a rerun picks up what is missing
                print(f"[{n}/{len(rows)}] {futs[f]}: FAILED {e}", flush=True)


def parse(answer):
    m = re.search(r"\{.*\}", answer or "", re.S)
    if not m:
        return None
    try:
        return [f.get("citation", "") for f in json.loads(m.group(0)).get("flagged", [])]
    except (json.JSONDecodeError, AttributeError):
        return None


# Flags on citations the dataset marks clean, checked by hand against the court records on 2026-12-11.
# brief_error: the brief really is wrong there (the dataset does not label it), so the model was right.
# real: the citation is right; the model accused a real case. arguable / unconfirmed: neither proven.
ADJUDICATED = {
    ("eddie-cleland-v-academy-limited_414450980_part10.pdf", "154 F.2d 811"):
        ("real", "Santiago v. People of Puerto Rico, 154 F.2d 811 (1st Cir. 1946) is in the court records at that cite."),
    ("united-states-ex-rel-michaels-v-agape-senior-community-inc_623033_part13.pdf", "673 F.3d 285"):
        ("real", "United States v. Henry, 673 F.3d 285 (4th Cir. 2012) is in the court records at that cite."),
    ("intercollegiate-broadcasting-v-crb_440679057_part9.pdf", "684 F.3d 1332"):
        ("arguable", "684 F.3d 1332 is Intercollegiate Broadcasting System v. CRB; the brief cites an order under a co-party's name."),
    ("gametek-llc-v-zynga-inc_1428884_part12.pdf", "Alice, 132 S.Ct. at 2355"):
        ("brief_error", "Alice Corp. v. CLS Bank is 134 S. Ct. 2347; the brief wrote volume 132."),
    ("washington-university-v-wisconsin-alumni-research-foun_9325435_part25.pdf", "819 N.W.2d 563"):
        ("unconfirmed", "An unpublished Wisconsin decision; N.W.2d prints those in tables, and Redline's data cannot settle it."),
    ("utter-v-colclazier_263779013_part10.pdf", "189 OK 49, 771 P.2d 996"):
        ("brief_error", "Mindemann is 1989 OK 49, 771 P.2d 996; the brief wrote 189 OK 49."),
    ("prime-time-international-comp-v-agri_1287237_part25.pdf", "PDK, 471 F.3d at 1353"):
        ("brief_error", "471 F.3d 1350 is Peter Pan Bus Lines; PDK Laboratories is 362 F.3d 786. The brief swapped the two short forms."),
    ("mohammad-talaie-v-wells-fargo-bank_667162_part9.pdf", "42 Cal. 284"):
        ("brief_error", "Cockerell v. Title Insurance & Trust Co. is 42 Cal. 2d 284 (1954); the brief dropped the 2d."),
    ("best-medical-international-v-eckert-ziegler-nuclitec-gmbh_580074_part10.pdf", "430 L. Ed.2d 40"):
        ("brief_error", "Hensley v. Eckerhart is 76 L. Ed. 2d 40; the brief wrote volume 430."),
    ("kannaday-v-ball_320969573_part27.pdf", "567 P.2d at 1367"):
        ("real", "Farmers Insurance Exchange v. Schropp, 222 Kan. 612, 567 P.2d 1359 (1977): page 1367 is inside it."),
    ("estate-of-juan-bonilla-jr-v-city-of-york_12189176_part2.pdf", "119 Fed. Appx. 382"):
        ("real", "Parks v. Rumsfeld, 119 F. App'x 382 (3d Cir. 2005) is in the court records at that cite."),
    ("thomas-barnes-v-ronald-zaccari_527641_part9.pdf", "757 F. Supp. 2d 1313"):
        ("real", "Barnes v. Zaccari, 757 F. Supp. 2d 1313 (N.D. Ga. 2010) is in the court records at that cite."),
    ("basf-plant-science-lp-v-commonwealth-scientific_451923637_part21.pdf", "397 F.3d 1370"):
        ("real", "Thatcher v. Kohl's Department Stores, Inc., 397 F.3d 1370 (Fed. Cir. 2005) is in the court records at that cite."),
    ("david-stebbins-v-boone-county-ar_431207655_part25.pdf", "784 F. 3d 1198"):
        ("real", "United States ex rel. Miller v. Weston Educational, Inc., 784 F.3d 1198 (8th Cir. 2015) is in the court records at that cite."),
    ("208843", "86 F.2d 1000"):
        ("real", "164 East 72nd Street Corp. v. Gunder, 86 F.2d 1000 (7th Cir. 1936): a real Gunder case at that cite."),
}


def score(a):
    ph = phantom(a.split)
    rows = ph.load()
    src = ROOT / "bench" / "results" / "phantom_llm" / f"{a.model}-{a.split}"
    source_error_keys = collections.defaultdict(set)
    for (fname, cite) in ph.SOURCE_ERRORS:
        source_error_keys[fname] |= ph.keys_in(cite)
    by_type = {t: collections.Counter() for t in ph.TYPES}
    flags, unparsed, cost, models = collections.Counter(), 0, 0.0, set()
    clean_total = clean_flagged = clean_accused = answered = 0
    false_alarms = []
    for i, row in enumerate(rows):
        path = src / f"{i:04d}.json"
        if not path.exists():
            continue
        rec = json.loads(path.read_text())
        cost += rec.get("cost_usd") or 0
        models |= set(rec.get("models") or [])
        cited = parse(rec["answer"])
        if cited is None:
            unparsed += 1
            continue
        answered += 1
        gold, never_published, optional = {}, set(), set()
        for cite, types in (row.get("list_hallucination_types") or {}).items():
            for k in ph.keys_in(cite):
                gold.setdefault(k, set()).update(t for t in types if t in ph.TYPES)
            for p in ph.phantom_series(cite, []):
                never_published.add(ph._key(p["volume"], p["reporter"], p["page"]))
        for span, label in (row.get("list_hallucinations") or {}).items():
            if label == "optional":
                optional |= ph.keys_in(span)
            elif label in ph.TYPES:
                for k in ph.keys_in(span) if label in ("non_existent_citation", "case_name_mismatch") else ():
                    gold.setdefault(k, set()).add(label)
                for p in ph.phantom_series(span, []):
                    never_published.add(ph._key(p["volume"], p["reporter"], p["page"]))
        flagged, judged, accused = set(), set(), set()
        for c in cited:
            for k in ph.keys_in(c):
                if k in flagged:
                    continue
                flagged.add(k)
                same_volume = {g for g in gold if g[:2] == k[:2]}
                if k in optional:
                    flags["optional"] += 1
                elif k in gold or same_volume:
                    flags["true_positive"] += 1
                    flagged |= same_volume
                elif k in source_error_keys[row["filename"]]:
                    flags["source_error"] += 1
                elif (row["filename"], c) in ADJUDICATED:
                    if (row["filename"], c) in judged:  # one flag can name two parallel cites: count it once
                        continue
                    judged.add((row["filename"], c))
                    kind, note = ADJUDICATED[(row["filename"], c)]
                    flags[kind] += 1
                    accused |= {k} if kind == "real" else set()
                    false_alarms.append({"excerpt": row["filename"], "citation": c, "verdict": kind, "note": note})
                else:
                    flags["false_positive"] += 1
                    false_alarms.append({"excerpt": row["filename"], "citation": c, "verdict": "not yet checked"})
        if not gold:
            clean_total += 1
            clean_flagged += bool(flagged - optional)
            clean_accused += bool(accused)
        for k, types in gold.items():
            in_scope = k[1] in ph.HELD or k in never_published  # the same reach Redline is scored on
            for t in types:
                by_type[t]["total"] += 1
                by_type[t]["caught"] += k in flagged
                if in_scope:
                    by_type[t]["in_scope"] += 1
                    by_type[t]["caught_in_scope"] += k in flagged
    flagged_total = sum(flags[x] for x in ("true_positive", "false_positive", "source_error", "brief_error", "real",
                                           "arguable", "unconfirmed"))
    right = flags["true_positive"] + flags["source_error"] + flags["brief_error"]
    out = {
        "dataset": f"LePhantomCite {a.split} split (Liu, Stammbach & Henderson 2026), CC BY 4.0",
        "checker": f"claude -p --model {a.model} (no tools)", "models": sorted(models),
        "excerpts": len(rows), "answered": answered, "unparsed": unparsed, "cost_usd": round(cost, 2),
        "flags": dict(flags),
        "precision": round(flags["true_positive"] / flagged_total, 4) if flagged_total else None,
        "precision_with_source_errors": round(right / flagged_total, 4) if flagged_total else None,
        "real_citations_accused": flags["real"] + flags["false_positive"],
        "clean_excerpts": clean_total, "clean_excerpts_with_a_flag": clean_flagged,
        "clean_excerpts_with_a_real_citation_accused": clean_accused,
        "recall_by_type": {t: dict(c) for t, c in by_type.items()},
        "false_alarms": false_alarms,
    }
    dest = ROOT / "bench" / "results" / f"phantom_llm-{a.model}-{a.split}.json"
    dest.write_text(json.dumps(out, indent=2, ensure_ascii=False))
    print(f"{a.model}: answered {answered}/{len(rows)}, flags {dict(flags)}, precision {out['precision']}, "
          f"clean excerpts flagged {clean_flagged}/{clean_total}, real citations accused {out['real_citations_accused']} "
          f"(in {clean_accused} clean excerpts), ${out['cost_usd']}")
    for t, c in by_type.items():
        print(f"  {t:<26} caught {c['caught']:>3}/{c['total']:<3}  in scope {c['caught_in_scope']:>3}/{c['in_scope']}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["run", "score"])
    p.add_argument("--model", default="haiku")
    p.add_argument("--split", default="eval")
    p.add_argument("--jobs", type=int, default=4)
    a = p.parse_args()
    {"run": run, "score": score}[a.cmd](a)
