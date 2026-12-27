"""The verification certificate: a proof record made ready to sign and attach to a filing.

    build(record, details, timestamp)   the record, the case it belongs to, and the signer's statement
    check(store, certificate, brief)    is it intact, is this the same document, does every answer still hold?

Redline fills in what it checked. It never signs and never certifies: the statement is the signer's, the
signature and date are left blank, and every citation Redline could not settle is listed for the signer to
look up. A certificate is refused while a citation contradicts the reporters, unless the signer writes down
where they found the case.

The certificate's id is the SHA-256 of its contents. An optional timestamp (redline/stamp.py) signs that same
hash, so it covers the record, the document's fingerprint, the data version and the statement together.
"""
import re
from datetime import datetime, timedelta, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from . import record as records
from . import stamp
from .record import RecordError, _json, _sha

SCHEMA = "redline-certificate/1"


# A blank a court's form leaves for the signer, such as "[insert description]" or "____". Not "[t]he" or "[sic]".
_BLANK = re.compile(r"\[[^\[\]]*\s[^\[\]]*\]|_{3,}")


class CannotCertify(ValueError):
    """The document has something in it that no certificate should cover."""


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Statement(_Part):
    """The words to sign. `rule` and `url` say where they come from, when a court prescribes them."""
    text: str = Field("", max_length=6_000)
    rule: str = Field("", max_length=300)
    url: str = Field("", max_length=500, pattern=r"^(https?://\S+)?$")


class Details(_Part):
    title: str = Field("", max_length=300, description="The document's title, such as Motion to Dismiss.")
    case_name: str = Field("", max_length=300)
    case_number: str = Field("", max_length=100)
    court: str = Field("", max_length=200)
    judge: str = Field("", max_length=200)
    signer: str = Field("", max_length=200)
    bar_number: str = Field("", max_length=100)
    firm: str = Field("", max_length=300)
    ai: Literal["", "none", "used"] = Field("", description="Whether generative AI helped to draft the document.")
    ai_detail: str = Field("", max_length=1_000, description="Which tool, and for what.")
    statement: Statement = Statement()
    found_in: dict[str, str] = Field({}, max_length=records.MAX_CITATIONS,
                                     description="Citation number -> where the signer looked it up by hand.")


def contents(certificate):
    """The bytes the id and the timestamp cover: everything but those two."""
    return _json({k: v for k, v in certificate.items() if k not in ("id", "timestamp")}).encode("utf-8", "surrogatepass")


def left_to_signer(record):
    """The citations a person has to look at, and why. `must` marks those that block a certificate."""
    left = []
    for c in record["citations"]:
        if c["verdict"] == "VERIFIED" and c["status"] == "good law" and not c["warnings"]:
            continue
        why = c["reason"] if c["verdict"] != "VERIFIED" or c["status"] != "good law" else ""
        cited = c["cited"]
        left.append({"n": c["n"], "text": cited["text"], "name": cited["name"] or cited["short_name"],
                     "verdict": c["verdict"], "status": c["status"], "must": c["verdict"] == "FABRICATED",
                     "why": " ".join(x for x in (why, *c["warnings"]) if x)})
    return left


def default_statement(record):
    """A plain statement that names no rule, for when the court prescribes no words."""
    by_hand = " I looked up by hand each citation listed above for me to check." if left_to_signer(record) else ""
    return ("I am responsible for the contents of the document identified above. The case citations in it were "
            f"checked with Redline, as this certificate records.{by_hand} I confirm that the cases it cites exist "
            "and are accurately cited.")


def _missing(record, found_in):
    return [c for c in left_to_signer(record) if c["must"] and not found_in.get(str(c["n"]), "").strip()]


def build(record, details=None, timestamp=False):
    """The certificate for `record`. With `timestamp`, ask a timestamp authority to sign its hash."""
    try:
        d = Details.model_validate(details or {}).model_dump()
    except ValidationError as e:
        first = e.errors()[0]
        raise ValueError(f"{'.'.join(map(str, first['loc']))}: {first['msg']}") from None
    if not record["citations"]:
        raise CannotCertify("Redline found no case citations in this document, so there is nothing to certify.")
    if d["ai"] == "used" and not d["ai_detail"]:
        raise ValueError("Say which AI tool was used, and for what.")
    if blank := _BLANK.search(d["statement"]["text"]):
        raise ValueError(f"The statement still has a blank to fill in: {blank.group()[:80]}")
    d["found_in"] = {k: v.strip() for k, v in d["found_in"].items() if v.strip()}
    numbers = {str(c["n"]) for c in left_to_signer(record)}
    if stray := sorted(d["found_in"].keys() - numbers):
        raise ValueError(f"Citation {stray[0]} is not on the list for you to look up.")
    if missing := _missing(record, d["found_in"]):
        shown = "; ".join(f"no. {c['n']}, {c['text']}" for c in missing[:5]) + ("; …" if len(missing) > 5 else "")
        raise CannotCertify(f"{len(missing)} citation{'s' if len(missing) > 1 else ''} cannot be right: {shown}. "
                            "Correct the document and try again. If you have found the case yourself, say where.")
    d["statement"]["text"] = d["statement"]["text"] or default_statement(record)
    made = {"schema": SCHEMA, "created": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "details": d, "record": record}
    body = contents(made)
    return {"schema": SCHEMA, "id": _sha(body), "created": made["created"],
            "timestamp": stamp.request(body) if timestamp else None, "details": d, "record": record}


def is_certificate(value):
    return isinstance(value, dict) and str(value.get("schema", "")).startswith("redline-certificate/")


def validate(value):
    if value["schema"] != SCHEMA:
        raise RecordError(f"This certificate uses the format {value['schema'][:40]}; this copy of Redline reads {SCHEMA}.")
    try:
        Details.model_validate(value.get("details"))
    except ValidationError:
        raise RecordError("This certificate is damaged: its details cannot be read.") from None
    records.validate(value.get("record"))
    return value


def dated(certificate):
    """What is known about when the certificate was made."""
    if not certificate.get("timestamp"):
        return {"state": "none"}
    try:
        return {"state": "valid", **stamp.verify(certificate["timestamp"], bytes.fromhex(_sha(contents(certificate))))}
    except stamp.StampError as e:
        return {"state": "invalid", "reason": str(e)}


def _dates_agree(created, stamped):
    """The computer's own date may trail the authority's by any amount, but cannot be later (bar a slow clock)."""
    try:
        a, b = (datetime.strptime(x, "%Y-%m-%dT%H:%M:%SZ") for x in (created, stamped))
    except (TypeError, ValueError):
        return False
    return a <= b + timedelta(minutes=10)


def check(store, certificate, text=None, file_bytes=None):
    """Rerun the record inside `certificate`, and check the certificate around it. A brief must have the same
    words, not only the same citations: the certificate speaks for one document."""
    result = records.rerun(store, certificate["record"], text, file_bytes)
    d, when = certificate["details"], dated(certificate)
    try:
        complete = not _missing(certificate["record"], d.get("found_in") or {})
    except (KeyError, TypeError, AttributeError):
        complete = False
    if when["state"] == "valid":
        when["agrees"] = _dates_agree(certificate.get("created"), when["time"])
    about = {
        "id": str(certificate.get("id"))[:64], "created": str(certificate.get("created"))[:20],
        "id_matches": certificate.get("id") == _sha(contents(certificate)),
        "conflicts_explained": complete, "timestamp": when,
        **{k: d.get(k) or "" for k in ("title", "case_name", "case_number", "court", "judge", "signer")},
    }
    same = result["brief"] is None or result["brief"]["same_text"]
    result["ok"] = (result["ok"] and about["id_matches"] and complete and same
                    and (when["state"] == "none" or when["state"] == "valid" and when["agrees"]))
    return {**result, "certificate": about}
