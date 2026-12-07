"""Forecast map templates for the Santa Fe 1 km site, drawn inside the house cartography guidance.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/forecast_maps/make_maps.py [--round N] [--only A_snow,...]

Guidance: /home/christopherren/figure_and_cartography_guidelines.md, ~/.agents/rules/figure-and-cartography.md and
~/.agents/skills/figure-and-cartography/SKILL.md (white canvas, Inter, no headline or source line, blue water ramp for
snow, viridis for levels, diverging at 0 for differences, warm pale hillshade, scale bar and north arrow, computed
label placement, text gate).

Four treatments of the same fields, so a treatment can be chosen rather than a costume:
  A showpiece: warm pale hillshade, continuous field at 88% alpha
  B stepped:   the same base, the field in round-number classes, an unboxed chip key
  C document:  pale flat land, no hillshade, thin strokes, continuous field
  D isolines:  warm pale hillshade, labelled isolines only (32 F in ink)
Fields:
  snow         HRRR 3 km new snow, 24 h to 03 UTC 15 Nov 2026 (run 18 UTC 13 Nov; scripts/map_styles/common.products)
  temperature  WOOF-ArWen 1 km 2 m temperature, valid 02 UTC 6 Dec 2026 (Colab pilot, init 20 UTC 5 Dec, f006)
  wind         WOOF 1 km WSPD10MAX (strongest 10 m wind in the hour to 02 UTC 6 Dec)
  diff         WOOF minus HRRR 2 m temperature at the same valid time, both from the 20 UTC 5 Dec cycle (HRRR f006
               2 m TMP from s3://noaa-hrrr-bdp-pds, decoded with eccodes into data/forecast_maps/)
Every value is computed here from those files at render time.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "map_styles"))
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, "/home/christopherren/aeromancy_p1b_figures_20261020")
import figstyle as fs  # noqa: E402
import common as cm  # noqa: E402  (frame, DEM, peaks, towns, rivers, HRRR event, label placement)
import plot_domain as pdm  # noqa: E402  (PROJ, TIGER places)

import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib import font_manager, patheffects as pe  # noqa: E402
from matplotlib.colors import LightSource, LinearSegmentedColormap, ListedColormap, BoundaryNorm, Normalize  # noqa: E402
from matplotlib.patches import PathPatch, Polygon, Rectangle  # noqa: E402
from matplotlib.text import Text  # noqa: E402
from PIL import Image  # noqa: E402
from pyproj import Proj  # noqa: E402
from scipy.interpolate import LinearNDInterpolator  # noqa: E402
from scipy.ndimage import map_coordinates  # noqa: E402

OUT = ROOT / "figures" / "forecast_maps"
PREV = OUT / "previous"
DATA = ROOT / "data" / "forecast_maps"
WOOF_NPZ = ROOT / "pilot" / "sf6h_sfc.npz"
HRRR_T2 = DATA / "hrrr_t20z_f06_t2.npz"

# ---------------------------------------------------------------------------------------------- style (guidance)
INK, INK2, INK3 = fs.INK, "#555550", "#8a877f"
LAND_LO, LAND_HI, LAND = "#b5b0a4", "#f2efe9", "#f2efe9"
WATER = ["#e9f2fa", "#c4dcf0", "#93bde0", "#5f97c9", "#3a6fae", "#1d4e89", "#0d3260"]
DIVERGING = ["#1d4e89", "#5f97c9", "#c4dcf0", "#f6f3ee", "#f2c29e", "#e08a5a", "#b34a20"]
RIVER = "#5f97c9"
ALPHA = .88
FONT_DIR = Path("/home/christopherren/aeromancy_p1b_figures_20261020/fonts")
X0, X1, Y0, Y1 = cm.X0, cm.X1, cm.Y0, cm.Y1
FW, FH = X1 - X0, Y1 - Y0
RDX = .25                                               # km: render grid for the fields


def font(size, weight="Regular"):
    p = FONT_DIR / f"Inter-{weight}.ttf"
    assert p.exists(), p
    return font_manager.FontProperties(fname=str(p), size=size)


def halo(w):
    return [pe.withStroke(linewidth=w, foreground="white")]


# ---------------------------------------------------------------------------------------------- grids
RX = np.arange(X0 + RDX / 2, X1, RDX)
RY = np.arange(Y1 - RDX / 2, Y0, -RDX)
RXX, RYY = np.meshgrid(RX, RY)


def woof():
    d = np.load(WOOF_NPZ)
    names = [str(f) for f in d["files"]]
    assert names[0] == "wrfout_d01_2026-12-05_20_00_00" and names[-1] == "wrfout_d01_2026-12-06_02_00_00", names
    x, y = pdm.PROJ(d["XLONG"][-1].astype(float), d["XLAT"][-1].astype(float))
    x, y = x / 1e3, y / 1e3
    assert x.min() < X0 and x.max() > X1 and y.min() < Y0 and y.max() > Y1, "WOOF grid must cover the frame"
    ii, jj = np.mgrid[0:x.shape[0], 0:x.shape[1]]
    f = LinearNDInterpolator(np.c_[x.ravel(), y.ravel()], np.c_[ii.ravel(), jj.ravel()].astype(float))
    ij = f(np.c_[RXX.ravel(), RYY.ravel()])
    assert np.isfinite(ij).all()
    fi, fj = ij[:, 0].reshape(RXX.shape), ij[:, 1].reshape(RXX.shape)
    t_f = d["T2"][-1].astype(float) * 9 / 5 - 459.67
    w_mph = d["WSPD10MAX"][-1].astype(float) * 2.2369363
    return dict(fi=fi, fj=fj, t_f=t_f, w_mph=w_mph, lat=d["XLAT"][-1].astype(float), lon=d["XLONG"][-1].astype(float),
                hgt=d["HGT"][-1].astype(float))


def to_render(field_woof, w):
    return map_coordinates(field_woof, [w["fi"], w["fj"]], order=1, mode="nearest")


def hrrr_t2_on_woof(w):
    """HRRR 20 UTC 5 Dec f006 2 m temperature (F) bilinear onto WOOF's 1 km cell centres."""
    h = np.load(HRRR_T2)
    hp = Proj("+proj=lcc +lat_0=38.5 +lon_0=-97.5 +lat_1=38.5 +lat_2=38.5 +R=6371229 +units=m +no_defs")
    hx, hy = hp(h["lon"].astype(float), h["lat"].astype(float))
    dx, dy = np.diff(hx, axis=1), np.diff(hy, axis=0)
    assert abs(dx.mean() - 3000) < 5 and dx.std() < 5 and abs(dy.mean() - 3000) < 5 and dy.std() < 5, (dx.mean(), dy.mean())
    wx, wy = hp(w["lon"], w["lat"])
    fj = (wx - hx[0, 0]) / dx.mean()
    fi = (wy - hy[0, 0]) / dy.mean()
    assert fi.min() > 0 and fj.min() > 0 and fi.max() < hx.shape[0] - 1 and fj.max() < hx.shape[1] - 1
    return map_coordinates(h["t2"].astype(float) * 9 / 5 - 459.67, [fi, fj], order=1)


def snow_render():
    p = cm.products()
    s, xs, ys = p["snow_in"], p["xs"], p["ys"]
    assert abs(xs[1] - xs[0] - 1) < 1e-6 and abs(ys[0] - ys[1] - 1) < 1e-6
    fj = (RXX - xs[0]) / (xs[1] - xs[0])
    fi = (RYY - ys[0]) / (ys[1] - ys[0])
    return np.clip(map_coordinates(s, [fi, fj], order=1, mode="nearest"), 0, None), float(s.max())


# ---------------------------------------------------------------------------------------------- basemap
_SHADE = {}


def hillshade_rgb():
    if "rgb" not in _SHADE:
        z, xs, ys = cm.dem()
        hs = LightSource(azdeg=315, altdeg=45).hillshade(z, vert_exag=2.5, dx=100.0, dy=100.0)
        ramp = LinearSegmentedColormap.from_list("land", [LAND_LO, LAND_HI])
        _SHADE["rgb"] = .85 * ramp(hs)[..., :3] + .15
    return _SHADE["rgb"]


def draw_base(ax, kind, k):
    if kind == "document":
        ax.add_patch(Rectangle((X0, Y0), FW, FH, facecolor=LAND, edgecolor="none", zorder=0))
    else:
        ax.imshow(hillshade_rgb(), extent=(X0, X1, Y0, Y1), origin="upper", interpolation="bilinear", zorder=0,
                  aspect=ax.get_aspect())


def draw_context(ax, kind, k, field):
    """Rivers (Natural Earth 10 m) and city limits (TIGER 2024), thin and subordinate."""
    lw = 1.0 * k + .2
    for name, parts in cm.rivers().items():
        for seg in parts:
            ax.plot(seg[:, 0], seg[:, 1], color=RIVER, lw=lw, alpha=.85 if field != "snow" else .6, zorder=3,
                    solid_capstyle="round")
    stroke = LAND_LO if kind == "document" else INK3
    for p in pdm.places():
        ax.add_patch(PathPatch(p["path"], facecolor="none", edgecolor=stroke, lw=.55 * k + .15, alpha=.9, zorder=4))


# ---------------------------------------------------------------------------------------------- scales
def field_spec(name, data):
    if name == "snow":
        b = [.1, 1, 2, 4, 6, 8, 12, 18]
        assert data.max() < b[-1], data.max()
        return dict(kind="water", bounds=b, ticks=b, fmt=lambda v: f"{v:g}", units="in",
                    cond="inches of new snow in the 24 h to 8 pm MST, Sat 14 Nov", label="New snow, 24 h",
                    iso=[1, 2, 4, 6, 8, 12])
    if name == "temperature":
        lo, hi = 5, 45
        assert data.min() >= lo and data.max() < hi, (data.min(), data.max())
        b = list(range(lo, hi + 1, 5))
        return dict(kind="viridis", bounds=b, ticks=b, fmt=lambda v: f"{v:g}", units="°F",
                    cond="°F at 7 pm MST, Sat 5 Dec", label="Temperature", iso=[10, 15, 20, 25, 30, 35, 40], ink=32)
    if name == "wind":
        b = [0, 5, 10, 15, 20, 25, 30, 35, 40]                    # 5 mph: 10 mph classes left flat blobs
        assert data.max() < b[-1], data.max()
        return dict(kind="viridis", bounds=b, ticks=b, fmt=lambda v: f"{v:g}", units="mph",
                    cond="mph, strongest 10 m wind in the hour to 7 pm MST, Sat 5 Dec", label="Max wind, past hour",
                    iso=[10, 20, 30])
    if name == "diff":
        lim = float(np.ceil(np.percentile(np.abs(data), 99) / 2) * 2)
        b = list(np.arange(-lim, lim + 1e-9, 2))
        over = bool((data > lim).any()), bool((data < -lim).any())
        return dict(kind="div", bounds=b, ticks=b, fmt=lambda v: f"{v:+g}".replace("-", "\u2212") if v else "0", units="°F",
                    cond="°F, WOOF 1 km minus HRRR 3 km at 7 pm MST, Sat 5 Dec",
                    label="WOOF minus HRRR", iso=[v for v in b if v != 0], ink=0, saturate=over, lim=lim)
    raise KeyError(name)


def ramp(spec):
    if spec["kind"] == "water":
        return LinearSegmentedColormap.from_list("water", WATER)
    if spec["kind"] == "div":
        return LinearSegmentedColormap.from_list("div", DIVERGING)
    return matplotlib.colormaps["viridis"]


def position(spec, v):
    """0..1 along the key. The snow bounds are uneven, so snow maps piecewise-linearly onto evenly spaced bounds."""
    b = np.asarray(spec["bounds"], float)
    if spec["kind"] == "water":
        return np.interp(v, b, np.linspace(0, 1, len(b)))
    return np.clip((np.asarray(v, float) - b[0]) / (b[-1] - b[0]), 0, 1)


def rgba_field(spec, data, alpha):
    t = position(spec, data)
    rgba = ramp(spec)(t)
    rgba[..., 3] = alpha
    if spec["kind"] == "water":
        rgba[data < spec["bounds"][0], 3] = 0.0                    # no new snow: the land shows
    return rgba


def class_colours(spec):
    n = len(spec["bounds"]) - 1
    return [ramp(spec)((i + .5) / n) for i in range(n)]


# ---------------------------------------------------------------------------------------------- treatments
def draw_field(ax, treatment, spec, data, k):
    ext = (X0, X1, Y0, Y1)
    if treatment in ("showpiece", "document"):
        a = ALPHA if treatment == "showpiece" else 1.0
        ax.imshow(rgba_field(spec, data, a), extent=ext, origin="upper", interpolation="bilinear", zorder=2,
                  aspect=ax.get_aspect())
    elif treatment == "stepped":
        b = list(spec["bounds"])
        cols = class_colours(spec)
        cmap = ListedColormap(cols)
        lo, hi = b[0], b[-1]
        if spec["kind"] == "div":
            lo, hi = -1e9, 1e9                                       # saturated cells take the end classes
            b = [lo] + b[1:-1] + [hi]
        ax.contourf(RX, RY, data, levels=b, colors=cols, alpha=ALPHA, zorder=2, antialiased=True)
    elif treatment == "isolines":
        lv = spec["iso"]
        for v, c in zip(lv, iso_colours(spec, lv)):
            isoline(ax, data, v, c, 1.35 * k + .3, spec["fmt"](v), k, min_len=6 / (k ** .5), n_lab=2)
    if "ink" in spec and spec["kind"] != "div":                       # 32 F, one ink line
        isoline(ax, data, spec["ink"], INK, (1.35 if treatment == "isolines" else 1.0) * k + .25, "32°F", k,
                min_len=8 / (k ** .5), n_lab=3 if k == 1 else 2, label_color=INK, zorder=7)
    if spec["kind"] == "div" and treatment == "isolines":           # isolines only: a quiet zero line
        isoline(ax, data, 0, INK3, .9 * k + .2, "0", k, min_len=8 / (k ** .5), n_lab=0, zorder=7)


def iso_colours(spec, levels):
    if spec["kind"] == "viridis":                                    # stop short of yellow, which fails on a pale ground
        return [ramp(spec)(.06 + .74 * float(position(spec, v))) for v in levels]
    return [ramp(spec)(.40 + .57 * float(position(spec, v))) for v in levels]       # pale blues vanish on relief


def _len(seg):
    return float(np.hypot(*np.diff(seg, axis=0).T).sum())


JOBS = []                                                         # isoline labels, placed after the place labels


def isoline(ax, data, level, color, lw, label, k, min_len, n_lab=2, label_color=None, zorder=6):
    """One contour level as plain lines, traced on the field lightly smoothed (Gaussian, sigma 1 km) and with rings
    shorter than min_len km dropped: display generalisation only, the fill keeps every value. Labels are queued and
    placed on the longest pieces after the town and peak labels, wherever they fit clear of all text."""
    from scipy.ndimage import gaussian_filter
    sm = gaussian_filter(data, sigma=1.0 / RDX)
    segs = cm.contour_lines(RX, RY, sm, level, min_len=min_len)
    for sg in segs:
        ax.plot(sg[:, 0], sg[:, 1], color=color, lw=lw, zorder=zorder, solid_capstyle="round", solid_joinstyle="round")
    JOBS.append((segs, label, label_color or INK2, n_lab, k, zorder))
    return segs


def place_isoline_labels(ax):
    for segs, label, colour, n_lab, k, zorder in JOBS:
        placed = 0
        for sg in sorted(segs, key=_len, reverse=True):
            if placed >= n_lab:
                break
            t = cm.label_line(ax, sg, label, colour, font(11.5 * k + 1.2, "SemiBold"), halo(2.8 * k + .5))
            if t is not None:
                t.set_zorder(zorder + 14)
                placed += 1
    JOBS.clear()


def prune(fig, texts, keep_max=None):
    """Drop contour labels that overlap an earlier one or leave the axes, then cap their number."""
    fig.canvas.draw()
    r = fig.canvas.get_renderer()
    kept = []
    for t in texts:
        b = t.get_window_extent(r)
        axb = t.axes.get_window_extent(r)
        inside = b.x0 >= axb.x0 + 3 and b.x1 <= axb.x1 - 3 and b.y0 >= axb.y0 + 3 and b.y1 <= axb.y1 - 3
        if not inside or any(b.expanded(1.15, 1.3).overlaps(o) for o in kept) or (keep_max and len(kept) >= keep_max):
            t.remove()
            continue
        kept.append(b)


# ---------------------------------------------------------------------------------------------- labels
TOWNS_DOC = ["Santa Fe", "Española", "Los Alamos", "Las Vegas", "Pecos", "Chimayó", "Eldorado", "Abiquiu", "Mora",
             "Cuba", "Jemez Springs"]
TOWNS_PHONE = ["Santa Fe", "Española", "Los Alamos", "Las Vegas", "Pecos"]
PEAKS_DOC = ["Santa Fe Baldy", "Truchas Peak", "Deception Peak", "Redondo Peak"]
PEAKS_PHONE = ["Santa Fe Baldy", "Truchas Peak"]


def draw_labels(ax, phone, k):
    """Peaks (triangle, italic) and towns (dot, roman), each label placed clear of all text and every other marker."""
    from matplotlib.transforms import Bbox
    tw, pk = cm.towns(), cm.peaks()
    peaks = [(n, *pk[n][:2], "^", 7 * k + 2) for n in (PEAKS_PHONE if phone else PEAKS_DOC)]
    towns = [(n, *tw[n], "o", (5.5 if n == "Santa Fe" else 4.2) * k + 1.5)
             for n in (TOWNS_PHONE if phone else TOWNS_DOC) if n in tw]
    missed = [n for n in (TOWNS_PHONE if phone else TOWNS_DOC) if n not in tw]
    marks = peaks + towns
    for n, x, y, m, ms in marks:
        ax.plot([x], [y], marker=m, ms=ms, color=INK, mec="white", mew=.8, zorder=19, ls="none")
    ax.figure.canvas.draw()
    dpi = ax.figure.dpi
    boxes = {}
    for n, x, y, m, ms in marks:
        cx, cy = ax.transData.transform((x, y))
        r = ms / 2 * dpi / 72 + 2
        boxes[n] = Bbox.from_extents(cx - r, cy - r, cx + r, cy + r)
    h = halo(3.2 * k + .4)
    offs = [(o[0] * (k * .9 + .1), o[1] * (k * .9 + .1), o[2], o[3]) for o in cm.OFFSETS]
    for n, x, y, m, ms in marks:
        is_peak = m == "^"
        big = n == "Santa Fe"
        fp = font(12.5 * k + 1.2, "Italic") if is_peak else font((15.5 if big else 13.5) * k + 1.3,
                                                                   "SemiBold" if big else "Regular")
        avoid = [b for o, b in boxes.items() if o != n]
        t = cm.place_label(ax, n, x, y, fp, INK2 if is_peak else INK, halo_fx=h, offsets=offs, avoid=avoid)
        if t is None:
            missed.append(n)
    return missed


# ---------------------------------------------------------------------------------------------- key band
def draw_key(kax, fig, treatment, spec, k, phone):
    """Unboxed key under the map (left), scale bar and north arrow (right). kax spans the figure width, 0..1."""
    W_in = fig.get_size_inches()[0]
    kh = kax.get_position().height * fig.get_size_inches()[1]
    iy = lambda inch: inch / kh                                   # inches -> key-axes y
    fs_tick, fs_unit = 12.5 * k + 1.2, 12.5 * k + 1.2
    top = 1 - iy(.06)
    kax.text(0, top, spec["cond"],
             ha="left", va="top", color=INK2, fontproperties=font(fs_unit), transform=kax.transAxes)
    xw = .62 if phone else .44
    sy1 = top - iy(.33 * (k * .8 + .2))
    sy0 = sy1 - iy(.17 * (k * .7 + .3))
    b = spec["bounds"]
    n = len(b) - 1
    if treatment in ("showpiece", "document"):
        t = np.linspace(0, 1, 512)[None, :]
        rgba = ramp(spec)(t)
        kax.imshow(rgba, extent=(0, xw, sy0, sy1), aspect="auto", interpolation="bilinear", zorder=2)
        xs = [xw * float(position(spec, v)) if spec["kind"] != "water" else xw * i / n for i, v in enumerate(b)]
        if spec["kind"] == "water":
            xs = [xw * i / n for i in range(len(b))]
    elif treatment == "stepped":
        cols = class_colours(spec)
        gap = .0035
        cw = (xw - gap * (n - 1)) / n
        for i, c in enumerate(cols):
            kax.add_patch(Rectangle((i * (cw + gap), sy0), cw, sy1 - sy0, facecolor=c, edgecolor="none", alpha=ALPHA))
        xs = [i * (cw + gap) - (gap / 2 if 0 < i < n else 0) for i in range(n + 1)]
        xs[-1] = n * cw + (n - 1) * gap
    else:  # isolines: one short line per level, value under it
        lv = spec["iso"]
        items = list(zip(lv, iso_colours(spec, lv)))
        if "ink" in spec:
            items = sorted(items + [(spec["ink"], INK)], key=lambda p: p[0])
        m = len(items)
        seg = xw / m
        ym = (sy0 + sy1) / 2
        for i, (v, c) in enumerate(items):
            x0 = i * seg + seg * .12
            is_ink = "ink" in spec and v == spec["ink"]
            kax.plot([x0, x0 + seg * .76], [ym, ym], color=c, lw=(2.0 if is_ink else 1.5) * k + .3,
                     solid_capstyle="butt", ls=(0, (4, 2)) if (is_ink and spec["kind"] == "div") else "-")
            lab = ("32°F" if spec["kind"] != "div" else "0") if is_ink else spec["fmt"](v)
            kax.text(x0 + seg * .38, sy0 - iy(.07), lab, ha="center", va="top", color=INK if is_ink else INK2,
                     fontproperties=font(fs_tick, "SemiBold" if is_ink else "Regular"))
        xs = None
    if xs is not None:
        for i, (x, v) in enumerate(zip(xs, b)):
            ha = "left" if i == 0 else "center"
            kax.text(x, sy0 - iy(.07), spec["fmt"](v), ha=ha, va="top", color=INK2, fontproperties=font(fs_tick))
        if spec.get("saturate"):
            hi, lo = spec["saturate"]
            tri = .012 if not phone else .02
            if hi:
                kax.add_patch(Polygon([(xw, sy0), (xw + tri, (sy0 + sy1) / 2), (xw, sy1)], closed=True,
                                      facecolor=ramp(spec)(1.0), edgecolor="none"))
            if lo:
                kax.add_patch(Polygon([(0, sy0), (-tri, (sy0 + sy1) / 2), (0, sy1)], closed=True,
                                      facecolor=ramp(spec)(0.0), edgecolor="none"))
        if "ink" in spec and spec["kind"] != "div":                 # 32 F tick on the key
            x32 = xw * float(position(spec, spec["ink"])) if treatment != "stepped" else None
            if x32 is not None:
                kax.plot([x32, x32], [sy0 - iy(.03), sy1 + iy(.03)], color=INK, lw=1.4 * k + .3, zorder=5)
    # scale bar + north arrow, right side
    km = 20
    lon0, lat0 = pdm.PROJ(((X0 + X1) / 2) * 1e3, 0.0, inverse=True)
    lon1, lat1 = pdm.PROJ(((X0 + X1) / 2 + km) * 1e3, 0.0, inverse=True)
    geod = cm.GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3
    assert abs(geod - km) / km < .005, geod
    frac = km / FW                                                 # the key spans the map's width exactly
    xr = 1 - (.075 if not phone else .12)
    yb = (sy0 + sy1) / 2
    kax.plot([xr - frac, xr], [yb, yb], color=INK2, lw=1.6 * k + .4, solid_capstyle="butt")
    for xx in (xr - frac, xr - frac / 2, xr):
        kax.plot([xx, xx], [yb, yb + iy(.06 * k + .02)], color=INK2, lw=1.0 * k + .3)
    kax.text(xr - frac / 2, yb - iy(.07), f"{km} km", ha="center", va="top", color=INK2, fontproperties=font(fs_tick))
    # true north at the map centre: the grid is Lambert with lon_0 inside the frame, so north is up to < 1 degree
    xn = 1 - (.03 if not phone else .05)
    cx, cy = (X0 + X1) / 2, 0.0
    lonc, latc = pdm.PROJ(cx * 1e3, cy * 1e3, inverse=True)
    nx, ny = np.array(pdm.PROJ(lonc, latc + .05)) / 1e3
    ang = np.degrees(np.arctan2(nx - cx, ny - cy))
    assert abs(ang) < 1.0, ang
    kax.annotate("", xy=(xn, sy1 + iy(.05)), xytext=(xn, sy0 - iy(.12)),
                 arrowprops=dict(arrowstyle="-|>", lw=1.2 * k + .2, color=INK2, mutation_scale=12 * k + 4))
    kax.text(xn, sy1 + iy(.09), "N", ha="center", va="bottom", color=INK2, fontproperties=font(fs_tick, "SemiBold"))


# ---------------------------------------------------------------------------------------------- figure
def figure(treatment, name, spec, data, phone):
    k = .56 if phone else 1.0
    W = 5.0 if phone else 12.0
    dpi = 216 if phone else 200
    map_h = W * FH / FW
    top_h = .36 if phone else .50
    key_h = .92 if phone else 1.12
    H = top_h + map_h + key_h
    fig = plt.figure(figsize=(W, H), dpi=dpi)
    fig.patch.set_facecolor("white")
    ax = fig.add_axes([0, key_h / H, 1, map_h / H])
    ax.set_xlim(X0, X1)
    ax.set_ylim(Y0, Y1)
    ax.set_aspect("equal")
    ax.set_axis_off()
    kax = fig.add_axes([0, 0, 1, (key_h - .08) / H])
    kax.set_xlim(0, 1)
    kax.set_ylim(0, 1)
    kax.set_axis_off()
    kax.set_clip_on(False)
    fig.text(0, 1 - .1 / H, spec["label"], ha="left", va="top", color=INK, fontproperties=font(18 * k + 1.5, "SemiBold"))
    draw_base(ax, "document" if treatment == "document" else "relief", k)
    draw_field(ax, treatment, spec, data, k)
    draw_context(ax, "document" if treatment == "document" else "relief", k, name)
    missed = draw_labels(ax, phone, k)
    place_isoline_labels(ax)
    draw_key(kax, fig, treatment, spec, k, phone)
    return fig, dpi, missed


def save(fig, dpi, stem, rnd):
    OUT.mkdir(parents=True, exist_ok=True)
    PREV.mkdir(parents=True, exist_ok=True)
    qa = fs.text_gate(fig)                                         # Inter resolved, no overflow, no overlaps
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
    want = 2400 if dpi == 200 else 1080
    assert rgb.shape[1] == want, rgb.shape
    qa["saved_px"] = [int(rgb.shape[1]), int(rgb.shape[0])]
    return qa


def overview(stems, rnd):
    fs.configure(18)
    rows = [("A", "Showpiece"), ("B", "Stepped"), ("C", "Document"), ("D", "Isolines")]
    cols = ["snow", "temperature", "wind"]
    ims = {s: np.asarray(Image.open(OUT / f"{s}.png").convert("RGB")) for s in stems}
    ar = max(im.shape[0] / im.shape[1] for im in ims.values())
    gap, lab = .16, .46
    cw = (12.0 - 2 * gap) / 3
    ch = cw * ar
    H = len(rows) * (lab + ch) + .05
    fig = plt.figure(figsize=(12.0, H), dpi=200)
    for r, (code, rname) in enumerate(rows):
        ytop = H - r * (lab + ch)
        fig.text(0, (ytop - lab * .78) / H, rname, ha="left", va="bottom", color=INK,
                 fontproperties=font(15, "SemiBold"))
        for c, fname in enumerate(cols):
            im = ims[f"{code}_{fname}"]
            h = cw * im.shape[0] / im.shape[1]
            a = fig.add_axes([c * (cw + gap) / 12.0, (ytop - lab - h) / H, cw / 12.0, h / H])
            a.imshow(im, interpolation="lanczos")
            a.set_axis_off()
    return save(fig, 200, "overview", rnd)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    fs.configure(18)
    w = woof()
    fields = {}
    fields["temperature"] = to_render(w["t_f"], w)
    fields["wind"] = to_render(w["w_mph"], w)
    snow, snow_max = snow_render()
    fields["snow"] = snow
    hr = hrrr_t2_on_woof(w)
    diff_w = w["t_f"] - hr
    fields["diff"] = to_render(diff_w, w)
    stats = dict(temperature_f=[round(float(w["t_f"].min()), 1), round(float(w["t_f"].max()), 1)],
                 wind_mph_max=round(float(w["w_mph"].max()), 1), snow_in_max_1km=round(snow_max, 1),
                 hrrr_t2_f=[round(float(hr.min()), 1), round(float(hr.max()), 1)],
                 diff_f_p01_p99=[round(float(np.percentile(diff_w, 1)), 1), round(float(np.percentile(diff_w, 99)), 1)],
                 diff_f_mean=round(float(diff_w.mean()), 2))
    print(json.dumps(stats))
    only = [s for s in a.only.split(",") if s]
    report, stems = {"stats": stats}, []
    for code, treatment in (("A", "showpiece"), ("B", "stepped"), ("C", "document"), ("D", "isolines")):
        for name in ("snow", "temperature", "wind", "diff"):
            for phone in (False, True):
                stem = f"{code}_{name}{'_phone' if phone else ''}"
                if not phone:
                    stems.append(stem)
                if only and stem not in only and f"{code}_{name}" not in only:
                    continue
                spec = field_spec(name, fields[name] if name != "diff" else diff_w)
                fig, dpi, missed = figure(treatment, name, spec, fields[name], phone)
                qa = save(fig, dpi, stem, a.round)
                qa["missed_labels"] = missed
                report[stem] = qa
                print(stem, json.dumps(qa), flush=True)
    if not only or "overview" in only:
        report["overview"] = overview([s for s in stems if not s.endswith("_diff")], a.round)
    (OUT / f"qa_round{a.round}.json").write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
