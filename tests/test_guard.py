"""The limits that protect a shared server, and the log that keeps no search words (redline/guard.py)."""
import asyncio
import io
import logging
import zipfile

import docx
import pytest

from redline import guard, markup


def ask(app, method="POST", path="/api/check", body=b"{}", client="203.0.113.5", headers=(), chunks=None):
    """One request straight to an ASGI app: (status, detail)."""
    async def run():
        sent, parts = [], list(chunks or [body])

        async def receive():
            return {"type": "http.request", "body": parts.pop(0), "more_body": bool(parts)}

        async def send(message):
            sent.append(message)
        await app({"type": "http", "method": method, "path": path, "headers": list(headers), "client": (client, 1)}, receive, send)
        return sent[0]["status"], sent[-1].get("body", b"")
    return asyncio.run(run())


async def echo(scope, receive, send):
    body = b""
    while scope["method"] == "POST":
        m = await receive()
        body += m["body"]
        if not m["more_body"]:
            break
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": body})


def test_a_hosted_copy_limits_each_address_on_its_own():
    app = guard.Guard(echo, hosted=True)
    assert [ask(app)[0] for _ in range(guard.POSTS + 1)] == [200] * guard.POSTS + [429]
    assert ask(app, client="203.0.113.6")[0] == 200
    assert ask(app, "GET", "/api/search")[0] == 200  # lookups are counted apart
    assert ask(app, "GET", "/static/style.css")[0] == 200


def test_the_limit_lifts_after_a_minute(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(guard.time, "monotonic", lambda: now[0])
    app = guard.Guard(echo, hosted=True)
    for _ in range(guard.POSTS):
        ask(app)
    assert ask(app)[0] == 429
    now[0] += guard.WINDOW + 1
    assert ask(app)[0] == 200
    assert len(app.seen) == 1


def test_your_own_copy_has_no_rate_limit():
    app = guard.Guard(echo)
    assert {ask(app)[0] for _ in range(guard.POSTS + 5)} == {200}


def test_one_ipv6_visitor_is_one_address():
    a, b, c = ({"client": (ip, 1)} for ip in ("2001:db8::1", "2001:db8::ffff", "2001:db8:0:1::1"))
    assert guard.address(a) == guard.address(b) != guard.address(c)


def test_a_body_in_pieces_arrives_whole_and_a_large_one_is_refused():
    app = guard.Guard(echo)
    assert ask(app, chunks=[b"one ", b"two ", b"three"]) == (200, b"one two three")
    piece = b"a" * (1024 * 1024)
    assert ask(app, chunks=[piece] * 4)[0] == 413  # with no content-length to go by
    assert ask(app, headers=[(b"content-length", b"999999999")])[0] == 413
    assert app.pending == 0 and not app.busy


def test_one_address_cannot_take_every_turn():
    async def run():
        gate, statuses = asyncio.Event(), []

        async def slow(scope, receive, send):
            await gate.wait()
            await echo(scope, receive, send)
        app = guard.Guard(slow, hosted=True)

        async def one(client):
            async def receive():
                return {"type": "http.request", "body": b"", "more_body": False}

            async def send(m):
                if m["type"] == "http.response.start":
                    statuses.append((client, m["status"]))
            await app({"type": "http", "method": "POST", "path": "/api/check", "headers": [], "client": (client, 1)}, receive, send)
        tasks = [asyncio.create_task(one("a")) for _ in range(guard.PER_ADDRESS + 1)] + [asyncio.create_task(one("b"))]
        await asyncio.sleep(0.05)
        assert statuses == [("a", 429)]
        gate.set()
        await asyncio.gather(*tasks)
        assert sorted(s for _, s in statuses) == [200] * (guard.PER_ADDRESS + 1) + [429]
    asyncio.run(run())


def test_search_words_never_reach_the_log(client, caplog):
    log = logging.getLogger("uvicorn.access")
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        log.addHandler(caplog.handler)
        try:
            log.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", "/api/authority?q=Zzyzx+Quorvane", "1.1", 200)
        finally:
            log.removeHandler(caplog.handler)
    assert "/api/authority" in caplog.text and "Zzyzx" not in caplog.text


def test_a_word_file_that_unpacks_to_too_much_is_refused(client):
    buf = io.BytesIO()
    docx.Document().save(buf)
    out = io.BytesIO()
    with zipfile.ZipFile(buf) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as new:
        for name in old.namelist():
            data = old.read(name)
            new.writestr(name, data.replace(b"<w:sectPr", b"<w:p/>" * 3_000_000 + b"<w:sectPr", 1) if name == "word/document.xml" else data)
    assert len(out.getvalue()) < 200_000
    with pytest.raises(ValueError, match="size limit"):
        markup.read_brief(out.getvalue(), "a.docx")
    for path in ("/api/markup", "/api/toa", "/api/record/file"):
        assert client.post(path, files={"file": ("a.docx", out.getvalue())}).status_code == 413


def test_healthz_asks_a_real_question(client, monkeypatch):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True
    from redline import service
    monkeypatch.setattr(service, "check_text", lambda *a, **k: {"citations": [{"verdict": "VERIFIED"}] * 2})
    assert client.get("/healthz").status_code == 503


def test_the_court_lookup_kept_in_memory_answers_as_eyecite_does():
    import eyecite.helpers
    kept = eyecite.helpers.get_court_by_paren
    for words in ("2d Cir.", "11th Cir.", "S.D.N.Y.", "Pa. Super.", "nowhere", ""):
        assert kept(words) == kept(words) == kept.__wrapped__(words)
