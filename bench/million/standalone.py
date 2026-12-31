"""The benchmark page as one file that needs no server:  python bench/million/standalone.py OUT.html"""
import base64
import re
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parents[2] / "web"


def main(out):
    page = (WEB / "benchmark.html").read_text()
    css = "\n".join((WEB / f).read_text() for f in ("style.css", "landing.css", "benchmark.css"))
    css = re.sub(r'url\("fonts/([^"]+)"\)', lambda m: f'url("data:font/woff2;base64,{base64.b64encode((WEB / "fonts" / m[1]).read_bytes()).decode()}")', css)
    page = re.sub(r'<link rel="stylesheet"[^>]*>\n', "", page).replace('<script src="static/theme.js"></script>\n', f"<style>\n{css}\n</style>\n")
    page = re.sub(r'<button type="button" class="theme-toggle".*?</button>', "", page).replace('<body class="landing">', '<body class="landing art">')
    page = page.replace('<a class="brand" href="./">', '<a class="brand" href="#top">').replace('<header class="hero bm">', '<header class="hero bm" id="top">')
    data = (WEB / "data" / "benchmark.json").read_text().replace("<", "\\u003c")
    page = page.replace('<script src="static/benchmark.js"></script>',
                        f'<script type="application/json" id="benchmark-data">{data}</script>\n<script>\n{(WEB / "benchmark.js").read_text()}</script>')
    left = re.findall(r'(?:src|href)="(?:static/|\./)[^"]*"', page)
    assert not left, left
    Path(out).write_text(page.replace("<!doctype html>", "<!DOCTYPE html>"))


main(sys.argv[1])
