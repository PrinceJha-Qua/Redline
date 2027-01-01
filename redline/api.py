"""HTTP API.

    POST /api/check          {"text": "...", "as_of": 2023}  -> verdict for every citation and quotation
    POST /api/record         {"text": "...", "format": "pdf"}  -> a proof record that can be rerun
    POST /api/certificate    a brief and who signs it  -> a verification certificate to sign and attach
    POST /api/rerun          a proof record or certificate  -> does every answer still come out the same?
    POST /api/toa            a brief (.pdf, .docx, .txt)  -> its table of authorities, and what is wrong with the one in it
    POST /api/toa/file       the same brief  -> a Word file with the table in it
    GET  /api/page           the real case on a page of a volume, and its neighbours
    GET  /api/suggest?name=  the real cases with a name (the repair for a fabricated citation)
    GET  /api/authority?q=   real cases courts have cited for a proposition (&circuit=3d&as_of=2019)
    GET  /api/related?ids=   cases courts cite together with these
    POST /api/what-if        {"case_id": "...", "text": "..."}  -> overrule a case hypothetically
    GET  /api/case/{id}      one case, its status and neighbours
    GET  /api/search?q=      cases by name
    GET  /api/courts         every court that can be picked, and the judges with AI orders on file
    GET  /api/court-rules?court=&judge=  the AI rules that apply there, with the exact wording to sign
    GET  /api/coverage       what Redline holds (also the health check)
    /mcp                     the same operations as MCP tools
"""
import contextlib
import os
import json
import re
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import certificate_pdf, guard, markup, record_pdf, rules, service
from .directory import directory
from .mcp_server import mcp
from .stamp import StampError

_KNOWN = ("Varghese v. China Southern Airlines Co., 925 F.3d 1339 (11th Cir. 2019). "
          "Chevron U.S.A. Inc. v. NRDC, 467 U.S. 837 (1984).")
MAX_UPLOAD_BYTES = 10 * 1024 * 1024

# Uploads stay in memory: Starlette spools a multipart file to a temporary file on disk once it passes
# spool_max_size (1 MB by default). Raising it above the upload limit keeps every accepted brief in RAM.
from starlette.formparsers import MultiPartParser  # noqa: E402
MultiPartParser.spool_max_size = MAX_UPLOAD_BYTES + 1024 * 1024

# Every response carries this policy: the pages may load and send data only to this server.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'; "
       "object-src 'none'")

# The pane inside Word needs Microsoft's Office.js, which may only be loaded from Microsoft, and Word on the web
# shows it in a frame. It still may send data only to this server.
_OFFICE_JS = "https://officeapis.public.onecdn.static.microsoft"
_WORD_WEB = "https://*.officeapps.live.com https://*.office.com https://*.cloud.microsoft https://*.sharepoint.com"
WORD_CSP = (CSP.replace("script-src 'self'", f"script-src 'self' {_OFFICE_JS}")
            .replace("frame-ancestors 'none'", f"frame-ancestors {_WORD_WEB}"))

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
              description="Checks US case citations against a database of US case law, and quotations against the "
                          "text of the opinions. Every citation verdict comes from a database query and every quotation "
                          "verdict from a word-for-word comparison; nothing is written to the store.",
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


guard.keep_queries_out_of_the_log()
app.add_middleware(guard.Guard, hosted=os.getenv("REDLINE_HOSTED") == "1")


class CheckRequest(BaseModel):
    text: str = Field(..., description="Brief or memo text containing case citations.")
    suggest: bool = Field(True, description="Look up the real case behind each fabricated citation.")
    as_of: str | int | None = Field(None, description="Check as of this year or date, such as 2023.")


class RecordRequest(BaseModel):
    text: str = Field(..., description="Brief or memo text containing case citations.")
    as_of: str | int | None = Field(None, description="Check as of this year or date, such as 2023.")
    format: Literal["json", "pdf"] = Field("json", description="json, or a PDF with the same record attached.")


class WhatIfRequest(BaseModel):
    case_id: str = Field(..., description="The case to overrule hypothetically, such as US:545:967.")
    text: str | None = Field(None, description="A brief to re-check under the hypothetical overruling.")


def _bad(e):
    raise HTTPException(413 if "limit" in str(e) else 422, str(e))


def _safe(stem):
    return re.sub(r"[^A-Za-z0-9._\- ]+", "_", stem).strip() or "brief"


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
    out_name = f"{_safe(stem)}.redline.{ext}"
    return Response(
        content=out_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{out_name}"',
            "X-Redline-Summary": json.dumps(summary),
        },
    )


def _record_response(record, fmt, stem="brief"):
    out_name = f"{_safe(stem)}.proof-record.{fmt}"
    body = record_pdf.render(record) if fmt == "pdf" else json.dumps(record, indent=1, ensure_ascii=False).encode()
    return Response(body, media_type="application/pdf" if fmt == "pdf" else "application/json", headers={
        "Content-Disposition": f'attachment; filename="{out_name}"', "X-Redline-Summary": json.dumps(record["summary"])})


def _read_upload(file):
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Uploaded file exceeds the 10 MB limit.")
    return data


def _brief_text(data, name):
    try:
        return markup.read_brief(data, name)
    except UnicodeDecodeError:
        raise HTTPException(422, "Could not read the brief as UTF-8 text.")
    except ValueError as e:
        _bad(e)


@app.post("/api/record")
def api_record(req: RecordRequest):
    """Check a brief and return its proof record: every verdict, the real case on each cited page, and the
    queries behind them. Rerun it with /api/rerun."""
    try:
        return _record_response(service.make_record(req.text, req.as_of), req.format)
    except ValueError as e:
        _bad(e)


@app.post("/api/record/file")
def api_record_file(file: UploadFile = File(...), as_of: str | None = Form(None),
                    format: Literal["json", "pdf"] = Form("pdf")):
    """The proof record for an uploaded .pdf, .docx, .md or .txt brief."""
    name = Path(file.filename or "brief.docx").name
    data = _read_upload(file)
    text = _brief_text(data, name)
    try:
        return _record_response(service.make_record(text, as_of, name, data), format, name.rsplit(".", 1)[0])
    except ValueError as e:
        _bad(e)


@app.post("/api/certificate/preview")
def api_certificate_preview(file: UploadFile = File(...), as_of: str | None = Form(None)):
    """What a certificate for this brief would leave to the signer, before making one."""
    text = _brief_text(_read_upload(file), Path(file.filename or "brief.docx").name)
    try:
        return service.certificate_preview(text, as_of)
    except ValueError as e:
        _bad(e)


@app.post("/api/certificate")
def api_certificate(file: UploadFile = File(...), as_of: str | None = Form(None),
                    details: str = Form("{}", max_length=500_000, description="JSON: title, case_name, case_number, court, "
                                        "judge, signer, bar_number, firm, ai, ai_detail, statement {text, rule, url}, found_in"),
                    timestamp: bool = Form(False, description="Also ask a public timestamp service to sign the "
                                           "certificate's hash. Nothing but the hash is sent."),
                    format: Literal["json", "pdf"] = Form("pdf")):
    """A verification certificate for an uploaded brief, ready to sign. Check it later with /api/rerun."""
    name = Path(file.filename or "brief.docx").name
    data = _read_upload(file)
    text = _brief_text(data, name)
    try:
        made = service.make_certificate(text, as_of, name, data, json.loads(details), timestamp)
    except StampError as e:
        raise HTTPException(502, str(e))
    except (ValueError, RecursionError) as e:
        if isinstance(e, (json.JSONDecodeError, RecursionError)):
            raise HTTPException(422, "details must be JSON.")
        _bad(e)
    body = certificate_pdf.render(made) if format == "pdf" else json.dumps(made, indent=1, ensure_ascii=False).encode("utf-8", "replace")
    return Response(body, media_type="application/pdf" if format == "pdf" else "application/json", headers={
        "Content-Disposition": f'attachment; filename="{_safe(name.rsplit(".", 1)[0])}.certificate.{format}"'})


@app.post("/api/rerun")
def api_rerun(record: UploadFile = File(...), brief: UploadFile | None = File(None)):
    """Run a proof record or certificate (.json, or the PDF that carries it) again and compare every answer. With
    the brief, also check that it is the same document and that no citation was left out."""
    data = _read_upload(record)
    file = _read_upload(brief) if brief else None
    text = _brief_text(file, Path(brief.filename or "brief.docx").name) if brief else None
    try:
        return service.rerun_record(data, text, file)
    except ValueError as e:
        _bad(e)


def _toa(work, file, *args):
    name = Path(file.filename or "brief.docx").name
    try:
        return work(_read_upload(file), name, *args)
    except UnicodeDecodeError:
        raise HTTPException(422, "Could not read the brief as UTF-8 text.")
    except ValueError as e:
        _bad(e)


@app.post("/api/toa")
def api_toa(file: UploadFile = File(...), as_of: str | None = Form(None)):
    """Build the table of authorities of a .pdf, .docx, .txt or .md brief, and check the table already in it:
    missing and uncited authorities, wrong page numbers, citations that differ, and cases that do not exist."""
    return _toa(service.table_of_authorities, file, as_of)


@app.post("/api/toa/file")
def api_toa_file(file: UploadFile = File(...), as_of: str | None = Form(None), passim: bool = Form(False)):
    """The table as a Word file. A .docx brief comes back whole, with every citation marked and the table in it."""
    out, result, done = _toa(service.table_of_authorities_file, file, as_of, passim)
    stem = Path(file.filename or "brief").name.rsplit(".", 1)[0]
    summary = {"authorities": len(result["authorities"]), "problems": len(result["problems"]), "done": done}
    return Response(out, media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document", headers={
        "Content-Disposition": f'attachment; filename="{_safe(stem)}.toa.docx"', "X-Redline-Summary": json.dumps(summary)})


@app.get("/api/page")
def api_page(volume: str, page: int = Query(ge=0, le=10**12)):
    """The real case on a page of a volume (key such as F3d:925), with the cases before and after it."""
    found = service.pages_around(volume, page)
    if not found:
        raise HTTPException(404, f"No volume {volume} in this store. Keys look like F3d:925 or US:410.")
    return found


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


@app.get("/api/courts")
def api_courts():
    """Every court that can be picked, with the judges whose own AI orders are on file."""
    return rules.list_courts()


@app.get("/api/court-rules")
def api_court_rules(court: str, judge: str | None = None, on: str | None = None):
    """The AI rules on file for a court and judge: what they require, the exact wording, and the source."""
    try:
        return rules.lookup(court, judge, on)
    except ValueError as e:
        _bad(e)


@app.get("/api/coverage")
def api_coverage():
    return service.get_coverage()


@app.get("/healthz", include_in_schema=False)
def healthz():
    """For monitors: 200 only if a known fake is still proved and a known case still verifies."""
    found = [c["verdict"] for c in service.check_text(_KNOWN, suggest=False)["citations"]]
    ok = found == ["FABRICATED", "VERIFIED"]
    return JSONResponse({"ok": ok, "cases": service.store().meta["cases"], "directory": bool(directory().about())},
                        status_code=200 if ok else 503)


app.mount("/mcp", mcp.streamable_http_app())

if WEB.is_dir():
    @app.get("/extension", include_in_schema=False)
    def extension():
        return FileResponse(WEB / "extension.html")

    @app.get("/word", include_in_schema=False)
    def word():
        return FileResponse(WEB / "word.html", headers={"Content-Security-Policy": WORD_CSP})

    app.mount("/static", StaticFiles(directory=WEB), name="static")

    @app.get("/", include_in_schema=False)
    def index():
        return FileResponse(WEB / ("index.html" if (WEB / "index.html").exists() else "app.html"))

    @app.get("/app", include_in_schema=False)
    def checker():
        return FileResponse(WEB / "app.html")

    @app.get("/rerun", include_in_schema=False)
    def rerun():
        return FileResponse(WEB / "rerun.html")

    @app.get("/certificate", include_in_schema=False)
    def certificate():
        return FileResponse(WEB / "certificate.html")

    @app.get("/rules", include_in_schema=False)
    def court_rules():
        return FileResponse(WEB / "rules.html")

    @app.get("/coverage", include_in_schema=False)
    def coverage_page():
        return FileResponse(WEB / "coverage.html")

    @app.get("/toa", include_in_schema=False)
    def toa_page():
        return FileResponse(WEB / "toa.html")

    @app.get("/privacy", include_in_schema=False)
    def privacy_page():
        return FileResponse(WEB / "privacy.html")

    @app.get("/terms", include_in_schema=False)
    def terms_page():
        return FileResponse(WEB / "terms.html")

    @app.get("/replay", include_in_schema=False)
    def replay():
        return FileResponse(WEB / "replay.html")

    @app.get("/benchmark", include_in_schema=False)
    def benchmark():
        return FileResponse(WEB / "benchmark.html")
