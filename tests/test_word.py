"""Redline for Word: the certificate, the manifest, the pane, and the live checker run against a stand-in for Word."""
import os
import re
import shutil
import socket
import ssl
import stat
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from xml.etree import ElementTree

import pytest

from redline import service, word_addin

ROOT = Path(__file__).resolve().parents[1]
BRIEFS = ROOT / "tests" / "fixtures" / "briefs"


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    folder = tmp_path_factory.mktemp("word")
    word_addin.make_certificate(folder)
    return folder


@pytest.fixture(scope="module")
def https_server(certificate):
    import uvicorn
    from redline.api import CSP, privacy_headers  # noqa: F401  (the real app's code)
    from fastapi import FastAPI
    from redline import api

    # The same routes without the MCP lifespan, which can start only once per process (see conftest.py).
    app = FastAPI()
    app.middleware("http")(api.privacy_headers)
    app.router.routes.extend(r for r in api.app.router.routes if getattr(r, "path", "") in ("/api/check", "/word", "/static"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", access_log=False,
                                           ssl_certfile=str(certificate / "cert.pem"), ssl_keyfile=str(certificate / "key.pem")))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    while not server.started:
        time.sleep(0.05)
    yield f"https://localhost:{port}"
    server.should_exit = True
    t.join(5)


@pytest.mark.skipif(not shutil.which("node"), reason="needs Node 20+")
def test_live_checker_in_a_stand_in_for_word(https_server, certificate):
    r = subprocess.run(["node", "--test", "tests/word/live.test.js"], cwd=ROOT, capture_output=True, text=True, timeout=240,
                       env={**os.environ, "REDLINE_URL": https_server, "NODE_EXTRA_CA_CERTS": str(certificate / "ca.pem"),
                            "NO_PROXY": "localhost", "no_proxy": "localhost"})
    assert r.returncode == 0, r.stdout[-6000:] + r.stderr[-2000:]


def test_certificate_is_trusted_only_through_its_own_authority(https_server, certificate):
    trusting = ssl.create_default_context(cafile=str(certificate / "ca.pem"))
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=trusting))
    assert opener.open(https_server + "/word").status == 200
    with pytest.raises(urllib.error.URLError):
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(https_server + "/word")


def test_the_authority_key_is_never_saved(certificate):
    """Otherwise anyone who read it could make certificates this computer trusts, for any site."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    assert sorted(p.name for p in certificate.iterdir()) == ["ca.pem", "cert.pem", "key.pem"]
    key = serialization.load_pem_private_key((certificate / "key.pem").read_bytes(), None)
    ca = x509.load_pem_x509_certificate((certificate / "ca.pem").read_bytes())
    assert key.public_key() != ca.public_key()
    assert stat.S_IMODE((certificate / "key.pem").stat().st_mode) == 0o600
    cert = x509.load_pem_x509_certificate((certificate / "cert.pem").read_bytes())
    assert (cert.not_valid_after_utc - cert.not_valid_before_utc).days <= 825  # Apple's limit
    assert word_addin.certificate_ok(certificate)


def test_manifest_points_at_this_computer_and_every_reference_resolves(client):
    xml = word_addin.manifest(9001)
    root = ElementTree.fromstring(xml)
    urls = re.findall(r'https?://[^"<]+', re.sub(r'xmlns(:\w+)?="[^"]+"', "", xml))
    assert {u.split("/")[2] for u in urls} == {"localhost:9001", "github.com"}
    for u in urls:
        if "localhost" in u:
            assert client.get(u.replace("https://localhost:9001", "")).status_code == 200, u
    ids = {e.get("id") for e in root.iter() if e.tag.endswith(("}Image", "}Url", "}String"))}
    used = {e.get("resid") for e in root.iter() if e.get("resid")}
    assert used <= ids
    js = (ROOT / "web" / "word-live.js").read_text()
    kinds = re.findall(r"(\w+): \"", re.search(r"COLORS = \{(.*?)\}", js).group(1))
    assert {f"Redline.{k}.{part}" for k in kinds for part in ("Title", "Sub")} | {"Redline.Brand"} <= ids
    assert all(len(v) <= 125 for v in word_addin.STRINGS.values())  # Office's limit for a short string


def test_the_pane_may_load_office_js_and_send_only_to_redline(client):
    policy = {d.split()[0]: d.split()[1:] for d in client.get("/word").headers["content-security-policy"].split(";")}
    assert policy["script-src"] == ["'self'", "https://officeapis.public.onecdn.static.microsoft"]
    assert policy["connect-src"] == ["'self'"]
    assert "https://officeapis" not in client.get("/app").headers["content-security-policy"]


def test_a_paragraph_alone_gets_the_same_verdicts_as_the_whole_brief():
    """Live checking sends only what changed, so the answers must not depend on the rest of the brief."""
    keep = ("text", "verdict", "status", "warnings", "reason", "name")
    for f in sorted(BRIEFS.glob("*.txt")):
        text = "\n\n".join(" ".join(p.split()) for p in f.read_text().split("\n\n"))
        whole = [{k: c[k] for k in keep} for c in service.check_text(text, suggest=False)["citations"]]
        parts = [{k: c[k] for k in keep} for p in text.split("\n\n") for c in service.check_text(p, suggest=False)["citations"]]
        assert whole and parts == whole, f.name


def test_install_and_remove_on_a_mac(tmp_path, monkeypatch, capsys):
    """The Mac steps with the keychain command replaced: this checks our files and calls, not macOS."""
    calls = []

    def security(*args):
        calls.append(args[0])
        trusted = "add-trusted-cert" in calls
        return subprocess.CompletedProcess(args, 0 if args[0] != "verify-cert" or trusted else 1, "", "")

    monkeypatch.setattr(word_addin, "_security", security)
    monkeypatch.setattr(word_addin.Path, "home", lambda: tmp_path)
    with pytest.raises(ValueError, match="Word for Mac was not found"):
        word_addin.install(mac=True)
    (tmp_path / "Library/Containers/com.microsoft.Word").mkdir(parents=True)
    assert "Quit Word" in word_addin.install(mac=True)[0]
    placed = list((tmp_path / word_addin.MAC_WEF).iterdir())
    assert [p.read_text() for p in placed] == [word_addin.manifest()]
    before = (tmp_path / ".redline/word/cert.pem").read_bytes()
    assert "Quit Word" not in word_addin.install(mac=True)[0]
    assert (tmp_path / ".redline/word/cert.pem").read_bytes() == before and calls.count("add-trusted-cert") == 1
    word_addin.remove(mac=True)
    assert not list((tmp_path / word_addin.MAC_WEF).iterdir()) and not list((tmp_path / ".redline/word").iterdir())
    assert "delete-certificate" in calls
