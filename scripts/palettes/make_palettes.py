"""Colour-scheme templates for the Santa Fe forecast maps: six schemes, one sheet each, phone checks, an overview,
a colour-vision check and palettes.json for the website's palette module.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/palettes/make_palettes.py [round N] [--final]

Data (computed at render time from cached sources, never edited):
- new snow and precipitation: HRRR 3 km run 18Z 13 Nov 2026, the 24 h to 03Z 15 Nov (8 pm MST Sat 14 Nov), the
  largest 24 h SWE gain at SNOTEL 922/854/1254 this season (scripts/map_styles/event.py, data/map_styles/). HRRR is
  bilinear to the 1 km map grid, then smoothed with a 0.9 km Gaussian so its 3 km facets don't print as blocks;
  smoothing only spreads values, it adds no detail.
- 2 m temperature and the hourly maximum 10 m wind: WOOF-ArWen 1 km pilot (Colab L4), init 20Z 5 Dec 2026, frame
  valid 02Z 6 Dec (7 pm MST Sat 5 Dec), pilot/sf6h_sfc.npz. WSPD10MAX is the hourly maximum 10 m wind over
  01-02Z, labelled as that; there is no gust field and none is invented.
- all fields are linear-interpolated from their own grid to the 1 km map grid, then bilinear to the 100 m DEM grid
  on which classes are filled, so class edges follow smooth contours.

Classes are the same in every scheme (stepped at round numbers): snow 0.1/1/2/3/4/6/8/12/18/24 in; precipitation
0.01/0.1/0.25/0.5/1/1.5/2/3 in; temperature 5 F bands with an edge at 32 F (-28 ... 92, open at both ends);
wind 10 mph classes (0 ... 60, open above). Below the first snow/precipitation class nothing is filled.
"""
from __future__ import annotations

import json
import shutil
import sys
from functools import lru_cache
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "map_styles"))
import common as c  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.colors import LightSource, to_rgb  # noqa: E402
from matplotlib.patches import Rectangle  # noqa: E402
from scipy.ndimage import binary_dilation, distance_transform_edt, gaussian_filter, map_coordinates  # noqa: E402

ROOT = c.ROOT
OUT = ROOT / "figures" / "palettes"
PDATA = ROOT / "data" / "palettes"
PILOT = ROOT / "pilot" / "sf6h_sfc.npz"

# ---------------------------------------------------------------------------------------------- classes
SNOW_B = [0.1, 1, 2, 3, 4, 6, 8, 12, 18, 24]                   # in; last class open (24+)
PREC_B = [0.01, 0.1, 0.25, 0.5, 1, 1.5, 2, 3]                  # in; last open (3+)
TEMP_B = list(range(-28, 93, 5))                                # F; edges ... 27, 32, 37 ...; open both ends
WIND_B = [0, 10, 20, 30, 40, 50, 60]                            # mph; last open (60+)
NT = len(TEMP_B) - 1                                            # 24 closed temperature bands
assert 32 in TEMP_B and NT == 24


def temp_pos(k):
    """Signed ramp position in [-1, 1] of closed band k (k=0 is -28..-23). The 12 bands each side of 32 F step out
    with a 0.6 power so the bands nearest freezing are already clearly tinted (a linear ramp leaves winter maps
    washed out)."""
    lo = TEMP_B[k]
    j = (32 - TEMP_B[k + 1]) // 5 if lo < 32 else (lo - 32) // 5   # 0 next to freezing
    p = ((j + .5) / 12) ** .6
    return -p if lo < 32 else p


# ---------------------------------------------------------------------------------------------- colour maths
def hex2rgb(h):
    return np.array(to_rgb(h))


def rgb2hex(rgb):
    r = np.clip(np.round(np.asarray(rgb) * 255), 0, 255).astype(int)
    return "#%02x%02x%02x" % tuple(r)


def _lin(c_):
    c_ = np.asarray(c_, float)
    return np.where(c_ <= .04045, c_ / 12.92, ((c_ + .055) / 1.055) ** 2.4)


def _gam(c_):
    c_ = np.asarray(c_, float)
    return np.where(c_ <= .0031308, 12.92 * c_, 1.055 * np.clip(c_, 0, None) ** (1 / 2.4) - .055)


_M1 = np.array([[.4122214708, .5363325363, .0514459929], [.2119034982, .6806995451, .1073969566],
                [.0883024619, .2817188376, .6299787005]])
_M2 = np.array([[.2104542553, .7936177850, -.0040720468], [1.9779984951, -2.4285922050, .4505937099],
                [.0259040371, .7827717662, -.8086757660]])


def rgb2lab(rgb):
    lms = _lin(rgb) @ _M1.T
    return np.cbrt(lms) @ _M2.T


def lab2rgb(lab):
    lms = (np.asarray(lab) @ np.linalg.inv(_M2).T) ** 3
    return _gam(lms @ np.linalg.inv(_M1).T)


def lch(L, C, h):
    """OKLCH -> sRGB in gamut (chroma reduced until it fits), as hex."""
    for k in range(60):
        cc = C * (1 - k / 60)
        rgb = lab2rgb([L, cc * np.cos(np.deg2rad(h)), cc * np.sin(np.deg2rad(h))])
        if (rgb >= -1e-4).all() and (rgb <= 1 + 1e-4).all():
            return rgb2hex(np.clip(rgb, 0, 1))
    return rgb2hex(np.clip(lab2rgb([L, 0, 0]), 0, 1))


def ramp_lab(anchors, ts):
    """Interpolate hex anchors [(t, hex), ...] in OKLab at positions ts."""
    at = np.array([a for a, _ in anchors])
    al = np.array([rgb2lab(hex2rgb(h)) for _, h in anchors])
    return [rgb2hex(np.clip(lab2rgb([np.interp(t, at, al[:, i]) for i in range(3)]), 0, 1)) for t in ts]


def ramp_lch(anchors, ts):
    """Interpolate (t, L, C, h) anchors in OKLCH (hue taken the short way) at positions ts."""
    a = np.array(anchors, float)
    h = np.unwrap(np.deg2rad(a[:, 3]))
    return [lch(np.interp(t, a[:, 0], a[:, 1]), np.interp(t, a[:, 0], a[:, 2]),
                np.rad2deg(np.interp(t, a[:, 0], h))) for t in ts]


@lru_cache
def crameri(name):
    return np.loadtxt(PDATA / "crameri" / f"{name}.txt")


def cm_at(name, t, reverse=False):
    tab = crameri(name)
    t = 1 - np.asarray(t) if reverse else np.asarray(t)
    x = np.linspace(0, 1, len(tab))
    return [rgb2hex([np.interp(tt, x, tab[:, i]) for i in range(3)]) for tt in np.atleast_1d(t)]


def mpl_at(name, ts):
    cmap = plt.get_cmap(name)
    return [rgb2hex(cmap(t)[:3]) for t in ts]


def seq(n, a=0., b=1.):
    return list(np.linspace(a, b, n))


def diverging_temp(cold, warm):
    """Band colours from two functions mapping p in (0, 1] to a hex (cold and warm side)."""
    return [cold(-temp_pos(k)) if temp_pos(k) < 0 else warm(temp_pos(k)) for k in range(NT)]


# ---------------------------------------------------------------------------------------------- schemes
def build_schemes():
    S = {}

    # 1 Scientific: Crameri's perceptually uniform maps (Crameri, Shephard & Heron 2020)
    S["scientific"] = dict(
        title="Scientific", sub="Crameri oslo, lapaz, vik, lajolla",
        snow=cm_at("oslo", seq(10, .10, .80), reverse=True),
        prec=cm_at("lapaz", seq(8, .04, .90), reverse=True),
        temp=diverging_temp(lambda p: cm_at("vik", [.5 - .47 * p])[0], lambda p: cm_at("vik", [.5 + .47 * p])[0]),
        wind=[None] + cm_at("lajolla", seq(6, .03, .80), reverse=True),
        ground=("#b9b9b5", "#f6f6f4"), page="#ffffff", ink="#1a1a1a", ink2="#555550", halo="#ffffff",
        edges="darken", blend="multiply", fonts=("inter", "inter_semi", "inter_italic"))

    # 2 Atlas watercolour: Berghaus / Humboldt-era hand-tinted bands, inked edges
    S["atlas"] = dict(
        title="Atlas watercolour", sub="hand-tinted bands, inked edges",
        snow=ramp_lab([(0, "#dde6ed"), (.35, "#a2b9ce"), (.7, "#52759b"), (1, "#1b3253")], seq(10)),
        prec=ramp_lab([(0, "#e8ebdc"), (.4, "#b3c1a3"), (.75, "#64836a"), (1, "#2c4636")], seq(8)),
        temp=diverging_temp(
            lambda p: ramp_lab([(0, "#efe5c9"), (.3, "#cdc5d8"), (.6, "#938ab7"), (.85, "#544a7e"),
                                (1, "#2e2852")], [p])[0],
            lambda p: ramp_lab([(0, "#efe5c9"), (.3, "#e7c88f"), (.55, "#d0954c"), (.8, "#a4572b"),
                                (1, "#6b2b1a")], [p])[0]),
        wind=[None] + ramp_lab([(0, "#efe3d5"), (.35, "#dcb39d"), (.7, "#ab6552"), (1, "#6a2b23")], seq(6, .12, 1)),
        ground=("#9c8f78", "#f3ebd8"), page="#f3ebd8", ink="#3b2f22", ink2="#6b5a45", halo="#f3ebd8",
        edges="ink", blend="multiply", pool=True, paper=True,
        fonts=("oldstd", "oldstd_bold", "oldstd_italic"))

    # 3 Ink and one colour: engraved contours, inked isolines, one cobalt flood for what matters
    cob = "#2d5da8"
    S["ink"] = dict(
        title="Ink and one colour", sub="isolines in ink, cobalt only where it matters",
        snow=[cob if b >= 6 else None for b in SNOW_B], prec=[cob if b >= .5 else None for b in PREC_B],
        temp=[cob if TEMP_B[k] < 32 else None for k in range(NT)], wind=[cob if b >= 30 else None for b in WIND_B],
        flood=dict(snow=6, prec=.5, temp=32, wind=30), accent=cob, flood_alpha=dict(snow=.38, prec=.34, temp=.14,
                                                                                     wind=.42),
        ground=None, page="#fbfaf6", ink="#1a1a1a", ink2="#5a5650", halo="#fbfaf6",
        edges="isolines", blend="flood", fonts=("oldstd", "oldstd_bold", "oldstd_italic"))

    # 4 Refined NWS: the NWS class breaks and hue order, harmonised in OKLCH, no neon
    S["refined_nws"] = dict(
        title="Refined NWS", sub="NWS hue order, even lightness, moderate chroma",
        snow=[lch(*v) for v in [(.94, .035, 235), (.87, .06, 240), (.78, .085, 246), (.68, .10, 253),
                                (.57, .11, 262), (.88, .10, 96), (.80, .125, 80), (.70, .14, 57),
                                (.59, .145, 37), (.47, .13, 22)]],
        prec=[lch(*v) for v in [(.95, .035, 210), (.87, .06, 232), (.76, .09, 250), (.80, .10, 150),
                                (.64, .11, 150), (.87, .11, 96), (.76, .13, 62), (.60, .15, 32)]],
        temp=ramp_lch([(-28, .38, .10, 310), (-8, .47, .13, 292), (7, .57, .12, 268), (22, .71, .085, 240),
                       (32, .81, .065, 212), (37, .84, .07, 168), (50, .87, .09, 128), (62, .90, .12, 98),
                       (72, .81, .13, 72), (82, .69, .14, 47), (92, .56, .145, 29)],
                      [TEMP_B[k] + 2.5 for k in range(NT)]),
        wind=[None] + [lch(*v) for v in [(.92, .04, 215), (.80, .085, 168), (.86, .12, 100),
                                         (.74, .14, 66), (.61, .15, 36), (.49, .15, 355)]],
        ground=("#b8b4ab", "#f7f6f2"), page="#ffffff", ink="#1a1a1a", ink2="#555550", halo="#ffffff",
        edges="white", blend="multiply", fonts=("inter", "inter_semi", "inter_italic"))

    # 5 Night relief: dark slate ground, luminous fields (light = more)
    S["night"] = dict(
        title="Night relief", sub="slate ground, luminous fields",
        snow=[lch(L, C, 246 - 14 * t) for L, C, t in zip(np.linspace(.48, .97, 10), np.linspace(.07, .02, 10),
                                                         seq(10))],
        prec=[lch(L, .075, 198 - 26 * t) for L, t in zip(np.linspace(.47, .93, 8), seq(8))],
        temp=diverging_temp(lambda p: cm_at("berlin", [.5 - .14 - .34 * p])[0],
                            lambda p: cm_at("berlin", [.5 + .14 + .34 * p])[0]),
        wind=[None] + cm_at("acton", seq(6, .22, .97)),
        ground=("#20252b", "#4c555e"), page="#2a3037", ink="#eef1f4", ink2="#b9c0c8", halo="#20252b",
        edges="glow", blend="screen", fonts=("inter", "inter_semi", "inter_italic"))

    # 6 Improved house: the house ramps with real contrast
    S["house_plus"] = dict(
        title="Improved house", sub="blue, yellow-green-blue, diverging at 32 F, viridis",
        snow=ramp_lab([(0, "#dbe8f5"), (.33, "#8fb8de"), (.66, "#3a74b4"), (1, "#0b2b5a")], seq(10)),
        prec=mpl_at("YlGnBu", seq(8, .14, .97)),
        temp=diverging_temp(
            lambda p: ramp_lab([(0, "#f6f3ee"), (.22, "#c4dcf0"), (.5, "#5f97c9"), (.78, "#1d4e89"),
                                (1, "#0b2a52")], [p])[0],
            lambda p: ramp_lab([(0, "#f6f3ee"), (.22, "#f2c29e"), (.5, "#e08a5a"), (.78, "#b34a20"),
                                (1, "#6e2a0e")], [p])[0]),
        wind=[None] + mpl_at("viridis", seq(6, .97, .05)),
        ground=("#b5b0a4", "#f7f5f0"), page="#ffffff", ink="#1a1a1a", ink2="#555550", halo="#ffffff",
        edges="darken", blend="multiply", fonts=("inter", "inter_semi", "inter_italic"))
    return S


SCHEMES = build_schemes()
ORDER = ["scientific", "atlas", "ink", "refined_nws", "night", "house_plus"]
FIELDS = ["snow", "prec", "temp", "wind"]
BOUNDS = dict(snow=SNOW_B, prec=PREC_B, temp=TEMP_B, wind=WIND_B)
UNIT = dict(snow="in", prec="in", temp="°F", wind="mph")


# ---------------------------------------------------------------------------------------------- data
@lru_cache
def fields():
    """100 m map-grid fields (top row first) and the times they stand for."""
    from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator
    z, xs, ys = c.dem()
    p = c.products()
    xs1, ys1 = p["xs"], p["ys"]
    snow1 = gaussian_filter(p["snow_in"], .9)
    prec1 = gaussian_filter(p["prec_in"], .9)
    d = np.load(PILOT)
    assert str(d["files"][-1]) == "wrfout_d01_2026-12-06_02_00_00", d["files"][-1]
    wx, wy = c.PROJ(d["XLONG"][-1], d["XLAT"][-1])
    pts = np.c_[wx.ravel() / 1e3, wy.ravel() / 1e3]
    G = np.meshgrid(xs1, ys1)
    out1 = {}
    for k, a in (("temp", (d["T2"][-1] - 273.15) * 9 / 5 + 32), ("wind", d["WSPD10MAX"][-1] * 2.2369363)):
        v = LinearNDInterpolator(pts, a.ravel())(*G)
        miss = ~np.isfinite(v)
        if miss.any():
            v[miss] = NearestNDInterpolator(pts, a.ravel())(G[0][miss], G[1][miss])
        assert miss.mean() < .01, miss.mean()
        out1[k] = v
    fi = (ys1[0] - ys) / (ys1[0] - ys1[1])
    fj = (xs - xs1[0]) / (xs1[1] - xs1[0])
    FI, FJ = np.meshgrid(fi, fj, indexing="ij")

    def up(a):
        return map_coordinates(a, [FI, FJ], order=1, mode="nearest")

    ch = c.hrrr_choice()
    f = dict(snow=up(snow1), prec=up(prec1), temp=up(out1["temp"]), wind=up(out1["wind"]), xs=xs, ys=ys, z=z)
    f["meta"] = dict(
        snow_raw_max=float(p["snow_in"].max()), snow_shown_max=float(f["snow"].max()),
        prec_raw_max=float(p["prec_in"].max()), prec_shown_max=float(f["prec"].max()),
        temp_range=[float(out1["temp"].min()), float(out1["temp"].max())],
        wind_max=float(out1["wind"].max()),
        hrrr_window_end=c.mst(ch["window_utc"][1]), woof_valid=c.mst("2026-12-06 02:00"))
    return f


@lru_cache
def hillshade():
    z, _, _ = c.dem()
    return LightSource(azdeg=315, altdeg=42).hillshade(gaussian_filter(z, 1.5), vert_exag=2.2,
                                                        dx=c.DEM_DX * 1e3, dy=c.DEM_DX * 1e3)


@lru_cache
def paper_noise(shape):
    rng = np.random.default_rng(1870)
    n = gaussian_filter(rng.standard_normal(shape), 6) * 6 + gaussian_filter(rng.standard_normal(shape), 1.2)
    return n / n.std()


def ground_rgb(S):
    hs = hillshade()
    if S["ground"] is None:                                     # ink: plain paper, terrain drawn as contours
        g = np.ones(hs.shape + (3,)) * hex2rgb(S["page"])
    else:
        lo, hi = hex2rgb(S["ground"][0]), hex2rgb(S["ground"][1])
        t = np.clip((hs - .18) / .72, 0, 1)[..., None]
        g = lo + (hi - lo) * t
    if S.get("paper"):
        g = g * (1 + .018 * paper_noise(hs.shape)[..., None])
    return np.clip(g, 0, 1)


def classify(field, kind):
    b = BOUNDS[kind]
    if kind == "temp":
        return np.clip(np.digitize(field, b) - 1, 0, NT - 1)      # open ends join the end bands
    i = np.digitize(field, b) - 1                                   # -1 = below the first class
    if kind == "wind":
        i = np.where(i == 0, -1, i)                                 # calm (under 10 mph) shows the bare ground
    return i


def compose(S, kind):
    """RGB image of one field over the scheme's ground, on the 100 m grid."""
    F = fields()
    g = ground_rgb(S)
    idx = classify(F[kind], kind)
    cols = S[kind]
    if S["blend"] == "flood":
        th = S["flood"][kind]
        m = (F[kind] < th) if kind == "temp" else (F[kind] >= th)
        a = S["flood_alpha"][kind]
        acc = hex2rgb(S["accent"])
        out = g.copy()
        out[m] = g[m] * (1 - a + a * acc)                       # multiply-style wash of the one colour
        return out, idx
    lut = np.array([hex2rgb(h) if h else (1., 1., 1.) for h in cols])
    fill = lut[np.clip(idx, 0, len(cols) - 1)]
    has = idx >= 0
    if S.get("pool"):                                           # watercolour: pigment pools at band edges
        edge = np.zeros(idx.shape, bool)
        edge[:-1] |= idx[:-1] != idx[1:]
        edge[1:] |= idx[:-1] != idx[1:]
        edge[:, :-1] |= idx[:, :-1] != idx[:, 1:]
        edge[:, 1:] |= idx[:, :-1] != idx[:, 1:]
        dist = distance_transform_edt(~edge)
        pool = np.clip(1 - dist / 5, 0, 1) * .10
        fill = fill * (1 - pool[..., None])
        fill = np.clip(fill * (1 + .012 * paper_noise(idx.shape)[..., None]), 0, 1)
    if S["blend"] == "multiply":
        out = np.where(has[..., None], g * fill, g)
    else:                                                       # screen-like on the dark ground
        hs = hillshade()[..., None]
        lit = fill * (.80 + .30 * hs)
        out = np.where(has[..., None], g * .18 + lit * .82, g)
    return np.clip(out, 0, 1), idx


# ---------------------------------------------------------------------------------------------- drawing
def fp(S, role, size):
    reg, bold, ital = S["fonts"]
    return c.font({"reg": reg, "bold": bold, "ital": ital}[role], size)


def edge_lines(ax, S, kind, scale=1.0):
    F = fields()
    xs, ys = F["xs"], F["ys"]
    b = BOUNDS[kind]
    levels = b[1:] if kind != "temp" else [t for t in b[1:-1]]
    rng = (np.nanmin(F[kind]), np.nanmax(F[kind]))
    levels = [L for L in levels if rng[0] < L < rng[1]]
    if S["edges"] == "isolines" and kind == "temp":
        levels = [L for L in levels if (L - 32) % 10 == 0 and L != 32]
    if S["edges"] == "isolines" and kind == "wind":
        levels = [L for L in levels if L >= 20]
    for L in levels:
        segs = c.contour_lines(xs, ys, F[kind], L, min_len=5.0 if S["edges"] == "isolines" else 1.0)
        if not segs:
            continue
        i = BOUNDS[kind].index(L)
        cols = S[kind]
        if S["edges"] == "darken":
            col = tuple(np.clip(hex2rgb(cols[min(i, len(cols) - 1)]) * .62, 0, 1)) + (.55,)
            lw = .35
        elif S["edges"] == "white":
            col, lw = (1, 1, 1, .75), .45
        elif S["edges"] == "ink":
            col, lw = tuple(hex2rgb(S["ink"])) + (.62,), .45
        elif S["edges"] == "glow":
            col, lw = (1, 1, 1, .28), .35
        else:                                                   # isolines: weight grows with the class
            k = BOUNDS[kind].index(L)
            n = len(BOUNDS[kind])
            col, lw = tuple(hex2rgb(S["ink"])) + (.9,), .35 + 1.1 * k / max(n - 1, 1)
            if kind == "temp":
                lw = .45
        for s in segs:
            ax.plot(s[:, 0], s[:, 1], color=col, lw=lw * scale, solid_capstyle="round", zorder=4)
    return levels


def freezing_line(ax, S, scale=1.0):
    F = fields()
    col = S["ink"] if S["title"] != "Night relief" else "#ffffff"
    for s in c.contour_lines(F["xs"], F["ys"], F["temp"], 32, min_len=6.0):
        ax.plot(s[:, 0], s[:, 1], color=col, lw=1.6 * scale, solid_capstyle="round", zorder=6)


def terrain_contours(ax, S, scale=1.0):
    """Engraved terrain for the ink scheme: 200 m contours, 1000 m index contours (DEM, smoothed 300 m)."""
    F = fields()
    zs = gaussian_filter(F["z"], 3)
    for L in range(1600, 4000, 200):
        idx_ = L % 1000 == 0
        for s in c.contour_lines(F["xs"], F["ys"], zs, L, min_len=1.5):
            ax.plot(s[:, 0], s[:, 1], color="#a9a399" if idx_ else "#cfcac0", lw=(.55 if idx_ else .28) * scale,
                    zorder=1)


def ink_labels(ax, S, kind, size):
    """Inline values on a few isolines (ink scheme)."""
    F = fields()
    pick = dict(snow=[2, 6, 12], prec=[.25, .5, 1], temp=[12, 22, 32, 42], wind=[20, 30])[kind]
    hfx = c.halo(S["halo"], 2.4)
    for L in pick:
        segs = sorted(c.contour_lines(F["xs"], F["ys"], F[kind], L, min_len=12), key=lambda s: -len(s))
        if segs:
            lab = f"{L:g}" + ("°" if kind == "temp" else "")
            c.label_line(ax, segs[0], lab, S["ink"], fp(S, "ital", size), hfx)


def map_labels(ax, S, size, few=False):
    hfx = c.halo(S["halo"], 2.3)
    towns = ["Santa Fe", "Los Alamos", "Las Vegas"] if few else ["Santa Fe", "Los Alamos", "Española", "Las Vegas",
                                                                  "Pecos"]
    for n in towns:
        x, y = c.towns()[n]
        ax.plot(x, y, "o", ms=3.4 * size / 10, color=S["ink"], mec=S["halo"], mew=.6, zorder=21)
        c.place_label(ax, n, x, y, fp(S, "bold" if n == "Santa Fe" else "reg", size), S["ink"], hfx)
    for n in (["Santa Fe Baldy"] if few else ["Santa Fe Baldy", "Truchas Peak", "Redondo Peak"]):
        x, y, e = c.peaks()[n]
        ax.plot(x, y, marker="^", ms=4.2 * size / 10, color=S["ink"], mec=S["halo"], mew=.5, zorder=21)
        c.place_label(ax, n, x, y, fp(S, "ital", size * .95), S["ink"], hfx)


def furniture(ax, S, size, phone=False):
    km = 20
    x0, y0 = c.X0 + 5, c.Y0 + 6
    c.scale_bar(ax, x0, y0, km, S["ink2"], fp(S, "reg", size * .9), lw=1.4)
    c.north_arrow(ax, x0 + km + 9, y0 - 1, 7 if not phone else 9, S["ink2"], fp(S, "bold", size * .9))


def draw_map(ax, S, kind, size=10, labels=True, few=False, furn=False, phone=False, lw_scale=1.0):
    ax.set_xlim(c.X0, c.X1)
    ax.set_ylim(c.Y0, c.Y1)
    ax.set_aspect("equal")
    ax.set_axis_off()
    img, _ = compose(S, kind)
    ax.imshow(img, extent=c.extent(), origin="upper", interpolation="bilinear", zorder=0)
    if S["blend"] == "flood":
        terrain_contours(ax, S, lw_scale)
    edge_lines(ax, S, kind, lw_scale)
    if kind == "temp":
        freezing_line(ax, S, lw_scale)
    if S["blend"] == "flood" and labels:
        ink_labels(ax, S, kind, size * .9)
    if labels:
        map_labels(ax, S, size, few)
    if furn:
        furniture(ax, S, size, phone)


def shown_classes(kind):
    """Indices of the classes the key shows: all for snow/precip/wind, the bands in the data +-1 for temperature."""
    if kind != "temp":
        return list(range(len(BOUNDS[kind])))
    F = fields()
    lo, hi = np.nanmin(F["temp"]), np.nanmax(F["temp"])
    ks = [k for k in range(NT) if TEMP_B[k + 1] > lo - 5 and TEMP_B[k] < hi + 5]
    return ks


def draw_key(kax, S, kind, size=9.5, x0=0., w=1., y0=.42, h=.26, compact=False):
    """Stepped swatches with their real bounds under them."""
    kax.set_xlim(0, 1)
    kax.set_ylim(0, 1)
    kax.set_axis_off()
    b = BOUNDS[kind]
    ks = shown_classes(kind)
    n = len(ks)
    unit_w = .07 if not compact else .1
    cw = (w - unit_w) / n
    ink, ink2 = S["ink"], S["ink2"]
    if S["blend"] == "flood":                                   # ink: line weights + the one flood
        th = S["flood"][kind]
        n_iso = len([L for L in b[1:] if True]) if kind != "temp" else 0
        a = S["flood_alpha"][kind]
        base = hex2rgb(S["page"])
        flood = rgb2hex(base * (1 - a + a * hex2rgb(S["accent"])))
        kax.add_patch(Rectangle((x0, y0), cw * 2.2, h, fc=flood, ec=ink, lw=.5))
        txt = {"snow": f"{th:g} in or more", "prec": f"{th:g} in or more", "temp": "below 32 °F",
               "wind": f"{th:g} mph or more"}[kind]
        kax.text(x0 + cw * 2.2 + .015, y0 + h / 2, txt, va="center", ha="left", fontproperties=fp(S, "reg", size),
                 color=ink)
        lines = {"snow": SNOW_B[1:], "prec": PREC_B[1:], "temp": None, "wind": WIND_B[1:]}[kind]
        xl = x0 + (.42 if not compact else .5)
        if kind == "temp" and not compact:
            kax.plot([xl, xl + .05], [y0 + h / 2] * 2, color=ink, lw=1.6)
            kax.text(xl + .06, y0 + h / 2, "32 °F", va="center", fontproperties=fp(S, "reg", size), color=ink)
            kax.plot([xl + .17, xl + .22], [y0 + h / 2] * 2, color=ink, lw=.45)
            kax.text(xl + .23, y0 + h / 2, "every 10 °F", va="center", fontproperties=fp(S, "reg", size), color=ink2)
        elif not compact:
            lv = b[1:] if kind != "wind" else [L for L in b[1:] if L >= 20]
            kax.text(xl, y0 + h / 2, "isolines " + ", ".join(f"{L:g}" for L in lv) + f" {UNIT[kind]}",
                     va="center", fontproperties=fp(S, "reg", size), color=ink2)
        return
    for j, k in enumerate(ks):
        col = S[kind][k]
        if col is None:                                         # unfilled class: the bare ground
            rgb = hex2rgb(S["ground"][1])
        elif S["blend"] == "multiply":                          # show the colour as it prints on a lit slope
            rgb = hex2rgb(col) * hex2rgb(S["ground"][1])
        else:
            rgb = hex2rgb(S["ground"][1]) * .18 + hex2rgb(col) * .82
        x = x0 + j * cw
        ec = ink if S["edges"] == "ink" else "none"
        kax.add_patch(Rectangle((x, y0), cw * (.96 if S["edges"] != "white" else .985), h, fc=np.clip(rgb, 0, 1),
                                ec=ec, lw=.4))
    step = 1
    labs = [b[k] for k in ks] + ([b[ks[-1] + 1]] if (kind == "temp" and ks[-1] + 1 < len(b)) else [])
    if compact and len(labs) > 9:
        step = 2
    for j, v in enumerate(labs):
        if j % step and not (kind == "temp" and v == 32):
            continue
        x = x0 + j * cw
        bold = kind == "temp" and v == 32
        kax.text(x, y0 - .07, f"{v:g}", ha="center", va="top", color=ink if bold else ink2,
                 fontproperties=fp(S, "bold" if bold else "reg", size))
        if bold:
            kax.plot([x, x], [y0 - .04, y0 + h + .04], color=ink, lw=1.6)
    end = x0 + n * cw
    kax.text(end + .012, y0 + h / 2, ("+ " if kind != "temp" else "") + UNIT[kind], va="center", ha="left",
             color=ink2, fontproperties=fp(S, "reg", size))


def panel_label(S, kind, F):
    m = F["meta"]
    return {"snow": ("New snow", f"24 h to {m['hrrr_window_end']}"),
            "prec": ("Precipitation", f"24 h to {m['hrrr_window_end']}"),
            "temp": ("Temperature", m["woof_valid"]),
            "wind": ("Max 10 m wind", "hourly, 6–7 pm MST Sat 5 Dec")}[kind]


SOURCE = "Snow/precip: HRRR 3 km (Nov 14 event). Temperature/wind: WOOF 1 km pilot."


# ---------------------------------------------------------------------------------------------- sheets
def sheet(name, outdir):
    S = SCHEMES[name]
    F = fields()
    W, dpi = 12.0, 200
    side, gap = .3, .32
    pw = (W - 2 * side - gap) / 2
    ph = pw * c.FH / c.FW
    lab_h, key_h = .42, .62
    row = lab_h + ph + key_h
    top, bot = .62, .42
    H = top + 2 * row + .1 + bot
    fig = plt.figure(figsize=(W, H), dpi=dpi)
    fig.patch.set_facecolor(S["page"])
    fig.text(side / W, 1 - .36 / H, S["title"], fontproperties=fp(S, "bold", 17), color=S["ink"], va="center")
    for i, kind in enumerate(FIELDS):
        r, col = divmod(i, 2)
        x = side + col * (pw + gap)
        ytop = H - top - r * (row + .05)
        ax = fig.add_axes([x / W, (ytop - lab_h - ph) / H, pw / W, ph / H])
        draw_map(ax, S, kind, size=10, furn=(i == 0))
        a, b = panel_label(S, kind, F)
        ta = fig.text(x / W, (ytop - .2) / H, a, fontproperties=fp(S, "bold", 12.5), color=S["ink"], va="center")
        fig.canvas.draw()
        bb = ta.get_window_extent(fig.canvas.get_renderer())
        fig.text((bb.x1 / dpi + .1) / W, (ytop - .2) / H, b, fontproperties=fp(S, "reg", 11), color=S["ink2"],
                 va="center")
        kax = fig.add_axes([x / W, (ytop - lab_h - ph - key_h) / H, pw / W, key_h / H])
        draw_key(kax, S, kind, size=10, y0=.5, h=.3)
    fig.text(side / W, .22 / H, SOURCE, fontproperties=fp(S, "reg", 10), color=S["ink2"], va="center")
    return save(fig, outdir / f"{name}.png", 2400, S)


def phone(name, outdir):
    S = SCHEMES[name]
    F = fields()
    W, dpi = 5.0, 216
    side = .16
    pw = W - 2 * side
    ph = pw * c.FH / c.FW
    lab_h, key_h = .5, .78
    row = lab_h + ph + key_h
    top, bot = .5, .5
    H = top + 2 * row + bot
    fig = plt.figure(figsize=(W, H), dpi=dpi)
    fig.patch.set_facecolor(S["page"])
    fig.text(side / W, 1 - .28 / H, S["title"], fontproperties=fp(S, "bold", 13), color=S["ink"], va="center")
    for i, kind in enumerate(["snow", "temp"]):
        ytop = H - top - i * row
        ax = fig.add_axes([side / W, (ytop - lab_h - ph) / H, pw / W, ph / H])
        draw_map(ax, S, kind, size=8.5, few=True, furn=(i == 0), phone=True, lw_scale=.9)
        a, b = panel_label(S, kind, F)
        fig.text(side / W, (ytop - .17) / H, a, fontproperties=fp(S, "bold", 11), color=S["ink"], va="center")
        fig.text(side / W, (ytop - .38) / H, b, fontproperties=fp(S, "reg", 9), color=S["ink2"], va="center")
        kax = fig.add_axes([side / W, (ytop - lab_h - ph - key_h) / H, pw / W, key_h / H])
        draw_key(kax, S, kind, size=8.5, y0=.52, h=.28, compact=True)
    fig.text(side / W, .25 / H, SOURCE, fontproperties=fp(S, "reg", 7.5), color=S["ink2"], va="center")
    return save(fig, outdir / f"{name}_phone.png", 1080, S)


def overview(outdir):
    W, dpi = 12.0, 200
    side, gap, lab = .25, .12, .36
    pw = (W - 2 * side - 3 * gap) / 4
    ph = pw * c.FH / c.FW
    key_h = .5
    row = lab + ph + key_h + .12
    top, bot = .5, .4
    H = top + len(ORDER) * row + bot
    fig = plt.figure(figsize=(W, H), dpi=dpi)
    fig.patch.set_facecolor("white")
    F = fields()
    heads = ["New snow, 24 h", "Precipitation, 24 h", "Temperature", "Max 10 m wind"]
    for j, hd in enumerate(heads):
        fig.text((side + j * (pw + gap)) / W, 1 - .27 / H, hd, fontproperties=c.font("inter_semi", 11),
                 color="#1a1a1a", va="center")
    for r, name in enumerate(ORDER):
        S = SCHEMES[name]
        ytop = H - top - r * row
        bg = fig.add_axes([0, (ytop - row + .06) / H, 1, (row - .02) / H])
        bg.set_axis_off()
        bg.add_patch(Rectangle((0, 0), 1, 1, fc=S["page"], ec="none", transform=bg.transAxes))
        fig.text(side / W, (ytop - .17) / H, S["title"], fontproperties=fp(S, "bold", 12), color=S["ink"],
                 va="center")
        fig.canvas.draw()
        bb = fig.texts[-1].get_window_extent(fig.canvas.get_renderer())
        fig.text((bb.x1 / dpi + .1) / W, (ytop - .17) / H, S["sub"], fontproperties=fp(S, "reg", 9.5),
                 color=S["ink2"], va="center")
        for j, kind in enumerate(FIELDS):
            x = side + j * (pw + gap)
            ax = fig.add_axes([x / W, (ytop - lab - ph) / H, pw / W, ph / H])
            draw_map(ax, S, kind, labels=False, lw_scale=.6)
            kax = fig.add_axes([x / W, (ytop - lab - ph - key_h) / H, pw / W, key_h / H])
            draw_key(kax, S, kind, size=7.2, y0=.55, h=.24, compact=True)
    fig.text(side / W, .2 / H, SOURCE, fontproperties=c.font("inter", 9.5), color="#555550", va="center")
    return save(fig, outdir / "palettes_overview.png", 2400, None)


def save(fig, path, width, S):
    qa = c.text_gate(fig)
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=fig.dpi, facecolor=fig.get_facecolor())
    plt.close(fig)
    from PIL import Image
    with Image.open(path) as im:
        size = im.size
    assert size[0] == width, size
    print(json.dumps(dict(png=str(path), px=size, texts=qa["texts"], overflow=qa["overflow"],
                          overlaps=qa["overlaps"][:6])))
    return path


# ---------------------------------------------------------------------------------------------- colour vision
MACHADO = {"deuteranopia": np.array([[.367322, .860646, -.227968], [.280085, .672501, .047413],
                                     [-.011820, .042940, .968881]]),
           "protanopia": np.array([[.152286, 1.052583, -.204868], [.114503, .786281, .099216],
                                   [-.003882, -.048116, 1.051998]])}


def simulate(rgb, kind):
    return np.clip(_gam(np.clip(_lin(rgb) @ MACHADO[kind].T, 0, 1)), 0, 1)


def cvd_report():
    """Minimum OKLab distance between adjacent displayed classes, normal and simulated (Machado et al. 2009,
    severity 1). Colours are taken as printed on a lit slope (multiply schemes) or on the ground (night)."""
    rep = {}
    for name in ORDER:
        S = SCHEMES[name]
        if S["blend"] == "flood":
            rep[name] = {"note": "single colour flood plus ink isolines; classes are read from labelled lines, so "
                                 "no adjacent-colour test applies"}
            continue
        out = {}
        for kind in FIELDS:
            ks = shown_classes(kind) if kind == "temp" else [k for k in range(len(S[kind])) if S[kind][k]]
            cols = np.array([hex2rgb(S[kind][k]) for k in ks])
            if S["blend"] == "multiply":
                cols = cols * hex2rgb(S["ground"][1])
            else:
                cols = hex2rgb(S["ground"][1]) * .18 + cols * .82
            res = {}
            for vis in ("normal", "deuteranopia", "protanopia"):
                cc = cols if vis == "normal" else simulate(cols, vis)
                lab = rgb2lab(cc)
                adj = np.linalg.norm(np.diff(lab, axis=0), axis=1)
                res[vis] = round(float(adj.min()), 3)
            out[kind] = res
        worst = min(v["deuteranopia"] for v in out.values())
        out["pass_deuteranopia"] = bool(worst >= .035)
        out["pass_protanopia"] = bool(min(v["protanopia"] for v in out.values() if isinstance(v, dict)) >= .035)
        rep[name] = out
    return rep


# ---------------------------------------------------------------------------------------------- palettes.json
def write_json(path, cvd):
    doc = {
        "schema": "santa-fe-forecast-palettes/v1",
        "note": ("Stepped classes shared by every scheme. colors[i] fills [bounds[i], bounds[i+1]); the last class "
                 "is open above. Snow and precipitation below bounds[0] are not filled. Temperature is open at both "
                 "ends (values below bounds[0] take colors[0], at or above bounds[-1] take colors[-1]); draw the "
                 "32 F isotherm as a heavy line. 'blend' says how the fill meets the terrain: multiply over a light "
                 "hillshade, screen over the dark ground, or flood (one accent colour at 'flood_alpha' with ink "
                 "isolines at every bound)."),
        "classes": {
            "snow_in": {"bounds": SNOW_B, "open_above": True, "below_first": "none"},
            "precip_in": {"bounds": PREC_B, "open_above": True, "below_first": "none"},
            "temp_f": {"bounds": TEMP_B, "open_above": True, "open_below": True, "emphasise": 32},
            "wind_mph": {"bounds": WIND_B, "open_above": True, "label": "max 10 m wind (hourly) or gust"},
        },
        "schemes": {},
        "sources": {
            "crameri": "Crameri F. Scientific colour maps, doi:10.5281/zenodo.1243862; Crameri, Shephard & Heron 2020, "
                       "Nat. Commun. 11, 5444 (tables in data/palettes/crameri/)",
            "viridis/YlGnBu": "matplotlib",
            "oklch": "Ottosson 2020, OKLab",
            "cvd": "Machado, Oliveira & Fernandes 2009 simulation matrices, severity 1",
        },
    }
    for name in ORDER:
        S = SCHEMES[name]
        e = {"title": S["title"], "subtitle": S["sub"], "blend": S["blend"], "page": S["page"], "ink": S["ink"],
             "ink_secondary": S["ink2"], "label_halo": S["halo"],
             "ground_hillshade": list(S["ground"]) if S["ground"] else None,
             "class_edges": S["edges"], "fonts": list(S["fonts"]),
             "freezing_line": S["ink"] if name != "night" else "#ffffff"}
        if S["blend"] == "flood":
            e.update(accent=S["accent"], flood_threshold={"snow_in": S["flood"]["snow"],
                                                          "precip_in": S["flood"]["prec"],
                                                          "temp_f_below": S["flood"]["temp"],
                                                          "wind_mph": S["flood"]["wind"]},
                     flood_alpha={"snow_in": S["flood_alpha"]["snow"], "precip_in": S["flood_alpha"]["prec"],
                                  "temp_f": S["flood_alpha"]["temp"], "wind_mph": S["flood_alpha"]["wind"]})
        else:
            e.update(snow_in=S["snow"], precip_in=S["prec"], temp_f=S["temp"], wind_mph=S["wind"])
        e["colour_vision"] = cvd.get(name)
        doc["schemes"][name] = e
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    print("wrote", path)


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    rnd = args[1] if len(args) > 1 and args[0] == "round" else "1"
    outdir = OUT / "_rounds" / f"round{rnd}"
    m = fields()["meta"]
    print(json.dumps(m))
    only = [a.split("=")[1] for a in sys.argv[1:] if a.startswith("--only=")]
    names = only[0].split(",") if only else ORDER
    for n in names:
        sheet(n, outdir)
        phone(n, outdir)
    if not only:
        overview(outdir)
        cvd = cvd_report()
        (outdir / "cvd.json").write_text(json.dumps(cvd, indent=1) + "\n")
        print(json.dumps(cvd))
        write_json(outdir / "palettes.json", cvd)
    if "--final" in sys.argv:
        for p in outdir.glob("*"):
            if p.is_file():
                dst = OUT / p.name
                if dst.exists():
                    (OUT / "previous").mkdir(exist_ok=True)
                    shutil.move(dst, OUT / "previous" / p.name)
                shutil.copy(p, dst)
        print("final copied to", OUT)


if __name__ == "__main__":
    main()
