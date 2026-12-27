"""Court rules on AI in filings: pick a court and a judge, see what applies and the exact wording to sign.

The rules are data (data/court_rules/rules.json), each tied to the court's own document. Two things are kept
apart on purpose:

- a rule that was READ: its text was taken from the court's own document, which is stored next to it
  (data/court_rules/sources/) so that every quoted word can be checked against it;
- a rule that was only FOUND: we know it exists and where the official document is, but have not read it. It is
  listed with its link and never with wording.

And a gap is never an all-clear: "nothing on file" says that Redline has no rule for that court, not that the
court has none.
"""
import datetime
import functools
import json
import re
import unicodedata
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data" / "court_rules"

REQUIRES = {
    "certify": "Certification required",
    "certify_if_ai": "Certification required if AI was used",
    "disclose": "Disclosure required if AI was used",
    "signature": "Your signature is the certification",
    "verify": "Duty to verify, nothing extra to file",
    "on_request": "Certification only if the court asks",
    "ban": "Generative AI not allowed",
    "optional": "Each judge may adopt it",
    "bars_extra": "No other AI requirement allowed",
    "none": "No special AI rule",
    "unknown": "Read the order",
}

_CIRCUITS = ["First", "Second", "Third", "Fourth", "Fifth", "Sixth", "Seventh", "Eighth", "Ninth", "Tenth", "Eleventh"]

# code: abbreviation. The code is the court's own web address, www.<code>.uscourts.gov.
_DISTRICTS = """almd M.D. Ala.|alnd N.D. Ala.|alsd S.D. Ala.|akd D. Alaska|azd D. Ariz.|ared E.D. Ark.|arwd W.D. Ark.|
cacd C.D. Cal.|caed E.D. Cal.|cand N.D. Cal.|casd S.D. Cal.|cod D. Colo.|ctd D. Conn.|ded D. Del.|dcd D.D.C.|
flmd M.D. Fla.|flnd N.D. Fla.|flsd S.D. Fla.|gamd M.D. Ga.|gand N.D. Ga.|gasd S.D. Ga.|gud D. Guam|hid D. Haw.|
idd D. Idaho|ilcd C.D. Ill.|ilnd N.D. Ill.|ilsd S.D. Ill.|innd N.D. Ind.|insd S.D. Ind.|iand N.D. Iowa|iasd S.D. Iowa|
ksd D. Kan.|kyed E.D. Ky.|kywd W.D. Ky.|laed E.D. La.|lamd M.D. La.|lawd W.D. La.|med D. Me.|mdd D. Md.|mad D. Mass.|
mied E.D. Mich.|miwd W.D. Mich.|mnd D. Minn.|msnd N.D. Miss.|mssd S.D. Miss.|moed E.D. Mo.|mowd W.D. Mo.|mtd D. Mont.|
ned D. Neb.|nvd D. Nev.|nhd D.N.H.|njd D.N.J.|nmd D.N.M.|nyed E.D.N.Y.|nynd N.D.N.Y.|nysd S.D.N.Y.|nywd W.D.N.Y.|
nced E.D.N.C.|ncmd M.D.N.C.|ncwd W.D.N.C.|ndd D.N.D.|nmid D. N. Mar. I.|ohnd N.D. Ohio|ohsd S.D. Ohio|oked E.D. Okla.|
oknd N.D. Okla.|okwd W.D. Okla.|ord D. Or.|paed E.D. Pa.|pamd M.D. Pa.|pawd W.D. Pa.|prd D.P.R.|rid D.R.I.|scd D.S.C.|
sdd D.S.D.|tned E.D. Tenn.|tnmd M.D. Tenn.|tnwd W.D. Tenn.|txed E.D. Tex.|txnd N.D. Tex.|txsd S.D. Tex.|txwd W.D. Tex.|
utd D. Utah|vtd D. Vt.|vid D.V.I.|vaed E.D. Va.|vawd W.D. Va.|waed E.D. Wash.|wawd W.D. Wash.|wvnd N.D. W. Va.|
wvsd S.D. W. Va.|wied E.D. Wis.|wiwd W.D. Wis.|wyd D. Wyo."""

_STATES = """al Alabama|ak Alaska|az Arizona|ar Arkansas|ca California|co Colorado|ct Connecticut|de Delaware|
dc District of Columbia|fl Florida|ga Georgia|hi Hawaii|id Idaho|il Illinois|in Indiana|ia Iowa|ks Kansas|ky Kentucky|
la Louisiana|me Maine|md Maryland|ma Massachusetts|mi Michigan|mn Minnesota|ms Mississippi|mo Missouri|mt Montana|
ne Nebraska|nv Nevada|nh New Hampshire|nj New Jersey|nm New Mexico|ny New York|nc North Carolina|nd North Dakota|
oh Ohio|ok Oklahoma|or Oregon|pa Pennsylvania|ri Rhode Island|sc South Carolina|sd South Dakota|tn Tennessee|tx Texas|
ut Utah|vt Vermont|va Virginia|wa Washington|wv West Virginia|wi Wisconsin|wy Wyoming"""

_PLACES = {"gu": "Guam", "nmi": "the Northern Mariana Islands", "pr": "Puerto Rico", "vi": "the Virgin Islands"}
_SIDES = {"n": "Northern", "s": "Southern", "e": "Eastern", "w": "Western", "m": "Middle", "c": "Central"}
_SPECIAL_SITE = {"txsd": "www.txs.uscourts.gov"}


def _table(text):
    return [entry.strip().split(" ", 1) for entry in text.replace("\n", "").split("|")]


def _all_courts():
    states = dict(_table(_STATES)) | _PLACES
    out = []
    for i, name in enumerate(_CIRCUITS, 1):
        out.append({"id": f"ca{i}", "group": "Federal appeals courts", "short": f"{name} Cir.",
                    "name": f"U.S. Court of Appeals, {name} Circuit", "site": f"https://www.ca{i}.uscourts.gov"})
    out.append({"id": "cadc", "group": "Federal appeals courts", "short": "D.C. Cir.",
                "name": "U.S. Court of Appeals, D.C. Circuit", "site": "https://www.cadc.uscourts.gov"})
    out.append({"id": "cafc", "group": "Federal appeals courts", "short": "Fed. Cir.",
                "name": "U.S. Court of Appeals, Federal Circuit", "site": "https://www.cafc.uscourts.gov"})
    for code, short in _table(_DISTRICTS):
        state, side = (code[:-1], "") if code[:-1] in states else (code[:-2], _SIDES[code[-2]])
        where = f"{side} District of {states[state]}" if side else f"District of {states[state]}"
        if code == "dcd":
            where = "District of Columbia"
        out.append({"id": code, "group": "Federal district courts", "short": short, "name": f"U.S. District Court, {where}",
                    "site": f"https://{_SPECIAL_SITE.get(code, f'www.{code}.uscourts.gov')}"})
    for code, name in _table(_STATES):
        of = "District of Columbia courts" if code == "dc" else f"{name} state courts"
        out.append({"id": f"state-{code}", "group": "State courts", "short": of, "name": of, "site": None})
    return out


@functools.lru_cache(maxsize=1)
def _load():
    data = json.loads((DATA / "rules.json").read_text(encoding="utf-8"))
    courts = {c["id"]: c for c in _all_courts() + data["courts"]}
    return data, courts


def _status(rule, on):
    if rule.get("effective") and rule["effective"] > on:
        return "upcoming"
    if rule.get("ended") and rule["ended"] <= on:
        return "ended"
    return "in force"


def _judges(court_id):
    seen = {}
    for r in _load()[0]["rules"]:
        if r["court"] == court_id and r.get("judge"):
            seen.setdefault(r["judge"], None)
    return sorted(seen, key=lambda n: _words(n.split(" (")[0])[-1])


def list_courts():
    """Every court that can be picked, with the judges whose own orders are on file."""
    data, courts = _load()
    counts = {}
    for r in data["rules"]:
        counts[r["court"]] = counts.get(r["court"], 0) + 1
    return {"checked": data["checked"], "rules": len(data["rules"]),
            "read": sum(r["source"]["read"] for r in data["rules"]),
            "courts": [c | {"judges": _judges(c["id"]), "rules": counts.get(c["id"], 0)} for c in courts.values()]}


def _words(text):
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))
    return re.findall(r"[a-z0-9]+", plain.lower()) or [""]


def find_court(wanted):
    """A court by id (txnd), abbreviation (N.D. Tex.) or name. Raises ValueError unless exactly one fits."""
    courts = _load()[1]
    key = "".join(_words(wanted))
    exact = [c for c in courts.values() if key in ("".join(_words(c[k])) for k in ("id", "short", "name"))]
    if len(exact) == 1:
        return exact[0]
    words = set(_words(wanted))
    near = [c for c in courts.values() if words <= set(_words(c["name"])) | set(_words(c["short"]))]
    if len(near) == 1:
        return near[0]
    if near:
        raise ValueError(f"“{wanted}” could be: {'; '.join(c['name'] for c in near[:8])}.")
    raise ValueError(f"No court called “{wanted}”. Try an abbreviation such as N.D. Tex.")


def find_judge(court_id, wanted):
    """The judge on file that `wanted` names (a surname is enough), or None when we hold no order of theirs."""
    words = {w for w in _words(wanted) if w not in ("judge", "hon", "honorable", "chief", "magistrate", "senior")}
    found = [j for j in _judges(court_id) if words and words <= set(_words(j))]
    if len(found) > 1:
        raise ValueError(f"“{wanted}” could be: {'; '.join(found)}.")
    return found[0] if found else None


def lookup(court, judge=None, on=None):
    """The AI rules on file for a court and, when given, a judge, on a date (today by default)."""
    data, _ = _load()
    c = find_court(court)
    on = datetime.date.fromisoformat(on).isoformat() if on else datetime.date.today().isoformat()
    who = find_judge(c["id"], judge) if judge else None
    mine = [r for r in data["rules"] if r["court"] == c["id"] and r.get("judge") in (None, who)]
    rules = [r | {"status": _status(r, on), "requires_label": REQUIRES[r["requires"]]} for r in mine]
    # the judge's own order first: it is the stricter, more specific one
    rules.sort(key=lambda r: ({"in force": 0, "upcoming": 1, "ended": 2}[r["status"]], r.get("judge") is None))
    in_force = [r for r in rules if r["status"] == "in force"]
    judges = _judges(c["id"])
    notes = []
    upcoming = [r for r in rules if r["status"] == "upcoming"]
    if not in_force and not upcoming:
        notes.append("Redline has no AI rule on file in force for this court. That is not the same as the court having "
                     "none: check its local rules, general orders and your judge's page before you file.")
    if judge and not who:
        notes.append(f"Redline has no order on file from a judge called “{judge}”. Check the judge's own page.")
    elif not judge and judges:
        notes.append(f"{len(judges)} {'judge' if len(judges) == 1 else 'judges'} here {'has' if len(judges) == 1 else 'have'} "
                     f"an order of their own on file. Pick yours to see it.")
    if any(not r["source"]["read"] for r in in_force):
        notes.append("Redline has not read every document listed here. Where it has not, it shows the link and no wording.")
    return {"court": c, "judge": who, "judge_asked": judge or None, "on": on, "checked": data["checked"],
            "judges": judges, "rules": rules, "notes": notes,
            "caution": "Judges change these orders without notice. Open the official document before you file. "
                       "This is not legal advice."}


def normalise(text):
    """Text reduced to what must match between a quote and its source: words and punctuation, not layout."""
    for a, b in (("“", '"'), ("”", '"'), ("‘", "'"), ("’", "'"), ("\u00ad", ""), ("–", "-"), ("—", "-"), ("\ufb01", "fi"), ("\ufb02", "fl")):
        text = text.replace(a, b)
    return re.sub(r"\s+", "", text)
