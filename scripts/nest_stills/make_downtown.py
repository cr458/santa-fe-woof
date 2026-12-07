"""Downtown Santa Fe in 3D: OpenStreetMap footprints raised to their USGS 3DEP lidar heights (true scale), on ground
coloured by the 7 am MST 333 m 2 m temperature, with the 333 m model cells outlined.

    PY=/home/christopherren/sw_rain_2026/.venv/bin/python
    $PY -I scripts/nest_stills/make_downtown.py --fetch-osm     # building relations in the box (Overpass, cached)
    $PY -I scripts/nest_stills/make_downtown.py --lidar         # runs lidar_heights.py in .venv_lidar (python -I)
    $PY -I scripts/nest_stills/make_downtown.py --render [--round N] [--strict]
    $PY -I scripts/nest_stills/make_downtown.py --agreement     # lidar vs OSM height / levels: numbers + plot

Box: 2.0 x 2.0 km on the ground around 35.6860 N, 105.9430 W, holding the Plaza, the State Capitol and the Railyard.
Lidar: USGS Lidar Point Cloud Santa_Fe_County_QL2_Lidar (flown 12 Mar - 11 Aug 2014, published on TNM 3 May 2023),
4 tiles in data/raw/lidar_3dep/ (untrusted downloads: read only by lidar_heights.py, run with -I, paths as arguments).
Method (lidar_heights.py): 1 m DTM from class-2 points (TIN-filled), 1 m first-return DSM, height = DSM - DTM, each
footprint's height = the 90th percentile of the cells inside it (footprint shrunk 0.5 m). The tiles have no class 6.

Render: the 1 m DTM resampled to a 1 m grid in the model's Lambert projection, each footprint raised to a flat roof
at (median ground inside it + its lidar height), through make_obliques.render() with heights x1. Lighting: the maps'
sun (azimuth 315, altitude 42), on the true 1 m surface (no softening on the flats). Buildings in one warm light
tone; the ground in the 7 am temperature, bilinear from the 333 m cells as in the city close-ups, on the city
close-ups' key. The 333 m cell edges are draped on the ground as faint lines and hidden behind buildings.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_stills as M  # noqa: E402
import make_obliques as Ob  # noqa: E402
import lidar_heights as L  # noqa: E402  (shared helpers only: relation_rings, osm_height, osm_levels)
from make_stills import (INK, INK2, X0, X1, Y0, Y1, G2, D2, T2UTC, FR, PM, mm, cm, plt, Image, map_coordinates,  # noqa: E402
                         gaussian_filter, to_rgb, inch_axes, mst, k_f, xy)
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.transforms import Bbox  # noqa: E402

ROOT = M.ROOT
OUT = Ob.OUT                                             # figures/nest_stills/oblique (make_stills.save writes here)
CACHE = ROOT / "data" / "nest_stills"
RAW = ROOT / "data" / "raw" / "lidar_3dep"
OSM_WAYS = CACHE / "osm" / "buildings.json"
OSM_REL = CACHE / "osm" / "buildings_rel_downtown.json"
NPZ = CACHE / "downtown_lidar.npz"
TABLE = CACHE / "downtown_lidar_buildings.json"
NUMBERS = OUT / "downtown_numbers.json"
LIDAR_PY = ROOT / ".venv_lidar" / "bin" / "python"
CENTRE_LL = (-105.9430, 35.6860)
HALF_GROUND_KM = 1.0
DX = .001                                               # km: 1 m grid in the model projection
SSB = 4                                                  # footprints rasterised at DX / SSB (0.25 m)
BLD = "#e9e3d8"                                          # warm light building tone
NEW_MEDIAN_M = 1.0                                       # lidar median below this: no building there in 2014
VIEW = dict(look_az=32.0, dist=4.6, pitch=31.0, ve=1.0, haze=.04)
LANDMARKS = {  # display label -> (OSM name, OSM element type)
    "State Capitol": ("New Mexico State Capitol", None),
    "Cathedral Basilica": ("The Cathedral Basilica of Saint Francis of Assisi", None),
    "Santa Fe Depot": ("Santa Fe Depot", None),
}

xc0, yc0 = xy(*CENTRE_LL)
H_PROJ = HALF_GROUND_KM * M.MF
REGION = (xc0 - H_PROJ, xc0 + H_PROJ, yc0 - H_PROJ, yc0 + H_PROJ)


def region_lonlat(margin_km=0.0):
    rx0, rx1, ry0, ry1 = REGION
    xs = np.array([rx0, rx1, rx1, rx0, (rx0 + rx1) / 2, (rx0 + rx1) / 2]) + np.array([-1, 1, 1, -1, 0, 0]) * margin_km
    ys = np.array([ry0, ry0, ry1, ry1, ry0, ry1]) + np.array([-1, -1, 1, 1, -1, 1]) * margin_km
    lon, lat = PM(xs * 1e3, ys * 1e3, inverse=True)
    return float(lon.min()), float(lat.min()), float(lon.max()), float(lat.max())


# ---------------------------------------------------------------------------------------------- stage 1: OSM
def fetch_rel():
    """Multipolygon building relations (the State Capitol is one): the building-way cache misses them."""
    if OSM_REL.exists():
        return json.loads(OSM_REL.read_text())
    W, S, E, N = region_lonlat(.15)
    q = f'[out:json][timeout:120];relation["building"]({S},{W},{N},{E});out geom;'
    data = urllib.parse.urlencode({"data": q}).encode()
    req = urllib.request.Request("https://overpass-api.de/api/interpreter", data=data,
                                 headers={"User-Agent": "nest-stills-script/1.0"})
    with urllib.request.urlopen(req, timeout=180) as r:
        js = json.loads(r.read())
    assert "elements" in js
    OSM_REL.write_text(json.dumps(js))
    print("relations", len(js["elements"]), [e.get("tags", {}).get("name") for e in js["elements"]])
    return js


# ---------------------------------------------------------------------------------------------- stage 2: lidar
def run_lidar():
    laz = sorted(str(p) for p in RAW.glob("*.laz"))
    assert len(laz) == 4, laz
    W, S, E, N = region_lonlat(.06)
    cmd = [str(LIDAR_PY), "-I", str(HERE / "lidar_heights.py"), "--laz", *laz, "--osm", str(OSM_WAYS),
           "--osm", str(OSM_REL), "--box", f"{W:.6f}", f"{S:.6f}", f"{E:.6f}", f"{N:.6f}", "--out", str(NPZ),
           "--table", str(TABLE)]
    t0 = time.time()
    subprocess.run(cmd, check=True)
    return round(time.time() - t0, 1)


# ---------------------------------------------------------------------------------------------- geometry
def model_footprints():
    """OSM building ways + relations as rings in the model projection (km): id -> dict(outer=[...], inner=[...])."""
    out = {}
    for f in (OSM_WAYS, OSM_REL):
        for el in json.loads(f.read_text())["elements"]:
            tags = el.get("tags", {})
            if tags.get("building", "no") == "no":     # building=no is an area that is NOT a building
                continue
            if el["type"] == "way" and el.get("geometry"):
                outer, inner = [[(p["lon"], p["lat"]) for p in el["geometry"]]], []
            elif el["type"] == "relation":
                outer, inner = L.relation_rings(el)
            else:
                continue

            def proj(rings):
                res = []
                for r in rings:
                    a = np.asarray(r, float)
                    x, y = PM(a[:, 0], a[:, 1])
                    res.append(np.c_[x / 1e3, y / 1e3])
                return res
            o = proj(outer)
            if not o:
                continue
            allp = np.vstack(o)
            rx0, rx1, ry0, ry1 = REGION
            if allp[:, 0].max() < rx0 - .05 or allp[:, 0].min() > rx1 + .05 or allp[:, 1].max() < ry0 - .05 \
                    or allp[:, 1].min() > ry1 + .05:
                continue
            out[f"{el['type']}/{el['id']}"] = dict(outer=o, inner=proj(inner), tags=tags)
    return out


def lidar_grid():
    """The lidar DTM and height grids, and a sampler from model-projection km to them."""
    d = np.load(NPZ)
    meta = json.loads(str(d["meta"]))
    from pyproj import CRS, Transformer
    tr = Transformer.from_crs("EPSG:4326", CRS.from_wkt(str(d["crs_wkt"])), always_xy=True)
    cell = meta["cell_units"]
    gx0, gy1 = meta["grid_x0"], meta["grid_y1"]

    def sample(arr, X, Y, order=1):
        lon, lat = PM(X * 1e3, Y * 1e3, inverse=True)
        sx, sy = tr.transform(lon, lat)
        fi, fj = (gy1 - sy) / cell - .5, (sx - gx0) / cell - .5
        ny, nx = arr.shape
        assert fi.min() > -1 and fj.min() > -1 and fi.max() < ny and fj.max() < nx, "lidar grid must cover the box"
        return map_coordinates(arr, [fi, fj], order=order, mode="nearest")
    return d, meta, sample


def heightfield():
    """1 m DTM + flat-roofed buildings on the model grid. Returns terrain, DTM, building masks and the per-building
    roof table actually used."""
    d, meta, sample = lidar_grid()
    rx0, rx1, ry0, ry1 = REGION
    pad = .03
    xs = np.arange(rx0 - pad + DX / 2, rx1 + pad, DX)
    ys = np.arange(ry1 + pad - DX / 2, ry0 - pad, -DX)
    XX, YY = np.meshgrid(xs, ys)
    dtm = sample(d["dtm"].astype(float), XX, YY)
    table = {r["id"]: r for r in json.loads(TABLE.read_text())["buildings"]}
    fps = model_footprints()
    # building ids rasterised at 0.25 m (SSB x the 1 m grid), holes cleared; anti-aliased by coverage per 1 m texel
    from PIL import ImageDraw
    from scipy.ndimage import maximum_filter, minimum_filter
    ny, nx = XX.shape
    idimg = Image.new("I", (nx * SSB, ny * SSB), 0)
    dr = ImageDraw.Draw(idimg)
    ex0, ey1 = xs[0] - DX / 2, ys[0] + DX / 2
    sc = SSB / DX
    ids = []
    order = sorted(fps, key=lambda k: -abs(_area(fps[k]["outer"][0])))   # big first, small ones drawn on top
    for k in order:
        fp = fps[k]
        ids.append(k)
        val = len(ids)
        for ring in fp["outer"]:
            dr.polygon(list(zip(((ring[:, 0] - ex0) * sc).tolist(), ((ey1 - ring[:, 1]) * sc).tolist())), fill=val)
        for ring in fp["inner"]:
            dr.polygon(list(zip(((ring[:, 0] - ex0) * sc).tolist(), ((ey1 - ring[:, 1]) * sc).tolist())), fill=0)
    lab4 = np.asarray(idimg, np.int32)
    del idimg
    lab = lab4[SSB // 2::SSB, SSB // 2::SSB]               # the id at each 1 m texel centre
    roof_abs = np.zeros(len(ids) + 1, np.float32)          # flat roof elevation per id (0: not raised)
    is_new = np.zeros(len(ids) + 1, bool)
    used = {}
    for n, k in enumerate(ids, start=1):
        m = lab == n
        if not m.any():
            continue
        r = table.get(k)
        if r is None or r["p90"] is None:
            used[k] = dict(status="no lidar row")
            continue
        if r["p50"] is not None and r["p50"] < NEW_MEDIAN_M:
            is_new[n] = True
            used[k] = dict(status="no building in 2014 lidar", p50=r["p50"], p90=r["p90"])
            continue
        roof_abs[n] = float(np.median(dtm[m])) + r["p90"]
        used[k] = dict(status="raised", p90=r["p90"], roof_m=round(float(roof_abs[n]), 2))

    def block_mean(a):
        return a.reshape(ny, SSB, nx, SSB).mean(axis=(1, 3))
    up = (roof_abs > 0)[lab4]
    cov = block_mean(up.astype(np.float32))
    roof = block_mean(np.where(up, roof_abs[lab4], 0).astype(np.float32)) / np.maximum(cov, 1e-6)
    new_cov = block_mean(is_new[lab4].astype(np.float32))
    del lab4, up
    z = np.where(cov > 0, np.maximum(dtm, (1 - cov) * dtm + cov * roof), dtm)
    raised = cov > 0
    terr = Ob.Terrain("downtown 1 m", z, xs, ys, DX)
    # light: crisp everywhere (w = 1), except within 2 m of walls, where the normal comes from the surface smoothed by
    # 1 m, so a wall on a diagonal takes its true orientation instead of alternating staircase facets
    edge = (maximum_filter(cov, 5) > 0) & (minimum_filter(cov, 5) < 1)
    terr.zsoft = gaussian_filter(z, 1.0)
    terr.w = np.where(edge, 0.0, 1.0)
    terr.cov, terr.new_cov = cov, new_cov
    return terr, dtm, raised, new_cov > 0, used, fps, meta


KEY_BH = 1.17
KEY_X, KEY_LEN = 6.9, 3.4


def key_band(fig, W, top_in, scale, note, vec, label_ink=True):
    """The key with no headline (as in make_anim): unit beside the bar, ticks, a small note under them, north arrow."""
    bh = KEY_BH
    kax = inch_axes(fig, 0, top_in - bh, W - 1.25, bh)
    ky = bh - .5
    M.key_bar(kax, scale, KEY_X, ky, KEY_LEN, .15, 1.0, False, base=np.array(to_rgb(M.LAND_HI)), label_ink=label_ink)
    kax.text(KEY_X - .1, ky + .075, "°F", ha="right", va="center", color=INK2, fontproperties=mm.font(13.8))
    kax.text(KEY_X, ky - .36, note, ha="left", va="top", color=INK2, fontproperties=mm.font(12.0))
    nax = inch_axes(fig, W - 1.15, top_in - bh, 1.15, bh)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, bh / 2 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .12), by0 - vec[1] * (L + .12), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    return kax, bh


def _area(ring):
    x, y = ring[:, 0], ring[:, 1]
    return .5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))


def dilate(m, r=1):
    from scipy.ndimage import binary_dilation
    return binary_dilation(m, iterations=r)


# ---------------------------------------------------------------------------------------------- draping on the ground
def ground_runs(cam, dpx, g, step, dtm_sampler, lift_m=.6):
    """Visible runs of a polyline laid on the GROUND (the DTM), so buildings in front hide it."""
    rx0, rx1, ry0, ry1 = cam["region"]
    g = Ob.densify(np.asarray(g, float), step)
    ins = (g[:, 0] >= rx0) & (g[:, 0] <= rx1) & (g[:, 1] >= ry0) & (g[:, 1] <= ry1)
    zz = (dtm_sampler(g[:, 0], g[:, 1]) + lift_m) / 1e3 * cam["ve"]
    u, v, dep = Ob.to_screen(cam, g[:, 0], g[:, 1], zz)
    ok = ins & Ob.visible(cam, dpx, u, v, dep, rel=.0008, absol=.004)
    runs, cur = [], []
    for k in range(len(g)):
        if ok[k]:
            cur.append((u[k] / cam["ss"], v[k] / cam["ss"]))
        elif cur:
            if len(cur) > 1:
                runs.append(np.array(cur))
            cur = []
    if len(cur) > 1:
        runs.append(np.array(cur))
    return [r for r in runs if np.hypot(*np.diff(r, axis=0).T).sum() > 4]


def cell_edges():
    """Edges of the 333 m cells that cross the box, in model km."""
    rx0, rx1, ry0, ry1 = REGION
    ex = G2.x0 + (np.arange(G2.shape[1] + 1) - .5) * G2.dx
    ey = G2.y0 + (np.arange(G2.shape[0] + 1) - .5) * G2.dx
    vx = ex[(ex > rx0) & (ex < rx1)]
    vy = ey[(ey > ry0) & (ey < ry1)]
    lines = [np.array([[x, ry0], [x, ry1]]) for x in vx] + [np.array([[rx0, y], [rx1, y]]) for y in vy]
    cols = np.searchsorted(ex, [rx0, rx1])
    rows = np.searchsorted(ey, [ry0, ry1])
    return lines, dict(edges_x=len(vx), edges_y=len(vy), cells_across=round((rx1 - rx0) / G2.dx, 2),
                       cells_touched=[int(cols[1] - cols[0]), int(rows[1] - rows[0])])


# ---------------------------------------------------------------------------------------------- stage 3: render
def city_scale_nws(t):
    """NWS NDFD temperature classes (make_stills.temp_scale kind "nws") over the same cells as city_scale."""
    rx0, rx1, ry0, ry1 = Ob.CITY_REGION
    XC, YC = np.meshgrid(M.XC2, M.YC2)
    m = (XC >= rx0 - G2.dx) & (XC <= rx1 + G2.dx) & (YC >= ry0 - G2.dx) & (YC <= ry1 + G2.dx)
    return M.temp_scale([t[m]], "nws")


def city_scale(t):
    """The city close-ups' key: fitted to the 333 m cells within one cell of make_obliques.CITY_REGION."""
    rx0, rx1, ry0, ry1 = Ob.CITY_REGION
    XC, YC = np.meshgrid(M.XC2, M.YC2)
    m = (XC >= rx0 - G2.dx) & (XC <= rx1 + G2.dx) & (YC >= ry0 - G2.dx) & (YC <= ry1 + G2.dx)
    s = M.temp_scale([t[m]])
    s.step = 2 if s.hi - s.lo <= 16 else 5
    return s


def render_figure(rnd, strict, view=None, stem="downtown_lidar", nws=False):
    t0 = time.time()
    view = dict(VIEW if view is None else view)
    terr, dtm, raised, flat_new, used, fps, meta = heightfield()
    t_geom = time.time() - t0
    i = FR["cold"]
    t = k_f(D2["T2"][i])
    scale = city_scale_nws(t) if nws else city_scale(t)
    T = Ob.field_on(terr, t)
    rgb = scale.rgb(T)
    # streets (OSM) as faint ink on the ground; buildings in one light tone (the wall texels too)
    Lyr = Ob.osm_layers()
    streets = Ob.raster(terr, lines=[g for _, g in Lyr["streets"]] + [g for _, g in Lyr["roads_major"]], width_m=7,
                        ss=2)
    from scipy.ndimage import maximum_filter
    bcol = maximum_filter(terr.cov, 3)                    # building tone on the roof and on the wall texels
    streets = streets * (1 - bcol)
    layers = [(streets, INK, .2), (terr.new_cov, BLD, .55), (bcol, BLD, 1.0)]
    zmin = float(np.percentile(dtm, .1))
    v = dict(view, region=REGION, floor_m=zmin - 22.0)
    img2, dpx, cam = Ob.render(terr, rgb, v, layers=layers, ss=2, width=2400)
    t_render = time.time() - t0 - t_geom
    im = Ob.downsample(img2, 2)
    vec = Ob.north_vector(cam)
    W = Ob.DESK_W
    note = (f"NWS colours · {mst(T2UTC[i]).split(',')[0]} Sun · true heights · dashes: model cells" if nws else
            f"{mst(T2UTC[i])} · true heights · dashes: 333 m model cells")
    hh = W * im.shape[0] / im.shape[1]
    bh_est = KEY_BH
    H = bh_est + .1 + hh
    fig = plt.figure(figsize=(W, H), dpi=Ob.DPI)
    kax, bh = key_band(fig, W, H, scale, note, vec, label_ink=not nws)
    ax, _ = Ob.image_axes(fig, im, H - bh - .1 - hh, W)
    # 333 m cell edges, on the ground, hidden behind buildings
    from scipy.ndimage import map_coordinates as mc
    xs, ys = terr.xs, terr.ys

    def dtm_at(x, y):
        return mc(dtm, [(ys[0] - y) / DX, (x - xs[0]) / DX], order=1, mode="nearest")
    lines, cinfo = cell_edges()
    segs = []
    for ln in lines:
        segs += ground_runs(cam, dpx, ln, .004, dtm_at)
    ax.add_collection(LineCollection(segs, colors=[(*to_rgb(INK), .6)], linewidths=1.1, linestyles=[(0, (5, 3))],
                                     zorder=6))   # dashed: not to be read as streets
    # labels: the Plaza (OSM 'The Santa Fe Plaza') and landmarks by their OSM names, at roof height
    pts = [("Plaza", *M.PLACES["Santa Fe"]["xy"], "city")]
    found = {}
    for disp, (oname, _) in LANDMARKS.items():
        hit = [(k, f) for k, f in fps.items() if f["tags"].get("name") == oname]
        if not hit:
            found[disp] = None
            continue
        k, f = max(hit, key=lambda kv: abs(_area(kv[1]["outer"][0])))
        ring = f["outer"][0]
        import shapely
        poly = shapely.Polygon(ring)
        p = poly.representative_point() if not poly.is_valid else poly.point_on_surface()
        pts.append((disp, float(p.x), float(p.y), "town"))
        found[disp] = dict(osm_id=k, osm_name=oname, xy=[round(float(p.x), 4), round(float(p.y), 4)],
                           lidar=used.get(k))
    shown, hidden, missed = Ob.draw_places(ax, cam, dpx, pts)
    sb = Ob.scale_bar_3d(ax, cam, .5)
    qa = M.save(fig, stem, rnd, strict, Ob.DPI)
    T_in = T[(terr.grid()[0] >= REGION[0]) & (terr.grid()[0] <= REGION[1]) & (terr.grid()[1] >= REGION[2])
             & (terr.grid()[1] <= REGION[3])]
    info = dict(view=v, scale_f=[scale.lo, scale.hi], frame=mst(T2UTC[i]), cells=cinfo, labels=dict(
        shown=shown, hidden=hidden, missed=missed, landmarks=found), scale_bar=sb,
        north_screen_vector=[round(float(c), 3) for c in vec], qa=qa,
        temp_in_box_f=[round(float(T_in.min()), 2), round(float(T_in.max()), 2)],
        buildings_raised=sum(1 for u in used.values() if u["status"] == "raised"),
        buildings_flat_not_in_2014=sum(1 for u in used.values() if u["status"] == "no building in 2014 lidar"),
        buildings_no_row=sum(1 for u in used.values() if u["status"] == "no lidar row"),
        seconds=dict(heightfield=round(t_geom, 1), render=round(t_render, 1), total=round(time.time() - t0, 1)),
        depth_steps=cam["K"])
    return info


# ---------------------------------------------------------------------------------------------- agreement
def agreement():
    """Lidar footprint heights against OSM `height` and `building:levels` (x 3 m) for footprints inside the box."""
    tab = json.loads(TABLE.read_text())
    meta, rows = tab["meta"], tab["buildings"]
    fps = model_footprints()
    rx0, rx1, ry0, ry1 = REGION
    import shapely

    def inside(k):
        f = fps.get(k)
        if f is None:
            return False
        c = shapely.Polygon(f["outer"][0]).centroid
        return rx0 <= c.x <= rx1 and ry0 <= c.y <= ry1
    rows = [r for r in rows if inside(r["id"])]
    p90 = np.array([r["p90"] for r in rows if r["p90"] is not None])
    new = [r for r in rows if r["p50"] is not None and r["p50"] < NEW_MEDIAN_M]
    no_pts = [r for r in rows if r["first_returns"] == 0]
    built = [r for r in rows if r["p50"] is not None and r["p50"] >= NEW_MEDIAN_M]

    def comp(key, f, sub):
        pr = [(r["p90"], f(r[key]), r["p90_single"]) for r in sub if r[key] is not None and r["p90"] is not None]
        if not pr:
            return dict(n=0)
        a = np.array([p[0] for p in pr]); b = np.array([p[1] for p in pr])
        s = np.array([np.nan if p[2] is None else p[2] for p in pr])
        d = a - b
        ok = np.isfinite(s)
        return dict(n=len(pr), bias_m=round(float(d.mean()), 2), median_diff_m=round(float(np.median(d)), 2),
                    mae_m=round(float(np.abs(d).mean()), 2), r=round(float(np.corrcoef(a, b)[0, 1]), 3),
                    within_2m=int((np.abs(d) <= 2).sum()), within_3m=int((np.abs(d) <= 3).sum()),
                    single_return_mae_m=round(float(np.abs(s[ok] - b[ok]).mean()), 2), n_single=int(ok.sum()),
                    pairs=[[round(float(x), 2), round(float(y), 2)] for x, y in zip(a, b)])
    res = dict(
        box_ground_km=[2 * HALF_GROUND_KM, 2 * HALF_GROUND_KM], centre=CENTRE_LL,
        lidar=dict(dataset="USGS Lidar Point Cloud Santa_Fe_County_QL2_Lidar",
                   flown_sciencebase="2014-03-12 to 2014-08-11", published_tnm="2023-05-03",
                   gps_dates_in_tiles=sorted({(d[1], d[2]) for d in meta["flight_dates_from_gps"]}),
                   classes=meta["classes_in_box"], class6=meta["class6_present"], points=meta["points_in_box"],
                   pts_per_m2=round(meta["points_in_box"] / meta["area_m2"], 2),
                   first_returns_per_m2=round(meta["first_returns_kept"] / meta["area_m2"], 2),
                   ground_cells_with_points=meta["ground_cells_with_points"],
                   first_return_cells_with_points=meta["first_return_cells_with_points"], crs=meta["crs_name"]),
        footprints_in_box=len(rows),
        with_osm_height=sum(r["osm_height"] is not None for r in rows),
        with_osm_levels=sum(r["osm_levels"] is not None for r in rows),
        no_lidar_points=len(no_pts), no_lidar_points_ids=[r["id"] for r in no_pts],
        no_building_in_2014=len(new), no_building_in_2014_named=sorted({r["name"] for r in new if r["name"]}),
        p90_m=dict(p5=round(float(np.percentile(p90, 5)), 2), p25=round(float(np.percentile(p90, 25)), 2),
                   median=round(float(np.median(p90)), 2), p75=round(float(np.percentile(p90, 75)), 2),
                   p95=round(float(np.percentile(p90, 95)), 2), max=round(float(p90.max()), 2)),
        p90_built_m=dict(n=len(built), median=round(float(np.median([r["p90"] for r in built])), 2),
                         p95=round(float(np.percentile([r["p90"] for r in built], 95)), 2)),
        hist_built_m={f"{a}-{b}": int(sum(a <= r["p90"] < b for r in built)) for a, b in
                      ((0, 3), (3, 6), (6, 9), (9, 12), (12, 15), (15, 20), (20, 30), (30, 100))},
        tallest=[dict(name=r["name"], id=r["id"], p90=r["p90"], p99=r["p99"]) for r in
                 sorted(built, key=lambda r: -r["p90"])[:8]],
        single_vs_cells=dict(n=sum(r["p90_single"] is not None for r in built),
                             differ_gt_2m=sum(r["p90_single"] is not None and abs(r["p90"] - r["p90_single"]) > 2
                                              for r in built),
                             cells_higher_gt_2m=sum(r["p90_single"] is not None and r["p90"] - r["p90_single"] > 2
                                                    for r in built)),
        vs_osm_height=comp("osm_height", lambda v: v, built),
        vs_osm_levels_x3m=comp("osm_levels", lambda v: 3.0 * v, built),
        vs_osm_height_including_not_built=comp("osm_height", lambda v: v, rows),
    )
    return res


def agreement_plot(res, rnd, strict):
    """Two panels: lidar height against OSM height, and against OSM levels x 3 m (built footprints in the box)."""
    W = Ob.DESK_W
    fig = plt.figure(figsize=(W, 5.4), dpi=Ob.DPI)
    specs = [("vs_osm_height", "OSM height (m)"), ("vs_osm_levels_x3m", "OSM levels × 3 m")]
    lim = 0
    for key, _ in specs:
        if res[key]["n"]:
            pr = np.array(res[key]["pairs"])
            lim = max(lim, pr.max())
    lim = float(np.ceil(lim / 5) * 5)
    col = matplotlib_viridis(.3)
    for n, (key, xl) in enumerate(specs):
        ax = fig.add_axes([.07 + n * .5, .17, .38, .7])
        r = res[key]
        pr = np.array(r["pairs"]) if r["n"] else np.zeros((0, 2))
        ax.plot([0, lim], [0, lim], color="#c9c6bf", lw=1.2, zorder=1)
        jit = (np.random.default_rng(3).uniform(-.25, .25, len(pr)) if key == "vs_osm_levels_x3m" else 0)
        ax.scatter(pr[:, 1] + jit, pr[:, 0], s=18, color=col, alpha=.55, lw=0, zorder=2)
        ax.set_xlim(0, lim); ax.set_ylim(0, lim)
        ax.set_xticks(np.arange(5, lim + .1, 5))          # no 0 on x: it would sit on the y axis's 0
        ax.set_yticks(np.arange(0, lim + .1, 5))
        ax.set_aspect("equal")
        for s in ax.spines.values():
            s.set_visible(False)
        ax.tick_params(length=0, labelsize=13, colors=INK2)
        ax.grid(color="#eceae5", lw=.8)
        ax.set_axisbelow(True)
        ax.set_xlabel(xl, fontproperties=mm.font(14), color=INK2)
        if n == 0:
            ax.set_ylabel("Lidar height (m)", fontproperties=mm.font(14), color=INK2)
        for lab in ax.get_xticklabels() + ax.get_yticklabels():
            lab.set_fontproperties(mm.font(13))
        bias = M.minus(format(r["bias_m"], "+.1f"))
        ax.text(0, lim * 1.04, f"{r['n']} buildings · lidar − OSM {bias} m",
                ha="left", va="bottom", color=INK, fontproperties=mm.font(15, "SemiBold"))
    qa = M.save(fig, "downtown_lidar_vs_osm", rnd, strict, Ob.DPI)
    return qa


def matplotlib_viridis(v):
    return M.VIRIDIS(v)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-osm", action="store_true")
    ap.add_argument("--lidar", action="store_true")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--agreement", action="store_true")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--view", default="", help="JSON overrides of VIEW, for camera tests")
    ap.add_argument("--stem", default="downtown_lidar")
    ap.add_argument("--nws", action="store_true", help="NWS NDFD temperature classes (stem gets _nws)")
    a = ap.parse_args()
    M.fs.configure(18)
    nums = json.loads(NUMBERS.read_text()) if NUMBERS.exists() else {}
    nums["region_km"] = [round(v, 4) for v in REGION]
    nums["region_lonlat"] = [round(v, 5) for v in region_lonlat()]
    if a.fetch_osm:
        js = fetch_rel()
        nums["osm_relations"] = [dict(id=e["id"], name=e.get("tags", {}).get("name")) for e in js["elements"]]
    if a.lidar:
        nums["lidar_seconds"] = run_lidar()
    if a.render:
        view = dict(VIEW, **json.loads(a.view)) if a.view else None
        stem = a.stem + ("_nws" if a.nws else "")
        info = render_figure(a.round, a.strict, view, stem, nws=a.nws)
        nums.setdefault("render", {})[stem] = info
        print(json.dumps(info, indent=1, default=str))
    if a.agreement:
        res = agreement()
        res["plot_qa"] = agreement_plot(res, a.round, a.strict)
        nums["agreement"] = res
        print(json.dumps({k: v for k, v in res.items() if k not in ("vs_osm_height", "vs_osm_levels_x3m",
                                                                     "vs_osm_height_including_not_built")},
                         indent=1, default=str))
        for k in ("vs_osm_height", "vs_osm_levels_x3m", "vs_osm_height_including_not_built"):
            print(k, {kk: vv for kk, vv in res[k].items() if kk != "pairs"})
    NUMBERS.write_text(json.dumps(nums, indent=1, default=str, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
