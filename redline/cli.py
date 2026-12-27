"""redline check brief.txt | redline record brief.docx | redline rerun record.pdf | redline query "MATCH ..." | redline serve | redline mcp"""
import argparse
import json
import sys

COLOURS = {"VERIFIED": "\033[32m", "FABRICATED": "\033[31m", "UNVERIFIABLE": "\033[33m"}
STATUS = {"overruled": "\033[31m", "overruled in part": "\033[31m", "caution": "\033[33m", "good law": "\033[32m"}
RESET = "\033[0m"


def _paint(text, colour, on):
    return f"{colour}{text}{RESET}" if on and colour else text


def cmd_check(args):
    from . import service
    text = sys.stdin.read() if args.file == "-" else open(args.file, encoding="utf-8").read()
    result = service.check_text(text, args.as_of)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return 1 if result["summary"]["fabricated"] else 0
    on = sys.stdout.isatty() and not args.no_colour
    for c in result["citations"]:
        verdict = _paint(f"{c['verdict']:<12}", COLOURS.get(c["verdict"]), on)
        status = _paint(f"{(c['status'] or ''):<17}", STATUS.get(c["status"]), on)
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
    return 1 if s["fabricated"] else 0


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
    text = open(args.brief, encoding="utf-8").read() if args.brief else None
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
    from .store import Store
    rows = Store().query(args.cypher)
    print(json.dumps(rows[:args.limit], indent=2, ensure_ascii=False, default=str))
    if len(rows) > args.limit:
        print(f"... {len(rows) - args.limit} more rows (raise --limit to see them)", file=sys.stderr)


def cmd_serve(args):
    import uvicorn
    uvicorn.run("redline.api:app", host=args.host, port=args.port)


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
        f"{summary['comments']} comments, {summary['tracked_changes']} tracked changes"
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

    text = markup.read_brief(Path(args.brief).read_bytes(), args.brief) if args.brief else None
    r = service.rerun_record(Path(args.record).read_bytes(), text)
    if args.json:
        print(json.dumps(r, indent=2, ensure_ascii=False))
        return 0 if r["ok"] else 1
    on = sys.stdout.isatty() and not args.no_colour
    for c in r["citations"]:
        name = f"{c['name']}, " if c["name"] else ""
        verdict = " ".join(x for x in (c["verdict"], f"({c['status']})" if c["status"] else "") if x)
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
    end = ("Every answer holds" if r["ok"] else "The record does not match this brief"
           if r["brief"] and not r["brief"]["same_citations"] else "This record does not hold up as written")
    print(f"{end}: "
          + ", ".join(f"{v} {x}" for x, v in n.items() if v or x == "reproduced"))
    return 0 if r["ok"] else 1


def main(argv=None):
    p = argparse.ArgumentParser(prog="redline", description="Catch fabricated and overruled case citations.")
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check", help="check the citations in a file (or - for stdin); exits 1 if any are fabricated")
    c.add_argument("file")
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
    m = sub.add_parser("mcp", help="MCP server over stdio")
    m.set_defaults(fn=cmd_mcp)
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
    rr = sub.add_parser("rerun", help="run a proof record again and compare every answer; exits 1 if any differs")
    rr.add_argument("record", help="the .pdf or .json proof record")
    rr.add_argument("--brief", help="the brief it was made from, to confirm no citation is missing")
    rr.add_argument("--json", action="store_true")
    rr.add_argument("--no-colour", action="store_true")
    rr.set_defaults(fn=cmd_rerun)
    ta = sub.add_parser("toa", help="build a brief's table of authorities and check the one in it; exits 1 if something is wrong")
    ta.add_argument("file", help="the brief: .pdf, .docx, .txt or .md")
    ta.add_argument("-o", "--out", help="write a .docx: a Word brief with the table in it, or only the table for other files")
    ta.add_argument("--passim", action="store_true", help="write \"passim\" for authorities on five or more pages")
    ta.add_argument("--as-of", help="check as of a year or date, such as the filing date")
    ta.add_argument("--json", action="store_true")
    ta.add_argument("--no-colour", action="store_true")
    ta.set_defaults(fn=cmd_toa)
    args = p.parse_args(argv)
    if args.fn in (cmd_record, cmd_rerun, cmd_toa):
        try:
            sys.exit(args.fn(args))
        except (OSError, ValueError) as e:
            print(f"redline: {e}", file=sys.stderr)
            sys.exit(2)
    sys.exit(args.fn(args) or 0)


if __name__ == "__main__":
    main()
