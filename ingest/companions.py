"""Cases the Supreme Court decided in one opinion under another case's name.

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
