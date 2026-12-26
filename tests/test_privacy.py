"""Nothing a lawyer checks leaves the machine, and nothing is kept.

These tests enforce the guarantees in docs/PRIVACY.md: no network connection to anywhere but the
local machine while checking, marking up or researching; no brief text in logs; no temporary files;
and privacy headers on every response.
"""
import io
import logging
import socket
import tempfile

import pytest

from redline import agent, service
from redline.markup import markup_docx, markup_txt

MARKER = "Zzyzx Quorvane Holdings v. Privacy Marker Corp., 925 F.3d 1339 (11th Cir. 2019)."
BRIEF = ("The limitations period was tolled. Varghese v. China Southern Airlines Co., 925 F.3d 1339 "
         "(11th Cir. 2019). Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984). " + MARKER)


@pytest.fixture
def no_network(monkeypatch):
    """Fail on any connection that is not to the local machine."""
    real_connect = socket.socket.connect
    attempts = []

    def guarded(self, address):
        host = address[0] if isinstance(address, tuple) else address
        if isinstance(host, str) and host not in ("127.0.0.1", "::1", "localhost") and not host.startswith("/"):
            attempts.append(address)
            raise AssertionError(f"Redline tried to connect to {address}")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded)
    monkeypatch.setattr(socket, "create_connection", lambda address, *a, **k: guarded(socket.socket(), address))
    return attempts


def _docx(text):
    import docx
    d = docx.Document()
    d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def test_checking_marking_up_and_researching_make_no_network_connection(no_network):
    checked = service.check_text(BRIEF + " “It is emphatically the province and duty of the judicial department to say what the law is.” Marbury v. Madison, 5 U.S. 137, 177 (1803).")
    assert checked["citations"] and checked["quotes"][-1]["verdict"] == "MATCHES"
    out, summary = markup_docx(_docx(BRIEF))
    assert summary["fabricated"] >= 1 and out[:2] == b"PK"
    assert markup_txt(BRIEF)[1]["citations"]
    assert service.find_authority("qualified immunity")["authorities"] is not None
    assert agent.did_you_mean(service.store(), "Campbell v. Air Jamaica Ltd.") is not None
    assert no_network == []


def test_brief_text_never_reaches_the_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    client.post("/api/check", json={"text": BRIEF})
    client.post("/api/markup", files={"file": ("brief.txt", BRIEF.encode(), "text/plain")})
    assert "Zzyzx Quorvane" not in caplog.text


def test_markup_writes_no_temporary_files(monkeypatch, tmp_path):
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    markup_docx(_docx(BRIEF))
    markup_txt(BRIEF)
    assert list(tmp_path.iterdir()) == []


def test_privacy_headers_on_pages_and_api(client):
    page = client.get("/")
    assert "connect-src 'self'" in page.headers["content-security-policy"]
    assert page.headers["referrer-policy"] == "no-referrer"
    api = client.post("/api/check", json={"text": BRIEF})
    assert api.headers["cache-control"] == "no-store"
    up = client.post("/api/markup", files={"file": ("brief.txt", BRIEF.encode(), "text/plain")})
    assert up.status_code == 200 and up.headers["cache-control"] == "no-store"


def test_the_network_guard_catches_an_outbound_connection(no_network):
    """Control: the guard above must fire, or the no-network test would prove nothing."""
    with pytest.raises(AssertionError):
        socket.create_connection(("93.184.216.34", 80), timeout=1)
    assert no_network
