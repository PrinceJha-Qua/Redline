"""The verification certificate: what it refuses, what it leaves to the signer, and what a check catches."""
import copy
import io
import json
import shutil
import socket
import subprocess
import urllib.request

import pytest
from pypdf import PdfReader

from redline import certificate, certificate_pdf, cli, record, service, stamp

from .test_privacy import no_network  # noqa: F401

SECRET = "Zyxwvut Privileged Strategy Memo 4417"
GOOD = (f"{SECRET}. A complaint must state a plausible claim. Ashcroft v. Iqbal, 556 U.S. 662, 678 (2009). Summary judgment "
        "is proper. Celotex Corp. v. Catrett, 477 U.S. 317, 322 (1986). Deference was the rule. "
        "Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984). See New v. Case, 999 F.4th 100 (2d Cir. 2041).")
BAD = GOOD + " But see Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019)."
CONFIG = """
[req]
distinguished_name=dn
[dn]
[ca]
basicConstraints=critical,CA:TRUE
keyUsage=critical,keyCertSign
subjectKeyIdentifier=hash
[leaf]
basicConstraints=CA:FALSE
keyUsage=critical,digitalSignature
extendedKeyUsage=critical,timeStamping
subjectKeyIdentifier=hash
authorityKeyIdentifier=keyid
[tsa]
default_tsa=t
[t]
serial=./serial
crypto_device=builtin
signer_digest=sha256
default_policy=1.2.3.4
digests=sha256
ess_cert_id_alg=sha256
"""


def make(text=GOOD, details=None, timestamp=False):
    return service.make_certificate(text, None, "motion.txt", text.encode(), details, timestamp)


@pytest.fixture(scope="module")
def made():
    return make(details={"title": "Motion to Dismiss", "case_name": "Roe v. Example Corp.", "case_number": "1:26-cv-1",
                         "court": "Example Court", "judge": "Hon. A. Example", "signer": "A. Lawyer"})


@pytest.fixture
def cert(made):
    return copy.deepcopy(made)


def sealed(c):
    """What a careful forger does: edit, then recompute the ids."""
    c["record"]["id"] = record.record_id(c["record"])
    c["id"] = record._sha(certificate.contents(c))
    return c


def checked(c, text=None):
    return service.rerun_record(json.dumps(c).encode(), text, text.encode() if text is not None else None)


def words(pdf):
    return " ".join(" ".join(p.extract_text() for p in PdfReader(io.BytesIO(pdf)).pages).split())


@pytest.fixture(scope="module")
def authority(tmp_path_factory):
    """A timestamp authority of our own, so the tests sign and verify for real without the network."""
    if not shutil.which("openssl"):
        pytest.skip("needs the openssl command")
    at = tmp_path_factory.mktemp("tsa")
    (at / "c.cnf").write_text(CONFIG)
    (at / "serial").write_text("01\n")

    def openssl(line):
        subprocess.run(["openssl", *line.split()], cwd=at, check=True, capture_output=True)
    openssl("req -x509 -newkey rsa:2048 -nodes -keyout ca.key -out ca.pem -days 3650 -subj /O=Test/CN=Root -config c.cnf -extensions ca")
    openssl("req -newkey rsa:2048 -nodes -keyout tsa.key -out tsa.csr -subj /O=Test/CN=Clock -config c.cnf")
    openssl("x509 -req -in tsa.csr -CA ca.pem -CAkey ca.key -CAcreateserial -days 3650 -extfile c.cnf -extensions leaf -out tsa.pem")

    def answer(_url, body):
        (at / "q").write_bytes(body)
        answer.sent.append(body)
        openssl("ts -reply -config c.cnf -section t -queryfile q -signer tsa.pem -inkey tsa.key -out r")
        return (at / "r").read_bytes()
    answer.sent, answer.root = [], str(at / "ca.pem")
    return answer


@pytest.fixture
def signing(authority, monkeypatch):
    authority.sent.clear()
    monkeypatch.setattr(stamp, "_send", authority)
    monkeypatch.setenv("REDLINE_TSA_ROOTS", authority.root)
    return authority


# ---- what it says, and what it refuses to say ---------------------------------------------------------

def test_a_citation_that_cannot_be_right_blocks_the_certificate_until_the_signer_explains_it():
    with pytest.raises(certificate.CannotCertify, match="no. 5, 925 F.3d 1339"):
        make(BAD)
    with pytest.raises(certificate.CannotCertify):
        make(BAD, {"found_in": {"5": "   "}})
    c = make(BAD, {"found_in": {"5": "Slip opinion, clerk's office"}})
    assert checked(c, BAD)["ok"]
    assert "Slip opinion, clerk's office" in words(certificate_pdf.render(c))


def test_a_document_with_no_case_citations_gets_no_certificate():
    with pytest.raises(certificate.CannotCertify, match="nothing to certify"):
        make("No cases are cited here.")


def test_the_signer_is_given_everything_redline_could_not_settle(made):
    left = certificate.left_to_signer(made["record"])
    assert [(c["n"], c["verdict"], c["status"], c["must"]) for c in left] == [
        (3, "VERIFIED", "overruled", False), (4, "UNVERIFIABLE", None, False)]
    assert "Loper Bright" in left[0]["why"]


def test_the_standard_statement_claims_a_hand_check_only_when_there_is_one():
    clean = make("Celotex Corp. v. Catrett, 477 U.S. 317 (1986).")
    assert "by hand" not in clean["details"]["statement"]["text"]
    assert "by hand" in make()["details"]["statement"]["text"]


def test_a_courts_own_words_are_printed_exactly_with_their_source():
    text = "I certify that every authority was checked against a print reporter."
    c = make(details={"statement": {"text": text, "rule": "Example Order 1", "url": "https://court.example/order"}})
    page = words(certificate_pdf.render(c))
    assert text in page and "Wording from Example Order 1: https://court.example/order" in page
    assert "I am responsible for the contents" not in page


def test_a_blank_in_a_courts_form_has_to_be_filled_in():
    for blank in ("[identify AI tool name]", "____"):
        with pytest.raises(ValueError, match="blank to fill in"):
            make(details={"statement": {"text": f"Prepared with {blank}."}})
    assert make(details={"statement": {"text": "“[T]he cases [sic] exist.”"}})["details"]["statement"]["text"]


def test_ai_use_is_stated_only_when_the_signer_says_so(made):
    assert "Generative AI" not in words(certificate_pdf.render(made))
    assert "Generative AI was not used" in words(certificate_pdf.render(make(details={"ai": "none"})))
    with pytest.raises(ValueError, match="which AI tool"):
        make(details={"ai": "used"})


@pytest.mark.parametrize("details", [{"nonsense": "x"}, {"signer": "x" * 201}, {"found_in": {"1": "Westlaw"}},
                                     {"statement": {"text": "x", "url": "javascript:alert(1)"}}, ["a"]])
def test_details_that_make_no_sense_are_refused(details):
    with pytest.raises(ValueError):
        make(details=details)


def test_the_pdf_ties_the_statement_to_the_file_and_the_data(made):
    pdf = certificate_pdf.render(made)
    page = words(pdf)
    rec = made["record"]
    for value in (rec["document"]["file_sha256"], rec["document"]["text_sha256"], rec["data"]["fingerprint"], rec["id"],
                  made["id"], "Motion to Dismiss", "Roe v. Example Corp.", "1:26-cv-1", "Hon. A. Example", "Signature"):
        assert value in page
    assert "/s/" not in page and SECRET not in page and SECRET not in json.dumps(made)
    assert record.read_json(pdf) == made


# ---- checking one ------------------------------------------------------------------------------------

def test_a_certificate_checks_out_with_its_document(cert):
    r = service.rerun_record(certificate_pdf.render(cert), GOOD, GOOD.encode())
    assert r["ok"] and r["brief"]["same_file"] and r["certificate"]["timestamp"] == {"state": "none"}


def test_another_document_with_the_same_citations_does_not_pass(cert):
    other = GOOD.replace("Summary judgment is proper.", "Summary judgment is never proper.")
    r = checked(cert, other)
    assert r["brief"]["same_citations"] and not r["brief"]["same_file"] and not r["ok"]


def test_the_same_words_in_another_file_pass_and_are_reported(cert):
    r = checked(cert, GOOD.replace("plausible claim. ", "plausible claim.\n\n"))
    assert r["ok"] and r["brief"]["same_text"] and r["brief"]["same_file"] is False


def test_an_edited_certificate_is_caught(cert):
    cert["details"]["signer"] = "Somebody Else"
    r = checked(cert)
    assert not r["certificate"]["id_matches"] and not r["ok"]


def test_a_resealed_false_answer_is_caught_by_the_rerun(cert):
    cert["record"]["citations"][2].update(status="good law", reason="Fine.")
    r = checked(sealed(cert))
    assert r["certificate"]["id_matches"] and r["counts"]["changed"] == 1 and not r["ok"]


def test_a_resealed_certificate_cannot_drop_the_signers_explanation():
    c = make(BAD, {"found_in": {"5": "Slip opinion"}})
    c["details"]["found_in"] = {}
    r = checked(sealed(c))
    assert not r["certificate"]["conflicts_explained"] and not r["ok"]


@pytest.mark.parametrize("damage", [{"details": None}, {"record": None}, {"record": {"schema": "x"}}, {"schema": "redline-certificate/9"}])
def test_a_damaged_certificate_is_refused_plainly(cert, damage):
    with pytest.raises(record.RecordError):
        checked({**cert, **damage})


# ---- the timestamp -----------------------------------------------------------------------------------

def test_a_timestamp_covers_the_certificate_and_sends_only_its_hash(signing):
    c = make(details={"signer": "A. Lawyer"}, timestamp=True)
    r = checked(c, GOOD)
    assert r["ok"] and r["certificate"]["timestamp"]["state"] == "valid" and r["certificate"]["timestamp"]["agrees"]
    assert r["certificate"]["timestamp"]["authority"] == "Test, Clock"
    (sent,) = signing.sent
    assert bytes.fromhex(c["id"]) in sent and len(sent) < 100
    assert b"Lawyer" not in sent and b"motion" not in sent


def test_the_timestamp_does_not_survive_an_edit(signing):
    c = make(timestamp=True)
    c["created"] = "2020-01-01T00:00:00Z"
    r = checked(sealed(c))
    assert r["certificate"]["id_matches"] and r["certificate"]["timestamp"]["state"] == "invalid" and not r["ok"]


def test_a_timestamp_from_an_unknown_authority_is_not_accepted(signing, monkeypatch):
    c = make(timestamp=True)
    monkeypatch.delenv("REDLINE_TSA_ROOTS")
    r = checked(c)
    assert r["certificate"]["timestamp"]["state"] == "invalid" and not r["ok"]
    assert "Not valid" in words(certificate_pdf.render(c))


def test_an_old_answer_from_the_service_is_not_accepted(signing, monkeypatch):
    content = b"the same content"
    first = []
    monkeypatch.setattr(stamp, "_send", lambda u, b: first.append(signing(u, b)) or first[0])
    stamp.request(content)
    with pytest.raises(stamp.StampError):
        stamp.request(content)  # a replay: right hash, wrong nonce


@pytest.mark.parametrize("junk", [b"", b"<html>busy</html>", b"\x30\x03\x02\x01\x00", b"x" * 100_000])
def test_a_service_that_answers_nonsense_fails_plainly(monkeypatch, junk):
    monkeypatch.setattr(stamp, "_send", lambda *a: junk)
    with pytest.raises(stamp.StampError):
        make(timestamp=True)


def test_a_service_that_cannot_be_reached_fails_plainly_and_writes_nothing(client, monkeypatch):
    def down(*a, **k):
        raise urllib.error.URLError("no route")
    monkeypatch.setattr(urllib.request, "urlopen", down)
    r = client.post("/api/certificate", files={"file": ("m.txt", GOOD.encode())}, data={"timestamp": "true"})
    assert r.status_code == 502 and "without a timestamp" in r.json()["detail"]


def test_nothing_connects_unless_a_timestamp_is_asked_for(client, no_network, cert):  # noqa: F811
    assert client.post("/api/certificate/preview", files={"file": ("m.txt", GOOD.encode())}).status_code == 200
    r = client.post("/api/certificate", files={"file": ("m.txt", GOOD.encode())})
    assert r.status_code == 200 and checked(cert)["ok"] and no_network == []


def test_a_stamped_certificate_is_checked_without_the_network(signing, monkeypatch):
    c = make(timestamp=True)

    def refuse(*a, **k):
        raise AssertionError("network connection attempted")
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)
    assert checked(c)["ok"]


# ---- the surfaces ------------------------------------------------------------------------------------

def test_the_api_previews_makes_and_checks(client):
    up = {"file": ("motion.txt", GOOD.encode())}
    p = client.post("/api/certificate/preview", files=up).json()
    assert [c["n"] for c in p["left"]] == [3, 4] and p["statement"].startswith("I am responsible")
    r = client.post("/api/certificate", files=up, data={"details": json.dumps({"signer": "A. Lawyer", "found_in": {"4": "Westlaw"}})})
    assert r.status_code == 200 and 'filename="motion.certificate.pdf"' in r.headers["content-disposition"]
    assert r.headers["cache-control"] == "no-store"
    back = client.post("/api/rerun", files={"record": ("c.pdf", r.content), "brief": up["file"]}).json()
    assert back["ok"] and back["certificate"]["signer"] == "A. Lawyer" and back["brief"]["same_file"]
    bad = client.post("/api/certificate", files={"file": ("m.txt", BAD.encode())})
    assert bad.status_code == 422 and "925 F.3d 1339" in bad.json()["detail"]
    for broken in ("{", "[" * 100_000):
        assert client.post("/api/certificate", files=up, data={"details": broken}).status_code == 422


def test_the_command_line_writes_and_checks_one(tmp_path, capsys):
    brief, words_ = tmp_path / "motion.txt", tmp_path / "words.txt"
    brief.write_text(GOOD)
    words_.write_text("I so certify.")

    def run(*args):
        with pytest.raises(SystemExit) as e:
            cli.main([str(a) for a in args])
        return e.value.code, "".join(capsys.readouterr())
    code, said = run("certify", brief, "--signer", "A. Lawyer", "--statement", words_, "--found-in", "4=Westlaw", "--no-ai")
    out = tmp_path / "motion.certificate.pdf"
    assert code == 0 and "look up by hand: no. 3" in said and "no. 4" not in said
    assert "I so certify." in words(out.read_bytes())
    code, said = run("rerun", out, "--brief", brief)
    assert code == 0 and "exact file" in said and "No independent timestamp" in said
    brief.write_text(GOOD + " More.")
    code, said = run("rerun", out, "--brief", brief)
    assert code == 1 and "not the document" in said
    brief.write_text(BAD)
    out.unlink()
    code, said = run("certify", brief)
    assert code == 1 and "No certificate was written" in said and not out.exists()
    assert run("certify", brief, "--found-in", "nonsense")[0] == 2
