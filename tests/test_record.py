"""The proof record: what it holds, and what a rerun catches."""
import copy
import io
import json
import logging
import shutil
import sqlite3
from pathlib import Path

import pytest

from redline import cli, record, record_pdf, service
from redline.store import Store, recording
from redline.verify import page_map

from .test_privacy import no_network  # noqa: F401
from .test_small_store import small_store  # noqa: F401  (a store with other data)

BRIEFS = Path(__file__).parent / "fixtures" / "briefs"
SAMPLE = Path(__file__).resolve().parents[1] / "bench" / "samples" / "ai_brief.docx"
SECRET = "Zyxwvut Privileged Strategy Memo 4417"
BRIEF = (f"{SECRET}. The limitations period was tolled. Varghese v. China Southern Airlines Co., 925 F.3d 1339, 1345 "
         "(11th Cir. 2019). See Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984); Celotex Corp. v. Catrett, "
         "477 U.S. 317 (1986). Later, Celotex, 477 U.S. at 322. But see Doe v. Roe, 982 N.E.4th 701 (2019); "
         "New v. Case, 999 F.4th 100 (2d Cir. 2041).")
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture(scope="module")
def made():
    return record.build(service.store(), BRIEF, name="brief.txt", file_bytes=BRIEF.encode())


@pytest.fixture
def rec(made):
    return copy.deepcopy(made)


def resealed(r):
    """What a careful forger does: edit, then recompute the id."""
    r["id"] = record.record_id(r)
    return r


def rerun(r, text=None, store=None):
    return record.rerun(store or service.store(), record.load(json.dumps(r).encode()), text)


# ---- what a record holds ----------------------------------------------------------------------------

def test_a_fabricated_citation_names_the_real_case_on_the_page(rec):
    c = rec["citations"][0]
    assert c["verdict"] == "FABRICATED"
    real = c["real_case"]
    assert (real["name"], real["first_page"], real["last_page"]) == ("J.D. v. Azar", 1291, 1349)
    assert real["link"] == "https://www.courtlistener.com/c/F.3d/925/1291/"
    around = c["page_map"]
    assert around["before"]["first_page"] < 1291 and around["after"]["first_page"] >= 1349
    assert around["on"][0]["id"] == real["id"]


def test_every_answer_carries_its_queries_and_rows(rec):
    for c in rec["citations"]:
        if c["cited"]["reporter"] in ("U.S.", "F.3d"):
            assert c["steps"], c["cited"]["text"]
        for s in c["steps"]:
            assert s["params"] and s["sql"].lstrip().startswith(("SELECT", "WITH")) and len(s["sha256"]) == 64
    page_rows = [s["rows"] for s in rec["citations"][0]["steps"] if s["params"].get("page") == 1339 and s.get("rows")]
    assert any(row["name"] == "J.D. v. Azar" for rows in page_rows for row in rows)


def test_the_record_never_holds_the_brief(rec):
    assert SECRET not in json.dumps(rec)
    assert "limitations period" not in json.dumps(rec)


def test_a_verified_case_says_which_pages_it_runs_from():
    c = service.check_text("Celotex Corp. v. Catrett, 477 U.S. 317 (1986).")["citations"][0]
    assert (c["case"]["first_page"], c["case"]["last_page"]) == (317, 339)


def test_page_map(small_store):  # noqa: F811
    m = page_map(small_store, "US:100", 40)
    assert (m["before"]["id"], [c["id"] for c in m["on"]], m["after"]) == ("US:100:1", ["US:100:30"], None)
    m = page_map(service.store(), "F3d:925", 1339)
    assert m["before"]["last_page"] <= 1291 and m["on"][0]["name"] == "J.D. v. Azar"


def test_a_case_known_only_from_citations_says_so_and_links_nowhere(rec):
    assert record.public_link({"cite": "12 F.4th 100", "cluster": 5123}) == "https://www.courtlistener.com/opinion/5123/case/"
    assert record.public_link({"cite": "12 F.4th 100", "attested": 7}) is None
    from pypdf import PdfReader
    c = rec["citations"][0]
    c["real_case"].update(attested=7, link=None)
    c["page_map"]["on"][0].update(sure_last=1340)
    text = " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(record_pdf.render(rec))).pages).split())
    assert "Known from 7 later opinions" in text and "pages 1291 to at least 1340" in text


def test_recording_is_only_on_inside_its_block():
    s = service.store()
    with recording() as log:
        s.query("SELECT name FROM every_case WHERE n = (SELECT n FROM walked WHERE id = :id)", {"id": "US:410:113"})
    s.query("SELECT name FROM every_case WHERE n = (SELECT n FROM walked WHERE id = :id)", {"id": "US:467:837"})
    assert [rows[0]["name"] for _, _, rows in log] == ["Roe v. Wade"]


# ---- a rerun reproduces an honest record --------------------------------------------------------------

def test_an_honest_record_is_reproduced(rec):
    r = rerun(rec, BRIEF)
    assert r["ok"] and r["counts"]["reproduced"] == len(rec["citations"]) == r["brief"]["in_brief"]
    assert r["checks"]["same_data"] and r["checks"]["same_rules"] and r["brief"]["same_text"]


@pytest.mark.parametrize("name", ["chevron", "clean", "mata", "mixed", "state"])
def test_every_fixture_brief_is_reproduced(name):
    text = (BRIEFS / f"{name}.txt").read_text()
    r = rerun(record.build(service.store(), text, as_of=2023), text)
    assert r["ok"] and set(k for k, n in r["counts"].items() if n) == {"reproduced"}


def test_the_filing_year_is_part_of_the_question():
    r = record.build(service.store(), "Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984).", as_of=2023)
    assert r["citations"][0]["status"] == "good law" and rerun(r)["ok"]
    r["document"]["as_of"] = None
    assert not rerun(resealed(r))["ok"]


def test_reflowed_text_is_the_same_brief(rec):
    assert rerun(rec, BRIEF.replace(". ", ".\n"))["brief"]["same_text"]


# ---- and catches one that is not ----------------------------------------------------------------------

def test_an_edited_verdict_is_caught_even_when_resealed(rec):
    c = rec["citations"][0]
    c.update(verdict="VERIFIED", status="good law", reason="Varghese, 925 F.3d 1339. Good law.")
    rec["summary"].update(fabricated=1, verified=4)
    r = rerun(resealed(rec))
    assert not r["ok"] and r["checks"]["id_matches"]
    assert r["citations"][0]["result"] == "changed" and r["citations"][0]["verdict"] == "FABRICATED"
    assert r["citations"][0]["recorded"]["verdict"] == "VERIFIED"


@pytest.mark.parametrize("edit", [
    lambda c: c.update(reason="The court never decided this."),
    lambda c: c["real_case"].update(name="Varghese v. China Southern Airlines"),
    lambda c: c["steps"][0].update(sha256="0" * 64),
    lambda c: c.update(warnings=["Sanctioned before."]),
    lambda c: c.update(note="added by hand"),
])
def test_any_edit_to_an_answer_is_caught_on_the_same_data(rec, edit):
    edit(rec["citations"][0])
    r = rerun(resealed(rec))
    assert not r["ok"] and r["citations"][0]["result"] == "changed"


def test_a_record_cannot_quote_one_citation_and_check_another(rec):
    rec["citations"][0]["cited"].update(page=1291, page_text="1291", name="J.D. v. Azar", parties="J.D. v. Azar")
    r = rerun(resealed(rec))
    assert not r["ok"] and r["citations"][0]["result"] == "altered"


def test_a_second_reading_of_the_parties_is_shown(rec):
    rec["citations"][0]["cited"]["parties"] = "J.D. v. Azar"  # would make the names agree
    assert rerun(resealed(rec))["citations"][0]["also_read_as"] == "J.D. v. Azar"


def test_a_dropped_citation_is_caught_with_the_brief(rec):
    del rec["citations"][0]
    for i, c in enumerate(rec["citations"], 1):
        c["n"] = i
    rec["summary"] = record._summary(rec["citations"])
    assert rerun(resealed(rec))["ok"]  # the answers left are true...
    r = rerun(rec, BRIEF)
    assert not r["ok"] and r["brief"]["missing"] == ["925 F.3d 1339"]  # ...and the brief shows what is gone


def test_an_unsealed_edit_and_wrong_totals_are_caught(rec):
    rec["created"] = "2020-01-01T00:00:00Z"
    r = rerun(rec)
    assert not r["ok"] and not r["checks"]["id_matches"] and r["counts"]["changed"] == 0
    rec["summary"]["fabricated"] = 0
    assert not rerun(resealed(rec))["checks"]["summary_matches"]


def test_nothing_in_the_record_is_executed(rec, monkeypatch):
    s, ran = service.store(), []
    real = s.query
    monkeypatch.setattr(s, "query", lambda q, p=None: ran.append(q) or real(q, p))
    rec["citations"][0]["steps"][0]["sql"] = "DELETE FROM printed"
    rec["citations"][4]["cited"]["phantom"] = "Written by the record."
    with pytest.raises(record.RecordError):  # an unknown field in what gets re-read is refused
        rerun(resealed(rec), store=s)
    del rec["citations"][4]["cited"]["phantom"]
    assert not rerun(resealed(rec), store=s)["ok"]
    assert ran and not any("DELETE" in q for q in ran)


# ---- on other data --------------------------------------------------------------------------------------

def test_the_same_answers_on_other_data_hold(rec):
    rec["data"]["fingerprint"] = "1" * 64
    rec["citations"][0]["steps"][0]["sha256"] = "2" * 64  # the rows changed, the answer did not
    r = rerun(resealed(rec))
    assert r["ok"] and r["citations"][0]["result"] == "holds" and r["citations"][1]["result"] == "reproduced"


def test_data_that_can_now_answer_is_not_a_contradiction(small_store):  # noqa: F811
    text = "Gamma Corp. v. Delta, 100 U.S. 30 (1950)."
    old = record.build(small_store, text)
    assert rerun(old, text, small_store)["counts"]["reproduced"] == 1
    old["citations"][0].update(verdict="UNVERIFIABLE", status=None, real_case=None)
    old["summary"] = record._summary(old["citations"])
    assert not rerun(resealed(old), text, small_store)["ok"]  # on the same data it is simply wrong
    old["data"]["fingerprint"] = "0" * 64
    r = rerun(resealed(old), text, small_store)
    assert r["ok"] and r["citations"][0]["result"] == "answered"


def test_the_fingerprint_follows_the_data(tmp_path, small_store):  # noqa: F811
    same, other = tmp_path / "same.sqlite", tmp_path / "other.sqlite"
    shutil.copy(small_store.path, same)
    shutil.copy(small_store.path, other)
    db = sqlite3.connect(other)
    db.execute("UPDATE printed SET name = 'Someone Else' WHERE n = 1")
    db.commit()
    db.close()
    assert Store(same).fingerprint() == small_store.fingerprint() != Store(other).fingerprint()



# ---- files ----------------------------------------------------------------------------------------------

def test_the_pdf_carries_the_record_and_reads_as_a_document(rec):
    from pypdf import PdfReader
    pdf = record_pdf.render(rec)
    assert record.load(pdf) == rec
    text = " ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages)
    text = " ".join(text.split())
    for expected in ("On that page: J.D. v. Azar, 925 F.3d 1291 (D.C. Cir. 2019)", "Not checked: look these up by hand",
                     "it is not a certification", rec["id"]):
        assert expected in text, expected


def test_the_pdf_draws_names_its_fonts_do_not_have(rec):
    rec["citations"][0]["cited"]["name"] = "Łódź 株式会社 v. \x07O’Brien 🙂"
    rec["document"]["name"] = "черновик 株.docx"
    assert record_pdf.render(rec)[:4] == b"%PDF"


def test_an_empty_brief_still_gives_a_record():
    r = record.build(service.store(), "No authority is cited here.")
    assert r["citations"] == [] and rerun(r, "No authority is cited here.")["ok"]
    assert record_pdf.render(r)[:4] == b"%PDF"


@pytest.mark.parametrize("data", [
    b"", b"not json", b"[]", b"{}", b"[" * 100_000, b"%PDF-1.7 broken", b'{"schema": "redline-record/9"}',
    b'{"schema": "redline-record/1"}',
    b'{"schema":"redline-record/1","document":{},"data":{},"engine":{},"summary":{},"citations":[{"cited":{"text":1}}]}',
    b'{"schema":"redline-record/1","document":{"as_of":"x"},"data":{},"engine":{},"summary":{},"citations":[]}',
])
def test_a_file_that_is_not_a_record_is_refused(data):
    with pytest.raises(record.RecordError):
        record.load(data)


# ---- the API and the command line -------------------------------------------------------------------------

def test_api_makes_and_reruns_a_record(client):
    made = client.post("/api/record", json={"text": BRIEF, "as_of": 2023, "format": "pdf"})
    assert made.status_code == 200 and made.headers["content-type"] == "application/pdf"
    assert made.headers["cache-control"] == "no-store" and "proof-record.pdf" in made.headers["content-disposition"]
    r = client.post("/api/rerun", files={"record": ("r.pdf", made.content, "application/pdf"),
                                         "brief": ("b.txt", BRIEF.encode(), "text/plain")}).json()
    assert r["ok"] and r["brief"]["same_citations"] and r["as_of"] == 2023


def test_api_record_for_a_word_file(client):
    data = SAMPLE.read_bytes()
    r = client.post("/api/record/file", files={"file": ("ai brief.docx", data, DOCX)}, data={"format": "json"})
    body = r.json()
    assert body["document"]["name"] == "ai brief.docx" and body["summary"]["fabricated"] == 3
    again = client.post("/api/rerun", files={"record": ("r.json", r.content), "brief": ("ai brief.docx", data, DOCX)})
    assert again.json()["ok"]


def test_api_refuses_bad_input_politely(client):
    assert client.post("/api/rerun", files={"record": ("r.pdf", b"nope")}).status_code == 422
    assert client.post("/api/record", json={"text": "x", "format": "exe"}).status_code == 422
    assert client.post("/api/record", json={"text": "x", "as_of": "soon"}).status_code == 422
    assert client.post("/api/record", json={"text": "x" * 200_001}).status_code == 413
    for name, data in (("b.exe", b"x"), ("b.docx", b"not a zip"), ("b.txt", b"\xff\xfe\x00")):
        assert client.post("/api/record/file", files={"file": (name, data)}).status_code == 422, name


def test_api_page(client):
    body = client.get("/api/page", params={"volume": "F3d:925", "page": 1339}).json()
    assert body["on"][0]["name"] == "J.D. v. Azar" and body["before"] and body["after"]
    assert client.get("/api/page", params={"volume": "F3d:99999", "page": 1}).status_code == 404


def test_records_leave_no_trace(client, no_network, caplog, monkeypatch):  # noqa: F811
    """The guarantees in docs/PRIVACY.md hold for records too: no network, no logs, no files."""
    import builtins
    writes, real_open = [], builtins.open
    monkeypatch.setattr(builtins, "open", lambda f, mode="r", *a, **k: (
        writes.append(f) if any(c in mode for c in "wax+") else None) or real_open(f, mode, *a, **k))
    caplog.set_level(logging.DEBUG)
    made = client.post("/api/record/file", files={"file": ("b.txt", BRIEF.encode(), "text/plain")})
    client.post("/api/rerun", files={"record": ("r.pdf", made.content), "brief": ("b.txt", BRIEF.encode())})
    assert no_network == [] and writes == []
    assert "Varghese" not in caplog.text and SECRET not in caplog.text


def test_command_line_round_trip(tmp_path, capsys):
    brief = tmp_path / "brief.docx"
    brief.write_bytes(SAMPLE.read_bytes())

    def run(*argv):
        with pytest.raises(SystemExit) as e:
            cli.main([str(a) for a in argv])
        return e.value.code
    assert run("record", brief) == 1  # like `check`: 1 when something cannot be right
    out = tmp_path / "brief.proof-record.pdf"
    assert run("rerun", out, "--brief", brief) == 0
    assert "Every answer holds" in capsys.readouterr().out
    r = record.load(out.read_bytes())
    r["citations"][0]["verdict"] = "VERIFIED"
    edited = tmp_path / "edited.json"
    edited.write_text(json.dumps(resealed(r)))
    assert run("rerun", edited) == 1
    assert run("rerun", brief) == 2


@pytest.mark.parametrize("text", [
    "Illinois v. Allen, 397 U.S. 387, 90 S. Ct. 1057 (1970).",  # answered by the citation beside it
    "Celotex Corp. v. Catrett, 417 U.S. 317 (1986). See Celotex, 417 U.S. at 323.",  # by the full citation before it
    "The Conemaugh, 402 U.S. 183 (1971).", "Celotex Corp. v. Catrett, 477 U.S. 3.17 (1986)."])
def test_what_stands_around_a_citation_is_in_the_record(text):
    saved = json.dumps(service.make_record(text)).encode()
    again = service.rerun_record(saved, text)
    assert again["ok"] and again["counts"]["changed"] == 0 and again["brief"]["same_citations"], again["citations"]
