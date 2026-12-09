# Two builds of the site, each on its own run data, must show the same forecast: every spot's series, real and model
# ground, and the map canvas pixel for pixel (field t2 and wspd at three hours, the whole map and zoomed in).
#   python scripts/perf/cross_build.py SITE_A MIRROR_A SITE_B MIRROR_B
import hashlib, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault('ALERTS_FILE', os.path.join(os.path.dirname(os.path.abspath(__file__)), 'alerts_none.json'))
from serve import start
from playwright.sync_api import sync_playwright
EXE = os.environ.get('PW_CHROME', os.path.expanduser('~/.cache/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-linux64/chrome-headless-shell'))
SPOTS = [[35.70, -105.90], [35.6870, -105.9378], [35.7956, -105.8022], [35.88, -106.30], [36.20, -105.30], [35.50, -106.90], [35.90, -105.66], [35.60, -106.05], [36.35, -105.10]]
FC = """async (spots) => {
  const m = await import('/live_client.js');
  const a = await m.loadLiveForecast({ rootUrl: '/api/data', progressive: true, prefetch: false, includeAlerts: false, includeObs: false, includeTrailsGeojson: false });
  const out = [];
  for (const [lat, lon] of spots) { const r = await a.forecastAt(lat, lon, { fields: ['t2','wspd','gust','wdir','snow','precip','rh','snowd','sky','snowlvl'] }); out.push({ inside: r.inside, grid: r.grid, real: r.real_ground_ft, model: r.model_ground_ft, series: r.series }); }
  return out;
}"""
CANVAS = "() => { const c = document.querySelector('#map canvas'); return Array.from(c.getContext('2d').getImageData(0, 0, c.width, c.height).data.filter((_, i) => i % 7 === 0)).join(','); }"
def run(site, mirror):
    srv, url = start(os.path.abspath(site), os.path.abspath(mirror)); res = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=EXE) if os.path.exists(EXE) else pw.chromium.launch()
        pg = b.new_page(viewport={'width': 1200, 'height': 900}); errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto(url + 'llms.txt'); res['spots'] = pg.evaluate(FC, SPOTS)
        pg.goto(url + '?p=santa-fe-plaza'); pg.wait_for_function("document.querySelector('#ro h2') && !document.getElementById('mapbox').classList.contains('ld')", timeout=60000)
        pg.wait_for_timeout(9000)   # terrain, nest and every field in
        shots = {}
        for field in ['temperature', 'wind']:
            btn = pg.locator(f'#fields button:text-is("{field}")')
            if btn.count(): btn.first.click(); pg.wait_for_timeout(1500)
            for step in [0, 7, 20]:
                pg.evaluate("n => { const r = document.querySelector('#scrub input, #scrub [type=range]'); if (r) { r.value = +r.value + n; r.dispatchEvent(new Event('input', {bubbles: true})); } }", step); pg.wait_for_timeout(1200)
                shots[f'{field}+{step}'] = hashlib.sha1(pg.evaluate(CANVAS).encode()).hexdigest()[:12]
        bx = pg.locator('#map').bounding_box(); pg.mouse.dblclick(bx['x'] + bx['width'] * 0.55, bx['y'] + bx['height'] * 0.6); pg.wait_for_timeout(2500)
        shots['zoomed'] = hashlib.sha1(pg.evaluate(CANVAS).encode()).hexdigest()[:12]
        res['canvas'] = shots; res['errors'] = errs; b.close()
    srv.shutdown(); return res
A, B = run(sys.argv[1], sys.argv[2]), run(sys.argv[3], sys.argv[4])
diffs = [(SPOTS[i], k) for i, (x, y) in enumerate(zip(A['spots'], B['spots'])) for k in x if json.dumps(x[k]) != json.dumps(y[k])]
cd = {k: (A['canvas'][k], B['canvas'].get(k)) for k in A['canvas'] if A['canvas'][k] != B['canvas'].get(k)}
print(f"spots {len(SPOTS)}: differences {len(diffs)} {diffs[:5]} | map canvases {len(A['canvas'])}: different {len(cd)} {cd} | errors A {A['errors']} B {B['errors']}")
