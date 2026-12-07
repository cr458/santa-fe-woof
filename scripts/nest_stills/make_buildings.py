"""City views with lidar buildings: (a) the 24 Oct 2026 tornado neighbourhood, (b) the central city.

    PY=/home/christopherren/sw_rain_2026/.venv/bin/python
    $PY -I scripts/nest_stills/make_buildings.py --fetch-osm             # building relations for the city box
    $PY -I scripts/nest_stills/make_buildings.py --lidar tornado|city     # lidar_heights.py --mode grid (.venv_lidar)
    $PY -I scripts/nest_stills/make_buildings.py --render tornado|city [--round N] [--strict]
    $PY -I scripts/nest_stills/make_buildings.py --render city --field storm   # city_buildings_storm(_nws)

Built on make_downtown.py (height field from the lidar DTM and OSM footprints at their lidar heights, flat roofs,
anti-aliased walls, make_obliques.render(), the key band, 333 m cells draped on the ground). Each view is drawn in NWS
colours first (`_nws`), then in house colours.

(a) tornado_buildings: the surveyed path, 35.6339 N 105.9786 W to 35.6552 N 105.9758 W, about 100 yd wide, moving
    north along Rancho Siringo Road and Camino Chueco into midtown by the former College of Santa Fe. Ground: the
    WOOF 333 m reflectivity at the lowest model level (REFL_10CM) at 7 pm MDT Sat 24 Oct 2026 (01 UTC 25 Oct), from
    the run started at 5 pm MDT (pilot/tornado/tor23, read only). NWS: the NWS radar (RIDGE) reflectivity colours
    (scripts/tornado/nws_reflectivity.py); house: the blue water ramp. Below 5 dBZ the ground stays uncoloured.
(b) city_buildings: about 5.9 x 5.9 km of the central city, Plaza to Siringo Road, ground coloured by the 7 am MST
    Sun 6 Dec 333 m 2 m temperature (NWS NDFD classes; house: the city close-ups' viridis key).
    With --field storm (city_buildings_storm): the same city box with the ground coloured by the 24 Oct storm's
    7 pm MDT lowest-level reflectivity, as in (a), and the north half of the surveyed path drawn.
"""
from __future__ import annotations

import argparse
import glob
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
sys.path.insert(0, str(HERE.parent / "tornado"))
import make_downtown as D  # noqa: E402
import nws_reflectivity as NR  # noqa: E402
from make_downtown import M, Ob, INK, INK2, G2, D2, T2UTC, FR, PM, mm, cm, plt, to_rgb, mst, k_f, xy  # noqa: E402
from matplotlib.collections import LineCollection  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, ListedColormap  # noqa: E402

ROOT = D.ROOT
OUT = D.OUT
CACHE = D.CACHE
OSM_REL_CITY = CACHE / "osm" / "buildings_rel_city.json"
TOR_FILE = sorted(glob.glob(str(ROOT / "pilot" / "tornado" / "tor23" / "full__*wrfout_d02_2026-10-25_01_00_00.nc")))
PATH_LL = ((-105.9786, 35.6339), (-105.9758, 35.6552))       # surveyed start and end (lon, lat)
PATH_WIDTH_M = 91.44                                          # about 100 yd
WATER_RAMP = ["#e9f2fa", "#bcd7ec", "#6aa6d6", "#2b6cb0", "#0d3260"]

SCENES = {
    "tornado": dict(box=(-105.9822, 35.6315, -105.9662, 35.6615), dx=.001, ssb=4,
                    tiles=["pc17201685", "pc17201690", "pc17201695"],
                    view=dict(look_az=70.0, dist=6.0, pitch=30.0, ve=1.0, haze=.04)),
    "city": dict(box=(-105.998, 35.6455, -105.932, 35.6985), dx=.002, ssb=2,
                 tiles=[f"pc{c}{r}" for c in (1715, 1720, 1725, 1730) for r in (1690, 1695, 1700, 1705)],
                 view=dict(look_az=38.0, dist=10.0, pitch=28.0, ve=1.0, haze=.05)),
}


def region_of(box):
    W, S, E, N = box
    xs, ys = [], []
    for lo, la in ((W, S), (E, S), (E, N), (W, N)):
        x, y = xy(lo, la)
        xs.append(x)
        ys.append(y)
    return (max(xs[0], xs[3]), min(xs[1], xs[2]), max(ys[0], ys[1]), min(ys[2], ys[3]))  # inside the lon/lat box


def use_scene(name):
    sc = SCENES[name]
    D.REGION = region_of(sc["box"])
    D.NPZ = CACHE / f"{name}_lidar.npz"
    D.TABLE = CACHE / f"{name}_lidar_buildings.json"
    D.DX, D.SSB = sc["dx"], sc["ssb"]
    D.OSM_REL = OSM_REL_CITY
    return sc


# ---------------------------------------------------------------------------------------------- stages
def fetch_rel():
    if OSM_REL_CITY.exists():
        return json.loads(OSM_REL_CITY.read_text())
    W, S, E, N = -106.000, 35.628, -105.930, 35.700
    q = f'[out:json][timeout:180];relation["building"]({S},{W},{N},{E});out geom;'
    req = urllib.request.Request("https://overpass-api.de/api/interpreter",
                                 data=urllib.parse.urlencode({"data": q}).encode(),
                                 headers={"User-Agent": "nest-stills-script/1.0"})
    with urllib.request.urlopen(req, timeout=240) as r:
        js = json.loads(r.read())
    assert "elements" in js
    OSM_REL_CITY.write_text(json.dumps(js))
    print("relations", len(js["elements"]))
    return js


def run_lidar(name):
    sc = use_scene(name)
    laz = [str(D.RAW / f"USGS_LPC_Santa_Fe_County_QL2_Lidar_{t}.laz") for t in sc["tiles"]]
    for f in laz:
        assert Path(f).exists(), f
    W, S, E, N = sc["box"]
    pad = .0008
    cmd = [str(D.LIDAR_PY), "-I", str(HERE / "lidar_heights.py"), "--mode", "grid", "--cell", f"{sc['dx'] * 1e3:g}",
           "--laz", *laz, "--osm", str(D.OSM_WAYS), "--osm", str(OSM_REL_CITY),
           "--box", f"{W - pad:.6f}", f"{S - pad:.6f}", f"{E + pad:.6f}", f"{N + pad:.6f}",
           "--out", str(D.NPZ), "--table", str(D.TABLE)]
    t0 = time.time()
    subprocess.run(cmd, check=True)
    return round(time.time() - t0, 1)


# ---------------------------------------------------------------------------------------------- ground fields
def tornado_field():
    """REFL_10CM at the lowest model level, 7 pm MDT 24 Oct (01 UTC 25 Oct); the run's 333 m grid is checked to be
    the same grid as nest_b's (same projection and cells), so make_stills.G2 samples it."""
    import netCDF4
    assert len(TOR_FILE) == 1, TOR_FILE
    ds = netCDF4.Dataset(TOR_FILE[0], "r")
    times = [t.tobytes().decode() for t in ds["Times"][:]]
    assert times == ["2026-10-25_01:00:00"], times
    lat, lon = np.asarray(ds["XLAT"][0], float), np.asarray(ds["XLONG"][0], float)
    assert np.abs(lat - D2["XLAT"][0]).max() < 1e-4 and np.abs(lon - D2["XLONG"][0]).max() < 1e-4, "grids differ"
    refl = np.asarray(ds["REFL_10CM"][0, 0], float)
    info = dict(file=Path(TOR_FILE[0]).name, valid="7 pm MDT Sat 24 Oct 2026 (01 UTC 25 Oct)",
                start=ds.getncattr("SIMULATION_START_DATE"), lowest_level_refl_dbz=[round(float(refl.min()), 1),
                                                                                    round(float(refl.max()), 1)])
    ds.close()
    return refl, info


def refl_scale(kind):
    s = M.Scale("viridis", 5.0, 60.0, 10, "dBZ")
    if kind == "nws":
        cols = NR.NWS_DBZ_HEX[int(s.lo) - NR.D_LO:int(s.hi) - NR.D_LO]   # 1 dBZ bins, 5-60 dBZ
        s.cmap = ListedColormap(cols, name="nws_dbz")
    else:
        s.cmap = LinearSegmentedColormap.from_list("water", WATER_RAMP)
    return s


def colours(scale, v, floor=None):
    rgb = scale.rgb(v)
    if floor is not None:                                 # below the floor the ground keeps the land tone
        rgb = np.where((v < floor)[..., None], np.array(to_rgb(M.LAND_HI)), rgb)
    return rgb


# ---------------------------------------------------------------------------------------------- drawing helpers
def path_corridor():
    (lo0, la0), (lo1, la1) = PATH_LL
    p0, p1 = np.array(xy(lo0, la0)), np.array(xy(lo1, la1))
    d = (p1 - p0) / np.hypot(*(p1 - p0))
    nrm = np.array([-d[1], d[0]])
    half = PATH_WIDTH_M / 2 / 1e3 * M.MF                  # ground metres -> projection km
    poly = np.array([p0 + nrm * half, p1 + nrm * half, p1 - nrm * half, p0 - nrm * half])
    return poly, p0, p1


def street_labels(ax, cam, dpx, dtm_at, names, avoid):
    """OSM street names at the middle of each street's visible part, on the ground."""
    L = Ob.osm_layers()
    placed = []
    for disp, osm_name in names:
        runs = []
        for t, g in L["streets"] + L["roads_major"]:
            if t.get("name") == osm_name:
                runs += D.ground_runs(cam, dpx, g, .005, dtm_at)
        if not runs:
            continue
        P = np.vstack(runs)
        med = np.median(P, axis=0)
        for k in np.argsort(np.hypot(*(P - med).T))[::7][:40]:
            t = cm.place_label(ax, disp, *P[k], mm.font(12.0), INK2, halo_fx=mm.halo(2.8),
                               offsets=[(0, 0, "center", "center")], avoid=avoid)
            if t is not None:
                placed.append(disp)
                break
    return placed


# ---------------------------------------------------------------------------------------------- render
def render_scene(name, kind, rnd, strict, field_name="auto"):
    sc = use_scene(name)
    storm = name == "tornado" or field_name == "storm"
    t0 = time.time()
    terr, dtm, raised, flat_new, used, fps, meta = D.heightfield()
    t_geom = time.time() - t0
    if storm:
        field, finfo = tornado_field()
        scale = refl_scale(kind)
        floor = 5.0
        when = "7 pm MDT, Sat 24 Oct"
        unit = "dBZ"
        if name == "tornado":
            note = ("NWS colours · 7 pm MDT Sat 24 Oct · lowest level · heights ×1" if kind == "nws" else
                    "7 pm MDT Sat 24 Oct · lowest model level · heights ×1")
        else:
            note = ("NWS colours · 7 pm MDT Sat 24 Oct · dashes: model cells" if kind == "nws" else
                    "7 pm MDT Sat 24 Oct · lowest level · dashes: 333 m cells")
        key_ink = False
    else:
        i = FR["cold"]
        field = k_f(D2["T2"][i])
        scale = D.city_scale_nws(field) if kind == "nws" else D.city_scale(field)
        finfo = dict(frame=mst(T2UTC[i]))
        floor = None
        when = mst(T2UTC[i])
        unit = "°F"
        note = (f"NWS colours · {when.split(',')[0]} Sun · true heights · dashes: model cells" if kind == "nws" else
                f"{when} · true heights · dashes: 333 m cells")
        key_ink = kind != "nws"
    T = Ob.field_on(terr, field)
    rgb = colours(scale, T, floor)
    Lyr = Ob.osm_layers()
    from scipy.ndimage import maximum_filter
    bcol = maximum_filter(terr.cov, 3)
    streets = Ob.raster(terr, lines=[g for _, g in Lyr["streets"]] + [g for _, g in Lyr["roads_major"]],
                        width_m=7 if D.DX <= .001 else 9, ss=2)
    streets = streets * (1 - bcol)
    layers = [(streets, INK, .2)]
    corridor = None
    if storm:
        corridor, p0, p1 = path_corridor()
        cov = Ob.raster(terr, polys=[corridor], ss=3)
        layers.append((cov * (1 - bcol), INK, .22))
    layers += [(terr.new_cov, D.BLD, .55), (bcol, D.BLD, 1.0)]
    zmin = float(np.percentile(dtm, .1))
    v = dict(sc["view"], region=D.REGION, floor_m=zmin - (22.0 if name == "tornado" else 45.0))
    img2, dpx, cam = Ob.render(terr, rgb, v, layers=layers, ss=2, width=2400)
    t_render = time.time() - t0 - t_geom
    im = Ob.downsample(img2, 2)
    vec = Ob.north_vector(cam)
    W = Ob.DESK_W
    hh = W * im.shape[0] / im.shape[1]
    H = D.KEY_BH + .1 + hh
    fig = plt.figure(figsize=(W, H), dpi=Ob.DPI)
    sc_kw = dict(label_ink=key_ink)
    kax, bh = key_band(fig, W, H, scale, note, vec, unit, **sc_kw)
    ax, _ = Ob.image_axes(fig, im, H - bh - .1 - hh, W)
    from scipy.ndimage import map_coordinates as mc
    xs, ys = terr.xs, terr.ys

    def dtm_at(x, y):
        return mc(dtm, [(ys[0] - y) / D.DX, (x - xs[0]) / D.DX], order=1, mode="nearest")
    lines, cinfo = D.cell_edges()
    segs = []
    for ln in lines:
        segs += D.ground_runs(cam, dpx, ln, .004 if name == "tornado" else .008, dtm_at)
    dash_alpha, dash_lw = (.55, 1.0) if name == "tornado" else (.3, .7)   # 18 x 18 cells in the city: lighter
    ax.add_collection(LineCollection(segs, colors=[(*to_rgb(INK), dash_alpha)], linewidths=dash_lw,
                                     linestyles=[(0, (5, 3))], zorder=6))
    pinfo = {}
    if storm:
        edge = []
        for a_, b_ in ((corridor[0], corridor[1]), (corridor[3], corridor[2])):
            edge += D.ground_runs(cam, dpx, np.array([a_, b_]), .003, dtm_at, lift_m=1.0)
        ax.add_collection(LineCollection(edge, colors=[(*to_rgb(INK), .9)], linewidths=1.6, zorder=8))
        pinfo["path_runs"] = len(edge)
    if name == "tornado":
        # the theatre (OSM name) on the left of its marker, clear of the corridor's north end
        tx_, ty_ = xy(-105.9780, 35.6591)
        tu, tv, tdep = Ob.to_screen(cam, tx_, ty_, Ob.surface_z(cam, tx_, ty_))
        shown, hidden, missed = [], [], []
        if Ob.visible(cam, dpx, tu, tv, tdep, rel=.006, absol=.08)[0]:
            ax.plot([tu[0] / cam["ss"]], [tv[0] / cam["ss"]], marker="o", ms=4.4 * .9 + 1.2, color=INK, mec="white",
                    mew=1.0, ls="none", zorder=19)
            fig.canvas.draw()
            t_ = cm.place_label(ax, "Greer Garson Theatre", tu[0] / cam["ss"], tv[0] / cam["ss"], mm.font(13.6), INK,
                                halo_fx=mm.halo(3.2), offsets=[(-9, 0, "right", "center"), (0, 10, "center", "bottom"),
                                                               (9, 0, "left", "center")])
            (shown if t_ is not None else missed).append("Greer Garson Theatre")
        else:
            hidden.append("Greer Garson Theatre")
        # the path label beside the middle of the corridor, on the ground
        mid = p0 + .42 * (p1 - p0)
        u, v_, dep = Ob.to_screen(cam, mid[0], mid[1], (dtm_at(np.array([mid[0]]), np.array([mid[1]])) + 2) / 1e3)
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        tx = cm.place_label(ax, "Tornado path", u[0] / cam["ss"], v_[0] / cam["ss"], mm.font(14.0, "SemiBold"), INK,
                            halo_fx=mm.halo(3.2), offsets=[(0, -16, "center", "top"), (0, 16, "center", "bottom"),
                                                           (14, -12, "left", "top")],
                            avoid=[t.get_window_extent(r) for t in ax.texts])
        pinfo["path_label"] = tx is not None
        fig.canvas.draw()
        avoid = [t.get_window_extent(r) for t in ax.texts]
        pinfo["streets"] = street_labels(ax, cam, dpx, dtm_at, [("Rancho Siringo Rd", "Rancho Siringo Road"),
                                                                  ("Camino Chueco", "Camino Chueco"),
                                                                  ("Siringo Rd", "Siringo Road"),
                                                                  ("Rodeo Rd", "Rodeo Road")], avoid)
        sb = Ob.scale_bar_3d(ax, cam, .5)
    else:
        pts = [("Plaza", *M.PLACES["Santa Fe"]["xy"], "city")]
        for disp, oname in (("State Capitol", "New Mexico State Capitol"), ("Santa Fe Depot", "Santa Fe Depot")):
            hit = [f for f in fps.values() if f["tags"].get("name") == oname]
            if hit:
                import shapely
                p = shapely.Polygon(max(hit, key=lambda f: abs(D._area(f["outer"][0])))["outer"][0]).point_on_surface()
                pts.append((disp, float(p.x), float(p.y), "town"))
        shown, hidden, missed = Ob.draw_places(ax, cam, dpx, pts)
        fig.canvas.draw()
        r = fig.canvas.get_renderer()
        avoid = [t.get_window_extent(r) for t in ax.texts]
        pinfo["roads"] = Ob.road_labels(ax, cam, dpx, ["Cerrillos Rd", "St Francis Dr", "St Michael's Dr"], avoid)
        fig.canvas.draw()
        avoid = [t.get_window_extent(r) for t in ax.texts]
        pinfo["streets"] = street_labels(ax, cam, dpx, dtm_at, [("Siringo Rd", "Siringo Road")], avoid)
        if storm:                                          # the path's north half is inside the city box
            east = corridor[3] - corridor[0]                      # p0 - nrm*half minus p0 + nrm*half: points east
            mid = p0 + .7 * (p1 - p0) + east * 1.5                  # just east of the path's east edge
            u, v_, dep = Ob.to_screen(cam, mid[0], mid[1], (dtm_at(np.array([mid[0]]), np.array([mid[1]])) + 2) / 1e3)
            fig.canvas.draw()
            avoid = [t.get_window_extent(r) for t in ax.texts]
            tx = cm.place_label(ax, "Tornado path", u[0] / cam["ss"], v_[0] / cam["ss"], mm.font(14.0, "SemiBold"),
                                INK, halo_fx=mm.halo(3.2), offsets=[(10, 0, "left", "center"), (10, -12, "left", "top"),
                                                                   (10, 12, "left", "bottom")], avoid=avoid)
            pinfo["path_label"] = tx is not None
        sb = Ob.scale_bar_3d(ax, cam, 1.0)
    stem = f"{name}_buildings" + ("_storm" if storm and name != "tornado" else "") + ("_nws" if kind == "nws" else "")
    qa = M.save(fig, stem, rnd, strict, Ob.DPI)
    box_T = T[(terr.grid()[0] >= D.REGION[0]) & (terr.grid()[0] <= D.REGION[1]) & (terr.grid()[1] >= D.REGION[2])
              & (terr.grid()[1] <= D.REGION[3])]
    return dict(stem=stem, view=v, field=finfo, scale=[scale.lo, scale.hi], field_in_box=[round(float(box_T.min()), 1),
                round(float(box_T.max()), 1)], cells=cinfo, labels=dict(shown=shown, hidden=hidden, missed=missed),
                scale_bar=sb, qa=qa, buildings_raised=sum(1 for u in used.values() if u["status"] == "raised"),
                buildings_flat_not_in_2014=sum(1 for u in used.values() if u["status"] == "no building in 2014 lidar"),
                seconds=dict(heightfield=round(t_geom, 1), render=round(t_render, 1), total=round(time.time() - t0, 1)),
                depth_steps=cam["K"], **pinfo)


def key_band(fig, W, top_in, scale, note, vec, unit, label_ink=True):
    """make_downtown.key_band with the unit as an argument."""
    bh = D.KEY_BH
    kax = M.inch_axes(fig, 0, top_in - bh, W - 1.25, bh)
    ky = bh - .5
    M.key_bar(kax, scale, D.KEY_X, ky, D.KEY_LEN, .15, 1.0, False, base=np.array(to_rgb(M.LAND_HI)),
              label_ink=label_ink)
    kax.text(D.KEY_X - .1, ky + .075, unit, ha="right", va="center", color=INK2, fontproperties=mm.font(13.8))
    kax.text(D.KEY_X, ky - .36, note, ha="left", va="top", color=INK2, fontproperties=mm.font(12.0))
    nax = M.inch_axes(fig, W - 1.15, top_in - bh, 1.15, bh)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, bh / 2 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .12), by0 - vec[1] * (L + .12), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    return kax, bh


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--fetch-osm", action="store_true")
    ap.add_argument("--lidar", default="")
    ap.add_argument("--render", default="")
    ap.add_argument("--kinds", default="nws,house")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--view", default="", help="JSON overrides of the scene's camera, for tests")
    ap.add_argument("--field", default="auto", choices=["auto", "storm"], help="storm: 24 Oct 7 pm rain on the city")
    a = ap.parse_args()
    M.fs.configure(18)
    nf = OUT / "buildings_numbers.json"
    nums = json.loads(nf.read_text()) if nf.exists() else {}
    if a.fetch_osm:
        js = fetch_rel()
        nums["osm_relations_city"] = len(js["elements"])
    if a.lidar:
        nums.setdefault(a.lidar, {})["lidar_seconds"] = run_lidar(a.lidar)
    if a.render:
        if a.view:
            SCENES[a.render]["view"].update(json.loads(a.view))
        for kind in a.kinds.split(","):
            info = render_scene(a.render, kind, a.round, a.strict, a.field)
            nums.setdefault(a.render, {})[info["stem"]] = info
            print(json.dumps({k: info[k] for k in ("stem", "field_in_box", "labels", "qa", "seconds")}, default=str))
    nf.write_text(json.dumps(nums, indent=1, default=str, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
