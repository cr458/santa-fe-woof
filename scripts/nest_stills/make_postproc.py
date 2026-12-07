"""Before/after stills for two post-processing fixes to the calm-air cold blocks in the 333 m WOOF nest over Santa Fe
(7 am MST Sun 6 Dec 2026, the coldest frame), and the terrain regression downscaled onto the 30 m DEM.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/nest_stills/make_postproc.py [--round N] [--strict]
        [--only before_after,zoom_basin,removed,downscaled_30m,metrics,stations,numbers] [--fetch-obs]

Methods (full description, parameters and limits in figures/nest_stills/postproc/README.md):
  M1  height-aware smoothing. In a moving 15 x 15-cell window (5.0 km) fit T2 = a + b z by least squares and evaluate
      the fit at each cell's own height (the trend). Smooth only the residual T2 - trend with a Gaussian of sigma
      3 cells (1.0 km). Output = trend + smoothed residual.
  M2  terrain regression (PRISM / MicroMet style). In the same moving window fit T2 = a + b z + c TPI, where TPI is
      the topographic position index from the 30 m DEM (cell height minus the mean height within R km). Output = the
      fitted field; the unexplained residual is dropped. Evaluated again on the 30 m DEM with the 333 m coefficient
      maps interpolated bilinearly.

Helpers (grid fit, hillshade, places, key, scale bar, north arrow, save with text gate) are COPIED from
scripts/nest_stills/make_stills.py as it stood at sha256 c4656d95... (6 Dec 06:30), not imported: another agent is
editing that file. They are generalised to any map extent (class View). The modules make_stills.py itself imports
(figstyle, plot_domain, common, make_maps) are imported the same way.

Writes only to figures/nest_stills/postproc/ (PNGs, previous/, numbers.json, tables.md, qa_round*.json, obs/).
Every number shown is computed here from the source files at render time.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import shutil
import sys
import time
import tomllib
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
for p in (ROOT / "scripts", ROOT / "scripts" / "map_styles", ROOT / "scripts" / "forecast_maps",
          Path("/home/christopherren/aeromancy_p1b_figures_20261020")):
    sys.path.insert(0, str(p))
import figstyle as fs  # noqa: E402  (text_gate, Inter registration)
import plot_domain as pdm  # noqa: E402  (hillshade, GEOD, RAW)
import common as cm  # noqa: E402  (place_label, label_line, contour_lines, OFFSETS)
import make_maps as mm  # noqa: E402  (font, halo, palette constants of the approved showpiece)

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import patheffects as pe  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, to_rgb  # noqa: E402
from matplotlib.patches import PathPatch, Polygon, Rectangle  # noqa: E402
from matplotlib.path import Path as MPath  # noqa: E402
from matplotlib.transforms import Bbox  # noqa: E402
from PIL import Image  # noqa: E402
from pyproj import Proj  # noqa: E402
from scipy.ndimage import gaussian_filter, map_coordinates, uniform_filter  # noqa: E402
from scipy.signal import fftconvolve  # noqa: E402

OUT = ROOT / "figures" / "nest_stills" / "postproc"
PREV = OUT / "previous"
OBS = OUT / "obs"
CACHE = ROOT / "data" / "nest_stills"                     # read only: the 30 m DEM made by make_stills.py
D02 = ROOT / "pilot" / "nest_b" / "nest_b_d02_sfc.npz"
TOML = ROOT / "pilot" / "nest_b" / "sf_nest_b.toml"
RAW = pdm.RAW

INK, INK2, INK3 = mm.INK, mm.INK2, mm.INK3
LAND_LO, LAND_HI = mm.LAND_LO, mm.LAND_HI
ALPHA = mm.ALPHA                                          # 0.88, the approved showpiece opacity
DIVERGING = ["#1d4e89", "#5f97c9", "#c4dcf0", "#f6f3ee", "#f2c29e", "#e08a5a", "#b34a20"]
assert DIVERGING == list(mm.DIVERGING)
VIRIDIS = matplotlib.colormaps["viridis"]
DIVMAP = LinearSegmentedColormap.from_list("diverging_zero", DIVERGING)
MPH = 2.2369363
DEM_DX = .03                                              # km
SUN_AZ, SUN_ALT, RELIEF_EXAG = 315.0, 42.0, 1.6
LOW_RELIEF = (12.0, 60.0)
RELIEF = .30                                              # terrain shade folded into temperature fills, as the hero
R_WRF = 6370000.0

# ---------------------------------------------------------------------------------------------- method parameters
WIN = 15              # cells: moving window for both fits, 15 x 15 x 333 m = 5.0 km (5.09 km on the ground)
SIGMA = 3.0           # cells: Gaussian on the M1 residual (1.0 km)
TPI_RADII = (1.0, 1.5, 2.0)   # km: candidate TPI radii; the one with the highest median local R2 above 2,500 m is used
DEM_CELL_PX = 11      # 30 m pixels per 333 m cell side (11 x 30 m = 330 m): the cell-scale height inside the TPI
MTN_M = 2500.0        # m: "mountain cells" for the diagnostics, as in the brief
FLAT_DZ = 50.0        # m: 4-neighbour pairs with |dz| below this count as near-identical terrain
ZOOM_KM = 12.0        # km: the basin zoom, a square centred on the centroid of Ski Santa Fe, Lake Peak, Santa Fe Baldy
SENS_WIN = (9, 15, 21, 31)    # cells (3, 5, 7, 10.3 km) for the window sensitivity table
SENS_SIGMA = (1.5, 3.0, 4.5)  # cells (0.5, 1.0, 1.5 km)


def k_f(t_k):
    return np.asarray(t_k, float) * 9 / 5 - 459.67


def minus(s):
    return s.replace("-", "−")


# ---------------------------------------------------------------------------------------------- projection + grid
CFG = tomllib.loads(TOML.read_text())
_P = CFG["projection"]
assert _P["map_proj"] == "lambert", _P
PM = Proj(proj="lcc", lat_1=_P["truelat1"], lat_2=_P["truelat2"], lat_0=_P["ref_lat"], lon_0=_P["stand_lon"],
          R=R_WRF)
DOMS = {d["grid_id"]: d for d in CFG["domain"]}


class Grid:
    """A regular grid in its own projection, fitted from its cell-centre latitudes and longitudes (make_stills)."""

    def __init__(self, name, lat, lon, dx_km):
        self.name, self.dx = name, dx_km
        x, y = PM(lon.astype(float), lat.astype(float))
        x, y = x / 1e3, y / 1e3
        ddx, ddy = np.diff(x, axis=1), np.diff(y, axis=0)
        assert abs(ddx.mean() - dx_km) < 2e-3 * dx_km and ddx.std() < 5e-3 * dx_km, (name, ddx.mean(), ddx.std())
        assert abs(abs(ddy.mean()) - dx_km) < 2e-3 * dx_km and ddy.std() < 5e-3 * dx_km, (name, ddy.mean())
        self.sy = float(np.sign(ddy.mean()))
        assert self.sy == 1.0                              # row 0 is the south row
        ii, jj = np.mgrid[0:x.shape[0], 0:x.shape[1]]
        self.x0 = float((x - jj * dx_km).mean())
        self.y0 = float((y - ii * dx_km).mean())
        self.fit_err_m = float(max(np.abs(x - self.x0 - jj * dx_km).max(),
                                   np.abs(y - self.y0 - ii * dx_km).max()) * 1e3)
        assert self.fit_err_m < 5, (name, self.fit_err_m)
        self.shape = x.shape

    def frac(self, X, Y):
        return (Y - self.y0) / self.dx, (X - self.x0) / self.dx

    def sample(self, field, X, Y, how="bilinear"):
        fi, fj = self.frac(X, Y)
        ny, nx = self.shape
        assert fi.min() > -.5 - 1e-6 and fj.min() > -.5 - 1e-6 and fi.max() < ny - .5 + 1e-6 \
            and fj.max() < nx - .5 + 1e-6, (self.name, "grid must cover the frame")
        if how == "nearest":
            return np.asarray(field, float)[np.clip(np.rint(fi).astype(int), 0, ny - 1),
                                            np.clip(np.rint(fj).astype(int), 0, nx - 1)]
        return map_coordinates(np.asarray(field, float), [fi, fj], order=1, mode="nearest")

    def nearest_ij(self, x, y):
        fi, fj = self.frac(np.asarray(x, float), np.asarray(y, float))
        return int(np.rint(fi)), int(np.rint(fj))


def utc(name):
    return datetime.strptime(str(name).split("_", 2)[2], "%Y-%m-%d_%H_%M_%S")


def mst(t, day=True):
    m = t - timedelta(hours=7)
    h = m.hour % 12 or 12
    hm = f"{h}" if m.minute == 0 else f"{h}:{m.minute:02d}"
    s = f"{hm} {'am' if m.hour < 12 else 'pm'}"
    return f"{s} MST, {m:%a} {m.day} {m:%b}" if day else s


def load():
    d2 = np.load(D02)
    for k in ("XLAT", "XLONG", "HGT", "COSALPHA", "SINALPHA", "LU_INDEX"):
        assert np.abs(d2[k] - d2[k][0]).max() == 0, k
    for k in ("T2", "U10", "V10", "HGT"):
        assert np.isfinite(d2[k]).all(), k
    names = [str(f) for f in d2["files"]]
    assert all(n.startswith("wrfout_d02_") for n in names)
    t = [utc(f) for f in names]
    assert t[0] == datetime(2026, 12, 6, 0) and t[-1] == datetime(2026, 12, 6, 15) and len(t) == 61
    assert all((b - a) == timedelta(minutes=15) for a, b in zip(t, t[1:]))
    g = Grid("WOOF 333 m", d2["XLAT"][0], d2["XLONG"][0], DOMS[1]["dx"] / DOMS[2]["parent_grid_ratio"] / 1e3)
    assert g.shape == (DOMS[2]["ny"], DOMS[2]["nx"])
    assert d2["T2"].shape == (61, *g.shape)
    return d2, names, t, g


D2, NAMES, TUTC, G2 = load()
FRAME = NAMES.index("wrfout_d02_2026-12-06_14_00_00")       # 7 am MST, the frame named in the brief
_DMEAN = k_f(D2["T2"]).reshape(61, -1).mean(1)
assert int(np.argmin(_DMEAN)) == FRAME, "the 7 am frame must be the coldest (lowest domain mean), as in make_stills"
H = D2["HGT"][0].astype(float)
MTN = H > MTN_M
X0, X1 = G2.x0 - G2.dx / 2, G2.x0 + (G2.shape[1] - .5) * G2.dx
Y0, Y1 = G2.y0 - G2.dx / 2, G2.y0 + (G2.shape[0] - .5) * G2.dx
XC2 = G2.x0 + np.arange(G2.shape[1]) * G2.dx
YC2 = G2.y0 + np.arange(G2.shape[0]) * G2.dx
XX2, YY2 = np.meshgrid(XC2, YC2)


class View:
    """A map extent in model-projection km."""

    def __init__(self, x0, x1, y0, y1):
        self.x0, self.x1, self.y0, self.y1 = x0, x1, y0, y1
        self.fw, self.fh = x1 - x0, y1 - y0


FULL = View(X0, X1, Y0, Y1)


def t2_f(i):
    return k_f(D2["T2"][i])


def wind_speed(i):
    """10 m speed, m/s (rotation to earth-relative keeps the speed)."""
    return np.hypot(D2["U10"][i].astype(float), D2["V10"][i].astype(float))


# ---------------------------------------------------------------------------------------------- terrain (30 m DEM)
_DEM = {}


def dem30():
    """The 30 m DEM (m) on the model projection made by make_stills.py: top row first, 0.3 km beyond the frame."""
    if "z" not in _DEM:
        f = CACHE / "dem30_model_proj.npz"
        xs = np.arange(X0 - .3 + DEM_DX / 2, X1 + .3, DEM_DX)
        ys = np.arange(Y1 + .3 - DEM_DX / 2, Y0 - .3, -DEM_DX)
        z = np.load(f)["z"].astype(float)
        assert z.shape == (len(ys), len(xs)), (z.shape, len(ys), len(xs))
        assert np.isfinite(z).all()
        _DEM.update(z=z, xs=xs, ys=ys)
        crisp = pdm.hillshade(z, DEM_DX * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=RELIEF_EXAG)
        soft = pdm.hillshade(gaussian_filter(z, 3.0), DEM_DX * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=RELIEF_EXAG)
        rel = np.sqrt(np.clip(uniform_filter(z ** 2, 33) - uniform_filter(z, 33) ** 2, 0, None))
        w = gaussian_filter(np.clip((rel - LOW_RELIEF[0]) / (LOW_RELIEF[1] - LOW_RELIEF[0]), 0, 1), 8)
        _DEM["shade"] = soft + w * (crisp - soft)
    return _DEM


def on_dem(arr, X, Y, order=1):
    d = dem30()
    return map_coordinates(arr, [(d["ys"][0] - Y) / DEM_DX, (X - d["xs"][0]) / DEM_DX], order=order, mode="nearest")


def disc_mean(z, r_px):
    """Mean of z within a disc of radius r_px pixels, truncated at the array edge (normalised convolution)."""
    n = int(np.ceil(r_px))
    yy, xx = np.mgrid[-n:n + 1, -n:n + 1]
    k = (xx ** 2 + yy ** 2 <= r_px ** 2).astype(float)
    return fftconvolve(z, k, mode="same") / fftconvolve(np.ones_like(z), k, mode="same")


_TPI = {}


def tpi30(r_km):
    """TPI on the 30 m grid (m): the cell-scale height (11 x 11-pixel, 330 m box mean of the DEM) minus the mean DEM
    height within r_km. Using the cell-scale height keeps the index on the scale it is fitted on (the 333 m cells)."""
    if r_km not in _TPI:
        z = dem30()["z"]
        _TPI[r_km] = uniform_filter(z, DEM_CELL_PX, mode="nearest") - disc_mean(z, r_km / DEM_DX)
    return _TPI[r_km]


def tpi333(r_km):
    """TPI at the 333 m cell centres: the 30 m TPI sampled bilinearly at each centre."""
    return on_dem(tpi30(r_km), XX2, YY2)


# ---------------------------------------------------------------------------------------------- the two methods
def box_mean(a, w):
    """Mean over a w x w window, truncated at the domain edge."""
    return uniform_filter(a, w, mode="constant") / uniform_filter(np.ones_like(a), w, mode="constant")


def local_fit(t, preds, w=WIN):
    """Moving-window ordinary least squares of t on [1, *preds] in every w x w window (geographically weighted
    regression with a box kernel). Returns the coefficient maps, the fit at each cell, and the window R2."""
    k = len(preds)
    cen = [float(p.mean()) for p in preds]
    P = [p - c for p, c in zip(preds, cen)]                # centred for conditioning only
    mt = box_mean(t, w)
    mp = [box_mean(p, w) for p in P]
    C = np.empty(t.shape + (k, k))
    g = np.empty(t.shape + (k,))
    for i in range(k):
        g[..., i] = box_mean(P[i] * t, w) - mp[i] * mt
        for j in range(i, k):
            C[..., i, j] = C[..., j, i] = box_mean(P[i] * P[j], w) - mp[i] * mp[j]
    beta = np.linalg.solve(C, g[..., None])[..., 0]
    a = mt - sum(beta[..., i] * mp[i] for i in range(k))
    fit = a + sum(beta[..., i] * P[i] for i in range(k))
    vt = box_mean(t * t, w) - mt ** 2
    r2 = np.einsum("...i,...i->...", beta, g) / vt
    corr = None
    if k == 2:                                             # within-window correlation of the two predictors
        corr = C[..., 0, 1] / np.sqrt(C[..., 0, 0] * C[..., 1, 1])
    return dict(a=a, beta=beta, fit=fit, r2=r2, centre=cen, pred_corr=corr)


def method1(t, w=WIN, sigma=SIGMA):
    lf = local_fit(t, [H], w)
    trend = lf["fit"]
    resid = t - trend
    return trend + gaussian_filter(resid, sigma, mode="nearest"), dict(fit=lf, trend=trend, resid=resid)


def method2(t, r_km, w=WIN):
    lf = local_fit(t, [H, tpi333(r_km)], w)
    return lf["fit"], lf


def method2_30m(lf, r_km):
    """The 333 m coefficient maps bilinear onto the 30 m DEM grid, evaluated with the DEM height and the 30 m TPI."""
    d = dem30()
    XX, YY = np.meshgrid(d["xs"], d["ys"])
    s = lambda f: G2.sample(f, np.clip(XX, X0 + 1e-6, X1 - 1e-6), np.clip(YY, Y0 + 1e-6, Y1 - 1e-6))  # noqa: E731
    a, b, c = s(lf["a"]), s(lf["beta"][..., 0]), s(lf["beta"][..., 1])
    return a + b * (d["z"] - lf["centre"][0]) + c * (tpi30(r_km) - lf["centre"][1])


def choose_radius(t):
    """The TPI radius (from TPI_RADII) with the highest median window R2 over cells above 2,500 m."""
    out = {}
    for r in TPI_RADII:
        _, lf = method2(t, r)
        out[r] = float(np.median(lf["r2"][MTN]))
    best = max(out, key=out.get)
    return best, out


# ---------------------------------------------------------------------------------------------- diagnostics
def resid_field(f):
    """The brief's diagnostic: f minus a linear fit on height over cells above 2,500 m (refitted for each field)."""
    A = np.c_[np.ones(MTN.sum()), H[MTN]]
    coef, *_ = np.linalg.lstsq(A, f[MTN], rcond=None)
    return f - (coef[0] + coef[1] * H), float(coef[1])


def jump_stats(f):
    """|dT| between 4-neighbour cells that are both above 2,500 m and differ in height by less than 50 m."""
    out = []
    for ax in (0, 1):
        dt = np.abs(np.diff(f, axis=ax))
        dz = np.abs(np.diff(H, axis=ax))
        both = (np.minimum(H[1:, :], H[:-1, :]) if ax == 0 else np.minimum(H[:, 1:], H[:, :-1])) > MTN_M
        out.append(dt[(dz < FLAT_DZ) & both])
    v = np.concatenate(out)
    return dict(max=float(v.max()), p99=float(np.percentile(v, 99)), mean=float(v.mean()), n_pairs=int(v.size))


def phase_jumps(f):
    """Mean |dT| (cells above 2,500 m, |dz| < 50 m) by the position of the pair relative to the 1 km parent cells."""
    out = {}
    for ax, name in ((1, "west-east"), (0, "south-north")):
        dt = np.abs(np.diff(f, axis=ax))
        dz = np.abs(np.diff(H, axis=ax))
        both = (np.minimum(H[1:, :], H[:-1, :]) if ax == 0 else np.minimum(H[:, 1:], H[:, :-1])) > MTN_M
        idx = np.arange(dt.shape[ax]) % 3
        idx = idx[None, :] if ax == 1 else idx[:, None]
        idx = np.broadcast_to(idx, dt.shape)
        sel = (dz < FLAT_DZ) & both
        out[name] = [round(float(dt[sel & (idx == p)].mean()), 2) for p in range(3)]
    return out


def place_cell(n):
    return G2.nearest_ij(*PLACES[n]["xy"])


def floors_minus_ridges(f):
    """Terrain-explained cold pooling over the whole domain, defined exactly as make_stills.numbers(): over cells above
    2,300 m, residual from a linear height fit; mean on valley floors (TPI < -40 m against the 7 x 7-cell, 2.3 km,
    mean) minus mean on ridges (TPI > +40 m)."""
    tpi7 = H - uniform_filter(H, 7, mode="nearest")
    mt = H > 2300
    A = np.c_[np.ones(mt.sum()), H[mt]]
    co, *_ = np.linalg.lstsq(A, f[mt], rcond=None)
    r = f - (co[0] + co[1] * H)
    return float(r[mt & (tpi7 < -40)].mean() - r[mt & (tpi7 > 40)].mean())


def basin_cells():
    """The ski-base cell and its four neighbours (a 5-cell, about 1 km-wide patch of the base area)."""
    i, j = place_cell("Ski Santa Fe")
    yy, xx = np.mgrid[0:H.shape[0], 0:H.shape[1]]
    return np.hypot(yy - i, xx - j) <= 1


def diagnostics(f, raw, spd):
    r, lapse = resid_field(f)
    i_s, i_l = place_cell("Ski Santa Fe"), place_cell("Lake Peak")
    dif = f - raw
    return dict(resid_sd_f=float(r[MTN].std()), lapse_f_per_km=float(lapse * 1000),
                resid_wind_r=float(np.corrcoef(r[MTN], spd[MTN])[0, 1]), jumps=jump_stats(f),
                floors_minus_ridges_f=floors_minus_ridges(f),
                basin5_minus_lake_f=float(f[basin_cells()].mean() - f[i_l]),
                ski_base_f=float(f[i_s]), lake_peak_f=float(f[i_l]), base_minus_lake_f=float(f[i_s] - f[i_l]),
                domain_mean_change_f=float(dif.mean()), mtn_mean_change_f=float(dif[MTN].mean()),
                change_sd_f=float(dif.std()), change_min_f=float(dif.min()), change_max_f=float(dif.max()),
                change_p1_p99_f=[float(np.percentile(dif, 1)), float(np.percentile(dif, 99))],
                domain_min_f=float(f.min()), domain_max_f=float(f.max()))


# ---------------------------------------------------------------------------------------------- places (make_stills)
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
               "Eldorado at Santa Fe": "Eldorado", "Glorieta": "Glorieta", "Pecos": "Pecos"}


def places():
    """As make_stills: towns from TIGER 2024 interior points, Santa Fe at OSM 'The Santa Fe Plaza', Ski Santa Fe at the
    OSM sports centre (base area), peaks at OSM summits snapped to the 30 m DEM high point."""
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
        assert X0 < p["xy"][0] < X1 and Y0 < p["xy"][1] < Y1, (n, "outside the frame")
    assert city_path is not None
    return out, city_path


PLACES, CITY = places()
_c = np.mean([PLACES[n]["xy"] for n in ("Ski Santa Fe", "Lake Peak", "Santa Fe Baldy")], axis=0)
ZOOM = View(_c[0] - ZOOM_KM / 2, _c[0] + ZOOM_KM / 2, _c[1] - ZOOM_KM / 2, _c[1] + ZOOM_KM / 2)
assert X0 < ZOOM.x0 and ZOOM.x1 < X1 and Y0 < ZOOM.y0 and ZOOM.y1 < Y1


# ---------------------------------------------------------------------------------------------- stations
# Coordinates: SNOTEL from the NRCS metadata in docs/nm_sntl.json; KSAF and the RAWS from IEM's station tables
# (saved under obs/ by --fetch-obs). Elevations as published (SNOTEL feet converted).
STATIONS = [
    dict(id="KSAF", name="Santa Fe airport", kind="ASOS", src="IEM ASOS (asos.py), METAR tmpf"),
    dict(id="922", name="Santa Fe SNOTEL", kind="SNOTEL", src="NRCS AWDB hourly TOBS (PST), else IEM SHEF SFSN5"),
    dict(id="921", name="Elk Cabin SNOTEL", kind="SNOTEL", src="NRCS AWDB hourly TOBS (PST), else IEM SHEF ELCN5"),
    dict(id="SFWN5", name="Santa Fe Watershed RAWS", kind="RAWS", src="IEM SHEF (NM_DCP) TAIRGZZ"),
]
SHEF = {"922": "SFSN5", "921": "ELCN5", "SFWN5": "SFWN5"}
UA = "Mozilla/5.0 (generic verification script)"           # no personal details are sent


def station_meta():
    snt = {s["stationTriplet"].split(":")[0]: s for s in json.loads((ROOT / "docs" / "nm_sntl.json").read_text())}
    meta = json.loads((OBS / "station_meta.json").read_text()) if (OBS / "station_meta.json").exists() else {}
    out = []
    for s in STATIONS:
        s = dict(s)
        if s["kind"] == "SNOTEL":
            r = snt[s["id"]]
            s.update(lat=float(r["latitude"]), lon=float(r["longitude"]), elev_m=float(r["elevation"]) * .3048,
                     meta_src="NRCS (docs/nm_sntl.json)")
        elif s["id"] in meta:
            r = meta[s["id"]]
            s.update(lat=float(r["latitude"]), lon=float(r["longitude"]), elev_m=float(r["elevation"]),
                     meta_src=r["src"])
        else:
            continue
        s["x"], s["y"] = xy(s["lon"], s["lat"])
        s["inside"] = bool(X0 < s["x"] < X1 and Y0 < s["y"] < Y1)
        out.append(s)
    return out


def _get(url, tries=3):
    for k in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read().decode()
        except Exception as e:                            # noqa: BLE001
            print("retry", url, e, flush=True)
            time.sleep(5 * (k + 1))
    raise RuntimeError(url)


def fetch_obs(day="2026-12-05", day2="2026-12-06"):
    """Download raw observations into obs/raw_<source>/ (each source its own folder). Parsed only as CSV/JSON."""
    for sub in ("raw_iem_meta", "raw_iem_asos", "raw_iem_hads", "raw_awdb"):
        (OBS / sub).mkdir(parents=True, exist_ok=True)
    meta = {}
    for net, sid, key in (("NM_ASOS", "SAF", "KSAF"), ("NM_DCP", "SFWN5", "SFWN5")):
        txt = _get(f"https://mesonet.agron.iastate.edu/api/1/network/{net}.json")
        (OBS / "raw_iem_meta" / f"{net}.json").write_text(txt)
        rows = json.loads(txt)["data"]
        r = [r for r in rows if r["id"] == sid]
        assert len(r) == 1, (net, sid)
        meta[key] = dict(latitude=r[0]["latitude"], longitude=r[0]["longitude"], elevation=r[0]["elevation"],
                         src=f"IEM {net} station table", name=r[0]["name"])
    (OBS / "station_meta.json").write_text(json.dumps(meta, indent=1) + "\n")
    y1, m1, d1 = day.split("-")
    y2, m2, d2 = day2.split("-")
    u = ("https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station=SAF&data=tmpf&data=metar"
         f"&year1={y1}&month1={int(m1)}&day1={int(d1)}&year2={y2}&month2={int(m2)}&day2={int(d2) + 1}"
         "&tz=Etc%2FUTC&format=onlycomma&latlon=no&elev=no&missing=M&trace=T&direct=no&report_type=3&report_type=4")
    (OBS / "raw_iem_asos" / "KSAF.csv").write_text(_get(u))
    for sid, shef in SHEF.items():
        u = (f"https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py?network=NM_DCP&stations={shef}"
             f"&sts={day}T00:00Z&ets={day2}T23:59Z")
        (OBS / "raw_iem_hads" / f"{shef}.csv").write_text(_get(u))
    u = ("https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/data?stationTriplets=922:NM:SNTL,921:NM:SNTL"
         f"&elements=TOBS&duration=HOURLY&beginDate={day}%2000:00&endDate={day2}%2023:00")
    (OBS / "raw_awdb" / "snotel_tobs.json").write_text(_get(u))
    (OBS / "fetched_utc.txt").write_text(datetime.utcnow().strftime("%Y-%m-%dT%H:%MZ") + "\n")


def _csv(path):
    txt = path.read_text() if path.exists() else ""
    if not txt.strip() or txt.lstrip().startswith("Error"):
        return []
    return list(csv.DictReader(io.StringIO(txt)))


def obs_at(st, when):
    """The observed 2 m temperature (F) for station st nearest the valid time `when` (UTC) within +-30 min, with its
    source and time offset; None if there is none (yet)."""
    best = None

    def take(v, t, src):
        nonlocal best
        off = (t - when).total_seconds() / 60
        if v is None or abs(off) > 30:
            return
        if best is None or abs(off) < abs(best["offset_min"]):
            best = dict(t_f=float(v), offset_min=off, src=src, time_utc=t.strftime("%Y-%m-%dT%H:%MZ"))

    if st["id"] == "KSAF":
        rows = _csv(OBS / "raw_iem_asos" / "KSAF.csv")
        for r in rows:
            if r.get("tmpf") in (None, "", "M"):
                continue
            t = datetime.strptime(r["valid"], "%Y-%m-%d %H:%M")
            routine = "SPECI" not in (r.get("metar") or "")
            off = (t - when).total_seconds() / 60
            if abs(off) <= 30 and routine:
                take(float(r["tmpf"]), t, "IEM ASOS METAR")
        return best
    if st["id"] in ("922", "921"):
        f = OBS / "raw_awdb" / "snotel_tobs.json"
        if f.exists():
            for blk in json.loads(f.read_text()):
                if not blk["stationTriplet"].startswith(st["id"] + ":"):
                    continue
                for v in blk["data"][0]["values"]:
                    t = datetime.strptime(v["date"], "%Y-%m-%d %H:%M") + timedelta(hours=8)    # AWDB hourly is PST
                    take(v.get("value"), t, "NRCS AWDB TOBS")
        if best is not None:
            return best
    col = {"922": "TAIRMZZ", "921": "TAIRMZZ", "SFWN5": "TAIRGZZ"}[st["id"]]
    for r in _csv(OBS / "raw_iem_hads" / f"{SHEF[st['id']]}.csv"):
        if r.get(col) not in (None, "", "M"):
            take(float(r[col]), datetime.strptime(r["utc_valid"][:16], "%Y-%m-%d %H:%M"), f"IEM SHEF {col}")
    return best


# ---------------------------------------------------------------------------------------------- all fields
def run_methods(i):
    t = t2_f(i)
    r_km, r2_by_r = choose_radius(t)
    m1, m1info = method1(t)
    m2, lf2 = method2(t, r_km)
    return dict(i=i, t=t, spd=wind_speed(i), m1=m1, m1info=m1info, m2=m2, lf2=lf2, r_km=r_km, r2_by_r=r2_by_r)


_RUNS = {}


def runs(i=FRAME):
    if i not in _RUNS:
        _RUNS[i] = run_methods(i)
    return _RUNS[i]


_M30 = {}


def m2_30(i=FRAME):
    if i not in _M30:
        R = runs(i)
        _M30[i] = method2_30m(R["lf2"], R["r_km"])
    return _M30[i]


def inside_dem():
    d = dem30()
    XX, YY = np.meshgrid(d["xs"], d["ys"])
    return (XX >= X0) & (XX <= X1) & (YY >= Y0) & (YY <= Y1)


def numbers():
    R = runs()
    t, spd = R["t"], R["spd"]
    out = dict(frame=dict(index=FRAME, file=NAMES[FRAME], utc=TUTC[FRAME].isoformat(), mst=mst(TUTC[FRAME]),
                          domain_mean_f=round(float(t.mean()), 2)),
               parameters=dict(window_cells=WIN, window_km=round(WIN * G2.dx, 2), sigma_cells=SIGMA,
                               sigma_km=round(SIGMA * G2.dx, 2), tpi_radius_km=R["r_km"],
                               tpi_cell_scale_m=DEM_CELL_PX * DEM_DX * 1e3, mountain_m=MTN_M, flat_dz_m=FLAT_DZ,
                               n_mountain_cells=int(MTN.sum())))
    out["tpi_radius_choice_median_r2"] = {f"{k:g} km": round(v, 3) for k, v in R["r2_by_r"].items()}
    # window-size evidence: the raw residual's spatial autocorrelation (cells above 2,500 m, isotropic, by FFT) and
    # the spread of model height inside a window
    r0, _ = resid_field(t)
    rr = np.where(MTN, r0 - r0[MTN].mean(), 0.0)
    mm_ = MTN.astype(float)
    num = fftconvolve(rr, rr[::-1, ::-1], mode="full")
    den = fftconvolve(mm_, mm_[::-1, ::-1], mode="full")
    cy, cx = H.shape[0] - 1, H.shape[1] - 1
    acf = num / np.maximum(den, 1) / (num[cy, cx] / den[cy, cx])
    rad = np.hypot(*np.mgrid[-cy:cy + 1, -cx:cx + 1])
    out["resid_acf_by_lag_km"] = {f"{lag * G2.dx:.2f}": round(float(acf[(np.abs(rad - lag) < .5) & (den > 500)].mean()), 3)
                                  for lag in (1, 2, 3, 4, 5, 6, 8, 10, 12, 15)}
    hs = {}
    for w in SENS_WIN:
        sd = np.sqrt(np.clip(box_mean(H ** 2, w) - box_mean(H, w) ** 2, 0, None))
        hs[f"{w * G2.dx:.1f} km"] = dict(median_m=round(float(np.median(sd[MTN]))), p5_m=round(float(np.percentile(sd[MTN], 5))),
                                         domain_min_m=round(float(sd.min()), 1))
    out["window_height_sd_mountain"] = hs
    out["raw"] = diagnostics(t, t, spd)
    out["raw"]["edge_phase_mean_jump_f"] = phase_jumps(t)
    out["m1"] = diagnostics(R["m1"], t, spd)
    out["m2"] = diagnostics(R["m2"], t, spd)
    # coefficients and variance explained
    lf1, lf2 = R["m1info"]["fit"], R["lf2"]
    per100 = lambda a: [round(float(np.percentile(a, q)) * 100, 2) for q in (25, 50, 75)]  # noqa: E731
    out["m1"]["lapse_f_per_100m_p25_p50_p75"] = dict(mountain=per100(lf1["beta"][..., 0][MTN]),
                                                    domain=per100(lf1["beta"][..., 0]))
    out["m1"]["window_r2_median"] = dict(mountain=round(float(np.median(lf1["r2"][MTN])), 3),
                                        domain=round(float(np.median(lf1["r2"])), 3))
    out["m1"]["share_of_raw_resid_variance_removed_mtn"] = round(
        1 - float(np.var((R["m1"] - t)[MTN] + R["m1info"]["resid"][MTN]) / np.var(R["m1info"]["resid"][MTN])), 3)
    b, c = lf2["beta"][..., 0], lf2["beta"][..., 1]
    out["m2"]["coefficients"] = dict(
        height_f_per_100m_p25_p50_p75=dict(mountain=per100(b[MTN]), domain=per100(b)),
        tpi_f_per_100m_p25_p50_p75=dict(mountain=per100(c[MTN]), domain=per100(c)),
        tpi_positive_share=dict(mountain=round(float((c[MTN] > 0).mean()), 3), domain=round(float((c > 0).mean()), 3)),
        within_window_corr_height_tpi_median=dict(mountain=round(float(np.median(lf2["pred_corr"][MTN])), 3),
                                                  domain=round(float(np.median(lf2["pred_corr"])), 3)))
    v = lambda a: float(np.var(a))  # noqa: E731
    out["m2"]["variance_explained"] = dict(
        window_r2_median=dict(mountain=round(float(np.median(lf2["r2"][MTN])), 3),
                              domain=round(float(np.median(lf2["r2"])), 3)),
        window_r2_median_height_only=dict(mountain=round(float(np.median(lf1["r2"][MTN])), 3),
                                          domain=round(float(np.median(lf1["r2"])), 3)),
        of_t2_variance=dict(mountain=round(1 - v((t - R["m2"])[MTN]) / v(t[MTN]), 4),
                            domain=round(1 - v(t - R["m2"]) / v(t), 4)),
        dropped_residual_sd_f=dict(mountain=round(float((t - R["m2"])[MTN].std()), 2),
                                   domain=round(float((t - R["m2"]).std()), 2)),
        height_only_fit_residual_sd_f=dict(mountain=round(float((t - lf1["fit"])[MTN].std()), 2),
                                           domain=round(float((t - lf1["fit"]).std()), 2)))
    tp = tpi333(R["r_km"])
    out["m2"]["tpi_wind_corr_mountain"] = round(float(np.corrcoef(tp[MTN], spd[MTN])[0, 1]), 3)
    i_s, i_l = place_cell("Ski Santa Fe"), place_cell("Lake Peak")
    out["places"] = {n: dict(cell=list(place_cell(n)), model_hgt_m=round(float(H[place_cell(n)])),
                             tpi_m=round(float(tp[place_cell(n)]), 1), xy_km=[round(PLACES[n]["xy"][0], 2),
                                                                                round(PLACES[n]["xy"][1], 2)])
                     for n in ("Ski Santa Fe", "Lake Peak", "Santa Fe Baldy")}
    out["places"]["Ski Santa Fe"]["m2_coeffs"] = dict(height_f_per_100m=round(float(b[i_s]) * 100, 2),
                                                      tpi_f_per_100m=round(float(c[i_s]) * 100, 2))
    # what makes the ski-base cell cold: compare it with its four neighbours
    nb = basin_cells().copy()
    nb[i_s] = False
    lu = D2["LU_INDEX"][0].astype(int)
    st = lambda k: D2[k][FRAME].astype(float)  # noqa: E731
    out["ski_base_cell"] = dict(
        lu_index=int(lu[i_s]), neighbours_lu_index=sorted(int(v) for v in lu[nb]),
        snowc=round(float(st("SNOWC")[i_s]), 2), neighbours_snowc=round(float(st("SNOWC")[nb].mean()), 2),
        tsk_k=round(float(st("TSK")[i_s]), 1), neighbours_tsk_k=round(float(st("TSK")[nb].mean()), 1),
        wind_ms=round(float(spd[i_s]), 1), neighbours_wind_ms=round(float(spd[nb].mean()), 1),
        t2_f=round(float(t[i_s]), 1), neighbours_t2_f=round(float(t[nb].mean()), 1),
        hgt_m=round(float(H[i_s])), neighbours_hgt_m=round(float(H[nb].mean())), tpi_m=round(float(tp[i_s])))
    r_raw0, _ = resid_field(t)
    opn = MTN & (lu != 1) & (st("SNOWC") >= .95)
    out["open_snow_cells_mountain"] = dict(n=int(opn.sum()), mean_resid_f=round(float(r_raw0[opn].mean()), 2),
                                           note="non-forest (LU_INDEX != 1) cells with SNOWC >= 0.95, above 2,500 m")
    calm = MTN & (spd < 1.5)
    out["calm_cells_mountain"] = dict(n=int(calm.sum()), mean_resid_f=round(float(r_raw0[calm].mean()), 2),
                                      windy_mean_resid_f=round(float(r_raw0[MTN & (spd >= 3)].mean()), 2))
    v_open = local_fit(t, [H, tp, (lu != 1).astype(float)])["fit"]
    out["variant_m2_plus_open_land"] = _short(diagnostics(v_open, t, spd))
    # where each method changes the field most, and what it does to the warm Pecos valley strip south of Pecos
    for k in ("m1", "m2"):
        dif = R[k] - t
        lo_, hi_ = np.unravel_index(dif.argmin(), dif.shape), np.unravel_index(dif.argmax(), dif.shape)
        out[k]["largest_cooling"] = dict(change_f=round(float(dif[lo_]), 1), raw_f=round(float(t[lo_]), 1),
                                         wind_ms=round(float(spd[lo_]), 1), **cell_info(*lo_))
        out[k]["largest_warming"] = dict(change_f=round(float(dif[hi_]), 1), raw_f=round(float(t[hi_]), 1),
                                         wind_ms=round(float(spd[hi_]), 1), **cell_info(*hi_))
        low = H <= MTN_M
        out[k]["below_2500m"] = dict(mean_change_f=round(float(dif[low].mean()), 3),
                                     change_sd_f=round(float(dif[low].std()), 2))
        urb = lu == 13
        out[k]["urban_cells"] = dict(n=int(urb.sum()), mean_change_f=round(float(dif[urb].mean()), 2))
    px, py = PLACES["Pecos"]["xy"]
    sv = (XX2 > px - 4) & (XX2 < px + 4) & (YY2 < py - 2)          # the strip south of Pecos inside the frame
    out["pecos_valley_south"] = dict(box_km=[round(px - 4, 1), round(px + 4, 1), round(Y0, 1), round(py - 2, 1)],
                                     raw_max_f=round(float(t[sv].max()), 1),
                                     m1_min_change_f=round(float((R["m1"] - t)[sv].min()), 1),
                                     m2_min_change_f=round(float((R["m2"] - t)[sv].min()), 1))
    # 30 m
    f30 = m2_30()
    ins = inside_dem()
    d = dem30()
    XXd, YYd = np.meshgrid(d["xs"], d["ys"])
    sx, sy = PLACES["Ski Santa Fe"]["xy"]
    lx, ly = PLACES["Lake Peak"]["xy"]
    s30 = float(on_dem(f30, np.array([sx]), np.array([sy]))[0])
    l30 = float(on_dem(f30, np.array([lx]), np.array([ly]))[0])
    out["m2_30m"] = dict(domain_mean_f=round(float(f30[ins].mean()), 3),
                         domain_mean_change_vs_raw_333m_f=round(float(f30[ins].mean() - t.mean()), 3),
                         min_f=round(float(f30[ins].min()), 2), max_f=round(float(f30[ins].max()), 2),
                         ski_base_f=round(s30, 2), lake_peak_f=round(l30, 2), base_minus_lake_f=round(s30 - l30, 2),
                         ski_base_dem_m=round(float(on_dem(d["z"], np.array([sx]), np.array([sy]))[0])),
                         lake_peak_dem_m=round(float(on_dem(d["z"], np.array([lx]), np.array([ly]))[0])),
                         dem_minus_cell_height_sd_m=round(float((d["z"] - G2.sample(
                             H, np.clip(XXd, X0 + 1e-6, X1 - 1e-6), np.clip(YYd, Y0 + 1e-6, Y1 - 1e-6)))[ins].std()),
                             1))
    # sensitivity (same diagnostics, one parameter changed at a time)
    sens = {}
    for w in SENS_WIN:
        m1w, _ = method1(t, w=w)
        m2w, _ = method2(t, R["r_km"], w=w)
        sens[f"window {w} cells ({w * G2.dx:.1f} km)"] = dict(m1=_short(diagnostics(m1w, t, spd)),
                                                             m2=_short(diagnostics(m2w, t, spd)))
    for s in SENS_SIGMA:
        m1s, _ = method1(t, sigma=s)
        sens[f"M1 sigma {s:g} cells ({s * G2.dx:.1f} km)"] = dict(m1=_short(diagnostics(m1s, t, spd)))
    for r in TPI_RADII:
        m2r, _ = method2(t, r)
        sens[f"M2 TPI radius {r:g} km"] = dict(m2=_short(diagnostics(m2r, t, spd)))
    out["sensitivity"] = sens
    # other frames: the same methods on 7 pm and 1 am, where the artefact is weak
    other = {}
    for name in ("wrfout_d02_2026-12-06_02_00_00", "wrfout_d02_2026-12-06_08_00_00"):
        j = NAMES.index(name)
        Rj = runs(j)
        other[mst(TUTC[j])] = dict(raw=_short(diagnostics(Rj["t"], Rj["t"], Rj["spd"])),
                                   m1=_short(diagnostics(Rj["m1"], Rj["t"], Rj["spd"])),
                                   m2=_short(diagnostics(Rj["m2"], Rj["t"], Rj["spd"])), tpi_radius_km=Rj["r_km"])
    out["other_frames"] = other
    # zoom: how much of the large-jump population lies in the basin square
    r_raw, _ = resid_field(t)
    inz = (XX2 > ZOOM.x0) & (XX2 < ZOOM.x1) & (YY2 > ZOOM.y0) & (YY2 < ZOOM.y1)
    big = MTN & (np.abs(r_raw) > 2 * r_raw[MTN].std())
    out["zoom"] = dict(extent_km=[round(ZOOM.x0, 2), round(ZOOM.x1, 2), round(ZOOM.y0, 2), round(ZOOM.y1, 2)],
                       share_of_domain_area=round(float(inz.mean()), 3),
                       share_of_big_residual_cells=round(float((big & inz).sum() / big.sum()), 3),
                       resid_sd_inside_f=round(float(r_raw[MTN & inz].std()), 2),
                       resid_sd_outside_f=round(float(r_raw[MTN & ~inz].std()), 2))
    out["stations"] = station_table()
    return out


def nearest_place(x, y):
    n, p = min(PLACES.items(), key=lambda kv: np.hypot(kv[1]["xy"][0] - x, kv[1]["xy"][1] - y))
    dx, dy = x - p["xy"][0], y - p["xy"][1]
    d = float(np.hypot(dx, dy))
    comp = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    b = comp[int(round((np.degrees(np.arctan2(dx, dy)) % 360) / 22.5)) % 16]
    return f"{d:.1f} km {b} of {n}" if d > .4 else f"at {n}"


def cell_info(i, j):
    lon, lat = PM(XC2[j] * 1e3, YC2[i] * 1e3, inverse=True)
    return dict(cell=[int(i), int(j)], lat=round(float(lat), 4), lon=round(float(lon), 4), hgt_m=round(float(H[i, j])),
                lu_index=int(D2["LU_INDEX"][0][i, j]), where=nearest_place(XC2[j], YC2[i]))


def _short(dg):
    return dict(resid_sd_f=round(dg["resid_sd_f"], 2), jump_max_f=round(dg["jumps"]["max"], 2),
                jump_p99_f=round(dg["jumps"]["p99"], 2), base_minus_lake_f=round(dg["base_minus_lake_f"], 2),
                floors_minus_ridges_f=round(dg["floors_minus_ridges_f"], 2),
                domain_mean_change_f=round(dg["domain_mean_change_f"], 3), resid_wind_r=round(dg["resid_wind_r"], 2))


def station_table():
    """Model values at the stations for 7 am (14 UTC) and, as a plumbing test, the latest on-hour frame with obs."""
    sts = station_meta()
    out = {}
    for when in (datetime(2026, 12, 6, 14), datetime(2026, 12, 6, 6)):
        i = TUTC.index(when)
        R = runs(i)
        f30 = m2_30(i)
        d = dem30()
        rows = []
        for s in sts:
            if not s["inside"]:
                rows.append(dict(id=s["id"], name=s["name"], inside=False))
                continue
            ij = G2.nearest_ij(s["x"], s["y"])
            p = (np.array([s["x"]]), np.array([s["y"]]))
            ob = obs_at(s, when)
            rows.append(dict(id=s["id"], name=s["name"], kind=s["kind"], lat=s["lat"], lon=s["lon"],
                             elev_m=round(s["elev_m"]), meta_src=s["meta_src"], cell=list(ij),
                             model_hgt_m=round(float(H[ij])), dem30_m=round(float(on_dem(d["z"], *p)[0])),
                             obs=ob, raw_f=round(float(R["t"][ij]), 1), m1_f=round(float(R["m1"][ij]), 1),
                             m2_f=round(float(R["m2"][ij]), 1), m2_30m_f=round(float(on_dem(f30, *p)[0]), 1),
                             raw_resid_f=round(float(resid_field(R["t"])[0][ij]), 1),
                             wind_ms=round(float(R["spd"][ij]), 1),
                             in_zoom=bool(ZOOM.x0 < s["x"] < ZOOM.x1 and ZOOM.y0 < s["y"] < ZOOM.y1)))
        out[when.strftime("%Y-%m-%dT%HZ")] = dict(mst=mst(when), rows=rows,
                                                  n_obs=sum(1 for r in rows if r.get("obs")),
                                                  resid_sd_f=round(float(resid_field(R["t"])[0][MTN].std()), 2))
    return out


# ---------------------------------------------------------------------------------------------- drawing helpers
def base_rgb(X, Y):
    s = on_dem(dem30()["shade"], X, Y)
    t = np.clip((s - .15) / (.95 - .15), 0, 1)
    ramp = LinearSegmentedColormap.from_list("land", [LAND_LO, LAND_HI])
    return .85 * ramp(t)[..., :3] + .15, s


def compose(field_rgb, X, Y, alpha=ALPHA, relief=0.0):
    b, s = base_rgb(X, Y)
    out = alpha * field_rgb + (1 - alpha) * b
    if relief:
        f = np.clip(s / np.sin(np.radians(SUN_ALT)), 0, 1.3)
        out = out * (1 - relief + relief * f[..., None])
    return np.clip(out, 0, 1)


def flat_ground_rgb():
    t = np.clip((np.sin(np.radians(SUN_ALT)) - .15) / (.95 - .15), 0, 1)
    return .85 * np.array(LinearSegmentedColormap.from_list("land", [LAND_LO, LAND_HI])(t)[:3]) + .15


def as_on_map(rgb, base=None):
    base = flat_ground_rgb() if base is None else base
    return ALPHA * np.asarray(rgb) + (1 - ALPHA) * base


def pixel_xy(nx, ny, view):
    xs = view.x0 + (np.arange(nx) + .5) / nx * view.fw
    ys = view.y1 - (np.arange(ny) + .5) / ny * view.fh
    return np.meshgrid(xs, ys)


def ax_pixels(fig, ax):
    bb = ax.get_position()
    W, Hh = fig.get_size_inches() * fig.dpi
    return int(round(bb.width * W)), int(round(bb.height * Hh))


class Scale:
    def __init__(self, kind, lo, hi, step, units):
        self.kind, self.lo, self.hi, self.step, self.units = kind, lo, hi, step, units

    def rgb(self, v):
        v = np.asarray(v, float)
        cmap = DIVMAP if self.kind == "div" else VIRIDIS
        return np.asarray(cmap(np.clip((v - self.lo) / (self.hi - self.lo), 0, 1)))[..., :3]

    def ticks(self):
        return list(np.arange(np.ceil(self.lo / self.step) * self.step, self.hi + 1e-9, self.step))


def temp_scale(values):
    vmin, vmax = min(float(v.min()) for v in values), max(float(v.max()) for v in values)
    return Scale("viridis", float(np.floor(vmin)), float(np.ceil(vmax)), 5, "°F")


def inch_axes(fig, x0, y0, w, h):
    W, Hh = fig.get_size_inches()
    a = fig.add_axes([x0 / W, y0 / Hh, w / W, h / Hh])
    a.set_xlim(0, w)
    a.set_ylim(0, h)
    a.set_axis_off()
    return a


def map_axes(fig, x0, y0, w, view):
    h = w * view.fh / view.fw
    a = inch_axes(fig, x0, y0, w, h)
    a.set_xlim(view.x0, view.x1)
    a.set_ylim(view.y0, view.y1)
    a.set_aspect("equal")
    return a, h


def show(ax, rgb, view):
    ax.imshow(rgb, extent=(view.x0, view.x1, view.y0, view.y1), origin="upper", interpolation="nearest", zorder=1,
              aspect=ax.get_aspect())
    ax.set_xlim(view.x0, view.x1)
    ax.set_ylim(view.y0, view.y1)


def field_image(fig, ax, sampler, scale, view, relief=0.0):
    nx, ny = ax_pixels(fig, ax)
    X, Y = pixel_xy(nx, ny, view)
    v = sampler(X, Y)
    return compose(scale.rgb(v), X, Y, relief=relief), v


def s333(f, how="bilinear"):
    return lambda X, Y: G2.sample(f, X, Y, how)


def s30(f):
    return lambda X, Y: on_dem(f, X, Y)


def map_factor():
    out = []
    for x, y in ((X0, Y0), (X1, Y0), (X0, Y1), (X1, Y1), ((X0 + X1) / 2, (Y0 + Y1) / 2)):
        a = PM((x - .5) * 1e3, y * 1e3, inverse=True)
        b = PM((x + .5) * 1e3, y * 1e3, inverse=True)
        out.append(1.0 / (pdm.GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3))
    return out[-1], (min(out), max(out))


MF, MF_RANGE = map_factor()


def scale_bar(kax, x0_in, y_in, km, map_w_in, view, k, color=INK2):
    """Bar of `km` ground km in inch units: projection length = km x map factor, checked geodesically at the view
    centre."""
    proj_km = km * MF
    xc, yc = (view.x0 + view.x1) / 2, (view.y0 + view.y1) / 2
    a = PM((xc - proj_km / 2) * 1e3, yc * 1e3, inverse=True)
    b = PM((xc + proj_km / 2) * 1e3, yc * 1e3, inverse=True)
    ground = pdm.GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3
    assert abs(ground - km) / km < .002, (ground, km)
    L = proj_km / view.fw * map_w_in
    lw = 1.6 * k + .4
    kax.plot([x0_in, x0_in + L], [y_in, y_in], color=color, lw=lw, solid_capstyle="butt", zorder=5)
    for xx in (x0_in, x0_in + L / 2, x0_in + L):
        kax.plot([xx, xx], [y_in, y_in + .07 * k + .02], color=color, lw=lw * .65, zorder=5)
    kax.text(x0_in + L / 2, y_in - .06 * k - .02, f"{km:g} km", ha="center", va="top", color=color,
             fontproperties=mm.font(12.8 * k + 1.0))
    return L, ground


def north_arrow(kax, x_in, y_in, length_in, view, k, color=INK2):
    xc, yc = (view.x0 + view.x1) / 2, (view.y0 + view.y1) / 2
    lon, lat = PM(xc * 1e3, yc * 1e3, inverse=True)
    nx, ny = np.array(PM(lon, lat + .05)) / 1e3
    ang = float(np.degrees(np.arctan2(nx - xc, ny - yc)))
    assert abs(ang) < 1.0, ang
    a = np.radians(ang)
    kax.annotate("", xy=(x_in + length_in * np.sin(a), y_in + length_in * np.cos(a)), xytext=(x_in, y_in),
                 arrowprops=dict(arrowstyle="-|>", lw=1.2 * k + .2, color=color, mutation_scale=12 * k + 4))
    kax.text(x_in + (length_in + .04) * np.sin(a), y_in + length_in + .04, "N", ha="center", va="bottom",
             color=color, fontproperties=mm.font(12.8 * k + 1.0, "SemiBold"))
    return ang


def key_bar(kax, scale, x0, y0, length, thick, k, vertical, sat_lo=False, sat_hi=False, fmt="{:g}"):
    """Continuous key in inch units, in the colours a flat cell shows on the map; triangles mark saturation."""
    t = np.linspace(0, 1, 600)
    rgb = as_on_map(scale.rgb(scale.lo + t * (scale.hi - scale.lo)))
    fp = mm.font(12.8 * k + 1.0)
    if vertical:
        kax.imshow(rgb[::-1, None, :], extent=(x0, x0 + thick, y0, y0 + length), aspect="auto",
                   interpolation="nearest", zorder=2)
    else:
        kax.imshow(rgb[None, :, :], extent=(x0, x0 + length, y0, y0 + thick), aspect="auto",
                   interpolation="nearest", zorder=2)
    for v in scale.ticks():
        f = (v - scale.lo) / (scale.hi - scale.lo)
        lab = minus(fmt.format(v)) if not (scale.kind == "div" and v > 0) else "+" + fmt.format(v)
        if vertical:
            kax.text(x0 + thick + .07 * k + .02, y0 + f * length, lab, ha="left", va="center", color=INK2,
                     fontproperties=fp)
        else:
            kax.text(x0 + f * length, y0 - .05 * k - .02, lab, ha="center", va="top", color=INK2, fontproperties=fp)
    tri = thick * .9
    if sat_hi:
        c = as_on_map(scale.rgb(scale.hi))
        pts = ([(x0, y0 + length), (x0 + thick / 2, y0 + length + tri), (x0 + thick, y0 + length)] if vertical else
               [(x0 + length, y0), (x0 + length + tri, y0 + thick / 2), (x0 + length, y0 + thick)])
        kax.add_patch(Polygon(pts, closed=True, facecolor=c, edgecolor="none"))
    if sat_lo:
        c = as_on_map(scale.rgb(scale.lo))
        pts = ([(x0, y0), (x0 + thick / 2, y0 - tri), (x0 + thick, y0)] if vertical else
               [(x0, y0), (x0 - tri, y0 + thick / 2), (x0, y0 + thick)])
        kax.add_patch(Polygon(pts, closed=True, facecolor=c, edgecolor="none"))


def draw_places(ax, names, k, city=False, hollow=False):
    """Markers then labels, each label at the first offset clear of all other text and every marker (make_stills).
    hollow=True draws open markers (ink ring with a white halo) so the cell under the place stays visible."""
    style = {"city": ("o", 6.2), "town": ("o", 4.4), "peak": ("^", 7.2), "ski": ("D", 4.8)}
    if city:
        ax.add_patch(PathPatch(CITY, facecolor="none", edgecolor=INK, lw=.7 * k + .2, alpha=.4, zorder=8))
    pts = []
    for n in names:
        p = PLACES[n]
        m, ms = style[p["kind"]]
        ms = ms * k + 1.4
        if hollow:
            ms = ms * 1.25
            ax.plot([p["xy"][0]], [p["xy"][1]], marker=m, ms=ms, mfc="none", mec=INK, mew=1.3 * k + .3, ls="none",
                    zorder=19, path_effects=[pe.withStroke(linewidth=2.6 * k + .8, foreground="white")])
        else:
            ax.plot([p["xy"][0]], [p["xy"][1]], marker=m, ms=ms, color=INK, mec="white", mew=.9 * k + .2,
                    ls="none", zorder=19)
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
        fp = mm.font(16.0 * k + 1.2, "SemiBold") if kind == "city" else mm.font(13.4 * k + 1.1)
        avoid = [b for o, b in boxes.items() if o != n]
        t = cm.place_label(ax, n, x, y, fp, INK, halo_fx=mm.halo(3.0 * k + .5), offsets=offs, avoid=avoid)
        if t is None:
            missed.append(n)
    return missed


def isolines(ax, fine, xs, ys, levels, k):
    """Lines traced on the field after light smoothing (sigma 0.25 km), rings < 3 km dropped (make_stills)."""
    sm = gaussian_filter(fine, sigma=.25 / abs(xs[1] - xs[0]))
    for lev, col, lw, lab in levels:
        segs = cm.contour_lines(xs, ys, sm, lev, min_len=3.0)
        for s in segs:
            ax.plot(s[:, 0], s[:, 1], color=col, lw=lw * k + .25, zorder=7, solid_capstyle="round",
                    solid_joinstyle="round")
        placed = 0
        for s in sorted(segs, key=lambda q: -np.hypot(*np.diff(q, axis=0).T).sum()):
            if placed >= 2:
                break
            t = cm.label_line(ax, s, lab, col, mm.font(11.5 * k + 1.0, "SemiBold"), mm.halo(2.6 * k + .5))
            if t is not None:
                t.set_zorder(24)
                placed += 1


# ---------------------------------------------------------------------------------------------- figures
DESK_W, PHONE_W = 12.0, 5.0
DESK_DPI, PHONE_DPI = 200, 216
PANEL_NAMES = ["Raw 333 m", "Height-aware smoothing", "Terrain regression"]


def three_fields():
    R = runs()
    return [R["t"], R["m1"], R["m2"]]


def before_after(phone):
    fields = three_fields()
    scale = temp_scale(fields)
    when = mst(TUTC[FRAME])
    if phone:
        k = .56
        W, lab_h, gap, key_h = PHONE_W, .36, .16, 1.0
        mh = W * FULL.fh / FULL.fw
        Hh = 3 * (lab_h + mh) + 2 * gap + key_h
        fig = plt.figure(figsize=(W, Hh), dpi=PHONE_DPI)
        axes = []
        for n in range(3):
            ytop = Hh - n * (lab_h + mh + gap)
            ax, _ = map_axes(fig, 0, ytop - lab_h - mh, W, FULL)
            fig.text(0, (ytop - .03) / Hh, PANEL_NAMES[n], ha="left", va="top", color=INK,
                     fontproperties=mm.font(18 * k + 1.5, "SemiBold"))
            axes.append(ax)
        kax = inch_axes(fig, 0, 0, W, key_h - .06)
        kax.text(0, key_h - .1, f"°F at {when}", ha="left", va="top", color=INK2, fontproperties=mm.font(12.8 * k + 1))
        key_bar(kax, scale, .12, key_h - .62, 2.9, .13, k, False)
        scale_bar(kax, W - 1.75, key_h - .55, 10, W, FULL, k)
        north_arrow(kax, W - .14, key_h - .78, .3, FULL, k)
    else:
        k = .74
        W, gap, lab_h, key_h = DESK_W, .22, .44, 1.12
        mw = (W - 2 * gap) / 3
        mh = mw * FULL.fh / FULL.fw
        Hh = lab_h + mh + key_h
        fig = plt.figure(figsize=(W, Hh), dpi=DESK_DPI)
        axes = []
        for n in range(3):
            ax, _ = map_axes(fig, n * (mw + gap), key_h, mw, FULL)
            fig.text(n * (mw + gap) / W, 1 - .02 / Hh, PANEL_NAMES[n], ha="left", va="top", color=INK,
                     fontproperties=mm.font(18.5, "SemiBold"))
            axes.append(ax)
        kax = inch_axes(fig, 0, 0, W, key_h - .1)
        kax.text(0, key_h - .14, f"°F at {when}", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        key_bar(kax, scale, .2, key_h - .72, 4.6, .2, 1.0, False)
        scale_bar(kax, W - 2.3, key_h - .62, 10, mw, FULL, 1.0)
        north_arrow(kax, W - .2, key_h - .95, .42, FULL, 1.0)
    for ax, f in zip(axes, fields):
        rgb, _ = field_image(fig, ax, s333(f), scale, FULL, relief=RELIEF)
        show(ax, rgb, FULL)
        draw_places(ax, ["Santa Fe", "Santa Fe Baldy"], k)
    return fig, dict(scale=[scale.lo, scale.hi])


def locator(fig, x0, y0, w, k):
    """Small whole-domain locator: hillshade, the basin square outlined, Santa Fe marked, its own scale bar."""
    ax, h = map_axes(fig, x0, y0, w, FULL)
    nx, ny = ax_pixels(fig, ax)
    X, Y = pixel_xy(nx, ny, FULL)
    b, _ = base_rgb(X, Y)
    show(ax, b, FULL)
    ax.add_patch(Rectangle((FULL.x0, FULL.y0), FULL.fw, FULL.fh, facecolor="none", edgecolor=INK3, lw=.6, zorder=3))
    ax.add_patch(Rectangle((ZOOM.x0, ZOOM.y0), ZOOM.fw, ZOOM.fh, facecolor="none", edgecolor=INK, lw=1.3, zorder=4))
    p = PLACES["Santa Fe"]["xy"]
    ax.plot([p[0]], [p[1]], marker="o", ms=4, color=INK, mec="white", mew=.6, ls="none", zorder=5)
    ax.annotate("Santa Fe", p, xytext=(0, -5), textcoords="offset points", ha="center", va="top", color=INK,
                fontproperties=mm.font(10.5), path_effects=mm.halo(2.2), zorder=6)
    return ax, h


def zoom_basin():
    R = runs()
    fields = three_fields()
    inz = (XX2 > ZOOM.x0 - 1) & (XX2 < ZOOM.x1 + 1) & (YY2 > ZOOM.y0 - 1) & (YY2 < ZOOM.y1 + 1)
    scale = temp_scale([f[inz] for f in fields])
    when = mst(TUTC[FRAME])
    k = .74
    W, gap, lab_h, key_h = DESK_W, .22, .44, 1.78
    mw = (W - 2 * gap) / 3
    mh = mw * ZOOM.fh / ZOOM.fw
    Hh = lab_h + mh + key_h
    fig = plt.figure(figsize=(W, Hh), dpi=DESK_DPI)
    axes = []
    for n in range(3):
        ax, _ = map_axes(fig, n * (mw + gap), key_h, mw, ZOOM)
        fig.text(n * (mw + gap) / W, 1 - .02 / Hh, PANEL_NAMES[n], ha="left", va="top", color=INK,
                 fontproperties=mm.font(18.5, "SemiBold"))
        axes.append(ax)
    kax = inch_axes(fig, 0, 0, W, key_h - .1)
    kax.text(0, key_h - .14, f"°F at {when}", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    key_bar(kax, scale, .2, key_h - .72, 4.6, .2, 1.0, False)
    scale_bar(kax, W - 3.7, key_h - .62, 2, mw, ZOOM, 1.0)
    north_arrow(kax, W - 2.45, key_h - .95, .42, ZOOM, 1.0)
    lw_in = 1.1
    lax, lh = locator(fig, W - lw_in, .42, lw_in, k)
    sax = inch_axes(fig, W - lw_in, 0, lw_in, .4)
    scale_bar(sax, .02, .3, 10, lw_in, FULL, .6)
    for ax, f in zip(axes, fields):
        rgb, _ = field_image(fig, ax, s333(f, "nearest"), scale, ZOOM, relief=RELIEF)
        show(ax, rgb, ZOOM)
        draw_places(ax, ["Santa Fe Baldy", "Lake Peak", "Ski Santa Fe"], k, hollow=True)
    return fig, dict(scale=[scale.lo, scale.hi], extent=[ZOOM.x0, ZOOM.x1, ZOOM.y0, ZOOM.y1])


def removed():
    R = runs()
    t = R["t"]
    diffs = [R["m1"] - t, R["m2"] - t]
    hi = max(float(np.percentile(np.abs(d), 99.5)) for d in diffs)
    L = float(np.ceil(hi / 2) * 2)
    step = 2 if L <= 8 else 4
    scale = Scale("div", -L, L, step, "°F")
    sat_lo = any(d.min() < -L for d in diffs)
    sat_hi = any(d.max() > L for d in diffs)
    names = ["Height-aware smoothing", "Terrain regression"]
    k = .9
    W, gap, lab_h, key_h = DESK_W, .3, .46, 1.12
    mw = (W - gap) / 2
    mh = mw * FULL.fh / FULL.fw
    Hh = lab_h + mh + key_h
    fig = plt.figure(figsize=(W, Hh), dpi=DESK_DPI)
    axes = []
    for n in range(2):
        ax, _ = map_axes(fig, n * (mw + gap), key_h, mw, FULL)
        fig.text(n * (mw + gap) / W, 1 - .02 / Hh, names[n], ha="left", va="top", color=INK,
                 fontproperties=mm.font(18.5, "SemiBold"))
        axes.append(ax)
    kax = inch_axes(fig, 0, 0, W, key_h - .1)
    kax.text(0, key_h - .14, "Method minus raw, °F", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    key_bar(kax, scale, .3, key_h - .72, 4.6, .2, 1.0, False, sat_lo=sat_lo, sat_hi=sat_hi)
    scale_bar(kax, W - 2.6, key_h - .62, 10, mw, FULL, 1.0)
    north_arrow(kax, W - .2, key_h - .95, .42, FULL, 1.0)
    for ax, d in zip(axes, diffs):
        rgb, _ = field_image(fig, ax, s333(d), scale, FULL)
        show(ax, rgb, FULL)
        draw_places(ax, ["Santa Fe", "Santa Fe Baldy", "Ski Santa Fe", "Pecos"], k)
    return fig, dict(limit=L, sat_lo=sat_lo, sat_hi=sat_hi,
                     p995_abs=[round(float(np.percentile(np.abs(d), 99.5)), 2) for d in diffs],
                     max_abs=[round(float(np.abs(d).max()), 2) for d in diffs])


def downscaled(phone):
    f30 = m2_30()
    ins = inside_dem()
    raw = runs()["t"]
    scale = temp_scale([f30[ins], raw])                    # same limits as the raw hero when the range allows
    when = mst(TUTC[FRAME])
    k = .56 if phone else 1.0
    if phone:
        W = PHONE_W
        top, key_h = .62, 1.0
        mh = W * FULL.fh / FULL.fw
        Hh = top + mh + key_h
        fig = plt.figure(figsize=(W, Hh), dpi=PHONE_DPI)
        ax, _ = map_axes(fig, 0, key_h, W, FULL)
        fig.text(0, 1 - .04 / Hh, "Terrain regression, 30 m", ha="left", va="top", color=INK,
                 fontproperties=mm.font(18 * k + 1.5, "SemiBold"))
        fig.text(0, 1 - .34 / Hh, f"°F at {when}", ha="left", va="top", color=INK2,
                 fontproperties=mm.font(12.8 * k + 1.0))
        kax = inch_axes(fig, 0, 0, W, key_h - .06)
        key_bar(kax, scale, .12, key_h - .38, 2.9, .13, k, False)
        scale_bar(kax, W - 1.45, key_h - .31, 5, W, FULL, k)
        north_arrow(kax, W - .14, key_h - .52, .3, FULL, k)
        labels = ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado", "La Cienega"]
    else:
        W, mw, gap = DESK_W, 9.35, .32
        mh = mw * FULL.fh / FULL.fw
        Hh = mh
        fig = plt.figure(figsize=(W, Hh), dpi=DESK_DPI)
        ax, _ = map_axes(fig, 0, 0, mw, FULL)
        col = inch_axes(fig, mw + gap, 0, W - mw - gap, Hh)
        col.text(0, Hh - .02, "Terrain", ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
        col.text(0, Hh - .40, "regression", ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
        col.text(0, Hh - .84, "30 m grid", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        tm, day = when.split(" MST, ")
        col.text(0, Hh - 1.14, f"{tm} MST", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        col.text(0, Hh - 1.44, day, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
        kl = 4.6
        ky1 = Hh - 2.1
        col.text(.62, ky1 + .12, "°F", ha="left", va="bottom", color=INK2, fontproperties=mm.font(13.8, "SemiBold"))
        key_bar(col, scale, .62, ky1 - kl, kl, .26, k, True)
        scale_bar(col, 0.02, ky1 - kl - 1.0, 5, mw, FULL, k)
        north_arrow(col, 1.95, ky1 - kl - 1.2, .42, FULL, k)
        labels = ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado", "La Cienega",
                  "Pojoaque", "Glorieta", "Pecos"]
    rgb, v = field_image(fig, ax, s30(f30), scale, FULL, relief=RELIEF)
    show(ax, rgb, FULL)
    d = dem30()
    xs, ys = d["xs"], d["ys"]
    fine = f30[::3, ::3]                                   # 90 m for the isoline
    missed = draw_places(ax, labels, k, city=True)
    if fine.max() >= 32:
        isolines(ax, fine, xs[::3], ys[::3], [(32, INK, 1.4, "32°F")], k)
    isolines(ax, fine, xs[::3], ys[::3], [(25, INK2, .8, "25°F")], k)
    return fig, dict(scale=[scale.lo, scale.hi], missed=missed, has_32F=bool(fine.max() >= 32))


CAT = [fs.cat(i, 3) for i in range(3)]                    # well-separated viridis samples for the three fields


def metrics_fig(nums):
    """Dot plot of the four headline diagnostics for raw, M1 and M2 (values from numbers.json)."""
    rows = [("raw", PANEL_NAMES[0]), ("m1", PANEL_NAMES[1]), ("m2", PANEL_NAMES[2])]
    panels = [("Residual s.d.", "°F, above 2,500 m", lambda d: d["resid_sd_f"]),
              ("Largest jump", "°F, flat neighbours", lambda d: d["jumps"]["max"]),
              ("Floors − ridges", "°F, equal height", lambda d: d["floors_minus_ridges_f"]),
              ("Base − Lake Peak", "°F, single cells", lambda d: d["base_minus_lake_f"])]
    W, Hh = DESK_W, 3.05
    fig = plt.figure(figsize=(W, Hh), dpi=DESK_DPI)
    lab_w, gap = 2.95, .42
    pw = (W - lab_w - (len(panels) - 1) * gap) / len(panels)
    top, row_dy, y_first = .78, .62, .38
    ph = Hh - top
    for r, (_, name) in enumerate(rows):
        fig.text(0, (ph - y_first - r * row_dy) / Hh, name, ha="left", va="center", color=INK,
                 fontproperties=mm.font(15.5))
    fp = mm.font(13.5)
    for p, (title, unit, fn) in enumerate(panels):
        x0 = lab_w + p * (pw + gap)
        vals = [fn(nums[k]) for k, _ in rows]
        lo, hi = min(0.0, min(vals)), max(0.0, max(vals))
        span = hi - lo
        xl = (lo - (.42 * span if min(vals) < 0 else .03 * span), hi + (.42 * span if max(vals) > 0 else .03 * span))
        ax = inch_axes(fig, x0, 0, pw, ph)
        ax.set_xlim(*xl)
        ax.set_ylim(ph, 0)
        fig.text(x0 / W, 1 - .02 / Hh, title, ha="left", va="top", color=INK, fontproperties=mm.font(15.5, "SemiBold"))
        fig.text(x0 / W, 1 - .34 / Hh, unit, ha="left", va="top", color=INK2, fontproperties=mm.font(12.5))
        off = (xl[1] - xl[0]) * .045
        for r, v in enumerate(vals):
            y = y_first + r * row_dy
            ax.plot([0, v], [y, y], color="#e6e4df", lw=6, solid_capstyle="butt", zorder=1)
            ax.plot([v], [y], "o", ms=11, color=CAT[r], zorder=3)
            ax.text(v + (off if v >= 0 else -off), y, minus(f"{v:.1f}"), ha="left" if v >= 0 else "right",
                    va="center", color=INK, fontproperties=fp)
        ax.plot([0, 0], [.05, ph - .05], color=INK3, lw=1.0, zorder=0)
    return fig, {}


def stations_fig(table):
    """Observed vs model at the stations, for each valid time that has observations."""
    times = [(k, v) for k, v in table.items() if v["n_obs"]]
    if not times:
        return None, dict(skipped="no observations yet")
    series = [("raw_f", PANEL_NAMES[0], CAT[0], "o"), ("m1_f", PANEL_NAMES[1], CAT[1], "o"),
              ("m2_f", PANEL_NAMES[2], CAT[2], "o"), ("m2_30m_f", "Terrain regression, 30 m", CAT[2], "D")]
    rows_all = [[r for r in v["rows"] if r.get("obs")] for _, v in times]
    nrow = sum(len(r) for r in rows_all)
    W, row_h, head_h, tick_h, key_h = DESK_W, .5, .5, .42, .5
    Hh = .05 + len(times) * (head_h + .08) + nrow * row_h + tick_h + key_h
    fig = plt.figure(figsize=(W, Hh), dpi=DESK_DPI)
    dz_x, plot_x0 = 2.78, 3.85
    pw = W - plot_x0 - .45
    allv = [r["obs"]["t_f"] for rr in rows_all for r in rr] + [r[s] for rr in rows_all for r in rr for s, *_ in series]
    lo, hi = np.floor(min(allv) / 5) * 5 - 1, np.ceil(max(allv) / 5) * 5 + 1
    y = Hh - .05
    axes = []
    for (key, v), rows in zip(times, rows_all):
        fig.text(0, y / Hh, v["mst"], ha="left", va="top", color=INK, fontproperties=mm.font(16.5, "SemiBold"))
        fig.text(dz_x / W, (y - .06) / Hh, "Cell − site height", ha="left", va="top", color=INK2,
                 fontproperties=mm.font(12.5))
        y -= head_h
        ax = inch_axes(fig, plot_x0, y - len(rows) * row_h, pw, len(rows) * row_h)
        ax.set_xlim(lo, hi)
        ax.set_ylim(len(rows) * row_h, 0)
        for r, st in enumerate(rows):
            yy = (r + .5) * row_h
            fig.text(0, (y - yy) / Hh, st["name"], ha="left", va="center", color=INK, fontproperties=mm.font(14))
            dz = st["model_hgt_m"] - st["elev_m"]
            fig.text(dz_x / W, (y - yy) / Hh, minus(f"{dz:+d} m"), ha="left", va="center", color=INK2,
                     fontproperties=mm.font(12.5))
            ax.plot([lo, hi], [yy, yy], color="#e6e4df", lw=.8, zorder=0)
            for j, (s, _, c, m) in enumerate(series):
                ax.plot([st[s]], [yy + (j - 1.5) * .07], marker=m, ms=8 if m == "o" else 7, color=c, ls="none",
                        zorder=3, mfc=c if m == "o" else "white", mew=1.6)
            ax.plot([st["obs"]["t_f"]], [yy], marker="|", ms=22, mew=2.6, color=INK, zorder=4)
        axes.append(ax)
        y -= len(rows) * row_h + .08
    ax = axes[-1]
    nb = len(rows_all[-1]) * row_h
    ticks = np.arange(np.ceil(lo / 5) * 5, hi, 5)
    for v in ticks:
        ax.text(v, nb + .07, minus(f"{v:g}"), ha="center", va="top", color=INK2, fontproperties=mm.font(12.5))
    ax.text(hi, nb + .07, "°F", ha="right", va="top", color=INK2, fontproperties=mm.font(12.5, "SemiBold"))
    kax = inch_axes(fig, 0, 0, W, key_h)
    xk = 0.0
    kax.plot([xk + .08], [.24], marker="|", ms=18, mew=2.6, color=INK)
    kax.text(xk + .2, .24, "Observed", va="center", color=INK, fontproperties=mm.font(12.5))
    xk = 1.35
    for s, name, c, m in series:
        kax.plot([xk + .08], [.24], marker=m, ms=8 if m == "o" else 7, color=c, mfc=c if m == "o" else "white",
                 mew=1.6, ls="none")
        t = kax.text(xk + .22, .24, name, va="center", color=INK, fontproperties=mm.font(12.5))
        fig.canvas.draw()
        bb = t.get_window_extent(fig.canvas.get_renderer())
        xk += .22 + bb.width / fig.dpi + .3
    return fig, dict(times=[k for k, _ in times], n_rows=nrow, xlim=[float(lo), float(hi)])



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


def write_tables(nums):
    """Markdown tables for the README, written from numbers.json so nothing is retyped."""
    L = []
    hdr = "| | Raw 333 m | Height-aware smoothing | Terrain regression |\n|---|---|---|---|"
    f = lambda v, p=1: minus(f"{v:.{p}f}")  # noqa: E731
    r, a, b = nums["raw"], nums["m1"], nums["m2"]
    L += ["### Headline numbers, 7 am MST", "", hdr]
    L.append(f"| Residual s.d. above 2,500 m (°F) | {f(r['resid_sd_f'], 2)} | {f(a['resid_sd_f'], 2)} | "
             f"{f(b['resid_sd_f'], 2)} |")
    L.append(f"| Residual vs 10 m wind, r | {f(r['resid_wind_r'], 2)} | {f(a['resid_wind_r'], 2)} | "
             f"{f(b['resid_wind_r'], 2)} |")
    L.append(f"| Largest jump, flat neighbours (°F) | {f(r['jumps']['max'])} | {f(a['jumps']['max'])} | "
             f"{f(b['jumps']['max'])} |")
    L.append(f"| 99th pct jump, flat neighbours (°F) | {f(r['jumps']['p99'])} | {f(a['jumps']['p99'])} | "
             f"{f(b['jumps']['p99'])} |")
    L.append(f"| Ski base (°F) | {f(r['ski_base_f'])} | {f(a['ski_base_f'])} | {f(b['ski_base_f'])} |")
    L.append(f"| Lake Peak (°F) | {f(r['lake_peak_f'])} | {f(a['lake_peak_f'])} | {f(b['lake_peak_f'])} |")
    L.append(f"| Ski base − Lake Peak (°F) | {f(r['base_minus_lake_f'])} | {f(a['base_minus_lake_f'])} | "
             f"{f(b['base_minus_lake_f'])} |")
    L.append(f"| Ski base and 4 neighbours − Lake Peak (°F) | {f(r['basin5_minus_lake_f'])} | "
             f"{f(a['basin5_minus_lake_f'])} | {f(b['basin5_minus_lake_f'])} |")
    L.append(f"| Valley floors − ridges at equal height (°F) | {f(r['floors_minus_ridges_f'], 2)} | "
             f"{f(a['floors_minus_ridges_f'], 2)} | {f(b['floors_minus_ridges_f'], 2)} |")
    L.append(f"| Domain-mean change (°F) | 0 | {f(a['domain_mean_change_f'], 3)} | "
             f"{f(b['domain_mean_change_f'], 3)} |")
    L.append(f"| Mean change above 2,500 m (°F) | 0 | {f(a['mtn_mean_change_f'], 3)} | "
             f"{f(b['mtn_mean_change_f'], 3)} |")
    L.append(f"| Change, 1st to 99th pct (°F) | | {f(a['change_p1_p99_f'][0])} to {f(a['change_p1_p99_f'][1])} | "
             f"{f(b['change_p1_p99_f'][0])} to {f(b['change_p1_p99_f'][1])} |")
    L.append(f"| Change, min to max (°F) | | {f(a['change_min_f'])} to {f(a['change_max_f'])} | "
             f"{f(b['change_min_f'])} to {f(b['change_max_f'])} |")
    L.append(f"| Domain min to max (°F) | {f(r['domain_min_f'])} to {f(r['domain_max_f'])} | "
             f"{f(a['domain_min_f'])} to {f(a['domain_max_f'])} | {f(b['domain_min_f'])} to {f(b['domain_max_f'])} |")
    L += ["", "### Sensitivity (one parameter changed at a time)", "",
          "| Setting | Method | Residual s.d. (°F) | Largest jump (°F) | Floors − ridges (°F) | Ski base − Lake Peak (°F) "
          "| Mean change (°F) |", "|---|---|---|---|---|---|---|"]
    for k, v in nums["sensitivity"].items():
        for m, d in v.items():
            L.append(f"| {k} | {'M1' if m == 'm1' else 'M2'} | {f(d['resid_sd_f'], 2)} | {f(d['jump_max_f'])} | "
                     f"{f(d['floors_minus_ridges_f'], 2)} | {f(d['base_minus_lake_f'])} | "
                     f"{f(d['domain_mean_change_f'], 3)} |")
    L += ["", "### Other frames (artefact weak)", "",
          "| Frame | Field | Residual s.d. (°F) | Largest jump (°F) | Floors − ridges (°F) | Ski base − Lake Peak (°F) "
          "| Mean change (°F) |", "|---|---|---|---|---|---|---|"]
    for k, v in nums["other_frames"].items():
        for m in ("raw", "m1", "m2"):
            d = v[m]
            L.append(f"| {k} | {dict(raw='Raw', m1='M1', m2='M2')[m]} | {f(d['resid_sd_f'], 2)} | "
                     f"{f(d['jump_max_f'])} | {f(d['floors_minus_ridges_f'], 2)} | {f(d['base_minus_lake_f'])} | "
                     f"{f(d['domain_mean_change_f'], 3)} |")
    for key, v in nums["stations"].items():
        L += ["", f"### Stations, {v['mst']} ({key}); raw residual s.d. above 2,500 m {f(v['resid_sd_f'], 2)} °F", "",
              "| Station | Elev. (m) | Model cell (m) | Obs (°F) | Obs time, source | Raw | M1 | M2 | M2 30 m |",
              "|---|---|---|---|---|---|---|---|---|"]
        for s in v["rows"]:
            if not s.get("elev_m"):
                continue
            ob = s.get("obs")
            if ob:
                off = minus(f"{ob['offset_min']:+.0f}")
                o = (f(ob["t_f"]), f"{ob['time_utc']} ({off} min), {ob['src']}")
            else:
                o = ("pending", "not yet available")
            L.append(f"| {s['name']} | {s['elev_m']} | {s['model_hgt_m']} | {o[0]} | {o[1]} | {f(s['raw_f'])} | "
                     f"{f(s['m1_f'])} | {f(s['m2_f'])} | {f(s['m2_30m_f'])} |")
    (OUT / "tables.md").write_text("\n".join(L) + "\n")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--fetch-obs", action="store_true", help="download the station observations into obs/")
    a = ap.parse_args()
    fs.configure(18)
    OUT.mkdir(parents=True, exist_ok=True)
    if a.fetch_obs:
        fetch_obs()
    only = [s for s in a.only.split(",") if s]
    want = lambda s: not only or s in only or s.split("_phone")[0] in only  # noqa: E731
    report = {}
    nums = None
    if want("numbers") or want("metrics") or want("stations"):
        nums = numbers()
        (OUT / "numbers.json").write_text(json.dumps(nums, indent=1, ensure_ascii=False, default=str) + "\n")
        write_tables(nums)
    jobs = [("before_after", lambda: before_after(False)), ("before_after_phone", lambda: before_after(True)),
            ("zoom_basin", zoom_basin), ("removed", removed), ("downscaled_30m", lambda: downscaled(False)),
            ("downscaled_30m_phone", lambda: downscaled(True))]
    if nums is not None:
        jobs += [("metrics", lambda: metrics_fig(nums)), ("stations", lambda: stations_fig(nums["stations"]))]
    for stem, fn in jobs:
        if not want(stem):
            continue
        fig, info = fn()
        if fig is None:
            report[stem] = dict(info=info)
            continue
        qa = save(fig, stem, a.round, a.strict, PHONE_DPI if stem.endswith("_phone") else DESK_DPI)
        report[stem] = dict(info=info, qa=qa)
    qf = OUT / f"qa_round{a.round}.json"
    old = json.loads(qf.read_text()) if qf.exists() else {}
    old.update(json.loads(json.dumps(report, default=str)))
    qf.write_text(json.dumps(old, indent=1, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
