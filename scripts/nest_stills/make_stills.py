"""Showpiece stills from the 333 m WOOF nest over Santa Fe (nest B, HRRR 00 UTC 6 Dec 2026, 15 h).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/make_stills.py [--round N] [--only hero,...]
        [--strict]

Guidance followed: /home/christopherren/figure_and_cartography_guidelines.md, ~/.agents/rules/figure-and-cartography.md,
~/.agents/skills/figure-and-cartography/SKILL.md, and the approved "A showpiece" treatment in
scripts/forecast_maps/make_maps.py (warm pale hillshade #b5b0a4 -> #f2efe9, field at 88 % alpha, ink labels with white
halos, scale bar and north arrow, computed label placement, Inter, no headline or source line).

Figures (desktop 12 in / 2400 px, phone 5 in / 1080 px):
  hero        333 m 2 m temperature at the coldest frame (lowest domain-mean T2), viridis
  hero_nws    the same field in the NWS NDFD temperature classes (web/v2/nws_colors.json)
  resolution  HRRR 3 km, WOOF 1 km, WOOF 333 m at the coldest frame's hour, native cells, nearest-cell
  wind        333 m 10 m wind speed + streamlines at the windiest frame (highest domain p95 speed) and the coldest frame
  oblique     terrain from the 30 m DEM, 333 m temperature draped, seen from the southwest (desktop only)
Every number is computed here from the files at render time; numbers.json records them.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "scripts", ROOT / "scripts" / "map_styles", ROOT / "scripts" / "forecast_maps",
          Path("/home/christopherren/aeromancy_p1b_figures_20261020")):
    sys.path.insert(0, str(p))
import figstyle as fs  # noqa: E402  (text_gate, Inter registration)
import plot_domain as pdm  # noqa: E402  (Terrarium DEM, hillshade, TIGER, GEOD)
import common as cm  # noqa: E402  (place_label, label_line, contour_lines, OFFSETS)
import make_maps as mm  # noqa: E402  (font, halo, palette constants of the approved showpiece)

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, Normalize, to_rgb  # noqa: E402
from matplotlib.patches import PathPatch, Polygon, Rectangle  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from matplotlib.transforms import Bbox  # noqa: E402
from PIL import Image  # noqa: E402
from pyproj import Proj  # noqa: E402
from scipy.ndimage import gaussian_filter, map_coordinates, uniform_filter  # noqa: E402

OUT = ROOT / "figures" / "nest_stills"
PREV = OUT / "previous"
CACHE = ROOT / "data" / "nest_stills"
D02 = ROOT / "pilot" / "nest_b" / "nest_b_d02_sfc.npz"
D01 = ROOT / "pilot" / "nest_b" / "nest_b_d01_sfc.npz"
TOML = ROOT / "pilot" / "nest_b" / "sf_nest_b.toml"
HRRR = ROOT / "data" / "hrrr" / "hrrr_2026120600_sfc.npz"
NWS = ROOT / "web" / "v2" / "nws_colors.json"
RAW = pdm.RAW

INK, INK2, INK3 = mm.INK, mm.INK2, mm.INK3
LAND_LO, LAND_HI = mm.LAND_LO, mm.LAND_HI
ALPHA = mm.ALPHA                                         # 0.88, the approved showpiece opacity
VIRIDIS = matplotlib.colormaps["viridis"]
MPH = 2.2369363
DEM_DX = .03                                             # km: the 30 m DEM the hillshade is computed on
DEM_ZOOM = 13                                            # Terrarium zoom 13 (~15 m pixels here), sampled at 30 m
SUN_AZ, SUN_ALT, RELIEF_EXAG = 315.0, 42.0, 1.6
LOW_RELIEF = (12.0, 60.0)                                # m: local relief s.d. where the shade goes soft -> crisp
CALM_MS = 1.0                                            # m/s: streamlines stop in calmer (smoothed) air
HERO_ISO = "25"                                         # light isoline: separates the city and mesas from the colder basins
RELIEF = .30                                             # terrain shade folded into the field (flat ground = 1)
R_WRF = 6370000.0                                        # WRF's sphere radius for its map projection


def k_f(t_k):
    return np.asarray(t_k, float) * 9 / 5 - 459.67


def minus(s):
    return s.replace("-", "−")


# ---------------------------------------------------------------------------------------------- projection + grids
CFG = tomllib.loads(TOML.read_text())
_P = CFG["projection"]
assert _P["map_proj"] == "lambert", _P
PM = Proj(proj="lcc", lat_1=_P["truelat1"], lat_2=_P["truelat2"], lat_0=_P["ref_lat"], lon_0=_P["stand_lon"],
          R=R_WRF)
HRRR_PROJ = Proj("+proj=lcc +lat_0=38.5 +lon_0=-97.5 +lat_1=38.5 +lat_2=38.5 +R=6371229 +units=m +no_defs")
DOMS = {d["grid_id"]: d for d in CFG["domain"]}


class Grid:
    """A regular grid in its own projection, fitted from its cell-centre latitudes and longitudes."""

    def __init__(self, name, lat, lon, proj, dx_km):
        self.name, self.proj, self.dx = name, proj, dx_km
        x, y = proj(lon.astype(float), lat.astype(float))
        x, y = x / 1e3, y / 1e3
        ddx, ddy = np.diff(x, axis=1), np.diff(y, axis=0)
        assert abs(ddx.mean() - dx_km) < 2e-3 * dx_km and ddx.std() < 5e-3 * dx_km, (name, ddx.mean(), ddx.std())
        assert abs(abs(ddy.mean()) - dx_km) < 2e-3 * dx_km and ddy.std() < 5e-3 * dx_km, (name, ddy.mean())
        self.sy = float(np.sign(ddy.mean()))              # +1: row 0 is the south row
        ii, jj = np.mgrid[0:x.shape[0], 0:x.shape[1]]
        self.x0 = float((x - jj * dx_km).mean())
        self.y0 = float((y - self.sy * ii * dx_km).mean())
        self.fit_err_m = float(max(np.abs(x - self.x0 - jj * dx_km).max(),
                                   np.abs(y - self.y0 - self.sy * ii * dx_km).max()) * 1e3)
        assert self.fit_err_m < 5, (name, self.fit_err_m)
        self.shape = x.shape

    def frac(self, X, Y):
        """Fractional (row, col) of map points (model-projection km)."""
        if self.proj is PM:
            gx, gy = X, Y
        else:
            lon, lat = PM(X * 1e3, Y * 1e3, inverse=True)
            gx, gy = self.proj(lon, lat)
            gx, gy = gx / 1e3, gy / 1e3
        return (gy - self.y0) / (self.sy * self.dx), (gx - self.x0) / self.dx

    def sample(self, field, X, Y, how):
        fi, fj = self.frac(X, Y)
        ny, nx = self.shape
        assert fi.min() > -.5 - 1e-6 and fj.min() > -.5 - 1e-6 and fi.max() < ny - .5 + 1e-6 \
            and fj.max() < nx - .5 + 1e-6, (self.name, "grid must cover the frame")
        if how == "nearest":                                 # the cell that contains the point: native cells
            return np.asarray(field, float)[np.clip(np.rint(fi).astype(int), 0, ny - 1),
                                            np.clip(np.rint(fj).astype(int), 0, nx - 1)]
        return map_coordinates(np.asarray(field, float), [fi, fj], order=1, mode="nearest")


def utc(name):
    s = str(name).split("_", 2)[2]
    return datetime.strptime(s, "%Y-%m-%d_%H_%M_%S")


def mst(t, day=True):
    m = t - timedelta(hours=7)
    h = m.hour % 12 or 12
    hm = f"{h}" if m.minute == 0 else f"{h}:{m.minute:02d}"
    s = f"{hm} {'am' if m.hour < 12 else 'pm'}"
    return f"{s} MST, {m:%a} {m.day} {m:%b}" if day else s


def load():
    d2, d1, hr = np.load(D02), np.load(D01), np.load(HRRR)
    for d in (d2, d1):
        for k in ("XLAT", "XLONG", "HGT", "COSALPHA", "SINALPHA"):
            assert np.abs(d[k] - d[k][0]).max() == 0, k             # static fields really are static
        for k in ("T2", "U10", "V10", "HGT"):
            assert np.isfinite(d[k]).all(), k
    t2 = [utc(f) for f in d2["files"]]
    t1 = [utc(f) for f in d1["files"]]
    assert all(str(f).startswith("wrfout_d02_") for f in d2["files"]) and all(str(f).startswith("wrfout_d01_")
                                                                                 for f in d1["files"])
    assert t2[0] == datetime(2026, 12, 6, 0) and t2[-1] == datetime(2026, 12, 6, 15) and len(t2) == 61
    assert all((b - a) == timedelta(minutes=15) for a, b in zip(t2, t2[1:]))
    meta = json.loads(str(hr["meta"]))
    assert meta["cycle"] == "2026-12-06T00" and meta["units"]["t2"] == "K", meta
    g2 = Grid("WOOF 333 m", d2["XLAT"][0], d2["XLONG"][0], PM, DOMS[2]["dx"] / 1e3 if "dx" in DOMS[2] else
              DOMS[1]["dx"] / DOMS[2]["parent_grid_ratio"] / 1e3)
    g1 = Grid("WOOF 1 km", d1["XLAT"][0], d1["XLONG"][0], PM, DOMS[1]["dx"] / 1e3)
    gh = Grid("HRRR 3 km", hr["lat"], hr["lon"], HRRR_PROJ, 3.0)
    assert g2.shape == (DOMS[2]["ny"], DOMS[2]["nx"]) and g1.shape == (DOMS[1]["ny"], DOMS[1]["nx"])
    for k in ("T2", "U10", "V10"):
        assert d2[k].shape == (61, *g2.shape) and d1[k].shape == (len(t1), *g1.shape)
    return d2, d1, hr, t2, t1, g2, g1, gh, meta


D2, D1, HR, T2UTC, T1UTC, G2, G1, GH, HMETA = load()
# the frame: the 333 m domain's outer cell edges
X0, X1 = G2.x0 - G2.dx / 2, G2.x0 + (G2.shape[1] - .5) * G2.dx
Y0, Y1 = G2.y0 - G2.dx / 2, G2.y0 + (G2.shape[0] - .5) * G2.dx
FW, FH = X1 - X0, Y1 - Y0
XC2 = G2.x0 + np.arange(G2.shape[1]) * G2.dx            # 333 m cell centres, south row first
YC2 = G2.y0 + np.arange(G2.shape[0]) * G2.dx


# ---------------------------------------------------------------------------------------------- frames by rule
def frames():
    t = k_f(D2["T2"])
    dmean = t.reshape(len(t), -1).mean(1)
    ca, sa = D2["COSALPHA"][0].astype(float), D2["SINALPHA"][0].astype(float)
    spd = np.hypot(D2["U10"].astype(float), D2["V10"].astype(float)) * MPH     # rotation keeps the speed
    p95 = np.percentile(spd.reshape(len(spd), -1), 95, axis=1)
    cold = int(np.argmin(dmean))
    windy = int(np.argmax(p95))
    cold_h = T2UTC[cold].replace(minute=0) + (timedelta(hours=1) if T2UTC[cold].minute >= 30 else timedelta(0))
    return dict(cold=cold, windy=windy, dmean=dmean, p95=p95, cold_hour=cold_h, ca=ca, sa=sa)


FR = frames()


def earth_wind(i):
    """Grid-relative U10, V10 -> earth-relative (east, north), m/s, as WRF defines COSALPHA/SINALPHA."""
    u, v = D2["U10"][i].astype(float), D2["V10"][i].astype(float)
    ca, sa = FR["ca"], FR["sa"]
    return u * ca - v * sa, v * ca + u * sa


def map_wind(ue, ve):
    """Earth-relative -> components along the map's x and y, from the map projection's own north direction."""
    lon, lat = PM(*np.meshgrid(XC2 * 1e3, YC2 * 1e3), inverse=True)
    x0, y0 = PM(lon, lat)
    x1, y1 = PM(lon, lat + .01)
    th = np.arctan2(x1 - x0, y1 - y0)                    # clockwise angle of true north from the map's +y
    return ue * np.cos(th) + ve * np.sin(th), -ue * np.sin(th) + ve * np.cos(th)


# ---------------------------------------------------------------------------------------------- terrain
_DEM = {}


def dem30():
    """30 m DEM (m) on the model projection, top row first, a little beyond the frame; x, y centres (km)."""
    if "z" not in _DEM:
        CACHE.mkdir(parents=True, exist_ok=True)
        f = CACHE / "dem30_model_proj.npz"
        xs = np.arange(X0 - .3 + DEM_DX / 2, X1 + .3, DEM_DX)
        ys = np.arange(Y1 + .3 - DEM_DX / 2, Y0 - .3, -DEM_DX)
        if f.exists():
            z = np.load(f)["z"]
            assert z.shape == (len(ys), len(xs))
        else:
            XX, YY = np.meshgrid(xs, ys)
            lon, lat = PM(XX * 1e3, YY * 1e3, inverse=True)
            z, _ = pdm.dem(lon, lat, zoom=DEM_ZOOM)
            z = z.astype(np.float32)
            np.savez_compressed(f, z=z)
        _DEM.update(z=z.astype(float), xs=xs, ys=ys)
        crisp = pdm.hillshade(_DEM["z"], DEM_DX * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=RELIEF_EXAG)
        soft = pdm.hillshade(gaussian_filter(_DEM["z"], 3.0), DEM_DX * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=RELIEF_EXAG)
        zz = _DEM["z"]                                   # local relief: s.d. of height in a 1 km window
        rel = np.sqrt(np.clip(uniform_filter(zz ** 2, 33) - uniform_filter(zz, 33) ** 2, 0, None))
        w = np.clip((rel - LOW_RELIEF[0]) / (LOW_RELIEF[1] - LOW_RELIEF[0]), 0, 1)[...]
        w = gaussian_filter(w, 8)
        _DEM["shade"] = soft + w * (crisp - soft)        # crisp in the mountains, softened on the flats
        _DEM["relief_sd"], _DEM["crisp_w"] = rel, w
    return _DEM


def on_dem(arr, X, Y, order=1):
    d = dem30()
    return map_coordinates(arr, [(d["ys"][0] - Y) / DEM_DX, (X - d["xs"][0]) / DEM_DX], order=order, mode="nearest")


def base_rgb(X, Y):
    """The approved warm pale hillshade: shade through #b5b0a4 -> #f2efe9, 85 % strength (make_maps.hillshade_rgb)."""
    s = on_dem(dem30()["shade"], X, Y)
    t = np.clip((s - .15) / (.95 - .15), 0, 1)
    ramp = LinearSegmentedColormap.from_list("land", [LAND_LO, LAND_HI])
    return .85 * ramp(t)[..., :3] + .15, s


def compose(field_rgb, X, Y, alpha=ALPHA, relief=0.0):
    """Field over the hillshade at `alpha`; `relief` > 0 also multiplies a soft terrain shade into the field
    (flat ground = 1, so a flat cell keeps its key colour)."""
    b, s = base_rgb(X, Y)
    out = alpha * field_rgb + (1 - alpha) * b
    if relief:
        f = np.clip(s / np.sin(np.radians(SUN_ALT)), 0, 1.3)
        out = out * (1 - relief + relief * f[..., None])
    return np.clip(out, 0, 1)


def flat_ground_rgb():
    """What the land under the field looks like on flat ground (shade = sin of the sun altitude)."""
    t = np.clip((np.sin(np.radians(SUN_ALT)) - .15) / (.95 - .15), 0, 1)
    return .85 * np.array(LinearSegmentedColormap.from_list("land", [LAND_LO, LAND_HI])(t)[:3]) + .15


def as_on_map(rgb, base=None):
    """Key colours as a flat cell shows them on the map: the field at ALPHA over the flat-ground land."""
    base = flat_ground_rgb() if base is None else base
    return ALPHA * np.asarray(rgb) + (1 - ALPHA) * base


def pixel_xy(nx, ny):
    xs = X0 + (np.arange(nx) + .5) / nx * FW
    ys = Y1 - (np.arange(ny) + .5) / ny * FH
    return np.meshgrid(xs, ys)


def ax_pixels(fig, ax):
    bb = ax.get_position()
    W, H = fig.get_size_inches() * fig.dpi
    return int(round(bb.width * W)), int(round(bb.height * H))


# ---------------------------------------------------------------------------------------------- colour scales
class Scale:
    def __init__(self, kind, lo, hi, step, units, classes=None):
        self.kind, self.lo, self.hi, self.step, self.units, self.classes = kind, lo, hi, step, units, classes

    cmap = None                                            # optional continuous colormap (default viridis)

    def rgb(self, v):
        v = np.asarray(v, float)
        if self.cmap is not None:
            return np.asarray(self.cmap(np.clip((v - self.lo) / (self.hi - self.lo), 0, 1)))[..., :3]
        if not self.classes:
            return np.asarray(VIRIDIS(np.clip((v - self.lo) / (self.hi - self.lo), 0, 1)))[..., :3]
        cols = np.array([to_rgb(c["color"]) for c in self.classes])
        edges = np.array([c["lo"] for c in self.classes] + [self.classes[-1]["hi"]], float)
        k = np.clip(np.searchsorted(edges, v, side="right") - 1, 0, len(cols) - 1)
        return cols[k]

    def ticks(self):
        return list(np.arange(np.ceil(self.lo / self.step) * self.step, self.hi + 1e-9, self.step))


def temp_scale(values, kind="viridis"):
    """viridis: limits fitted to the data, rounded out to whole degrees F (ticks every 5 F inside them).
    stepped: 5 F classes spanning the data, each the viridis colour of its class middle. nws: NDFD classes."""
    vmin, vmax = min(float(v.min()) for v in values), max(float(v.max()) for v in values)
    if kind == "viridis":
        return Scale("viridis", float(np.floor(vmin)), float(np.ceil(vmax)), 5, "°F")
    lo, hi = float(np.floor(vmin / 5) * 5), float(np.ceil(vmax / 5) * 5)
    if kind == "stepped":
        b = np.arange(lo, hi + 1e-9, 5)
        n = len(b) - 1
        cl = [dict(lo=float(b[j]), hi=float(b[j + 1]), color=matplotlib.colors.to_hex(VIRIDIS((j + .5) / n)))
              for j in range(n)]
        return Scale("stepped", lo, hi, 5, "°F", classes=cl)
    t = json.loads(NWS.read_text())["tables"]["t2"]
    cl = [c for c in t["classes"] if c["hi"] > lo and c["lo"] < hi]
    assert cl[0]["lo"] <= lo and cl[-1]["hi"] >= hi, "NWS classes must cover the data"
    return Scale("nws", cl[0]["lo"], cl[-1]["hi"], 5, "°F", classes=cl)


# ---------------------------------------------------------------------------------------------- places
def _nom(f, kind):
    hits = [h for h in json.loads((RAW / "nominatim" / f"{f}.json").read_text()) if h.get("type") == kind]
    assert hits, (f, kind)
    return float(hits[0]["lon"]), float(hits[0]["lat"]), hits[0]["display_name"]


def xy(lon, lat):
    x, y = PM(lon, lat)
    return float(x) / 1e3, float(y) / 1e3


def snap_peak(lon, lat, r=.15):
    d = dem30()
    x, y = xy(lon, lat)
    near = (np.abs(d["xs"][None, :] - x) < r) & (np.abs(d["ys"][:, None] - y) < r)
    i, j = np.unravel_index(np.argmax(np.where(near, d["z"], -1)), d["z"].shape)
    return float(d["xs"][j]), float(d["ys"][i]), float(d["z"][i, j])


TIGER_TOWNS = {"Tesuque": "Tesuque", "Pojoaque": "Pojoaque", "La Cienega": "La Cienega",
               "Eldorado at Santa Fe": "Eldorado", "Glorieta": "Glorieta", "Pecos": "Pecos", "Lamy": "Lamy",
               "Agua Fria": "Agua Fria", "Nambe": "Nambe"}


def places():
    """name -> dict(x, y, kind, src). Towns: TIGER 2024 interior points. Santa Fe: OSM 'The Santa Fe Plaza'.
    Ski Santa Fe: OSM sports centre (the base area). Peaks: OSM summits snapped to the 30 m DEM high point."""
    import shapefile
    out = {}
    lo, la, dn = _nom("Santa_Fe_Plaza", "park")
    assert "The Santa Fe Plaza" in dn, dn
    out["Santa Fe"] = dict(xy=xy(lo, la), kind="city", src="OSM The Santa Fe Plaza")
    r = shapefile.Reader(str(RAW / "tiger" / "tl_2024_35_place.shp"))
    city_path = None
    for sr in r.iterShapeRecords():
        d = sr.record.as_dict()
        if d["NAME"] in TIGER_TOWNS and TIGER_TOWNS[d["NAME"]] not in out:
            out[TIGER_TOWNS[d["NAME"]]] = dict(xy=xy(float(d["INTPTLON"]), float(d["INTPTLAT"])), kind="town",
                                               src=f"TIGER 2024 {d['NAME']} interior point")
        if d["NAME"] == "Santa Fe" and d["CLASSFP"].startswith("C"):
            pts = np.asarray(sr.shape.points)
            x, y = PM(pts[:, 0], pts[:, 1])
            x, y = x / 1e3, y / 1e3
            parts = list(sr.shape.parts) + [len(pts)]
            verts, codes = [], []
            for a, b in zip(parts[:-1], parts[1:]):
                verts += np.c_[x[a:b], y[a:b]].tolist()
                codes += [MPath.MOVETO] + [MPath.LINETO] * (b - a - 2) + [MPath.CLOSEPOLY]
            city_path = MPath(verts, codes)
    lo, la, dn = _nom("Ski_Santa_Fe", "sports_centre")
    out["Ski Santa Fe"] = dict(xy=xy(lo, la), kind="ski", src="OSM Ski Santa Fe (sports centre, base area)")
    for n, f in (("Santa Fe Baldy", "Santa_Fe_Baldy"), ("Lake Peak", "Lake_Peak__New_Mexico")):
        lo, la, dn = _nom(f, "peak")
        x, y, z = snap_peak(lo, la)
        out[n] = dict(xy=(x, y), kind="peak", src=f"OSM {n}, snapped to the 30 m DEM high point", elev_m=z)
    for n, p in out.items():
        x, y = p["xy"]
        assert X0 < x < X1 and Y0 < y < Y1, (n, "outside the frame")
    assert city_path is not None
    return out, city_path


PLACES, CITY = places()
LABELS = {  # which places each map names, in priority order
    "hero": ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado", "La Cienega",
             "Pojoaque", "Glorieta", "Pecos"],
    "hero_phone": ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado", "La Cienega"],
    "panel": ["Santa Fe", "Santa Fe Baldy", "Ski Santa Fe", "Eldorado"],
    "panel_small": ["Santa Fe", "Santa Fe Baldy"],
}


def draw_places(ax, names, k, city=True, marks_only=()):
    """Markers then labels, each label placed at the first offset clear of all other text and every marker."""
    style = {"city": ("o", 6.2), "town": ("o", 4.4), "peak": ("^", 7.2), "ski": ("D", 4.8)}
    if city:
        ax.add_patch(PathPatch(CITY, facecolor="none", edgecolor=INK, lw=.7 * k + .2, alpha=.4, zorder=8))
    pts = []
    for n in names:
        p = PLACES[n]
        m, ms = style[p["kind"]]
        ms = ms * k + 1.4
        ax.plot([p["xy"][0]], [p["xy"][1]], marker=m, ms=ms, color=INK, mec="white", mew=.9 * k + .2, ls="none",
                zorder=19)
        pts.append((n, *p["xy"], p["kind"], ms))
    fig = ax.figure
    fig.canvas.draw()
    boxes = {}
    for n, x, y, kind, ms in pts:
        cx, cy = ax.transData.transform((x, y))
        r = ms / 2 * fig.dpi / 72 + 2
        boxes[n] = Bbox.from_extents(cx - r, cy - r, cx + r, cy + r)
    offs = [(o[0] * (k * .85 + .15), o[1] * (k * .85 + .15), o[2], o[3]) for o in cm.OFFSETS]
    missed = []
    for n, x, y, kind, ms in pts:
        if n in marks_only:
            continue
        if kind == "peak":
            fp, col = mm.font(13.4 * k + 1.1), INK
        elif kind == "city":
            fp, col = mm.font(16.0 * k + 1.2, "SemiBold"), INK
        else:
            fp, col = mm.font(13.4 * k + 1.1), INK
        avoid = [b for o, b in boxes.items() if o != n]
        t = cm.place_label(ax, n, x, y, fp, col, halo_fx=mm.halo(3.0 * k + .5), offsets=offs, avoid=avoid)
        if t is None:
            missed.append(n)
    return missed


# ---------------------------------------------------------------------------------------------- isolines
def isolines(ax, field_fine, xs, ys, levels, k, labels=True):
    """Lines traced on the field after light smoothing (Gaussian, sigma 0.25 km), rings < 3 km long dropped.
    Display generalisation only: the fill keeps every value."""
    drawn = {}
    sm = gaussian_filter(field_fine, sigma=.25 / (xs[1] - xs[0]))
    for lev, col, lw, lab in levels:
        segs = cm.contour_lines(xs, ys, sm, lev, min_len=3.0)
        for s in segs:
            ax.plot(s[:, 0], s[:, 1], color=col, lw=lw * k + .25, zorder=7, solid_capstyle="round",
                    solid_joinstyle="round")
        drawn[lev] = segs
        if labels and segs:
            placed = 0
            for s in sorted(segs, key=lambda q: -np.hypot(*np.diff(q, axis=0).T).sum()):
                if placed >= 2:
                    break
                t = cm.label_line(ax, s, lab, col, mm.font(11.5 * k + 1.0, "SemiBold"), mm.halo(2.6 * k + .5))
                if t is not None:
                    t.set_zorder(24)
                    placed += 1
    return drawn


# ---------------------------------------------------------------------------------------------- furniture
def map_factor():
    """Projection km per ground km at the map centre (geodesic, WGS84), and its spread over the frame."""
    out = []
    for x, y in ((0, 0), (X0, Y0), (X1, Y0), (X0, Y1), (X1, Y1), ((X0 + X1) / 2, (Y0 + Y1) / 2)):
        a = PM((x - .5) * 1e3, y * 1e3, inverse=True)
        b = PM((x + .5) * 1e3, y * 1e3, inverse=True)
        out.append(1.0 / (pdm.GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3))
    return out[-1], (min(out), max(out))


MF, MF_RANGE = map_factor()


def scale_bar(kax, x0_in, y_in, km, map_w_in, k, color=INK2):
    """Bar of `km` ground km drawn in inch units: projection length = km x map factor, checked geodesically."""
    proj_km = km * MF
    xc, yc = (X0 + X1) / 2, (Y0 + Y1) / 2
    a = PM((xc - proj_km / 2) * 1e3, yc * 1e3, inverse=True)
    b = PM((xc + proj_km / 2) * 1e3, yc * 1e3, inverse=True)
    ground = pdm.GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3
    assert abs(ground - km) / km < .002, (ground, km)
    L = proj_km / FW * map_w_in
    lw = 1.6 * k + .4
    kax.plot([x0_in, x0_in + L], [y_in, y_in], color=color, lw=lw, solid_capstyle="butt", zorder=5)
    for xx in (x0_in, x0_in + L / 2, x0_in + L):
        kax.plot([xx, xx], [y_in, y_in + .07 * k + .02], color=color, lw=lw * .65, zorder=5)
    kax.text(x0_in + L / 2, y_in - .06 * k - .02, f"{km:g} km", ha="center", va="top", color=color,
             fontproperties=mm.font(12.8 * k + 1.0))
    return L, ground


def north_arrow(kax, x_in, y_in, length_in, k, color=INK2):
    xc, yc = (X0 + X1) / 2, (Y0 + Y1) / 2
    lon, lat = PM(xc * 1e3, yc * 1e3, inverse=True)
    nx, ny = np.array(PM(lon, lat + .05)) / 1e3
    ang = float(np.degrees(np.arctan2(nx - xc, ny - yc)))
    assert abs(ang) < 1.0, ang                              # lon_0 is the domain centre: north is up
    a = np.radians(ang)
    kax.annotate("", xy=(x_in + length_in * np.sin(a), y_in + length_in * np.cos(a)), xytext=(x_in, y_in),
                 arrowprops=dict(arrowstyle="-|>", lw=1.2 * k + .2, color=color, mutation_scale=12 * k + 4))
    kax.text(x_in + (length_in + .04) * np.sin(a), y_in + length_in + .04, "N", ha="center", va="bottom",
             color=color, fontproperties=mm.font(12.8 * k + 1.0, "SemiBold"))
    return ang


def inch_axes(fig, x0, y0, w, h):
    W, H = fig.get_size_inches()
    a = fig.add_axes([x0 / W, y0 / H, w / W, h / H])
    a.set_xlim(0, w)
    a.set_ylim(0, h)
    a.set_axis_off()
    return a


def key_bar(kax, scale, x0, y0, length, thick, k, vertical, label_ink=None, saturate_hi=False, base=None, fmt=None,
            saturate_lo=False):
    """Continuous or stepped key in inch units, in the colours a flat cell shows on the map. Ticks every
    scale.step; 32 F marked in ink when it lies inside the key."""
    t = np.linspace(0, 1, 600)
    vals = scale.lo + t * (scale.hi - scale.lo)
    rgb = as_on_map(scale.rgb(vals), base)
    fp = mm.font(12.8 * k + 1.0)
    if vertical:
        kax.imshow(rgb[::-1, None, :], extent=(x0, x0 + thick, y0, y0 + length), aspect="auto",
                   interpolation="nearest", zorder=2)
    else:
        kax.imshow(rgb[None, :, :], extent=(x0, x0 + length, y0, y0 + thick), aspect="auto",
                   interpolation="nearest", zorder=2)
    if scale.classes:                                      # thin white gaps between classes
        for c in scale.classes[1:]:
            f = (c["lo"] - scale.lo) / (scale.hi - scale.lo)
            if vertical:
                kax.plot([x0, x0 + thick], [y0 + f * length] * 2, color="white", lw=1.0 * k + .2, zorder=3)
            else:
                kax.plot([x0 + f * length] * 2, [y0, y0 + thick], color="white", lw=1.0 * k + .2, zorder=3)
    for v in scale.ticks():
        f = (v - scale.lo) / (scale.hi - scale.lo)
        lab = fmt(v) if fmt else minus(f"{v:g}")
        if vertical:
            kax.text(x0 + thick + .07 * k + .02, y0 + f * length, lab, ha="left", va="center", color=INK2,
                     fontproperties=fp)
        else:
            kax.text(x0 + f * length, y0 - .05 * k - .02, lab, ha="center", va="top", color=INK2, fontproperties=fp)
    if label_ink and scale.lo < 32 < scale.hi:
        f = (32 - scale.lo) / (scale.hi - scale.lo)
        e = .05 * k + .015
        fpi = mm.font(12.8 * k + 1.0, "SemiBold")
        if vertical:
            yy = y0 + f * length
            kax.plot([x0 - e, x0 + thick + e], [yy, yy], color=INK, lw=1.5 * k + .3, zorder=5, solid_capstyle="butt")
            kax.text(x0 - e - .05, yy, "32°F", ha="right", va="center", color=INK, fontproperties=fpi)
        else:
            xx = x0 + f * length
            kax.plot([xx, xx], [y0 - e, y0 + thick + e], color=INK, lw=1.5 * k + .3, zorder=5, solid_capstyle="butt")
            kax.text(xx, y0 + thick + e + .03, "32°F", ha="center", va="bottom", color=INK, fontproperties=fpi)
    if saturate_lo and not vertical:
        tri = thick * .9
        kax.add_patch(Polygon([(x0, y0), (x0 - tri, y0 + thick / 2), (x0, y0 + thick)], closed=True,
                              facecolor=as_on_map(scale.rgb(scale.lo), base), edgecolor="none"))
    if saturate_hi:
        tri = thick * .9
        if vertical:
            kax.add_patch(Polygon([(x0, y0 + length), (x0 + thick / 2, y0 + length + tri), (x0 + thick, y0 + length)],
                                  closed=True, facecolor=as_on_map(scale.rgb(scale.hi), base), edgecolor="none"))
        else:
            kax.add_patch(Polygon([(x0 + length, y0), (x0 + length + tri, y0 + thick / 2), (x0 + length, y0 + thick)],
                                  closed=True, facecolor=as_on_map(scale.rgb(scale.hi), base), edgecolor="none"))


def map_axes(fig, x0, y0, w):
    h = w * FH / FW
    a = inch_axes(fig, x0, y0, w, h)
    a.set_xlim(X0, X1)
    a.set_ylim(Y0, Y1)
    a.set_aspect("equal")
    return a, h


def show(ax, rgb):
    ax.imshow(rgb, extent=(X0, X1, Y0, Y1), origin="upper", interpolation="nearest", zorder=1,
              aspect=ax.get_aspect())
    ax.set_xlim(X0, X1)
    ax.set_ylim(Y0, Y1)


def field_image(fig, ax, grid, field, scale, how, relief=0.0):
    nx, ny = ax_pixels(fig, ax)
    X, Y = pixel_xy(nx, ny)
    v = grid.sample(field, X, Y, how)
    return compose(scale.rgb(v), X, Y, relief=relief), v, X, Y


def fine_field(grid, field, dx=.1):
    """The field bilinear on a 100 m grid (top row first), for isolines."""
    xs = np.arange(X0 + dx / 2, X1, dx)
    ys = np.arange(Y1 - dx / 2, Y0, -dx)
    X, Y = np.meshgrid(xs, ys)
    return grid.sample(field, X, Y, "bilinear"), xs, ys


# ---------------------------------------------------------------------------------------------- figures
DESK_W, PHONE_W = 12.0, 5.0
DESK_DPI, PHONE_DPI = 200, 216


def hero(phone, mode="viridis", relief=0.0, iso=()):
    nws = mode != "viridis"                                # no 32 F mark on class keys
    i = FR["cold"]
    t = k_f(D2["T2"][i])
    scale = temp_scale([t], mode)
    when = mst(T2UTC[i])
    k = .56 if phone else 1.0
    if phone:
        top, key_h = .62, 1.0
        W = PHONE_W
        mh = W * FH / FW
        H = top + mh + key_h
        fig = plt.figure(figsize=(W, H), dpi=PHONE_DPI)
        ax, _ = map_axes(fig, 0, key_h, W)
        fig.text(0, 1 - .04 / H, "Temperature", ha="left", va="top", color=INK, fontproperties=mm.font(18 * k + 1.5, "SemiBold"))
        fig.text(0, 1 - .34 / H, f"°F at {when}", ha="left", va="top", color=INK2, fontproperties=mm.font(12.8 * k + 1.0))
        kax = inch_axes(fig, 0, 0, W, key_h - .06)
        key_bar(kax, scale, .12, key_h - .38, 2.9, .13, k, False, label_ink=not nws)
        sb_L, _ = scale_bar(kax, W - 1.45, key_h - .31, 5, W, k)
        north_arrow(kax, W - .14, key_h - .52, .3, k)
        mw = W
    else:
        W, mw, gap = DESK_W, 9.35, .32
        mh = mw * FH / FW
        H = mh
        fig = plt.figure(figsize=(W, H), dpi=DESK_DPI)
        ax, _ = map_axes(fig, 0, 0, mw)
        cx = mw + gap
        cw = W - cx
        col = inch_axes(fig, cx, 0, cw, H)
        col.text(0, H - .02, "Temperature", ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
        tm, day = when.split(" MST, ")
        col.text(0, H - .46, f"{tm} MST", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        col.text(0, H - .76, day, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        kl = 5.0
        ky1 = H - 1.45
        col.text(.62, ky1 + .12, "°F", ha="left", va="bottom", color=INK2, fontproperties=mm.font(13.8, "SemiBold"))
        key_bar(col, scale, .62, ky1 - kl, kl, .26, k, True, label_ink=not nws)
        scale_bar(col, 0.02, ky1 - kl - 1.0, 5, mw, k)
        north_arrow(col, 1.95, ky1 - kl - 1.2, .42, k)
    rgb, v, X, Y = field_image(fig, ax, G2, t, scale, "bilinear", relief=relief)
    show(ax, rgb)
    fine, xs, ys = fine_field(G2, t)
    missed = draw_places(ax, LABELS["hero_phone" if phone else "hero"], k)
    if fine.max() >= 32:                                   # the ink freezing line, when any cell reaches it
        isolines(ax, fine, xs, ys, [(32, INK, 1.4, "32°F")], k)
    if iso:
        isolines(ax, fine, xs, ys, [(v, INK2, .8, f"{v:g}°F") for v in iso], k)
    return fig, dict(frame=i, utc=T2UTC[i].isoformat(), mst=when, scale=[scale.lo, scale.hi], mode=mode,
                     has_32F=bool(fine.max() >= 32), isolines=list(iso), missed_labels=missed)


def resolution(phone):
    hh = FR["cold_hour"]
    i2 = T2UTC.index(hh)
    i1 = T1UTC.index(hh)
    ih = int(round((hh - datetime(2026, 12, 6, 0)).total_seconds() / 3600))
    fields = [(GH, k_f(HR["t2"][ih]), "HRRR 3 km"), (G1, k_f(D1["T2"][i1]), "WOOF 1 km"),
              (G2, k_f(D2["T2"][i2]), "WOOF 333 m")]
    # colour limits from the values each panel actually shows inside the frame
    shown = []
    for g, f, _ in fields:
        X, Y = pixel_xy(400, int(400 * FH / FW))
        shown.append(g.sample(f, X, Y, "nearest"))
    scale = temp_scale(shown)
    when = mst(hh)
    k = .56 if phone else .74
    if phone:
        W, lab_h, gap, key_h = PHONE_W, .36, .16, 1.0
        mh = W * FH / FW
        H = 3 * (lab_h + mh) + 2 * gap + key_h
        fig = plt.figure(figsize=(W, H), dpi=PHONE_DPI)
        axes = []
        for n in range(3):
            ytop = H - n * (lab_h + mh + gap)
            ax, _ = map_axes(fig, 0, ytop - lab_h - mh, W)
            fig.text(0, (ytop - .03) / H, fields[n][2], ha="left", va="top", color=INK,
                     fontproperties=mm.font(18 * .56 + 1.5, "SemiBold"))
            axes.append(ax)
        kax = inch_axes(fig, 0, 0, W, key_h - .06)
        kax.text(0, key_h - .1, f"°F at {when}", ha="left", va="top", color=INK2, fontproperties=mm.font(12.8 * k + 1.0))
        key_bar(kax, scale, .12, key_h - .62, 2.9, .13, k, False, label_ink=True)
        scale_bar(kax, W - 1.75, key_h - .55, 10, W, k)
        north_arrow(kax, W - .14, key_h - .78, .3, k)
    else:
        W, gap, lab_h, key_h = DESK_W, .22, .44, 1.12
        mw = (W - 2 * gap) / 3
        mh = mw * FH / FW
        H = lab_h + mh + key_h
        fig = plt.figure(figsize=(W, H), dpi=DESK_DPI)
        axes = []
        for n in range(3):
            ax, _ = map_axes(fig, n * (mw + gap), key_h, mw)
            fig.text(n * (mw + gap) / W, 1 - .02 / H, fields[n][2], ha="left", va="top", color=INK,
                     fontproperties=mm.font(18.5, "SemiBold"))
            axes.append(ax)
        kax = inch_axes(fig, 0, 0, W, key_h - .1)
        kax.text(0, key_h - .14, f"°F at {when}", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        key_bar(kax, scale, .2, key_h - .72, 4.6, .2, 1.0, False, label_ink=True)
        scale_bar(kax, W - 2.3, key_h - .62, 10, mw, 1.0)
        north_arrow(kax, W - .2, key_h - .95, .42, 1.0)
    stats = {}
    for ax, (g, f, name), s in zip(axes, fields, shown):
        rgb, v, X, Y = field_image(fig, ax, g, f, scale, "nearest")
        show(ax, rgb)
        draw_places(ax, LABELS["panel_small"], k, city=False)
        stats[name] = dict(min=round(float(v.min()), 1), max=round(float(v.max()), 1),
                           p1=round(float(np.percentile(v, 1)), 1), p99=round(float(np.percentile(v, 99)), 1),
                           sd=round(float(v.std()), 2))
    return fig, dict(hour_utc=hh.isoformat(), mst=when, hrrr_lead_h=ih, d01_index=i1, d02_index=i2,
                     scale=[scale.lo, scale.hi], panels=stats)


def wind_fields():
    out = []
    for tag, i in (("windy", FR["windy"]), ("cold", FR["cold"])):
        ue, ve = earth_wind(i)
        um, vm = map_wind(ue, ve)
        out.append(dict(tag=tag, i=i, ue=ue, ve=ve, um=um, vm=vm, spd=np.hypot(ue, ve) * MPH))
    return out


def wind(phone):
    wf = wind_fields()
    hi = float(np.ceil(np.percentile(np.concatenate([w["spd"].ravel() for w in wf]), 99.5) / 5) * 5)
    scale = Scale("viridis", 0.0, hi, 5 if hi <= 40 else 10, "mph")
    sat = any(w["spd"].max() > hi for w in wf)
    labels = [f"Windiest · {mst(T2UTC[wf[0]['i']], day=False)} {(T2UTC[wf[0]['i']] - timedelta(hours=7)):%a}",
              f"Coldest · {mst(T2UTC[wf[1]['i']], day=False)} {(T2UTC[wf[1]['i']] - timedelta(hours=7)):%a}"]
    if phone:
        k = .56
        W, lab_h, gap, key_h = PHONE_W, .36, .16, 1.0
        mh = W * FH / FW
        H = 2 * (lab_h + mh) + gap + key_h
        fig = plt.figure(figsize=(W, H), dpi=PHONE_DPI)
        axes = []
        for n in range(2):
            ytop = H - n * (lab_h + mh + gap)
            ax, _ = map_axes(fig, 0, ytop - lab_h - mh, W)
            fig.text(0, (ytop - .03) / H, labels[n], ha="left", va="top", color=INK,
                     fontproperties=mm.font(18 * k + 1.5, "SemiBold"))
            axes.append(ax)
        kax = inch_axes(fig, 0, 0, W, key_h - .06)
        kax.text(0, key_h - .1, "10 m wind, mph", ha="left", va="top", color=INK2, fontproperties=mm.font(12.8 * k + 1.0))
        key_bar(kax, scale, .12, key_h - .62, 2.9, .13, k, False, saturate_hi=sat)
        scale_bar(kax, W - 1.75, key_h - .55, 10, W, k)
        north_arrow(kax, W - .14, key_h - .78, .3, k)
        dens = (1.2, 1.4)
    else:
        k = .9
        W, gap, lab_h, key_h = DESK_W, .3, .46, 1.12
        mw = (W - gap) / 2
        mh = mw * FH / FW
        H = lab_h + mh + key_h
        fig = plt.figure(figsize=(W, H), dpi=DESK_DPI)
        axes = []
        for n in range(2):
            ax, _ = map_axes(fig, n * (mw + gap), key_h, mw)
            fig.text(n * (mw + gap) / W, 1 - .02 / H, labels[n], ha="left", va="top", color=INK,
                     fontproperties=mm.font(18.5, "SemiBold"))
            axes.append(ax)
        kax = inch_axes(fig, 0, 0, W, key_h - .1)
        kax.text(0, key_h - .14, "10 m wind, mph", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        key_bar(kax, scale, .2, key_h - .72, 4.6, .2, 1.0, False, saturate_hi=sat)
        scale_bar(kax, W - 2.6, key_h - .62, 10, mw, 1.0)
        north_arrow(kax, W - .2, key_h - .95, .42, 1.0)
        dens = (1.55, 1.8)
    info = {}
    for ax, w in zip(axes, wf):
        rgb, v, X, Y = field_image(fig, ax, G2, w["spd"], scale, "bilinear")
        show(ax, rgb)
        us, vs = gaussian_filter(w["um"], 1.5), gaussian_filter(w["vm"], 1.5)   # lines only; the fill is raw
        calm = np.hypot(us, vs) < CALM_MS                 # no direction drawn where the air is nearly still
        us, vs = np.ma.masked_where(calm, us), np.ma.masked_where(calm, vs)
        ax.streamplot(XC2, YC2, us, vs, density=dens, color=(1, 1, 1, .75), linewidth=.58 * k + .1,
                      arrowsize=.7 * k + .2, arrowstyle="-|>", minlength=.3, broken_streamlines=True, zorder=6, integration_direction="both")
        ax.set_xlim(X0, X1)
        ax.set_ylim(Y0, Y1)
        draw_places(ax, LABELS["panel"], k, city=False)
        info[w["tag"]] = dict(frame=w["i"], utc=T2UTC[w["i"]].isoformat(), mst=mst(T2UTC[w["i"]]))
    return fig, dict(scale=[scale.lo, scale.hi], saturated=sat, panels=info)


# ---------------------------------------------------------------------------------------------- oblique view
OBL = dict(ve=2.0, look_az=40.0, dist=110.0, cam_h=30.0, floor_m=1300.0, ss=2, width=2400, haze=.22)
WALL_W, WALL_S = "#d9d5cc", "#b9b4a9"                    # west face (toward the sun), south face (in shade)


def oblique_render():
    """Perspective heightfield render, front-to-back by screen column (a shifted-lens camera: vertical lines stay
    vertical). Terrain: the 30 m DEM x ve. Colour: 333 m T2 (bilinear) in viridis, lit by Lambert shading from the
    same sun as the maps (az 315, alt 42) on the exaggerated surface, with a light distance haze. The domain is cut as
    a block; its west and south walls are drawn flat in neutral greys. Returns the RGB image, per-pixel depth and the
    camera, all in km (heights exaggerated)."""
    ve, ss = OBL["ve"], OBL["ss"]
    d = dem30()
    z, xs, ys = d["z"], d["xs"], d["ys"]
    i = FR["cold"]
    t = k_f(D2["T2"][i])
    scale = temp_scale([t])
    XX, YY = np.meshgrid(xs, ys)
    T = G2.sample(t, np.clip(XX, X0 + 1e-6, X1 - 1e-6), np.clip(YY, Y0 + 1e-6, Y1 - 1e-6), "bilinear")
    a, h = np.radians(SUN_AZ), np.radians(SUN_ALT)

    def lambert(zz):
        gr, gc = np.gradient(zz * ve, DEM_DX * 1e3)     # rows run north to south
        nx, ny, nz = -gc, gr, np.ones_like(zz)
        nn = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2)
        return np.clip((nx * np.sin(a) * np.cos(h) + ny * np.cos(a) * np.cos(h) + nz * np.sin(h)) / nn, 0, 1)

    lam_c, lam_s = lambert(z), lambert(gaussian_filter(z, 3.0))
    lam = lam_s + d["crisp_w"] * (lam_c - lam_s)          # the maps' rule: crisp in the mountains, soft on the flats
    shade = np.clip(.42 + .6 * lam / np.sin(h), .32, 1.04)
    land = np.array(to_rgb(LAND_HI))
    tex = np.clip((ALPHA * scale.rgb(T) + (1 - ALPHA) * land) * shade[..., None], 0, 1)
    ze = z / 1e3 * ve
    zf = OBL["floor_m"] / 1e3 * ve
    la = np.radians(OBL["look_az"])
    fwd, right = np.array([np.sin(la), np.cos(la)]), np.array([np.cos(la), -np.sin(la)])
    cen = np.array([(X0 + X1) / 2, (Y0 + Y1) / 2])
    C = cen - OBL["dist"] * fwd
    zc = OBL["cam_h"]

    def proj(px, py, pz):
        r = np.stack([px - C[0], py - C[1]], -1)
        dep = r @ fwd
        return (r @ right) / dep, (zc - pz) / dep, dep

    inside = (XX >= X0) & (XX <= X1) & (YY >= Y0) & (YY <= Y1)
    sx, sy, dep = proj(XX[inside][::7], YY[inside][::7], ze[inside][::7])
    ex = np.r_[np.linspace(X0, X1, 400), np.full(400, X0)]
    ey = np.r_[np.full(400, Y0), np.linspace(Y0, Y1, 400)]
    bx, by, bd = proj(ex, ey, np.full(800, zf))
    sx_lo, sx_hi = min(sx.min(), bx.min()), max(sx.max(), bx.max())
    sy_lo, sy_hi = sy.min(), max(sy.max(), by.max())
    Wp = OBL["width"] * ss
    margin = .035
    f = Wp * (1 - 2 * margin) / (sx_hi - sx_lo)
    top_pad = int(.085 * Wp)                              # room for the key above the far edge
    Hp = int((sy_hi - sy_lo) * f + top_pad + margin * Wp)
    ox = Wp * margin - sx_lo * f
    oy = top_pad - sy_lo * f
    d_near, d_far = min(dep.min(), bd.min()) * .98, max(dep.max(), bd.max()) * 1.01
    q = .45 / (f * (zc - zf) / d_near)                   # < 0.5 px of vertical travel per depth step
    K = int(np.ceil(np.log(d_far / d_near) / np.log1p(q)))
    depths = d_near * (1 + q) ** np.arange(K)
    cols = (np.arange(Wp) + .5 - ox) / f                  # screen-x slope of each column
    ytop = np.empty((K, Wp), np.float32)
    rgb = np.empty((K, Wp, 3), np.float32)
    prev_x = prev_y = None
    prev_in = np.zeros(Wp, bool)
    wall_w, wall_s = np.array(to_rgb(WALL_W)), np.array(to_rgb(WALL_S))
    for k0 in range(0, K, 256):
        kk = np.arange(k0, min(K, k0 + 256))
        dd = depths[kk][:, None]
        px = C[0] + dd * (fwd[0] + cols[None, :] * right[0])
        py = C[1] + dd * (fwd[1] + cols[None, :] * right[1])
        fi, fj = (ys[0] - py) / DEM_DX, (px - xs[0]) / DEM_DX
        zz = map_coordinates(ze, [fi, fj], order=1, mode="nearest")
        cc = np.stack([map_coordinates(tex[..., c], [fi, fj], order=1, mode="nearest") for c in range(3)], -1)
        ins = (px >= X0) & (px <= X1) & (py >= Y0) & (py <= Y1)
        hz = OBL["haze"] * (dd - d_near) / (d_far - d_near)
        cc = cc * (1 - hz[..., None]) + hz[..., None]
        yt = np.where(ins, (zc - zz) / dd * f + oy, (zc - zf) / dd * f + oy)
        cc = np.where(ins[..., None], cc, 1.0)
        for r in range(len(kk)):                         # the first sample inside the block is its wall
            first = ins[r] & ~prev_in
            if first.any() and prev_x is not None:
                west = first & (prev_x < X0)
                south = first & ~west
                hr = float(hz[r, 0])
                cc[r][west] = wall_w * (1 - hr) + hr
                cc[r][south] = wall_s * (1 - hr) + hr
            prev_in, prev_x, prev_y = ins[r], px[r], py[r]
        ytop[kk] = yt
        rgb[kk] = cc
    ymin = np.minimum.accumulate(ytop, axis=0)
    img = np.ones((Hp, Wp, 3), np.float32)
    dpx = np.full((Hp, Wp), np.inf, np.float32)
    rows = np.arange(Hp) + .5
    for c in range(Wp):
        kstar = np.searchsorted(-ymin[:, c], -rows, side="left")
        hit = kstar < K
        img[hit, c] = rgb[kstar[hit], c]
        dpx[hit, c] = depths[kstar[hit]]
    cam = dict(C=C, zc=zc, fwd=fwd, right=right, f=f, ox=ox, oy=oy, ss=ss, ve=ve, zf=zf, K=K, q=q,
               d_near=d_near, d_far=d_far, proj=proj)
    return img, dpx, cam, scale, i


def oblique(rnd, strict):
    img2, dpx, cam, scale, i = oblique_render()
    ss = cam["ss"]
    H2, W2 = img2.shape[:2]
    im = Image.fromarray((np.clip(img2, 0, 1) * 255).astype(np.uint8)).resize((W2 // ss, H2 // ss), Image.LANCZOS)
    rgb = np.asarray(im)
    Hp, Wp = rgb.shape[:2]
    W = DESK_W
    H = W * Hp / Wp
    fig = plt.figure(figsize=(W, H), dpi=DESK_DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.imshow(rgb, extent=(0, Wp, Hp, 0), interpolation="nearest")
    ax.set_xlim(0, Wp)
    ax.set_ylim(Hp, 0)
    ax.set_axis_off()

    def screen(x, y, zkm):
        sx, sy, dep = cam["proj"](np.atleast_1d(x), np.atleast_1d(y), np.atleast_1d(zkm))
        return (sx * cam["f"] + cam["ox"]) / ss, (sy * cam["f"] + cam["oy"]) / ss, dep

    # places: visible only where the rendered surface at that pixel is the place itself (no nearer ridge)
    names = ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado", "La Cienega"]
    d = dem30()
    shown, hidden = [], []
    for n in names:
        x, y = PLACES[n]["xy"]
        zz = float(on_dem(d["z"], np.array([x]), np.array([y]))[0]) / 1e3 * cam["ve"]
        u, v, dep = screen(x, y, zz)
        r0, c0 = int(v[0] * ss), int(u[0] * ss)
        win = dpx[max(r0 - 3, 0):r0 + 4, max(c0 - 3, 0):c0 + 4]
        if np.isfinite(win).any() and np.nanmin(win) >= dep[0] - .6:
            shown.append((n, float(u[0]), float(v[0])))
        else:
            hidden.append(n)
    k = 1.0
    style = {"city": ("o", 6.2), "town": ("o", 4.4), "peak": ("^", 7.2), "ski": ("D", 4.8)}
    marks = []
    for n, u, v in shown:
        m, ms = style[PLACES[n]["kind"]]
        ax.plot([u], [v], marker=m, ms=ms * .9 + 1.2, color=INK, mec="white", mew=1.0, ls="none", zorder=19)
        marks.append((n, u, v, ms * .9 + 1.2))
    fig.canvas.draw()
    boxes = {}
    for n, u, v, ms in marks:
        cx, cy = ax.transData.transform((u, v))
        r = ms / 2 * fig.dpi / 72 + 2
        boxes[n] = Bbox.from_extents(cx - r, cy - r, cx + r, cy + r)
    missed = []
    for n, u, v, ms in marks:
        kind = PLACES[n]["kind"]
        fp = mm.font(15.0 + 1.0, "SemiBold") if kind == "city" else mm.font(12.6 + 1.0)
        t = cm.place_label(ax, n, u, v, fp, INK, halo_fx=mm.halo(3.2),
                           offsets=cm.OFFSETS, avoid=[b for o, b in boxes.items() if o != n])
        if t is None:
            missed.append(n)
    # key, top left, in inches
    kax = inch_axes(fig, 0, H - 1.05, W - 1.2, 1.05)
    kax.text(0, 1.03, "Temperature", ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
    kax.text(0, .66, f"°F at {mst(T2UTC[i])} · heights ×{cam['ve']:g}", ha="left", va="top", color=INK2,
             fontproperties=mm.font(13.8))
    key_bar(kax, scale, 6.9, .7, 3.4, .15, 1.0, False, label_ink=True, base=np.array(to_rgb(LAND_HI)))
    # north: the direction of true north on screen at the domain centre
    xc, yc = (X0 + X1) / 2, (Y0 + Y1) / 2
    zc0 = float(on_dem(d["z"], np.array([xc]), np.array([yc]))[0]) / 1e3 * cam["ve"]
    lon, lat = PM(xc * 1e3, yc * 1e3, inverse=True)
    nx_, ny_ = np.array(PM(lon, lat + .02)) / 1e3
    u0, v0, _ = screen(xc, yc, zc0)
    u1, v1, _ = screen(nx_, ny_, zc0)
    vec = np.array([u1[0] - u0[0], v1[0] - v0[0]])
    vec = vec / np.hypot(*vec)
    nax = inch_axes(fig, W - 1.1, H - 1.05, 1.1, 1.05)
    nax.set_ylim(0, 1.05)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, .55 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .1), by0 - vec[1] * (L + .1), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    qa = save(fig, "oblique", rnd, strict, DESK_DPI)
    return dict(qa=qa, frame=i, mst=mst(T2UTC[i]), shown=[s[0] for s in shown], hidden=hidden, missed=missed,
                camera=dict(look_az_deg=OBL["look_az"], dist_km=OBL["dist"], height_km_exag=OBL["cam_h"],
                            vertical_exaggeration=OBL["ve"], depth_steps=cam["K"], step_ratio=cam["q"],
                            north_screen_vector=[round(float(v), 3) for v in vec]))


# ---------------------------------------------------------------------------------------------- numbers
def nearest_place(x, y):
    best = min(PLACES.items(), key=lambda kv: np.hypot(kv[1]["xy"][0] - x, kv[1]["xy"][1] - y))
    n, p = best
    dx, dy = x - p["xy"][0], y - p["xy"][1]
    d = float(np.hypot(dx, dy))
    comp = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    b = comp[int(round((np.degrees(np.arctan2(dx, dy)) % 360) / 22.5)) % 16]
    return f"{d:.1f} km {b} of {n}" if d > .4 else f"at {n}"


def cell(i, j):
    x, y = XC2[j], YC2[i]
    lon, lat = PM(x * 1e3, y * 1e3, inverse=True)
    return dict(lat=round(float(lat), 4), lon=round(float(lon), 4), hgt_m=round(float(D2["HGT"][0][i, j])),
                where=nearest_place(x, y))


def numbers():
    i = FR["cold"]
    t = k_f(D2["T2"][i])
    h = D2["HGT"][0].astype(float)
    out = {"frames": {"coldest": dict(index=i, utc=T2UTC[i].isoformat(), mst=mst(T2UTC[i]),
                                      domain_mean_f=round(float(FR["dmean"][i]), 2),
                                      next_coldest=[dict(index=int(j), mst=mst(T2UTC[j]),
                                                         mean_f=round(float(FR["dmean"][j]), 2))
                                                    for j in np.argsort(FR["dmean"])[1:3]]),
                      "windiest": dict(index=FR["windy"], utc=T2UTC[FR["windy"]].isoformat(),
                                       mst=mst(T2UTC[FR["windy"]]), p95_mph=round(float(FR["p95"][FR["windy"]]), 2),
                                       next=[dict(index=int(j), mst=mst(T2UTC[j]), p95_mph=round(float(FR["p95"][j]), 2))
                                             for j in np.argsort(-FR["p95"])[1:3]]),
                      "resolution_hour_utc": FR["cold_hour"].isoformat()}}
    a, b = np.unravel_index(t.argmin(), t.shape), np.unravel_index(t.argmax(), t.shape)
    out["coldest_frame"] = dict(min_f=round(float(t.min()), 1), min_at=cell(*a), max_f=round(float(t.max()), 1),
                                max_at=cell(*b), cells_at_or_above_32f=int((t >= 32).sum()))
    # elevation dependence and terrain position (TPI: height minus the 7 x 7-cell, 2.3 km, mean)
    tpi = h - uniform_filter(h, 7, mode="nearest")
    mtn = h > 2300
    A = np.c_[np.ones(mtn.sum()), h[mtn]]
    coef, *_ = np.linalg.lstsq(A, t[mtn], rcond=None)
    res = t - (coef[0] + coef[1] * h)
    floor, ridge = mtn & (tpi < -40), mtn & (tpi > 40)
    out["terrain"] = dict(lapse_f_per_1000ft_above_2300m=round(float(coef[1] * 304.8), 2),
                          floors_minus_ridges_same_elevation_f=round(float(res[floor].mean() - res[ridge].mean()), 2),
                          n_floor=int(floor.sum()), n_ridge=int(ridge.sum()))
    # strongest local inversion: a cell warmer than a lower cell within 2 km, by the most
    r = 6
    best = (0, None, None)
    ny, nx = t.shape
    for di in range(-r, r + 1):
        for dj in range(-r, r + 1):
            if di * di + dj * dj > r * r or (di == 0 and dj == 0):
                continue
            ys = slice(max(0, -di), min(ny, ny - di))
            xs = slice(max(0, -dj), min(nx, nx - dj))
            ys2 = slice(max(0, di), min(ny, ny + di))
            xs2 = slice(max(0, dj), min(nx, nx + dj))
            dT = t[ys, xs] - t[ys2, xs2]
            lower = h[ys2, xs2] < h[ys, xs] - 100
            dT = np.where(lower, dT, -np.inf)
            k = np.unravel_index(np.argmax(dT), dT.shape)
            if dT[k] > best[0]:
                best = (float(dT[k]), (k[0] + ys.start, k[1] + xs.start), (k[0] + ys2.start, k[1] + xs2.start))
    (wi, wj), (ci, cj) = best[1], best[2]
    out["strongest_local_inversion"] = dict(
        warm_f=round(float(t[wi, wj]), 1), warm=cell(wi, wj), cold_f=round(float(t[ci, cj]), 1), cold=cell(ci, cj),
        diff_f=round(best[0], 1), rise_m=round(float(h[wi, wj] - h[ci, cj])),
        dist_km=round(float(np.hypot(wi - ci, wj - cj) * G2.dx), 2))
    # coldest canyon floor below 3000 m and the warmest mountain cell above the valley floor
    m = floor & (h < 3000)
    c = np.unravel_index(np.argmin(np.where(m, t, np.inf)), t.shape)
    out["coldest_canyon_floor_below_3000m"] = dict(t_f=round(float(t[c]), 1), at=cell(*c))
    m = (h > 2300) & (tpi > 0)
    w = np.unravel_index(np.argmax(np.where(m, res, -np.inf)), t.shape)
    out["warmest_slope_for_its_height_above_2300m"] = dict(t_f=round(float(t[w]), 1),
                                                           above_fit_f=round(float(res[w]), 1), at=cell(*w))
    # winds
    wf = wind_fields()
    gy, gx = np.gradient(h, G2.dx * 1e3)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    steep = slope > 8
    wout = {}
    for wd in wf:
        u, v = D2["U10"][wd["i"]].astype(float), D2["V10"][wd["i"]].astype(float)
        up = (wd["um"] * gx + wd["vm"] * gy) / np.maximum(np.hypot(gx, gy), 1e-9)
        k = np.unravel_index(wd["spd"].argmax(), wd["spd"].shape)
        ws = D2["WSPD10MAX"][wd["i"]].astype(float) * MPH
        kk = np.unravel_index(ws.argmax(), ws.shape)
        mean_dir = (np.degrees(np.arctan2(-wd["ue"].mean(), -wd["ve"].mean())) % 360)
        wout[wd["tag"]] = dict(frame=wd["i"], mst=mst(T2UTC[wd["i"]]), max_mph=round(float(wd["spd"].max()), 1),
                               max_at=cell(*k), p95_mph=round(float(np.percentile(wd["spd"], 95)), 1),
                               median_mph=round(float(np.median(wd["spd"])), 1),
                               wspd10max_max_mph=round(float(ws.max()), 1), wspd10max_at=cell(*kk),
                               steep_cells_downslope_frac=round(float((up[steep] < 0).mean()), 3),
                               steep_mean_upslope_ms=round(float(up[steep].mean()), 2),
                               domain_mean_wind_from_deg=round(float(mean_dir)),
                               map_frame_vs_grid_relative_max_diff_ms=round(float(max(np.abs(wd["um"] - u).max(),
                                                                                          np.abs(wd["vm"] - v).max())), 4))
    out["wind"] = wout
    out["north_edge_fringe_f"] = round(float(t[-5:].mean() - t[-10:-5].mean()), 2)
    out["checks"] = dict(nan_free=True, t2_k_range=[round(float(D2["T2"].min()), 1), round(float(D2["T2"].max()), 1)],
                         map_factor_centre=round(MF, 5), map_factor_range=[round(x, 5) for x in MF_RANGE],
                         d02_cell_ground_m=round(G2.dx * 1e3 / MF, 1), grid_fit_err_m={g.name: round(g.fit_err_m, 2)
                                                                                       for g in (G2, G1, GH)},
                         hrrr_terrain_max_m=round(float(GH.sample(HR["hgt"], *pixel_xy(300, 352), "nearest").max())),
                         d01_terrain_max_m=round(float(G1.sample(D1["HGT"][0], *pixel_xy(300, 352), "nearest").max())),
                         d02_terrain_max_m=round(float(h.max())), dem30_max_m=round(float(dem30()["z"].max())))
    d = dem30()
    XX, YY = np.meshgrid(d["xs"], d["ys"])
    ins = (XX >= X0) & (XX <= X1) & (YY >= Y0) & (YY <= Y1)
    kk = np.unravel_index(np.argmax(np.where(ins, d["z"], -1)), d["z"].shape)
    lo, la, _ = _nom("Truchas_Peak", "peak")
    tx, ty = xy(lo, la)
    out["frame_dem_high_point"] = dict(elev_m=round(float(d["z"][kk])), x_km=round(float(XX[kk]), 2),
                                       y_km=round(float(YY[kk]), 2), north_edge_y_km=round(Y1, 2),
                                       osm_truchas_peak_xy_km=[round(tx, 2), round(ty, 2)],
                                       truchas_inside_frame=bool(X0 < tx < X1 and Y0 < ty < Y1),
                                       dist_to_truchas_km=round(float(np.hypot(XX[kk] - tx, YY[kk] - ty)), 2))
    out["place_t2_f"] = {}
    for n, p in PLACES.items():
        j = int(round((p["xy"][0] - G2.x0) / G2.dx))
        r = int(round((p["xy"][1] - G2.y0) / G2.dx))
        out["place_t2_f"][n] = dict(t_f=round(float(t[r, j]), 1), model_hgt_m=round(float(h[r, j])))
    out["places"] = {n: dict(xy_km=[round(p["xy"][0], 2), round(p["xy"][1], 2)], src=p["src"]) for n, p in PLACES.items()}
    return out


# ---------------------------------------------------------------------------------------------- save
def save(fig, stem, rnd, strict, dpi):
    OUT.mkdir(parents=True, exist_ok=True)
    PREV.mkdir(parents=True, exist_ok=True)
    try:
        qa = fs.text_gate(fig)
        qa["text_gate"] = "pass"
    except AssertionError as e:
        if strict:
            raise
        qa = {"text_gate": f"FAIL {e}"}
    png = OUT / f"{stem}.png"
    if png.exists():
        shutil.move(str(png), PREV / f"{stem}_r{rnd - 1}.png")
    fig.savefig(png, dpi=dpi, facecolor="white")
    plt.close(fig)
    with Image.open(png) as im:
        rgb = np.asarray(im.convert("RGB"))
    rows = np.where((rgb < 250).any(axis=2).any(axis=1))[0]
    pad = int(.08 * dpi)
    rgb = rgb[max(rows[0] - pad, 0):min(rows[-1] + pad + 1, rgb.shape[0])]
    Image.fromarray(rgb).save(png)
    want = 2400 if dpi == DESK_DPI else 1080
    assert rgb.shape[1] == want, rgb.shape
    qa["saved_px"] = [int(rgb.shape[1]), int(rgb.shape[0])]
    print(stem, json.dumps(qa, default=str), flush=True)
    return qa


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--iso", default=HERO_ISO, help="light isolines on the continuous hero, F, comma separated")
    ap.add_argument("--relief", type=float, default=RELIEF)
    ap.add_argument("--outdir", default="", help="exploration only: write here instead of figures/nest_stills")
    a = ap.parse_args()
    global OUT, PREV
    if a.outdir:
        OUT, PREV = Path(a.outdir), Path(a.outdir) / "previous"
    fs.configure(18)
    OUT.mkdir(parents=True, exist_ok=True)
    only = [s for s in a.only.split(",") if s]
    want = lambda s: not only or s in only or s.split("_phone")[0] in only  # noqa: E731
    report = {}
    iso = [float(v) for v in a.iso.split(",") if v]
    jobs = [("hero", lambda p: hero(p, relief=a.relief, iso=iso)),
            ("hero_stepped", lambda p: hero(p, mode="stepped", relief=a.relief)),
            ("hero_nws", lambda p: hero(p, mode="nws", relief=a.relief)),
            ("resolution", resolution), ("wind", wind)]
    for name, fn in jobs:
        for phone in (False, True):
            stem = name + ("_phone" if phone else "")
            if not want(stem):
                continue
            fig, info = fn(phone)
            qa = save(fig, stem, a.round, a.strict, PHONE_DPI if phone else DESK_DPI)
            report[stem] = dict(info=info, qa=qa)
    if want("oblique"):
        report["oblique"] = oblique(a.round, a.strict)
    if want("numbers"):
        nums = numbers()
        (OUT / "numbers.json").write_text(json.dumps(nums, indent=1, ensure_ascii=False) + "\n")
        print(json.dumps(nums, indent=1, ensure_ascii=False))
    qf = OUT / f"qa_round{a.round}.json"
    old = json.loads(qf.read_text()) if qf.exists() else {}
    old.update(json.loads(json.dumps(report, default=str)))
    qf.write_text(json.dumps(old, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
