"""Shared inputs for the Santa Fe forecast-map style templates (scripts/map_styles/style_*.py).

Every style draws real HRRR forecasts (dynamical.org store noaa-hrrr-forecast-48-hour) as the stand-in for WOOF's
1 km output, over the decided 1 km domain (35.31-36.39 N, 107.00-105.07 W), in the domain's own Lambert projection
(scripts/plot_domain.py). Styles change the look, never the numbers: each keeps a key with real values, a true scale
and a north marker. The event is the largest 24 h SWE gain at SNOTEL 922/854/1254 since Oct 1 (event.py).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/common.py fetch   # HRRR + DEM cache
"""
from __future__ import annotations

import json
import shutil
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE.parent))
import plot_domain as pdm  # noqa: E402

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager, patheffects as pe  # noqa: E402
from matplotlib.text import Text  # noqa: E402

DATA = ROOT / "data" / "map_styles"
FIGS = ROOT / "figures" / "map_styles"
PROJ, GEOD = pdm.PROJ, pdm.GEOD
HRRR_ID = "noaa-hrrr-forecast-48-hour"

# ---------------------------------------------------------------------------------------------- frame
X0 = PROJ(-107.00, pdm.LAT0)[0] / 1e3                    # decided west edge
X1, Y0, Y1 = pdm.DOM_HX, -pdm.DOM_HY, pdm.DOM_HY
FW, FH = X1 - X0, Y1 - Y0
DEM_DX = .1                                             # km
FC_DX = 1.0                                             # km: the grid WOOF will write

# ---------------------------------------------------------------------------------------------- fonts
SW = Path("/home/christopherren/sw_rain_2026/figstyle/fonts")
FD = ROOT / "data" / "fonts"
FONTS = {
    "inter": SW / "Inter-Regular.ttf", "inter_semi": SW / "Inter-SemiBold.ttf", "inter_italic": SW / "Inter-Italic.ttf",
    "fell": SW / "extra/IMFeENrm28P.ttf", "fell_italic": SW / "extra/IMFeENit28P.ttf", "fell_sc": SW / "extra/IMFeENsc28P.ttf",
    "pinyon": SW / "extra/PinyonScript-Regular.ttf",
    "courier": FD / "CourierPrime-Regular.ttf", "courier_bold": FD / "CourierPrime-Bold.ttf",
    "oldstd": FD / "OldStandard-Regular.ttf", "oldstd_italic": FD / "OldStandard-Italic.ttf",
    "oldstd_bold": FD / "OldStandard-Bold.ttf",
}


def font(name, size=None):
    p = FONTS[name]
    assert p.exists(), p
    return font_manager.FontProperties(fname=str(p), size=size)


# ---------------------------------------------------------------------------------------------- layout
class Canvas:
    """Document (12 in, 2400 px) or phone (5 in, 1080 px) layout: map on top, key band under it.
    `fs(pt)` scales a document point size for the phone, where text must stay readable at 5 in."""

    def __init__(self, phone=False, key_in=None, key_in_phone=None, bg="white"):
        self.phone = phone
        self.w = 5.0 if phone else 12.0
        self.dpi = 216 if phone else 200
        self.k = .62 if phone else 1.0                   # text scale relative to the 12 in layout
        self.map_h = self.w * FH / FW
        self.key_h = (key_in_phone or 2.0) if phone else (key_in or 1.35)
        self.h = self.map_h + self.key_h
        self.fig = plt.figure(figsize=(self.w, self.h), dpi=self.dpi)
        self.fig.patch.set_facecolor(bg)
        self.ax = self.fig.add_axes([0, self.key_h / self.h, 1, self.map_h / self.h])
        self.ax.set_xlim(X0, X1)
        self.ax.set_ylim(Y0, Y1)
        self.ax.set_aspect("equal")
        self.ax.set_axis_off()
        self.key = self.fig.add_axes([0, 0, 1, self.key_h / self.h])
        self.key.set_xlim(0, 1)
        self.key.set_ylim(0, 1)
        self.key.set_axis_off()

    def fs(self, pt):
        return pt * self.k


# ---------------------------------------------------------------------------------------------- terrain
@lru_cache
def dem():
    """Elevation (m) on the map's 100 m grid (top row first) and the grid's x, y centres (km)."""
    f = DATA / "dem_100m.npz"
    xs = np.arange(X0 + DEM_DX / 2, X1, DEM_DX)
    ys = np.arange(Y1 - DEM_DX / 2, Y0, -DEM_DX)
    if f.exists():
        z = np.load(f)["z"]
        assert z.shape == (len(ys), len(xs))
        return z, xs, ys
    X, Y = np.meshgrid(xs, ys)
    lon, lat = PROJ(X * 1e3, Y * 1e3, inverse=True)
    z, _ = pdm.dem(lon, lat)
    np.savez_compressed(f, z=z.astype(np.float32))
    return z, xs, ys


def extent():
    return (X0, X1, Y0, Y1)


# ---------------------------------------------------------------------------------------------- event + HRRR
def event():
    return json.loads((DATA / "event.json").read_text())


def hrrr_choice():
    """The HRRR run and the times each product uses (from the event window and the cached run)."""
    return json.loads((DATA / "hrrr_choice.json").read_text())


def _hrrr_grid(ds, pad=3):
    from pyproj import Proj
    a = ds.spatial_ref.attrs
    sp = np.atleast_1d(a["standard_parallel"]).astype(float)
    crs = (f"+proj=lcc +lat_0={float(a['latitude_of_projection_origin']):g} "
           f"+lon_0={float(a['longitude_of_central_meridian']):g} +lat_1={sp[0]:g} +lat_2={sp[-1]:g} "
           f"+x_0={float(a['false_easting']):g} +y_0={float(a['false_northing']):g} "
           f"+R={float(a['semi_major_axis']):.0f} +units=m +no_defs")
    la, lo = ds.latitude.values, ds.longitude.values
    xs = np.r_[np.linspace(X0, X1, 50), np.full(50, X1), np.linspace(X1, X0, 50), np.full(50, X0)]
    ys = np.r_[np.full(50, Y0), np.linspace(Y0, Y1, 50), np.full(50, Y1), np.linspace(Y1, Y0, 50)]
    blon, blat = PROJ(xs * 1e3, ys * 1e3, inverse=True)
    m = (la > blat.min() - .1) & (la < blat.max() + .1) & (lo > blon.min() - .1) & (lo < blon.max() + .1)
    i, j = np.flatnonzero(m.any(1)), np.flatnonzero(m.any(0))
    return crs, slice(int(i[0]) - pad, int(i[-1]) + pad + 1), slice(int(j[0]) - pad, int(j[-1]) + pad + 1)


VARS = ["snowfall_surface", "precipitation_surface", "temperature_2m", "dew_point_temperature_2m",
        "wind_gust_surface", "wind_u_10m", "wind_v_10m", "total_cloud_cover_atmosphere"]


def fetch_hrrr(init):
    """All 49 leads of one HRRR run over the frame (plus 3 cells), cached as NetCDF."""
    import xarray as xr
    f = DATA / f"hrrr_{pd.Timestamp(init):%Y%m%dT%H}.nc"
    if f.exists():
        return xr.open_dataset(f)
    import dynamical_catalog as dc                       # as sw_rain_2026/scripts/common.open_ds
    ds = dc.open(HRRR_ID, chunks=None)
    crs, ri, ci = _hrrr_grid(ds)
    sub = ds[VARS].sel(init_time=pd.Timestamp(init)).isel(y=ri, x=ci).load()
    sub = sub.assign_coords(latitude=ds.latitude.isel(y=ri, x=ci), longitude=ds.longitude.isel(y=ri, x=ci))
    sub.attrs.update(crs=crs, source=f"dynamical.org {HRRR_ID}", init=str(pd.Timestamp(init)))
    for v in VARS:                                      # keep only attributes NetCDF can hold
        sub[v].attrs = {k: a for k, a in ds[v].attrs.items() if isinstance(a, (str, int, float))}
    for name in list(sub.coords):
        sub[name].attrs = {k: a for k, a in sub[name].attrs.items() if isinstance(a, (str, int, float))}
    sub = sub.drop_vars([c for c in sub.coords if c not in ("lead_time", "y", "x", "latitude", "longitude",
                                                          "valid_time")], errors="ignore")
    sub.to_netcdf(f)
    return sub


@lru_cache
def hrrr():
    import xarray as xr
    c = hrrr_choice()
    return xr.open_dataset(DATA / f"hrrr_{pd.Timestamp(c['init_utc']):%Y%m%dT%H}.nc")


def _lead_index(ds, hours):
    lh = (ds.lead_time.values / np.timedelta64(1, "h")).astype(int)
    return [int(np.flatnonzero(lh == h)[0]) for h in hours]


def to_map(field, ds=None, dx=FC_DX):
    """Bilinear from the HRRR's own 3 km grid onto the map's regular grid (top row first); x, y centres (km)."""
    from pyproj import Proj
    from scipy.ndimage import map_coordinates
    ds = hrrr() if ds is None else ds
    hp = Proj(ds.attrs["crs"])
    xs = np.arange(X0 + dx / 2, X1, dx)
    ys = np.arange(Y1 - dx / 2, Y0, -dx)
    X, Y = np.meshgrid(xs, ys)
    lon, lat = PROJ(X * 1e3, Y * 1e3, inverse=True)
    hx, hy = hp(lon, lat)
    gx, gy = ds.x.values, ds.y.values
    fi = (hy - gy[0]) / (gy[1] - gy[0])
    fj = (hx - gx[0]) / (gx[1] - gx[0])
    assert fi.min() > 0 and fj.min() > 0 and fi.max() < len(gy) - 1 and fj.max() < len(gx) - 1
    return map_coordinates(np.asarray(field, float), [fi, fj], order=1), xs, ys


def cells_on_map(ds=None):
    """HRRR cell centres as map km (2-D arrays matching the stored grid)."""
    ds = hrrr() if ds is None else ds
    x, y = PROJ(ds.longitude.values, ds.latitude.values)
    return x / 1e3, y / 1e3


def wind_to_map(u, v, ds=None):
    """HRRR grid-relative u, v -> components along the map's x and y (both conformal Lambert grids)."""
    from pyproj import Proj
    ds = hrrr() if ds is None else ds
    hp = Proj(ds.attrs["crs"])
    lon, lat = ds.longitude.values, ds.latitude.values
    # direction of true north in each grid: angle clockwise from the grid's +y
    def north_angle(proj, scale):
        x0, y0 = proj(lon, lat)
        x1, y1 = proj(lon, lat + .01)
        return np.arctan2((x1 - x0) * scale, (y1 - y0) * scale)
    th = north_angle(hp, 1)
    ue, ve = u * np.cos(th) - v * np.sin(th), u * np.sin(th) + v * np.cos(th)      # earth east, north
    ph = north_angle(PROJ, 1)
    return ue * np.cos(ph) + ve * np.sin(ph), -ue * np.sin(ph) + ve * np.cos(ph)


@lru_cache
def products():
    """The three products from the cached run: dict of map-grid arrays (1 km) and native fields."""
    ds = hrrr()
    c = hrrr_choice()
    w = _lead_index(ds, c["snow_leads"])
    snow_m = (ds.snowfall_surface.isel(lead_time=w) * 3600.0).sum("lead_time").values     # m of new snow
    prec_mm = (ds.precipitation_surface.isel(lead_time=w) * 3600.0).sum("lead_time").values
    out = {}
    out["snow_in"], xs, ys = to_map(np.clip(snow_m, 0, None) * 39.3701)
    out["prec10_in"], _, _ = to_map(prec_mm / 25.4 * 10)
    out["prec_in"], _, _ = to_map(np.clip(prec_mm, 0, None) / 25.4)
    d = _lead_index(ds, [c["dawn_lead"]])[0]
    t_f = ds.temperature_2m.isel(lead_time=d).values * 9 / 5 + 32
    td_f = ds.dew_point_temperature_2m.isel(lead_time=d).values * 9 / 5 + 32
    out["t_f"], _, _ = to_map(t_f)
    g = _lead_index(ds, [c["gust_lead"]])[0]
    gust = ds.wind_gust_surface.isel(lead_time=g).values * 2.23694
    out["gust_mph"], _, _ = to_map(gust)
    out["xs"], out["ys"] = xs, ys
    # native-grid fields for barbs and station models
    um, vm = wind_to_map(ds.wind_u_10m.isel(lead_time=g).values, ds.wind_v_10m.isel(lead_time=g).values, ds)
    ud, vd = wind_to_map(ds.wind_u_10m.isel(lead_time=d).values, ds.wind_v_10m.isel(lead_time=d).values, ds)
    out["native"] = dict(gust_mph=gust, u_gust_kt=um * 1.94384, v_gust_kt=vm * 1.94384, t_f=t_f, td_f=td_f,
                         u_dawn_kt=ud * 1.94384, v_dawn_kt=vd * 1.94384,
                         gust_dawn_mph=ds.wind_gust_surface.isel(lead_time=d).values * 2.23694,
                         cloud_dawn=ds.total_cloud_cover_atmosphere.isel(lead_time=d).values,
                         snow_in=np.clip(snow_m, 0, None) * 39.3701)
    return out


def sample(field_native, x, y, ds=None):
    """Bilinear sample of a native HRRR field at map km (x, y)."""
    from pyproj import Proj
    from scipy.ndimage import map_coordinates
    ds = hrrr() if ds is None else ds
    lon, lat = PROJ(np.atleast_1d(x) * 1e3, np.atleast_1d(y) * 1e3, inverse=True)
    hx, hy = Proj(ds.attrs["crs"])(lon, lat)
    gx, gy = ds.x.values, ds.y.values
    return map_coordinates(np.asarray(field_native, float), [(hy - gy[0]) / (gy[1] - gy[0]),
                                                             (hx - gx[0]) / (gx[1] - gx[0])], order=1)


# ---------------------------------------------------------------------------------------------- names
def _nominatim(f):
    hits = [h for h in json.loads((pdm.RAW / "nominatim" / f"{f}.json").read_text()) if h.get("type") == "peak"]
    if f.startswith("Redondo"):
        hits = [h for h in hits if "Sandoval" in h["display_name"]]
    return float(hits[0]["lon"]), float(hits[0]["lat"])


@lru_cache
def peaks():
    """Peaks in frame, snapped to the DEM maximum within 400 m: name -> (x km, y km, elevation m)."""
    z, xs, ys = dem()
    out = {}
    for n, f in (("Santa Fe Baldy", "Santa_Fe_Baldy"), ("Truchas Peak", "Truchas_Peak"),
                 ("Redondo Peak", "Redondo_Peak__New_Mexico"), ("Deception Peak", "Deception_Peak__New_Mexico")):
        lo, la = _nominatim(f)
        x, y = np.array(PROJ(lo, la)) / 1e3
        near = (np.abs(xs[None, :] - x) < .4) & (np.abs(ys[:, None] - y) < .4)
        i, j = np.unravel_index(np.argmax(np.where(near, z, -1)), z.shape)
        out[n] = (float(xs[j]), float(ys[i]), float(z[i, j]))
    return out


@lru_cache
def towns():
    """TIGER 2024 interior points of the towns the maps name: name -> (x km, y km)."""
    import shapefile
    want = {"Santa Fe": "Santa Fe", "Española": "Española", "Los Alamos": "Los Alamos", "Las Vegas": "Las Vegas",
            "Pecos": "Pecos", "Cuba": "Cuba", "Jemez Springs": "Jemez Springs", "Eldorado at Santa Fe": "Eldorado",
            "Chimayo": "Chimayó", "Abiquiu": "Abiquiu", "Mora": "Mora", "Bernalillo": "Bernalillo"}
    r = shapefile.Reader(str(pdm.RAW / "tiger" / "tl_2024_35_place.shp"))
    out = {}
    for rec in r.iterRecords():
        d = rec.as_dict()
        if d["NAME"] in want and d["NAME"] not in [k for k in out]:
            x, y = np.array(PROJ(float(d["INTPTLON"]), float(d["INTPTLAT"]))) / 1e3
            if X0 < x < X1 and Y0 < y < Y1 and want[d["NAME"]] not in out:
                out[want[d["NAME"]]] = (float(x), float(y))
    return out


@lru_cache
def snotel():
    """SNOTEL stations in frame: id -> (name, x km, y km)."""
    out = {}
    for s in json.loads((ROOT / "docs" / "nm_sntl.json").read_text()):
        sid = s["stationTriplet"].split(":")[0]
        x, y = np.array(PROJ(s["longitude"], s["latitude"])) / 1e3
        if X0 < x < X1 and Y0 < y < Y1 and str(s.get("endDate", "")).startswith("2100"):
            out[sid] = (s["name"], float(x), float(y))
    return out


@lru_cache
def rivers():
    """Natural Earth 10m river centre lines in frame (cartopy download, public): name -> list of (n, 2) km arrays."""
    import shapely
    from cartopy.io import shapereader as sr
    box = shapely.box(*PROJ(X0 * 1e3 - 2e4, Y0 * 1e3 - 2e4, inverse=True),
                      *PROJ(X1 * 1e3 + 2e4, Y1 * 1e3 + 2e4, inverse=True))
    out = {}
    for rec in sr.Reader(sr.natural_earth("10m", "physical", "rivers_lake_centerlines")).records():
        g, n = rec.geometry, rec.attributes.get("name")
        if g is None or not n or not g.intersects(box.buffer(.6)):
            continue
        for part in getattr(g, "geoms", [g]):
            c = np.asarray(part.coords)
            x, y = PROJ(c[:, 0], c[:, 1])
            out.setdefault(n, []).append(np.c_[x / 1e3, y / 1e3])
    return out


# ---------------------------------------------------------------------------------------------- furniture
def scale_bar(ax, x0, y0, km, color, fp, lw=2.0, ticks=True, label=None, va="bottom"):
    lon0, lat0 = PROJ(x0 * 1e3, y0 * 1e3, inverse=True)
    lon1, lat1 = PROJ((x0 + km) * 1e3, y0 * 1e3, inverse=True)
    assert abs(GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3 - km) / km < .003
    ax.plot([x0, x0 + km], [y0, y0], color=color, lw=lw, solid_capstyle="butt", zorder=30)
    if ticks:
        for xx in (x0, x0 + km / 2, x0 + km):
            ax.plot([xx, xx], [y0, y0 + .9], color=color, lw=lw * .6, zorder=30)
    ax.text(x0 + km / 2, y0 + 1.6, label or f"{km:g} km", ha="center", va=va, color=color, fontproperties=fp,
            zorder=30)


def north_arrow(ax, x, y, length, color, fp, letter="N"):
    lon, lat = PROJ(x * 1e3, y * 1e3, inverse=True)
    x2, y2 = np.array(PROJ(lon, lat + .05)) / 1e3
    a = np.arctan2(x2 - x, y2 - y)
    ax.annotate("", xy=(x + length * np.sin(a), y + length * np.cos(a)), xytext=(x, y),
                arrowprops=dict(arrowstyle="-|>", lw=1.4, color=color, mutation_scale=16), zorder=30)
    ax.text(x + (length + 1.2) * np.sin(a), y + (length + 1.2) * np.cos(a), letter, ha="center", va="bottom",
            color=color, fontproperties=fp, zorder=30)


def halo(color="white", w=2.6):
    return [pe.withStroke(linewidth=w, foreground=color)]


def mst(ts):
    """'5 am MST Tue 18 Nov' for a UTC timestamp."""
    t = pd.Timestamp(ts) - pd.Timedelta(hours=7)
    h = t.hour % 12 or 12
    return f"{h} {'am' if t.hour < 12 else 'pm'} MST {t:%a} {t.day} {t:%b}"


# ---------------------------------------------------------------------------------------------- labels
OFFSETS = [(9, 0, "left", "center"), (-9, 0, "right", "center"), (0, 10, "center", "bottom"),
           (0, -10, "center", "top"), (8, 8, "left", "bottom"), (-8, 8, "right", "bottom"),
           (8, -8, "left", "top"), (-8, -8, "right", "top")]


def _boxes(fig):
    r = fig.canvas.get_renderer()
    return [t.get_window_extent(r) for t in fig.findobj(match=Text) if t.get_visible() and t.get_text().strip()]


def place_label(ax, text, x, y, fp, color, halo_fx=None, offsets=OFFSETS, pad=1.15, avoid=(), **kw):
    """Put `text` next to (x, y) at the first offset (points) whose box overlaps no other text, no box in `avoid`
    (display-space Bboxes) and stays inside the axes. Returns the Text, or None if nothing fits."""
    fig = ax.figure
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    others = _boxes(fig) + list(avoid)
    axb = ax.get_window_extent(r)
    for dx, dy, ha, va in offsets:
        t = ax.annotate(text, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va=va, color=color,
                        fontproperties=fp, path_effects=halo_fx, zorder=kw.pop("zorder", 20), **kw)
        b = t.get_window_extent(r)
        inside = b.x0 >= axb.x0 + 2 and b.x1 <= axb.x1 - 2 and b.y0 >= axb.y0 + 2 and b.y1 <= axb.y1 - 2
        if inside and not any(b.expanded(pad, pad).overlaps(o) for o in others):
            return t
        t.remove()
    return None


def path_label(ax, seg, text, frac, color, fp, halo_fx):
    """Text along a polyline (map km) at fraction `frac` of its length, rotated to the line, kept upright."""
    d = np.hypot(*np.diff(seg, axis=0).T)
    cum = np.concatenate([[0], np.cumsum(d)])
    i = int(np.clip(np.searchsorted(cum, frac * cum[-1]), 1, len(seg) - 1))
    a, b = seg[max(i - 3, 0)], seg[min(i + 3, len(seg) - 1)]
    pa, pb = ax.transData.transform([a, b])
    ang = np.degrees(np.arctan2(pb[1] - pa[1], pb[0] - pa[0]))
    ang = ang - 180 if ang > 90 else ang + 180 if ang < -90 else ang
    return ax.text(*seg[i], text, rotation=ang, rotation_mode="anchor", ha="center", va="center", color=color,
                   fontproperties=fp, zorder=25, path_effects=halo_fx)


def label_line(ax, seg, text, color, fp, halo_fx, fracs=(.5, .35, .65, .25, .75, .15, .85, .45, .55)):
    """path_label at the first fraction clear of every other text and inside the axes; None if none fits."""
    fig = ax.figure
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    others = _boxes(fig)
    axb = ax.get_window_extent(r)
    for f in fracs:
        t = path_label(ax, seg, text, f, color, fp, halo_fx)
        b = t.get_window_extent(r)
        inside = b.x0 >= axb.x0 + 2 and b.x1 <= axb.x1 - 2 and b.y0 >= axb.y0 + 2 and b.y1 <= axb.y1 - 2
        if inside and not any(b.expanded(1.1, 1.25).overlaps(o) for o in others):
            return t
        t.remove()
    return None


def contour_lines(xs, ys, z, level, min_len=6.0):
    """Polylines (map km) of z (top row first) at `level`, dropping pieces shorter than min_len km."""
    import contourpy
    gen = contourpy.contour_generator(xs, ys[::-1], z[::-1], line_type="Separate")
    return [s for s in gen.lines(level) if np.hypot(*np.diff(s, axis=0).T).sum() >= min_len]


# ---------------------------------------------------------------------------------------------- QA + save
def text_gate(fig):
    allowed = {p.name for p in FONTS.values()}
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    W, H = fig.canvas.get_width_height()
    boxes, fails, overlaps = [], [], []
    for t in fig.findobj(match=Text):
        if not t.get_visible() or not t.get_text().strip():
            continue
        b = t.get_window_extent(r)
        if b.width <= 0 or b.height <= 0:
            continue
        f = Path(font_manager.findfont(t.get_fontproperties(), fallback_to_default=False)).name
        assert f in allowed, (t.get_text(), f)
        if b.x0 < -.5 or b.y0 < -.5 or b.x1 > W + .5 or b.y1 > H + .5:
            fails.append(t.get_text())
        boxes.append((t.get_text(), b))
    for i, (a, ba) in enumerate(boxes):
        for c, bc in boxes[i + 1:]:
            if min(ba.x1, bc.x1) - max(ba.x0, bc.x0) > 1 and min(ba.y1, bc.y1) - max(ba.y0, bc.y0) > 1:
                overlaps.append((a, c))
    return dict(texts=len(boxes), overflow=fails, overlaps=overlaps)


def save(cv, style, product, outdir=None, strict=False):
    qa = text_gate(cv.fig)
    if strict:
        assert not qa["overflow"] and not qa["overlaps"], qa
    outdir = Path(outdir) if outdir else FIGS
    outdir.mkdir(parents=True, exist_ok=True)
    name = f"{style}_{product}{'_phone' if cv.phone else ''}.png"
    p = outdir / name
    if p.exists():
        (outdir / "previous").mkdir(exist_ok=True)
        shutil.move(p, outdir / "previous" / name)
    cv.fig.savefig(p, dpi=cv.dpi, facecolor=cv.fig.get_facecolor())
    plt.close(cv.fig)
    from PIL import Image
    with Image.open(p) as im:
        size = im.size
    assert size[0] == (1080 if cv.phone else 2400), size
    print(json.dumps(dict(png=str(p), px=size, **qa)))
    return p


def run(render, style, product):
    """CLI: render.py [outdir] [--strict] draws the document and phone versions."""
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    outdir = args[0] if args else None
    for phone in (False, True):
        cv = render(phone)
        save(cv, style, product, outdir, strict="--strict" in sys.argv)


@lru_cache
def nws():
    """Classic NWS classes from data/map_styles/nws_tables.json (scripts/map_styles/nws_tables.py)."""
    return json.loads((DATA / "nws_tables.json").read_text())
