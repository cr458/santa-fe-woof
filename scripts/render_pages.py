#!/usr/bin/env python3
"""Capture every teletext page and a few interaction states of the other templates.
    <venv-with-playwright>/bin/python -I scripts/render_pages.py ROUND"""
import functools, http.server, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright
WEB = Path(__file__).resolve().parents[1] / "web" / "templates"
out = WEB / "_renders" / f"round{sys.argv[1]}"; out.mkdir(parents=True, exist_ok=True)
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(WEB)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
base = f"http://127.0.0.1:{srv.server_address[1]}"
with sync_playwright() as pw:
    b = pw.chromium.launch()
    ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
    pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(f"{base}/teletext.html", wait_until="networkidle"); pg.wait_for_timeout(1200)
    for n in ["400", "402", "403", "404", "405", "406", "407"]:
        for d in n: pg.keyboard.press(d)
        pg.wait_for_timeout(600)
        pg.locator(".set").screenshot(path=str(out / f"teletext_p{n}.png"))
    print("teletext errors", errs)
    ctx.close(); b.close()
srv.shutdown()
