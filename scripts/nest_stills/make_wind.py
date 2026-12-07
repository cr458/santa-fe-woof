"""Wind visuals from the WOOF 333 m nest over Santa Fe (t1-bref: WOOF-ArWen 1 km parent + 333 m nest, HRRR 00 UTC
6 Dec 2026, 5 pm Sat 5 Dec to 8 am Sun 6 Dec MST).

    PY=/home/christopherren/sw_rain_2026/.venv/bin/python
    $PY -I scripts/nest_stills/make_wind.py --notes                          # verified numbers -> wind_numbers.json
    $PY -I scripts/nest_stills/make_wind.py --verify                         # recolour == make_obliques.render()
    $PY -I scripts/nest_stills/make_wind.py --keyframes --cam sw,foothills [--round N] [--strict]
    $PY -I scripts/nest_stills/make_wind.py --frames --cam foothills [--workers 12]
    $PY -I scripts/nest_stills/make_wind.py --encode --cam foothills         # mp4 1920, web mp4 1280, poster
    $PY -I scripts/nest_stills/make_wind.py --check --cam foothills          # frames pulled back out of the mp4
    $PY -I scripts/nest_stills/make_wind.py --peak --resolution [--round N] [--strict]

Products
  animation   10 m wind speed on the 3D terrain, one fixed scale all night, with particles carried by the
              time-interpolated earth-relative 10 m wind (rotated into the map frame), drawn on the terrain surface
              through the same camera and hidden behind ridges, with short fading trails; clock in MST; a strip with
              the domain median and maximum speed and a moving cursor.
              Cameras: "sw" = make_obliques view (a) (a_sw.png), "foothills" = the h_wind.png camera.
  peak_wind   flat map of the strongest 10 m wind each 333 m cell saw (max of WSPD10MAX over the run), mph.
  wind_resolution   7 am 10 m wind in HRRR 3 km, WOOF 1 km and WOOF 333 m over the foothills box: native cells
              (nearest cell, no smoothing), one speed scale, streaks traced through each model's own cells.

Reuses make_stills.py (grids, terrain, hillshade, places, keys, save, text_gate) and make_obliques.py (render(),
views, OSM drape, scale bar, N arrow), editing neither. The frame machinery (geometry cached once, recolour per
frame, field interpolated in time, the fixed-slot clock, ffmpeg from sw_rain_2026/.venv_video) is copied from
make_anim.py (not imported: another agent is editing it).

Colour: the speed ramp is matplotlib "magma", reversed and trimmed (MAGMA_CUT): pale = calm, deep plum = strong.
Viridis is temperature in this set, and the h_wind still's ramp was viridis, so it is not reused.
"""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import make_stills as M  # noqa: E402
import make_obliques as Ob  # noqa: E402
from make_stills import (INK, INK2, ALPHA, LAND_HI, MPH, X0, X1, Y0, Y1, G2, SUN_AZ, SUN_ALT, mm, cm, plt,  # noqa
                         Image, map_coordinates, to_rgb, inch_axes, LinearSegmentedColormap, Bbox, PM)
from matplotlib.collections import LineCollection, PolyCollection  # noqa: E402
from PIL import ImageDraw  # noqa: E402

ROOT = M.ROOT
STILLS = ROOT / "figures" / "nest_stills"
OUT = STILLS / "anim"
PREV = OUT / "previous"
FRAMES_ROOT = ROOT / "data" / "anim_frames" / "wind"
RUN = ROOT / "pilot" / "overnight" / "t1-bref"
HRRR_WIND = ROOT / "data" / "nest_stills" / "hrrr_wind10m_2026120600_f14.npz"
VIDEO_PY = Path("/home/christopherren/sw_rain_2026/.venv_video/bin/python")
NUMBERS = OUT / "wind_numbers.json"
FABRIC_CACHE = M.CACHE / "fabric_wide_30_m_no_building_no.npz"   # make_anim's building=no fix (read, or rebuilt)

W_IN = 12.0
SS = 2
FPS = 30
SUB = 8                            # frames per 15-min output: 481 frames + 2 x 1 s holds = 18.03 s
HOLD_S = 1.0
WEB_CRF = 26                       # web copy: CRF 26 keeps the streaks (5.4 MB); 28 and 30 lose some
CLOCK_PT = 23.0
TOP_IN = .1
CLOCK_X_IN = .45
KEY_BH = 1.12
KEY_X, KEY_LEN = 6.9, 3.4
STRIP_IN = 1.08                    # bottom strip height (in)
KEYTIMES = {"6pm_sat": (1, 0), "1am_sun": (8, 0), "7am_sun": (14, 0)}   # UTC hour, minute
MAGMA_CUT = (.96, .16)             # magma from 0.96 (pale) down to 0.16 (deep plum)
PART_RGB = (255, 255, 255)

# camera tag -> view, region, labels, scale-bar km, particle settings
CAMS = {
    "sw": dict(view="a_sw", labels=Ob.WIDE_LABELS, bar_km=5.0, n=5200, px_per_frame=5.0),
    "foothills": dict(view="h_wind", labels=["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque"],
                      bar_km=2.0, n=2600, px_per_frame=5.0),
}
TRAIL = 10                         # trail length in frames
LIFE = (45, 100)                   # particle life, frames
FADE = 6                           # fade in / out, frames
CALM = (.5, 1.5)                   # m/s: particle opacity 0 -> 1 across this speed (no direction in still air)
LIFT_M = 10.0                      # particles ride 10 m over the surface (draped like the h_wind streaks)
RIDE_SIGMA_M = 150.0               # the ride surface: the 30 m DEM smoothed at 150 m, never below the DEM
HALO = (.34, 2)                    # dark edge under each streak: opacity (x the streak's) and extra width (ss px)


# ---------------------------------------------------------------------------------------------- data
def load_run():
    d = np.load(RUN / "t1-bref_d02_sfc.npz")
    s = np.load(RUN / "t1-bref_d02_static.npz")
    d1 = np.load(RUN / "t1-bref_d01_sfc.npz")
    s1 = np.load(RUN / "t1-bref_d01_static.npz")
    files = [str(f) for f in d["files"]]
    assert files == [str(f) for f in M.D2["files"]] and len(files) == 61
    # the nest_b copy that make_stills loads is this run (bit-identical); the wind used here is t1-bref's own
    for k in ("U10", "V10", "WSPD10MAX", "T2"):
        assert np.array_equal(d[k], M.D2[k]), k
    for k in ("COSALPHA", "SINALPHA", "HGT", "XLAT", "XLONG"):
        assert np.array_equal(s[k], M.D2[k][0]), k
    for k in ("U10", "V10", "WSPD10MAX"):
        assert np.isfinite(d[k]).all() and np.isfinite(d1[k]).all(), k
    assert [str(f) for f in d1["files"]][14] == "wrfout_d01_2026-12-06_14_00_00"
    return d, s, d1, s1


D, S, D1, S1 = load_run()
T2UTC = M.T2UTC
CA, SA = S["COSALPHA"].astype(float), S["SINALPHA"].astype(float)


def earth(u, v, ca, sa):
    """Grid-relative -> earth-relative (east, north): u_e = U cos - V sin, v_e = V cos + U sin (WRF's alpha)."""
    return u * ca - v * sa, v * ca + u * sa


def north_angle_model(lon, lat):
    """Clockwise angle of true north from the model map's +y at each point (rad)."""
    x0, y0 = PM(lon, lat)
    x1, y1 = PM(lon, lat + .01)
    return np.arctan2(x1 - x0, y1 - y0)


def to_map_frame(ue, ve, lon, lat):
    th = north_angle_model(lon, lat)
    return ue * np.cos(th) + ve * np.sin(th), -ue * np.sin(th) + ve * np.cos(th)


U10, V10 = D["U10"].astype(np.float64), D["V10"].astype(np.float64)
UE, VE = earth(U10, V10, CA, SA)
SPD = np.hypot(UE, VE) * MPH                                     # (61, ny, nx) mph; rotation keeps the speed
LON2, LAT2 = S["XLONG"].astype(float), S["XLAT"].astype(float)
UM, VM = to_map_frame(UE, VE, LON2, LAT2)                        # map-frame components, m/s
assert np.allclose(np.hypot(UM, VM) * MPH, SPD)
WMAX = D["WSPD10MAX"].astype(np.float64) * MPH


def wind_scale():
    """One speed scale for the whole night: 0 to the 99.5th percentile of every cell at every output, rounded up
    to 5 mph; the key arrow marks what lies above."""
    hi_p = float(np.percentile(SPD, 99.5))
    hi = float(np.ceil(hi_p / 5) * 5)
    s = M.Scale("wind", 0.0, hi, 5, "mph")
    s.cmap = RAMP
    return s, dict(p99_5=round(hi_p, 2), lo=0.0, hi=hi, max=round(float(SPD.max()), 2),
                   cells_above=int((SPD > hi).sum()), cells=int(SPD.size))


_mag = M.matplotlib.colormaps["magma"]
RAMP = LinearSegmentedColormap.from_list("wind_magma_r", _mag(np.linspace(MAGMA_CUT[0], MAGMA_CUT[1], 256)))
SCALE, SCALE_INFO = wind_scale()
NWS_JSON = ROOT / "web" / "v2" / "nws_colors.json"
PALETTE, SUFFIX = "house", ""                              # set_palette("nws") -> NWS wspd classes, "_nws" names


def nws_wspd_scale(vmax, step):
    """The NWS NDFD graphical wind-speed classes (web/v2/nws_colors.json, table 'wspd', mph, 5 mph classes) from 0 up
    to the class holding vmax. WSPD10MAX is a 15-min maximum of the sustained 10 m wind, not a gust, so every product
    uses 'wspd', never 'gust'."""
    t = json.loads(NWS_JSON.read_text())["tables"]["wspd"]
    assert t["units"] == "mph" and t["kind"] == "steps"
    top = float(np.floor(vmax / 5) * 5 + 5)
    cl = [dict(lo=float(c["lo"]), hi=float(c["hi"]), color=c["color"]) for c in t["classes"]
          if c["hi"] is not None and c["lo"] < top]
    assert cl[0]["lo"] == 0 and cl[-1]["hi"] == top and vmax < top, (cl[-1], vmax)
    assert all(a["hi"] == b["lo"] for a, b in zip(cl, cl[1:]))
    return M.Scale("nws", 0.0, top, step, "mph", classes=cl)


def set_palette(p):
    """House (reversed magma) or NWS (wspd classes). Only the speed colours, the key note and output names change."""
    global PALETTE, SUFFIX, SCALE, SCALE_INFO, KEY_NOTE, HALO
    PALETTE = p
    if p == "nws":
        SUFFIX = "_nws"
        HALO = (.5, 2)                 # white streaks fade on the light pink, mauve and cyan classes: a firmer edge
        SCALE = nws_wspd_scale(float(SPD.max()), 10)
        SCALE_INFO = dict(lo=SCALE.lo, hi=SCALE.hi, max=round(float(SPD.max()), 2),
                          cells_above=int((SPD >= SCALE.hi).sum()), cells=int(SPD.size),
                          classes=[[c["lo"], c["hi"], c["color"]] for c in SCALE.classes],
                          source="web/v2/nws_colors.json tables.wspd")
        KEY_NOTE = "NWS wind-speed classes · streaks follow the 10 m wind · times MST · heights ×2"


def still_scale(vmax, step):
    """Speed scale for the flat stills: house ramp 0 to vmax rounded up to 5, or the NWS classes holding vmax."""
    if PALETTE == "nws":
        return nws_wspd_scale(vmax, step)
    s = M.Scale("wind", 0.0, float(np.ceil(vmax / 5) * 5), step, "mph")
    s.cmap = RAMP
    return s


def stem(tag):
    return f"wind_{tag}{SUFFIX}"


def spd_at(t):
    k = min(int(np.floor(t)), 59)
    a = t - k
    return (1 - a) * SPD[k] + a * SPD[k + 1]


def mst_parts(i):
    m = T2UTC[i] - M.timedelta(hours=7)
    return f"{m.hour % 12 or 12}", f"{m.minute:02d}", "am" if m.hour < 12 else "pm", f"{m:%a}"


def clock_parts(t):
    return mst_parts(int(np.floor(t + .5 + 1e-9)))


# ---------------------------------------------------------------------------------------------- geometry (once)
class Geometry:
    pass


def geometry(terr, view, layers, ss, width):
    """make_obliques.render(), step for step, keeping per supersampled pixel the sample it sees (not its colour).
    Copied from make_anim.geometry()."""
    t0 = time.time()
    ve = view["ve"]
    region = view.get("region", (X0, X1, Y0, Y1))
    rx0, rx1, ry0, ry1 = region
    a, h = np.radians(SUN_AZ), np.radians(SUN_ALT)

    def lambert(zz):
        gr, gc = np.gradient(zz * ve, terr.dx * 1e3)
        nx, ny, nz = -gc, gr, np.ones_like(zz)
        nn = np.sqrt(nx ** 2 + ny ** 2 + nz ** 2)
        return np.clip((nx * np.sin(a) * np.cos(h) + ny * np.cos(a) * np.cos(h) + nz * np.sin(h)) / nn, 0, 1)

    lam = lambert(terr.zsoft) + terr.w * (lambert(terr.z) - lambert(terr.zsoft))
    shade = np.clip(.42 + .6 * lam / np.sin(h), .32, 1.04)
    A = np.full(terr.z.shape, ALPHA)
    B = np.broadcast_to((1 - ALPHA) * np.array(to_rgb(LAND_HI)), terr.z.shape + (3,)).copy()
    for cov, col, op in layers:
        al = np.clip(cov * op, 0, 1)
        A = A * (1 - al)
        B = B * (1 - al[..., None]) + np.array(to_rgb(col)) * al[..., None]
    A, B = A * shade, B * shade[..., None]
    ze = terr.z / 1e3 * ve
    zf = view.get("floor_m", 1300.0) / 1e3 * ve
    la = np.radians(view["look_az"])
    fwd, right = np.array([np.sin(la), np.cos(la)]), np.array([np.cos(la), -np.sin(la)])
    cen = np.array([(rx0 + rx1) / 2, (ry0 + ry1) / 2])
    zcen = float(terr.sample(ze, np.array([cen[0]]), np.array([cen[1]]))[0])
    C = cen - view["dist"] * fwd
    zc = zcen + view["dist"] * np.tan(np.radians(view["pitch"]))

    def proj(px, py, pz):
        r = np.stack([np.asarray(px) - C[0], np.asarray(py) - C[1]], -1)
        dep = r @ fwd
        return (r @ right) / dep, (zc - np.asarray(pz)) / dep, dep

    XX, YY = terr.grid()
    inside = (XX >= rx0) & (XX <= rx1) & (YY >= ry0) & (YY <= ry1)
    step = max(1, int(inside.sum() // 300000))
    sx, sy, dep = proj(XX[inside][::step], YY[inside][::step], ze[inside][::step])
    ex = np.r_[np.linspace(rx0, rx1, 300), np.full(300, rx1), np.linspace(rx1, rx0, 300), np.full(300, rx0)]
    ey = np.r_[np.full(300, ry0), np.linspace(ry0, ry1, 300), np.full(300, ry1), np.linspace(ry1, ry0, 300)]
    bx, by, bd = proj(ex, ey, np.full(1200, zf))
    sx_lo, sx_hi = min(sx.min(), bx.min()), max(sx.max(), bx.max())
    sy_lo, sy_hi = sy.min(), max(sy.max(), by.max())
    Wp = width * ss
    margin = .025
    f = Wp * (1 - 2 * margin) / (sx_hi - sx_lo)
    Hp = int((sy_hi - sy_lo) * f + 2 * margin * Wp)
    ox, oy = Wp * margin - sx_lo * f, Wp * margin - sy_lo * f
    d_near, d_far = min(dep.min(), bd.min()) * .98, max(dep.max(), bd.max()) * 1.01
    q = .45 / (f * (zc - zf) / d_near)
    K = int(np.ceil(np.log(d_far / d_near) / np.log1p(q)))
    depths = d_near * (1 + q) ** np.arange(K)
    cols = (np.arange(Wp) + .5 - ox) / f
    haze = view.get("haze", .2)
    ytop = np.empty((K, Wp), np.float32)
    FI = np.empty((K, Wp), np.float32)
    FJ = np.empty((K, Wp), np.float32)
    CODE = np.empty((K, Wp), np.uint8)                      # 0 terrain, 1 outside (white), 2..5 walls W E S N
    prev_in = np.zeros(Wp, bool)
    prev_x = prev_y = None
    for k0 in range(0, K, 256):
        kk = np.arange(k0, min(K, k0 + 256))
        dd = depths[kk][:, None]
        px = C[0] + dd * (fwd[0] + cols[None, :] * right[0])
        py = C[1] + dd * (fwd[1] + cols[None, :] * right[1])
        fi, fj = (terr.ys[0] - py) / terr.dx, (px - terr.xs[0]) / terr.dx
        zz = map_coordinates(ze, [fi, fj], order=1, mode="nearest")
        ins = (px >= rx0) & (px <= rx1) & (py >= ry0) & (py <= ry1)
        yt = np.where(ins, (zc - zz) / dd * f + oy, (zc - zf) / dd * f + oy)
        code = np.where(ins, 0, 1).astype(np.uint8)
        for r in range(len(kk)):
            first = ins[r] & ~prev_in
            if first.any() and prev_x is not None:
                for cval, m in ((2, prev_x < rx0), (3, prev_x > rx1), (4, prev_y < ry0), (5, prev_y > ry1)):
                    sel = first & m
                    code[r][sel] = cval
                    first = first & ~m
            prev_in, prev_x, prev_y = ins[r], px[r], py[r]
        ytop[kk], FI[kk], FJ[kk], CODE[kk] = yt, fi, fj, code
    ymin = np.minimum.accumulate(ytop, axis=0)
    del ytop
    rows = np.arange(Hp) + .5
    KS = np.full((Hp, Wp), -1, np.int32)
    for c in range(Wp):
        kstar = np.searchsorted(-ymin[:, c], -rows, side="left")
        KS[:, c] = np.where(kstar < K, kstar, -1)
    del ymin
    hit = KS >= 0
    rr, cc = np.nonzero(hit)
    kh = KS[rr, cc]
    code = CODE[kh, cc]
    fi, fj = FI[kh, cc].astype(np.float64), FJ[kh, cc].astype(np.float64)
    hz = haze * (depths[kh] - d_near) / (d_far - d_near)
    dpx = np.full((Hp, Wp), np.inf, np.float32)
    dpx[rr, cc] = depths[kh]
    del FI, FJ, CODE
    g = Geometry()
    g.Hp, g.Wp, g.ss, g.width = Hp, Wp, ss, width
    g.dpx = dpx
    flat = rr * Wp + cc
    ter = code == 0
    g.ter_pix = flat[ter]
    g.hz = hz[ter].astype(np.float32)[:, None]
    walls = {2: Ob.WALL_W, 3: Ob.WALL_E, 4: Ob.WALL_S, 5: Ob.WALL_N}
    const_col = np.ones((len(code), 3), np.float32)
    for cval, colr in walls.items():
        m = code == cval
        const_col[m] = np.array(to_rgb(colr))[None, :] * (1 - hz[m, None]) + hz[m, None]
    g.const_pix, g.const_col = flat[~ter], const_col[~ter]
    ny, nx = terr.z.shape
    fi, fj = fi[ter], fj[ter]
    i0, j0 = np.floor(fi), np.floor(fj)
    wi, wj = fi - i0, fj - j0
    i0, j0 = i0.astype(np.int64), j0.astype(np.int64)
    ia, ib = np.clip(i0, 0, ny - 1), np.clip(i0 + 1, 0, ny - 1)
    ja, jb = np.clip(j0, 0, nx - 1), np.clip(j0 + 1, 0, nx - 1)
    corners = np.stack([ia * nx + ja, ia * nx + jb, ib * nx + ja, ib * nx + jb], 1)
    wts = np.stack([(1 - wi) * (1 - wj), (1 - wi) * wj, wi * (1 - wj), wi * wj], 1)
    used, inv = np.unique(corners, return_inverse=True)
    g.corners = inv.reshape(corners.shape).astype(np.int32)
    g.wts = wts.astype(np.float32)
    g.A = A.ravel()[used].astype(np.float32)[:, None]
    g.B = B.reshape(-1, 3)[used].astype(np.float32)
    XXu, YYu = XX.ravel()[used], YY.ravel()[used]
    gi, gj = G2.frac(np.clip(XXu, X0 + 1e-6, X1 - 1e-6), np.clip(YYu, Y0 + 1e-6, Y1 - 1e-6))
    gny, gnx = G2.shape
    i0, j0 = np.floor(gi), np.floor(gj)
    wi, wj = gi - i0, gj - j0
    i0, j0 = i0.astype(np.int64), j0.astype(np.int64)
    ia, ib = np.clip(i0, 0, gny - 1), np.clip(i0 + 1, 0, gny - 1)
    ja, jb = np.clip(j0, 0, gnx - 1), np.clip(j0 + 1, 0, gnx - 1)
    g.g_idx = np.stack([ia * gnx + ja, ia * gnx + jb, ib * gnx + ja, ib * gnx + jb], 1)
    g.g_w = np.stack([(1 - wi) * (1 - wj), (1 - wi) * wj, wi * (1 - wj), wi * wj], 1)
    g.cam = dict(C=C, zc=zc, fwd=fwd, right=right, f=f, ox=ox, oy=oy, ss=ss, ve=ve, zf=zf, K=K, q=q, proj=proj,
                 region=region, terr=terr, Hp=Hp, Wp=Wp)
    g.stats = dict(K=K, Hp=Hp, Wp=Wp, texels_used=int(len(used)), terrain_px=int(ter.sum()),
                   seconds=round(time.time() - t0, 1))
    return g


def recolour_ss(g, field, scale=None):
    """The 333 m field -> the supersampled terrain image (float32, Hp x Wp x 3), before downsampling."""
    scale = scale or SCALE
    tv = (field.ravel()[g.g_idx] * g.g_w).sum(1)
    tex = np.clip(g.A * scale.rgb(tv).astype(np.float32) + g.B, 0, 1)
    c = (tex[g.corners[:, 0]] * g.wts[:, 0:1] + tex[g.corners[:, 1]] * g.wts[:, 1:2]
         + tex[g.corners[:, 2]] * g.wts[:, 2:3] + tex[g.corners[:, 3]] * g.wts[:, 3:4])
    c = c * (1 - g.hz) + g.hz
    img = np.ones((g.Hp * g.Wp, 3), np.float32)
    img[g.ter_pix] = c
    img[g.const_pix] = g.const_col
    return img.reshape(g.Hp, g.Wp, 3)


def anim_fabric(terr):
    """make_anim.anim_fabric(): make_obliques.fabric() without the OSM ways tagged building=no (site outlines)."""
    shared = Ob.fabric(terr, False)
    streets = [c for c, col, op in shared if op == .26]
    assert len(streets) == 1
    if FABRIC_CACHE.exists():
        b = np.load(FABRIC_CACHE)["buildings"]
    else:
        L = Ob.osm_layers()
        polys = [g for t, g in L["buildings"] if t.get("building") != "no"]
        b = Ob.raster(terr, polys=polys, ss=4).astype(np.float32)
        np.savez_compressed(FABRIC_CACHE, buildings=b)
    assert b.shape == terr.z.shape
    return [(streets[0], INK, .26), (b, INK, .45)]


# ---------------------------------------------------------------------------------------------- particles
def wind_map_at(t, x, y):
    """Map-frame wind (m/s) at map points (km), bilinear in space between 333 m cell centres, linear in time."""
    k = min(int(np.floor(t)), 59)
    a = t - k
    fi, fj = G2.frac(x, y)
    out = []
    for F in (UM, VM):
        f0 = map_coordinates(F[k], [fi, fj], order=1, mode="nearest")
        f1 = map_coordinates(F[k + 1], [fi, fj], order=1, mode="nearest")
        out.append((1 - a) * f0 + a * f1)
    return out


def px_per_km(cam):
    """Screen px (1x) per km of ground at the block centre, along the screen's horizontal."""
    rx0, rx1, ry0, ry1 = cam["region"]
    xc, yc = (rx0 + rx1) / 2, (ry0 + ry1) / 2
    r = cam["right"]
    zc = Ob.surface_z(cam, xc, yc)[0]
    u0, v0, _ = Ob.to_screen(cam, xc - r[0] / 2, yc - r[1] / 2, zc)
    u1, v1, _ = Ob.to_screen(cam, xc + r[0] / 2, yc + r[1] / 2, zc)
    return float(np.hypot(u1[0] - u0[0], v1[0] - v0[0]) / cam["ss"])


def simulate(region, n, dt_flow, times, seed=11):
    """Particles: uniform random seeds in the block, RK2 (midpoint) through the time-interpolated map-frame 10 m wind,
    dt_flow seconds of flow per video frame. A particle lives LIFE frames (random), then is reborn at a random spot;
    it is also reborn when it leaves the block. Returns positions (F, n, 2) km, generation ids (F, n) and opacity
    (F, n). A warm-up of TRAIL + 40 frames at the first time is run first, so the first frame already has trails."""
    rx0, rx1, ry0, ry1 = region
    rng = np.random.default_rng(seed)

    def spawn(m):
        return rng.uniform(rx0, rx1, m), rng.uniform(ry0, ry1, m)

    x, y = spawn(n)
    life = rng.integers(LIFE[0], LIFE[1] + 1, n)
    age = rng.integers(0, LIFE[0], n)
    gen = np.arange(n, dtype=np.int64)
    next_gen = n
    warm = TRAIL + 40
    seq = [times[0]] * warm + list(times)
    P = np.empty((len(times), n, 2), np.float32)
    G = np.empty((len(times), n), np.int64)
    A = np.empty((len(times), n), np.float32)
    for j, t in enumerate(seq):
        u1, v1 = wind_map_at(t, x, y)
        xm, ym = x + u1 * dt_flow / 2e3, y + v1 * dt_flow / 2e3
        u2, v2 = wind_map_at(t, xm, ym)
        x, y = x + u2 * dt_flow / 1e3, y + v2 * dt_flow / 1e3
        age += 1
        dead = (age >= life) | (x <= rx0) | (x >= rx1) | (y <= ry0) | (y >= ry1)
        m = int(dead.sum())
        if m:
            x[dead], y[dead] = spawn(m)
            age[dead] = 0
            life[dead] = rng.integers(LIFE[0], LIFE[1] + 1, m)
            gen[dead] = np.arange(next_gen, next_gen + m)
            next_gen += m
        if j >= warm:
            jj = j - warm
            sp = np.hypot(*wind_map_at(t, x, y))
            fade = np.minimum(1.0, np.minimum((age + 1) / FADE, (life - age) / FADE))
            calm = np.clip((sp - CALM[0]) / (CALM[1] - CALM[0]), 0, 1)
            P[jj, :, 0], P[jj, :, 1], G[jj], A[jj] = x, y, gen, fade * calm
    return P, G, A


_RIDE = {}


def ride_height(terr):
    """The surface the particles ride on: the 30 m DEM smoothed with sigma RIDE_SIGMA_M, but never below the DEM
    itself (so a particle crosses gullies on a smooth path instead of zigzagging into each one, and still clears every
    crest). Metres."""
    if "z" not in _RIDE:
        _RIDE["z"] = np.maximum(M.gaussian_filter(terr.z, RIDE_SIGMA_M / 1e3 / terr.dx), terr.z)
    return _RIDE["z"]


def project_particles(g, P):
    """Screen positions (supersampled px) of every particle at every frame, and whether it is the visible surface
    there (make_obliques.visible: hidden behind nearer ridges)."""
    cam = g.cam
    F, n, _ = P.shape
    x, y = P[..., 0].ravel().astype(float), P[..., 1].ravel().astype(float)
    t = cam["terr"]
    z = (t.sample(ride_height(t), x, y) + LIFT_M) / 1e3 * cam["ve"]
    u, v, dep = Ob.to_screen(cam, x, y, z)
    vis = Ob.visible(cam, g.dpx, u, v, dep)
    return u.reshape(F, n).astype(np.float32), v.reshape(F, n).astype(np.float32), vis.reshape(F, n)


def draw_particles(img_ss, U, V, VIS, G, A, j, width_px):
    """Trails of the last TRAIL frames, oldest first, as white lines whose opacity tapers toward the tail, over a
    faint dark edge (HALO) so they also show on pale, calm ground; segments with a hidden end, or across a rebirth,
    are skipped. Drawn into the supersampled image (anti-aliased by the
    Lanczos downsample)."""
    Hp, Wp = img_ss.shape[:2]
    mask = Image.new("L", (Wp, Hp), 0)
    dr = ImageDraw.Draw(mask)
    shadow = Image.new("L", (Wp, Hp), 0)
    ds = ImageDraw.Draw(shadow)
    a_now = A[j]
    for k in range(TRAIL - 1, -1, -1):                 # segment from frame j-k-1 to j-k
        j0, j1 = j - k - 1, j - k
        if j0 < 0:
            continue
        ok = VIS[j0] & VIS[j1] & (G[j0] == G[j]) & (G[j1] == G[j]) & (a_now > .02)
        taper = .92 * (1 - k / TRAIL) ** 1.3
        al = np.clip(np.rint(255 * a_now * taper), 0, 255).astype(int)
        idx = np.flatnonzero(ok & (al > 3))
        u0, v0, u1, v1 = U[j0, idx], V[j0, idx], U[j1, idx], V[j1, idx]
        for p, a in enumerate(al[idx]):
            seg = [(float(u0[p]), float(v0[p])), (float(u1[p]), float(v1[p]))]
            ds.line(seg, fill=int(a * HALO[0]), width=width_px + HALO[1])
            dr.line(seg, fill=int(a), width=width_px)
    sh = np.asarray(shadow, np.float32)[..., None] / 255.0
    img_ss = img_ss * (1 - sh) + np.array(to_rgb(INK), np.float32) * sh
    m = np.asarray(mask, np.float32)[..., None] / 255.0
    return img_ss * (1 - m) + np.array(PART_RGB, np.float32) / 255.0 * m


def downsample(img_ss, ss):
    H2, W2 = img_ss.shape[:2]
    im = Image.fromarray((np.clip(img_ss, 0, 1) * 255).astype(np.uint8)).resize((W2 // ss, H2 // ss),
                                                                                Image.LANCZOS)   # as Ob.downsample
    return np.asarray(im).astype(np.float32)


# ---------------------------------------------------------------------------------------------- overlay (once)
KEY_NOTE = "streaks follow the 10 m wind · one scale all night · times MST · heights ×2"


def key_band(fig, top_in, vec):
    bh = KEY_BH
    kax = inch_axes(fig, 0, top_in - bh, W_IN - 1.25, bh)
    ky = bh - .5
    M.key_bar(kax, SCALE, KEY_X, ky, KEY_LEN, .15, 1.0, False, base=np.array(to_rgb(LAND_HI)),
              saturate_hi=SCALE_INFO["cells_above"] > 0)
    kax.text(KEY_X - .12, ky + .075, "mph", ha="right", va="center", color=INK2, fontproperties=mm.font(13.8))
    nax = inch_axes(fig, W_IN - 1.15, top_in - bh, 1.15, bh)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, bh / 2 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .12), by0 - vec[1] * (L + .12), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    # the note: right-aligned to the key's right end, under the ticks
    kax.text(KEY_X + KEY_LEN + .15 * .9, ky - .36, KEY_NOTE, ha="right", va="top", color=INK2,
             fontproperties=mm.font(12.0))
    return kax


class Layout:
    pass


def clock_slots(x_in):
    fp = mm.font(CLOCK_PT, "SemiBold")
    from matplotlib.textpath import TextPath
    adv = max(TextPath((0, 0), d, prop=fp).get_extents().width for d in "0123456789") / 72 * 1.12
    colon = TextPath((0, 0), ":", prop=fp).get_extents().width / 72 + .07
    xs = dict(h1=x_in + adv / 2, h2=x_in + adv * 1.5, colon=x_in + 2 * adv + colon / 2,
              m1=x_in + 2 * adv + colon + adv / 2, m2=x_in + 2 * adv + colon + adv * 1.5)
    xs["tail"] = x_in + 2 * adv + colon + 2 * adv + .09
    return fp, xs


def draw_clock(cax, parts, xs, fp, y_in):
    hr, mi, ap, day = parts
    hh = hr.rjust(2)
    arts = []
    for key, ch in (("h1", hh[0]), ("h2", hh[1]), ("colon", ":"), ("m1", mi[0]), ("m2", mi[1])):
        if ch.strip():
            arts.append(cax.text(xs[key], y_in, ch, ha="center", va="baseline", color=INK, fontproperties=fp))
    arts.append(cax.text(xs["tail"], y_in, f"{ap} {day}", ha="left", va="baseline", color=INK, fontproperties=fp))
    return arts


def build_layout(g, dpi, cfg):
    width = int(round(W_IN * dpi))
    assert width == g.width, (width, g.width)
    Hi, Wi = g.Hp // g.ss, g.Wp // g.ss
    vec = Ob.north_vector(g.cam)
    band_px = int(round((TOP_IN + KEY_BH + .1) * dpi))
    Htot = band_px + Hi
    H = (Htot + 1e-6) / dpi
    fig = plt.figure(figsize=(W_IN, H), dpi=dpi)
    fig.patch.set_alpha(0)
    key_band(fig, H - TOP_IN, vec)
    ax = inch_axes(fig, 0, 0, W_IN, Hi / dpi)
    ax.set_xlim(0, Wi)
    ax.set_ylim(Hi, 0)
    cax = inch_axes(fig, 0, 0, W_IN, H)
    fp, xs = clock_slots(CLOCK_X_IN)
    clock_y = H - TOP_IN - KEY_BH - .1 - .62
    clock_arts = draw_clock(cax, ("12", "45", "pm", "Sun"), xs, fp, clock_y)
    vinfo = Ob.draw_vectors(ax, g.cam, g.dpx, close=False)
    fig.canvas.draw()
    rnd = fig.canvas.get_renderer()
    shown, hidden, missed = Ob.draw_places(ax, g.cam, g.dpx, Ob.place_points(cfg["labels"]),
                                           extra_labels=[t.get_window_extent(rnd) for t in clock_arts])
    sb = Ob.scale_bar_3d(ax, g.cam, cfg["bar_km"])
    qa = M.fs.text_gate(fig)
    fig.canvas.draw()
    for t in clock_arts:
        t.remove()
    fig.canvas.draw()
    static = np.asarray(fig.canvas.buffer_rgba()).copy()
    assert static.shape[:2] == (Htot, width), (static.shape, Htot, width)
    plt.close(fig)
    lay = Layout()
    lay.dpi, lay.H, lay.Htot, lay.width, lay.band_px, lay.Hi, lay.Wi = dpi, H, Htot, width, band_px, Hi, Wi
    lay.static, lay.clock_y, lay.xs = static, clock_y, xs
    lay.info = dict(shown=shown, hidden=hidden, missed=missed, vectors=vinfo, scale_bar=sb, text_gate=qa,
                    north_screen_vector=[round(float(v), 3) for v in vec])
    return lay


def clock_layer(lay, parts):
    fig = plt.figure(figsize=(W_IN, lay.H), dpi=lay.dpi)
    fig.patch.set_alpha(0)
    cax = inch_axes(fig, 0, 0, W_IN, lay.H)
    fp, _ = clock_slots(0.0)
    draw_clock(cax, parts, lay.xs, fp, lay.clock_y)
    fig.canvas.draw()
    rgba = np.asarray(fig.canvas.buffer_rgba()).copy()
    plt.close(fig)
    return rgba


def over(base, rgba):
    a = rgba[..., 3:4].astype(np.float32) / 255.0
    return base * (1 - a) + rgba[..., :3].astype(np.float32) * a


def compose(lay, terrain, clock_rgba):
    canvas = np.full((lay.Htot, lay.width, 3), 255.0, np.float32)
    canvas[lay.band_px:lay.band_px + lay.Hi, :lay.Wi] = terrain
    canvas = over(canvas, lay.static)
    canvas = over(canvas, clock_rgba)
    return np.clip(np.rint(canvas), 0, 255).astype(np.uint8)


def crop_rows(img, dpi):
    rows = np.where((img < 250).any(axis=2).any(axis=1))[0]
    pad = int(.08 * dpi)
    top, bot = max(rows[0] - pad, 0), min(rows[-1] + pad + 1, img.shape[0])
    if (bot - top) % 2:
        bot = bot + 1 if bot < img.shape[0] else bot
        top = top - 1 if (bot - top) % 2 else top
    return top, bot


# ---------------------------------------------------------------------------------------------- bottom strip
SER_MAX = SPD.reshape(61, -1).max(1)
SER_MED = np.median(SPD.reshape(61, -1), axis=1)
MAX_COL, MED_COL = INK, "#8a877f"


class Strip:
    pass


def build_strip(width):
    """The strip under the scene, drawn once at 2x: domain median and maximum 10 m speed at each 15-min output,
    lines joining them; per frame only the cursor and two dots are added."""
    dpi = width / W_IN * 2
    fig = plt.figure(figsize=(W_IN, STRIP_IN), dpi=dpi)
    fig.patch.set_facecolor("white")
    x0, w, bot, top = .86, 9.55, .3, .1
    ax = fig.add_axes([x0 / W_IN, bot / STRIP_IN, w / W_IN, (STRIP_IN - bot - top) / STRIP_IN])
    ax.set_xlim(0, 15)
    ax.set_ylim(0, 56)
    for sp in ax.spines.values():
        sp.set_visible(False)
    ax.tick_params(length=0)
    ax.set_xticks([])
    ax.set_yticks([])
    ax.patch.set_alpha(0)
    fp_t = mm.font(12.0)
    for yv in (0, 20, 40):
        ax.axhline(yv, color="#eceae5", lw=.8, zorder=1)
        ax.text(-.08 / w * 15, yv, f"{yv} mph" if yv == 40 else f"{yv}", ha="right", va="center", color=INK2,
                fontproperties=fp_t)
    for xv, lab in ((1, "6 pm"), (4, "9 pm"), (7, "12 am"), (10, "3 am"), (13, "6 am")):
        ax.text(xv, -.1, lab, transform=ax.get_xaxis_transform(), ha="center", va="top", color=INK2,
                fontproperties=fp_t)
    xs = np.arange(61) / 4.0
    ax.plot(xs, SER_MAX, color=MAX_COL, lw=1.6, zorder=3, solid_capstyle="round")
    ax.plot(xs, SER_MED, color=MED_COL, lw=1.6, zorder=3, solid_capstyle="round")
    ym, yd = float(SER_MAX[-1]), float(SER_MED[-1])       # end labels, nudged apart to >= 17 mph (about 0.2 in)
    if ym - yd < 17:
        mid = (ym + yd) / 2
        ym, yd = mid + 8.5, mid - 8.5
    ax.text(15.12, ym, "domain max", ha="left", va="center", color=MAX_COL, fontproperties=fp_t)
    ax.text(15.12, yd, "domain median", ha="left", va="center", color=MED_COL, fontproperties=fp_t)
    qa = M.fs.text_gate(fig)
    fig.canvas.draw()
    rgb = np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()
    st = Strip()
    st.rgb, st.trans, st.H2 = rgb, ax.transData.frozen(), rgb.shape[0]
    st.qa, st.dpi2 = qa, dpi
    plt.close(fig)
    return st


def series_at(arr, t):
    k = min(int(np.floor(t)), 59)
    a = t - k
    return (1 - a) * arr[k] + a * arr[k + 1]


def strip_frame(st, t):
    im = Image.fromarray(st.rgb.copy())
    dr = ImageDraw.Draw(im)
    s = st.dpi2 / 200
    xh = t / 4.0
    (cx, cy0), (_, cy1) = st.trans.transform([(xh, 0), (xh, 56)])
    dr.line([(cx, st.H2 - cy0), (cx, st.H2 - cy1)], fill=(150, 149, 144), width=max(2, int(round(2.4 * s))))
    for arr, col in ((SER_MAX, MAX_COL), (SER_MED, MED_COL)):
        px, py = st.trans.transform([(xh, series_at(arr, t))])[0]
        py = st.H2 - py
        r = 6.5 * s
        rgbc = tuple(int(round(c * 255)) for c in to_rgb(col))
        dr.ellipse([px - r - 2 * s, py - r - 2 * s, px + r + 2 * s, py + r + 2 * s], fill=(255, 255, 255))
        dr.ellipse([px - r, py - r, px + r, py + r], fill=rgbc)
    w, h = im.size
    return np.asarray(im.resize((w // 2, h // 2), Image.LANCZOS)).astype(np.uint8)


# ---------------------------------------------------------------------------------------------- setup per camera
_SETUP = {}


def view_of(tag):
    v = dict(Ob.VIEWS[CAMS[tag]["view"]])
    v["region"] = v.get("region", (X0, X1, Y0, Y1))
    return v


def setup(tag, width):
    key = (tag, width)
    if key not in _SETUP:
        cfg = CAMS[tag]
        terr = Ob.wide_terrain()
        layers = anim_fabric(terr)
        view = view_of(tag)
        g = geometry(terr, view, layers, SS, width)
        lay = build_layout(g, width / W_IN, cfg)
        _SETUP[key] = (g, lay, view)
    return _SETUP[key]


_SIM = {}


def particles(tag):
    """Simulated once per camera (positions in map km, independent of the output size)."""
    if tag not in _SIM:
        cfg = CAMS[tag]
        g, lay, view = setup(tag, 1920)
        ppk = px_per_km(g.cam)
        dt_flow = float(np.round(cfg["px_per_frame"] / (ppk * 10.0 / 1e3), 1))   # s of flow per frame
        times = [j / SUB for j in range(60 * SUB + 1)]
        t0 = time.time()
        P, Gn, A = simulate(view["region"], cfg["n"], dt_flow, times)
        _SIM[tag] = dict(P=P, G=Gn, A=A, dt_flow=dt_flow, px_per_km_1920=round(ppk, 2), times=times,
                         sim_s=round(time.time() - t0, 1))
    return _SIM[tag]


def width_px(width):
    return max(2, int(round(4.0 * width / 1920)))


def render_frame(tag, width, j, clocks, crop, strip, proj):
    g, lay, _ = setup(tag, width)
    sim = particles(tag)
    t = sim["times"][j]
    img_ss = recolour_ss(g, spd_at(t))
    U, V, VIS = proj
    img_ss = draw_particles(img_ss, U, V, VIS, sim["G"], sim["A"], j, width_px(width))
    terrain = downsample(img_ss, g.ss)
    img = compose(lay, terrain, clocks[clock_parts(t)])[crop[0]:crop[1]]
    parts = [img]
    if strip is not None:
        parts.append(strip_frame(strip, t))
    out = np.vstack(parts)
    if out.shape[0] % 2:
        out = np.vstack([out, np.full((1, out.shape[1], 3), 255, np.uint8)])
    return out


# ---------------------------------------------------------------------------------------------- jobs: animation
def archive(png, rnd):
    PREV.mkdir(parents=True, exist_ok=True)
    if png.exists():
        r = max(rnd - 1, 1)
        while (PREV / f"{png.stem}_r{r}{png.suffix}").exists():
            r += 1
        shutil.move(str(png), PREV / f"{png.stem}_r{r}{png.suffix}")


def keyframes(tags, rnd, strict, with_strip=True):
    width = 2400
    out = {}
    for tag in tags:
        t0 = time.time()
        g, lay, view = setup(tag, width)
        sim = particles(tag)
        t_setup = time.time() - t0
        proj = project_particles(g, sim["P"])
        strip = build_strip(width) if with_strip else None
        info = dict(camera=tag, view=view, geometry=g.stats, layout=lay.info, setup_s=round(t_setup, 1),
                    dt_flow_s=sim["dt_flow"], px_per_km_1920=sim["px_per_km_1920"], particles=CAMS[tag]["n"],
                    sim_s=sim["sim_s"], strip_text_gate=strip.qa if strip else None)
        crop = None
        for kname, (hh, mi) in KEYTIMES.items():
            i = next(k for k, tt in enumerate(T2UTC) if (tt.hour, tt.minute) == (hh, mi))
            j = i * SUB
            t1 = time.time()
            clocks = {clock_parts(float(i)): clock_layer(lay, clock_parts(float(i)))}
            if crop is None:
                probe = compose(lay, downsample(recolour_ss(g, spd_at(float(i))), g.ss), clocks[clock_parts(float(i))])
                crop = crop_rows(probe, lay.dpi)
            img = render_frame(tag, width, j, clocks, crop, strip, proj)
            dt = time.time() - t1
            png = OUT / f"{stem(tag)}_key_{kname}.png"
            archive(png, rnd)
            Image.fromarray(img).save(png)
            f = SPD[i]
            info[kname] = dict(frame_output=i, video_frame=j, mst=M.mst(T2UTC[i]), px=[img.shape[1], img.shape[0]],
                              frame_s=round(dt, 2), visible_particles=int((proj[2][j] & (sim["A"][j] > .02)).sum()),
                              median_mph=round(float(np.median(f)), 2), max_mph=round(float(f.max()), 2))
            print(tag, kname, json.dumps(info[kname]), flush=True)
        if strict:
            assert lay.info["text_gate"]["text_artists"] > 0
        out[tag] = info
    qf = OUT / f"wind{SUFFIX}_qa_round{rnd}.json"
    old = json.loads(qf.read_text()) if qf.exists() else {}
    old.update(json.loads(json.dumps(out, default=str)))
    qf.write_text(json.dumps(old, indent=1, default=str, ensure_ascii=False) + "\n")
    return out


def verify():
    """Recolouring with the copied geometry must reproduce make_obliques.render() (same field, scale and drape)."""
    res = {}
    for tag in CAMS:
        width = 1200
        terr = Ob.wide_terrain()
        layers = anim_fabric(terr)
        view = view_of(tag)
        t0 = time.time()
        g = geometry(terr, view, layers, SS, width)
        tg = time.time() - t0
        f = SPD[56]
        mine = downsample(recolour_ss(g, f), SS).astype(np.uint8)
        img, dpx, cam = Ob.render(terr, SCALE.rgb(Ob.field_on(terr, f)), view, layers=layers, ss=SS, width=width)
        ref = Ob.downsample(img, SS)
        d = np.abs(mine.astype(int) - ref.astype(int))
        res[tag] = dict(width=width, geometry_s=round(tg, 1), max_abs_diff=int(d.max()),
                        mean_abs_diff=round(float(d.mean()), 4), px_diff_gt1=int((d.max(2) > 1).sum()),
                        coverage_equal=bool(np.array_equal(np.isfinite(dpx), np.isfinite(g.dpx))))
        print(tag, json.dumps(res[tag]), flush=True)
    upd({"verify_recolour": res})
    return res


_W = {}


def _work(js):
    tag, width, clocks, crop, strip, proj, outdir = _W["args"]
    done = []
    for j in js:
        t0 = time.time()
        img = render_frame(tag, width, j, clocks, crop, strip, proj)
        Image.fromarray(img).save(outdir / f"{j:05d}.png", compress_level=3)
        done.append(time.time() - t0)
    return done


def frames(tag, workers):
    assert workers <= 12, "the machine is shared: at most 12 workers"
    width = 1920
    t0 = time.time()
    g, lay, view = setup(tag, width)
    sim = particles(tag)
    proj = project_particles(g, sim["P"])
    strip = build_strip(width)
    t_setup = time.time() - t0
    times = sim["times"]
    keys = sorted({clock_parts(t) for t in times})
    clocks = {k: clock_layer(lay, k) for k in keys}
    probe = compose(lay, downsample(recolour_ss(g, spd_at(0.0)), g.ss), clocks[clock_parts(0.0)])
    crop = crop_rows(probe, lay.dpi)
    t0 = time.time()
    for j in (0, 244, 448):
        render_frame(tag, width, j, clocks, crop, strip, proj)
    t_frame = (time.time() - t0) / 3
    fr = FRAMES_ROOT / f"{tag}{SUFFIX}"
    if fr.exists():
        shutil.rmtree(fr)
    fr.mkdir(parents=True)
    _W["args"] = (tag, width, clocks, crop, strip, proj, fr)
    import multiprocessing as mp
    chunks = [list(range(w, len(times), workers)) for w in range(workers)]
    t0 = time.time()
    with mp.get_context("fork").Pool(workers) as pool:
        per = pool.map(_work, chunks)
    t_all = time.time() - t0
    per = [x for p in per for x in p]
    sz = sum(p.stat().st_size for p in fr.glob("*.png"))
    first = np.asarray(Image.open(fr / "00000.png"))
    info = dict(camera=tag, sub=SUB, frames=len(times), fps=FPS, workers=workers, width=width,
                frame_px=[int(first.shape[1]), int(first.shape[0])], crop_rows=list(map(int, crop)),
                setup_s=round(t_setup, 1), single_frame_s=round(t_frame, 2),
                worker_frame_s_mean=round(float(np.mean(per)), 2), parallel_wall_s=round(t_all, 1),
                frames_mb=round(sz / 1e6, 1), particles=CAMS[tag]["n"], dt_flow_s=sim["dt_flow"],
                px_per_km_1920=sim["px_per_km_1920"], sim_s=sim["sim_s"], geometry=g.stats, layout=lay.info,
                strip_text_gate=strip.qa, scale=SCALE_INFO)
    (OUT / f"{stem(tag)}_frames_info.json").write_text(json.dumps(info, indent=1, default=str,
                                                                ensure_ascii=False) + "\n")
    print(json.dumps({k: v for k, v in info.items() if k not in ("layout", "geometry")}, default=str), flush=True)
    return info


def ffmpeg():
    return subprocess.run([str(VIDEO_PY), "-I", "-c", "import imageio_ffmpeg as i; print(i.get_ffmpeg_exe())"],
                          check=True, capture_output=True, text=True).stdout.strip()


def encode(tag, poster_t):
    ff = ffmpeg()
    info = json.loads((OUT / f"{stem(tag)}_frames_info.json").read_text())
    fr = FRAMES_ROOT / f"{tag}{SUFFIX}"
    n = len(list(fr.glob("*.png")))
    assert n == info["frames"], (n, info["frames"])
    pad = f"tpad=start_mode=clone:start_duration={HOLD_S}:stop_mode=clone:stop_duration={HOLD_S}"
    res = {}
    for name, vf, crf in ((f"{stem(tag)}", pad, 18), (f"{stem(tag)}_web", pad + ",scale=1280:-2:flags=lanczos", WEB_CRF)):
        out = OUT / f"{name}.mp4"
        archive(out, 2)
        t0 = time.time()
        subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(fr / "%05d.png"),
                        "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf), "-preset", "slow",
                        "-profile:v", "high", "-movflags", "+faststart", "-an", str(out)], check=True)
        probe = subprocess.run([ff, "-i", str(out)], capture_output=True, text=True).stderr
        line = next(ln for ln in probe.splitlines() if "Video:" in ln)
        dur = next(ln for ln in probe.splitlines() if "Duration:" in ln)
        res[name] = dict(file=str(out), mb=round(out.stat().st_size / 1e6, 2), encode_s=round(time.time() - t0, 1),
                         stream=line.strip(), duration=dur.strip())
    j = int(round(poster_t * SUB))
    src = fr / f"{j:05d}.png"
    poster = OUT / f"{stem(tag)}_poster.png"
    archive(poster, 2)
    shutil.copy(src, poster)
    im = Image.open(src).convert("RGB")
    web = im.resize((1280, int(round(im.height * 1280 / im.width / 2) * 2)), Image.LANCZOS)
    web.save(OUT / f"{stem(tag)}_poster_web.jpg", quality=86, optimize=True, progressive=True, subsampling=0)
    res.update(poster=str(poster), poster_frame=j, poster_clock=" ".join(clock_parts(poster_t)),
               seconds=round((info["frames"] + 2 * HOLD_S * FPS) / FPS, 2))
    (OUT / f"{stem(tag)}_encode_info.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1), flush=True)
    return res


def check(tag):
    ff = ffmpeg()
    fr = FRAMES_ROOT / f"{tag}{SUFFIX}"
    chk = OUT / "check"
    chk.mkdir(exist_ok=True)
    out = {}
    for lab, t in (("start_hold", None), ("6pm", 4.0), ("9pm", 16.0), ("1am", 32.0), ("4am", 44.0), ("7am", 56.0),
                   ("8am_end", 60.0)):
        if t is None:
            vid_frame, src = 10, 0
        else:
            src = int(round(t * SUB))
            vid_frame = src + int(HOLD_S * FPS)
        png = chk / f"{stem(tag)}_mp4_{lab}.png"
        subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(OUT / f"{stem(tag)}.mp4"), "-vf",
                        f"select=eq(n\\,{vid_frame})", "-vframes", "1", str(png)], check=True)
        a = np.asarray(Image.open(png).convert("RGB")).astype(int)
        b = np.asarray(Image.open(fr / f"{src:05d}.png").convert("RGB")).astype(int)
        # the neighbouring source frames must match worse (frame order and hold length are right)
        nb = [np.abs(a - np.asarray(Image.open(fr / f"{s:05d}.png").convert("RGB")).astype(int)).mean()
              for s in (src - 1, src + 1) if (fr / f"{s:05d}.png").exists()]
        out[lab] = dict(video_frame=vid_frame, source_frame=src, shape=list(a.shape),
                        mean_abs_diff=round(float(np.abs(a - b).mean()), 2),
                        p99_abs_diff=float(np.percentile(np.abs(a - b), 99)),
                        neighbours_mean_abs_diff=[round(float(x), 2) for x in nb])
    (OUT / f"{stem(tag)}_check_info.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    return out


# ---------------------------------------------------------------------------------------------- numbers
def upd(d):
    old = json.loads(NUMBERS.read_text()) if NUMBERS.exists() else {}
    old.update(json.loads(json.dumps(d, default=str)))
    NUMBERS.parent.mkdir(parents=True, exist_ok=True)
    NUMBERS.write_text(json.dumps(old, indent=1, ensure_ascii=False) + "\n")


def cell_info(i, j):
    return M.cell(i, j)


def notes():
    """The quoted facts, recomputed: the night table, WSPD10MAX behaviour and peak, calm cells and cold blocks."""
    out = {"run": "pilot/overnight/t1-bref (bit-identical to pilot/nest_b for U10, V10, WSPD10MAX, T2)"}
    tab = {}
    for i in (4, 28, 56):
        x = SPD[i]
        tab[M.mst(T2UTC[i])] = dict(output=i, median_mph=round(float(np.median(x)), 2),
                                    p90_mph=round(float(np.percentile(x, 90)), 2), max_mph=round(float(x.max()), 2),
                                    max_at=cell_info(*np.unravel_index(x.argmax(), x.shape)),
                                    calm_lt_2mph_pct=round(float(100 * (x < 2).mean()), 2))
    out["night_table"] = tab
    # earth rotation sanity: speed unchanged; map frame vs grid-relative (same projection)
    out["rotation"] = dict(max_speed_change_ms=float(np.abs(np.hypot(UE, VE) - np.hypot(U10, V10)).max()),
                           map_frame_vs_grid_relative_max_ms=round(float(max(np.abs(UM - U10).max(),
                                                                                 np.abs(VM - V10).max())), 5),
                           alpha_deg_range=[round(float(np.degrees(np.arctan2(SA, CA)).min()), 3),
                                            round(float(np.degrees(np.arctan2(SA, CA)).max()), 3)])
    # WSPD10MAX: what it is in this run
    sp1 = SPD[1:]
    w1 = WMAX[1:]
    out["wspd10max"] = dict(
        output0_all_zero=bool((WMAX[0] == 0).all()),
        ge_instantaneous_same_output_frac=round(float((w1 >= sp1 - 1e-3).mean()), 4),
        ge_instantaneous_previous_output_frac=round(float((WMAX[2:] >= SPD[1:-1] - 1e-3).mean()), 4),
        ge_prev_output_minus_1mph_frac=round(float((WMAX[2:] >= SPD[1:-1] - 1.0).mean()), 4),
        decreases_between_outputs_frac=round(float((np.diff(WMAX[1:], axis=0) < -1e-3).mean()), 4),
        median_ratio_to_instantaneous=round(float(np.median(w1 / np.maximum(sp1, .1))), 3),
        domain_max_by_output_mph=[round(float(v), 1) for v in WMAX.reshape(61, -1).max(1)],
        domain_max_instantaneous_by_output_mph=[round(float(v), 1) for v in SPD.reshape(61, -1).max(1)],
        reading=("max of the 10 m wind over the model steps since the previous 15-min output (reset at each "
                 "output; zero at the first output). It is never below the instantaneous speed at its own output, "
                 "and it is not a running maximum (it falls between outputs at about half the cell-steps)."))
    pk = WMAX.max(0)
    i, r, c = np.unravel_index(WMAX.argmax(), WMAX.shape)
    out["peak"] = dict(mph=round(float(WMAX.max()), 2), output=int(i), interval_mst=f"{M.mst(T2UTC[i - 1], day=False)}"
                       f" to {M.mst(T2UTC[i], day=False)}", cell=[int(r), int(c)],
                       hgt_m=round(float(S["HGT"][r, c]), 1), at=cell_info(r, c),
                       inst_speed_same_output_mph=round(float(SPD[i, r, c]), 2))
    late = WMAX[9:].max(0)                                 # from 7 pm on (after the first 2 h of spin-up)
    i2, r2, c2 = np.unravel_index(WMAX[9:].argmax(), WMAX[9:].shape)
    first_hour = (WMAX[1:5].max(0) >= pk - 1e-6)
    out["peak_field"] = dict(min_mph=round(float(pk.min()), 1), median_mph=round(float(np.median(pk)), 1),
                             p99_mph=round(float(np.percentile(pk, 99)), 1), max_mph=round(float(pk.max()), 1),
                             cells_max_in_first_hour_pct=round(float(100 * first_hour.mean()), 1),
                             cells_max_in_first_15min_pct=round(float(100 * (WMAX[1] >= pk - 1e-6).mean()), 1),
                             cells_over_40mph=int((pk > 40).sum()), cells_over_30mph_pct=round(float(100 * (pk > 30).mean()), 1),
                             max_from_7pm_mph=round(float(late.max()), 1),
                             max_from_7pm_at=dict(output=int(i2 + 9), mst=M.mst(T2UTC[i2 + 9]), cell=[int(r2), int(c2)],
                                                  **cell_info(r2, c2)),
                             median_ratio_peak_from_7pm_to_peak=round(float(np.median(late / np.maximum(pk, .1))), 3))
    # calm cells and the cold blocks (T2 about a linear fit on height, cells above 2,500 m: make_anim's measure)
    t2 = M.k_f(D["T2"]).astype(np.float64)
    h = S["HGT"].astype(float)
    m = h > 2500
    A_ = np.c_[h[m], np.ones(m.sum())]
    rows = {}
    for i in range(0, 61, 4):
        res = t2[i][m] - A_ @ np.linalg.lstsq(A_, t2[i][m], rcond=None)[0]
        sp = SPD[i][m]
        calm = sp < 2
        cold = res < -5
        rows[M.mst(T2UTC[i], day=False)] = dict(
            calm_pct_all=round(float(100 * (SPD[i] < 2).mean()), 1), calm_pct_above_2500=round(float(100 * calm.mean()), 1),
            cold_block_pct_above_2500=round(float(100 * cold.mean()), 1),
            resid_sd_f=round(float(res.std()), 2),
            resid_mean_calm_f=round(float(res[calm].mean()), 2) if calm.any() else None,
            resid_mean_not_calm_f=round(float(res[~calm].mean()), 2),
            cold_blocks_that_are_calm_pct=round(float(100 * calm[cold].mean()), 1) if cold.any() else None,
            cold_blocks_under_5mph_pct=round(float(100 * (sp[cold] < 5).mean()), 1) if cold.any() else None,
            median_speed_cold_blocks_mph=round(float(np.median(sp[cold])), 1) if cold.any() else None,
            median_speed_rest_mph=round(float(np.median(sp[~cold])), 1),
            corr_resid_speed=round(float(np.corrcoef(res, sp)[0, 1]), 2))
    out["calm_vs_cold_blocks_above_2500m"] = dict(definition="cold block: 2 m temperature more than 5 F below the "
                                                  "linear height fit of all cells above 2,500 m at that output; "
                                                  "calm: 10 m speed < 2 mph", by_hour=rows, cells=int(m.sum()))
    # the animated box (the h_wind foothills camera): crest speeds, low-ground flow, downslope share on steep cells
    XC, YC = np.meshgrid(M.XC2, M.YC2)
    bx0, bx1, by0, by1 = BOX
    box = (XC >= bx0) & (XC <= bx1) & (YC >= by0) & (YC <= by1)
    gy, gx = np.gradient(h, G2.dx * 1e3)
    steep = box & (np.degrees(np.arctan(np.hypot(gx, gy))) > 8)
    low, high = box & (h < 2200), box & (h > 3000)
    bf = {}
    for i in (4, 16, 32, 44, 56, 60):
        up = (UM[i] * gx + VM[i] * gy) / np.maximum(np.hypot(gx, gy), 1e-9)
        bf[M.mst(T2UTC[i], day=False)] = dict(
            steep_cells_downslope_frac=round(float((up[steep] < 0).mean()), 2),
            low_mean_wind_from_deg=round(float(np.degrees(np.arctan2(-UE[i][low].mean(), -VE[i][low].mean())) % 360)),
            low_median_mph=round(float(np.median(SPD[i][low])), 1),
            above_3000m_p50_p90_max_mph=[round(float(v), 1) for v in np.percentile(SPD[i][high], [50, 90, 100])])
    out["foothills_box"] = dict(definition="h_wind box; low: model height < 2,200 m; steep: slope > 8 deg",
                                cells=dict(box=int(box.sum()), low=int(low.sum()), high=int(high.sum()),
                                           steep=int(steep.sum())), by_time=bf)
    out["scale"] = SCALE_INFO
    out["series"] = dict(domain_max_mph=[round(float(v), 2) for v in SER_MAX],
                         domain_median_mph=[round(float(v), 2) for v in SER_MED])
    upd(out)
    print(json.dumps(out, indent=1, ensure_ascii=False, default=str))
    return out


# ---------------------------------------------------------------------------------------------- flat stills
def stills_target():
    M.OUT, M.PREV = STILLS, STILLS / "previous"        # make_obliques points make_stills.save at oblique/


def peak_still(rnd, strict):
    stills_target()
    pk = WMAX[1:].max(0)
    i, r, c = np.unravel_index(WMAX.argmax(), WMAX.shape)
    scale = still_scale(float(pk.max()), 5 if PALETTE == "nws" else 10)
    W, mw, gap = M.DESK_W, 9.35, .32
    mh = mw * M.FH / M.FW
    H = mh
    fig = plt.figure(figsize=(W, H), dpi=M.DESK_DPI)
    ax, _ = M.map_axes(fig, 0, 0, mw)
    cx = mw + gap
    col = inch_axes(fig, cx, 0, W - cx, H)
    col.text(0, H - .02, "Peak wind", ha="left", va="top", color=INK, fontproperties=mm.font(19.5, "SemiBold"))
    col.text(0, H - .46, "10 m, mph", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    col.text(0, H - .76, "5 pm Sat to", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    col.text(0, H - 1.06, "8 am Sun MST", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    kl = 5.0
    ky1 = H - 1.75
    M.key_bar(col, scale, .62, ky1 - kl, kl, .26, 1.0, True)
    M.scale_bar(col, 0.02, ky1 - kl - 1.0, 5, mw, 1.0)
    M.north_arrow(col, 1.95, ky1 - kl - 1.2, .42, 1.0)
    rgb, v, X, Y = M.field_image(fig, ax, G2, pk, scale, "bilinear", relief=M.RELIEF)
    M.show(ax, rgb)
    names = ["Santa Fe", "Santa Fe Baldy", "Lake Peak", "Ski Santa Fe", "Tesuque", "Eldorado", "Pojoaque", "Glorieta"]
    # the peak cell: an open ring on the cell centre, labelled with its value; placed before the places so they avoid it
    px, py = M.XC2[c], M.YC2[r]
    ax.plot([px], [py], marker="o", ms=11, mfc="none", mec=INK, mew=1.6, zorder=20)
    ax.plot([px], [py], marker="o", ms=13.5, mfc="none", mec="white", mew=1.0, zorder=19.5)
    missed = M.draw_places(ax, names, 1.0)
    fig.canvas.draw()
    rr = fig.canvas.get_renderer()
    avoid = [t.get_window_extent(rr) for t in ax.texts]
    peak_lab = f"{pk.max():.0f} mph"
    t = cm.place_label(ax, peak_lab, px, py, mm.font(15.0, "SemiBold"), INK, halo_fx=mm.halo(3.2),
                       offsets=[(12, -6, "left", "top"), (12, 6, "left", "bottom"), (-12, -6, "right", "top"),
                                (-12, 6, "right", "bottom"), (0, -13, "center", "top"), (0, 13, "center", "bottom")],
                       avoid=avoid)
    assert t is not None, "peak label could not be placed"
    # second line: when it happened (the max since the previous 15-min output, so an interval)
    when = f"{M.mst(T2UTC[i - 1], day=False).replace(' pm', '').replace(' am', '')}–{M.mst(T2UTC[i], day=False)}"
    fig.canvas.draw()
    bb = t.get_window_extent(rr)
    ha = t.get_ha()
    xa = bb.x0 if ha == "left" else bb.x1 if ha == "right" else (bb.x0 + bb.x1) / 2
    xd, yd = ax.transData.inverted().transform((xa, bb.y0 - 2))
    t2 = ax.text(xd, yd, when, ha=ha, va="top", color=INK, fontproperties=mm.font(13.0), zorder=t.get_zorder())
    t2.set_path_effects(mm.halo(3.0))
    qa = M.save(fig, "peak_wind" + SUFFIX, rnd, strict, M.DESK_DPI)
    info = dict(qa=qa, scale=[scale.lo, scale.hi], peak_mph=round(float(pk.max()), 2), peak_cell=[int(r), int(c)],
                peak_output=int(i), peak_label=peak_lab, missed=missed, field="max over outputs 1-60 of WSPD10MAX")
    upd({"peak_still" + SUFFIX: info})
    return info


# resolution comparison -------------------------------------------------------------------------
BOX = Ob.VIEWS["h_wind"]["region"]                       # the foothills and canyons box, model km


def hrrr_wind():
    """HRRR f14 10 m wind, grid-relative -> earth-relative with HRRR's own projection (the angle between the HRRR
    grid's +y and true north at each cell), checked against the NCEP Lambert formula, then into the map frame."""
    d = np.load(HRRR_WIND)
    meta = json.loads(str(d["meta"]))
    assert meta["cycle"] == "2026-12-06T00" and meta["forecast_hour"] == 14
    assert all(r["uvRelativeToGrid"] == 1 for r in meta["records"].values())
    assert np.array_equal(d["lat"], M.HR["lat"]) and np.array_equal(d["lon"], M.HR["lon"])
    lat, lon = d["lat"].astype(float), d["lon"].astype(float)
    ug, vg = d["u"].astype(float), d["v"].astype(float)
    x0, y0 = M.HRRR_PROJ(lon, lat)
    x1, y1 = M.HRRR_PROJ(lon, lat + .01)
    th = np.arctan2(x1 - x0, y1 - y0)                       # clockwise angle of north from the HRRR grid's +y
    ue, ve = ug * np.cos(th) - vg * np.sin(th), ug * np.sin(th) + vg * np.cos(th)
    # NCEP: alpha = sin(latin) * (lon - LoV); u_e = cos(a) u + sin(a) v; v_e = -sin(a) u + cos(a) v
    al = np.sin(np.radians(38.5)) * np.radians(lon - (-97.5))
    ue2, ve2 = np.cos(al) * ug + np.sin(al) * vg, -np.sin(al) * ug + np.cos(al) * vg
    err = float(max(np.abs(ue - ue2).max(), np.abs(ve - ve2).max()))
    assert err < 1e-3, err
    um, vm = to_map_frame(ue, ve, lon, lat)
    return um, vm, np.hypot(ue, ve) * MPH, dict(rotation_check_max_ms=round(err, 6),
                                                 rotation_deg=[round(float(np.degrees(th).min()), 2),
                                                               round(float(np.degrees(th).max()), 2)])


def res_fields():
    i2, i1 = 56, 14
    assert T2UTC[i2] == M.datetime(2026, 12, 6, 14)
    ue1, ve1 = earth(D1["U10"][i1].astype(float), D1["V10"][i1].astype(float), S1["COSALPHA"].astype(float),
                     S1["SINALPHA"].astype(float))
    um1, vm1 = to_map_frame(ue1, ve1, S1["XLONG"].astype(float), S1["XLAT"].astype(float))
    umh, vmh, sph, hinfo = hrrr_wind()
    return [(M.GH, umh, vmh, sph, "HRRR 3 km"), (M.G1, um1, vm1, np.hypot(ue1, ve1) * MPH, "WOOF 1 km"),
            (G2, UM[i2], VM[i2], SPD[i2], "WOOF 333 m")], hinfo


def box_pixels(nx, ny):
    bx0, bx1, by0, by1 = BOX
    xs = bx0 + (np.arange(nx) + .5) / nx * (bx1 - bx0)
    ys = by1 - (np.arange(ny) + .5) / ny * (by1 - by0)
    return np.meshgrid(xs, ys)


def nearest_streaks(grid, um, vm, seeds, seconds=240.0, dt=4.0):
    """Streaks through the model's own cells: the wind anywhere is that of the cell containing the point (nearest
    cell, no interpolation), Euler steps of dt s; a streak stops in calm air (< 1 m/s) or at the box edge."""
    bx0, bx1, by0, by1 = BOX
    x, y = seeds[:, 0].copy(), seeds[:, 1].copy()

    def w(x, y):
        return grid.sample(um, x, y, "nearest"), grid.sample(vm, x, y, "nearest")

    alive = np.ones(len(x), bool)
    path = [np.c_[x, y]]
    for _ in range(int(seconds / dt)):
        u, v = w(np.clip(x, bx0, bx1), np.clip(y, by0, by1))
        alive &= np.hypot(u, v) >= M.CALM_MS
        x = np.where(alive, x + u * dt / 1e3, x)
        y = np.where(alive, y + v * dt / 1e3, y)
        alive &= (x > bx0) & (x < bx1) & (y > by0) & (y < by1)
        path.append(np.c_[x, y])
    P = np.stack(path, 1)
    out = []
    for p in P:
        d = np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-9]
        q = p[d]
        if len(q) >= 3 and np.hypot(*np.diff(q, axis=0).T).sum() > .25:
            out.append(q)
    return out


def box_places(ax, names, k):
    """make_stills.draw_places for the box panels: the same markers, labels and halo, but a place in the right third
    of the box tries the offsets to its left first, so no label runs along the panel's (and canvas') right edge."""
    style = {"city": ("o", 6.2), "town": ("o", 4.4), "peak": ("^", 7.2), "ski": ("D", 4.8)}
    pts = []
    for n in names:
        p = M.PLACES[n]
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
    left_first = [o for o in offs if o[2] == "right"] + [o for o in offs if o[2] != "right"]
    missed = []
    for n, x, y, kind, ms in pts:
        fp = mm.font(16.0 * k + 1.2, "SemiBold") if kind == "city" else mm.font(13.4 * k + 1.1)
        o = left_first if x > BOX[0] + (BOX[1] - BOX[0]) * 2 / 3 else offs
        t = cm.place_label(ax, n, x, y, fp, INK, halo_fx=mm.halo(3.0 * k + .5), offsets=o,
                           avoid=[b for q, b in boxes.items() if q != n])
        if t is None:
            missed.append(n)
    assert not missed, missed
    return missed


def resolution_still(rnd, strict):
    stills_target()
    fields, hinfo = res_fields()
    bx0, bx1, by0, by1 = BOX
    BW, BH = bx1 - bx0, by1 - by0
    shown = []
    for g, um, vm, sp, _ in fields:
        X, Y = box_pixels(400, int(400 * BH / BW))
        shown.append(g.sample(sp, X, Y, "nearest"))
    scale = still_scale(float(max(s.max() for s in shown)), 5)
    W, gap, lab_h, key_h = M.DESK_W, .22, .44, 1.12
    mw = (W - 2 * gap) / 3
    mh = mw * BH / BW
    H = lab_h + mh + key_h
    fig = plt.figure(figsize=(W, H), dpi=M.DESK_DPI)
    rng = np.random.default_rng(5)
    sp_ = 1.2
    gx, gy = np.meshgrid(np.arange(bx0 + sp_ / 2, bx1, sp_), np.arange(by0 + sp_ / 2, by1, sp_))
    seeds = np.c_[(gx + rng.uniform(-.35, .35, gx.shape) * sp_).ravel(), (gy + rng.uniform(-.35, .35, gy.shape) * sp_).ravel()]
    stats, k = {}, .74
    for n, (g, um, vm, sp, name) in enumerate(fields):
        ax = inch_axes(fig, n * (mw + gap), key_h, mw, mh)
        ax.set_xlim(bx0, bx1)
        ax.set_ylim(by0, by1)
        ax.set_aspect("equal")
        fig.text(n * (mw + gap) / W, 1 - .02 / H, name, ha="left", va="top", color=INK,
                 fontproperties=mm.font(18.5, "SemiBold"))
        npx, npy = M.ax_pixels(fig, ax)
        X, Y = box_pixels(npx, npy)
        v = g.sample(sp, X, Y, "nearest")
        rgb = M.compose(scale.rgb(v), X, Y)
        ax.imshow(rgb, extent=(bx0, bx1, by0, by1), origin="upper", interpolation="nearest", zorder=1,
                  aspect=ax.get_aspect())
        ax.set_xlim(bx0, bx1)
        ax.set_ylim(by0, by1)
        lines = nearest_streaks(g, um, vm, seeds)
        segs, cols, heads = [], [], []
        for q in lines:
            m = len(q)
            for kk in range(m - 1):
                segs.append(q[kk:kk + 2])
                cols.append((1, 1, 1, .12 + .78 * (kk + 1) / (m - 1)))
            d = q[-1] - q[-2]
            if np.hypot(*d) > 1e-6:
                d = d / np.hypot(*d)
                nrm = np.array([-d[1], d[0]])
                hl = .24
                heads.append([q[-1] + d * hl * .55, q[-1] - d * hl * .45 + nrm * hl * .42,
                              q[-1] - d * hl * .45 - nrm * hl * .42])
        ax.add_collection(LineCollection(segs, colors=cols, linewidths=.8, zorder=6, capstyle="round"))
        ax.add_collection(PolyCollection(heads, facecolors=[(1, 1, 1, .95)], edgecolors="none", zorder=7))
        box_places(ax, ["Santa Fe", "Santa Fe Baldy", "Ski Santa Fe", "Tesuque"], k)
        ax.set_xlim(bx0, bx1)
        ax.set_ylim(by0, by1)
        stats[name] = dict(min=round(float(v.min()), 1), max=round(float(v.max()), 1),
                           median=round(float(np.median(v)), 1), p90=round(float(np.percentile(v, 90)), 1),
                           sd=round(float(v.std()), 2), streaks=len(lines),
                           cells_in_box=int(len(np.unique(np.c_[np.rint(g.frac(X, Y)[0]).ravel(),
                                                                np.rint(g.frac(X, Y)[1]).ravel()], axis=0))))
    kax = inch_axes(fig, 0, 0, W, key_h - .1)
    when = M.mst(T2UTC[56])
    kax.text(0, key_h - .14, f"10 m wind, mph, at {when} · streaks: 4 min of travel", ha="left", va="top",
             color=INK2, fontproperties=mm.font(13.8))
    M.key_bar(kax, scale, .2, key_h - .72, 4.6, .2, 1.0, False)
    M.scale_bar(kax, W - 2.3, key_h - .62, 5, mw * M.FW / BW, 1.0)
    M.north_arrow(kax, W - .2, key_h - .95, .42, 1.0)
    qa = M.save(fig, "wind_resolution" + SUFFIX, rnd, strict, M.DESK_DPI)
    info = dict(qa=qa, scale=[scale.lo, scale.hi], box_km=list(BOX), panels=stats, hrrr=hinfo,
                seeds=len(seeds), seed_spacing_km=sp_, streak_seconds=240, when=when)
    upd({"resolution_still" + SUFFIX: info})
    print(json.dumps(info, indent=1, default=str))
    return info


# ---------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    for f in ("notes", "verify", "keyframes", "frames", "encode", "check", "peak", "resolution", "strict"):
        ap.add_argument(f"--{f}", action="store_true")
    ap.add_argument("--cam", default="foothills")
    ap.add_argument("--palette", default="house", choices=["house", "nws"])
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--poster", type=float, default=32.0, help="poster at this output step (32 = 1 am Sun)")
    ap.add_argument("--no-strip", action="store_true")
    a = ap.parse_args()
    M.fs.configure(18)
    set_palette(a.palette)
    tags = [t for t in a.cam.split(",") if t]
    assert all(t in CAMS for t in tags), tags
    if a.notes:
        notes()
    if a.verify:
        verify()
    if a.keyframes:
        keyframes(tags, a.round, a.strict, with_strip=not a.no_strip)
    if a.frames:
        frames(tags[0], a.workers)
    if a.encode:
        encode(tags[0], a.poster)
    if a.check:
        check(tags[0])
    if a.peak:
        print(json.dumps(peak_still(a.round, a.strict), default=str))
    if a.resolution:
        resolution_still(a.round, a.strict)


if __name__ == "__main__":
    main()
