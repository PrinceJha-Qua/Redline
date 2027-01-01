"""Break each safeguard on purpose and check that the test suite notices.

A test suite that still passes with a guard removed does not protect that guard. Each mutation below
edits one line of a copy of the package, runs the tests against the copy, and expects a failure.

    python bench/mutations.py        # -> bench/results/mutations.json
"""
import json
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "bench" / "results" / "mutations.json"

WORKERS = 1  # copies tested at once; they also compare timings

MUTATIONS = [
    ("a volume whose page map disagrees with the courts is still used as proof", "redline/verify.py",
     'if not volume["complete"]:', "if False:"),
    ("a volume whose cases are mixed up is trusted away from its stray pages", "redline/verify.py",
     "and (_misplaced.__wrapped__ if is_recording() else _misplaced)(store, key, stray) <= MISPLACED)", ")"),
    ("a page courts cite as a case start, missing from the data, is called fabricated", "redline/verify.py",
     'if page in set(volume["cited_starts"] or []):', "if False:"),
    ("a page of short orders is called fabricated", "redline/verify.py",
     'if starts and page in set(volume["order_pages"] or []):', "if False:"),
    ("a shared last page between two opinions is called fabricated", "redline/verify.py",
     "if at_page and not strictly_inside:", "if False:"),
    ("names never agree", "redline/verify.py",
     "return any(_agree(r, actual, common) for r in readings) if readings else True", "return False"),
    ("a passing mention counts as reliance", "redline/status.py",
     "if parenthetical and not _NOISE.search(parenthetical):", "if True:"),
    ("a case cited after it was overruled counts as resting on it", "redline/status.py",
     "AND o.year >= c.year AND o.n <> c.n",
     "AND o.n <> c.n"),
    ("checking as of a date ignores the date", "redline/status.py",
     "return as_of is None or (year or 0) <= as_of", "return True"),
    ("a repair ignores which side of the 'v.' a party is on", "redline/agent.py",
     'same = [h for h in rows if h["cite"] != exclude and _same_parties(parties, h["name"])]',
     'same = [h for h in rows if h["cite"] != exclude]'),
    ("a repair accepts any shorter word as an abbreviation", "redline/agent.py",
     "return w == h or (aw and len(w) < len(h) and _abbreviates(w, h)) or (ah and len(h) < len(w) and _abbreviates(h, w))",
     "return w == h or _abbreviates(w, h) or _abbreviates(h, w)"),
    ("a what-if is not thrown away", "redline/store.py",
     "self._local.db = own\n", "pass\n"),
    ("find_authority ranks overruled cases first", "redline/agent.py",
     'ranked.sort(key=lambda e: (e["status"] in ("overruled", "overruled in part"), -e["score"]))',
     'ranked.sort(key=lambda e: -e["score"])'),
    ("a page past what a case since 2020 is certain to cover is called fabricated", "redline/verify.py",
     'return case.get("sure_last") is not None and page >= max(case["sure_last"], case["first_page"] + 1)', "return False"),
    ("a name that ran into other text is used as proof", "redline/verify.py",
     'if not cite["name"] or _GARBLED.search(cite["name"]):', "if False:"),
    ("appeals decided together under two names are called fabricated", "redline/verify.py",
     "        if joined:", "        if False:"),
    ("a real citation with a mistyped year is called fabricated", "redline/verify.py",
     'if impossible and not _printed_there(store, cite, f"{prefix}:{vol}", common):', "if impossible:"),
    ("a real case cited one digit off is called fabricated", "redline/verify.py",
     "        meant = _mistyped(store, cite)\n", "        meant = None\n"),
    ("one shared word in a long title verifies a wrong name", "redline/verify.py",
     "if known and ENOUGH <= max(known) < IN_TITLE and", "if False and"),
    ("a case decided together is matched on one party", "redline/verify.py",
     "and any(both_parties(r, (n,), common) for r in readings)", "and True"),
    ("the case name before \"(In re Garran)\" is not read", "redline/citations.py",
     "if also := _ALSO_CALLED.search(text[max(0, start - 200):start]):", "if also := None:"),
    ("a ship's name that fits no case is verified", "redline/verify.py",
     "thin = not (name_evidence(unread, result[\"case\"][\"name\"], title) or 0)", "thin = False"),
    ("a page number of the brief is used as a page of the reporter", "redline/verify.py",
     'if cite.get("header") or _PAGE_FURNITURE.search(cite["name"] or ""):', 'if _PAGE_FURNITURE.search(cite["name"] or ""):'),
    ("a misprint in Redline's copy of an opinion is held against the brief", "redline/quotes.py",
     'if side == "brief":', "if False:"),
    ("a right second citation is \"corrected\" where Redline only lacks its page", "redline/verify.py",
     "(beside := _proved_beside(store, cite)) and not accused:", "False and (beside := _proved_beside(store, cite)):"),
    ("a party of bare letters fits every name with those initials", "redline/citations.py",
     "or max(map(len, ours), default=0) < 4 and not (known[1 - i] and len(ours) > 1 or len(ours) >= 3):", "or False:"),
    ("a name whose telling word is nowhere in the case is verified", "redline/verify.py",
     "    if _telling_word_missing(", "    if False and _telling_word_missing("),
    ("the name before \"(9th Cir. 1993) 985 F.2d 360\" is not read", "redline/citations.py",
     "        if first:\n", "        if False:\n"),
    ("words of the opinion on appeal are held against the first opinion", "redline/quotes.py",
     "if size >= MIN_WORDS and not close and event.get(\"later\") is not None:", "if False:"),
    ("words that other courts quote from the case are called missing", "redline/quotes.py",
     'if many := _quoted_by(_elsewhere(shelf, case), quote):\n        return {**unchecked("quoted_by_courts"', 'if many := 0:\n        return {**unchecked("quoted_by_courts"'),
    ("a footnote in the middle of a quotation is held against the brief", "redline/quotes.py",
     "if opinion and (not close or re.search(r\"\\d\", quote)) and (apart := _broken_up(quote, opinion[\"words\"])):", "if apart := None:"),
    ("a name misprinted on both sides is called fabricated", "redline/verify.py",
     "or _near(a, b) for i, (a, b) in enumerate(zip(ours, real))):", "for i, (a, b) in enumerate(zip(ours, real))):"),
    ("in the California style, the court is taken for a party", "redline/citations.py", "if short or first and name else", "if short else"),
    ("the line numbers of pleading paper stay in quotations", "redline/quotes.py", "typed, text = text, without_margin(text)", "typed = text"),
    ("\"In re M.\" fits every case", "redline/verify.py", 'return not _fits_initials(cited, (case["name"], result.get("title")))', "return False"),
    ("a suit against a sum of money fits every case", "redline/citations.py", "if not cited_t and \"$\" in cited:", "if False:"),
    ("a case decided with another is only known on its first page", "redline/verify.py", "    for case in at_page:\n        same = next(", "    for case in starts:\n        same = next("),
    ("a page cut off by the bar of a margin is enough to accuse", "redline/citations.py", r"\.\d|\s?\|", r"\.\d"),
    ("an opinion that decided cases with unknown names proves a name wrong", "redline/verify.py", 'companions().get(starts[0]["id"]) == []', "False"),
    ("a copy that lacks most of the opinion proves a quotation missing", "redline/quotes.py", "    if partial and not close and size >= MIN_WORDS:", "    if False:"),
    ("a short form means the case that starts on a page two cases share", "redline/verify.py", 'page != case["first_page"]:', "True:"),
    ("any number may be left out of a quotation as the mark of a footnote", "redline/quotes.py", "not _COUNTS.search(", "not re.search(r'^$', "),
    ("any case named later makes a credit to the wrong case right", "redline/quotes.py", "        if not _STRING.fullmatch(gap) or", "        if False and"),
    ("words before a string of citations must be from its first case", "redline/quotes.py", "in (citations[i] for i in beside if", "in (citations[i] for i in () if"),
]


def run(desc, path, old, new):
    with tempfile.TemporaryDirectory(prefix="redline-mut-") as tmp:
        tmp = Path(tmp)
        for d in ("redline", "tests", "web", "ingest", "bench", "scripts", "docs", "extension"):
            shutil.copytree(ROOT / d, tmp / d, ignore=shutil.ignore_patterns("__pycache__"))
        (tmp / "data").symlink_to(ROOT / "data")
        if path:
            target = tmp / path
            src = target.read_text()
            assert src.count(old) == 1, f"mutation anchor not found exactly once in {path}: {old!r}"
            target.write_text(src.replace(old, new))
        t = time.time()
        p = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "tests"],
                           cwd=tmp, capture_output=True, text=True, env={"PYTHONPATH": str(tmp), "PATH": "/usr/bin:/bin"})
        if p.returncode not in (0, 1):  # stopped from outside (out of memory), which is not a test noticing anything
            raise RuntimeError(f"the test run itself broke ({p.returncode}): {p.stderr[-500:]}")
        failed = [line.split(" ")[1] for line in p.stdout.splitlines() if line.startswith("FAILED")]
        return {"mutation": desc, "file": path, "killed": p.returncode != 0, "caught_by": failed[:3],
                "seconds": round(time.time() - t, 1)}


def main():
    # Unchanged code must pass in the copy, or every "killed" below would mean nothing.
    control = run("nothing changed", None, None, None)
    if control["killed"]:
        sys.exit(f"the tests fail on an unchanged copy: {control['caught_by']}")
    results = []
    with ThreadPoolExecutor(WORKERS) as pool:
        done = pool.map(lambda m: run(*m), MUTATIONS)
        for r in done:
            results.append(r)
            print(f"{'killed  ' if r['killed'] else 'SURVIVED'} {r['mutation']}  {r['caught_by'][:1]}", flush=True)
    killed = sum(r["killed"] for r in results)
    OUT.write_text(json.dumps({"mutations": len(results), "killed": killed, "results": results}, indent=2))
    print(f"{killed} of {len(results)} mutations caught by the tests -> {OUT.relative_to(ROOT)}")
    return 0 if killed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
