"""The five privacy guarantees the landing page states, each enforced here.

1. No network connection while checking.
2. No brief text in logs.
3. Uploads never touch the disk.
4. The store is opened read-only (also tests/test_store.py::test_store_is_read_only).
5. The pages can only talk to this server (Content-Security-Policy).
"""
import builtins
import io
import logging
import os
import socket
import tempfile
from pathlib import Path

import pytest

SAMPLES = Path(__file__).resolve().parents[1] / "bench" / "samples"
# A sentence no code path could produce on its own, so finding it anywhere means the brief leaked.
MARKER = "Zyxwvut Privileged Strategy Memo 4417"
BRIEF = (f"{MARKER}. The limitations period was tolled. "
         "Varghese v. China Southern Airlines Co., 925 F.3d 1339, 1345 (11th Cir. 2019).")
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@pytest.fixture
def no_network(monkeypatch):
    """Any attempt to open an outbound connection fails the test."""
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append(args)
        raise AssertionError(f"network connection attempted: {args!r}")

    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket.socket, "connect_ex", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    return attempts


def test_checking_opens_no_network_connection(client, no_network):
    r = client.post("/api/check", json={"text": BRIEF, "as_of": 2023})
    assert r.status_code == 200
    assert r.json()["citations"][0]["verdict"] == "FABRICATED"
    r = client.get("/api/suggest", params={"name": "Campbell v. Air Jamaica"})
    assert r.status_code == 200
    r = client.post("/api/markup", files={"file": ("brief.txt", BRIEF.encode(), "text/plain")})
    assert r.status_code == 200
    for path in ("/api/toa", "/api/toa/file"):
        assert client.post(path, files={"file": ("brief.txt", BRIEF.encode(), "text/plain")}).status_code == 200
    assert no_network == []


def test_no_brief_text_in_logs(client, caplog):
    caplog.set_level(logging.DEBUG)
    client.post("/api/check", json={"text": BRIEF})
    client.post("/api/markup", files={"file": ("brief.md", BRIEF.encode(), "text/markdown")})
    docx_bytes = (SAMPLES / "ai_brief.docx").read_bytes()
    client.post("/api/markup", files={"file": ("ai_brief.docx", docx_bytes, DOCX)})
    client.post("/api/toa/file", files={"file": ("ai_brief.docx", docx_bytes, DOCX)})
    assert MARKER not in caplog.text
    assert "Varghese" not in caplog.text


def test_uploads_never_touch_the_disk(client, monkeypatch, tmp_path):
    """Nothing is written to a file while a brief is marked up, even one far over Starlette's 1 MB spool."""
    writes = []
    real_open, real_os_open = builtins.open, os.open

    def guarded_open(file, mode="r", *args, **kwargs):
        if any(c in mode for c in "wax+"):
            writes.append(("open", file, mode))
        return real_open(file, mode, *args, **kwargs)

    def guarded_os_open(path, flags, *args, **kwargs):
        if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT):
            writes.append(("os.open", path, flags))
        return real_os_open(path, flags, *args, **kwargs)

    def refuse_rollover(self):
        writes.append(("spooled rollover", self))
        raise AssertionError("upload spooled to disk")

    monkeypatch.setattr(builtins, "open", guarded_open)
    monkeypatch.setattr(io, "open", guarded_open)
    monkeypatch.setattr(os, "open", guarded_os_open)
    monkeypatch.setattr(tempfile.SpooledTemporaryFile, "rollover", refuse_rollover)
    for name in ("mkstemp", "mkdtemp", "NamedTemporaryFile", "TemporaryFile"):
        monkeypatch.setattr(tempfile, name, lambda *a, _n=name, **k: writes.append((_n,)) or (_ for _ in ()).throw(
            AssertionError(f"tempfile.{_n} called")))

    filler = "The record below is silent on the point, and the parties do not dispute it.\n"
    big = BRIEF + "\n\n" + filler * 32_000   # about 2.5 MB, well past Starlette's 1 MB default spool
    assert 2 * 1024 * 1024 < len(big.encode()) < 10 * 1024 * 1024
    r = client.post("/api/markup", files={"file": ("big.txt", big.encode(), "text/plain")})
    assert r.status_code == 200
    docx_bytes = (SAMPLES / "ai_brief.docx").read_bytes()
    r = client.post("/api/markup", files={"file": ("ai_brief.docx", docx_bytes, DOCX)})
    assert r.status_code == 200
    r = client.post("/api/toa/file", files={"file": ("ai_brief.docx", docx_bytes, DOCX)})
    assert r.status_code == 200
    assert writes == []


def test_the_store_is_opened_read_only(client):
    from redline import service
    s = service.store()
    with pytest.raises(Exception, match="(?i)read.?only"):
        s.query("CREATE TABLE probe (x)")


@pytest.mark.parametrize("path", ["/", "/app", "/replay", "/benchmark", "/rerun", "/certificate", "/toa", "/extension", "/privacy", "/terms", "/api/coverage"])
def test_pages_can_only_talk_to_this_server(client, path):
    r = client.get(path)
    assert r.status_code == 200
    csp = r.headers["content-security-policy"]
    policy = {d.split()[0]: d.split()[1:] for d in (x.strip() for x in csp.split(";")) if d}
    assert policy["default-src"] == ["'self'"]
    assert policy["connect-src"] == ["'self'"]
    assert policy["script-src"] == ["'self'"]
    assert policy["frame-ancestors"] == ["'none'"]


def test_pages_have_no_inline_scripts():
    """script-src 'self' blocks inline scripts, so none may be left in the pages."""
    web = Path(__file__).resolve().parents[1] / "web"
    for page in web.glob("*.html"):
        html = page.read_text()
        assert "<script>" not in html, page.name
        assert " onclick=" not in html and " onload=" not in html, page.name
