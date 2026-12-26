"""Quote checking on the quotations courts themselves write, and on the same quotations with one word changed.

    python bench/quotes.py F3d:900 F3d:905              tune on these
    python bench/quotes.py --out held-out F3d:850 ...   a results file: bench/results/quotes-held-out.json

Real opinions quote real cases, so nearly every quotation a court credits to a case should be found there. Each
ALTERED, WRONG_CASE or NOT_FOUND answer is either the court's own slip, a scanning error, or Redline's mistake, and
is written out to be read by hand. Then every quotation that matched is changed in one place and checked again:
each one must stop matching.
"""
import argparse
import json
import random
import re
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from ingest.opinions import volume  # noqa: E402
from redline.opinions import CITE, CITED, END, PAGE, Shelf  # noqa: E402

NEGATIONS = {"not", "no", "never", "without", "only", "must", "may", "shall", "cannot"}


def prose(parts):
    text = "\n\n".join(p["text"] for p in parts if p["type"] != "head")
    text = re.sub(f"{PAGE}\\d+{END}", "", text).replace(CITE, "").replace(CITED, "")
    return re.sub(r"\n+", "\n\n", text)


def changes(quote, rng):
    """One-place changes to a quotation, each of which the reader is not told about."""
    words = [m for m in re.finditer(r"(?<![\w\[\]'’-])[A-Za-z]{2,}(?![\w\[\]'’-])", quote)]
    if len(words) < 8:
        return
    inner = words[2:-2]
    w = rng.choice(inner)
    yield "word dropped", quote[:w.start()] + quote[w.end():].lstrip(" ")
    w = rng.choice(inner)
    yield "word swapped", quote[:w.start()] + "zoning" + quote[w.end():]
    w = rng.choice(inner)
    yield "word added", quote[:w.start()] + "hardly " + quote[w.start():]
    negations = [w for w in inner if w.group().lower() in NEGATIONS]
    if negations:
        w = rng.choice(negations)
        yield "negation dropped", quote[:w.start()] + quote[w.end():].lstrip(" ")


def one_volume(key):
    from redline import service
    from redline.quotes import check_quotes, locate, texts
    shelf, rng, held = Shelf(), random.Random(key), {}
    counts, notes, flagged, changed, missed, opinions = Counter(), Counter(), [], Counter(), [], 0
    for case_id, _, parts in volume(key):
        text = prose(parts)[:service.MAX_TEXT]
        if "“" not in text and '"' not in text:
            continue
        cites = service.check(service.store(), text)["citations"]
        found, _ = check_quotes(text, cites, shelf)
        opinions += 1
        for q in found:
            counts[q["verdict"] if q["verdict"] != "NOT_CHECKED" else f"NOT_CHECKED:{q['reason_code']}"] += 1
            for n in q.get("notes") or []:
                notes[re.sub(r"\(.*?\)|\d+", "", n)[:45]] += 1
            a, b = q["span"]
            if q["verdict"] in ("ALTERED", "WRONG_CASE", "NOT_FOUND"):
                flagged.append({"in": case_id, "verdict": q["verdict"], "reason": q["reason"], "passage": q["passage"],
                                "context": text[max(0, a - 200):b + 200]})
            if q["verdict"] == "MATCHES":
                case = q["case"]["id"]
                if case not in held:
                    held[case] = texts(shelf.get(case))
                for kind, new in changes(q["text"], rng):
                    r = locate(new, held[case], shelf)
                    caught = r is None or bool(r["differences"])
                    changed[f"{kind}: {'caught' if caught else 'missed'}"] += 1
                    if not caught:
                        missed.append({"change": kind, "was": q["text"], "now": new, "passage": r["passage"], "notes": r["notes"]})
    return {"volume": key, "opinions": opinions, "counts": counts, "notes": notes, "flagged": flagged, "changed": changed, "missed": missed}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("volumes", nargs="+")
    ap.add_argument("--out", help="write bench/results/quotes-<OUT>.json")
    a = ap.parse_args()
    with ProcessPoolExecutor(4) as pool:
        runs = list(pool.map(one_volume, a.volumes))
    counts, changed = sum((r["counts"] for r in runs), Counter()), sum((r["changed"] for r in runs), Counter())
    result = {"volumes": a.volumes, "opinions": sum(r["opinions"] for r in runs), "answers": dict(sorted(counts.items())),
              "notes": dict(sum((r["notes"] for r in runs), Counter()).most_common()), "one_word_changed": dict(sorted(changed.items())),
              "flagged": [f for r in runs for f in r["flagged"]], "missed": [m for r in runs for m in r["missed"]]}
    print(json.dumps({k: v for k, v in result.items() if k not in ("flagged", "missed")}, indent=1))
    path = ROOT / "bench" / "results" / f"quotes-{a.out}.json" if a.out else Path("/tmp/quotes.json")
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(path)


if __name__ == "__main__":
    main()
