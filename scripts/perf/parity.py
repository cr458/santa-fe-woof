# The point file path of forecastAt must give exactly the sprites' numbers, for spots in the nest, in the 1 km grid,
# at grid edges and corners; and fall back to the sprites when ranges are not answered.
#   python scripts/perf/parity.py [SITE_DIR] [MIRROR]   (defaults: web/v2 and scripts/perf/mirror)
# Any change to how the page reads numbers must keep 'differences 0' in both lines.
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from serve import start
from playwright.sync_api import sync_playwright
EXE = os.environ.get('PW_CHROME', os.path.expanduser('~/.cache/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-linux64/chrome-headless-shell'))
P = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(P, '..', '..', 'web', 'v2')
MIRROR = os.path.abspath(sys.argv[2]) if len(sys.argv) > 2 else os.path.join(P, 'mirror')
RUN = json.load(open(os.path.join(MIRROR, 'live', 'latest.json')))['cycle']
JS = """async (spots) => {
  const m = await import('/live_client.js');
  const opts = { rootUrl: '/api/data', progressive: true, prefetch: false, includeAlerts: false, includeObs: false, includeTrailsGeojson: false };
  const F = ['t2', 'wspd', 'gust', 'wdir', 'snow', 'precip', 'rh', 'snowd', 'sky', 'snowlvl'];
  const a = await m.loadLiveForecast(opts);            // a: point file
  const reqs = [];
  const po = new PerformanceObserver(l => l.getEntries().forEach(e => reqs.push(e.name))); po.observe({ type: 'resource', buffered: false });
  const viaPoint = [];
  for (const [lat, lon] of spots) viaPoint.push(await a.forecastAt(lat, lon, { fields: F }));
  await new Promise(r => setTimeout(r, 300));
  const spritesDuringPoint = reqs.filter(u => /f_\\w+\\.png/.test(u)).length, pointReads = reqs.filter(u => /point\\.bin/.test(u)).length;
  const b = await m.loadLiveForecast(opts);            // b: every sprite loaded first, so forecastAt samples them
  for (const dom of ['d01', 'd02']) { await b.loadField('elev', dom); for (const k of F) await b.loadField(k, dom).catch(() => null); }
  const viaSprites = [];
  for (const [lat, lon] of spots) viaSprites.push(await b.forecastAt(lat, lon, { fields: F }));
  const diffs = [];
  spots.forEach((s, i) => {
    const p = viaPoint[i], q = viaSprites[i];
    if (p.inside !== q.inside) { diffs.push([s, 'inside', p.inside, q.inside]); return; }
    if (!p.inside) return;
    for (const k of ['grid', 'real_ground_ft', 'model_ground_ft', 'lapse_f']) if (p[k] !== q[k]) diffs.push([s, k, p[k], q[k]]);
    for (const k of Object.keys(q.series)) if (JSON.stringify(p.series[k]) !== JSON.stringify(q.series[k])) diffs.push([s, k, JSON.stringify(p.series[k]).slice(0, 80), JSON.stringify(q.series[k]).slice(0, 80)]);
  });
  return { n: spots.length, inside: viaPoint.filter(x => x.inside).length, grids: viaPoint.map(x => x.grid), diffs, spritesDuringPoint, pointReads,
    sample: viaPoint[0].series.t.slice(0, 4) };
}"""
def spots():
    out = []
    for d in ['', 'nest/']:
        g = json.load(open(f'{MIRROR}/live/runs/{RUN}/{d}manifest.json'))['grid']
        lat0, lat1, lon0, lon1 = g['lat0'], g['lat1'], g['lon0'], g['lon1']
        e = 1e-6
        out += [[lat1 - e, lon0 + e], [lat0 + e, lon1 - e], [lat1 - e, lon1 - e], [lat0 + e, lon0 + e],              # corners
                [(lat0 + lat1) / 2, lon0 + 0.3 * g['dlon']], [lat1 - 0.2 * g['dlat'], (lon0 + lon1) / 2]]             # edges
    out += [[35.70, -105.90], [35.6870, -105.9378], [35.7956, -105.8022], [35.8800, -106.3000], [36.20, -105.30], [35.50, -106.90], [35.9, -105.66]]
    return out
with sync_playwright() as pw:
    b = pw.chromium.launch(executable_path=EXE) if os.path.exists(EXE) else pw.chromium.launch()
    for ranges in [True, False]:
        srv, url = start(SITE, MIRROR, ranges=ranges)
        pg = b.new_page(); errs = []; pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto(url + 'llms.txt')   # any same-origin page will do
        r = pg.evaluate(JS, spots())
        print(f"ranges={ranges}: spots {r['n']} (inside {r['inside']}) grids {sorted(set(r['grids']))} | point reads {r['pointReads']} | sprites fetched on the point path {r['spritesDuringPoint']} | differences {len(r['diffs'])} | t[0:4] {r['sample']} | errors {errs}")
        for d in r['diffs'][:8]: print('   ', d)
        pg.close(); srv.shutdown()
    b.close()
