"""Mark up legal briefs (.docx, .md, .txt) with Redline citation verdicts.

Every verdict comes from redline.service.check_text; this module only formats and inserts
tracked changes and comments without altering any verdict logic.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import io
import re
import zipfile

import docx
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from lxml import etree

from . import quotes, service
from .status import in_words

_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"
_AUTHOR = "Redline"
_INITIALS = "R"
_GAP_RE = re.compile(r"[.,;:\s'\"’”]*")



def _one_repair(c: dict):
    """The repair to write into the document, or None. One candidate is used as is. Several candidates
    ("Campbell v. Air Jamaica" is real in the 2d Cir., the 11th Cir. and S.D. Fla.) are narrowed to the
    one from the court the brief names; if that is not exactly one, the brief gets a comment, not an edit."""
    from .verify import _circuit
    suggestions = c.get("suggestions") or []
    if len(suggestions) <= 1:
        return suggestions[0] if suggestions else None
    cited = _circuit(c.get("court"))
    same = [s for s in suggestions if cited and _circuit(s.get("court")) == cited]
    return same[0] if len(same) == 1 else None

def _today_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")


def _comment_text(c: dict) -> str | None:
    """Return the Redline comment string for a citation or quotation, or None when there is nothing to flag."""
    if "differences" in c or c["verdict"] == "NOT_CHECKED":  # a quotation (redline/quotes.py)
        return quotes.comment(c)
    verdict = c["verdict"]
    if verdict == "FABRICATED":
        parts = [f"Redline: FABRICATED. {c['reason']}"]
        actual = next((n for n in (c.get("evidence") or {}).get("nodes") or [] if n.get("role") == "actual"), None)
        if actual:
            yr = f" ({actual['year']})" if actual.get("year") else ""
            parts.append(f"Evidence: {actual['label']}, {actual['cite']}{yr}.")
        parts.append("Verify before accepting.")
        return " ".join(parts)

    if verdict == "UNVERIFIABLE":
        if c.get("reason_code") == "after_coverage":
            return "Redline: UNVERIFIABLE. Too recent for Redline's data: check by hand."
        return f"Redline: UNVERIFIABLE. Not checked: {c['reason']}"

    # VERIFIED
    status = c.get("status")
    warnings = list(c.get("warnings") or [])
    if status in ("overruled", "overruled in part"):
        ov = (c.get("overruled_by") or [None])[0]
        body = in_words(ov) if ov else c["reason"]
        if warnings:
            body += " " + " ".join(warnings)
        return f"Redline: VERIFIED ({status}). {body}"

    if status == "caution":
        ch = (c.get("stands_on") or [None])[0]
        if ch:
            body = (
                f"Relies on {ch['case']['name']}, {ch['case']['cite']}, "
                f"later overruled by {ch['overruled_by']['name']} ({ch['overruled_by']['year']})."
            )
        else:
            body = c["reason"]
        if warnings:
            body += " " + " ".join(warnings)
        return f"Redline: VERIFIED (caution). {body}"

    if warnings:
        return f"Redline: VERIFIED (warning). {' '.join(warnings)}"

    return None


def _in_order(result) -> list[dict]:
    """Citations and quotations together, as they come in the text."""
    return sorted(result["citations"] + result["quotes"], key=lambda c: c["span"][0])


def _count_quotes(summary: dict, result: dict) -> None:
    summary["quotes"] += result["quote_summary"]["quotes"]
    summary["quotes_flagged"] += sum(q["verdict"] in quotes.FLAGGED for q in result["quotes"])
    summary["wrong_pages"] += result["quote_summary"]["wrong_page"]


def _display_span(para_text: str, local_start: int, local_end: int, cite: dict) -> tuple[int, int]:
    """Extend a citation's span back to include its immediately preceding case name if present."""
    cname = cite.get("name") or cite.get("short_name") or ""
    if cname and ": " in cname and " v. " in cname.split(": ", 1)[1]:
        cname = cname.split(": ", 1)[1]
    if cname:
        before = para_text[:local_start]
        idx = before.rfind(cname)
        if idx >= 0 and _GAP_RE.fullmatch(before[idx + len(cname):]):
            return idx, local_end
    return local_start, local_end


def _run_pieces(r_elem) -> list[tuple[str, str]]:
    """Extract ordered (kind, text) pieces from a w:r element."""
    pieces: list[tuple[str, str]] = []
    for child in r_elem:
        tag = child.tag
        if tag == qn("w:t"):
            txt = child.text or ""
            if txt:
                pieces.append(("t", txt))
        elif tag == qn("w:tab"):
            pieces.append(("tab", "\t"))
        elif tag in (qn("w:br"), qn("w:cr")):
            pieces.append((tag.split("}")[-1], "\n"))
        elif tag == qn("w:noBreakHyphen"):
            pieces.append(("noBreakHyphen", "-"))
    return pieces


def _make_run_from_pieces(r_template, pieces: list[tuple[str, str]], deleted: bool = False):
    """Build a new w:r element cloning rPr from r_template with the given pieces."""
    r = OxmlElement("w:r")
    rpr = r_template.find(qn("w:rPr"))
    if rpr is not None:
        r.append(deepcopy(rpr))
    text_tag = "w:delText" if deleted else "w:t"
    for kind, val in pieces:
        if kind == "t":
            el = OxmlElement(text_tag)
            el.set(_XML_SPACE, "preserve")
            el.text = val
            r.append(el)
        elif kind == "tab":
            r.append(OxmlElement("w:tab"))
        elif kind in ("br", "cr"):
            r.append(OxmlElement(f"w:{kind}"))
        elif kind == "noBreakHyphen":
            r.append(OxmlElement("w:noBreakHyphen"))
    return r


def _split_pieces(pieces: list[tuple[str, str]], offset: int) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    """Split a list of (kind, text) pieces at character offset `offset`."""
    left: list[tuple[str, str]] = []
    right: list[tuple[str, str]] = []
    pos = 0
    for kind, val in pieces:
        n = len(val)
        if pos + n <= offset:
            left.append((kind, val))
        elif pos >= offset:
            right.append((kind, val))
        else:
            cut = offset - pos
            if cut > 0:
                left.append((kind, val[:cut]))
            if cut < n:
                right.append((kind, val[cut:]))
        pos += n
    return left, right


def runs_of(p):
    """The runs of a paragraph that are in the document's current text, wherever they sit: in a tracked insertion, a
    link, a content control or a field. Tracked deletions do not count. Runs of a text box inside the paragraph belong
    to the box's paragraphs."""
    skip = {qn("w:del"), qn("w:moveFrom")}
    for r in p.iter(qn("w:r")):
        up = r.getparent()
        while up is not p and up.tag not in skip and up.tag != qn("w:p"):
            up = up.getparent()
        if up is p:
            yield r


def paragraphs_of(root):
    """Every paragraph once. Word stores a text box twice, the second time for old programs."""
    for p in root.iter(qn("w:p")):
        if next(p.iterancestors(_FALLBACK), None) is None:
            yield p


_FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"


def _paragraph_runs(p_elem) -> tuple[str, list[dict]]:
    """Return (plain_text, run_records) for all text-bearing w:r elements in a paragraph."""
    records: list[dict] = []
    buf: list[str] = []
    pos = 0
    for r in list(runs_of(p_elem)):
        pieces = _run_pieces(r)
        txt = "".join(val for _, val in pieces)
        if not txt:
            continue
        records.append({"elem": r, "start": pos, "end": pos + len(txt), "pieces": pieces})
        buf.append(txt)
        pos += len(txt)
    return "".join(buf), records


# Where a comment mark or a new insertion may stand; inside these, it goes beside the element instead.
_WRAPS = {qn(f"w:{t}") for t in ("ins", "moveTo", "fldSimple", "smartTag")}


def _outside(elem):
    while elem.getparent().tag in _WRAPS:
        elem = elem.getparent()
    return elem


def _split_record_at(records: list[dict], idx: int, offset: int) -> int:
    """Split record `idx` at paragraph-local char `offset`. Returns index of the right-hand piece."""
    rec = records[idx]
    local_cut = offset - rec["start"]
    if local_cut <= 0:
        return idx
    if local_cut >= rec["end"] - rec["start"]:
        return idx + 1
    left_p, right_p = _split_pieces(rec["pieces"], local_cut)
    r_elem = rec["elem"]
    parent = r_elem.getparent()
    left_r = _make_run_from_pieces(r_elem, left_p)
    right_r = _make_run_from_pieces(r_elem, right_p)
    pos_in_parent = list(parent).index(r_elem)
    parent.remove(r_elem)
    parent.insert(pos_in_parent, right_r)
    parent.insert(pos_in_parent, left_r)
    records[idx:idx + 1] = [
        {"elem": left_r, "start": rec["start"], "end": offset, "pieces": left_p},
        {"elem": right_r, "start": offset, "end": rec["end"], "pieces": right_p},
    ]
    return idx + 1


def _convert_run_to_del(r_elem) -> None:
    """Convert w:t elements inside an existing w:r into w:delText (in-place)."""
    for child in list(r_elem):
        if child.tag == qn("w:t"):
            dt = OxmlElement("w:delText")
            dt.set(_XML_SPACE, "preserve")
            dt.text = child.text or ""
            idx = list(r_elem).index(child)
            r_elem.remove(child)
            r_elem.insert(idx, dt)


def _part_element(part, cache: dict):
    """Return the parsed XML root for a story part, handling both XmlPart and generic opc.Part."""
    if hasattr(part, "element"):
        return part.element
    if part not in cache:
        cache[part] = parse_xml(part.blob)
    return cache[part]


def _iter_note_paragraphs(doc, rel_type: str, item_tag: str, part_cache: dict):
    """Yield every w:p inside footnotes or endnotes, skipping separators."""
    for rel in doc.part.rels.values():
        if rel.reltype != rel_type:
            continue
        root = _part_element(rel.target_part, part_cache)
        for note in root.findall(qn(item_tag)):
            if note.get(qn("w:type")) in ("separator", "continuationSeparator"):
                continue
            for p in note.findall(qn("w:p")):
                yield p


def _iter_all_paragraphs(doc, part_cache: dict):
    """Yield paragraph elements across document body, footnotes, and endnotes."""
    yield from paragraphs_of(doc.element.body)
    yield from _iter_note_paragraphs(doc, RT.FOOTNOTES, "w:footnote", part_cache)
    yield from _iter_note_paragraphs(doc, RT.ENDNOTES, "w:endnote", part_cache)


def _next_rev_id(doc, part_cache: dict) -> int:
    """Find the highest existing w:id on w:del / w:ins across the document and start after it."""
    max_id = 0
    for p in _iter_all_paragraphs(doc, part_cache):
        for el in p.xpath(".//w:del | .//w:ins | .//w:moveFrom | .//w:moveTo"):
            val = el.get(qn("w:id"))
            if val and val.isdigit():
                max_id = max(max_id, int(val))
    return max_id + 1


def _add_comment(doc, text: str) -> int:
    cm = doc.comments.add_comment(text=text, author=_AUTHOR, initials=_INITIALS)
    return int(cm.comment_id)


def _ensure_note_comment_rels(doc) -> None:
    """Link footnotes/endnotes parts to comments.xml when comments exist."""
    if doc.part._comments_part is None:
        return
    cpart = doc.part._comments_part
    for rel_type in (RT.FOOTNOTES, RT.ENDNOTES):
        for rel in doc.part.rels.values():
            if rel.reltype == rel_type:
                note_part = rel.target_part
                if RT.COMMENTS not in {r.reltype for r in note_part.rels.values()}:
                    note_part.relate_to(cpart, RT.COMMENTS)


def decode(data: bytes) -> str:
    """The text of a .txt or .md file: UTF-8, UTF-16 with its mark (Notepad's "Unicode"), or Windows-1252, which older
    Windows programs write. A file that is not text is refused."""
    if data[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return data.decode("utf-16")
        except UnicodeDecodeError:
            raise ValueError("This file could not be read as text.") from None
    if b"\0" in data:
        raise ValueError("This file could not be read as text. Save it as .docx, .pdf or .txt first.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        pass
    try:
        return data.decode("cp1252")
    except UnicodeDecodeError:
        raise ValueError("This file could not be read as text. Save it as .docx, .pdf or .txt first.") from None


# A .docx is a zip file, and a small one can unpack to gigabytes. Reading XML takes about 25 times its size in memory.
MAX_DOCX_XML = 16 * 1024 * 1024
MAX_DOCX_TOTAL = 200 * 1024 * 1024


def _check_unpacked_size(data):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = z.infolist()  # zipfile never reads a part past the size listed here
    xml = sum(p.file_size for p in parts if p.filename.lower().endswith((".xml", ".rels")))
    if xml > MAX_DOCX_XML or sum(p.file_size for p in parts) > MAX_DOCX_TOTAL:
        raise _TooLarge("This Word file is over the size limit once unpacked. Split it, or save it as .pdf or .txt.")


class _TooLarge(ValueError):
    pass


def _open_docx(data: bytes):
    try:
        _check_unpacked_size(data)
        doc = docx.Document(io.BytesIO(data))
        doc.element.body.tag  # a file can open and still have no body
        return doc
    except _TooLarge:
        raise
    except Exception:  # python-docx raises zip, key and XML errors on a file that is not Word
        raise ValueError("This .docx file could not be read as a Word document.") from None


def read_brief(data: bytes, filename: str) -> str:
    """The text Redline checks in a .pdf, .docx, .md or .txt file: for Word, the body, footnotes and endnotes."""
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext in ("md", "txt"):
        return decode(data)
    if ext == "pdf":
        from . import pages  # pages reads Word files with this module
        return pages.paragraphs(pages.read(data, filename).text)
    if ext != "docx":
        raise ValueError(f"Unsupported file type '.{ext}'. Use a .pdf, .docx, .md, or .txt file.")
    doc = _open_docx(data)
    texts = (_paragraph_runs(p)[0] for p in _iter_all_paragraphs(doc, {}))
    return "\n\n".join(t for t in texts if t.strip())


def markup_docx(data: bytes, as_of=None) -> tuple[bytes, dict]:
    """Check a .docx brief and return (marked_up_bytes, summary).

    Reads body paragraphs, footnotes, and endnotes; splits runs at citation span edges while
    preserving w:rPr; wraps FABRICATED citations in w:del (with w:ins when one unambiguous repair
    exists); and attaches comments in comments.xml for all flagged citations.
    """
    doc = _open_docx(data)
    part_cache: dict = {}
    today = _today_iso()
    rev_id = _next_rev_id(doc, part_cache)

    # 1. Read every paragraph/note and index its character offset in the combined check string.
    para_entries: list[dict] = []
    chunks: list[list[dict]] = []
    cur_chunk: list[dict] = []
    cur_len = 0

    for p_elem in _iter_all_paragraphs(doc, part_cache):
        ptxt, recs = _paragraph_runs(p_elem)
        if not ptxt.strip():
            continue
        sep = 2 if cur_chunk else 0
        if cur_chunk and cur_len + sep + len(ptxt) > service.MAX_TEXT:
            chunks.append(cur_chunk)
            cur_chunk = []
            cur_len = 0
            sep = 0
        entry = {"p": p_elem, "text": ptxt, "records": recs, "start": cur_len + sep, "end": cur_len + sep + len(ptxt)}
        cur_chunk.append(entry)
        para_entries.append(entry)
        cur_len = entry["end"]
    if cur_chunk:
        chunks.append(cur_chunk)

    summary = {
        "citations": 0,
        "verified": 0,
        "fabricated": 0,
        "unverifiable": 0,
        "overruled": 0,
        "caution": 0,
        "comments": 0,
        "tracked_changes": 0,
        "quotes": 0,
        "quotes_flagged": 0,
        "wrong_pages": 0,
        "deletions": 0,
        "insertions": 0,
    }

    # 2. Check each chunk via service.check_text and map citations back to paragraphs.
    by_para: dict[int, list[tuple[int, int, dict]]] = {}
    for chunk in chunks:
        full_text = "\n\n".join(e["text"] for e in chunk)
        res = service.check_text(full_text, as_of=as_of, suggest=True)
        s = res["summary"]
        for k in ("citations", "verified", "fabricated", "unverifiable", "overruled", "caution"):
            summary[k] += s[k]
        _count_quotes(summary, res)

        p_idx = 0
        for c in _in_order(res):
            g_start, g_end = c["span"]
            while p_idx < len(chunk) and chunk[p_idx]["end"] < g_start:
                p_idx += 1
            if p_idx >= len(chunk):
                continue
            entry = chunk[p_idx]
            if g_start < entry["start"] or g_end > entry["end"]:
                continue
            l_start = g_start - entry["start"]
            l_end = g_end - entry["start"]
            d_start, d_end = _display_span(entry["text"], l_start, l_end, c)
            by_para.setdefault(id(entry["p"]), []).append((d_start, d_end, c))

    # 3. Mutate each paragraph right-to-left so earlier run offsets stay exact.
    any_notes_comment = False
    for entry in para_entries:
        items = by_para.get(id(entry["p"]))
        if not items:
            continue
        items.sort(key=lambda x: (x[0], x[1]), reverse=True)
        records = entry["records"]
        last_applied_start = len(entry["text"]) + 1
        in_note = entry["p"].getparent().tag in (qn("w:footnote"), qn("w:endnote"))

        for d_start, d_end, c in items:
            if d_end > last_applied_start:
                continue  # skip overlapping span
            ctext = _comment_text(c)
            if ctext is None:
                continue  # clean good-law citation: nothing added
            last_applied_start = d_start

            # Split runs at span edges
            first_idx = next(i for i, r in enumerate(records) if r["end"] > d_start)
            if records[first_idx]["start"] < d_start:
                first_idx = _split_record_at(records, first_idx, d_start)
            last_idx = next(i for i, r in enumerate(records) if r["end"] >= d_end)
            if records[last_idx]["end"] > d_end:
                _split_record_at(records, last_idx, d_end)

            span_recs = records[first_idx:last_idx + 1]
            first_r = span_recs[0]["elem"]
            last_r = span_recs[-1]["elem"]
            cid = _add_comment(doc, ctext)
            summary["comments"] += 1
            if in_note:
                any_notes_comment = True

            c_start = OxmlElement("w:commentRangeStart")
            c_start.set(qn("w:id"), str(cid))
            c_end = OxmlElement("w:commentRangeEnd")
            c_end.set(qn("w:id"), str(cid))
            c_ref_r = OxmlElement("w:r")
            c_ref = OxmlElement("w:commentReference")
            c_ref.set(qn("w:id"), str(cid))
            c_ref_r.append(c_ref)

            _outside(first_r).addprevious(c_start)
            if c["verdict"] == "FABRICATED":
                # one deletion for each stretch of runs that share a parent (a citation can be half inside a link)
                del_el = None
                for rec in span_recs:
                    run = rec["elem"]
                    if del_el is None or run.getparent() is not del_el.getparent() or run.getprevious() is not del_el:
                        del_el = OxmlElement("w:del")
                        del_el.set(qn("w:id"), str(rev_id))
                        rev_id += 1
                        del_el.set(qn("w:author"), _AUTHOR)
                        del_el.set(qn("w:date"), today)
                        run.addprevious(del_el)
                    del_el.append(run)
                    _convert_run_to_del(run)
                summary["deletions"] += 1
                summary["tracked_changes"] += 1
                after = _outside(del_el)
                after.addnext(c_end)
                c_end.addnext(c_ref_r)

                s = _one_repair(c)
                if s:
                    ins_el = OxmlElement("w:ins")
                    ins_el.set(qn("w:id"), str(rev_id))
                    rev_id += 1
                    ins_el.set(qn("w:author"), _AUTHOR)
                    ins_el.set(qn("w:date"), today)
                    if first_r is not last_r:
                        ins_el.append(_make_run_from_pieces(first_r, [("t", s["name"])]))
                        ins_el.append(_make_run_from_pieces(last_r, [("t", f", {s['cite']}")]))
                    else:
                        ins_el.append(_make_run_from_pieces(last_r, [("t", f"{s['name']}, {s['cite']}")]))
                    c_ref_r.addnext(ins_el)
                    summary["insertions"] += 1
                    summary["tracked_changes"] += 1
            else:
                _outside(last_r).addnext(c_end)
                c_end.addnext(c_ref_r)

    if any_notes_comment:
        _ensure_note_comment_rels(doc)

    for part, root in part_cache.items():
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)

    out = io.BytesIO()
    doc.save(out)
    return out.getvalue(), summary


def _check_chunked(text: str, as_of=None) -> tuple[list[dict], dict]:
    """Run service.check_text across text, splitting at paragraph boundaries if > MAX_TEXT."""
    counted = ("citations", "verified", "fabricated", "unverifiable", "overruled", "caution")
    summary = {**dict.fromkeys(counted, 0), "quotes": 0, "quotes_flagged": 0, "wrong_pages": 0}
    if len(text) <= service.MAX_TEXT:
        res = service.check_text(text, as_of=as_of, suggest=True)
        summary.update(res["summary"])
        _count_quotes(summary, res)
        return _in_order(res), summary

    citations: list[dict] = []
    pos = 0
    n = len(text)
    while pos < n:
        end = min(n, pos + service.MAX_TEXT)
        if end < n:
            cut = text.rfind("\n\n", pos, end)
            if cut > pos:
                end = cut + 2
        chunk = text[pos:end]
        res = service.check_text(chunk, as_of=as_of, suggest=True)
        for k in counted:
            summary[k] += res["summary"][k]
        _count_quotes(summary, res)
        for c in _in_order(res):
            a, b = c["span"]
            citations.append({**c, "span": [a + pos, b + pos]})
        pos = end
    return citations, summary


def markup_md(text: str, as_of=None) -> tuple[str, dict]:
    """Mark up a Markdown brief: ~~citation~~[^rN] for FABRICATED, [^rN] for other flags."""
    citations, base_summary = _check_chunked(text, as_of=as_of)
    flagged: list[tuple[int, int, dict, str, int]] = []
    footnotes: list[str] = []
    n = 0
    for c in citations:
        ctext = _comment_text(c)
        if ctext is None:
            continue
        n += 1
        if c["verdict"] == "FABRICATED":
            s = _one_repair(c)
            if s:
                ctext = ctext.replace(
                    "Verify before accepting.",
                    f"Suggested repair: {s['name']}, {s['cite']}. Verify before accepting.",
                )
        a, b = c["span"]
        flagged.append((a, b, c, ctext, n))
        footnotes.append(f"[^r{n}]: {ctext}")

    out = text
    for a, b, c, _ctext, idx in sorted(flagged, key=lambda x: x[0], reverse=True):
        span_txt = out[a:b]
        if c["verdict"] == "FABRICATED":
            rep = f"~~{span_txt}~~[^r{idx}]"
        else:
            rep = f"{span_txt}[^r{idx}]"
        out = out[:a] + rep + out[b:]

    if footnotes:
        out = out.rstrip("\n") + "\n\n" + "\n".join(footnotes) + "\n"

    summary = {
        **base_summary,
        "comments": len(footnotes),
        "tracked_changes": sum(1 for _, _, c, _, _ in flagged if c["verdict"] == "FABRICATED"),
    }
    return out, summary


def markup_txt(text: str, as_of=None) -> tuple[str, dict]:
    """Keep plain text unchanged and append a numbered --- Redline report --- section."""
    citations, base_summary = _check_chunked(text, as_of=as_of)
    lines: list[str] = []
    for c in citations:
        ctext = _comment_text(c)
        if ctext is None:
            continue
        line_no = text.count("\n", 0, c["span"][0]) + 1
        verdict = c["verdict"].replace("_", " ") if c["verdict"] != "VERIFIED" else f"VERIFIED ({c.get('status') or 'warning'})"
        clean_reason = " ".join(ctext.split())
        lines.append(f"{len(lines) + 1}. line {line_no} | {verdict} | {c['text']} | {clean_reason}")

    report_body = "\n".join(lines) if lines else "No flagged citations."
    out = text.rstrip("\n") + "\n\n--- Redline report ---\n" + report_body + "\n"
    summary = {
        **base_summary,
        "comments": len(lines),
        "tracked_changes": 0,
    }
    return out, summary


def markup_file(data: bytes, filename: str, as_of=None) -> tuple[bytes, dict, str]:
    """Dispatch by extension (.docx, .md, .txt) and return (out_bytes, summary, media_type)."""
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "").lower()
    if ext == "pdf":
        raise ValueError("Redline cannot mark up a PDF. Use check, record or certify, which read one, or mark up the Word file.")
    if ext == "docx":
        out_bytes, summary = markup_docx(data, as_of=as_of)
        return out_bytes, summary, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if ext not in ("md", "txt"):
        raise ValueError(f"Unsupported file type '.{ext}'. Upload a .docx, .md, or .txt file.")
    text = decode(data)
    if ext == "md":
        out_str, summary = markup_md(text, as_of=as_of)
        return out_str.encode("utf-8"), summary, "text/markdown; charset=utf-8"
    out_str, summary = markup_txt(text, as_of=as_of)
    return out_str.encode("utf-8"), summary, "text/plain; charset=utf-8"
