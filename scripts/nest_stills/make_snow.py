"""Snow in the WOOF 333 m nest over Santa Fe (run t1-bref: physics B, HRRR 00 UTC 6 Dec 2026, 15 h, 5 pm MST Sat 5 Dec
to 8 am MST Sun 6 Dec), and two checks of the model's snow against observations.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/make_snow.py [--round N]
        [--only facts,snow_3d,snow_3d_depth,snow_3d_nws,snow_map,snow_map_depth,snow_map_nws,snotel,satellite,nohrsc]
        [--strict] [--candidates] [--fetch-snotel] [--fetch-nohrsc]

Figures (figures/nest_stills/snow/, 2400 px, house rules: Inter, white canvas, no headline or source line, keys inside,
warm pale hillshade, blue ramp for snow, scale bar and N arrow, halo labels, text_gate, previous/ kept):
  snow_3d             model snow water (mm) draped on the 30 m terrain, snow-free land left as the warm hillshade
  snow_3d_depth       model snow depth (cm), house blue ramp;  snow_3d_nws: the same in NOHRSC snow-depth classes
  snow_map            snow water as a flat map;  snow_map_depth / snow_map_nws: depth, house / NOHRSC classes
  (snow water has no NWS colour convention, so it is house-only; depth gets both, per the house-and-NWS rule)
  snotel              SNOTEL 922 Santa Fe and 921 Elk Cabin (NRCS AWDB, hourly) against the model cell at each site
  snow_vs_satellite   Sentinel-2 L2A (1 Dec 2026) true colour, NDSI snow cover and model snow cover on the 333 m grid,
                      with hits / misses / false alarms by height band and the snow line from each source
Inputs (all read here at render time; numbers.json records every number quoted):
  pilot/overnight/t1-bref/t1-bref_d0{1,2}_{sfc,static}.npz, run logs (snow source)
  data/raw/snotel_awdb/awdb_{hourly,daily,stations}.json   (fetched with --fetch-snotel; AWDB hourly times are PST)
  data/raw/satellite/s2/s2_2026-12-01_mosaic.npz           (written by scripts/nest_stills/fetch_s2.py)
Reuses make_stills.py (grids, hillshade, places, keys, scale bar, save, text_gate) and make_obliques.py (renderer,
views, OSM drape, 3D scale bar, N arrow). Neither is edited.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_obliques as O  # noqa: E402  (imports make_stills as M and points M.OUT at oblique/; reset below)
import make_stills as M  # noqa: E402
from make_stills import (INK, INK2, INK3, LAND_HI, ALPHA, X0, X1, Y0, Y1, FW, FH, G2, G1, PM, PLACES, mm, cm,  # noqa
                         plt, Image, to_rgb, LinearSegmentedColormap, Bbox, inch_axes, key_bar, map_axes, pixel_xy,
                         ax_pixels, scale_bar, north_arrow, gaussian_filter, map_coordinates, uniform_filter)
from matplotlib.patches import Rectangle  # noqa: E402

ROOT = M.ROOT
OUT = ROOT / "figures" / "nest_stills" / "snow"
M.OUT, M.PREV = OUT, OUT / "previous"
RUN = ROOT / "pilot" / "overnight" / "t1-bref"
AWDB = ROOT / "data" / "raw" / "snotel_awdb"
S2 = ROOT / "data" / "raw" / "satellite" / "s2"
GIBS = ROOT / "data" / "raw" / "satellite" / "gibs"
DESK_W, DPI = 12.0, 200
UA = "Mozilla/5.0 (generic research script)"           # no personal details are sent

WATER = LinearSegmentedColormap.from_list("water", mm.WATER[1:])   # the house blue ramp from its 2nd stop,
#                                                                 # #c4dcf0 .. #0d3260 (#e9f2fa reads as bare land)
SNOW_MIN = 1.0                                           # mm: below this a cell is drawn as bare land
END = 60                                                 # 8 am MST Sun 6 Dec, the last output
BANDS = [(0, 2400), (2400, 2800), (2800, 3200), (3200, 3600), (3600, 4000)]
MISS, FALSE, HIT = "#5e3c99", "#e66101", "#3a6fae"       # PuOr ends (model less / more snow), and snow blue
CLOUD = "#9a968d"


def mst_dt(t):
    return t - timedelta(hours=7)


# ---------------------------------------------------------------------------------------------- the run
def load_run():
    s2, st2 = np.load(RUN / "t1-bref_d02_sfc.npz"), np.load(RUN / "t1-bref_d02_static.npz")
    s1, st1 = np.load(RUN / "t1-bref_d01_sfc.npz"), np.load(RUN / "t1-bref_d01_static.npz")
    for k in ("XLAT", "XLONG", "HGT"):                      # the same 333 m and 1 km grids as nest_b (make_stills)
        assert np.abs(st2[k] - M.D2[k][0]).max() == 0, k
        assert np.abs(st1[k] - M.D1[k][0]).max() == 0, k
    t2 = [M.utc(f) for f in s2["files"]]
    t1 = [M.utc(f) for f in s1["files"]]
    assert t2 == M.T2UTC and len(t2) == 61 and t1 == M.T1UTC[:len(t1)]
    r = dict(t2=t2, t1=t1, h=st2["HGT"].astype(float), lu=st2["LU_INDEX"].astype(int), h1=st1["HGT"].astype(float),
             lu1=st1["LU_INDEX"].astype(int))
    for k in ("SNOW", "SNOWH", "SNOWC", "SNOWNC", "ALBEDO", "T2"):
        r[k] = s2[k].astype(float)
        assert np.isfinite(r[k]).all(), k
    for k in ("SNOW", "SNOWH", "SNOWC"):
        r[k + "1"] = s1[k].astype(float)
    r["land"] = r["lu"] != 21                               # MODIS class 21: the two lake cells
    return r


R = load_run()


def snow_source():
    """What the run's own logs and config say about the start snow."""
    txt = (RUN / "go.log").read_text()
    m = re.findall(r"note: snow: (\S+) (\S+ \S+) on (\d+) of (\d+) land cell\(s\); mean SWE ([\d.]+) -> ([\d.]+) "
                   r"kg/m2 \(([^)]+)\)", txt)
    assert len(m) == 1, m
    prod, valid, n, ntot, before, after, table = m[0]
    n_land2, n_land1 = int(R["land"].sum()), int((R["lu1"] != 21).sum())
    toml = (RUN / "sf_t1-bref.toml").read_text()
    snow_keys = sorted(set(re.findall(r"^\s*(\w*snow\w*)\s*=", toml, flags=re.M | re.I)))
    launch = (RUN / "launch.log").read_text()
    out = dict(log_line=f"snow: {prod} {valid} on {n} of {ntot} land cell(s); mean SWE {before} -> {after} kg/m2",
               product=prod, valid_utc=valid, valid_mst="11 pm MST Fri 4 Dec 2026" if valid == "2026-12-05 06Z" else "?",
               cells=int(n), land_cells_333m=n_land2, land_cells_1km=n_land1,
               applies_to="333 m nest (d02)" if int(n) == n_land2 else ("1 km (d01)" if int(n) == n_land1 else "?"),
               mean_swe_before=float(before), mean_swe_after=float(after),
               d02_start_mean_swe=round(float(R["SNOW"][0].mean()), 2),
               d01_start_mean_swe=round(float(R["SNOW1"][0].mean()), 2), table=table,
               toml_snow_keys=snow_keys, notes_in_launch_log=launch.count("note: snow:"),
               hrrr_source=json.loads((RUN / "source-input-manifest.json").read_text())["source"])
    assert out["applies_to"] == "333 m nest (d02)" and abs(out["d02_start_mean_swe"] - float(after)) < .06
    return out


def facts():
    """Check the facts handed over with the task against the fields; report frame 0 (the start state) and frame 1."""
    sw, sd, sc, nc = R["SNOW"], R["SNOWH"], R["SNOWC"], R["SNOWNC"]
    h, land = R["h"], R["land"]
    out = dict(snownc_max_mm=round(float(nc.max()), 3), snow_max_mm=round(float(sw.max()), 2),
               snowh_max_m=round(float(sd.max()), 4), snow_max_mm_start=round(float(sw[0].max()), 2),
               snowh_max_m_start=round(float(sd[0].max()), 4))
    out["cover_crossing_50pct_frame1_to_end"] = int(((sc[END] >= .5) != (sc[1] >= .5)).sum())
    out["cover_changed_frame0_to_end"] = int((sc[END] != sc[0]).sum())
    out["max_abs_cover_change_after_frame1"] = round(float(np.abs(sc[1:] - sc[1]).max()), 4)
    out["cells_cover_change_gt_0.01_after_frame1"] = int((np.abs(sc[1:] - sc[1]).max(0) > .01).sum())
    out["start_cover_is_binary"] = bool(set(np.unique(sc[0]).tolist()) <= {0.0, 1.0})
    c0 = sc[0] > 0
    out["start_cover_rule"] = dict(min_swe_where_cover1=float(sw[0][c0].min()), max_swe_where_cover0=float(sw[0][~c0].max()))
    out["swe_change_start_to_end_mm"] = dict(mean=round(float((sw[END] - sw[0]).mean()), 3),
                                             min=round(float((sw[END] - sw[0]).min()), 3),
                                             max=round(float((sw[END] - sw[0]).max()), 3))
    out["snodas_blocks"] = snodas_blocks()
    tab = {}
    for f in (0, 1, END):
        rows = []
        for a, b in BANDS:
            m = (h >= a) & (h < b) & land
            snowy = sw[f][m] > 0
            rows.append(dict(band=f"{a}-{b}", cells=int(m.sum()), cover_pct=round(float(sc[f][m].mean() * 100), 1),
                             depth_cm=round(float(sd[f][m][snowy].mean() * 100), 1) if snowy.any() else None,
                             swe_mm=round(float(sw[f][m][snowy].mean()), 1) if snowy.any() else None,
                             depth_cm_all=round(float(sd[f][m].mean() * 100), 2),
                             swe_mm_all=round(float(sw[f][m].mean()), 2)))
        tab[M.mst(R["t2"][f])] = rows
    out["bands"] = tab
    given = [(0, None, None), (2, None, None), (44, 9.7, 18), (86, 23.7, 47), (94, 23.5, 46)]
    f1 = tab[M.mst(R["t2"][1])]
    out["given_table_reproduced_at_frame1"] = all(
        round(r["cover_pct"]) == g[0] and (g[1] is None or round(r["depth_cm_all"], 1) == g[1] or
                                           round(r["depth_cm"], 1) == g[1])
        and (g[2] is None or round(r["swe_mm_all"]) == g[2]) for r, g in zip(f1[1:], given[1:]))
    return out


def snodas_blocks():
    """Is the start SWE the SNODAS 30 arc-second grid carried onto the 333 m cells? Share of the start-SWE variance
    left inside blocks of the SNODAS lattice (origin -124.73375, 52.87458; NOHRSC masked CONUS grid), against the same
    lattice shifted by half a cell."""
    st = np.load(RUN / "t1-bref_d02_static.npz")
    lat, lon = st["XLAT"].astype(float), st["XLONG"].astype(float)
    w = R["SNOW"][0]
    dd = 1 / 120

    def within(lon0, lat0):
        gx, gy = np.floor((lon - lon0) / dd).astype(int), np.floor((lat0 - lat) / dd).astype(int)
        _, inv = np.unique(((gy - gy.min()) * 100000 + (gx - gx.min())).ravel(), return_inverse=True)
        m = np.bincount(inv, weights=w.ravel()) / np.bincount(inv)
        return round(float((w.ravel() - m[inv]).var() / w.var()), 4), int(inv.max() + 1)

    a, n = within(-124.73375, 52.87458)
    b, _ = within(-124.73375 + dd / 2, 52.87458 - dd / 2)
    return dict(within_block_variance_share_snodas_lattice=a, within_block_variance_share_half_cell_shift=b,
                blocks=n, block_size_km=[round(dd * 111.32 * np.cos(np.radians(35.72)), 3), round(dd * 110.95, 3)],
                start_swe_whole_mm=bool(np.allclose(w, np.round(w))), start_swe_distinct_values=int(len(np.unique(w))))


# ---------------------------------------------------------------------------------------------- scales and places
def _no0(x):
    return "" if x == 0 else f"{x:g}"


def swe_scale():
    s = M.Scale("water", 0.0, 70.0, 10, "mm")
    s.cmap = WATER
    assert R["SNOW"][END].max() <= s.hi
    return s


def cover_scale():
    s = M.Scale("water", 0.0, 100.0, 25, "%")
    s.cmap = WATER
    return s


def stations():
    meta = {s["stationId"]: s for s in json.loads((AWDB / "awdb_stations.json").read_text())}
    docs = {s["stationTriplet"].split(":")[0]: s for s in json.loads((ROOT / "docs" / "nm_sntl.json").read_text())}
    out = []
    for sid, name in (("922", "Santa Fe SNOTEL"), ("921", "Elk Cabin SNOTEL")):
        s = meta[sid]
        assert abs(float(docs[sid]["latitude"]) - s["latitude"]) < 1e-4 and abs(float(docs[sid]["elevation"]) -
                                                                                 s["elevation"]) < 1
        assert s["dataTimeZone"] == -8.0, s                 # AWDB hourly values are in PST
        x, y = M.xy(s["longitude"], s["latitude"])
        assert X0 < x < X1 and Y0 < y < Y1
        out.append(dict(id=sid, name=name, short=name.replace(" SNOTEL", ""), lat=s["latitude"], lon=s["longitude"],
                        elev_ft=s["elevation"], elev_m=s["elevation"] * .3048, x=x, y=y))
    return out


STN = stations()
O.STYLE["snotel"] = ("s", 5.4)


def place_pts(names, snotel=True):
    pts = O.place_points(names)
    if snotel:
        pts += [(s["short"] + " SNOTEL", s["x"], s["y"], "snotel") for s in STN]
    return pts


# ---------------------------------------------------------------------------------------------- 3D still
VIEW_KEYS = {"a": "a_sw", "b": "b_west", "e": "e_basin"}
LABELS_3D = {"a": ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado"],
             "b": ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado"],
             "e": ["Ski Santa Fe", "Lake Peak", "Santa Fe Baldy"]}


NOHRSC = ROOT / "data" / "raw" / "nohrsc" / "nsm_depth_2026120605_National.jpg"
NOHRSC_CM = [0, 1, 5, 10, 25, 50, 100, 150, 250, 500, 750, 1000, 2000]   # the legend's printed cm bounds


def nohrsc_depth_classes():
    """The NOHRSC National Snow Analysis snow-depth legend (www.nohrsc.noaa.gov/nsa/, map of 06 UTC 6 Dec 2026):
    12 bevelled swatches between dark separators on the legend bar; each class colour is the median of the swatch
    face (rows 409-415, inner 60 % of its width). Bounds are the legend's printed cm values."""
    a = np.asarray(Image.open(NOHRSC).convert("RGB")).astype(int)
    row = a[412].sum(1)
    ink = np.nonzero(row[80:530] < 740)[0] + 80                # the bar: non-white pixels along its middle row
    x_lo, x_hi = int(ink[0]), int(ink[-1])
    assert 400 < x_hi - x_lo < 425, (x_lo, x_hi)
    seps = [int(round(x_lo + k * (x_hi - x_lo) / 12)) for k in range(13)]
    dips = [k for k in range(1, 12) if row[seps[k] - 1:seps[k] + 2].min() < min(row[seps[k] - 6], row[seps[k] + 6])]
    assert len(dips) >= 9, (seps, dips)                        # the evenly spaced separators are really there
    cl = []
    for k in range(12):
        x0, x1 = seps[k], seps[k + 1]
        w = x1 - x0
        face = a[409:416, x0 + int(.2 * w):x1 - int(.2 * w)].reshape(-1, 3)
        c = np.median(face, axis=0).astype(int)
        cl.append(dict(lo=NOHRSC_CM[k], hi=NOHRSC_CM[k + 1], color="#%02x%02x%02x" % tuple(c)))
    return cl, seps


def field_scale(field, kind):
    if field == "swe":
        assert kind == "house", "snow water has no NWS colour convention"
        return swe_scale()
    if kind == "house":
        s = M.Scale("water", 0.0, 35.0, 5, "cm")
        s.cmap = WATER
        assert R["SNOWH"][END].max() * 100 <= s.hi
        return s
    cl, _ = nohrsc_depth_classes()
    top = R["SNOWH"][END].max() * 100
    use = [c for c in cl if c["lo"] < top]
    return M.Scale("nohrsc", 0.0, float(use[-1]["hi"]), None, "cm", classes=use)


def field_values(field):
    return R["SNOW"][END] if field == "swe" else R["SNOWH"][END] * 100


def class_key(kax, scale, x0, y0, chip, thick, base, vertical=False, fs=12.8):
    """Equal-size chips for uneven class bounds (as NOHRSC draws them), in the colours a flat cell shows; bound
    labels between chips, the lowest (0) left off because bare land has its own chip."""
    for k, c in enumerate(scale.classes):
        col = ALPHA * np.array(to_rgb(c["color"])) + (1 - ALPHA) * np.asarray(base)
        if vertical:
            kax.add_patch(Rectangle((x0, y0 + k * chip), thick, chip, facecolor=col, edgecolor="white", lw=1.0))
        else:
            kax.add_patch(Rectangle((x0 + k * chip, y0), chip, thick, facecolor=col, edgecolor="white", lw=1.0))
    for k, c in enumerate(scale.classes):
        if k == 0:
            continue
        lab = f"{c['lo']:g}"
        if vertical:
            kax.text(x0 + thick + .09, y0 + k * chip, lab, ha="left", va="center", color=INK2,
                     fontproperties=mm.font(fs))
        else:
            kax.text(x0 + k * chip, y0 - .07, lab, ha="center", va="top", color=INK2, fontproperties=mm.font(fs))
    top = f"{scale.classes[-1]['hi']:g}"
    if vertical:
        kax.text(x0 + thick + .09, y0 + len(scale.classes) * chip, top, ha="left", va="center", color=INK2,
                 fontproperties=mm.font(fs))
    else:
        kax.text(x0 + len(scale.classes) * chip, y0 - .07, top, ha="center", va="top", color=INK2,
                 fontproperties=mm.font(fs))


def snow_rgb_on(terr, val, scale, swe):
    v = O.field_on(terr, val)
    w = O.field_on(terr, swe)
    a = np.clip((w - (SNOW_MIN - .5)) / 1.0, 0, 1)[..., None]   # bare below 1 mm of snow water (soft edge 0.5-1.5)
    land = M.flat_ground_rgb()                                   # the colour flat bare land has on the flat maps
    return a * scale.rgb(v) + (1 - a) * land


def band3d(fig, W, top_in, bold, sub, vec, draw_key):
    """O.band's layout (bold label, one plain line, key, N arrow) with a caller-drawn key."""
    bh = .92
    kax = inch_axes(fig, 0, top_in - bh, W - 1.25, bh)
    kax.text(0, bh - .02, bold, ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
    kax.text(0, bh - .42, sub, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    draw_key(kax, bh - .5)
    nax = inch_axes(fig, W - 1.15, top_in - bh, 1.15, bh)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, bh / 2 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .12), by0 - vec[1] * (L + .12), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    return kax, bh


def snow_3d(stem, vkey, rnd, strict, field="swe", kind="house"):
    view = dict(O.VIEWS[VIEW_KEYS[vkey]])
    for k in ("local_scale", "iso"):
        view.pop(k, None)
    terr = O.wide_terrain()
    layers = O.fabric(terr, False)
    region = view.get("region", (X0, X1, Y0, Y1))
    v = dict(view, region=region)
    scale = field_scale(field, kind)
    val = field_values(field)
    img2, dpx, cam = O.render(terr, snow_rgb_on(terr, val, scale, R["SNOW"][END]), v, layers=layers)
    vec = O.north_vector(cam)
    im = O.downsample(img2, cam["ss"])
    W = DESK_W
    unit = "mm" if field == "swe" else "cm"
    extra = " · NOHRSC depth classes" if kind == "nws" else ""
    sub = f"{unit} at {M.mst(R['t2'][END])} · heights ×{v['ve']:g}{extra}"
    hh = W * im.shape[0] / im.shape[1]
    H = .92 + .1 + hh
    fig = plt.figure(figsize=(W, H), dpi=DPI)
    kx = 7.75 if kind == "house" else 8.2
    land_base = np.array(to_rgb(LAND_HI))

    def draw_key(kax, ky):
        if kind == "house":
            key_bar(kax, scale, kx, ky, 2.85, .15, 1.0, False, base=land_base, fmt=_no0)
        else:
            class_key(kax, scale, kx, ky, .52, .15, land_base)
        kax.add_patch(Rectangle((kx - .62, ky), .3, .15, facecolor=M.flat_ground_rgb(), edgecolor=INK3, lw=.6))
        kax.text(kx - .47, ky - .07, "none", ha="center", va="top", color=INK2, fontproperties=mm.font(12.8))

    kax, bh = band3d(fig, W, H, "Snow water" if field == "swe" else "Snow depth", sub, vec, draw_key)
    ax, _ = O.image_axes(fig, im, H - bh - .1 - hh, W)
    vinfo = O.draw_vectors(ax, cam, dpx, False) if vkey != "e" else {}
    shown, hidden, missed = O.draw_places(ax, cam, dpx, place_pts(LABELS_3D[vkey]))
    sb = O.scale_bar_3d(ax, cam, 2.0 if "region" in view else 5.0)
    qa = M.save(fig, stem, rnd, strict, DPI)
    out = dict(view={k: v[k] for k in v}, field=field, colours=kind, frame=M.mst(R["t2"][END]), shown=shown,
               hidden=hidden, missed=missed, vectors=vinfo, scale_bar=sb,
               north_screen_vector=[round(float(c), 3) for c in vec], qa=qa, field_max=round(float(val.max()), 1),
               unit=unit, key=[scale.lo, scale.hi])
    if kind == "nws":
        out["classes"] = scale.classes
    return out



# ---------------------------------------------------------------------------------------------- Sentinel-2
S2_DATE = "2026-12-01"
NDSI_MIN, NIR_MIN, GREEN_MIN = 0.4, 0.11, 0.10          # SNOMAP rule (Hall et al. 1995), S2 B03/B11/B08
CLOUD_SCL = (3, 8, 9, 10)                                # cloud shadow, cloud medium / high probability, thin cirrus
NODATA_SCL = (0, 1)                                      # no data, saturated / defective
CELL_CLEAR_MIN = 0.5                                     # a 333 m cell is scored when >= half its 20 m pixels are clear
COVER_SNOW = 0.5                                         # a cell is "snow" when its cover fraction is >= 0.5
_S2 = {}                                                 # date -> scene


def _from_utm():
    from pyproj import Transformer
    return Transformer.from_crs(32613, 4326, always_xy=True), Transformer.from_crs(4326, 32613, always_xy=True)


def s2_scene(date=S2_DATE):
    """The 1 Dec mosaic: 20 m reflectances, NDSI, SCL; 10 m true colour. Reflectance = DN x 1e-4 - 0.1 (L2A,
    processing baseline >= 04.00; 0 = no data)."""
    if date in _S2:
        return _S2[date]
    d = np.load(S2 / f"s2_{date}_mosaic.npz")
    assert int(d["epsg"]) == 32613
    assert np.allclose(d["boa_scale"], 1e-4) and np.allclose(d["boa_offset"], -.1), (d["boa_scale"], d["boa_offset"])
    g10, g20 = d["grid10"], d["grid20"]
    assert np.allclose(g10[:4], g20[:4]) and int(g10[4]) == 2 * int(g20[4]) and int(g10[5]) == 2 * int(g20[5])

    def refl(a):
        r = a.astype(np.float32) * 1e-4 - .1
        r[a == 0] = np.nan
        return r

    def to20(a):
        ny, nx = a.shape
        return a.reshape(ny // 2, 2, nx // 2, 2).mean(axis=(1, 3))   # NaN if any 10 m pixel is empty

    green, nir, red = to20(refl(d["green"])), to20(refl(d["nir"])), to20(refl(d["red"]))
    swir = refl(d["swir16"])
    scl = d["scl"].astype(int)
    with np.errstate(invalid="ignore", divide="ignore"):
        ndsi = (green - swir) / (green + swir)
    data = (scl > 0) & ~np.isin(scl, NODATA_SCL) & np.isfinite(ndsi) & np.isfinite(nir)
    clear = data & ~np.isin(scl, CLOUD_SCL)
    snow = clear & (ndsi >= NDSI_MIN) & (nir > NIR_MIN) & (green > GREEN_MIN)
    x0, y0, x1, y1 = g20[:4]
    ny, nx = scl.shape
    xs = x0 + (np.arange(nx) + .5) * 20.0
    ys = y1 - (np.arange(ny) + .5) * 20.0
    _S2[date] = dict(scl=scl, ndsi=ndsi, green=green, nir=nir, red=red, swir=swir, data=data, clear=clear, snow=snow,
                     xs=xs, ys=ys, g10=g10, tci=d["visual"], items=d["items"].tolist(),
                     when=d["datetime"].tolist())
    return _S2[date]


def s2_on_cells(date=S2_DATE):
    """Each 20 m pixel goes to the 333 m cell that contains its centre; per cell: pixel counts and the satellite snow
    fraction (snow pixels / clear pixels)."""
    s = s2_scene(date)
    if "cells" in s:
        return s["cells"]
    inv, _ = _from_utm()
    XX, YY = np.meshgrid(s["xs"], s["ys"])
    lon, lat = inv.transform(XX.ravel(), YY.ravel())
    x, y = PM(lon, lat)
    fi, fj = G2.frac(np.asarray(x) / 1e3, np.asarray(y) / 1e3)
    i, j = np.rint(fi).astype(int), np.rint(fj).astype(int)
    ny, nx = G2.shape
    inside = (i >= 0) & (i < ny) & (j >= 0) & (j < nx)
    k = (i * nx + j)[inside]
    cnt = lambda m: np.bincount(k, weights=m.ravel()[inside].astype(float), minlength=ny * nx).reshape(ny, nx)  # noqa
    n_tot = cnt(np.ones(s["scl"].shape, bool))
    n_data, n_clear, n_snow = cnt(s["data"]), cnt(s["clear"]), cnt(s["snow"])
    n_cloud = cnt(s["data"] & np.isin(s["scl"], CLOUD_SCL))
    n_sclsnow = cnt(s["clear"] & (s["scl"] == 11))
    n_dark = cnt(s["clear"] & (s["scl"] == 2))
    assert n_tot.min() > 200, n_tot.min()                    # every cell is covered by the downloaded window
    with np.errstate(invalid="ignore", divide="ignore"):
        frac = n_snow / n_clear
        frac_scl = n_sclsnow / n_clear
    valid = (n_clear / n_tot >= CELL_CLEAR_MIN) & R["land"]
    nodata = n_data / n_tot < .5
    cloud = ~valid & ~nodata & R["land"]
    out = dict(n_tot=n_tot, n_data=n_data, n_clear=n_clear, n_snow=n_snow, n_cloud=n_cloud, n_dark=n_dark,
               frac=frac, frac_scl=frac_scl, valid=valid, nodata=nodata, cloud=cloud,
               pix_inside=int(inside.sum()))
    s["cells"] = out
    return out


def scores(sat, mod, valid, groups):
    """Hits / misses / false alarms / correct negatives of binary snow (cover >= COVER_SNOW) per group mask."""
    S, Mo = sat >= COVER_SNOW, mod >= COVER_SNOW
    out = {}
    for name, g in groups.items():
        m = valid & g
        h, mi, fa, cn = (int((S & Mo & m).sum()), int((S & ~Mo & m).sum()), int((~S & Mo & m).sum()),
                         int((~S & ~Mo & m).sum()))
        n = h + mi + fa + cn
        r = dict(cells=n, hits=h, misses=mi, false_alarms=fa, correct_negatives=cn,
                 sat_snow_cells=h + mi, model_snow_cells=h + fa)
        r["pod"] = round(h / (h + mi), 3) if h + mi else None
        r["far"] = round(fa / (h + fa), 3) if h + fa else None
        r["csi"] = round(h / (h + mi + fa), 3) if h + mi + fa else None
        r["bias"] = round((h + fa) / (h + mi), 3) if h + mi else None
        r["accuracy"] = round((h + cn) / n, 4) if n else None
        r["sat_cover_mean_pct"] = round(float(np.nanmean(sat[m]) * 100), 1) if n else None
        r["model_cover_mean_pct"] = round(float(np.mean(mod[m]) * 100), 1) if n else None
        out[name] = r
    return out


def band_curve(cover, valid, h, lo=1650, hi=3800, step=100, min_cells=20):
    cen, val, n = [], [], []
    for a in range(lo, hi, step):
        m = valid & (h >= a) & (h < a + step)
        if m.sum() >= min_cells:
            cen.append(a + step / 2)
            val.append(float(np.nanmean(cover[m])))
            n.append(int(m.sum()))
    return np.array(cen), np.array(val), n


def crossing(cen, val, level=COVER_SNOW):
    """The lowest elevation where the band-mean cover first reaches `level` going up (linear between band centres)."""
    for k in range(1, len(val)):
        if val[k - 1] < level <= val[k]:
            return float(cen[k - 1] + (level - val[k - 1]) / (val[k] - val[k - 1]) * (cen[k] - cen[k - 1]))
    return None


def rsle(snow, valid, h, lo=1700, hi=3800, step=10):
    """Regional snowline elevation (Krajci et al. 2014): the height z that minimises snow cells below z plus snow-free
    cells above z. Returns (z, misclassified share)."""
    hv, sv = h[valid], snow[valid]
    best = None
    for z in np.arange(lo, hi + step, step):
        e = int((sv & (hv < z)).sum() + (~sv & (hv >= z)).sum())
        if best is None or e < best[1]:
            best = (float(z), e)
    return best[0], round(best[1] / len(hv), 4)


def aspect_deg(h):
    gy, gx = np.gradient(h, G2.dx * 1e3)                   # rows run south -> north (G2.sy = +1)
    assert G2.sy > 0
    asp = (np.degrees(np.arctan2(-gx, -gy)) + 360) % 360  # direction the slope faces, clockwise from grid north
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    return asp, slope


def satellite_numbers():
    c = s2_on_cells()
    s = s2_scene()
    h, land, lu = R["h"], R["land"], R["lu"]
    mod = R["SNOWC"][END]
    start = R["SNOWC"][0]
    valid = c["valid"]
    groups = {"all": np.ones_like(valid)}
    for a, b in BANDS:
        groups[f"{a}-{b}"] = (h >= a) & (h < b)
    forest = np.isin(lu, (1, 2, 3, 4, 5))
    groups_lc = {"forest (classes 1-5)": forest, "not forest": ~forest}
    out = dict(scene=dict(items=s["items"], datetime_utc=s["when"],
                          datetime_mst=[mst_dt(datetime.strptime(t[:19], "%Y-%m-%dT%H:%M:%S")).strftime(
                              "%-I:%M %p MST %a %-d %b %Y") for t in s["when"]]))
    dom = land
    out["domain_cells"] = int(dom.sum())
    out["share_of_domain_cells"] = dict(scored=round(float(valid[dom].mean()), 4),
                                        cloud=round(float(c["cloud"][dom].mean()), 4),
                                        no_image=round(float(c["nodata"][dom].mean()), 4))
    pix = c["n_tot"][dom].sum()
    out["share_of_20m_pixels_in_domain"] = dict(data=round(float(c["n_data"][dom].sum() / pix), 4),
                                               cloud_or_shadow=round(float(c["n_cloud"][dom].sum() / pix), 4),
                                               clear=round(float(c["n_clear"][dom].sum() / pix), 4),
                                               clear_dark_or_topo_shadow_scl2=round(float(c["n_dark"][dom].sum() /
                                                                                          pix), 4))
    out["cloud_by_band"] = {f"{a}-{b}": dict(cells=int(((h >= a) & (h < b) & dom).sum()),
                                             scored=round(float(valid[(h >= a) & (h < b) & dom].mean()), 3),
                                             cloud=round(float(c["cloud"][(h >= a) & (h < b) & dom].mean()), 3),
                                             no_image=round(float(c["nodata"][(h >= a) & (h < b) & dom].mean()), 3),
                                             dark_scl2_share_of_clear=round(float(
                                                 c["n_dark"][(h >= a) & (h < b) & dom].sum() /
                                                 max(c["n_clear"][(h >= a) & (h < b) & dom].sum(), 1)), 3))
                            for a, b in BANDS}
    out["scores_model_8am"] = scores(c["frac"], mod, valid, groups)
    out["scores_model_start_state"] = scores(c["frac"], start, valid, groups)
    out["scores_model_8am_by_land_cover"] = scores(c["frac"], mod, valid, groups_lc)
    out["scores_scl_snow_class_vs_model"] = scores(c["frac_scl"], mod, valid, {"all": groups["all"]})
    both = valid & np.isfinite(c["frac_scl"])
    cl_ = s["clear"]
    rules = {"snomap (used)": s["snow"], "ndsi >= 0.4 only": cl_ & (s["ndsi"] >= .4),
             "looser: ndsi > 0.15 and red > 0.04": cl_ & (s["ndsi"] > .15) & (s["red"] > .04),
             "sen2cor scl class 11": cl_ & (s["scl"] == 11)}
    out["rule_sensitivity_snow_share_of_clear_20m_pixels"] = {k: round(float(v.sum() / cl_.sum()), 4)
                                                             for k, v in rules.items()}
    out["ndsi_vs_scl_snow_cells_agree"] = round(float(((c["frac"] >= .5) == (c["frac_scl"] >= .5))[both].mean()), 4)
    # snow lines, matched population (cells the satellite scores)
    cs, vs, ns = band_curve(c["frac"], valid, h)
    cmod, vmod, _ = band_curve(mod, valid, h)
    cst, vst, _ = band_curve(start, valid, h)
    cma, vma, _ = band_curve(mod, land, h)
    out["band_curves"] = dict(centres_m=cs.tolist(), cells=ns, satellite_pct=np.round(vs * 100, 1).tolist(),
                              model_8am_pct=np.round(vmod * 100, 1).tolist(),
                              model_start_pct=np.round(vst * 100, 1).tolist(),
                              model_8am_all_cells_pct=np.round(vma * 100, 1).tolist())
    out["snow_line_50pct_band_crossing_m"] = dict(satellite=crossing(cs, vs), model_8am=crossing(cmod, vmod),
                                                  model_start=crossing(cst, vst), model_8am_all_cells=crossing(cma, vma))
    zs, es = rsle(c["frac"] >= .5, valid, h)
    zm, em = rsle(mod >= .5, valid, h)
    z0, e0 = rsle(start >= .5, valid, h)
    out["snow_line_rsle_m"] = dict(satellite=zs, model_8am=zm, model_start=z0, misclassified_share=dict(
        satellite=es, model_8am=em, model_start=e0))
    asp, slope = aspect_deg(h)
    north = (slope > 5) & ((asp >= 315) | (asp < 45))
    south = (slope > 5) & (asp >= 135) & (asp < 225)
    out["snow_line_rsle_by_aspect_m"] = {
        nm: dict(cells=int((valid & g).sum()), satellite=rsle(c["frac"] >= .5, valid & g, h)[0],
                 model_8am=rsle(mod >= .5, valid & g, h)[0])
        for nm, g in (("north-facing (315-45 deg, slope > 5 deg)", north),
                      ("south-facing (135-225 deg, slope > 5 deg)", south))}
    # native 20 m check: snow share by 100 m of 30 m-DEM height, clear pixels only
    d = M.dem30()
    inv, _ = _from_utm()
    XX, YY = np.meshgrid(s["xs"], s["ys"])
    lon, lat = inv.transform(XX.ravel(), YY.ravel())
    px, py = PM(lon, lat)
    px, py = np.asarray(px) / 1e3, np.asarray(py) / 1e3
    ind = (px > X0) & (px < X1) & (py > Y0) & (py < Y1)
    z = np.full(px.shape, np.nan)
    z[ind] = M.on_dem(d["z"], px[ind], py[ind])
    cl, sn = s["clear"].ravel() & ind, s["snow"].ravel()
    cen, val = [], []
    for a in range(1650, 3800, 100):
        m = cl & (z >= a) & (z < a + 100)
        if m.sum() >= 2000:
            cen.append(a + 50)
            val.append(float(sn[m].mean()))
    out["native_20m_band_curve"] = dict(centres_m=cen, snow_pct=np.round(np.array(val) * 100, 1).tolist(),
                                        snow_line_50pct_m=crossing(np.array(cen), np.array(val)))
    return out


GAP_DATE = "2026-12-03"


def date_gap_numbers():
    """The 3 Dec scene (79 % cloud, after the 2 Dec snowfall) in the cells it sees clearly, against 1 Dec and the model
    in the same cells: how much of the 1 Dec / model difference is the date gap?"""
    c1, c3 = s2_on_cells(S2_DATE), s2_on_cells(GAP_DATE)
    s3 = s2_scene(GAP_DATE)
    h = R["h"]
    mod = R["SNOWC"][END]
    out = dict(items=s3["items"], datetime_utc=s3["when"],
               scored_share_of_domain=round(float(c3["valid"][R["land"]].mean()), 4))
    both = c1["valid"] & c3["valid"]
    rows = {}
    for a, b in BANDS[1:]:
        m3 = c3["valid"] & (h >= a) & (h < b)
        mb = both & (h >= a) & (h < b)
        rows[f"{a}-{b}"] = dict(
            cells_clear_3dec=int(m3.sum()),
            sat_3dec_cover_pct=round(float(np.mean(c3["frac"][m3]) * 100), 1) if m3.any() else None,
            model_cover_pct_same_cells=round(float(np.mean(mod[m3]) * 100), 1) if m3.any() else None,
            cells_clear_both=int(mb.sum()),
            sat_1dec_cover_pct_both=round(float(np.mean(c1["frac"][mb]) * 100), 1) if mb.any() else None,
            sat_3dec_cover_pct_both=round(float(np.mean(c3["frac"][mb]) * 100), 1) if mb.any() else None,
            model_cover_pct_both=round(float(np.mean(mod[mb]) * 100), 1) if mb.any() else None)
    out["by_band"] = rows
    m = both & (h >= 2800)
    out["above_2800m_clear_both"] = dict(
        cells=int(m.sum()), sat_1dec_snow_cells=int((c1["frac"][m] >= .5).sum()),
        sat_3dec_snow_cells=int((c3["frac"][m] >= .5).sum()), model_snow_cells=int((mod[m] >= .5).sum()))
    cs, vs, ns = band_curve(c3["frac"], c3["valid"], h, min_cells=15)
    out["band_curve_3dec"] = dict(centres_m=cs.tolist(), cells=ns, satellite_pct=np.round(vs * 100, 1).tolist(),
                                  snow_line_50pct_m=crossing(cs, vs))
    out["scores_model_8am_vs_3dec"] = scores(c3["frac"], mod, c3["valid"],
                                             {"all": np.ones_like(c3["valid"]),
                                              **{f"{a}-{b}": (h >= a) & (h < b) for a, b in BANDS}})
    return out


# ---------------------------------------------------------------------------------------------- flat map
def add_snotel_marks(ax, k, label=True, avoid_extra=()):
    fig = ax.figure
    for s in STN:
        ax.plot([s["x"]], [s["y"]], marker="s", ms=5.0 * k + 1.4, color=INK, mec="white", mew=.9 * k + .2, ls="none",
                zorder=19)
    if not label:
        return []
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    missed = []
    offs = [(o[0] * (k * .85 + .15), o[1] * (k * .85 + .15), o[2], o[3]) for o in cm.OFFSETS]
    for s in STN:
        cx, cy = ax.transData.transform((s["x"], s["y"]))
        rr = (5.0 * k + 1.4) / 2 * fig.dpi / 72 + 2
        avoid = [Bbox.from_extents(cx - rr, cy - rr, cx + rr, cy + rr)] + list(avoid_extra)
        t = cm.place_label(ax, f"{s['short']} SNOTEL", s["x"], s["y"], mm.font(12.6 * k + 1.0), INK,
                           halo_fx=mm.halo(3.0 * k + .5), offsets=offs, avoid=avoid)
        if t is None:
            missed.append(s["short"])
    return missed


def snow_map(rnd, strict, stem="snow_map", field="swe", kind="house"):
    scale = field_scale(field, kind)
    val = field_values(field)
    swe = R["SNOW"][END]
    unit = "mm" if field == "swe" else "cm"
    W, mw, gap = DESK_W, 9.35, .32
    H = mw * FH / FW
    fig = plt.figure(figsize=(W, H), dpi=DPI)
    ax, _ = map_axes(fig, 0, 0, mw)
    col = inch_axes(fig, mw + gap, 0, W - mw - gap, H)
    col.text(0, H - .02, "Snow water" if field == "swe" else "Snow depth", ha="left", va="top", color=INK,
             fontproperties=mm.font(19.5, "SemiBold"))
    tm, day = M.mst(R["t2"][END]).split(" MST, ")
    col.text(0, H - .46, f"{tm} MST", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    col.text(0, H - .76, day, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    kl, ky1 = 4.6, H - 1.45
    col.text(.62, ky1 + .12, unit, ha="left", va="bottom", color=INK2, fontproperties=mm.font(13.8, "SemiBold"))
    if kind == "house":
        key_bar(col, scale, .62, ky1 - kl, kl, .26, 1.0, True, fmt=_no0)
    else:
        n = len(scale.classes)
        class_key(col, scale, .62, ky1 - kl, kl / n, .26, M.flat_ground_rgb(), vertical=True)
        col.text(0, ky1 - kl - .2, "NOHRSC depth\nclasses", ha="left", va="top", color=INK3,
                 fontproperties=mm.font(12.2), linespacing=1.15)
    chip_y = ky1 - kl - (.55 if kind == "house" else 1.05)
    col.add_patch(Rectangle((.62, chip_y), .26, .26, facecolor=M.flat_ground_rgb(), edgecolor=INK3, lw=.6))
    col.text(.62 + .26 + .09, chip_y + .13, "no snow", ha="left", va="center", color=INK2,
             fontproperties=mm.font(12.8))
    scale_bar(col, .02, chip_y - .85, 5, mw, 1.0)
    north_arrow(col, 1.95, chip_y - 1.05, .42, 1.0)
    nx, ny = ax_pixels(fig, ax)
    X, Y = pixel_xy(nx, ny)
    v = G2.sample(val, X, Y, "bilinear")
    w = G2.sample(swe, X, Y, "bilinear")
    b, sh = M.base_rgb(X, Y)
    f = ALPHA * scale.rgb(v) + (1 - ALPHA) * b
    rel = np.clip(sh / np.sin(np.radians(M.SUN_ALT)), 0, 1.3)
    f = np.clip(f * (1 - M.RELIEF + M.RELIEF * rel[..., None]), 0, 1)
    a = np.clip((w - (SNOW_MIN - .5)) / 1.0, 0, 1)[..., None]
    M.show(ax, a * f + (1 - a) * b)
    missed = M.draw_places(ax, M.LABELS["hero"], 1.0)
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    missed += add_snotel_marks(ax, 1.0, avoid_extra=[t.get_window_extent(r) for t in ax.texts])
    qa = M.save(fig, stem, rnd, strict, DPI)
    out = dict(field=field, colours=kind, frame=M.mst(R["t2"][END]), missed_labels=missed, qa=qa,
               key=[scale.lo, scale.hi], unit=unit, snow_min_mm=SNOW_MIN, field_max=round(float(val.max()), 1))
    if kind == "nws":
        out["classes"] = scale.classes
    return out



# ---------------------------------------------------------------------------------------------- SNOTEL
def awdb(fn, sid, el, hourly):
    for st in json.loads((AWDB / fn).read_text()):
        if st["stationTriplet"].startswith(sid + ":"):
            for e in st["data"]:
                if e["stationElement"]["elementCode"] == el:
                    out = []
                    for v in e["values"]:
                        if v.get("value") is None:
                            continue
                        t = datetime.strptime(v["date"], "%Y-%m-%d %H:%M" if hourly else "%Y-%m-%d")
                        out.append((t + timedelta(hours=1) if hourly else t, float(v["value"])))   # PST -> MST
                    return out
    raise KeyError((sid, el))


def cell_of(grid, x, y):
    fi, fj = grid.frac(np.array([x]), np.array([y]))
    return int(np.rint(fi[0])), int(np.rint(fj[0]))


def snotel_numbers():
    h = R["h"]
    tm = [mst_dt(t) for t in R["t2"]]
    t1 = [mst_dt(t) for t in R["t1"]]
    start, end = tm[0], tm[END]
    out = {}
    YC, XC = np.meshgrid(M.YC2, M.XC2, indexing="ij")
    for s in STN:
        i, j = cell_of(G2, s["x"], s["y"])
        i1, j1 = cell_of(G1, s["x"], s["y"])
        nb = (slice(i - 1, i + 2), slice(j - 1, j + 2))
        dist = np.hypot(XC - s["x"], YC - s["y"])
        like = (dist <= 2.0) & (np.abs(h - s["elev_m"]) <= 50)
        obs = {el: awdb("awdb_hourly.json", s["id"], el, True) for el in ("WTEQ", "SNWD", "TOBS")}
        daily = {el: awdb("awdb_daily.json", s["id"], el, False) for el in ("WTEQ", "SNWD")}

        def at(series, when):
            d = {t: v for t, v in series}
            return d.get(when)

        r = dict(station=s["name"], id=s["id"], lat=s["lat"], lon=s["lon"], elev_m=round(s["elev_m"]),
                 elev_ft=s["elev_ft"], cell=[i, j], cell_elev_m=round(float(h[i, j])),
                 cell_minus_station_m=round(float(h[i, j] - s["elev_m"])),
                 cell_offset_km=round(float(np.hypot(M.XC2[j] - s["x"], M.YC2[i] - s["y"])), 3),
                 nb3x3_elev_m=[round(float(h[nb].min())), round(float(h[nb].max()))],
                 cell_land_use=int(R["lu"][i, j]), cell_1km=[i1, j1], cell_1km_elev_m=round(float(R["h1"][i1, j1])))
        for lab, k, t in (("start_5pm_sat", 0, start), ("end_8am_sun", END, end)):
            r[lab] = dict(
                time_mst=t.strftime("%-I %p %a %-d %b").replace("AM", "am").replace("PM", "pm"),
                obs_swe_mm=round(at(obs["WTEQ"], t) * 25.4, 1) if at(obs["WTEQ"], t) is not None else None,
                obs_depth_cm=round(at(obs["SNWD"], t) * 2.54, 1) if at(obs["SNWD"], t) is not None else None,
                model_swe_mm=round(float(R["SNOW"][k][i, j]), 1), model_depth_cm=round(float(R["SNOWH"][k][i, j] * 100), 1),
                model_cover=round(float(R["SNOWC"][k][i, j]), 3),
                model_nb3x3_swe_mm=[round(float(R["SNOW"][k][nb].min()), 1), round(float(R["SNOW"][k][nb].max()), 1)],
                model_nb3x3_depth_cm=[round(float(R["SNOWH"][k][nb].min() * 100), 1),
                                      round(float(R["SNOWH"][k][nb].max() * 100), 1)],
                model_same_height_within_2km=dict(cells=int(like.sum()),
                                                  swe_mm_mean=round(float(R["SNOW"][k][like].mean()), 1)
                                                  if like.any() else None,
                                                  depth_cm_mean=round(float(R["SNOWH"][k][like].mean() * 100), 1)
                                                  if like.any() else None))
            kk = 0 if k == 0 else len(t1) - 1
            assert t1[kk] == t
            r[lab]["model_1km_swe_mm"] = round(float(R["SNOW1"][kk][i1, j1]), 1)
            r[lab]["model_1km_depth_cm"] = round(float(R["SNOWH1"][kk][i1, j1] * 100), 1)
            if r[lab]["obs_swe_mm"] is not None:
                r[lab]["swe_error_mm"] = round(r[lab]["model_swe_mm"] - r[lab]["obs_swe_mm"], 1)
                r[lab]["depth_error_cm"] = round(r[lab]["model_depth_cm"] - r[lab]["obs_depth_cm"], 1)
        r["obs_daily_in"] = {t.strftime("%Y-%m-%d"): dict(swe=v, depth=dict(daily["SNWD"]).get(t))
                             for t, v in daily["WTEQ"] if t >= datetime(2026, 11, 28)}
        snodas_t = datetime(2026, 12, 4, 23)                 # SNODAS valid 06 UTC 5 Dec = 11 pm MST Fri 4 Dec
        r["obs_at_snodas_time"] = dict(time_mst="11 pm Fri 4 Dec", swe_mm=round(at(obs["WTEQ"], snodas_t) * 25.4, 1),
                                       depth_cm=round(at(obs["SNWD"], snodas_t) * 2.54, 1))
        r["obs_last_hour_mst"] = obs["WTEQ"][-1][0].strftime("%-I %p %a %-d %b")
        out[s["id"]] = r
        s["cell"], s["cell1"], s["nb"] = (i, j), (i1, j1), nb
        s["obs"] = obs
    return out


def snotel_fig(rnd, strict):
    nums = snotel_numbers()
    tm = [mst_dt(t) for t in R["t2"]]
    t1 = [mst_dt(t) for t in R["t1"]]
    t_lo, t_hi = datetime(2026, 12, 4), datetime(2026, 12, 7)
    W = DESK_W
    left, gapx, pw, ph = .95, 1.05, 4.6, 2.55
    row_lab, gapy = 1.08, .5
    H = 2 * (row_lab + ph) + gapy + .55
    fig = plt.figure(figsize=(W, H), dpi=DPI)
    MOD, OBS, PAR = "#2a788e", INK, "#8a877f"
    hrs = lambda t: (t - t_lo).total_seconds() / 3600  # noqa: E731
    info = {}
    for r_, s in enumerate(STN):
        n = nums[s["id"]]
        ytop = H - r_ * (row_lab + ph + gapy)
        fig.text(0, (ytop - .02) / H, s["name"], ha="left", va="top", color=INK,
                 fontproperties=mm.font(17.0, "SemiBold"))
        fig.text(0, (ytop - .36) / H, f"station {n['elev_m']:,} m · model cell {n['cell_elev_m']:,} m "
                 f"({M.minus(f'{n['cell_minus_station_m']:+,}')} m)", ha="left", va="top", color=INK2,
                 fontproperties=mm.font(13.2))
        i, j = s["cell"]
        i1, j1 = s["cell1"]
        nb = s["nb"]
        for c_, (el, fld, f1, conv, unit) in enumerate((("WTEQ", "SNOW", "SNOW1", 25.4, "Snow water, mm"),
                                                         ("SNWD", "SNOWH", "SNOWH1", 2.54, "Snow depth, cm"))):
            mconv = 1.0 if fld == "SNOW" else 100.0
            x0 = left + c_ * (pw + gapx)
            ax = fig.add_axes([x0 / W, (ytop - row_lab - ph) / H, pw / W, ph / H])
            ob = [(hrs(t), v * conv) for t, v in s["obs"][el] if t_lo <= t <= t_hi]
            mx = [hrs(t) for t in tm]
            my = R[fld][:, i, j] * mconv
            lo_, hi_ = R[fld][:, nb[0], nb[1]].min(axis=(1, 2)) * mconv, R[fld][:, nb[0], nb[1]].max(axis=(1, 2)) * mconv
            p1 = R[f1][:, i1, j1] * mconv
            ymax = max(max(v for _, v in ob), hi_.max(), p1.max())
            ytop_ax = float(np.ceil(ymax * 1.12 / (10 if ymax > 30 else 5)) * (10 if ymax > 30 else 5))
            ax.axvspan(hrs(tm[0]), hrs(tm[END]), color="#f2efe9", zorder=0, lw=0)
            for d in range(1, 3):
                ax.axvline(24 * d, color="#e6e4df", lw=.8, zorder=0)
            ax.fill_between(mx, lo_, hi_, color=MOD, alpha=.16, lw=0, zorder=2)
            ax.plot(mx, my, color=MOD, lw=2.4, zorder=4, solid_capstyle="round")
            ax.plot([hrs(t) for t in t1], p1, color=PAR, lw=1.5, ls=(0, (4, 2.5)), zorder=3)
            ax.plot(*zip(*ob), color=OBS, lw=1.5, zorder=5, drawstyle="steps-mid")
            t_sn = hrs(datetime(2026, 12, 4, 23))              # SNODAS valid 06 UTC 5 Dec = 11 pm MST Fri
            ax.plot([t_sn, mx[0]], [my[0], my[0]], color=MOD, lw=1.1, ls=(0, (1, 2)), zorder=4)
            ax.plot([t_sn], [my[0]], marker="o", ms=6.5, mfc="white", mec=MOD, mew=1.6, zorder=6, clip_on=False)
            ax.set_xlim(0, 72)
            ax.set_ylim(0, ytop_ax)
            ax.set_xticks([12, 36, 60])
            ax.set_xticklabels(["Fri 4 Dec", "Sat 5", "Sun 6"])
            ax.tick_params(length=0, labelsize=12.8, colors=INK2, pad=6)
            for lab in ax.get_xticklabels() + ax.get_yticklabels():
                lab.set_fontproperties(mm.font(12.8))
            ax.yaxis.set_major_locator(plt.MaxNLocator(4, integer=True))
            ax.grid(axis="y", color="#e6e4df", lw=.7)
            ax.set_axisbelow(True)
            ax.text(0, 1.04, unit, transform=ax.transAxes, ha="left", va="bottom", color=INK2,
                    fontproperties=mm.font(13.2, "SemiBold"))
            # direct labels at the line ends, nudged apart
            ends = [("station", ob[-1][0], ob[-1][1], OBS), ("333 m cell", mx[-1], float(my[-1]), MOD),
                    ("1 km grid", hrs(t1[-1]), float(p1[-1]), PAR)]
            ys = [e[2] for e in ends]
            order = np.argsort(ys)
            placed = {}
            minsep = ytop_ax * .1
            last = ytop_ax * .07 - minsep                     # keep end labels off the x tick labels
            for k in order:
                y = max(ys[k], last + minsep)
                placed[k] = y
                last = y
            over = max(0.0, last - ytop_ax * .97)
            for k in order:
                nm, xe, ye, col = ends[k]
                yl = placed[k] - over
                ax.text(min(xe, 62) + 1.3 if nm != "station" else xe + 1.3, yl, nm, ha="left", va="center",
                        color=col, fontproperties=mm.font(12.6, "SemiBold" if nm != "1 km grid" else "Regular"))
            if r_ == 0 and c_ == 0:
                ax.text(hrs(tm[0]) + .6, ytop_ax * .985, "forecast", ha="left", va="top", color=INK3,
                        fontproperties=mm.font(11.8))
            if r_ == 0:
                ax.text(t_sn, my[0] - ytop_ax * .07, "start: SNODAS", ha="center", va="top", color=MOD,
                        fontproperties=mm.font(11.8))
            info[f"{s['id']}_{el}_ylim"] = ytop_ax
    qa = M.save(fig, "snotel", rnd, strict, DPI)
    return dict(stations=nums, qa=qa, **info)


# ---------------------------------------------------------------------------------------------- satellite figure
def utm_of(X, Y):
    _, fwd = _from_utm()
    lon, lat = PM(np.asarray(X) * 1e3, np.asarray(Y) * 1e3, inverse=True)
    return fwd.transform(lon, lat)


def tci_image(nx, ny, date=S2_DATE):
    s = s2_scene(date)
    t = s["tci"].astype(np.float32)
    t = uniform_filter(t, size=(1, 5, 5))                    # 50 m box average before sampling ~60 m pixels
    X, Y = pixel_xy(nx, ny)
    ux, uy = utm_of(X, Y)
    g = s["g10"]
    fi, fj = (g[3] - uy) / 10.0 - .5, (ux - g[0]) / 10.0 - .5
    rgb = np.stack([map_coordinates(t[c], [fi, fj], order=1, mode="constant", cval=0) for c in range(3)], -1) / 255
    nod = map_coordinates((s["tci"] == 0).all(axis=0).astype(np.float32), [fi, fj], order=1, mode="constant",
                          cval=1) > .5
    rgb[nod] = to_rgb("#ffffff")
    return rgb, nod


def cells_image(nx, ny, field):
    X, Y = pixel_xy(nx, ny)
    return G2.sample(np.asarray(field, float), X, Y, "nearest")


def cover_rgb(cov, X, Y):
    b, _ = M.base_rgb(X, Y)
    rgb = ALPHA * WATER(np.clip(cov, 0, 1))[..., :3] + (1 - ALPHA) * b
    a = (cov > 0)[..., None]
    return np.where(a, rgb, b)


def mask_hatch(ax, mask, color=CLOUD, hatch="////", fill=(1, 1, 1, .55)):
    """Hatch the 333 m cells in `mask` (cell-edge contours of the mask)."""
    xe = M.XC2
    ye = M.YC2
    up = np.kron(mask.astype(float), np.ones((4, 4)))
    xs = np.linspace(X0, X1, up.shape[1] + 1)[:-1] + (X1 - X0) / up.shape[1] / 2
    ys = np.linspace(Y0, Y1, up.shape[0] + 1)[:-1] + (Y1 - Y0) / up.shape[0] / 2
    plt.rcParams["hatch.color"] = color
    plt.rcParams["hatch.linewidth"] = .7
    ax.contourf(xs, ys, up, levels=[.5, 1.5], colors=[fill], hatches=[hatch], zorder=6, antialiased=True)
    del xe, ye


def satellite_fig(rnd, strict, sat):
    c = s2_on_cells()
    mod = R["SNOWC"][END]
    W = DESK_W
    gap = .3
    w = (W - 2 * gap) / 3
    h = w * FH / FW
    lab, key1, lab2, key2 = .66, 1.0, .5, .95
    H = lab + h + key1 + lab2 + h + key2
    fig = plt.figure(figsize=(W, H), dpi=DPI)
    y1 = H - lab - h
    axs = [map_axes(fig, k * (w + gap), y1, w)[0] for k in range(3)]
    nx, ny = ax_pixels(fig, axs[0])
    X, Y = pixel_xy(nx, ny)
    t_img = datetime.strptime(sat["scene"]["datetime_utc"][0][:16], "%Y-%m-%dT%H:%M")
    t_img = mst_dt(t_img)
    titles = ["Sentinel-2, 1 Dec", "Satellite snow cover", "Model snow cover"]
    subs = [f"{t_img:%-I:%M} {'am' if t_img.hour < 12 else 'pm'} MST", "1 Dec, per 333 m cell",
            "8 am MST Sun 6 Dec"]
    for k in range(3):
        x0 = k * (w + gap)
        fig.text(x0 / W, (H - .02) / H, titles[k], ha="left", va="top", color=INK,
                 fontproperties=mm.font(15.5, "SemiBold"))
        fig.text(x0 / W, (H - .34) / H, subs[k], ha="left", va="top", color=INK2, fontproperties=mm.font(12.4))
    tci, nod = tci_image(nx, ny)
    M.show(axs[0], tci)
    nod_cells = cells_image(nx, ny, c["nodata"]) > .5
    frac = cells_image(nx, ny, np.where(c["valid"], c["frac"], 0))
    b, _ = M.base_rgb(X, Y)
    img = cover_rgb(frac, X, Y)
    img[nod_cells] = 1.0
    M.show(axs[1], img)
    mask_hatch(axs[1], c["cloud"])
    M.show(axs[2], cover_rgb(cells_image(nx, ny, mod), X, Y))
    # the image's swath edge: an internal coverage limit, neutral dashed line + label
    xs = X0 + (np.arange(nx) + .5) / nx * FW
    ys = Y1 - (np.arange(ny) + .5) / ny * FH
    edge = cm.contour_lines(xs, ys, gaussian_filter(nod.astype(float), 1.0), .5, min_len=3.0)
    S_, Mo = c["frac"] >= COVER_SNOW, mod >= COVER_SNOW
    cat = np.zeros(G2.shape)
    v = c["valid"]
    cat[v & S_ & Mo], cat[v & ~S_ & Mo], cat[v & S_ & ~Mo] = 1, 2, 3
    y2 = y1 - key1 - lab2 - h
    ag, _ = map_axes(fig, 0, y2, w)
    ci = cells_image(nx, ny, cat)
    aimg = b.copy()
    for val, colr in ((1, HIT), (2, FALSE), (3, MISS)):
        aimg[ci == val] = ALPHA * np.array(to_rgb(colr)) + (1 - ALPHA) * b[ci == val]
    aimg[nod_cells] = 1.0
    M.show(ag, aimg)
    mask_hatch(ag, c["cloud"])
    rows_nd = np.nonzero(nod.any(axis=1))[0]
    lab_xy = None
    if len(rows_nd):
        r0 = int(ny * .82)
        cols = np.nonzero(nod[r0])[0]
        if len(cols) > 25:
            lab_xy = (X0 + (cols.mean() + .5) / nx * FW, Y1 - (r0 + .5) / ny * FH)
    for a in (axs[0], axs[1], ag):
        for sg in edge:
            a.plot(sg[:, 0], sg[:, 1], color=INK3, lw=.9, ls=(0, (4, 3)), zorder=7)
        if lab_xy:
            a.text(*lab_xy, "no\nimage", ha="center", va="center", color=INK3, fontproperties=mm.font(11.0),
                   zorder=8, linespacing=1.05)
    names = ["Santa Fe", "Santa Fe Baldy", "Lake Peak"]
    M.draw_places(axs[0], names, .62, city=False)
    for a in axs[1:] + [ag]:
        M.draw_places(a, names, .62, city=False, marks_only=names)
    # key strip under row 1: scale bar + N under the image; cover key under the two snow maps
    kax = inch_axes(fig, 0, y1 - key1, W, key1)
    M.scale_bar(kax, .05, key1 - .42, 10, w, .8)
    north_arrow(kax, w - .35, key1 - .78, .32, .8)
    sc_ = cover_scale()
    kx = w + gap
    kax.text(kx, key1 - .1, "Snow cover, % of cell", ha="left", va="top", color=INK2,
             fontproperties=mm.font(12.4, "SemiBold"))
    ky = key1 - .58
    kax.add_patch(Rectangle((kx, ky), .3, .16, facecolor=M.flat_ground_rgb(), edgecolor=INK3, lw=.5))
    kax.text(kx + .15, ky - .07, "none", ha="center", va="top", color=INK2, fontproperties=mm.font(11.6))
    klen = w * .95
    key_bar(kax, sc_, kx + .55, ky, klen, .16, .8, False, fmt=lambda x: "" if x == 0 else f"{x:g}")
    cx_ = kx + .55 + klen + .45
    kax.add_patch(Rectangle((cx_, ky), .34, .16, facecolor=(1, 1, 1, .55), edgecolor=CLOUD, hatch="////", lw=.5))
    kax.text(cx_ + .42, ky + .08, "cloud", ha="left", va="center", color=INK2, fontproperties=mm.font(12.2))
    kax.add_patch(Rectangle((cx_ + 1.3, ky), .34, .16, facecolor="white", edgecolor=INK3, lw=.6, ls=(0, (3, 2))))
    kax.text(cx_ + 1.72, ky + .08, "no image", ha="left", va="center", color=INK2, fontproperties=mm.font(12.2))
    # row 2 titles
    for k, ttl in enumerate(["Agreement, cover ≥ 50 %", "Snow cover by height", "Outcome by height"]):
        fig.text(k * (w + gap) / W, (y2 + h + lab2 - .06) / H, ttl, ha="left", va="top", color=INK,
                 fontproperties=mm.font(15.5, "SemiBold"))
    lk = inch_axes(fig, 0, y2 - key2, W, key2)
    leg = [(HIT, "snow in both"), (FALSE, "model only"), (MISS, "satellite only"), (M.flat_ground_rgb(), "bare in both")]
    for k, (colr, txt) in enumerate(leg):
        xx, yy = (k % 2) * 1.95, key2 - .28 - (k // 2) * .36
        lk.add_patch(Rectangle((xx, yy - .08), .3, .16, facecolor=as_rgb(colr, b), edgecolor="none"))
        lk.text(xx + .4, yy, txt, ha="left", va="center", color=INK2, fontproperties=mm.font(12.2))
    # snow cover by height (matched population: the cells the satellite scores)
    bc = sat["band_curves"]
    cx0, cw_ = w + gap + .9, w - 1.05
    ch = fig.add_axes([cx0 / W, (y2 + .3) / H, cw_ / W, (h - .3) / H])
    cen = np.array(bc["centres_m"])
    TEAL = "#2a788e"
    ch.plot(bc["model_8am_pct"], cen, color=TEAL, lw=2.3, zorder=4)
    ch.plot(bc["satellite_pct"], cen, color=INK, lw=1.8, zorder=5, marker="o", ms=3.4)
    ch.axvline(50, color="#e6e4df", lw=.9, zorder=1)
    ch.set_xlim(0, 100)
    ch.set_ylim(1650, 3760)
    ch.set_xticks([0, 50, 100])
    ch.set_xticklabels(["0", "50", "100%"])
    ch.set_yticks([2000, 2500, 3000, 3500])
    ch.set_yticklabels(["2,000 m", "2,500", "3,000", "3,500"])
    ch.tick_params(length=0, colors=INK2, pad=4)
    for t_ in ch.get_xticklabels() + ch.get_yticklabels():
        t_.set_fontproperties(mm.font(11.8))
    ch.grid(axis="y", color="#f0eeea", lw=.7)
    sl = sat["snow_line_50pct_band_crossing_m"]
    zs, zm = sl["satellite"], sl["model_8am"]
    for z, colr in ((zs, INK), (zm, TEAL)):
        ch.plot([43, 57], [z, z], color=colr, lw=2.0, zorder=6, solid_capstyle="butt")
    ch.text(59, zs, f"{round(zs, -1):,.0f} m", ha="left", va="center", color=INK, fontproperties=mm.font(11.8, "SemiBold"))
    ch.text(41, zm, f"{round(zm, -1):,.0f} m", ha="right", va="center", color=TEAL, fontproperties=mm.font(11.8, "SemiBold"))
    ch.text(15, 3200, "satellite", ha="left", va="center", color=INK, fontproperties=mm.font(12.2))
    ch.text(70, 3175, "model", ha="right", va="center", color=TEAL, fontproperties=mm.font(12.2))
    ch.text(98, 1700, "snow line: cover\nreaches 50 %", ha="right", va="bottom", color=INK3,
            fontproperties=mm.font(11.0), linespacing=1.1)
    # outcome shares by band
    bx0, bw = 2 * (w + gap) + 1.28, w - 1.28 - .62
    bax = fig.add_axes([bx0 / W, (y2 + .3 + (h - .3) * .2) / H, bw / W, (h - .3) * .62 / H])
    sco = sat["scores_model_8am"]
    rows = [f"{a}-{b_}" for a, b_ in BANDS][::-1]
    names_b = {"0-2400": "below 2,400 m", "2400-2800": "2,400–2,800", "2800-3200": "2,800–3,200",
               "3200-3600": "3,200–3,600", "3600-4000": "3,600–4,000"}
    for k, rname in enumerate(rows):
        r = sco[rname]
        n = r["cells"]
        left_ = 0.0
        for fld, colr in (("hits", HIT), ("false_alarms", FALSE), ("misses", MISS),
                          ("correct_negatives", M.flat_ground_rgb())):
            wv = r[fld] / n * 100
            bax.barh(k, wv, left=left_, height=.62, color=as_rgb(colr, M.flat_ground_rgb()), lw=0)
            left_ += wv
        bax.text(103, k, f"{n:,}", ha="left", va="center", color=INK2, fontproperties=mm.font(11.4))
    bax.text(103, len(rows) - .45, "cells", ha="left", va="bottom", color=INK3, fontproperties=mm.font(11.4))
    bax.set_yticks(range(len(rows)))
    bax.set_yticklabels([names_b[r] for r in rows])
    bax.set_ylim(-.5, len(rows) - .5)
    bax.set_xlim(0, 100)
    bax.set_xticks([0, 50, 100])
    bax.set_xticklabels(["0", "50", "100%"])
    bax.tick_params(length=0, colors=INK2, pad=4)
    for t_ in bax.get_xticklabels() + bax.get_yticklabels():
        t_.set_fontproperties(mm.font(11.8))
    bax.text(0, -1.05, "share of scored cells", ha="left", va="top", color=INK3, fontproperties=mm.font(11.4),
             transform=bax.transData)
    qa = M.save(fig, "snow_vs_satellite", rnd, strict, DPI)
    return dict(qa=qa, no_image_label=bool(lab_xy))


def as_rgb(colr, base):
    """A categorical chip as it shows on the map: ALPHA over flat bare land (land chips stay land)."""
    rgb = np.array(to_rgb(colr)) if isinstance(colr, str) else np.asarray(colr)
    base = np.asarray(base)
    if base.ndim > 1:
        base = M.flat_ground_rgb()
    if np.allclose(rgb, M.flat_ground_rgb()):
        return tuple(rgb)
    return tuple(ALPHA * rgb + (1 - ALPHA) * base)


# ---------------------------------------------------------------------------------------------- fetch
def _get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=120) as r:
        return r.read()


def fetch_snotel():
    """NRCS AWDB REST (no login) into data/raw/snotel_awdb/: hourly and daily SWE / depth, station metadata."""
    AWDB.mkdir(parents=True, exist_ok=True)
    b = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1"
    st = "stationTriplets=922:NM:SNTL,921:NM:SNTL"
    (AWDB / "awdb_hourly.json").write_bytes(_get(f"{b}/data?{st}&elements=WTEQ,SNWD,TOBS,PREC&duration=HOURLY"
                                                 "&beginDate=2026-11-25%2000:00&endDate=2026-12-07%2023:00"))
    (AWDB / "awdb_daily.json").write_bytes(_get(f"{b}/data?{st}&elements=WTEQ,SNWD,PREC,TMIN,TMAX&duration=DAILY"
                                                "&beginDate=2026-11-20&endDate=2026-12-07"))
    (AWDB / "awdb_stations.json").write_bytes(_get(f"{b}/stations?{st}&returnForecastPointMetadata=false"
                                                   "&returnReservoirMetadata=false&returnStationElements=false"))


def fetch_nohrsc():
    NOHRSC.parent.mkdir(parents=True, exist_ok=True)
    NOHRSC.write_bytes(_get("https://www.nohrsc.noaa.gov/snow_model/images/full/National/nsm_depth/202612/"
                            "nsm_depth_2026120605_National.jpg"))


# ---------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--candidates", action="store_true", help="render the three candidate cameras for the 3D still")
    ap.add_argument("--view", default="e", help="camera for snow_3d: a, b or e")
    ap.add_argument("--fetch-snotel", action="store_true")
    ap.add_argument("--fetch-nohrsc", action="store_true")
    a = ap.parse_args()
    if a.fetch_snotel:
        fetch_snotel()
    if a.fetch_nohrsc:
        fetch_nohrsc()
    M.fs.configure(18)
    OUT.mkdir(parents=True, exist_ok=True)
    only = [s for s in a.only.split(",") if s]
    want = lambda s: not only or s in only  # noqa: E731
    nf = OUT / "numbers.json"
    nums = json.loads(nf.read_text()) if nf.exists() else {}
    if want("facts"):
        nums["snow_source"] = snow_source()
        nums["facts"] = facts()
        print(json.dumps(nums["snow_source"], indent=1), json.dumps(nums["facts"], indent=1)[:3000])
    if want("satellite"):
        nums["satellite"] = satellite_numbers()
        nums["satellite"]["date_gap"] = date_gap_numbers()
        nums["satellite"]["figure"] = satellite_fig(a.round, a.strict, nums["satellite"])
    if a.candidates:
        for vk in a.view.split(","):
            nums.setdefault("snow_3d_candidates", {})[vk] = snow_3d(f"snow_3d_cand_{vk}", vk, a.round, a.strict)
    elif want("snow_3d"):
        nums["snow_3d"] = snow_3d("snow_3d", a.view, a.round, a.strict)
    if want("snow_3d_depth"):                            # depth, the field that has an NWS (NOHRSC) convention
        nums["snow_3d_depth"] = snow_3d("snow_3d_depth", a.view, a.round, a.strict, field="depth", kind="house")
    if want("snow_3d_nws"):
        nums["snow_3d_nws"] = snow_3d("snow_3d_nws", a.view, a.round, a.strict, field="depth", kind="nws")
    if want("snow_map"):
        nums["snow_map"] = snow_map(a.round, a.strict)
    if want("snow_map_depth"):
        nums["snow_map_depth"] = snow_map(a.round, a.strict, "snow_map_depth", field="depth", kind="house")
    if want("snow_map_nws"):
        nums["snow_map_nws"] = snow_map(a.round, a.strict, "snow_map_nws", field="depth", kind="nws")
    if want("nohrsc"):
        cl, seps = nohrsc_depth_classes()
        nums["nohrsc_depth_legend"] = dict(source="https://www.nohrsc.noaa.gov/snow_model/images/full/National/"
                                                  "nsm_depth/202612/nsm_depth_2026120605_National.jpg",
                                           page="https://www.nohrsc.noaa.gov/nsa/", classes_cm=cl,
                                           separators_px=seps)
    if want("snotel"):
        nums["snotel"] = snotel_fig(a.round, a.strict)
    nf.write_text(json.dumps(nums, indent=1, ensure_ascii=False, default=str) + "\n")


if __name__ == "__main__":
    main()
