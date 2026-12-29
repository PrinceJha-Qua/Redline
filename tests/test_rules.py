"""Court AI rules: no wording without a source that says it, and no gap that reads like an all-clear."""
import json

import pytest

from redline import rules

DATA = json.loads((rules.DATA / "rules.json").read_text(encoding="utf-8"))
READ = [r for r in DATA["rules"] if r["source"]["read"]]


@pytest.mark.parametrize("rule", READ, ids=lambda r: r["id"])
def test_every_quoted_word_is_in_the_stored_source(rule):
    source = rules.normalise((rules.DATA / "sources" / f"{rule['id']}.txt").read_text(encoding="utf-8"))
    assert rule["quote"], "a rule that was read shows what it says"
    for text in rule["quote"] + [w["text"] for w in rule["wording"]]:
        assert rules.normalise(text) in source


def test_a_document_that_was_not_read_never_has_wording():
    unread = [r for r in DATA["rules"] if not r["source"]["read"]]
    assert unread
    for r in unread:
        assert not r["quote"] and not r["wording"], r["id"]


def test_the_quote_check_catches_a_dropped_word():
    rule = next(r for r in READ if r["id"] == "cand-lin")
    source = rules.normalise((rules.DATA / "sources" / "cand-lin.txt").read_text(encoding="utf-8"))
    changed = rule["quote"][0].replace("is not prohibited", "is prohibited")
    assert changed != rule["quote"][0] and rules.normalise(changed) not in source


def test_rules_are_well_formed():
    _, courts = rules._load()
    ids = [r["id"] for r in DATA["rules"]]
    assert len(ids) == len(set(ids))
    for r in DATA["rules"]:
        assert r["court"] in courts and r["requires"] in rules.REQUIRES and r["url"].startswith("https://"), r["id"]


def test_florida_signature_rule_and_the_bar_on_extra_requirements():
    r = rules.lookup("Florida state courts", on="2026-12-27")
    assert [x["requires"] for x in r["rules"]] == ["signature", "bars_extra"]
    assert "(D) the legal authorities identified exist and are accurately cited." in r["rules"][0]["quote"]
    before = rules.lookup("state-fl", on="2026-06-14")
    assert {x["status"] for x in before["rules"]} == {"upcoming"}


def test_a_new_rule_is_upcoming_until_its_first_day():
    assert rules.lookup("state-tx", on="2026-12-31")["rules"][0]["status"] == "upcoming"
    assert rules.lookup("state-tx", on="2027-01-01")["rules"][0]["status"] == "in force"


def test_the_judges_own_order_comes_before_the_court_wide_rule():
    r = rules.lookup("E.D. Tex.", "Judge Crone")
    assert [x["id"] for x in r["rules"]] == ["txed-crone", "txed"]
    assert [x["id"] for x in rules.lookup("E.D. Tex.")["rules"]] == ["txed"]


def test_a_gap_is_never_an_all_clear():
    r = rules.lookup("D. Wyo.")
    assert r["rules"] == [] and "not the same as the court having none" in r["notes"][0]
    r = rules.lookup("N.D. Ill.")
    assert "4 judges here have an order of their own on file" in " ".join(r["notes"])
    r = rules.lookup("E.D. Tex.", "Nobody")
    assert r["judge"] is None and "no order on file from a judge called “Nobody”" in " ".join(r["notes"])


@pytest.mark.parametrize("wanted, court", [("N.D. Tex.", "txnd"), ("ndtex", "txnd"), ("SDNY", "nysd"), ("fifth circuit", "ca5"),
                                           ("Northern District of California", "cand"), ("Bankr. S.D. Cal.", "casb")])
def test_courts_are_found_the_way_lawyers_write_them(wanted, court):
    assert rules.find_court(wanted)["id"] == court


def test_an_unclear_court_is_asked_about_not_guessed():
    with pytest.raises(ValueError, match="could be"):
        rules.find_court("Texas")
    with pytest.raises(ValueError, match="No court called"):
        rules.find_court("Narnia")


def test_accents_and_surnames():
    assert rules.find_judge("cand", "Martinez-Olguin") == "Araceli Martínez-Olguín"
    assert rules.find_judge("cod", "Magistrate Judge Prose") == "Susan Prose (Magistrate Judge)"


def test_every_federal_district_can_be_picked():
    courts = rules.list_courts()["courts"]
    assert sum(c["group"] == "Federal district courts" for c in courts) == 94
    assert sum(c["group"] == "State courts" for c in courts) == 51


def test_api_and_page(client):
    assert client.get("/rules").status_code == 200
    assert client.get("/api/courts").json()["rules"] == len(DATA["rules"])
    r = client.get("/api/court-rules", params={"court": "gand", "judge": "Johnson"}).json()
    assert r["rules"][0]["wording"][0]["text"].startswith("This document was generated with the assistance of [identify AI tool name].")
    assert client.get("/api/court-rules", params={"court": "Texas"}).status_code == 422
    assert client.get("/api/court-rules", params={"court": "txnd", "on": "tomorrow"}).status_code == 422
