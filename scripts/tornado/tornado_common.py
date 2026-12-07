"""Shared helpers for the Santa Fe tornado (24 Oct 2026) figures: map projection and frames, pale relief, the
surveyed path, the WOOF domain boxes, Santa Fe city limits (TIGER 2024), scale bar, north arrow, MDT labels.

House rules: /home/christopherren/figure_and_cartography_guidelines.md (Inter, PNG 2400 px, no headline or
source line, viridis for sequential data, scale bar + N arrow, previous renders kept in previous/).
"""
from __future__ import annotations

import concurrent.futures as cf
import importlib.util
import io
import json
import math
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, "/home/christopherren/aeromancy_p1b_figures_20261020")
import figstyle as fs  # noqa: E402  (Inter registration, text_gate, save -> previous/)

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager  # noqa: E402
from matplotlib import patheffects as pe  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from PIL import Image  # noqa: E402
from pyproj import Geod, Proj  # noqa: E402
from scipy.ndimage import map_coordinates  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "data" / "tornado"
RAW = ROOT / "data" / "raw" / "tornado"
OUT = ROOT / "figures" / "tornado"
TIGER = ROOT / "data" / "raw" / "tiger" / "tl_2024_35_place.shp"

_spec = importlib.util.spec_from_file_location("hrrr_check", Path(__file__).with_name("hrrr_check.py"))
hc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hc)

INK, INK2, INK3 = fs.INK, fs.INK2, fs.INK3
FONT_DIR = Path("/home/christopherren/aeromancy_p1b_figures_20261020/fonts")
GEOD = Geod(ellps="WGS84")
MDT = hc.MDT

# map projection: Lambert conformal centred on the 333 m nest, so north is up at the centre
NB = hc.nest_box()                                    # lat0, lat1, lon0, lon1
PB = hc.parent_box()
LATC, LONC = (NB[0] + NB[1]) / 2, (NB[2] + NB[3]) / 2
PM = Proj(proj="lcc", lat_1=LATC, lat_2=LATC, lat_0=LATC, lon_0=LONC, ellps="WGS84")


def xy(lon, lat):
    x, y = PM(np.asarray(lon, float), np.asarray(lat, float))
    return np.asarray(x) / 1e3, np.asarray(y) / 1e3


def lonlat(x, y):
    lo, la = PM(np.asarray(x, float) * 1e3, np.asarray(y, float) * 1e3, inverse=True)
    return np.asarray(lo), np.asarray(la)


def box_xy(box, n=60):
    """Outline of a lat/lon box as a projected polyline (edges follow parallels and meridians)."""
    la0, la1, lo0, lo1 = box
    lo = np.r_[np.linspace(lo0, lo1, n), np.full(n, lo1), np.linspace(lo1, lo0, n), np.full(n, lo0)]
    la = np.r_[np.full(n, la0), np.linspace(la0, la1, n), np.full(n, la1), np.linspace(la1, la0, n)]
    return xy(lo, la)


def frame_around(box, margin_km):
    x, y = box_xy(box)
    return x.min() - margin_km, x.max() + margin_km, y.min() - margin_km, y.max() + margin_km


FRAME = frame_around(PB, 6.0)                         # every per-cycle panel: the 1 km parent + 6 km
PATH_XY = xy([hc.PATH_START[1], hc.PATH_END[1]], [hc.PATH_START[0], hc.PATH_END[0]])


# ---------------------------------------------------------------------------------------------- type
def configure(base=18):
    fs.configure(base)


def font(size, weight="Regular"):
    f = FONT_DIR / f"Inter-{weight}.ttf"
    assert f.is_file(), f
    return font_manager.FontProperties(fname=str(f), size=size)


def halo(w=3.0, color="white"):
    return [pe.withStroke(linewidth=w, foreground=color)]


def mdt(t, fmt="%-I:%M %p"):
    if not isinstance(t, datetime):
        t = datetime.fromtimestamp(float(t), timezone.utc)
    return t.astimezone(MDT).strftime(fmt).replace("AM", "am").replace("PM", "pm")


def run_label(c: datetime):
    s = c.astimezone(MDT).strftime("%-I %p run").replace("AM", "am").replace("PM", "pm")
    return "Noon run" if s.startswith("12 pm") else s


# ---------------------------------------------------------------------------------------------- relief
TERR = RAW / "terrarium_z9"
ZOOM = 9


def _tile(x, y):
    TERR.mkdir(parents=True, exist_ok=True)
    p = TERR / f"{x}_{y}.png"
    if not p.exists():
        url = f"https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{ZOOM}/{x}/{y}.png"
        b = urllib.request.urlopen(urllib.request.Request(url, headers=hc.UA), timeout=60).read()
        assert b[:8] == b"\x89PNG\r\n\x1a\n", url
        p.write_bytes(b)
    return p


def _decode(p):
    a = np.asarray(Image.open(p).convert("RGB"), float)
    return a[..., 0] * 256 + a[..., 1] + a[..., 2] / 256 - 32768


def dem_on(lon, lat):
    """Terrarium z9 elevation (m), bilinear at the given lon/lat arrays."""
    n = 2 ** ZOOM
    tx = (lon + 180) / 360 * n
    ty = (1 - np.log(np.tan(np.radians(lat)) + 1 / np.cos(np.radians(lat))) / np.pi) / 2 * n
    x0, x1, y0, y1 = int(tx.min()), int(tx.max()), int(ty.min()), int(ty.max())
    jobs = [(x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    with cf.ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda j: _tile(*j), jobs))
    mos = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256))
    for x, y in jobs:
        mos[(y - y0) * 256:(y - y0 + 1) * 256, (x - x0) * 256:(x - x0 + 1) * 256] = _decode(TERR / f"{x}_{y}.png")
    z = map_coordinates(mos, [(ty - y0) * 256 - .5, (tx - x0) * 256 - .5], order=1, mode="nearest")
    assert 900 < np.percentile(z, 1) and z.max() < 4400, (np.percentile(z, 1), z.max())
    return z


def relief(frame, dx_km=0.4):
    """Warm pale hillshade (#c9c4b8 shadow -> #f5f2ec light) on the map's own grid; returns rgb and extent."""
    x0, x1, y0, y1 = frame
    xs = np.arange(x0, x1 + dx_km, dx_km)
    ys = np.arange(y1, y0 - dx_km, -dx_km)                     # rows north -> south
    X, Y = np.meshgrid(xs, ys)
    lo, la = lonlat(X, Y)
    z = dem_on(lo, la)
    gy, gx = np.gradient(z * 2.0, dx_km * 1e3)
    gy = -gy                                                   # rows run north to south
    slope = np.arctan(np.hypot(gx, gy))
    aspect = np.arctan2(-gx, -gy)
    az, alt = np.radians(315), np.radians(42)
    s = np.clip(np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect), 0, 1)
    dark, light = np.array([0xc9, 0xc4, 0xb8]) / 255, np.array([0xf5, 0xf2, 0xec]) / 255
    t = np.clip((s - .30) / (.80 - .30), 0, 1)[..., None]
    rgb = dark + (light - dark) * t
    return rgb, (xs[0] - dx_km / 2, xs[-1] + dx_km / 2, ys[-1] - dx_km / 2, ys[0] + dx_km / 2), z


# ---------------------------------------------------------------------------------------------- city limits
def city_path():
    import shapefile
    r = shapefile.Reader(str(TIGER))
    for sr in r.iterShapeRecords():
        d = sr.record.as_dict()
        if d["NAME"] == "Santa Fe" and d["CLASSFP"].startswith("C"):
            pts = np.asarray(sr.shape.points)
            x, y = xy(pts[:, 0], pts[:, 1])
            parts = list(sr.shape.parts) + [len(pts)]
            verts, codes = [], []
            for a, b in zip(parts[:-1], parts[1:]):
                verts += np.c_[x[a:b], y[a:b]].tolist()
                codes += [MPath.MOVETO] + [MPath.LINETO] * (b - a - 2) + [MPath.CLOSEPOLY]
            return MPath(verts, codes), (float(d["INTPTLON"]), float(d["INTPTLAT"]))
    raise AssertionError("Santa Fe (incorporated place) not found in TIGER 2024")


# ---------------------------------------------------------------------------------------------- grids
def cell_corners_hrrr(d):
    """Projected corners of HRRR cells from the native LCC x/y (3 km), so cells are drawn exactly."""
    meta = json.loads((DATA / "hrrr_2026102415.json").read_text())
    hp = Proj(meta["proj"])
    x, y = d["x"], d["y"]
    xe = np.r_[x[0] - 1500, (x[:-1] + x[1:]) / 2, x[-1] + 1500]
    ye = np.r_[y[0] - 1500, (y[:-1] + y[1:]) / 2, y[-1] + 1500]
    XE, YE = np.meshgrid(xe, ye)
    lo, la = hp(XE, YE, inverse=True)
    lo = np.where(lo > 180, lo - 360, lo)
    # check: centres of the native grid reproduce the stored lat/lon
    loc, lac = hp(*np.meshgrid(x, y), inverse=True)
    loc = np.where(loc > 180, loc - 360, loc)
    assert np.abs(lac - d["lat"]).max() < 2e-3 and np.abs(loc - d["lon"]).max() < 2e-3
    return xy(lo, la)


def cell_corners_latlon(la, lo):
    dla, dlo = la[1] - la[0], lo[1] - lo[0]
    lae = np.r_[la - dla / 2, la[-1] + dla / 2]
    loe = np.r_[lo - dlo / 2, lo[-1] + dlo / 2]
    LO, LA = np.meshgrid(loe, lae)
    return xy(LO, LA)


# ---------------------------------------------------------------------------------------------- furniture
def map_axes(fig, rect, frame):
    ax = fig.add_axes(rect)
    ax.set_xlim(frame[0], frame[1])
    ax.set_ylim(frame[2], frame[3])
    ax.set_aspect("equal")
    ax.set_axis_off()
    return ax


def draw_relief(ax, frame, cache={}):
    key = tuple(round(v, 3) for v in frame)
    if key not in cache:
        cache[key] = relief(frame)
    rgb, ext, _ = cache[key]
    ax.imshow(rgb, extent=ext, interpolation="bilinear", zorder=0, aspect=ax.get_aspect())
    ax.set_xlim(frame[0], frame[1])
    ax.set_ylim(frame[2], frame[3])


def draw_context(ax, city, k=1.0, parent=True, circle=True, path=True):
    if parent:
        x, y = box_xy(PB)
        ax.plot(x, y, color=INK2, lw=1.0 * k, ls=(0, (5, 3)), zorder=6)
    x, y = box_xy(NB)
    ax.plot(x, y, color=INK, lw=1.1 * k, zorder=6)
    if city is not None:
        from matplotlib.patches import PathPatch
        ax.add_patch(PathPatch(city, facecolor="none", edgecolor=INK2, lw=.7 * k, zorder=6))
    if circle:
        mid = ((hc.PATH_START[0] + hc.PATH_END[0]) / 2, (hc.PATH_START[1] + hc.PATH_END[1]) / 2)
        az = np.linspace(0, 360, 181)
        lo, la, _ = GEOD.fwd(np.full_like(az, mid[1]), np.full_like(az, mid[0]), az, np.full_like(az, hc.SEARCH_KM * 1e3))
        cx, cy = xy(lo, la)
        ax.plot(cx, cy, color=INK, lw=.9 * k, ls=(0, (1.2, 2.2)), zorder=6)
    if path:
        px, py = PATH_XY
        ax.plot(px, py, color="white", lw=6.5 * k, solid_capstyle="round", zorder=8)
        ax.plot(px, py, color=INK, lw=3.2 * k, solid_capstyle="round", zorder=9)


def map_factor(frame):
    xc, yc = (frame[0] + frame[1]) / 2, (frame[2] + frame[3]) / 2
    a = lonlat(xc - .5, yc)
    b = lonlat(xc + .5, yc)
    return 1.0 / (GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3)


def scale_bar(ax, frame, km, x_frac=.05, y_frac=.05, k=1.0, fs_pt=14):
    """Geodesic scale bar in data units (projected km x map factor), checked against a geodesic length."""
    mf = map_factor(frame)
    x0 = frame[0] + x_frac * (frame[1] - frame[0])
    y0 = frame[2] + y_frac * (frame[3] - frame[2])
    L = km * mf
    a, b = lonlat(x0, y0), lonlat(x0 + L, y0)
    ground = GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3
    assert abs(ground - km) / km < .003, (ground, km)
    ax.plot([x0, x0 + L], [y0, y0], color=INK2, lw=2.0 * k, solid_capstyle="butt", zorder=12,
            path_effects=halo(4 * k))
    t = ax.text(x0 + L / 2, y0 + .018 * (frame[3] - frame[2]), f"{km:g} km", ha="center", va="bottom",
                color=INK2, fontproperties=font(fs_pt), zorder=12, path_effects=halo(3))
    return ground, t


def north_arrow(ax, frame, x_frac=.93, y_frac=.06, length_frac=.09, k=1.0, fs_pt=14):
    xc, yc = (frame[0] + frame[1]) / 2, (frame[2] + frame[3]) / 2
    lo, la = lonlat(xc, yc)
    nx, ny = xy(lo, la + .05)
    ang = float(np.degrees(np.arctan2(nx - xc, ny - yc)))
    assert abs(ang) < .5, ang                                  # lon_0 is the frame centre: north is up
    x = frame[0] + x_frac * (frame[1] - frame[0])
    y = frame[2] + y_frac * (frame[3] - frame[2])
    L = length_frac * (frame[3] - frame[2])
    ax.annotate("", xy=(x, y + L), xytext=(x, y), zorder=12,
                arrowprops=dict(arrowstyle="-|>", lw=1.4 * k, color=INK2, mutation_scale=13 * k))
    ax.text(x, y + L * 1.08, "N", ha="center", va="bottom", color=INK2, fontproperties=font(fs_pt, "SemiBold"),
            zorder=12, path_effects=halo(3))
    return ang


def stepped(levels, cmap_lo=0.0, cmap_hi=0.92):
    """Discrete viridis classes for the given level edges (last class open-ended)."""
    from matplotlib.colors import BoundaryNorm, ListedColormap
    n = len(levels)
    cols = matplotlib.colormaps["viridis"](np.linspace(cmap_lo, cmap_hi, n))
    cm = ListedColormap(cols[:-1])
    cm.set_over(cols[-1])
    return cm, BoundaryNorm(levels, n - 1)


def load_analysis():
    return json.loads((DATA / "analysis.json").read_text())


def key_scale_north(kax, x_in, y_in, km, frame, panel_w_in, fs_pt=14, note="every map", arrow_in=.42):
    """Scale bar and north arrow drawn in a key axes whose units are inches, for small multiples that share
    `frame` at `panel_w_in` inches wide: bar length = km x map factor / frame width x panel width; north is up in
    every panel (asserted by north_arrow's check at the frame centre)."""
    mf = map_factor(frame)
    xc, yc = (frame[0] + frame[1]) / 2, (frame[2] + frame[3]) / 2
    a, b = lonlat(xc - km * mf / 2, yc), lonlat(xc + km * mf / 2, yc)
    ground = GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3
    assert abs(ground - km) / km < .003, (ground, km)
    lo, la = lonlat(xc, yc)
    nx, ny = xy(lo, la + .05)
    assert abs(np.degrees(np.arctan2(nx - xc, ny - yc))) < .5
    L = km * mf / (frame[1] - frame[0]) * panel_w_in
    kax.plot([x_in, x_in + L], [y_in, y_in], color=INK2, lw=2.0, solid_capstyle="butt")
    for xx in (x_in, x_in + L):
        kax.plot([xx, xx], [y_in, y_in + .07], color=INK2, lw=1.3)
    kax.text(x_in + L / 2, y_in + .10, f"{km:g} km", ha="center", va="bottom", color=INK2,
             fontproperties=font(fs_pt))
    ax_x = x_in + L + .45
    kax.annotate("", xy=(ax_x, y_in + arrow_in), xytext=(ax_x, y_in - .02),
                 arrowprops=dict(arrowstyle="-|>", lw=1.3, color=INK2, mutation_scale=12))
    kax.text(ax_x, y_in + arrow_in + .04, "N", ha="center", va="bottom", color=INK2, fontproperties=font(fs_pt, "SemiBold"))
    if note:
        kax.text(ax_x + .30, y_in + .10, note, ha="left", va="bottom", color=INK2, fontproperties=font(fs_pt))
    return L, ground


def save(fig, name):
    """figstyle.save keeps only the last render in previous/; keep every round by archiving the current PNG under
    previous/<name>_<file mtime>.png first."""
    png = OUT / f"{name}.png"
    if png.exists():
        prev = OUT / "previous"
        prev.mkdir(parents=True, exist_ok=True)
        stamp = datetime.fromtimestamp(png.stat().st_mtime).strftime("%Y%m%d_%H%M%S")
        png.rename(prev / f"{name}_{stamp}.png")
    return fs.save(fig, name, OUT)


def ramp_key(kax, x0, y0, length, thick, vertical, cmap, lo, hi, ticks, fs_pt=14):
    """Key for a 1-unit-bin colour ramp (e.g. the NWS reflectivity scale) in inch units: one band per bin from lo to
    hi, tick labels at `ticks` (bin edges)."""
    n = hi - lo
    step = length / n
    for j in range(n):
        col = cmap(j)
        if vertical:
            kax.add_patch(plt.Rectangle((x0, y0 + j * step), thick, step * 1.02, color=col, lw=0))
        else:
            kax.add_patch(plt.Rectangle((x0 + j * step, y0), step * 1.02, thick, color=col, lw=0))
    for t in ticks:
        p = (t - lo) * step
        if vertical:
            kax.plot([x0 + thick, x0 + thick + .06], [y0 + p, y0 + p], color=INK2, lw=1.0)
            kax.text(x0 + thick + .12, y0 + p, f"{t:g}", va="center", ha="left", fontproperties=font(fs_pt),
                     color=INK2)
        else:
            kax.plot([x0 + p, x0 + p], [y0, y0 - .06], color=INK2, lw=1.0)
            kax.text(x0 + p, y0 - .10, f"{t:g}", va="top", ha="center", fontproperties=font(fs_pt), color=INK2)


def corners_from_centres(lat, lon):
    """Projected cell corners for a curvilinear grid given its cell-centre lat/lon (e.g. WRF XLAT/XLONG): interior
    corners are the mean of the four surrounding centres, edges are extrapolated linearly."""
    X, Y = xy(lon, lat)
    def ext(a):
        a = np.concatenate([2 * a[:1] - a[1:2], a, 2 * a[-1:] - a[-2:-1]], axis=0)
        a = np.concatenate([2 * a[:, :1] - a[:, 1:2], a, 2 * a[:, -1:] - a[:, -2:-1]], axis=1)
        return 0.25 * (a[:-1, :-1] + a[1:, :-1] + a[:-1, 1:] + a[1:, 1:])
    return ext(X), ext(Y)


NEST_FRAME = frame_around(NB, 2.0)                    # the 333 m nest + 2 km


def woof(tag, dom):
    return np.load(DATA / f"woof_{tag}_{dom}.npz")


def woof_analysis():
    return json.loads((DATA / "woof_analysis.json").read_text())


def obs_track():
    A = load_analysis()
    tr = A["mrms"]["track"]
    t = np.array([datetime.fromisoformat(p["utc"]).timestamp() for p in tr])
    return t, np.array([p["lat"] for p in tr]), np.array([p["lon"] for p in tr])


def draw_obs_track(ax, k=1.0, hours=True, color=INK):
    t, la, lo = obs_track()
    x, y = xy(lo, la)
    ax.plot(x, y, color="white", lw=4.0 * k, zorder=10, solid_capstyle="round")
    ax.plot(x, y, color=color, lw=1.6 * k, zorder=11, solid_capstyle="round")
    if hours:
        for h in range(21, 27):
            hh = datetime(2026, 10, 24 if h < 24 else 25, h % 24, 0, tzinfo=timezone.utc).timestamp()
            if t[0] + 900 <= hh <= t[-1]:
                ax.plot(np.interp(hh, t, x), np.interp(hh, t, y), "o", ms=6 * k, mfc="white", mec=color, mew=1.3,
                        zorder=12)
    return t, x, y


def draw_grid_edge(ax, lat, lon, frame, k=1.0):
    """Outline of a model grid (from its cell-centre lat/lon) as a neutral dashed line, if any of it is in the frame.
    Returns True when drawn."""
    edge_lat = np.r_[lat[0, :], lat[:, -1], lat[-1, ::-1], lat[::-1, 0]]
    edge_lon = np.r_[lon[0, :], lon[:, -1], lon[-1, ::-1], lon[::-1, 0]]
    x, y = xy(edge_lon, edge_lat)
    inside = (x > frame[0]) & (x < frame[1]) & (y > frame[2]) & (y < frame[3])
    if not inside.any():
        return False
    ax.plot(x, y, color=INK2, lw=1.0 * k, ls=(0, (5, 3)), zorder=6)
    return True


RUN_INFO = {"tor23": {"hrrr": "2026102423", "label": "5 pm run"}, "tor21": {"hrrr": "2026102421", "label": "3 pm run"}}


def shade_outside_grid(ax, lat, lon, frame, color="#d9d6cf", alpha=.85):
    """Pale grey over the part of the frame outside a model grid (no data must not look like no echo)."""
    from matplotlib.patches import PathPatch
    ex, ey = xy(np.r_[lon[0, :], lon[:, -1], lon[-1, ::-1], lon[::-1, 0]],
                np.r_[lat[0, :], lat[:, -1], lat[-1, ::-1], lat[::-1, 0]])
    inside = (ex > frame[0]) & (ex < frame[1]) & (ey > frame[2]) & (ey < frame[3])
    if not inside.any():
        return False
    outer = [(frame[0], frame[2]), (frame[1], frame[2]), (frame[1], frame[3]), (frame[0], frame[3]), (frame[0], frame[2])]
    verts = outer + list(zip(ex[::-1], ey[::-1])) + [(ex[-1], ey[-1])]
    codes = [MPath.MOVETO] + [MPath.LINETO] * 3 + [MPath.CLOSEPOLY] + [MPath.MOVETO] + \
        [MPath.LINETO] * (len(ex) - 1) + [MPath.CLOSEPOLY]
    ax.add_patch(PathPatch(MPath(verts, codes), facecolor=color, edgecolor="none", alpha=alpha, zorder=5))
    return True
