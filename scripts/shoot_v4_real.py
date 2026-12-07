#!/usr/bin/env python3
"""Screenshot Plain on the real pilot run: phone and laptop, first screen and full page, a tapped readout,
the field switch (temperature, new snow, water, wind, max wind) and the WOOF-minus-HRRR view.
    /home/christopherren/last-street/.venv/bin/python -I scripts/shoot_v4_real.py ROUND
Writes web/templates/_renders/v4_real/ROUND/ and report.json (console errors, sideways overflow, map scroller)."""
import functools, http.server, json, sys, threading
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web" / "v2"
out = ROOT / "web" / "templates" / "_renders" / "v4_real" / sys.argv[1]
out.mkdir(parents=True, exist_ok=True)
class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass
srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(WEB)))
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]
report = {}
with sync_playwright() as pw:
    b = pw.chromium.launch()
    for vw, vh, tag in [(390, 844, "phone"), (1280, 800, "laptop")]:
        ctx = b.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=2 if vw < 500 else 1)
        pg = ctx.new_page()
        msgs = []
        pg.on("console", lambda m: msgs.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
        pg.on("pageerror", lambda e: msgs.append(f"pageerror: {e}"))
        pg.goto(f"http://127.0.0.1:{port}/plain.html", wait_until="networkidle")
        pg.wait_for_timeout(6000)
        info = pg.evaluate("""() => { const sc = document.getElementById('mapscroll'), m = document.getElementById('map');
            return {sw: document.documentElement.scrollWidth, iw: innerWidth, h: document.documentElement.scrollHeight,
                    mapW: m.clientWidth, mapH: m.clientHeight, scW: sc.clientWidth, scSW: sc.scrollWidth, scLeft: sc.scrollLeft,
                    meta: document.getElementById('meta').textContent, now: document.getElementById('now').textContent,
                    labels: [...document.querySelectorAll('.sfl')].map(e => { const r = e.getBoundingClientRect(), q = m.getBoundingClientRect();
                        return [e.textContent, Math.round(r.left - q.left), Math.round(q.right - r.right)]; })}; }""")
        pg.screenshot(path=str(out / f"plain_{tag}_first.png"))
        pg.screenshot(path=str(out / f"plain_{tag}_full.png"), full_page=True)
        # fields
        fields = ["snow", "precip", "wspd", "gust", "dt2", "dsnow", "t2"]
        for f in fields:
            if tag == "phone":
                pg.select_option("#fsel", f)
            else:
                pg.click(f'button[data-f="{f}"]')
            pg.wait_for_timeout(2500)
            pg.locator(".mapbox").screenshot(path=str(out / f"plain_{tag}_map_{f}.png"))
            if f in ("snow", "dt2") and tag == "laptop":
                pg.locator("#key").screenshot(path=str(out / f"plain_{tag}_key_{f}.png"))
        # tap near Hyde Park Road (35.73, -105.84): compute its pixel from the map's own projection
        box = pg.locator("#map").bounding_box()
        g = {"lat0": 35.31, "lat1": 36.39, "lon0": -107.0, "lon1": -105.07}
        x = (-105.84 - g["lon0"]) / (g["lon1"] - g["lon0"]) * box["width"]
        y = (g["lat1"] - 35.73) / (g["lat1"] - g["lat0"]) * box["height"]
        if tag == "phone":
            pg.evaluate(f"document.getElementById('mapscroll').scrollLeft = {max(0, x - 180)}")
            pg.wait_for_timeout(300)
            box = pg.locator("#map").bounding_box()
        pg.mouse.click(box["x"] + x, box["y"] + y)
        pg.wait_for_timeout(2500)
        pg.locator("#ro").screenshot(path=str(out / f"plain_{tag}_tap_readout.png"))
        pg.locator("#chart-s").screenshot(path=str(out / f"plain_{tag}_tap_chart.png"))
        report[tag] = {"overflow": info["sw"] > info["iw"], **info, "console": msgs[:12]}
        ctx.close()
    b.close()
srv.shutdown()
(out / "report.json").write_text(json.dumps(report, indent=1, ensure_ascii=False))
for k, v in report.items():
    print(k, "OVERFLOW" if v["overflow"] else "no-overflow", {kk: v[kk] for kk in ["sw", "iw", "mapW", "mapH", "scW", "scSW", "scLeft", "meta", "now"]}, v["console"])
    print("  labels (text, left gap, right gap):", v["labels"])
