"""Proposed WOOF 1 km Santa Fe domain over mountain relief, with Census places, peaks and (optionally) stations.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/plot_domain.py [outdir]

Inputs (downloaded once into data/raw/, decoded here, never executed):
- relief: AWS Terrain Tiles (Terrarium) zoom 11, bilinear onto the map's own pixel grid in the projection below
- places: Census TIGER/Line 2024 places, New Mexico (tl_2024_35_place)
- peaks: OpenStreetMap (Nominatim) summit coordinates, snapped to the DEM maximum within 400 m
- stations: NRCS AWDB SNOTEL list and IEM NM_ASOS list in docs/

Writes domain_relief.png, domain_relief_stations.png and domain_edge_check.json into outdir (default figures/).
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Geod, Proj
from scipy.ndimage import map_coordinates, uniform_filter

sys.path.insert(0, "/home/christopherren/aeromancy_p1b_figures_20261020")
import figstyle as fs  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import patheffects as pe  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import Patch, PathPatch, Polygon, Rectangle  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
import shapefile  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
ZOOM = 11

LAT0, LON0 = 35.85, -105.90                     # domain centre
PROJ = Proj(proj="lcc", lat_1=LAT0, lat_2=LAT0, lat_0=LAT0, lon_0=LON0, ellps="WGS84")
GEOD = Geod(ellps="WGS84")
DOM_HX, DOM_HY = 75.0, 60.0                     # km: 150 x 120 km
RELAX = 5.0                                     # km boundary relaxation band
NEST_LONLAT = (-106.14, -105.64, 35.48, 35.95)   # W, E, S, N: candidate 500 m nest (2:1 from 1 km)
NEST_DX = 0.5                                     # km
NEST_RELAX = 2.5                                  # km: 5 nest cells
MARGIN = 35.0                                   # km of frame beyond the domain
FX, FY = DOM_HX + MARGIN, DOM_HY + MARGIN
FIG_W = 12.0
FIG_H = FIG_W * FY / FX
PX_W = 2400
PX_H = int(round(PX_W * FY / FX))

PLACE_INK = fs.cat(0, 3)
SNOTEL_C, ASOS_C = fs.cat(1, 3), fs.cat(2, 3)
HALO = [pe.withStroke(linewidth=4, foreground="white")]


# ---------------------------------------------------------------------------------------------- terrain
def _tiles(zoom):
    return RAW / f"terrarium_z{zoom}"


def _tile(zxy):
    zoom, x, y = zxy
    _tiles(zoom).mkdir(parents=True, exist_ok=True)
    p = _tiles(zoom) / f"{x}_{y}.png"
    if not p.exists():
        url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{zoom}/{x}/{y}.png"
        for attempt in range(5):
            try:
                with urllib.request.urlopen(url, timeout=60) as r:
                    data = r.read()
                break
            except Exception:  # noqa: BLE001
                if attempt == 4:
                    raise
                time.sleep(3 * 2 ** attempt)
        tmp = p.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.rename(p)
    return p


def _tx(lon, zoom=ZOOM):
    return (np.asarray(lon) + 180) / 360 * 2 ** zoom * 256


def _ty(lat, zoom=ZOOM):
    return (1 - np.arcsinh(np.tan(np.deg2rad(lat))) / np.pi) / 2 * 2 ** zoom * 256


def pixel_grid():
    """Projected km and lon/lat at the centres of the map's PX_H x PX_W pixels, top row first."""
    xs = (np.arange(PX_W) + .5) / PX_W * 2 * FX - FX
    ys = FY - (np.arange(PX_H) + .5) / PX_H * 2 * FY
    X, Y = np.meshgrid(xs, ys)
    lon, lat = PROJ(X * 1e3, Y * 1e3, inverse=True)
    return xs, ys, lon, lat


def _decode(p):
    a = np.asarray(Image.open(p).convert("RGB"), np.float32)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def _fix_corrupt(mosaic, zoom, x0, y0):
    """Some source tiles hold a corrupt block (z11 425/796 and z12 851/1592, at Culebra Peak, mix +32767/-32768
    spikes with wrong in-range values). Each block of out-of-range pixels, grown by 4 px, is replaced from the
    clean parent tile one zoom out, upsampled bilinearly."""
    from scipy.ndimage import find_objects, label, zoom as upsample
    bad = (mosaic > 4500) | (mosaic < -500)
    if not bad.any():
        return mosaic, 0
    fix = np.zeros_like(bad)
    for sl in find_objects(label(bad)[0]):
        r0, r1 = max(sl[0].start - 4, 0), min(sl[0].stop + 4, bad.shape[0])
        c0, c1 = max(sl[1].start - 4, 0), min(sl[1].stop + 4, bad.shape[1])
        fix[r0:r1, c0:c1] = True
    for ty in range(fix.shape[0] // 256):
        for tx in range(fix.shape[1] // 256):
            blk = fix[ty * 256:(ty + 1) * 256, tx * 256:(tx + 1) * 256]
            if not blk.any():
                continue
            x, y = x0 + tx, y0 + ty
            parent = _decode(_tile((zoom - 1, x // 2, y // 2)))
            assert parent.max() < 4500 and parent.min() > -500, "parent tile is corrupt too"
            q = parent[(y % 2) * 128:(y % 2 + 1) * 128, (x % 2) * 128:(x % 2 + 1) * 128]
            up = upsample(q, 2, order=1)
            sub = mosaic[ty * 256:(ty + 1) * 256, tx * 256:(tx + 1) * 256]
            sub[blk] = up[blk]
    return mosaic, int(fix.sum())


def dem(lon, lat, zoom=ZOOM):
    _tiles(zoom).mkdir(parents=True, exist_ok=True)
    pad = .02
    x0, x1 = int(_tx(lon.min() - pad, zoom) // 256), int(_tx(lon.max() + pad, zoom) // 256)
    y0, y1 = int(_ty(lat.max() + pad, zoom) // 256), int(_ty(lat.min() - pad, zoom) // 256)
    jobs = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    with ThreadPoolExecutor(8) as ex:
        list(ex.map(_tile, [(zoom, x, y) for x, y in jobs]))
    mosaic = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256), np.float32)
    for x, y in jobs:
        mosaic[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = _decode(_tiles(zoom) / f"{x}_{y}.png")
    mosaic, fixed = _fix_corrupt(mosaic, zoom, x0, y0)
    rows, cols = _ty(lat, zoom) - y0 * 256 - .5, _tx(lon, zoom) - x0 * 256 - .5
    z = map_coordinates(mosaic, [rows, cols], order=1)
    assert 900 < np.percentile(z, 1) and z.min() > 900 and z.max() < 4400, (np.percentile(z, 1), z.min(), z.max())
    return z, len(jobs)


def hillshade(z, dx_m, az=315, alt=42, zf=1.6):
    gy, gx = np.gradient(z * zf, dx_m)          # rows run north to south
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, gy)                # direction the slope faces, 0 = north, clockwise positive
    a, h = np.deg2rad(az), np.deg2rad(alt)
    s = np.sin(h) * np.cos(slope) + np.cos(h) * np.sin(slope) * np.cos(a - aspect)
    return np.clip(s, 0, 1)


def relief_rgb(z, shade):
    dark, light = np.array([.62, .60, .56]), np.array([.975, .968, .952])
    t = np.clip((shade - .25) / (.80 - .25), 0, 1)[..., None] ** .9
    base = dark + (light - dark) * t
    stops = np.array([1400, 2000, 2500, 2900, 3300, 3900.])
    tint = np.array([[1.00, .990, .965], [.990, .980, .950], [.950, .957, .920], [.905, .932, .912],
                     [.880, .912, .940], [.950, .968, .985]])
    f = np.stack([np.interp(z, stops, tint[:, k]) for k in range(3)], -1)
    return np.clip(base * f, 0, 1)


def nest_bounds(south=None):
    """x0, x1, y0, y1 (km) of the nest: a rectangle in the domain's projection whose E-W sides sit on NEST_LONLAT's
    meridians at the nest's middle latitude and N-S sides on its parallels at the middle longitude."""
    w, e, s, n = NEST_LONLAT
    s = s if south is None else south
    lonc, latc = (w + e) / 2, (s + n) / 2
    return (PROJ(w, latc)[0] / 1e3, PROJ(e, latc)[0] / 1e3, PROJ(lonc, s)[1] / 1e3, PROJ(lonc, n)[1] / 1e3)


# ---------------------------------------------------------------------------------------------- vectors
def places():
    r = shapefile.Reader(str(RAW / "tiger" / "tl_2024_35_place.shp"))
    out = []
    for sr in r.iterShapeRecords():
        d = sr.record.as_dict()
        pts = np.asarray(sr.shape.points)
        if not len(pts):
            continue
        x, y = PROJ(pts[:, 0], pts[:, 1])
        x, y = x / 1e3, y / 1e3
        if x.max() < -FX or x.min() > FX or y.max() < -FY or y.min() > FY:
            continue
        incorporated = d["CLASSFP"].startswith("C")
        if not incorporated and d["ALAND"] < 15e6 and d["NAME"] not in LABELS:
            continue
        parts = list(sr.shape.parts) + [len(pts)]
        verts, codes = [], []
        for a, b in zip(parts[:-1], parts[1:]):
            ring = np.c_[x[a:b], y[a:b]]
            verts += ring.tolist()
            codes += [MPath.MOVETO] + [MPath.LINETO] * (len(ring) - 2) + [MPath.CLOSEPOLY]
        lon, lat = float(d["INTPTLON"]), float(d["INTPTLAT"])
        out.append(dict(name=d["NAME"], incorporated=incorporated, path=MPath(verts, codes),
                        pt=np.array(PROJ(lon, lat)) / 1e3))
    return out


def peaks(z, xs, ys):
    """Name -> (x, y, elevation m) snapped to the DEM maximum within 400 m of the OSM summit."""
    q = {"Santa Fe Baldy": "Santa_Fe_Baldy", "Deception Peak": "Deception_Peak__New_Mexico",
         "Lake Peak": "Lake_Peak__New_Mexico", "Truchas Peak": "Truchas_Peak",
         "Redondo Peak": "Redondo_Peak__New_Mexico", "Sandia Crest": "Sandia_Crest"}
    out = {}
    for name, f in q.items():
        hits = json.loads((RAW / "nominatim" / f"{f}.json").read_text())
        hits = [h for h in hits if h["type"] == "peak"]
        if name == "Redondo Peak":
            hits = [h for h in hits if "Sandoval" in h["display_name"]]
        h = hits[0]
        x, y = np.array(PROJ(float(h["lon"]), float(h["lat"]))) / 1e3
        near = (np.abs(xs[None, :] - x) < .4) & (np.abs(ys[:, None] - y) < .4)
        zz = np.where(near, z, -1)
        i, j = np.unravel_index(np.argmax(zz), z.shape)
        out[name] = (float(xs[j]), float(ys[i]), float(z[i, j]))
    return out


def stations():
    doc = ROOT / "docs"
    keep = {"921", "922", "854", "708", "1254", "1083", "1173", "491"}
    snotel = []
    for s in json.loads((doc / "nm_sntl.json").read_text()):
        sid = s["stationTriplet"].split(":")[0]
        if sid in keep:
            x, y = np.array(PROJ(s["longitude"], s["latitude"])) / 1e3
            snotel.append(dict(id=sid, name=s["name"], x=x, y=y, elev_ft=s["elevation"]))
    assert len(snotel) == len(keep), [s["id"] for s in snotel]
    asos = []
    for f in json.loads((doc / "nm_asos.json").read_text())["features"]:
        sid = f["properties"]["sid"]
        if sid in {"SAF", "LAM", "LVS"}:
            lon, lat = f["geometry"]["coordinates"][:2]
            x, y = np.array(PROJ(lon, lat)) / 1e3
            asos.append(dict(id="K" + sid, x=x, y=y))
    assert len(asos) == 3
    return snotel, asos


# ---------------------------------------------------------------------------------------------- edge check
def edge_check(z, xs, ys, pk):
    X, Y = np.meshgrid(xs, ys)
    dx = xs[1] - xs[0]
    k = max(int(round(1.0 / dx)), 1)            # smooth to about the 1 km model grid before taking slopes
    z1 = uniform_filter(z, k)
    gy, gx = np.gradient(z1, dx * 1e3)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    bands = {
        "north": (Y <= DOM_HY) & (Y >= DOM_HY - 10) & (np.abs(X) <= DOM_HX),
        "south": (Y >= -DOM_HY) & (Y <= -DOM_HY + 10) & (np.abs(X) <= DOM_HX),
        "east": (X <= DOM_HX) & (X >= DOM_HX - 10) & (np.abs(Y) <= DOM_HY),
        "west": (X >= -DOM_HX) & (X <= -DOM_HX + 10) & (np.abs(Y) <= DOM_HY)}
    outside = {
        "north": (Y > DOM_HY) & (Y <= DOM_HY + 10) & (np.abs(X) <= DOM_HX + 10),
        "south": (Y < -DOM_HY) & (Y >= -DOM_HY - 10) & (np.abs(X) <= DOM_HX + 10),
        "east": (X > DOM_HX) & (X <= DOM_HX + 10) & (np.abs(Y) <= DOM_HY + 10),
        "west": (X < -DOM_HX) & (X >= -DOM_HX - 10) & (np.abs(Y) <= DOM_HY + 10)}
    res = {}
    for side in bands:
        out = {}
        for tag, m in (("inside_10km", bands[side]), ("outside_10km", outside[side])):
            i = np.argmax(np.where(m, z, -1))
            lon, lat = PROJ(X.flat[i] * 1e3, Y.flat[i] * 1e3, inverse=True)
            cell_km2 = dx * dx
            out[tag] = dict(max_elev_m=round(float(z.flat[i])), at_lat_lon=[round(lat, 3), round(lon, 3)],
                            area_above_3000m_km2=round(float((m & (z > 3000)).sum() * cell_km2), 1),
                            area_above_2700m_km2=round(float((m & (z > 2700)).sum() * cell_km2), 1),
                            max_slope_deg_1km=round(float(np.where(m, slope, 0).max()), 1),
                            relief_m=round(float(z[m].max() - z[m].min())))
        res[side] = out
    res["peaks_distance_to_nearest_edge_km"] = {
        n: round(float(min(DOM_HX - abs(x), DOM_HY - abs(y))), 1) if abs(x) <= DOM_HX and abs(y) <= DOM_HY
        else f"outside domain by {round(float(max(abs(x) - DOM_HX, abs(y) - DOM_HY)), 1)} km"
        for n, (x, y, _) in pk.items()}
    lonlat = [PROJ(sx * DOM_HX * 1e3, sy * DOM_HY * 1e3, inverse=True) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    res["domain_corners_lon_lat"] = [[round(a, 3), round(b, 3)] for a, b in lonlat]
    return res


# ---------------------------------------------------------------------------------------------- drawing
LABELS = {  # place name in TIGER -> (label, dx pt, dy pt, ha, weight)
    "Santa Fe": ("Santa Fe", 4, 14, "center", "bold"),
    "Albuquerque": ("Albuquerque", 0, 0, "center", "bold"),
    "Española": ("Española", -10, 0, "right", "normal"),
    "Los Alamos": ("Los Alamos", 10, 30, "center", "normal"),
    "White Rock": ("White Rock", -8, -12, "right", "normal"),
    "Las Vegas": ("Las Vegas", 0, -16, "center", "normal"),
    "Pecos": ("Pecos", 20, -4, "left", "normal"),
    "Eldorado at Santa Fe": ("Eldorado", 0, 6, "center", "normal"),
    "Pojoaque": ("Pojoaque", 4, -16, "center", "normal"),
    "Chimayo": ("Chimayó", 10, 4, "left", "normal"),
    "Bernalillo": ("Bernalillo", 10, -18, "left", "normal"),
    "Rio Rancho": ("Rio Rancho", 0, 0, "center", "normal"),
    "Taos": ("Taos", 0, 12, "center", "normal"),
}
PEAK_LABELS = {  # name -> (label, dx pt, dy pt, ha)
    "Santa Fe Baldy": ("Santa Fe Baldy", 9, 6, "left"),
    "Deception Peak": ("Deception & Lake Peak", 10, -8, "left"),
    "Truchas Peak": ("Truchas Peak", 9, 4, "left"),
    "Redondo Peak": ("Redondo Peak", 9, -4, "left"),
    "Sandia Crest": ("Sandia Crest", 9, -2, "left"),
}
PEAK_LABELS_STATIONS = {  # overrides when stations are drawn (Wesner Springs sits east of the summit)
    "Deception Peak": ("Deception & Lake Peak", 14, -24, "left"),
}
SNOTEL_LABELS = {  # id -> (dx pt, dy pt, ha)
    "921": (8, -8, "left"), "922": (-8, -10, "right"), "854": (8, 2, "left"), "708": (-8, -6, "right"),
    "1254": (8, 0, "left"), "1083": (8, 0, "left"), "1173": (-8, 0, "right"), "491": (8, 0, "left")}
ASOS_LABELS = {"KSAF": (8, 5, "left"), "KLAM": (0, 14, "center"), "KLVS": (-8, 8, "right")}


def rect(ax, cx, cy, hx, hy, **kw):
    ax.add_patch(Rectangle((cx - hx, cy - hy), 2 * hx, 2 * hy, fill=False, **kw))


def furniture(ax):
    # scale bar, bottom left; the projection's scale is within 0.1% of true over this frame, checked below
    x0, y0, km = -FX + 8, FY - 12, 20.0
    lon0, lat0 = PROJ(x0 * 1e3, y0 * 1e3, inverse=True)
    lon1, lat1 = PROJ((x0 + km) * 1e3, y0 * 1e3, inverse=True)
    ground = GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3
    assert abs(ground - km) / km < .003, ground
    ax.plot([x0, x0 + km], [y0, y0], color=fs.INK2, lw=2.4, solid_capstyle="butt", zorder=9)
    for xx in (x0, x0 + km):
        ax.plot([xx, xx], [y0 - .9, y0 + .9], color=fs.INK2, lw=2.4, zorder=9)
    ax.text(x0 + km / 2, y0 + 2.2, "20 km", ha="center", va="bottom", fontsize=fs.BASE * .75, color=fs.INK2,
            zorder=9, path_effects=HALO)
    # north arrow, rotated to true north at its own position
    xn, yn = x0 + km + 12, y0 - 4
    lon, lat = PROJ(xn * 1e3, yn * 1e3, inverse=True)
    x2, y2 = np.array(PROJ(lon, lat + .05)) / 1e3
    ang = np.arctan2(x2 - xn, y2 - yn)
    L = 9.0
    ax.annotate("", xy=(xn + L * np.sin(ang), yn + L * np.cos(ang)), xytext=(xn, yn),
                arrowprops=dict(arrowstyle="-|>", lw=1.6, color=fs.INK2, mutation_scale=22), zorder=9)
    ax.text(xn + (L + 1.2) * np.sin(ang), yn + (L + 1.2) * np.cos(ang), "N", ha="center", va="bottom",
            fontsize=fs.BASE * .75, color=fs.INK2, zorder=9, path_effects=HALO)


def draw(rgb, pls, pk, out_png, show_stations, qa_extra):
    fs.configure()
    fig = plt.figure(figsize=(FIG_W, FIG_H), dpi=fs.DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.imshow(rgb, extent=(-FX, FX, -FY, FY), origin="upper", interpolation="lanczos", zorder=0)
    ax.set_xlim(-FX, FX)
    ax.set_ylim(-FY, FY)
    ax.set_aspect("equal")
    ax.axis("off")

    for p in pls:
        ax.add_patch(PathPatch(p["path"], facecolor=PLACE_INK, alpha=.20 if p["incorporated"] else .14,
                               edgecolor="none", zorder=2))
        ax.add_patch(PathPatch(p["path"], facecolor="none", edgecolor=PLACE_INK, lw=.9 if p["incorporated"] else .6,
                               alpha=.85, zorder=2.1))

    # relaxation band: the ring between the domain edge and 5 km inside it
    ring = MPath.make_compound_path(
        MPath([(-DOM_HX, -DOM_HY), (DOM_HX, -DOM_HY), (DOM_HX, DOM_HY), (-DOM_HX, DOM_HY), (-DOM_HX, -DOM_HY)],
              [1, 2, 2, 2, 79]),
        MPath([(-DOM_HX + RELAX, -DOM_HY + RELAX), (-DOM_HX + RELAX, DOM_HY - RELAX),
               (DOM_HX - RELAX, DOM_HY - RELAX), (DOM_HX - RELAX, -DOM_HY + RELAX),
               (-DOM_HX + RELAX, -DOM_HY + RELAX)], [1, 2, 2, 2, 79]))
    ax.add_patch(PathPatch(ring, facecolor=fs.INK, alpha=.10, edgecolor="none", zorder=3))
    rect(ax, 0, 0, DOM_HX, DOM_HY, edgecolor=fs.INK, lw=2.6, zorder=4)
    nx0, nx1, ny0, ny1 = nest_bounds()
    rect(ax, (nx0 + nx1) / 2, (ny0 + ny1) / 2, (nx1 - nx0) / 2, (ny1 - ny0) / 2, edgecolor=fs.INK, lw=2.0,
         linestyle=(0, (5, 3)), zorder=4)

    for p in pls:
        if p["name"] in LABELS:
            lab, dx, dy, ha, w = LABELS[p["name"]]
            ax.annotate(lab, p["pt"], xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                        fontsize=fs.BASE * (.9 if w == "bold" else .78), color=fs.INK,
                        fontweight="semibold" if w == "bold" else "normal", path_effects=HALO, zorder=7)

    for name, (x, y, _) in pk.items():
        if name not in PEAK_LABELS:
            continue
        lab, dx, dy, ha = (PEAK_LABELS_STATIONS if show_stations else {}).get(name, PEAK_LABELS[name])
        ax.plot(x, y, marker="^", ms=9, color=fs.INK, mec="white", mew=1.0, zorder=6)
        ax.annotate(lab, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                    fontsize=fs.BASE * .72, color=fs.INK2, fontstyle="italic", path_effects=HALO, zorder=7)
        if abs(dy) > 15:   # leader drawn on its own so the text gate measures the label alone
            ax.annotate("", (x, y), xytext=(dx - 2 if ha == "left" else dx + 2, dy), textcoords="offset points",
                        arrowprops=dict(arrowstyle="-", lw=.9, color=fs.INK2, shrinkA=0, shrinkB=6), zorder=6.8)

    handles = [Line2D([], [], color=fs.INK, lw=2.6, label="1 km domain"),
               Patch(facecolor=fs.INK, alpha=.10, edgecolor="none", label="5 km boundary zone"),
               Line2D([], [], color=fs.INK, lw=2.0, linestyle=(0, (5, 3)), label="Candidate 500 m nest"),
               Patch(facecolor=PLACE_INK, alpha=.25, edgecolor=PLACE_INK, label="City or town"),
               Line2D([], [], marker="^", ms=9, color=fs.INK, mec="white", lw=0, label="Peak")]
    if show_stations:
        snotel, asos = stations()
        for s in snotel:
            ax.plot(s["x"], s["y"], marker="o", ms=10, color=SNOTEL_C, mec="white", mew=1.3, zorder=6.5)
            dx, dy, ha = SNOTEL_LABELS[s["id"]]
            ax.annotate(s["id"], (s["x"], s["y"]), xytext=(dx, dy), textcoords="offset points", ha=ha,
                        va="center", fontsize=fs.BASE * .72, color=SNOTEL_C, fontweight="semibold",
                        path_effects=HALO, zorder=7)
        for s in asos:
            ax.plot(s["x"], s["y"], marker="s", ms=9, color=ASOS_C, mec="white", mew=1.3, zorder=6.5)
            dx, dy, ha = ASOS_LABELS[s["id"]]
            ax.annotate(s["id"], (s["x"], s["y"]), xytext=(dx, dy), textcoords="offset points", ha=ha,
                        va="center", fontsize=fs.BASE * .72, color=fs.INK, fontweight="semibold",
                        path_effects=HALO, zorder=7)
        handles += [Line2D([], [], marker="o", ms=10, color=SNOTEL_C, mec="white", lw=0, label="SNOTEL"),
                    Line2D([], [], marker="s", ms=9, color=ASOS_C, mec="white", lw=0, label="Airport (ASOS)")]
    # two-column key in the strip below the domain's south edge, clear of the outline and of every label
    leg = ax.legend(handles=handles, loc="lower right", bbox_to_anchor=(.992, .006), ncol=2,
                    fontsize=fs.BASE * .72, frameon=True, framealpha=.9, facecolor="white", edgecolor="none",
                    borderpad=.6, handlelength=2.2, labelspacing=.42, columnspacing=1.6, labelcolor=fs.INK)
    leg.set_zorder(10)
    furniture(ax)
    fig.canvas.draw()
    rend = fig.canvas.get_renderer()
    kb = leg.get_window_extent(rend)
    south_px = ax.transData.transform((0, -DOM_HY))[1]
    assert kb.y1 < south_px - 6, ("key reaches the domain outline", kb.y1, south_px)
    own = set(map(id, leg.get_texts()))
    for t in ax.texts:
        if id(t) in own or not t.get_text().strip():
            continue
        tb = t.get_window_extent(rend)
        hit = min(kb.x1, tb.x1) - max(kb.x0, tb.x0) > 0 and min(kb.y1, tb.y1) - max(kb.y0, tb.y0) > 0
        assert not hit, ("key covers a label", t.get_text())

    try:
        qa = fs.text_gate(fig)
    except AssertionError as e:          # still write the render so the round can be inspected; final must pass
        qa = {"text_gate_FAILED": str(e)}
        if STRICT:
            raise
    out_png = Path(out_png)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=fs.DPI)
    plt.close(fig)
    with Image.open(out_png) as im:
        assert im.width == 2400, im.size
        qa["saved_px"] = list(im.size)
    qa.update(qa_extra)
    print(json.dumps({"figure": str(out_png), **qa}))
    return qa


STRICT = "--draft" not in sys.argv


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    outdir = Path(args[0]) if args else ROOT / "figures"
    xs, ys, lon, lat = pixel_grid()
    z, ntiles = dem(lon, lat)
    dx_m = (xs[1] - xs[0]) * 1e3
    rgb = relief_rgb(z, hillshade(z, dx_m))
    pls = places()
    pk = peaks(z, xs, ys)
    ec = edge_check(z, xs, ys, pk)
    ec["peaks_snapped"] = {n: dict(elev_m=round(e), elev_ft=round(e * 3.28084)) for n, (_, _, e) in pk.items()}
    ec["frame_km"] = [2 * FX, 2 * FY]
    ec["dem"] = f"Terrarium z{ZOOM}, {ntiles} tiles, sampled at {dx_m:.0f} m"
    outdir.mkdir(parents=True, exist_ok=True)
    (outdir / "domain_edge_check.json").write_text(json.dumps(ec, indent=1) + "\n")
    extra = dict(places_drawn=len(pls))
    draw(rgb, pls, pk, outdir / "domain_relief.png", False, extra)
    draw(rgb, pls, pk, outdir / "domain_relief_stations.png", True, extra)


if __name__ == "__main__":
    main()
