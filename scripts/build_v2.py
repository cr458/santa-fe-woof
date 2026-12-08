#!/usr/bin/env python3
"""Inline web/v2/src/core.js into each page: web/v2/src/<page>.html -> web/v2/<page>.html.
Plain is the site: it is also written as web/v2/index.html, the page Cloudflare Pages serves at the root.
(Earlier designs live in web/archive/v2_designs/ and are no longer built.)"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC, OUT = ROOT / "web" / "v2" / "src", ROOT / "web" / "v2"
for page in sorted(SRC.glob("*.html")):
    s = page.read_text()
    s = re.sub(r"/\*@include ([\w.]+)\*/", lambda m: (SRC / m.group(1)).read_text(), s)
    (OUT / page.name).write_text(s)
    if page.name == "plain.html":
        (OUT / "index.html").write_text(s)
    if page.name == "index.html":
        (OUT / "_preview_index.html").write_text(
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'
            '<style>html,body{margin:0}body{font:14px system-ui}img{max-width:100%}[hidden]{display:none!important}</style></head><body>' + s + "</body></html>")
    print(page.name, len(s))
