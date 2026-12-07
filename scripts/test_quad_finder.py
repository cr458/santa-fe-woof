#!/usr/bin/env python3
"""Drive the quad template's place finder: search, hash links, saved places, outside-grid state, device location.
    <venv-with-playwright>/bin/python -I scripts/test_quad_finder.py ROUND"""
import functools, http.server, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

WEB = Path(__file__).resolve().parents[1] / "web" / "templates"
out = WEB / "_renders" / f"round{sys.argv[1]}"
out.mkdir(parents=True, exist_ok=True)
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(WEB)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
url = f"http://127.0.0.1:{srv.server_address[1]}/quad.html"
ok = True
def check(name, cond, extra=""):
    global ok
    ok &= bool(cond)
    print(("PASS " if cond else "FAIL ") + name, extra)
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for vw, vh, tag in [(390, 844, "phone"), (1280, 800, "laptop")]:
        ctx = b.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=2 if vw < 500 else 1)
        pg = ctx.new_page(); errs = []
        pg.on("pageerror", lambda e: errs.append(str(e)))
        pg.on("console", lambda m: errs.append(m.text) if m.type == "error" else None)
        pg.goto(url, wait_until="networkidle"); pg.wait_for_timeout(1200)
        pg.fill("#q", "dec"); pg.wait_for_timeout(200)
        pg.screenshot(path=str(out / f"quad_{tag}_search.png"))
        check(f"{tag} suggestions", "Deception" in pg.inner_text("#sug"))
        pg.press("#q", "Enter"); pg.wait_for_timeout(400)
        check(f"{tag} hash deception", pg.evaluate("location.hash") == "#deception-peak", pg.evaluate("location.hash"))
        check(f"{tag} readout deception", "Deception" in pg.inner_text("#readout"))
        check(f"{tag} ground note", "Model ground" in pg.inner_text("#readout") and "real ground" in pg.inner_text("#readout"), pg.inner_text(".gnd"))
        pg.fill("#q", "hyde"); pg.wait_for_timeout(150); pg.press("#q", "Enter"); pg.wait_for_timeout(400)
        check(f"{tag} gazetteer place", "Hyde Memorial" in pg.inner_text("#readout"), pg.evaluate("location.hash"))
        pg.click("#saveBtn"); pg.wait_for_timeout(200)
        check(f"{tag} saved chip", "Hyde Memorial" in pg.inner_text("#saved"))
        pg.fill("#q", "espan"); pg.wait_for_timeout(150)
        check(f"{tag} accent-insensitive", "Española" in pg.inner_text("#sug"))
        pg.fill("#q", "36.9, -106.2"); pg.wait_for_timeout(150); pg.press("#q", "Enter"); pg.wait_for_timeout(400)
        txt = pg.inner_text("#readout")
        check(f"{tag} outside grid", "Outside our grid" in txt and "forecast.weather.gov/MapClick.php?lat=36.9000&lon=-106.2000" in txt)
        pg.screenshot(path=str(out / f"quad_{tag}_outside.png"))
        pg.click("#geo"); pg.wait_for_timeout(1500)
        check(f"{tag} geolocation message", pg.inner_text("#geoNote") == "Location isn't available in this preview", pg.inner_text("#geoNote"))
        pg.evaluate("location.hash = 'santa-fe-baldy'"); pg.wait_for_timeout(500)
        check(f"{tag} hash route", "Santa Fe Baldy" in pg.inner_text("#readout"))
        pg.reload(wait_until="networkidle"); pg.wait_for_timeout(1200)
        check(f"{tag} saved persists", "Hyde Memorial" in pg.inner_text("#saved"))
        check(f"{tag} hash on reload", "Santa Fe Baldy" in pg.inner_text("#readout"))
        pg.click("#saved .sv button[data-i]"); pg.wait_for_timeout(400)
        pg.screenshot(path=str(out / f"quad_{tag}_saved.png"))
        pg.evaluate("localStorage.clear()")
        check(f"{tag} no page errors", not errs, errs[:3])
        ov = pg.evaluate("document.documentElement.scrollWidth > innerWidth")
        check(f"{tag} no sideways scroll", not ov)
        ctx.close()
    # storage blocked: page must still work
    ctx = b.new_context(viewport={"width": 390, "height": 844})
    pg = ctx.new_page(); errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked'); } });")
    pg.goto(url, wait_until="networkidle"); pg.wait_for_timeout(1200)
    pg.fill("#q", "aspen"); pg.wait_for_timeout(150); pg.press("#q", "Enter"); pg.wait_for_timeout(300)
    pg.click("#saveBtn"); pg.wait_for_timeout(200)
    check("storage blocked: save still works this visit", "Aspen Vista" in pg.inner_text("#saved"), errs[:2])
    ctx.close(); b.close()
srv.shutdown()
print("ALL PASS" if ok else "SOME FAILED")
