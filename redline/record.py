"""The proof record: every citation in a brief, what Redline answered, the real case on each cited page,
and the database queries behind each answer, in one file that anyone with Redline can run again.

    build(store, text)     check a brief and write down the evidence
    rerun(store, record)   ask the same questions again and compare every answer

A rerun never executes anything taken from the record. It reads each citation again, checks it with this
copy of Redline, and compares the result with what the record says, so an edited record cannot pass by
carrying its own answers. The record's id is a hash of its contents: it catches damage and careless edits,
but it is not a signature (anyone can recompute it). The rerun is what makes a record worth trusting.

The record holds the citations and the names around them. It does not hold the brief: only the hash of its
text, so a record can later be matched to the document it was made from.
"""
import hashlib
import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from urllib.parse import quote

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .agent import did_you_mean
from .citations import extract, name_tokens
from .store import recording
from .status import treatments_digest
from .verify import common_words, companions, coverage, name_lists_digest, page_map, reporter_prefixes, verify

SCHEMA = "redline-record/1"
MAX_CITATIONS = 2_000
MAX_ROWS = 5          # rows written out per query; longer answers are kept as a count and a hash
MAX_ROW_CHARS = 1_500
MAX_CHUNK = 200_000   # eyecite is given at most this much text at a time

# The modules that decide a verdict. Their hash tells a rerun whether the rules have changed since.
_RULES = ("verify.py", "citations.py", "directory.py", "reporters.py", "status.py", "agent.py")

_CITED = ("text", "name", "short_name", "parties", "short", "volume", "reporter", "page", "page_text", "pin",
          "year", "court", "docket")
# What the brief shows around a citation that can change its answer: the citations beside it, a second name, a broken page number.
_AROUND = ("also", "caption", "header", "cut", "unprinted", "beside", "beside_year", "first")


class RecordError(ValueError):
    """The file is not a proof record Redline can read."""


class _Strict(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class _Beside(_Strict):
    text: str = Field(max_length=300)
    volume: int | None = Field(ge=0, le=10**9)
    reporter: str = Field(max_length=100)
    page: int | None = Field(ge=0, le=10**12)
    page_text: str = Field(max_length=50)


class _First(_Strict):
    text: str = Field(max_length=300)
    name: str = Field(max_length=400)
    short_name: str = Field(max_length=400)
    parties: str = Field(max_length=2_000)
    short: bool
    volume: int | None = Field(ge=0, le=10**9)
    reporter: str = Field(max_length=100)
    page: int | None = Field(ge=0, le=10**12)
    year: int | None = Field(ge=0, le=9999)


class _Around(_Strict):
    also: str = Field(default="", max_length=400)
    caption: str = Field(default="", max_length=400)
    header: bool = False
    cut: bool = False
    unprinted: bool = False
    beside: list[_Beside] = Field(default=[], max_length=50)
    beside_year: int | None = Field(default=None, ge=0, le=9999)
    first: _First | None = None


class _Cited(_Strict):
    text: str = Field(max_length=300)
    name: str = Field(max_length=400)
    short_name: str = Field(max_length=400)
    parties: str = Field(max_length=2_000)
    short: bool
    volume: int | None = Field(ge=0, le=10**9)
    reporter: str = Field(max_length=100)
    page: int | None = Field(ge=0, le=10**12)
    page_text: str = Field(max_length=50)
    pin: int | None = Field(ge=0, le=10**12)
    year: int | None = Field(ge=0, le=9999)
    court: str = Field(max_length=500)
    docket: str = Field(default="", max_length=200)  # not in records made before Redline read docket numbers
    around: _Around | None = None  # nor this, in records made before Redline kept it


def _cited(cite):
    """What the record keeps of a citation: all that its answer can depend on."""
    around = {k: cite[k] for k in _AROUND if cite.get(k)}
    return {**{k: cite[k] for k in _CITED}, **({"around": around} if around else {})}


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def _sha(value):
    return hashlib.sha256(value if isinstance(value, bytes) else value.encode("utf-8", "surrogatepass")).hexdigest()


def record_id(record):
    """The hash of everything in the record except the id itself."""
    return _sha(_json({k: v for k, v in record.items() if k != "id"}))


def text_hash(text):
    """The hash of a brief's words. Spacing and line endings are ignored, so the same brief saved as Word,
    or pasted from it, gives the same hash."""
    return _sha(" ".join(text.split()))


def _version(package):
    try:
        return version(package)
    except PackageNotFoundError:
        return "unknown"


@lru_cache(maxsize=1)
def engine():
    here = Path(__file__).parent
    rules = "".join((here / f).read_text(encoding="utf-8") for f in _RULES) + _json(companions()) + treatments_digest() + name_lists_digest()
    return {"redline": _version("redline"), "rules": _sha(rules), "eyecite": _version("eyecite")}


def dataset(store):
    meta = store.meta
    return {"pack": meta.get("pack"), "built": str(meta.get("built")), "cases": meta.get("cases"),
            "sources": list(meta.get("sources") or []), "fingerprint": store.fingerprint()}


def public_link(case):
    """Where anyone can open the real case without Redline: its CourtListener page, or CourtListener's
    citation lookup. None for a case known only from the opinions that cite it: there is no copy to open."""
    if (case or {}).get("cluster"):
        return f"https://www.courtlistener.com/opinion/{int(case['cluster'])}/case/"
    if (case or {}).get("attested"):
        return None
    m = re.fullmatch(r"(\d+) (.+) (\d+)", (case or {}).get("cite") or "")
    return f"https://www.courtlistener.com/c/{quote(m.group(2))}/{m.group(1)}/{m.group(3)}/" if m else None


def _step(sql, params, rows):
    answer = _json(rows)
    step = {"sql": " ".join(sql.split()), "params": json.loads(_json(params)), "row_count": len(rows),
            "sha256": _sha(answer)}
    if len(rows) <= MAX_ROWS and len(answer) <= MAX_ROW_CHARS:
        step["rows"] = json.loads(answer)
    return step


def _entry(store, cite, as_of):
    """One citation, answered, with every query that was run to answer it."""
    with recording() as log:
        r = verify(store, cite, as_of)
        around = None
        if r.get("page_case"):
            key = ":".join(r["page_case"]["id"].split(":")[:2])
            around = page_map(store, key, cite["page"])
        fixes = did_you_mean(store, cite["name"]) if r["verdict"] == "FABRICATED" and cite.get("name") else []
    case = r.get("case") or r.get("page_case")
    steps = list({_json(s): s for s in (_step(*q) for q in log)}.values())
    entry = {
        "cited": _cited(cite),
        "verdict": r["verdict"], "status": r["status"], "problem": r.get("problem"),
        "reason_code": r.get("reason_code"), "reason": r["reason"], "warnings": r["warnings"],
        "real_case": {**case, "link": public_link(case)} if case else None,
        "page_map": around,
        "same_name": [{**{k: f.get(k) for k in ("id", "name", "cite", "court", "year")}, "link": public_link(f)}
                      for f in fixes],
        "overruled_by": r["overruled_by"], "stands_on": r["stands_on"], "later": r.get("later", []),
        "steps": steps,
    }
    return json.loads(_json(entry))


def chunks(text):
    """The text in pieces eyecite can take, cut between paragraphs."""
    at = 0
    while at < len(text):
        end = min(len(text), at + MAX_CHUNK)
        if end < len(text):
            cut = next((c for c in (text.rfind(sep, at, end) for sep in ("\n\n", "\n", " ")) if c > at), end - 1)
            end = cut + 1
        yield text[at:end]
        at = end


def _citations(text):
    return [c for piece in chunks(text) for c in extract(piece)]


def _summary(citations):
    s = {"citations": len(citations), "verified": 0, "fabricated": 0, "unverifiable": 0, "overruled": 0, "caution": 0,
         "warnings": 0}
    for c in citations:
        s[c["verdict"].lower()] += 1
        if (c["status"] or "").startswith("overruled"):
            s["overruled"] += 1
        elif c["status"] == "caution":
            s["caution"] += 1
        s["warnings"] += bool(c["warnings"])
    return s


def _warm(store):
    """Read the store's metadata before recording, so it never lands in a citation's steps."""
    common_words(store), coverage(store), reporter_prefixes(store)


def build(store, text, as_of=None, name=None, file_bytes=None):
    """Check `text` and return its proof record. `name` and `file_bytes` describe the file it came from."""
    found = _citations(text)
    if len(found) > MAX_CITATIONS:
        raise ValueError(f"The text has {len(found):,} citations; the limit for one record is {MAX_CITATIONS:,}.")
    _warm(store)
    citations = [{"n": i, **_entry(store, c, as_of)} for i, c in enumerate(found, 1)]
    record = {
        "schema": SCHEMA,
        "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "document": {"name": name, "file_sha256": _sha(file_bytes) if file_bytes is not None else None,
                     "text_sha256": text_hash(text), "as_of": as_of},
        "data": dataset(store),
        "engine": engine(),
        "summary": _summary(citations),
        "citations": citations,
    }
    return {"schema": record["schema"], "id": record_id(record), **{k: v for k, v in record.items() if k != "schema"}}


def read_json(data):
    """The JSON in a .json file, or in the PDF that carries it."""
    if data[:1024].lstrip().startswith(b"%PDF"):
        from .record_pdf import attached_record
        data = attached_record(data)
    try:
        return json.loads(data)
    except (ValueError, RecursionError):
        raise RecordError("This file is not a Redline proof record.") from None


def load(data):
    """A record from the bytes of a .json record or of the PDF that carries one."""
    return validate(read_json(data))


def validate(record):
    """`record`, once everything a rerun reads from it is known to be well formed."""
    if not isinstance(record, dict) or not str(record.get("schema", "")).startswith("redline-record/"):
        raise RecordError("This file is not a Redline proof record.")
    if record["schema"] != SCHEMA:
        raise RecordError(f"This record uses the format {record['schema'][:40]}; this copy of Redline reads {SCHEMA}.")
    citations, document = record.get("citations"), record.get("document")
    if not isinstance(citations, list) or not all(isinstance(c, dict) for c in citations) \
            or not all(isinstance(record.get(k), dict) for k in ("document", "data", "engine", "summary")):
        raise RecordError("This proof record is damaged: part of it is missing.")
    if len(citations) > MAX_CITATIONS:
        raise RecordError(f"This record has {len(citations):,} citations; the limit is {MAX_CITATIONS:,}.")
    as_of = document.get("as_of")
    if as_of is not None and not (type(as_of) is int and 1754 <= as_of <= 2100):
        raise RecordError("This proof record is damaged: its filing year is not a year.")
    try:
        for c in citations:
            _Cited.model_validate(c.get("cited"))
    except ValidationError:
        raise RecordError("This proof record is damaged: a citation in it cannot be read.") from None
    return record


def _place(cite):
    return cite["volume"], cite["reporter"], cite["page"], cite["short"]


def _reread(cited):
    """The citation as `verify` needs it, or None when the parsed fields do not match the quoted text.
    Without this, a record could quote one citation and be checked on another."""
    found = extract(cited["text"])
    if len(found) != 1 or _place(found[0]) != _place(cited):
        return None
    cite = {"docket": "", **{k: v for k, v in cited.items() if k != "around"}, **(cited.get("around") or {}), "span": [0, len(cited["text"])]}
    if found[0].get("phantom"):
        cite["phantom"] = found[0]["phantom"]  # explained by this copy of Redline, not by the record
    return cite


def _also_read_as(cited):
    """The second reading of the parties, when it says something the printed name does not."""
    shown = set(name_tokens(cited["name"] or cited["short_name"]))
    return cited["parties"] if cited["parties"] and set(name_tokens(cited["parties"])) - shown else None


def _answer(entry):
    case = entry.get("real_case")
    return entry.get("verdict"), entry.get("status"), entry.get("problem"), case.get("id") if isinstance(case, dict) else None


def _brief_check(record, text, file_bytes=None):
    listed = [c["cited"] for c in record["citations"]]
    kept = any("around" in c for c in listed)  # an older record has none, and is compared without
    found = [_cited(c) if kept else {k: c[k] for k in _CITED} for c in _citations(text)]
    was = record["document"].get("file_sha256")
    return {"same_file": _sha(file_bytes) == was if file_bytes is not None and was else None,
            "same_text": text_hash(text) == record["document"].get("text_sha256"), "same_citations": found == listed,
            "in_brief": len(found), "in_record": len(listed),
            "missing": [c["text"] for c in found if c not in listed][:20],
            "extra": [c["text"] for c in listed if c not in found][:20]}


def rerun(store, record, text=None, file_bytes=None):
    """Ask every question in `record` again and compare. With `text` (the brief), also check that the
    record lists exactly the citations the brief contains; `file_bytes` tells whether it is the same file.

    Each citation comes back as
      reproduced  every answer and every query result is identical
      holds       the data or rules have changed since, and the verdict and the real case are the same
      answered    the record said unverifiable, and today's data or rules can give an answer
      changed     a different answer from the one written down
      altered     the record's own fields disagree with the citation it quotes
    """
    _warm(store)
    as_of = record["document"].get("as_of")
    now = {"data": dataset(store), "engine": engine()}
    same_data = record["data"].get("fingerprint") == now["data"]["fingerprint"]
    same_rules = record["engine"] == now["engine"]
    results, counts = [], {"reproduced": 0, "holds": 0, "answered": 0, "changed": 0, "altered": 0}
    for i, was in enumerate(record["citations"], 1):
        cited = was["cited"]
        out = {"n": i, "text": cited["text"], "name": cited["name"] or cited["short_name"],
               "also_read_as": _also_read_as(cited), "differs": []}
        cite = _reread(cited)
        if cite is None:
            out.update(result="altered", verdict=None, status=None, reason=None, real_case=None, recorded=None)
        else:
            is_now = {"n": i, **_entry(store, cite, as_of)}
            out["differs"] = sorted(k for k in is_now.keys() | was.keys() if is_now.get(k) != was.get(k))
            if not out["differs"]:
                out["result"] = "reproduced"
            elif same_data and same_rules:
                out["result"] = "changed"
            elif _answer(is_now) == _answer(was):
                out["result"] = "holds"
            elif was.get("verdict") == "UNVERIFIABLE":
                out["result"] = "answered"
            else:
                out["result"] = "changed"
            out.update({k: is_now[k] for k in ("verdict", "status", "reason", "real_case")})
            out["recorded"] = {k: str(was.get(k))[:1_000] if was.get(k) is not None else None
                               for k in ("verdict", "status", "reason")} if out["result"] in ("changed", "answered") else None
        counts[out["result"]] += 1
        results.append(out)
    try:
        same_summary = record["summary"] == _summary(record["citations"])
    except (KeyError, TypeError, AttributeError):
        same_summary = False
    checks = {
        "id_matches": record.get("id") == record_id(record),
        "summary_matches": same_summary,
        "data_described_correctly": record["data"] == now["data"] if same_data else None,
        "same_data": same_data, "same_rules": same_rules,
    }
    brief = _brief_check(record, text, file_bytes) if text is not None else None
    ok = (not counts["changed"] and not counts["altered"] and checks["id_matches"] and same_summary
          and checks["data_described_correctly"] is not False and (brief is None or brief["same_citations"]))
    return {"ok": ok, "id": str(record.get("id"))[:64], "created": str(record.get("created"))[:20], "as_of": as_of,
            "document": str(record["document"].get("name") or "")[:200] or None,
            "checks": checks, "brief": brief, "counts": counts, "recorded_data": _described(record["data"]),
            "data": _described(now["data"]), "citations": results}


def _described(data):
    return {k: str(data.get(k))[:100] for k in ("pack", "built", "cases", "fingerprint")}
