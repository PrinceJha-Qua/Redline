"""HTTP API.

    POST /api/check          {"text": "...", "as_of": 2023}  -> verdict for every citation
    GET  /api/suggest?name=  the real cases with a name (the repair for a fabricated citation)
    GET  /api/authority?q=   real cases courts have cited for a proposition (&circuit=3d&as_of=2019)
    GET  /api/related?ids=   cases courts cite together with these
    POST /api/what-if        {"case_id": "...", "text": "..."}  -> overrule a case hypothetically
    GET  /api/case/{id}      one case, its status and neighbours
    GET  /api/search?q=      cases by name
    GET  /api/coverage       what Redline holds (also the health check)
    /mcp                     the same operations as MCP tools
"""
import contextlib
import os
import json
import re
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import markup, service
from .mcp_server import mcp

MAX_UPLOAD_BYTES = 10 * 1024 * 1024

# Uploads stay in memory: Starlette spools a multipart file to a temporary file on disk once it passes
# spool_max_size (1 MB by default). Raising it above the upload limit keeps every accepted brief in RAM.
from starlette.formparsers import MultiPartParser  # noqa: E402
MultiPartParser.spool_max_size = MAX_UPLOAD_BYTES + 1024 * 1024

# Every response carries this policy: the pages may load and send data only to this server.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
       "object-src 'none'")

WEB = Path(__file__).resolve().parents[1] / "web"


@contextlib.asynccontextmanager
async def lifespan(app):
    service.store()  # open the store before the first request
    async with mcp.session_manager.run():
        yield


# REDLINE_PUBLIC_URL (e.g. https://redline.example.org) is written into /openapi.json as the server, which
# ChatGPT custom GPT Actions and other OpenAPI clients need to call a hosted copy.
_PUBLIC = os.getenv("REDLINE_PUBLIC_URL", "").rstrip("/")
app = FastAPI(title="Redline", version="1.0.0", lifespan=lifespan,
              description="Checks US case citations against a Relate graph of US case law. Every verdict comes "
                          "from a graph query; nothing is written to the store.",
              servers=[{"url": _PUBLIC}] if _PUBLIC else None,
              # short operation ids ("check", "authority") that a GPT's instructions can name
              generate_unique_id_function=lambda route: route.name.removeprefix("api_"))


# Privacy headers on every response (docs/PRIVACY.md):
# - CSP: the pages may load and talk only to this Redline server (connect-src 'self'), and run no
#   inline script, so text pasted or uploaded here cannot be sent anywhere else by the page.
# - no-store: briefs and verdicts are never kept in a browser or proxy cache.
# - no-referrer: following an outbound link never reveals which page or case you were on.
@app.middleware("http")
async def privacy_headers(request, call_next):
    response = await call_next(request)
    response.headers.setdefault("Content-Security-Policy", CSP)
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.startswith(("/api/", "/mcp")):
        response.headers["Cache-Control"] = "no-store"
    return response


class CheckRequest(BaseModel):
    text: str = Field(..., description="Brief or memo text containing case citations.")
    suggest: bool = Field(True, description="Look up the real case behind each fabricated citation.")
    as_of: str | int | None = Field(None, description="Check as of this year or date, such as 2023.")


class WhatIfRequest(BaseModel):
    case_id: str = Field(..., description="The case to overrule hypothetically, such as US:545:967.")
    text: str | None = Field(None, description="A brief to re-check under the hypothetical overruling.")


def _bad(e):
    raise HTTPException(413 if "limit" in str(e) else 422, str(e))


@app.post("/api/check")
def api_check(req: CheckRequest):
    try:
        return service.check_text(req.text, req.as_of, req.suggest)
    except ValueError as e:
        _bad(e)


@app.post("/api/markup")
async def api_markup(file: UploadFile = File(...), as_of: str | None = Form(None)):
    """Check an uploaded .docx, .md, or .txt brief in memory and return the marked-up file."""
    filename = Path(file.filename or "brief.docx").name
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ("docx", "md", "txt"):
        raise HTTPException(422, f"Unsupported file type '.{ext}'. Upload a .docx, .md, or .txt file.")
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Uploaded file exceeds the 10 MB limit.")
    try:
        as_of_val = service.as_of_year(as_of) if as_of not in (None, "") else None
        out_bytes, summary, media_type = markup.markup_file(data, filename, as_of=as_of_val)
    except UnicodeDecodeError as e:
        raise HTTPException(422, f"Could not decode text file as UTF-8: {e}")
    except ValueError as e:
        _bad(e)
    stem = filename.rsplit(".", 1)[0] if "." in filename else filename
    safe_stem = re.sub(r"[^A-Za-z0-9._\- ]+", "_", stem).strip() or "brief"
    out_name = f"{safe_stem}.redline.{ext}"
    return Response(
        content=out_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{out_name}"',
            "X-Redline-Summary": json.dumps(summary),
        },
    )


@app.get("/api/suggest")
def api_suggest(name: str):
    """The real cases with this name: the repair for a fabricated citation."""
    return service.suggest(name)


@app.get("/api/authority")
def api_authority(q: str, circuit: str | None = None, limit: int = 5, as_of: str | None = None):
    try:
        return service.find_authority(q, circuit, limit, as_of)
    except ValueError as e:
        _bad(e)


@app.get("/api/related")
def api_related(ids: str, limit: int = 5):
    return service.related([i.strip() for i in ids.split(",")], limit)


@app.post("/api/what-if")
def api_what_if(req: WhatIfRequest):
    try:
        found = service.what_if(req.case_id, req.text)
    except ValueError as e:
        _bad(e)
    if not found:
        raise HTTPException(404, f"No case with id {req.case_id}.")
    return found


@app.get("/api/case/{case_id}")
def api_case(case_id: str):
    found = service.get_case(case_id)
    if not found:
        raise HTTPException(404, f"No case with id {case_id}. Ids look like US:467:837 or F3d:925:1291.")
    return found


@app.get("/api/search")
def api_search(q: str, limit: int = 10):
    return service.search(q, limit)


@app.get("/api/coverage")
def api_coverage():
    return service.get_coverage()


app.mount("/mcp", mcp.streamable_http_app())

if WEB.is_dir():
    @app.get("/extension", include_in_schema=False)
    def extension():
        return FileResponse(WEB / "extension.html")

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / ("index.html" if (WEB / "index.html").exists() else "app.html"))

    @app.get("/app", include_in_schema=False)
    def checker():
        return FileResponse(WEB / "app.html")

    @app.get("/replay", include_in_schema=False)
    def replay():
        return FileResponse(WEB / "replay.html")
