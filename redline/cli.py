"""redline check brief.txt | redline opinions add F3d:925 | redline record brief.docx | redline certify brief.docx | redline rerun record.pdf | redline query "MATCH ..." | redline serve | redline word | redline mcp"""
import argparse
import json
import sys

COLOURS = {"VERIFIED": "\033[32m", "FABRICATED": "\033[31m", "UNVERIFIABLE": "\033[33m"}
STATUS = {"overruled": "\033[31m", "overruled in part": "\033[31m", "caution": "\033[33m", "good law": "\033[32m"}


def _said(status):
    """How a status reads to a person. The data cannot promise more than "no overruling found"."""
    return "no overruling found" if status == "good law" else status or ""
RESET = "\033[0m"
QUOTES = {"MATCHES": "\033[32m", "ALTERED": "\033[31m", "WRONG_CASE": "\033[31m", "NOT_FOUND": "\033[31m", "NOT_CHECKED": "\033[33m"}


def _short(text, most=90):
    text = " ".join(text.split())
    return text if len(text) <= most else text[:most - 1].rstrip() + "…"


def _print_quotes(result, on):
    """The quotations credited to a case, then how to get the opinions that are not on this machine."""
    from .quotes import summary_line, wrong_page
    quotes, missing = result["quotes"], []
    if quotes:
        print("\nQuotations")
    for q in quotes:
        if q.get("volume"):
            missing.append(q["volume"])
            continue
        print(f"{_paint(format(q['verdict'].replace('_', ' '), '<12'), QUOTES[q['verdict']], on)} {_paint('WRONG PAGE ', COLOURS['UNVERIFIABLE'], on) if wrong_page(q) else ''}“{_short(q['text'])}”")
        print(f"             {q['reason']}")
        for n in q.get("notes") or []:
            print(f"             ! {n}")
    if quotes:
        print(f"\n{summary_line(result['quote_summary'])}")
    if missing:
        volumes = sorted(set(missing))
        print(f"{len(missing)} not checked because the opinion's text is not on this machine. To get it (downloads whole volumes "
              f"from static.case.law):\n  redline opinions add {' '.join(volumes[:12])}{' ...' if len(volumes) > 12 else ''}")


def cmd_opinions(args):
    """Download the text of whole volumes, so quotations from them can be checked."""
    from pathlib import Path
    from ingest.opinions import add
    from . import markup, service
    keys = list(args.volumes)
    if args.brief:
        text = markup.read_brief(Path(args.brief).read_bytes(), args.brief)
        keys += [q["volume"] for part in _parts(text) for q in service.check_text(part, suggest=False)["quotes"] if q.get("volume")]
    if not keys:
        print("Nothing to add: name volumes such as F3d:925, or use --brief with a brief whose quotations need them.")
        return 0
    return 1 if add(sorted(set(keys))) else 0


def _parts(text):
    from .record import chunks
    return chunks(text)


def _paint(text, colour, on):
    return f"{colour}{text}{RESET}" if on and colour else text


def _brief(path):
    """The text of a brief on disk, whatever its type. A file with another ending is read as text."""
    from pathlib import Path
    from . import markup
    data = Path(path).read_bytes()
    known = path.lower().endswith((".pdf", ".docx", ".doc"))
    return markup.read_brief(data, path) if known else markup.decode(data)


def cmd_check(args):
    from . import service
    if args.file == "-":
        text = sys.stdin.read()
    else:
        text = _brief(args.file)
    result = service.check_text(text, args.as_of)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return _verdict(result)
    on = sys.stdout.isatty() and not args.no_colour
    for c in result["citations"]:
        verdict = _paint(f"{c['verdict']:<12}", COLOURS.get(c["verdict"]), on)
        status = _paint(f"{_said(c['status']):<19}", STATUS.get(c["status"]), on)
        print(f"{verdict} {status} {c['text']}")
        print(f"             {c['reason']}")
        for w in c["warnings"]:
            print(f"             ! {w}")
        for g in c.get("suggestions") or []:
            print(f"             → did you mean {g['name']}, {g['cite']} ({g['court']} {g['year']})?")
        for ch in c["stands_on"][:3]:
            line = f"             └ stands on {ch['case']['name']}, {ch['case']['cite']} → overruled by " \
                   f"{ch['overruled_by']['name']} ({ch['overruled_by']['year']})"
            print(line)
    s = result["summary"]
    print(f"\n{s['citations']} citations: {s['verified']} verified ({s['overruled']} overruled, {s['caution']} caution), "
          f"{s['fabricated']} fabricated, {s['unverifiable']} unverifiable")
    _print_quotes(result, on)
    return _verdict(result)


def _verdict(result):
    q = result["quote_summary"]
    return 1 if result["summary"]["fabricated"] or q["altered"] or q["wrong_case"] or q["not_found"] else 0


def cmd_authority(args):
    from . import service
    r = service.find_authority(args.proposition, args.circuit, args.limit, args.as_of)
    if args.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0
    for a in r["authorities"]:
        c = a["case"]
        print(f"{c['name']}, {c['cite']} ({c['year']})  [{a['status']}]")
        for d in a["described_as"]:
            print(f"    {d['by']['court']}: ({d['parenthetical']})  — {d['by']['name']}, {d['by']['cite']}")
    if r["circuit_opinions"]:
        print(f"\n{r['circuit']} opinions:")
        for o in r["circuit_opinions"]:
            print(f"    {o['case']['name']}, {o['case']['cite']} ({o['case']['year']}): ({o['said']})")
    return 0


def cmd_what_if(args):
    from . import service
    text = _brief(args.brief) if args.brief else None
    r = service.what_if(args.case_id, text)
    if not r:
        print(f"No case with id {args.case_id}.", file=sys.stderr)
        return 2
    print(f"If {r['case']['name']} ({r['case']['cite']}) were overruled: {r['relying']:,} of the {r['citing']:,} "
          f"decisions citing it rely on it.")
    for court, n in list(r["relying_by_court"].items())[:8]:
        print(f"    {court:<10} {n}")
    if r["brief"]:
        for ch in r["brief"]["changed"] or [{"text": "nothing", "before": "-", "after": "-"}]:
            print(f"  brief: {ch['text']}: {ch['before']} → {ch['after']}")
    print(f"({r['how']} Rolled back: {r['rolled_back']}.)")
    return 0


def cmd_query(args):
    from .store import open_store, research_store_path, store_path
    from relate import exceptions
    # your own Cypher needs a graph, and a lookup file is not one
    path = research_store_path() if store_path().suffix == ".sqlite" else store_path()
    try:
        rows = open_store(path).query(args.cypher)
    except exceptions.Error as e:
        raise ValueError(str(e)) from None
    print(json.dumps(rows[:args.limit], indent=2, ensure_ascii=False, default=str))
    if len(rows) > args.limit:
        print(f"... {len(rows) - args.limit} more rows (raise --limit to see them)", file=sys.stderr)


def cmd_serve(args):
    import uvicorn
    uvicorn.run("redline.api:app", host=args.host, port=args.port)


def cmd_word(args):
    from . import word_addin
    if args.remove:
        print("\n".join(word_addin.remove()))
        return 0
    print("\n".join(word_addin.install(args.port)))
    if not args.no_serve:
        print("Leave this running while you write. Press Ctrl+C to stop.", flush=True)
        word_addin.serve(args.port)
    return 0


def cmd_mcp(args):
    from .mcp_server import mcp
    mcp.run("stdio")


def cmd_markup(args):
    from pathlib import Path
    from . import markup, service

    src = Path(args.file)
    out = Path(args.out) if args.out else src.with_name(f"{src.stem}.redline{src.suffix}")
    as_of_val = service.as_of_year(args.as_of) if args.as_of else None
    out_bytes, summary, _ = markup.markup_file(src.read_bytes(), src.name, as_of=as_of_val)
    out.write_bytes(out_bytes)
    print(
        f"{out}: {summary['citations']} citations "
        f"({summary['verified']} verified, {summary['fabricated']} fabricated, {summary['unverifiable']} unverifiable), "
        f"{summary['quotes_flagged']} of {summary['quotes']} quotations flagged, {summary['wrong_pages']} cited to the wrong page, {summary['comments']} comments, {summary['tracked_changes']} tracked changes"
    )
    return 0


def cmd_record(args):
    """Write the proof record as a PDF (with the JSON inside), as JSON, or both."""
    from pathlib import Path
    from . import markup, record_pdf, service

    src = Path(args.file)
    data = src.read_bytes()
    record = service.make_record(markup.read_brief(data, src.name), args.as_of, src.name, data)
    out = Path(args.out) if args.out else src.with_name(f"{src.stem}.proof-record.pdf")
    if out.suffix.lower() not in (".pdf", ".json"):
        raise ValueError("Name the output .pdf or .json.")
    out.write_bytes(record_pdf.render(record) if out.suffix.lower() == ".pdf"
                    else json.dumps(record, indent=1, ensure_ascii=False).encode())
    s = record["summary"]
    print(f"{out}: {s['citations']} citations, {s['fabricated']} that cannot be right, {s['verified']} that exist, "
          f"{s['unverifiable']} to look up by hand\nRerun it with: redline rerun \"{out}\"")
    return 1 if s["fabricated"] else 0


def cmd_certify(args):
    """Write a verification certificate to sign. Exit 1 when the brief has a citation that cannot be right."""
    from pathlib import Path
    from . import certificate, certificate_pdf, markup, service

    src = Path(args.file)
    data = src.read_bytes()
    out = Path(args.out) if args.out else src.with_name(f"{src.stem}.certificate.pdf")
    if out.suffix.lower() not in (".pdf", ".json"):
        raise ValueError("Name the output .pdf or .json.")
    found_in = {}
    for given in args.found_in:
        n, eq, where = given.partition("=")
        if not eq or not n.strip().isdigit():
            raise ValueError(f"--found-in takes a number and a source, such as 3=\"Westlaw\"; got {given!r}.")
        found_in[n.strip()] = where
    details = {k: getattr(args, k) for k in ("title", "case_name", "case_number", "court", "judge", "signer", "bar_number", "firm")}
    details.update(ai="none" if args.no_ai else "used" if args.ai_used else "", ai_detail=args.ai_used or "", found_in=found_in,
                   statement={"text": Path(args.statement).read_text(encoding="utf-8") if args.statement else "",
                              "rule": args.rule, "url": args.rule_url})
    try:
        made = service.make_certificate(markup.read_brief(data, src.name), args.as_of, src.name, data, details, args.timestamp)
    except certificate.CannotCertify as e:
        print(f"No certificate was written. {e}", file=sys.stderr)
        return 1
    out.write_bytes(certificate_pdf.render(made) if out.suffix.lower() == ".pdf"
                    else json.dumps(made, indent=1, ensure_ascii=False).encode("utf-8", "replace"))
    blank = [c for c in certificate.left_to_signer(made["record"]) if str(c["n"]) not in found_in]
    print(f"{out}: {made['record']['summary']['citations']} citations. Not signed.")
    for c in blank:
        print(f"  look up by hand: no. {c['n']}, {c['text']}. {c['why']}")
    when = certificate.dated(made)
    print(f"Timestamp: {when['time']}, signed by {when['authority']}" if when["state"] == "valid"
          else "Timestamp: none (add --timestamp to have a public service sign the certificate's hash)")
    return 0


def cmd_rules(args):
    """Exit 0 when a rule in force is on file, 1 when none is, 2 when the court or judge is not clear."""
    from . import rules
    r = rules.lookup(args.court, args.judge, args.on)
    if args.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
    else:
        print(f"{r['court']['name']}{', ' + r['judge'] if r['judge'] else ''}, on {r['on']}")
        for x in r["rules"]:
            print(f"\n[{x['status']}] {x['title']}\n  {x['requires_label']}. {x['summary']}")
            for w in x["wording"]:
                print(f"\n  {w['label']}:\n    {w['text']}")
            if x["quote"] and not x["wording"]:
                print("\n  What the document says:")
                for q in x["quote"]:
                    print(f"    {q}")
            s = x["source"]
            print(f"\n  Source, {'read ' + s['read_on'] if s['read'] else 'NOT READ BY REDLINE, open it'}: {x['url']}")
        print()
        for n in r["notes"] + [r["caution"]]:
            print(f"! {n}")
    return 0 if any(x["status"] == "in force" for x in r["rules"]) else 1


PLACED = {"replaced": "The old table was replaced.", "added": "The table was added before the brief's first heading.",
          "end": "No heading was found to put the table before, so it is at the end.", "new": "The file holds only the table."}


def cmd_toa(args):
    """Print the table and what is wrong with the one in the brief; with -o, write it to a Word file. Exits 1 when
    something is wrong, 2 when the file cannot be read."""
    from pathlib import Path
    from . import service

    src, done = Path(args.file), None
    data = src.read_bytes()
    if args.out:
        out = Path(args.out)
        if out.suffix.lower() != ".docx":
            raise ValueError("Name the output .docx.")
        if out.resolve() == src.resolve():
            raise ValueError("The output would overwrite the brief. Choose another name.")
        made, r, done = service.table_of_authorities_file(data, src.name, args.as_of, args.passim)
        out.write_bytes(made)
    else:
        r = service.table_of_authorities(data, src.name, args.as_of)
    if args.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0 if r["ok"] else 1
    on, category = sys.stdout.isatty() and not args.no_colour, None
    for a in r["authorities"]:
        if a["category"] != category:
            category = a["category"]
            print(f"\n{category.upper()}")
        listed = "passim" if args.passim and len(a["pages"]) >= 5 else ", ".join(a["pages"])
        print(f"  {a['text']}" + (f" {'.' * max(3, 90 - len(a['text']))} {listed}" if listed else ""))
    if not r["pages"]["known"]:
        print("\nThis file does not record its page breaks, so the pages are not listed. Use the PDF, or a .docx saved by Word.")
    elif r["pages"]["source"] == "counted":
        print("\nNo page numbers are printed in this file, so pages are counted from its first page.")
    t = r["table"]
    print(f"\nThe table in the brief: {t['count']} entries, {t['matched']} matched to a citation."
          + (f" {t['pages_right']} of {t['pages_checked']} page numbers are right." if t["pages_checked"] else "") if t
          else "\nThe brief has no table of authorities yet.")
    for p in r["problems"]:
        print(f"{_paint('WRONG' if p['level'] == 'error' else 'LOOK ', COLOURS['FABRICATED' if p['level'] == 'error' else 'UNVERIFIABLE'], on)} {p['entry']}")
        print(f"      {p['message']}")
    for u in r["unplaced"]:
        print(f"LOOK  {u['text']}" + (f", page {u['page']}" if u["page"] else "") + "\n      Redline found no full citation for this short form.")
    if t and t["unread"]:
        print(f"Not checked, because Redline cannot read them as citations: {len(t['unread'])} entries, such as {t['unread'][0]}")
    if done:
        print(f"\n{args.out}: {PLACED[done]}" + (" Open it in Word and answer Yes when it asks to update the fields: Word fills in the page numbers." if done != "new" else ""))
    return 0 if r["ok"] else 1


RERUN = {"reproduced": "\033[32m", "holds": "\033[32m", "answered": "\033[33m", "changed": "\033[31m", "altered": "\033[31m"}


def cmd_rerun(args):
    """Exit 0 when every answer comes out the same, 1 when something differs, 2 when a file cannot be read."""
    from pathlib import Path
    from . import markup, service

    file = Path(args.brief).read_bytes() if args.brief else None
    text = markup.read_brief(file, args.brief) if args.brief else None
    r = service.rerun_record(Path(args.record).read_bytes(), text, file)
    if args.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0 if r["ok"] else 1
    on = sys.stdout.isatty() and not args.no_colour
    for c in r["citations"]:
        name = f"{c['name']}, " if c["name"] else ""
        verdict = " ".join(x for x in (c["verdict"], f"({_said(c['status'])})" if c["status"] else "") if x)
        print(f"{_paint(format(c['result'], '<11'), RERUN[c['result']], on)} {name}{c['text']}  {verdict}")
        if c["also_read_as"]:
            print(f"            the parties were also read as: {c['also_read_as']}")
        if c["result"] == "altered":
            print("            the record's volume, reporter or page does not match the citation it quotes")
        if c["recorded"]:
            print(f"            the record says: {c['recorded']['verdict']}. {c['recorded']['reason']}")
            print(f"            now:             {c['verdict']}. {c['reason']}")
    k, n = r["checks"], r["counts"]
    print()
    if not k["id_matches"]:
        print("! The record's ID does not match its contents: it was edited or damaged after it was made.")
    if not k["summary_matches"]:
        print("! The record's totals do not match its own list of citations.")
    if k["data_described_correctly"] is False:
        print("! The record describes its data wrongly.")
    if not k["same_data"]:
        print(f"  This copy of Redline holds different data (record: {r['recorded_data']['pack']}, built "
              f"{r['recorded_data']['built']}; here: {r['data']['pack']}, built {r['data']['built']}).")
    if not k["same_rules"]:
        print("  Redline's rules have changed since the record was made.")
    if r["brief"]:
        b = r["brief"]
        print(f"  The record lists exactly the {b['in_brief']} citations in the brief." if b["same_citations"] else
              f"! The brief has {b['in_brief']} citations and the record lists {b['in_record']}. "
              f"Not in the record: {', '.join(b['missing']) or 'none'}. Not in the brief: {', '.join(b['extra']) or 'none'}.")
        if b["same_file"] is not None:
            print("  This is the exact file that was checked." if b["same_file"] else
                  "  This is another copy of the file, with the same words." if b["same_text"] else
                  "! This is not the document that was checked: its words are different.")
    if cert := r.get("certificate"):
        when = cert["timestamp"]
        if not cert["id_matches"]:
            print("! The certificate's ID does not match its contents: it was edited or damaged after it was made.")
        if not cert["conflicts_explained"]:
            print("! The certificate covers a citation that cannot be right, and does not say where the signer found it.")
        print({"none": f"  No independent timestamp. The computer that made it gave the time as {cert['created']}.",
               "valid": f"  It existed by {when.get('time')}: timestamp signed by {when.get('authority')}.",
               "invalid": f"! {when.get('reason')}"}[when["state"]])
        if when.get("agrees") is False:
            print(f"! The certificate says it was made at {cert['created']}, after its own timestamp.")
    end = ("Every answer holds" if r["ok"] else "This certificate does not hold up as written"
           if r.get("certificate") else "The record does not match this brief"
           if r["brief"] and not r["brief"]["same_citations"] else "This record does not hold up as written")
    print(f"{end}: "
          + ", ".join(f"{v} {x}" for x, v in n.items() if v or x == "reproduced"))
    return 0 if r["ok"] else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="redline", description="Catch fabricated and overruled case citations.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check the citations and quotations in a file (or - for stdin); exits 1 if any is wrong")
    c.add_argument("file", help="the brief: .pdf, .docx, .txt or .md")
    c.add_argument("--json", action="store_true")
    c.add_argument("--no-colour", action="store_true")
    c.add_argument("--as-of", help="check as of a year or date, such as the filing date")
    c.set_defaults(fn=cmd_check)
    a = sub.add_parser("authority", help="real cases courts have cited for a proposition")
    a.add_argument("proposition")
    a.add_argument("--circuit")
    a.add_argument("--limit", type=int, default=5)
    a.add_argument("--as-of")
    a.add_argument("--json", action="store_true")
    a.set_defaults(fn=cmd_authority)
    w = sub.add_parser("what-if", help="overrule a case hypothetically (rolled back) and see what relies on it")
    w.add_argument("case_id")
    w.add_argument("--brief", help="a brief to re-check under the hypothetical overruling")
    w.set_defaults(fn=cmd_what_if)
    q = sub.add_parser("query", help="run read-only Cypher against the store and print JSON")
    q.add_argument("cypher")
    q.add_argument("--limit", type=int, default=25)
    q.set_defaults(fn=cmd_query)
    s = sub.add_parser("serve", help="web app, API and MCP over HTTP")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8000)
    s.set_defaults(fn=cmd_serve)
    wd = sub.add_parser("word", help="underline wrong citations in Word as you type: install the add-in and run it")
    wd.add_argument("--port", type=int, default=8765)
    wd.add_argument("--no-serve", action="store_true", help="install only")
    wd.add_argument("--remove", action="store_true", help="take the add-in and its certificate off this machine")
    wd.set_defaults(fn=cmd_word)
    m = sub.add_parser("mcp", help="MCP server over stdio")
    m.set_defaults(fn=cmd_mcp)
    op = sub.add_parser("opinions", help="put the text of opinions on this machine, to check quotations from them")
    op_sub = op.add_subparsers(dest="action", required=True)
    oa = op_sub.add_parser("add", help="download whole volumes from the Caselaw Access Project (static.case.law)")
    oa.add_argument("volumes", nargs="*", help="volumes such as F3d:925 US:550")
    oa.add_argument("--brief", help="every volume this brief quotes from; only the volume numbers are sent")
    oa.set_defaults(fn=cmd_opinions)
    mk = sub.add_parser("markup", help="mark up a .docx, .md or .txt brief with tracked changes and comments")
    mk.add_argument("file")
    mk.add_argument("-o", "--out", help="output file path (default: <name>.redline.<ext>)")
    mk.add_argument("--as-of", help="check as of a year or date, such as the filing date")
    mk.set_defaults(fn=cmd_markup)
    rc = sub.add_parser("record", help="write a proof record for a brief: a PDF (or .json) that anyone can rerun")
    rc.add_argument("file")
    rc.add_argument("-o", "--out", help="output path, .pdf or .json (default: <name>.proof-record.pdf)")
    rc.add_argument("--as-of", help="check as of a year or date, such as the filing date")
    rc.set_defaults(fn=cmd_record)
    ct = sub.add_parser("certify", help="write a verification certificate for a brief, ready to sign and attach")
    ct.add_argument("file")
    ct.add_argument("-o", "--out", help="output path, .pdf or .json (default: <name>.certificate.pdf)")
    ct.add_argument("--as-of", help="check as of a year or date, such as the filing date")
    for flag, about in (("title", "the document's title"), ("case-name", "the case's name"), ("case-number", "the docket number"),
                        ("court", "the court"), ("judge", "the judge"), ("signer", "who will sign"),
                        ("bar-number", "the signer's bar number"), ("firm", "the signer's firm"),
                        ("rule", "the rule or order the statement comes from"), ("rule-url", "a link to that rule or order")):
        ct.add_argument(f"--{flag}", default="", help=about)
    ct.add_argument("--statement", metavar="FILE", help="a text file with the exact words your court requires")
    ct.add_argument("--found-in", action="append", default=[], metavar='N="SOURCE"',
                    help="where you looked up citation N by hand; may be repeated")
    ai = ct.add_mutually_exclusive_group()
    ai.add_argument("--no-ai", action="store_true", help="state that generative AI was not used")
    ai.add_argument("--ai-used", metavar="DETAIL", help="state that generative AI was used: which tool, and for what")
    ct.add_argument("--timestamp", action="store_true",
                    help="have a public timestamp service sign the certificate's hash (sends only the hash)")
    ct.set_defaults(fn=cmd_certify)
    rr = sub.add_parser("rerun", help="run a proof record or certificate again and compare every answer; exits 1 if any differs")
    rr.add_argument("record", help="the .pdf or .json proof record or certificate")
    rr.add_argument("--brief", help="the brief it was made from, to confirm no citation is missing")
    rr.add_argument("--json", action="store_true")
    rr.add_argument("--no-colour", action="store_true")
    rr.set_defaults(fn=cmd_rerun)
    ru = sub.add_parser("rules", help="the AI rules on file for a court and judge, with the exact certification wording")
    ru.add_argument("court", help='such as "N.D. Tex." or "Florida state courts"')
    ru.add_argument("--judge", help="a surname is enough")
    ru.add_argument("--on", help="the rules on this date (YYYY-MM-DD), such as the filing date")
    ru.add_argument("--json", action="store_true")
    ru.set_defaults(fn=cmd_rules)
    ta = sub.add_parser("toa", help="build a brief's table of authorities and check the one in it; exits 1 if something is wrong")
    ta.add_argument("file", help="the brief: .pdf, .docx, .txt or .md")
    ta.add_argument("-o", "--out", help="write a .docx: a Word brief with the table in it, or only the table for other files")
    ta.add_argument("--passim", action="store_true", help="write \"passim\" for authorities on five or more pages")
    ta.add_argument("--as-of", help="check as of a year or date, such as the filing date")
    ta.add_argument("--json", action="store_true")
    ta.add_argument("--no-colour", action="store_true")
    ta.set_defaults(fn=cmd_toa)
    args = p.parse_args(argv)
    try:
        sys.exit(args.fn(args) or 0)
    except (OSError, ValueError) as e:
        print(f"redline: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
