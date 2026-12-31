"""What later opinions say of a case: read by ingest/treatments.py, shown by redline/status.py."""
import gzip
import json
from collections import Counter

import pytest

from ingest import treatments as t
from redline import service, status
from redline.status import in_words


def finds(text, kind="majority"):
    return list(t.finds({"at": "x~1~2", "name": "State v. Later", "cites": ["9 F.3d 1"], "court": "5th Cir.",
                         "date": "2015-01-01", "p": [[kind, text]]}))


def tied(text):
    (f,) = finds(text)
    return f["of"][0]["text"], f["by"] and f["by"]["text"], t.kind_of(f)


@pytest.mark.parametrize("text, expected", [
    ("See Conley v. Gibson, 355 U.S. 41, 45-46, 78 S.Ct. 99, 2 L.Ed.2d 80 (1957), abrogated by Bell Atl. Corp. v. Twombly, "
     "550 U.S. 544 (2007).", ("355 U.S. 41", "550 U.S. 544", ("abrogated", ""))),
    ("City of Auburn v. Qwest, 260 F.3d 1160, 1172-73 (9th Cir.2001), overruled on other grounds by Sprint Telephony PCS, "
     "L.P. v. Cnty. of San Diego, 543 F.3d 571 (9th Cir.2008).", ("260 F.3d 1160", "543 F.3d 571", ("overruled", "other"))),
    ("Maden v. Emmons, 83 Ind. 331 (1882), overruled in part by Gillespie v. Rump, 163 Ind. 457, 72 N.E. 138 (1904).",
     ("83 Ind. 331", "163 Ind. 457", ("overruled", "part"))),
    # scanned "in part"
    ("Stone v. Ariz. Highway Comm’n, 93 Ariz. 384, 392, 381 P.2d 107, 112 (1963), overruled in pari by Grimm v. Ariz. Bd. "
     "of Pardons, 115 Ariz. 260 (1977).", ("93 Ariz. 384", "115 Ariz. 260", ("overruled", "part"))),
    # "Corp." and "Dept." do not end the sentence before the overruling case is named
    ("Smith v. Jones, 594 P.2d 38 (Alaska 1979), overruled by Dura Corp. v. Harned, 703 P.2d 396 (Alaska 1985).",
     ("594 P.2d 38", "703 P.2d 396", ("overruled", ""))),
    # a page's foot or a line number in the middle of the sentence, and a case named by one word
    ("Smith v. Jones, 594 P.2d 38 (Alaska 1979), overruled by -12- Dura Corp. v. Harned, 703 P.2d 396 (Alaska 1985).",
     ("594 P.2d 38", "703 P.2d 396", ("overruled", ""))),
    ("Gould v. Morgan, 907 F.3d 659, 668 (1st Cir. 2018), abrogated in part on other 10 grounds by Bruen, 597 U.S. 1.",
     ("907 F.3d 659", "597 U.S. 1", ("abrogated", "other"))),
    ("Fyock v. Sunnyvale, 779 F.3d 991, 998 (9th Cir. 2015), abrogated in other part by Bruen, 597 U.S. 1.",
     ("779 F.3d 991", "597 U.S. 1", ("abrogated", "other"))),
    ("Salem v. Holder, 647 F.3d 111 (4th Cir. 2011), abrogated in an irrelevant part by Moncrieffe, 569 U.S. 184.",
     ("647 F.3d 111", "569 U.S. 184", ("abrogated", "other"))),
    ("Roary v. State, 385 Md. 217, 867 A.2d 1095 (2005), is overruled.", ("385 Md. 217", None, ("overruled", ""))),
    ("In doing so, we overrule our decision in Jackson v. State, 276 Ga. 408 (577 SE2d 570) (2003).",
     ("276 Ga. 408", None, ("overruled", ""))),
    ("We disapprove In re Precious D., supra, 189 Cal.App.4th 1251, to the extent it is inconsistent with this opinion.",
     ("189 Cal.App.4th 1251", None, ("disapproved", "part"))),
])
def test_a_statement_is_tied_to_both_cases(text, expected):
    assert tied(text) == expected


@pytest.mark.parametrize("text", [
    "The State asks that we overrule Jackson v. State, 276 Ga. 408 (2003).",
    "We are bound by prior decisions unless or until we overrule them. United States v. Jordan, 635 F.3d 1181 (11th Cir. 2011).",
    "We overrule Martin’s fifth proposition of law on the authority of State v. Belton, 149 Ohio St.3d 165 (2016).",
    "We must overrule Bailies v. City Council of Des Moines, 127 Iowa 124, 102 N.W. 813, if they are to prevail.",
    "We overrule Double Diamond’s sole issue. For the facts, see Double Diamond, Inc. v. Hilco Elec. Coop., Inc., 127 S.W.3d 260 (2003).",
    "We overrule appellant’s sole issue. See Jackson v. Denno, 378 U.S. 368 (1964).",
    "Auer v. Robbins, 519 U.S. 452, 117 S.Ct. 905 (1997), should be overruled.",
    "People v. Gaskins, 825 P.2d 30 (Colo. 1992), abrogated on other grounds by Wells-Yates, ¶¶ 55-56; People v. Castillo, 2022 COA 20.",
    "People v. Gaskins, 825 P.2d 30 (Colo. 1992), abrogated on other grounds by Wells-Yates, ¶¶ 26-27). It weighs “the culpability of the offender.” People v. Session, 2020 COA 158.",
    "Jackson v. State, 276 Ga. 408 (2003), was not overruled by Smith v. State, 280 Ga. 1 (2005).",
])
def test_a_wish_or_another_thing_overruled_is_left_out(text):
    assert finds(text) == []


def test_a_dissent_cannot_announce_an_overruling_but_may_report_one():
    assert finds("We overrule Jackson v. State, 276 Ga. 408 (2003).", "dissent") == []
    assert len(finds("Smith v. Jones, 594 P.2d 38 (Alaska 1979), overruled by Doe v. Roe, 703 P.2d 396 (Alaska 1985).", "dissent")) == 1


def test_a_case_that_only_reports_the_change_is_not_the_overruler():
    (f,) = finds("United States v. Mozie, 752 F.3d 1271, 1283 (11th Cir. 2014), abrogated by statute on other grounds, Whyte, 928 F.3d 1317.")
    assert t.only_recognised(f)
    (f,) = finds("Library of Cong. v. Shaw, 478 U.S. 310 (1986), abrogated by statute on other grounds as recognized in "
                 "Landgraf v. USI Film Prods., 511 U.S. 244 (1994).")
    assert t.only_recognised(f)

    # Two more from the last hand check: the case that did it is named in short, and the next full citation is another's.
    (f,) = finds("Leon v. Juanita's Foods (2022) 85 Cal.App.5th 740, 752, overruled in part by Hohenshelt, at p. 349, which "
                 "applied a bright line, and Williams v. West Coast Hospitals, Inc. (2022) 86 Cal.App.5th 1054, 1074.")
    assert t.only_recognised(f)
    (f,) = finds("PMC, Inc. v. Saban Entertainment, Inc. (1996) 45 Cal.App.4th 579, disapproved on other grounds in Korea Supply, "
                 "[supra, 29 Cal.4th] at p. 1159. (Drink Tank Ventures LLC v. Real Soda (2021) 71 Cal.App.5th 528, 538.)")
    assert t.only_recognised(f)
    (f,) = finds("People v. Verdugo (2020) 44 Cal.App.5th 320, 336 abrogated on other grounds by Lewis, supra, 11 Cal.5th 952.")
    assert not t.only_recognised(f)


def test_an_unpublished_opinion_cannot_overrule_a_published_one():
    later = {**case("4th Cir.", None, 2019), "id": None, "cite": "776 F. App’x 106"}
    assert t.could_overrule(later, case("4th Cir.", "F3d:340:200", 2003)) is False
    assert t.could_overrule(later, case("D. Md.", "FSupp3d:1:1", 2015)) is not False


def case(court, id=None, year=1990):
    return {"id": id or "X:1:1", "court": court, "year": year}


@pytest.mark.parametrize("by, of, expected", [
    ("U.S.", "9th Cir.", True), ("9th Cir.", "U.S.", False), ("Wyo.", "U.S.", False), ("9th Cir.", "4th Cir.", False),
    ("9th Cir.", "9th Cir.", True), ("Fed.Cir.", "Fed. Cir.", True), ("9th Cir.", "D. Haw.", True), ("D. Haw.", "9th Cir.", False),
    ("Tex. Crim. App.", "Tenn. Crim. App.", False), ("Cal.", "Cal. Ct. App.", True), ("Cal.", "9th Cir.", True),
    ("9th Cir.", "Cal. Ct. App.", False), ("9th Cir.", "B.A.P. 9th Cir.", True), ("Fed. Cir.", "Ct. Cl.", True), ("", "Cal.", None),
    ("Cal. Dist. Ct. App.", "Cal.", False), ("Ind. App.", "Ind.", False), ("Ky.", "Ky. Ct. App.", True), ("Tex. App.", "Tex. App.", True),
    ("3d Cir.", "D.N.J.", True), ("N.J. Super. Ct. App. Div.", "Mercer Cty. Dist. Ct.", True), ("Montgomery Cty. C.P.", "Pa.", None),
    ("Tex. Crim. App.", "Tex. App.", True), ("Va.", "W. Va.", False), ("Cal.", "N.D. Cal.", True),
    ("S.D.", "S.D.", True), ("8th Cir.", "S.D.", False), ("Cal. Ct. App.", "9th Cir.", False),
])
def test_only_a_court_with_the_power_can_overrule(by, of, expected):
    assert t.could_overrule(case(by), case(of)) is expected


def test_the_old_fifth_circuit_binds_the_eleventh():
    assert t.could_overrule(case("11th Cir."), case("5th Cir.", year=1979)) is True
    assert t.could_overrule(case("11th Cir."), case("5th Cir.", year=1995)) is False


def test_most_opinions_decide_how_an_overruling_is_described_and_the_overruling_court_has_the_last_word():
    def said(kind, at, here=False):
        return {"by": {**case("Kan.", "Kan:2:2"), "name": "B", "cite": "2 Kan. 2"}, "verb": "overruled", "kind": kind, "here": here,
                "said": f"A, 1 Kan. 1, overruled {kind} by B, 2 Kan. 2", "src": [at, "C", ["3 Kan. 3"], "Kan.", "2001-01-01"]}
    assert t.row([said("other", "a"), said("other", "b"), said("", "c")])[5:8] == ["overruled", "other", 3]
    assert t.row([said("other", "a"), said("other", "b"), said("part", "c", here=True)])[6] == "part"


def test_the_data_file_is_well_formed():
    data = status.treatments()
    assert len(data) > 9000
    for case_id, rows in data.items():
        for by_id, name, cite, year, court, verb, kind, opinions, said, s_name, s_cite, s_year in rows:
            assert by_id != case_id and name and cite and opinions >= 1
            assert verb in ("overruled", "abrogated", "disapproved") and kind in ("", "part", "other")
            assert len(said) <= t.LONGEST + 5 and year <= s_year + 1


def only(text, **kw):
    (c,) = service.check_text(text, suggest=False, **kw)["citations"]
    return c


def test_a_circuit_case_overruled_by_its_own_circuit_is_shown_with_the_courts_sentence():
    c = only("City of Auburn v. Qwest Corp., 260 F.3d 1160 (9th Cir. 2001).")
    assert (c["verdict"], c["status"]) == ("VERIFIED", "overruled in part")
    assert "on other grounds by Sprint Telephony" in c["reason"] and "“" in c["reason"]
    by = c["overruled_by"][0]
    assert by["id"] == "F3d:543:571" and by["opinions"] > 1 and by["said_by"]["cite"]
    assert {"source": "F3d:543:571", "target": "F3d:260:1160", "type": "OVERRULES"} in c["evidence"]["edges"]
    json.dumps(c)


def test_a_filing_from_before_the_overruling_cited_good_law():
    c = only("City of Auburn v. Qwest Corp., 260 F.3d 1160 (9th Cir. 2001).", as_of=2005)
    assert c["status"] == "good law" and c["later"][0]["year"] == 2008 and "later" in c["reason"]


def test_the_supreme_court_list_and_the_courts_agree_on_one_overruling():
    c = only("Bowers v. Hardwick, 478 U.S. 186 (1986).")
    assert c["status"] == "overruled" and [o["id"] for o in c["overruled_by"]].count("US:539:558") == 1
    assert c["overruled_by"][0]["said"]


def test_the_words_shown_for_each_kind():
    o = {"name": "B", "cite": "2 F.3d 2", "year": 1999, "partial": True, "verb": "abrogated", "grounds": "other"}
    assert in_words(o) == "Abrogated on other grounds by B, 2 F.3d 2 (1999)."
    assert in_words({**o, "grounds": "", "verb": None, "partial": False}) == "Overruled by B, 2 F.3d 2 (1999)."


def test_a_disapproved_case_is_a_caution_not_an_overruling(monkeypatch):
    row = [None, "Holy Cross v. Wolf", "44 S.W.3d 562", 2001, "Tex.", "disapproved", "", 1, "X, disapproved by Holy Cross",
           "Y", "1 S.W.3d 1", 2002]
    monkeypatch.setattr(status, "treatments", lambda: {"F3d:925:1291": [row]})
    c = status.status_of(service.store(), {"id": "F3d:925:1291"})
    assert c["status"] == "caution" and c["reason"].startswith("Disapproved by Holy Cross v. Wolf")


@pytest.fixture(scope="module")
def look(tmp_path_factory):
    return t._Lookup(tmp_path_factory.mktemp("seen") / "seen.json")


AUBURN = "City of Auburn v. Qwest Corp., 260 F.3d 1160 (9th Cir. 2001), overruled on other grounds by "


def test_an_overruler_named_in_short_form_is_found_by_its_name_and_page(look):
    out, why = t.gather(finds(AUBURN + "Sprint Telephony, 543 F.3d at 578."), look)
    assert out["F3d:260:1160"][0][:3] == ["F3d:543:571", "Sprint Telephony PCS, L.P. v. County of San Diego", "543 F.3d 571"]
    assert t.gather(finds(AUBURN + "Twombly, 543 F.3d at 578."), look)[0] == {}


def test_one_opinion_alone_does_not_overrule_a_supreme_court_case(look):
    text = "Preiser v. Rodriguez, 411 U.S. 475 (1973), overruled on other grounds by Heck v. Humphrey, 512 U.S. 477 (1994)."
    (f,) = finds(text)
    another = {**f, "src": ["x~2~3", *f["src"][1:]]}
    assert t.gather([f], look)[0] == {} and list(t.gather([f, another], look)[0]) == ["US:411:475"]


def test_a_claim_checked_by_hand_and_wrong_is_left_out(look):
    (f,) = finds("Solem v. Helm, 463 U.S. 277 (1983), overruled by Harmelin v. Michigan, 501 U.S. 957 (1991).")
    out, why = t.gather([f, {**f, "src": ["x~2~3", *f["src"][1:]]}], look)
    assert out == {} and why["checked by hand and wrong"] == 2


def test_a_newer_case_cannot_be_overruled_by_an_older_one(look):
    out, why = t.gather(finds("Sprint Telephony PCS, L.P. v. County of San Diego, 543 F.3d 571 (9th Cir. 2008), overruled by "
                              "City of Auburn v. Qwest Corp., 260 F.3d 1160 (9th Cir. 2001)."), look)
    assert out == {} and why["the years do not fit"] == 1


def test_the_next_case_in_the_list_is_not_a_parallel_citation_of_the_overruler():
    (f,) = finds("Ciaffone v. District Court, 113 Nev. 1165 (1997), overruled on other grounds by Leibowitz v. Dist. Ct., 119 Nev. "
                 "523, 78 P.3d 515 (2003), and Waid v. Dist. Ct., 121 Nev. 605 (2005).")
    assert [c["text"] for c in f["by"]["also"]] == ["78 P.3d 515"]


def test_recent_overrulings_are_added_and_nothing_known_is_lost(tmp_path, monkeypatch, capsys):
    """CourtListener's opinions add rows. A bare "are overruled" (exceptions) and a held-out opinion do not. An older
    overruling counts when the overruling case is verified and the overruled one is not on the list."""
    old = {"X:1:1": [["X:2:2", "Old v. Old", "2 F.3d 2", 1995, "9th Cir.", "overruled", "", 3, "said", "Old v. Old", "2 F.3d 2", 1995]]}
    known = tmp_path / "known.json.gz"
    known.write_bytes(gzip.compress(json.dumps(old).encode()))
    monkeypatch.setattr(t, "OUT", known)
    clusters = [n for n in range(1, 400) if not t.held_out(n)][:4]
    out_of_sight = next(n for n in range(1, 400) if t.held_out(n))
    says = {clusters[0]: "Jackson v. State, 9 F.3d 1 (9th Cir. 1993), abrogated by Doe v. Roe, 900 F.3d 5 (9th Cir. 2021).",
            clusters[1]: "The objections of the company in Smith v. Jones, 8 F.3d 1 (9th Cir. 1993), are overruled.",
            clusters[2]: "Bell v. Bell, 7 F.3d 1 (9th Cir. 1993), overruled by Hall v. Hall, 100 F.3d 5 (9th Cir. 1996).",
            clusters[3]: "Old v. Older, 5 F.3d 1 (9th Cir. 1993), overruled by Unknown v. Unknown, 101 F.3d 5 (9th Cir. 1996).",
            out_of_sight: "Cole v. Cole, 6 F.3d 1 (9th Cir. 1993), overruled by Poe v. Poe, 901 F.3d 5 (9th Cir. 2022)."}
    (tmp_path / "found").mkdir()
    (tmp_path / "found" / "courtlistener~0.json").write_text(json.dumps(
        [f for n, text in says.items() for f in t.finds({"at": n, "name": "", "cites": [], "court": "", "date": "", "p": [["", text]]})]))
    monkeypatch.setattr(t, "_about", lambda clusters: ({n: ("Later v. Later", "2023-01-01") for n in says}, {}))
    seen = []
    monkeypatch.setattr(t, "gather", lambda use, look: (seen.append([f["of"][0]["text"] for f in use]) or {
        f["of"][0]["text"]: [["" if "Unknown" in f["by"]["name"] else "X:9:9", f["by"]["name"], f["by"]["text"], f["by"]["year"], "9th Cir.", *t.kind_of(f), 1, f["said"], "Later v. Later", "", 2023]]
        for f in use}, Counter()))
    t.recent(tmp_path, tmp_path / "new.json.gz")
    new = json.loads(gzip.decompress((tmp_path / "new.json.gz").read_bytes()))
    assert seen == [["9 F.3d 1"], ["6 F.3d 1"], ["7 F.3d 1", "5 F.3d 1"], []]
    assert new.keys() == {"X:1:1", "9 F.3d 1", "7 F.3d 1"} and new["X:1:1"] == old["X:1:1"]
    assert "held out: 1 cases" in capsys.readouterr().out


def test_an_opinion_without_a_citation_is_quoted_by_name_and_year():
    o = {"verb": "abrogated", "partial": False, "name": "Doe v. Roe", "cite": "900 F.3d 5", "year": 2021, "opinions": 1, "said": "words",
         "said_by": {"name": "Later v. Later", "cite": "", "year": 2023}}
    assert "Later v. Later (2023): " in in_words(o)


@pytest.mark.parametrize("brief, status_, by", [
    ("Adair v. United States, 208 U.S. 161 (1908).", "overruled", "Lincoln Federal Labor Union"),
    ("Hawkins v. United States, 358 U.S. 74 (1958).", "overruled", "Trammel v. United States"),
    ("Colegrove v. Green, 328 U.S. 549 (1946).", "overruled in part", "Wesberry v. Sanders"),
    ("Hildwin v. Florida, 490 U.S. 638 (1989).", "overruled", "Hurst v. Florida, 577 U.S. 92 (2016)"),
])
def test_a_case_on_congress_s_table_is_overruled_and_no_court_is_quoted(brief, status_, by):
    (c,) = service.check_text(brief)["citations"]
    assert c["status"] == status_ and by in c["reason"]
    assert "Congressional Research Service" in c["reason"] and "“" not in c["reason"]


def test_every_case_on_congress_s_table_that_redline_verifies_is_overruled():
    good, seen = [], 0
    for line in t.CONGRESS.read_text(encoding="utf-8").splitlines()[1:]:
        name, cite, year = line.split("\t")[:3]
        for c in service.check_text(f"{name}, {cite} ({year}).", suggest=False)["citations"]:
            if c["verdict"] == "VERIFIED":
                seen += 1
                good += [cite] if "overruled" not in c["status"] else []
    assert seen > 270 and good == []


def test_a_case_cited_from_two_reporters_is_one_overruling():
    def said(id, cite, kind, n):
        return {"by": {"id": id, "name": "Muldrow v. City of St. Louis", "cite": cite, "year": 2024, "court": "U.S."}, "kind": kind, "src": [n]}
    joined = t._joined({"US:601:346": [said("US:601:346", "601 U.S. 346", "other", 1)],
                        "SCt:144:967": [said("SCt:144:967", "144 S. Ct. 967", "other", 2), said("SCt:144:967", "144 S. Ct. 967", "", 3)]})
    assert list(joined) == ["US:601:346"] and {s["by"]["cite"] for s in joined["US:601:346"]} == {"601 U.S. 346"} and len(joined["US:601:346"]) == 3


def test_two_cases_against_the_same_government_are_two_overrulings():
    assert t._same("United States v. Lopez", 2026) != t._same("United States v. Gomez", 2026)
    assert t._same("Commonwealth v. Small", 2020) != t._same("Commonwealth v. Hill", 2020)
    assert t._same("Muldrow v. City of St. Louis, Missouri", 2024) == t._same("Muldrow v. City of St. Louis", 2024)


@pytest.mark.parametrize("cite, year, mistyped", [
    ("142 U.S. 2111", 2022, True), ("261 A.2d 381", 2021, True), ("597 U.S. 1", 2022, False), ("142 S. Ct. 2111", 2022, False),
    ("261 A.3d 381", 2021, False), ("886 S.E.2d 393", 2023, False), ("410 U.S. 113", 1973, False)])
def test_a_citation_that_cannot_be_from_that_year_is_not_repeated(cite, year, mistyped):
    assert t._mistyped(cite, year) is mistyped


def test_an_overruling_case_with_parallel_citations_can_be_verified(tmp_path):
    (f,) = finds("Conley v. Gibson, 355 U.S. 41 (1957), abrogated by Bell Atl. Corp. v. Twombly, 550 U.S. 544, 127 S. Ct. 1955 (2007).")
    assert isinstance(f["by"]["also"], list) and f["by"]["also"]
    assert t._Lookup(tmp_path / "seen.json")(f["by"])["id"] == "US:550:544"


def test_a_state_case_known_only_by_a_westlaw_number_does_not_overrule_a_federal_one(tmp_path):
    f = {"src": ["courtlistener~1", "Later v. Later", ["700 S.W.3d 1"], "", "2025-01-01"]}
    told = finds("United States v. Garrett, 24 F.4th 485 (5th Cir. 2022), abrogated on other grounds by Floyd v. State, "
                 "No. PD-1048-23, 2024 WL 4757855 (Tex. Crim. App. Nov. 13, 2024).")
    out, why = t.gather([{**told[0], **f}], t._Lookup(tmp_path / "seen.json"))
    assert out == {} and why["that court could not overrule it"] == 1
