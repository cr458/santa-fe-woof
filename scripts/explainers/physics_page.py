"""Physics dial page: web/v2/physics.html, a new static page in the Plain design (web/v2/plain.html: IBM Plex Mono,
near-black ink, link blue, hairlines, white ground, colour only inside the maps).

    build (maps, numbers, page):
        /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/physics_page.py build [--round N]
    screenshots at 375 and 1440 px, sideways-overflow check (Playwright lives in this venv):
        /home/christopherren/last-street/.venv/bin/python -I scripts/explainers/physics_page.py shoot --round N

One button per overnight test. The five finished tests each show:
  - the 7 am MST 2 m temperature on the 333 m grid (native cells, nearest-cell), one colour scale for all five, in two
    colour modes: NWS (the NDFD 5 F classes of web/v2/nws_colors.json, the site's default) and house (viridis);
  - its difference from the reference (house diverging ramp centred at 0, symmetric limits shared by all four; NWS
    has no convention for differences, so both colour modes use it);
  - three numbers: the T2 scatter about a height fit over cells above 2,500 m (residual s.d.), its correlation with
    10 m wind (r), and the mean error at the 16 citizen stations, 7 pm-8 am, with its 95 % interval;
  - one plain sentence on what the setting changes.
The two HRRR-physics runs are listed as crashed at 7:02:50 pm MST and the urban canopy as not runnable in WOOF 1.2.2.
Every number is recomputed from pilot/overnight/ here and checked against figures/overnight/numbers.json (asserts).
Map images: web/v2/physics/*.png (960 px wide, palette-quantised). Place labels, scale bar and north arrow are HTML.
"""
from __future__ import annotations

import argparse
import html
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WEB = ROOT / "web" / "v2"
ASSETS = WEB / "physics"
PAGE = WEB / "physics.html"
SHOTS = ROOT / "figures" / "explainers" / "physics_shots"
NUMS = ROOT / "figures" / "overnight" / "numbers.json"
RUNS = ROOT / "pilot" / "overnight"
FINISHED = ["t1-bref", "t2-bmynn", "t3-bmyj", "t6-bstd", "t8-bnlcd"]
I7 = 56                                                     # 14 UTC = 7 am MST
MAP_W_PX, MAP_DPI = 960, 200

TESTS = [  # (key, button label, status, plain sentence)
    ("t1-bref", "Reference", "done",
     "The reference everything else is compared with: the YSU scheme mixes the air near the ground, the MM5 surface "
     "layer turns that air into a 2 m temperature, and land cover comes from a 100 m map."),
    ("t2-bmynn", "MYNN", "done",
     "Swaps how the model mixes the air near the ground, and how it gets the 2 m temperature from it, for the MYNN "
     "schemes."),
    ("t3-bmyj", "MYJ", "done",
     "Swaps how the model mixes the air near the ground, and how it gets the 2 m temperature from it, for the MYJ "
     "and Eta schemes."),
    ("t6-bstd", "Standard land", "done",
     "Swaps the 100 m land-cover and soil maps for WRF's standard 1 km (30 arc-second) ones; the terrain is also "
     "resampled slightly differently."),
    ("t8-bnlcd", "NLCD land", "done",
     "Swaps the 100 m land-cover map for the 30 m Annual NLCD map, on both grids; the terrain is also resampled "
     "slightly differently."),
    ("t4-hrrrstd", "HRRR physics, standard land", "crashed",
     "Uses the HRRR's own physics suite, including the RUC land model, with the standard 1 km land maps. A strip of "
     "snow-covered forest cells east of Lake Peak ran away to a 213 °F skin temperature and the model stopped."),
    ("t5-crash", "HRRR physics, 100 m land", "crashed",
     "The same HRRR physics suite with the 100 m land maps. It failed in the same strip of cells at the same step, so "
     "the land map is not the cause."),
    ("t7-burban", "Urban canopy", "refused",
     "Adds an urban canopy model (SLUCM or BEP) for the city. WOOF 1.2.2's nested HRRR route refused both versions "
     "before the run started."),
]


# ---------------------------------------------------------------------------------------------- build
def build(rnd):
    sys.path.insert(0, str(ROOT / "scripts" / "nest_stills"))
    import numpy as np
    import make_stills as ms                               # projection, grid, hillshade, scales, places (not edited)
    import matplotlib.pyplot as plt
    from matplotlib.colors import LinearSegmentedColormap, to_hex
    from matplotlib.patches import PathPatch
    from PIL import Image

    mm = ms.mm
    nums = json.loads(NUMS.read_text())
    T2, SPD, HGT = {}, {}, {}
    for tag in FINISHED:
        s = np.load(RUNS / tag / f"{tag}_d02_sfc.npz")
        st = np.load(RUNS / tag / f"{tag}_d02_static.npz")
        assert np.array_equal(st["XLAT"], ms.D2["XLAT"][0]), tag
        assert str(s["files"][I7]).endswith("2026-12-06_14_00_00"), s["files"][I7]
        T2[tag] = ms.k_f(s["T2"][I7])
        SPD[tag] = np.hypot(s["U10"][I7].astype(float), s["V10"][I7].astype(float))
        HGT[tag] = st["HGT"].astype(float)
    mtn = HGT["t1-bref"] > 2500.0                          # the same cells for every test, as analyse.py
    stats = {}
    for tag in FINISHED:
        A = np.c_[np.ones(mtn.sum()), HGT[tag][mtn]]
        c, *_ = np.linalg.lstsq(A, T2[tag][mtn], rcond=None)
        r = T2[tag] - (c[0] + c[1] * HGT[tag])
        sd = float(r[mtn].std())
        rw = float(np.corrcoef(r[mtn], SPD[tag][mtn])[0, 1])
        b = nums["blockiness"][tag]["14"]
        assert abs(sd - b["sd_f"]) < 1e-3 and abs(rw - b["r_wind"]) < 1e-3, (tag, sd, rw, b)
        cg = nums["stations"]["citizen_group"][tag]
        assert cg["n_stations"] == 16
        stats[tag] = dict(sd_f=round(sd, 2), r_wind=round(rw, 2), cit_bias_f=round(cg["bias"], 1),
                          cit_bias_ci=[round(v, 1) for v in cg["bias_ci"]], cit_n=cg["n_stations"])
    for tag in ("t4-hrrrstd", "t5-crash"):
        h = nums["health"][tag]
        assert h["failure"] == "ValueError: transp must be finite" and h["steps"] == 5893, h
        assert h["domain_end"]["d01"]["model_time_utc"] == "2026-12-06_02:02:50"     # 7:02:50 pm MST
    assert abs(stats["t1-bref"]["sd_f"] - 3.56) < .005 and abs(stats["t3-bmyj"]["sd_f"] - 1.43) < .005

    # colour scales: one for all five tests
    house = ms.temp_scale([T2[t] for t in FINISHED], "viridis")
    nws = ms.temp_scale([T2[t] for t in FINISHED], "nws")
    ref = T2["t1-bref"]
    p99 = max(float(np.percentile(np.abs(T2[t] - ref), 99)) for t in FINISHED[1:])
    L = float(2 * np.ceil(p99 / 2))
    div = ms.Scale("div", -L, L, L / 2, "°F")
    div.cmap = LinearSegmentedColormap.from_list("diverging_zero", list(mm.DIVERGING))

    ASSETS.mkdir(parents=True, exist_ok=True)
    prev = ROOT / "figures" / "explainers" / "previous" / "physics"
    w_in = MAP_W_PX / MAP_DPI
    imgs = {}

    def render(field, scale, stem):
        fig = plt.figure(figsize=(w_in, w_in * ms.FH / ms.FW), dpi=MAP_DPI)
        ax, _ = ms.map_axes(fig, 0, 0, w_in)
        rgb, v, X, Y = ms.field_image(fig, ax, ms.G2, field, scale, "nearest")
        ms.show(ax, rgb)
        ax.add_patch(PathPatch(ms.CITY, facecolor="none", edgecolor=ms.INK, lw=.7, alpha=.4, zorder=8))
        p = ASSETS / f"{stem}.png"
        if p.exists():
            prev.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), prev / f"{stem}_r{rnd - 1}.png")
        fig.savefig(p, dpi=MAP_DPI, facecolor="white")
        plt.close(fig)
        im = Image.open(p).convert("RGB")
        assert im.size[0] == MAP_W_PX, im.size
        im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG).save(p,
                                                                                                         optimize=True)
        imgs[stem] = dict(px=list(im.size), kb=round(p.stat().st_size / 1024), shown=[round(float(v.min()), 2),
                                                                                     round(float(v.max()), 2)])
        return im.size

    for tag in FINISHED:
        size = render(T2[tag], house, f"t2_house_{tag}")
        render(T2[tag], nws, f"t2_nws_{tag}")
        if tag != "t1-bref":
            d = T2[tag] - ref
            render(d, div, f"diff_{tag}")
            stats[tag]["diff_mean_f"] = round(float(d.mean()), 2)
            stats[tag]["diff_sat_frac"] = round(float((np.abs(d) > L).mean()), 4)

    # keys, in the colours a flat cell shows on the map
    def hexes(vals, scale):
        return [to_hex(c) for c in ms.as_on_map(scale.rgb(np.asarray(vals, float)))]

    hv = np.linspace(house.lo, house.hi, 13)
    keys = dict(
        house=dict(kind="ramp", lo=house.lo, hi=house.hi, stops=hexes(hv, house), ticks=house.ticks()),
        nws=dict(kind="steps", classes=[dict(lo=c["lo"], hi=c["hi"], color=to_hex(ms.as_on_map(np.array(
            matplotlib_rgb(c["color"]))))) for c in nws.classes]),
        diff=dict(kind="ramp", lo=-L, hi=L, stops=hexes(np.linspace(-L, L, 13), div), ticks=div.ticks(),
                  under=hexes([-L], div)[0], over=hexes([L], div)[0]))

    # places (HTML labels) and the scale bar, as fractions of the map frame
    places = []
    for n, side in (("Santa Fe", "r"), ("Santa Fe Baldy", "l"), ("Ski Santa Fe", "r"), ("Eldorado", "r")):
        x, y = ms.PLACES[n]["xy"]
        places.append(dict(name=n, kind=ms.PLACES[n]["kind"], left=round((x - ms.X0) / ms.FW * 100, 2),
                           top=round((ms.Y1 - y) / ms.FH * 100, 2), side=side))
    km = 10.0
    proj_km = km * ms.MF
    xc, yc = (ms.X0 + ms.X1) / 2, (ms.Y0 + ms.Y1) / 2
    a = ms.PM((xc - proj_km / 2) * 1e3, yc * 1e3, inverse=True)
    b = ms.PM((xc + proj_km / 2) * 1e3, yc * 1e3, inverse=True)
    ground = ms.pdm.GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3
    assert abs(ground - km) / km < .002, ground
    bar_pct = round(proj_km / ms.FW * 100, 2)
    lon, lat = ms.PM(xc * 1e3, yc * 1e3, inverse=True)        # north is up at the frame centre (the "N" mark)
    nx_, ny_ = np.array(ms.PM(lon, lat + .05)) / 1e3
    north = float(np.degrees(np.arctan2(nx_ - xc, ny_ - yc)))
    assert abs(north) < 1.0, north
    data = dict(tests=[dict(key=k, label=l_, status=s_, sentence=t_, **stats.get(k, {})) for k, l_, s_, t_ in TESTS],
                keys=keys, places=places, scale_bar=dict(km=km, pct=bar_pct), diff_limit=L, diff_p99=round(p99, 2),
                aspect=[MAP_W_PX, size[1]], imgs=imgs, north_up=north)
    (ASSETS / "page_data.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")
    if PAGE.exists():
        prev.mkdir(parents=True, exist_ok=True)
        shutil.copy(PAGE, prev / f"physics_r{rnd - 1}.html")
    PAGE.write_text(page(data))
    print(json.dumps(dict(stats=stats, house=[house.lo, house.hi], nws=[nws.lo, nws.hi], diff_limit=L,
                          imgs={k: v["kb"] for k, v in imgs.items()}), indent=1))


def matplotlib_rgb(c):
    from matplotlib.colors import to_rgb
    return to_rgb(c)


# ---------------------------------------------------------------------------------------------- page
CSS = r"""
/* The physics dial, in the Plain design (plain.html): IBM Plex Mono, near-black ink, link blue, hairlines, white
   ground; colour only inside the maps. Type sizes 11, 12, 13, 14, 16, 26; .wrap gutters and breakpoints 900 / 640. */
:root{color-scheme:light;--ink:#111;--mid:#555;--soft:#8c8c8c;--rule:#e4e4e4;--rule2:#c9c9c9;--link:#1747c9;--bg:#fff}
*{box-sizing:border-box;min-width:0}
html,body{margin:0;background:var(--bg);color:var(--ink)}
body{font:14px/1.65 "IBM Plex Mono",ui-monospace,SFMono-Regular,Menlo,monospace;-webkit-font-smoothing:antialiased;overflow-x:clip;font-variant-numeric:tabular-nums}
[hidden]{display:none!important}
a{color:var(--link);text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px}
a:hover{text-decoration-thickness:2px}
:focus-visible{outline:2px solid var(--link);outline-offset:2px}
.wrap{box-sizing:content-box;max-width:1120px;margin:0 auto;padding-left:max(5vw,16px,env(safe-area-inset-left,0px));padding-right:max(5vw,16px,env(safe-area-inset-right,0px))}
header{display:flex;justify-content:space-between;align-items:center;gap:8px 24px;flex-wrap:wrap;padding-top:40px}
.mark{display:inline-flex;align-items:center;gap:10px;font-weight:600;font-size:16px;color:var(--ink);text-decoration:none}
.mark svg{width:22px;height:22px}
nav{display:flex;gap:16px;flex-wrap:wrap}
h1{font-size:26px;line-height:1.3;font-weight:400;letter-spacing:-.01em;margin:56px 0 8px;max-width:900px}
h1 b{font-weight:600}
.meta{color:var(--mid);font-size:12px;margin:0 0 12px}
.meta span+span::before{content:" · ";color:var(--soft)}
.honest{max-width:760px;margin:0 0 40px;font-size:13px;border-left:1px solid var(--ink);padding-left:12px}
.ctl{display:grid;gap:10px;margin-bottom:28px}
.row{display:flex;flex-wrap:wrap;align-items:baseline;gap:4px 0}
.row .lab{color:var(--mid);font-size:12px;margin-right:12px;min-width:6ch}
.opts{display:flex;flex-wrap:wrap;gap:4px 0;margin:0;padding:0;list-style:none}
.opts li{display:inline}
.opts li:not(:last-child)::after{content:"·";color:var(--soft);padding:0 8px}
.opts button{font:inherit;background:none;border:0;padding:6px 0;margin:-6px 0;color:var(--link);text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px;cursor:pointer;text-align:left}
.opts button[aria-pressed=true]{color:var(--ink);font-weight:600;text-decoration:none;cursor:default}
.opts button.off{color:var(--mid);text-decoration-style:dotted}
.opts button.off[aria-pressed=true]{color:var(--ink)}
.maps{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:40px}
.maps h3,.all h3,.notes h3{font-size:14px;font-weight:600;color:var(--mid);margin:0 0 10px}
.mapbox{position:relative;border:1px solid var(--ink);overflow:hidden;background:#f3f1ec}
.mapbox img{display:block;width:100%;height:auto}
.dnote{margin:0;padding:14px 0;border-top:1px solid var(--rule);border-bottom:1px solid var(--rule);color:var(--mid);font-size:13px;max-width:420px}
.empty{position:absolute;z-index:2;inset:0;display:flex;align-items:center;justify-content:center;padding:24px;text-align:center;color:var(--mid);font-size:13px;background:#fafafa}
.sfl{position:absolute;white-space:nowrap;font-size:11px;line-height:1.2;color:var(--ink);transform:translate(8px,-50%);text-shadow:-1px -1px 0 #fff,0 -1px 0 #fff,1px -1px 0 #fff,1px 0 0 #fff,1px 1px 0 #fff,0 1px 0 #fff,-1px 1px 0 #fff,-1px 0 0 #fff,-2px 0 0 #fff,2px 0 0 #fff,0 -2px 0 #fff,0 2px 0 #fff}
.sfl.l{transform:translate(calc(-100% - 8px),-50%)}
.sfl.city{font-weight:600;font-size:12px}
.sfl.peak{font-style:italic}
.sfm{position:absolute;width:5px;height:5px;margin:-3.5px 0 0 -3.5px;background:var(--ink);border:1px solid #fff;border-radius:50%;box-sizing:content-box}
.sfm.peak{border-radius:0;width:0;height:0;background:none;border:0;margin:-5px 0 0 -4px;border-left:4px solid transparent;border-right:4px solid transparent;border-bottom:7px solid var(--ink);filter:drop-shadow(0 0 1px #fff)}
.sfm.ski{border-radius:0;transform:rotate(45deg)}
.under{display:flex;justify-content:space-between;align-items:flex-start;gap:16px;margin-top:8px;font-size:11px;color:var(--mid)}
.sbar{flex:0 0 auto}
.sbar i{display:block;height:5px;border:1px solid var(--mid);border-top:0}
.sbar span{display:block;text-align:center;margin-top:1px}
.narrow{white-space:nowrap}
.key{margin-top:14px;font-size:11px;color:var(--mid)}
.key-h{display:flex;justify-content:space-between;gap:16px;margin-bottom:6px}
.key-h b{font-weight:500;color:var(--ink)}
.ks{position:relative;margin:0 9px}
.ks-s{display:flex;height:9px}
.ks-s i{flex:1;display:block}
.ks-s i+i{box-shadow:inset 1px 0 0 rgba(255,255,255,.55)}
.ks-r{height:9px}
.ks-l{position:relative;height:15px;margin-top:3px}
.ks-l span{position:absolute;transform:translateX(-50%);white-space:nowrap}
.tri{position:absolute;top:0;width:0;height:0;border-top:4.5px solid transparent;border-bottom:4.5px solid transparent}
.tri.lo{left:-8px;border-right:8px solid}
.tri.hi{right:-8px;border-left:8px solid}
.key-n{margin-top:6px;color:var(--soft)}
.read{margin:0 0 36px;display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);gap:24px 40px;align-items:start}
.read h2{font-size:16px;font-weight:600;margin:0 0 6px}
.read p{margin:0;max-width:560px}
.read .status{margin:0 0 8px;font-weight:600}
.read dl{margin:0;display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:0}
.read dt,.read dd{margin:0;padding:7px 0;border-top:1px solid var(--rule)}
.read dt small{display:block;color:var(--soft);font-size:11px;line-height:1.4}
.read dd{text-align:right;white-space:nowrap;padding-left:16px;font-weight:600}
.read dd small{display:block;font-weight:400;color:var(--mid);font-size:11px}
section{margin-top:72px}
.tbl{overflow-x:auto}
table{border-collapse:collapse;width:100%;font-size:13px}
th{font-weight:500;color:var(--mid);text-align:right;padding:8px 0 8px 16px;border-bottom:1px solid var(--ink);font-size:12px;vertical-align:bottom}
td{padding:9px 0 9px 16px;border-bottom:1px solid var(--rule);text-align:right;white-space:nowrap}
th:first-child,td:first-child{text-align:left;padding-left:0;white-space:normal}
tr.sel td{background:#f6f6f6}
td .na{color:var(--soft)}
td button{font:inherit;background:none;border:0;padding:0;color:var(--link);text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px;cursor:pointer;text-align:left}
.notes{max-width:760px;font-size:12px;color:var(--mid)}
.notes p{margin:0 0 8px}
footer{margin:72px 0 0;padding:24px 0 48px;border-top:1px solid var(--rule);display:flex;justify-content:space-between;gap:16px;flex-wrap:wrap;color:var(--mid);font-size:12px}
@media (max-width:900px){
  h1{margin-top:40px}
  .read{grid-template-columns:minmax(0,1fr)}
}
@media (max-width:640px){
  header{padding-top:24px}
  nav{gap:12px;font-size:13px}
  h1{font-size:19px;margin:28px 0 6px}
  .honest{margin-bottom:28px;font-size:12px}
  .maps{grid-template-columns:minmax(0,1fr);gap:32px}
  .row .lab{flex:0 0 100%;margin:0 0 2px}
  section{margin-top:56px}
  table{font-size:12px}
  th,td{padding-left:10px}
  .hide-s{display:none}
}
"""

JS = r"""
(function () {
  'use strict';
  var D = JSON.parse(document.getElementById('pd').textContent);
  var MINUS = '−', TS = ' ';
  var byKey = {}; D.tests.forEach(function (t) { byKey[t.key] = t; });
  var state = { test: 't1-bref', colours: 'nws' };
  try { var c = localStorage.getItem('sf-physics-colours'); if (c === 'house' || c === 'nws') state.colours = c; } catch (e) {}
  var h = (location.hash || '').slice(1); if (byKey[h]) state.test = h;
  var $ = function (id) { return document.getElementById(id); };
  var sgn = function (v, d) { var s = Math.abs(v).toFixed(d); return (v > 0 ? '+' : v < 0 ? MINUS : '') + s; };
  var num = function (v, d) { return (v < 0 ? MINUS : '') + Math.abs(v).toFixed(d); };

  function opts(el, items, cur, onpick) {
    el.innerHTML = '';
    items.forEach(function (it) {
      var li = document.createElement('li'), b = document.createElement('button');
      b.type = 'button'; b.textContent = it.label; b.setAttribute('aria-pressed', it.key === cur ? 'true' : 'false');
      if (it.off) b.className = 'off';
      b.addEventListener('click', function () { onpick(it.key); });
      li.appendChild(b); el.appendChild(li);
    });
  }
  function overlay(box) {
    D.places.forEach(function (p) {
      var m = document.createElement('i'); m.className = 'sfm ' + p.kind; m.style.left = p.left + '%'; m.style.top = p.top + '%';
      var l = document.createElement('span'); l.className = 'sfl ' + p.kind + (p.side === 'l' ? ' l' : '');
      l.style.left = p.left + '%'; l.style.top = p.top + '%'; l.textContent = p.name;
      box.appendChild(m); box.appendChild(l);
    });
  }
  function ramp(k, units, fmt, note) {
    var css = 'linear-gradient(90deg,' + k.stops.join(',') + ')';
    var ticks = k.ticks.map(function (v) {
      return '<span style="left:' + ((v - k.lo) / (k.hi - k.lo) * 100).toFixed(2) + '%">' + fmt(v) + '</span>';
    }).join('');
    var tri = k.under ? '<i class="tri lo" style="color:' + k.under + '"></i><i class="tri hi" style="color:' + k.over + '"></i>' : '';
    return '<div class="key-h"><b>' + units + '</b></div><div class="ks"><div class="ks-r" style="background:' + css + '"></div>' +
      tri + '<div class="ks-l">' + ticks + '</div></div>' + (note ? '<div class="key-n">' + note + '</div>' : '');
  }
  function steps(k, units) {
    var lo = k.classes[0].lo, hi = k.classes[k.classes.length - 1].hi;
    var cells = k.classes.map(function (c) { return '<i style="background:' + c.color + '"></i>'; }).join('');
    var labs = [], v;
    for (v = lo; v <= hi; v += 5) {
      if (v % 10 !== 0) continue;
      labs.push('<span style="left:' + ((v - lo) / (hi - lo) * 100).toFixed(2) + '%">' + num(v, 0) + '</span>');
    }
    return '<div class="key-h"><b>' + units + '</b><span>NWS 5' + TS + '°F classes</span></div><div class="ks"><div class="ks-s">' + cells +
      '</div><div class="ks-l">' + labs.join('') + '</div></div>';
  }
  function render() {
    var t = byKey[state.test], done = t.status === 'done';
    opts($('tests'), D.tests.map(function (x) { return { key: x.key, label: x.label, off: x.status !== 'done' }; }), state.test,
      function (k) { state.test = k; history.replaceState(null, '', '#' + k); render(); });
    opts($('cols'), [{ key: 'nws', label: 'NWS' }, { key: 'house', label: 'house' }], state.colours, function (k) {
      state.colours = k; try { localStorage.setItem('sf-physics-colours', k); } catch (e) {} render(); });
    var ti = $('t2img'), di = $('dimg');
    $('maps').hidden = !done;                          // no 7 am map for a run that crashed or never ran
    ti.hidden = !done; $('t2empty').hidden = done;
    if (done) {
      ti.src = 'physics/t2_' + state.colours + '_' + t.key + '.png';
      ti.alt = '2 m temperature at 7 am, ' + t.label + ', 333 m cells, ' + (state.colours === 'nws' ? 'NWS colour classes' : 'viridis colours');
    } else {
      $('t2empty').textContent = t.status === 'crashed' ? 'Crashed at 7:02:50 pm MST, two hours into the night: no 7 am map.' : 'Not runnable in WOOF 1.2.2: no map.';
    }
    var hasDiff = done && t.key !== 't1-bref';
    $('dbox').hidden = !hasDiff; $('dbox-under').hidden = !hasDiff; $('dnote').hidden = hasDiff;
    if (hasDiff) { di.src = 'physics/diff_' + t.key + '.png'; di.alt = 'Difference from the reference at 7 am, ' + t.label; }
    $('t2key').innerHTML = state.colours === 'nws' ? steps(D.keys.nws, '°F at 7' + TS + 'am MST') :
      ramp(D.keys.house, '°F at 7' + TS + 'am MST', function (v) { return num(v, 0); });
    $('t2key').hidden = !done;
    $('dkey').innerHTML = ramp(D.keys.diff, '°F, setting minus reference', function (v) { return sgn(v, 0).replace('+0', '0').replace(MINUS + '0', '0'); },
      'Beyond ±' + D.diff_limit + TS + '°F at the end colours. Blue colder, orange warmer. ' +
      (state.colours === 'nws' ? 'NWS has no colour scale for differences, so this one stays on the house blue–orange.' : ''));
    $('dkey').hidden = !hasDiff;
    $('rname').textContent = t.label;
    $('rstatus').hidden = done;
    $('rstatus').textContent = t.status === 'crashed' ? 'Crashed at 7:02:50 pm MST.' : t.status === 'refused' ? 'Not runnable in WOOF 1.2.2.' : '';
    $('rsent').textContent = t.sentence;
    var dl = $('rnums');
    if (done) {
      dl.hidden = false;
      dl.innerHTML =
        '<dt>Blockiness<small>scatter of 2' + TS + 'm temperature about a height fit, cells above 2,500' + TS + 'm, 7' + TS + 'am</small></dt>' +
        '<dd>' + t.sd_f.toFixed(2) + TS + '°F</dd>' +
        '<dt>Link to calm wind<small>correlation of that scatter with 10' + TS + 'm wind: high means the cold cells are the calm ones</small></dt>' +
        '<dd>r = ' + num(t.r_wind, 2) + '</dd>' +
        '<dt>Station error<small>mean error at ' + t.cit_n + ' citizen weather stations, 7' + TS + 'pm to 8' + TS + 'am; + is too warm</small></dt>' +
        '<dd>' + sgn(t.cit_bias_f, 1) + TS + '°F<small>95% ' + sgn(t.cit_bias_ci[0], 1) + ' to ' + sgn(t.cit_bias_ci[1], 1) + '</small></dd>';
    } else { dl.hidden = true; }
    var rows = D.tests.map(function (x) {
      var cells = x.status === 'done' ? '<td>' + x.sd_f.toFixed(2) + '</td><td>' + num(x.r_wind, 2) + '</td><td>' + sgn(x.cit_bias_f, 1) +
        '<span class="hide-s"> (' + sgn(x.cit_bias_ci[0], 1) + ' to ' + sgn(x.cit_bias_ci[1], 1) + ')</span></td>' :
        '<td colspan="3"><span class="na">' + (x.status === 'crashed' ? 'crashed at 7:02:50 pm' : 'not runnable in WOOF 1.2.2') + '</span></td>';
      return '<tr' + (x.key === state.test ? ' class="sel"' : '') + '><td><button type="button" data-k="' + x.key + '">' + x.label + '</button></td>' + cells + '</tr>';
    }).join('');
    $('alltbl').innerHTML = '<thead><tr><th>Setting</th><th>Blockiness (°F)</th><th>r with wind</th><th>Station error (°F)</th></tr></thead><tbody>' + rows + '</tbody>';
    Array.prototype.forEach.call($('alltbl').querySelectorAll('button[data-k]'), function (b) {
      b.addEventListener('click', function () { state.test = b.getAttribute('data-k'); history.replaceState(null, '', '#' + state.test); render(); window.scrollTo({ top: 0, behavior: 'smooth' }); });
    });
  }
  overlay($('t2box')); overlay($('dbox'));
  ['t2box', 'dbox'].forEach(function (id) {
    var u = document.createElement('div'); u.className = 'under';
    u.id = id + '-under';
    u.innerHTML = '<div class="sbar" style="width:' + D.scale_bar.pct + '%"><i></i><span>' + D.scale_bar.km + TS + 'km</span></div><span class="narrow">N ↑</span>';
    $(id).parentNode.insertBefore(u, $(id).nextSibling);
  });
  render();
})();
"""


def page(d):
    data = json.dumps({k: d[k] for k in ("tests", "keys", "places", "scale_bar", "diff_limit")}, ensure_ascii=False)
    w, h = d["aspect"]
    mark = ('<svg viewBox="0 0 22 22" aria-hidden="true"><path d="M11 2.5c4.9 0 8.6 3.4 8.6 8.2 0 4.6-3.8 8.8-8.9 8.8C5.8 '
            '19.5 2.4 15.8 2.4 11 2.4 6.3 6.2 2.5 11 2.5z" fill="none" stroke="#111" stroke-width="1.3"/><path d="M11.2 '
            '6.4c2.6 0 4.6 1.9 4.6 4.5 0 2.4-2.1 4.6-4.8 4.6-2.6 0-4.4-2-4.4-4.5 0-2.6 2-4.6 4.6-4.6z" fill="none" '
            'stroke="#111" stroke-width="1.3"/><circle cx="11.3" cy="10.9" r="1.6" fill="#111"/></svg>')
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>Santa Fe physics dial</title>
<meta name="description" content="Eight WOOF-ArWen physics and land settings on one night over Santa Fe: the 7 am MST map, its difference from the reference, and three numbers for each.">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:ital,wght@0,400;0,500;0,600;1,400&display=swap" rel="stylesheet">
<style>{CSS}</style>
</head>
<body>
<div class="wrap">
  <header>
    <a class="mark" href="plain.html" aria-label="Santa Fe 1 km forecast">{mark}
      santa fe 1 km
    </a>
    <nav aria-label="Pages"><a href="#all">all settings</a><a href="nest.html">night</a><a href="plain.html">forecast</a></nav>
  </header>

  <h1>One night over <b>Santa Fe</b>, eight ways to set up the model.</h1>
  <p class="meta"><span>WOOF-ArWen 333&#8239;m nest</span><span>started from HRRR at 5&#8239;pm MST Sat 5 Dec</span><span>maps at 7&#8239;am MST Sun 6 Dec</span></p>
  <p class="honest">One night and a few stations: an illustration, not a verdict. The five runs that finished are indistinguishable at the stations, all about 3&#8239;°F too warm; they differ mostly in how blocky the mountain map is.</p>

  <div class="ctl">
    <div class="row"><span class="lab">setting</span><ul class="opts" id="tests" aria-label="Setting"></ul></div>
    <div class="row"><span class="lab">colours</span><ul class="opts" id="cols" aria-label="Colours"></ul></div>
  </div>

  <div class="read" aria-live="polite">
    <div><h2 id="rname"></h2><p class="status" id="rstatus" hidden></p><p id="rsent"></p></div>
    <dl id="rnums"></dl>
  </div>

  <div class="maps" id="maps">
    <figure style="margin:0">
      <h3>Temperature at 7&#8239;am</h3>
      <div class="mapbox" id="t2box" style="aspect-ratio:{w}/{h}"><img id="t2img" width="{w}" height="{h}" alt="" decoding="async"><div class="empty" id="t2empty" hidden></div></div>
      <div class="key" id="t2key"></div>
    </figure>
    <figure style="margin:0">
      <h3>Difference from the reference</h3>
      <p class="dnote" id="dnote" hidden>This is the reference: pick another setting to see how it differs, cell by cell.</p>
      <div class="mapbox" id="dbox" style="aspect-ratio:{w}/{h}"><img id="dimg" width="{w}" height="{h}" alt="" decoding="async"></div>
      <div class="key" id="dkey"></div>
    </figure>
  </div>

  <section class="all" id="all">
    <h3>All settings</h3>
    <div class="tbl"><table id="alltbl"></table></div>
  </section>

  <section class="notes">
    <h3>How to read it</h3>
    <p>Maps show the model's own 333&#8239;m cells over shaded terrain, about 46&#8239;×&#8239;54&#8239;km around Santa Fe, with one colour scale for all five finished runs. Differences are the setting minus the reference, cell by cell.</p>
    <p>Blockiness is the standard deviation of the 7&#8239;am 2&#8239;m temperature about a straight-line fit on height, over the same 6,489 cells above 2,500&#8239;m in every run. Station error is the mean over 16 citizen weather stations of the forecast minus the observation, 7&#8239;pm to 8&#8239;am, with a 95% interval from resampling the stations.</p>
    <p>The blocky cold patches are a 2&#8239;m effect in calm cells: the air 8&#8239;m up stays smooth in every run. MYJ keeps its 2&#8239;m value close to that air, so its map is smooth; it is not more accurate at the stations on this night.</p>
  </section>

  <footer>
    <span>Not an official forecast. For watches and warnings: <a href="https://www.weather.gov/abq/">weather.gov/abq</a></span>
    <span>WOOF-ArWen 1.2.2 · 333&#8239;m · driven by HRRR</span>
  </footer>
</div>
<script id="pd" type="application/json">{html.escape(data, quote=False)}</script>
<script>{JS}</script>
</body>
</html>
"""


# ---------------------------------------------------------------------------------------------- screenshots
CHECK = """() => {
  const vw = document.documentElement.clientWidth;
  const wide = [];
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width > 0 && (r.right > vw + 0.5 || r.left < -0.5)) {
      let p = el, clipped = false;
      while ((p = p.parentElement)) { const s = getComputedStyle(p); if (s.overflow === 'hidden' || s.overflowX === 'hidden' || s.overflowX === 'auto') { const pr = p.getBoundingClientRect(); if (pr.right <= vw + .5 && pr.left >= -.5) { clipped = true; break; } } }
      if (!clipped) wide.push({tag: el.tagName, cls: String(el.className), id: el.id, left: Math.round(r.left), right: Math.round(r.right)});
    }
  }
  const imgs = [...document.images].filter(i => !i.hidden).map(i => ({src: i.currentSrc.split('/').slice(-1)[0], natural: [i.naturalWidth, i.naturalHeight], shown: [Math.round(i.getBoundingClientRect().width), Math.round(i.getBoundingClientRect().height)], complete: i.complete}));
  return {viewport: vw, scrollWidth: document.documentElement.scrollWidth, wide: wide.slice(0, 20), imgs,
          fonts: [...document.fonts].filter(f => f.status === 'loaded').map(f => f.family + ' ' + f.weight)};
}"""


def shoot(rnd):
    import functools
    import http.server
    import threading
    from playwright.sync_api import sync_playwright
    SHOTS.mkdir(parents=True, exist_ok=True)
    prev = SHOTS / "previous"
    for p in SHOTS.glob("*.png"):
        prev.mkdir(exist_ok=True)
        shutil.move(str(p), prev / f"{p.stem}_r{rnd - 1}.png")

    class Q(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Q, directory=str(WEB)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    report = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for vw, vh, tag in ((375, 812, "375"), (1440, 900, "1440")):
            for state in ("t1-bref", "t3-bmyj", "t5-crash"):
                for col in ("nws", "house"):
                    if state != "t3-bmyj" and col == "house":
                        continue
                    ctx = b.new_context(viewport={"width": vw, "height": vh}, device_scale_factor=2 if vw < 500 else 1)
                    pg = ctx.new_page()
                    msgs = []
                    pg.on("console", lambda m: msgs.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
                    pg.on("pageerror", lambda e: msgs.append(f"pageerror: {e}"))
                    pg.add_init_script(f"try{{localStorage.setItem('sf-physics-colours','{col}')}}catch(e){{}}")
                    pg.goto(f"http://127.0.0.1:{port}/physics.html#{state}", wait_until="networkidle")
                    pg.wait_for_timeout(1200)
                    chk = pg.evaluate(CHECK)
                    name = f"physics_{tag}_{state}_{col}"
                    pg.screenshot(path=str(SHOTS / f"{name}_first.png"))
                    pg.screenshot(path=str(SHOTS / f"{name}_full.png"), full_page=True)
                    report[name] = dict(overflow=chk["scrollWidth"] > chk["viewport"], **chk, console=msgs[:10])
                    ctx.close()
        b.close()
    srv.shutdown()
    (SHOTS / f"report_round{rnd}.json").write_text(json.dumps(report, indent=1) + "\n")
    for k, v in report.items():
        print(k, "overflow" if v["overflow"] else "ok", v["scrollWidth"], v["viewport"], "wide:", v["wide"][:3],
              "console:", v["console"], "fonts:", sorted(set(v["fonts"]))[:3])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["build", "shoot"])
    ap.add_argument("--round", type=int, default=1)
    a = ap.parse_args()
    build(a.round) if a.what == "build" else shoot(a.round)


if __name__ == "__main__":
    main()
