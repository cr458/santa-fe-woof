# Loading benchmark: one or more builds of the site, the same local run data, the same throttled phone (or desktop).
#
#   python scripts/perf/bench.py SITE_DIR [SITE_DIR ...] [--prof slow4g|fast4g] [--scen plaza,spot] [--desk]
#                                [--n 3] [--data DIR] [--alerts none|sample|FILE] [--film OUTDIR] [-v]
#
# SITE_DIR is a folder served as the site root (a copy of web/v2 after scripts/build_v2.py). /api/data/* is answered
# from --data (a mirror of a run, default scripts/perf/mirror, the 2026-12-08T12Z run) with byte ranges and gzip for
# JSON, as Source Cooperative and the /api/data function answer; /api/alerts from --alerts; /api/report is off.
# Runs are interleaved (A B A B …) and each milestone is the median of --n runs, in ms from navigation:
#   status     the status line has text            card       the spot card has its heading
#   card_full  the card shows the wind (all values) map_field the map shows the forecast colours
#   fcp        first contentful paint               cls        cumulative layout shift (lower is better; 0 ideal)
# kB is what crossed the (throttled) wire. Local absolute times are not Cloudflare's (HTTP/1.1 here, HTTP/2 + brotli
# there); compare builds with each other, not with the live site.
import argparse, json, os, statistics, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from serve import start
from playwright.sync_api import sync_playwright

HERE = os.path.dirname(os.path.abspath(__file__))
EXE = os.environ.get('PW_CHROME', os.path.expanduser('~/.cache/ms-playwright/chromium_headless_shell-1234/chrome-headless-shell-linux64/chrome-headless-shell'))
PROF = {'slow4g': dict(lat=150, down=1.6e6, up=750e3, cpu=4), 'fast4g': dict(lat=40, down=9e6, up=1.5e6, cpu=2)}
INIT = r"""
window.__ms = {}; window.__cls = 0;
const mark = (k) => { if (!(k in window.__ms)) window.__ms[k] = Math.round(performance.now()); };
try { new PerformanceObserver(l => { for (const e of l.getEntries()) if (!e.hadRecentInput) window.__cls += e.value; }).observe({ type: 'layout-shift', buffered: true }); } catch (e) {}
new MutationObserver(() => {
  const s = document.getElementById('status'); if (s && s.textContent.trim()) mark('status');
  const ro = document.getElementById('ro'); if (ro && ro.querySelector('h2')) mark('card');
}).observe(document, { subtree: true, childList: true, characterData: true });
const iv2 = setInterval(() => { const ro = document.getElementById('ro'); if (ro && /[NESW]{1,3}\s+\d+\s*(mph|km\/h)/.test(ro.innerText)) { mark('card_full'); clearInterval(iv2); } }, 50);
const iv = setInterval(() => {
  const c = document.querySelector('#map canvas'); if (!c || !c.width) return;
  try {
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data; let col = 0;
    for (let i = 0; i < d.length; i += 4 * 997) { const r = d[i], g = d[i+1], b = d[i+2]; if (Math.max(r,g,b) - Math.min(r,g,b) > 25) col++; }
    if (col > 20) mark('map_field');
  } catch (e) {}
  if ('map_field' in window.__ms) clearInterval(iv);
}, 50);
"""
# a saved spot that is not one of the twelve named points (so the card is read from the grid, not points.json)
SPOT = "try{localStorage.setItem('sfwx.last', JSON.stringify({name:'Home',lat:35.70,lon:-105.90,slug:null,point:null,trail_id:null,kind:'place'}))}catch(e){}"
KEYS = ['status', 'card', 'card_full', 'map_field', 'fcp']


def run(b, url, prof, spot=False, desk=False, film=None, wait=30):
    vp = {'width': 1440, 'height': 900} if desk else {'width': 393, 'height': 852}
    ctx = b.new_context(viewport=vp, device_scale_factor=1 if desk else 3, is_mobile=not desk, has_touch=not desk)
    pg = ctx.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.on('console', lambda m: errs.append('console: ' + m.text) if m.type == 'error' else None)
    if spot: pg.add_init_script(SPOT)
    pg.add_init_script(INIT)
    cdp = ctx.new_cdp_session(pg); cdp.send('Network.enable'); cdp.send('Network.setCacheDisabled', {'cacheDisabled': True})
    pr = PROF[prof]
    cdp.send('Network.emulateNetworkConditions', {'offline': False, 'latency': pr['lat'], 'downloadThroughput': pr['down'] / 8, 'uploadThroughput': pr['up'] / 8})
    cdp.send('Emulation.setCPUThrottlingRate', {'rate': pr['cpu']})
    t0 = time.time(); pg.goto(url, wait_until='commit')
    if film:
        for t in [0.5, 1, 1.5, 2, 3, 4, 6]:
            while time.time() - t0 < t: time.sleep(0.02)
            pg.screenshot(path=f'{film}_{t:03.1f}.png')
    deadline = time.time() + wait
    while time.time() < deadline:
        ms = pg.evaluate('window.__ms')
        if 'map_field' in ms and 'card_full' in ms: break
        time.sleep(0.25)
    pg.wait_for_timeout(500)
    res = pg.evaluate("""() => ({ms: window.__ms, cls: window.__cls, paint: performance.getEntriesByType('paint').map(e => [e.name, Math.round(e.startTime)]),
      ro: ((document.getElementById('ro') || {}).innerText || '').split('\\n').slice(0, 6).join(' | '),
      res: performance.getEntriesByType('resource').map(e => ({u: e.name.replace(location.origin, ''), s: Math.round(e.startTime), e: Math.round(e.responseEnd), kb: Math.round(e.transferSize/1024)}))})""")
    ctx.close()
    res['ms']['fcp'] = dict(res['paint']).get('first-contentful-paint')
    res['errs'] = [e for e in errs if '/api/report' not in e]
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('sites', nargs='+')
    ap.add_argument('--prof', default='slow4g', choices=list(PROF))
    ap.add_argument('--scen', default='plaza,spot')
    ap.add_argument('--desk', action='store_true')
    ap.add_argument('--n', type=int, default=3)
    ap.add_argument('--data', default=os.path.join(HERE, 'mirror'))
    ap.add_argument('--alerts', default='none', help="none (an empty, ok answer), sample (3 marked sample alerts) or a file")
    ap.add_argument('--film', default=None, help='folder for screenshots at 0.5-6 s (first run only)')
    ap.add_argument('-v', action='store_true', help='print the request waterfall of the last run')
    a = ap.parse_args()
    alerts = {'none': os.path.join(HERE, 'alerts_none.json'), 'sample': os.path.join(HERE, 'alerts_sample.json')}.get(a.alerts, a.alerts)
    os.environ['ALERTS_FILE'] = alerts
    if a.film: os.makedirs(a.film, exist_ok=True)
    out = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=EXE) if os.path.exists(EXE) else pw.chromium.launch()
        srvs = [start(os.path.abspath(s), os.path.abspath(a.data)) for s in a.sites]
        for sc in a.scen.split(','):
            for i in range(a.n):
                for (srv, url), site in zip(srvs, a.sites):
                    film = os.path.join(a.film, f'{os.path.basename(os.path.normpath(site))}_{sc}_{a.prof}{"_desk" if a.desk else ""}') if (a.film and i == 0) else None
                    r = run(b, url, a.prof, spot=(sc == 'spot'), desk=a.desk, film=film)
                    out.setdefault((site, sc), []).append(r)
        for srv, _ in srvs: srv.shutdown()
        b.close()
    print(f"profile {a.prof}{' desktop' if a.desk else ' phone'}, median of {a.n}; data {a.data}; alerts {a.alerts}")
    for (site, sc), rs in out.items():
        med = {k: (int(statistics.median(v)) if (v := [r['ms'][k] for r in rs if r['ms'].get(k) is not None]) else None) for k in KEYS}
        rng = {k: (max(v) - min(v)) if len(v := [r['ms'][k] for r in rs if r['ms'].get(k) is not None]) > 1 else 0 for k in KEYS}
        kb = int(statistics.median([sum(x['kb'] for x in r['res']) for r in rs]))
        cls = max(r['cls'] for r in rs)
        errs = sorted({e for r in rs for e in r['errs']})
        print(f"{site} | {sc:5} | " + '  '.join(f"{k} {med[k]}±{rng[k] // 2}" for k in KEYS) + f"  | {kb} kB | cls max {cls:.3f} | errors {errs or 'none'}")
        print(f"    card: {rs[-1]['ro'][:140]}")
        if a.v:
            for x in sorted(rs[-1]['res'], key=lambda x: x['s']):
                print(f"      {x['s']:6} → {x['e']:6}  {x['kb']:5} kB  {x['u'][:100]}")


if __name__ == '__main__':
    main()
