"""Cases the Supreme Court decided in one opinion under another case's name. An empty list: there are some, and their names are not known.

"Alberts v. California, 354 U.S. 476" is right, although the page says Roth v. United States: the opinion's first footnote
reads "Together with No. 61, Alberts v. California". Redline's page maps hold one name per opinion, so without this list a
correct citation would look like one with the wrong name.

    python -m ingest.companions      reads every U.S. volume the Caselaw Access Project has, writes data/companions.json
"""
import json
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .opinions import volume

OUT = Path(__file__).resolve().parents[1] / "data" / "companions.json"
_MARKS = re.compile(r"\x01\d+\x02|[\x01-\x04]")
_NOTE = re.compile(r"\bTogether with\s+((?:the following cases?:?\s*)?(?:\(?\d\)?\s*)?Nos?\.[^\n]{5,1500})")
# "No. 61, Alberts v. California, appeal from", "No. 39, Original, X v. Y, on certiorari to"
_CASE = re.compile(r"(?:Nos?\.\s*[\dA-Z][^,;]{0,40}(?:,\s*(?:Misc\.|Original|Orig\.|O\. T\. \d{4}))*,\s*|(?:and|;)\s+)"
                   r"((?:[A-Z][^;]{0,160}?)\sv\.\s[A-Z][^;]{0,160}?)(?=,\s*(?:also\s+)?(?:on\s+)?(?:appeal|certiorari|writ|petition|cert\.|error|argued|the same|same)|\s*;|\.\s*$|\.\s+[A-Z]|,\s+and\s+No)")


# Named in the opinion's heading or known by another name, not in a "Together with" footnote.
ALSO = {
    "US:46:504": ["Peirce v. New Hampshire", "Fletcher v. Rhode Island"],  # Thurlow v. Massachusetts, the License Cases
    "US:88:503": ["Kieley v. McGlynn"],                             # Case of Broderick's Will
    "US:244:12": ["North German Lloyd v. Guaranty Trust Co."],      # The Kronprinzessin Cecilie
    "US:400:112": ["Texas v. Mitchell", "United States v. Arizona", "United States v. Idaho"],  # Oregon v. Mitchell
    "US:419:102": ["Blanchette v. Connecticut General Insurance Corps."],  # Regional Rail Reorganization Act Cases
    "US:327:114": ["Smith v. United States"],                       # Estep v. United States, "No. 66 ... No. 292"
    "US:331:704": ["Harrison v. Greyvan Lines, Inc."],              # United States v. Silk: "the above two cases"
    "US:344:443": ["Daniels v. Allen", "Speller v. Allen"],         # Brown v. Allen
    "US:346:587": ["Commercial Pictures Corp. v. Regents"],         # Superior Films, Inc. v. Department of Education
    "US:324:697": ["Dize v. Maddrix", "Arsenal Building Corp. v. Greenberg"],  # Brooklyn Savings Bank v. O'Neil
    "US:329:338": ["Dodez v. United States"],                       # Gibson v. United States
    "US:334:742": ["Pownall v. United States", "Alexander Wool Combing Co. v. United States"],  # Lichter v. United States
    "US:95:557": ["West St. Louis Savings Bank v. Parmalee"],       # West St. Louis Savings Bank v. Shawnee County Bank
    "US:346:441": ["United States v. Denmark", "United States v. Braun"],  # United States v. Five Gambling Devices
    "US:191:416": ["United States Fidelity & Guaranty Co. v. United States", "U. S. F. & G. Co. v. United States"],  # Guaranty Co. v. Pressed Brick Co.
    "US:347:483": ["Briggs v. Elliott", "Davis v. County School Board of Prince Edward County", "Gebhart v. Belton"],  # Brown v. Board of Education
    "US:349:294": ["Briggs v. Elliott", "Davis v. County School Board of Prince Edward County", "Gebhart v. Belton", "Bolling v. Sharpe"],
    "US:354:298": ["Schneiderman v. United States", "Richmond v. United States"],  # Yates v. United States
    "US:355:339": ["Giglio v. United States", "Livorsi v. United States"],  # Lawn v. United States
    # After the Caselaw Access Project's text ends
    "US:573:373": ["United States v. Wurie"],                       # Riley v. California
    "US:573:682": ["Conestoga Wood Specialties Corp. v. Burwell"],  # Burwell v. Hobby Lobby Stores, Inc.
    "US:576:644": ["Tanco v. Haslam", "DeBoer v. Snyder", "Bourke v. Beshear"],  # Obergefell v. Hodges
    "US:584:453": ["New Jersey Thoroughbred Horsemen's Association, Inc. v. National Collegiate Athletic Association"],  # Murphy v. NCAA
    "US:584:497": ["Ernst & Young LLP v. Morris", "National Labor Relations Board v. Murphy Oil USA, Inc."],  # Epic Systems Corp. v. Lewis
    "US:588:684": ["Lamone v. Benisek"],                            # Rucho v. Common Cause
    "US:590:644": ["Altitude Express, Inc. v. Zarda", "R.G. & G.R. Harris Funeral Homes, Inc. v. Equal Employment Opportunity Commission"],  # Bostock
    "US:591:848": ["Trump v. Deutsche Bank AG"],                    # Trump v. Mazars USA, LLP
    "US:593:659": ["Texas v. California"],                          # California v. Texas
    "US:598:175": ["Securities and Exchange Commission v. Cochran"],  # Axon Enterprise, Inc. v. FTC
    "US:599:255": ["Cherokee Nation v. Brackeen", "Texas v. Haaland", "Brackeen v. Haaland"],  # Haaland v. Brackeen
    "US:599:555": ["Department of the Interior v. Navajo Nation"],  # Arizona v. Navajo Nation
    "US:600:181": ["Students for Fair Admissions, Inc. v. University of North Carolina"],  # SFFA v. Harvard
    "US:603:369": ["Relentless, Inc. v. Department of Commerce"],   # Loper Bright Enterprises v. Raimondo
    "US:603:707": ["NetChoice, LLC v. Paxton"],                     # Moody v. NetChoice, LLC
    "US:604:56": ["Firebaugh v. Garland"],                          # TikTok Inc. v. Garland
    "US:395:85": ["YMCA v. United States"],                         # National Board of Young Men's Christian Assns. v. United States
}


def names(text):
    """The case names in a "Together with" footnote."""
    out = []
    for note in _NOTE.finditer(" ".join(_MARKS.sub("", text).split(" "))):
        said = re.sub(r"\s+", " ", note.group(1))
        for m in _CASE.finditer(said):
            for piece in re.split(r"(?:^|,?\s*(?:and\s+)?)Nos?\.\s*[\w\-–]+(?:,\s*(?:Misc\.|Original|Orig\.))*,\s*", m.group(1)):
                piece = re.split(r",\s*(?:also|both|all|each|on)\b", piece)[0]
                out.append(re.sub(r"\s+et al\.?(?=\s|$|,)", "", piece).replace(",,", ",").strip(" ,."))
    return tidy(out)


_COUNSEL = re.compile(r"argued the causes?|filed (?:a|the) briefs?|on the briefs?|submitted|Together with")
_DOCKETS = re.compile(r"\bNos?\. ?(\d+(?:(?:, and |, | and )\d+)*)")


def several(text):
    """Whether counsel are listed for more than one docket: "argued the cause for petitioner in No. 9 ... for petitioners in No. 10". The
    project's scans of volumes 318 to 357 lack most "Together with" footnotes, so such an opinion decided cases whose names are not known."""
    text = _MARKS.sub("", text)[:3500]
    if not re.match(r"[^\n]{3,300}? v\.", text):
        return False  # a list of orders, or an original case
    head = text[:max([m.end() for m in _COUNSEL.finditer(text)] or [0]) + 250]
    found = set()
    for m in _DOCKETS.finditer(head):
        before = head[max(0, m.start() - 40):m.start()]
        if re.search(r"\b(?:in|for|and)\s$", before) or m.start() < 400 and re.search(r"[.\n]\s?$", before):
            found |= set(re.findall(r"\d+", m.group(1)))
    return len(found) > 1


def tidy(found):
    """Names without a docket number left in front, and without those cut off at "v. U"."""
    found = [re.sub(r"^No\. .{1,30}?, (?=[A-Z][a-z])(?!Original)", "", n) for n in found]
    return [n for n in dict.fromkeys(found) if len(n) < 200 and re.search(r"\sv\.\s+\S\S", n)]


def _one(number):
    found = {}
    try:
        for case_id, _, parts in volume(f"US:{number}"):
            text = "\n".join([p["text"] for p in parts] + [n["text"] for p in parts for n in p["notes"]])
            if there := names(text):
                found[case_id] = there
            elif parts and several(parts[0]["text"]):
                found[case_id] = []  # decided with others, and their names are not known
    except LookupError as e:
        return number, None, str(e)
    return number, found, None


def main(first=1, last=572):
    out, missing = {}, []
    with ProcessPoolExecutor(4) as pool:
        for number, found, problem in pool.map(_one, range(first, last + 1)):
            if problem:
                missing.append(number)
            out.update(found or {})
    for case_id, there in ALSO.items():
        out[case_id] = list(dict.fromkeys([*out.get(case_id, []), *there]))
    print(f"{len(out)} opinions name {sum(map(len, out.values()))} cases decided with them; no text for volumes {missing or 'none'}")
    OUT.write_text(json.dumps(out, indent=0, ensure_ascii=False, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main(*map(int, sys.argv[1:3]))
