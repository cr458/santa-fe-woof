#!/usr/bin/env python3
"""Screenshot every template at phone and laptop size, report console errors and sideways overflow.
    <venv-with-playwright>/bin/python -I scripts/render_templates.py ROUND [page ...]"""
import functools, http.server, json, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web" / "templates"
rnd = sys.argv[1]
pages = sys.argv[2:] or ["quad", "fax", "teletext", "flap", "_preview_index"]
out = WEB / "_renders" / f"round{rnd}"
out.mkdir(parents=True, exist_ok=True)
H = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(WEB))
class Q(H.func):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(WEB)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
report = {}
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for name in pages:
        for vw, vh, tag, scheme in [(390, 844, "phone", "light"), (1280, 800, "laptop", "light"), (390, 844, "phone-dark", "dark")]:
            if scheme == "dark" and name not in ("quad", "fax"):
                continue
            ctx = b.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=2 if vw < 500 else 1, color_scheme=scheme)
            pg = ctx.new_page()
            msgs = []
            pg.on("console", lambda m: msgs.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            pg.on("pageerror", lambda e: msgs.append(f"pageerror: {e}"))
            pg.goto(f"http://127.0.0.1:{port}/{name}.html", wait_until="networkidle")
            pg.wait_for_timeout(1800)
            ov = pg.evaluate("() => ({sw: document.documentElement.scrollWidth, iw: innerWidth, h: document.documentElement.scrollHeight})")
            pg.screenshot(path=str(out / f"{name}_{tag}_first.png"))
            pg.screenshot(path=str(out / f"{name}_{tag}_full.png"), full_page=True)
            report[f"{name}_{tag}"] = {"overflow": ov["sw"] > ov["iw"], **ov, "console": msgs[:12]}
            ctx.close()
    b.close()
srv.shutdown()
(out / "report.json").write_text(json.dumps(report, indent=1))
for k, v in report.items():
    print(k, "OVERFLOW" if v["overflow"] else "ok", v["sw"], v["iw"], v["h"], v["console"])
