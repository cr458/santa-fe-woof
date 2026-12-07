"""Night animation of the WOOF 333 m nest over Santa Fe: the 2 m temperature from 5 pm Sat 5 Dec to 8 am Sun 6 Dec
(MST), seen from the southwest (oblique view a), on one colour scale for the whole night.

    PY=/home/christopherren/sw_rain_2026/.venv/bin/python
    $PY -I scripts/nest_stills/make_anim.py --keyframes [--round N] [--strict]   # 3 key-frame stills, 2400 px
    $PY -I scripts/nest_stills/make_anim.py --verify                             # recolour == render() check
    $PY -I scripts/nest_stills/make_anim.py --frames [--sub 8] [--workers 16]    # every frame, 1920 px
    $PY -I scripts/nest_stills/make_anim.py --encode                             # mp4 (1920), web mp4 (1280), poster
    $PY -I scripts/nest_stills/make_anim.py --check                              # frames pulled back out of the mp4

Camera, terrain, drape, labels, scale bar and north arrow are those of figures/nest_stills/oblique/a_sw.png
(make_obliques.VIEWS["a_sw"]: looking 40 deg, 110 km out, 13.3 deg down, heights x2).

Speed: the camera, terrain, lighting, OSM drape, walls and haze do not change through the night. So the renderer's
work is done once: `geometry()` replays make_obliques.render() step for step, but keeps for every supersampled pixel
WHERE it looks (the terrain sample it hits, its bilinear texel weights, its haze, or the wall colour) instead of its
colour. A frame is then only: the temperature field -> texel colours -> a gather -> Lanczos downsample -> the fixed
overlay (key, labels, roads, scale bar, north arrow) and one clock label composited on top. `--verify` checks the
recolouring against render() itself.

Time: the 15-min model outputs are interpolated linearly in time (the field, never the images), `--sub` frames per
15 min. The clock shows the nearest 15-min model output time. The colour scale is fitted once over all 61 outputs:
the 0.5th-99.5th percentile of every cell in every output, rounded outward to 5 F; values beyond it saturate and the
key carries end arrows.
"""
from __future__ import annotations

import argparse
import json
import os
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
from make_stills import (INK, INK2, ALPHA, LAND_HI, X0, X1, Y0, Y1, G2, D2, T2UTC, SUN_AZ, SUN_ALT, mm, cm, plt,  # noqa: E402
                         Image, map_coordinates, gaussian_filter, to_rgb, inch_axes, k_f)

ROOT = M.ROOT
OUT = ROOT / "figures" / "nest_stills" / "anim"
PREV = OUT / "previous"
FRAMES = ROOT / "data" / "anim_frames" / "night_sw"
VIDEO_PY = Path("/home/christopherren/sw_rain_2026/.venv_video/bin/python")
VIEW = dict(Ob.VIEWS["a_sw"])
LABELS = Ob.WIDE_LABELS
W_IN = 12.0                        # every layout is 12 in wide; dpi = width_px / 12 (2400 px stills, 1920 px video)
SS = 2
FPS = 30
WEB_CRF = 22                       # web copy: CRF 27 smeared the ridges and label halos; 22 is < 1 MB
HOLD_S = 1.0
CLOCK_PT = 23.0
TOP_IN = .1                        # white margin above the key band (the crop keeps 0.08 in of it)
CLOCK_X_IN = .45                   # the clock sits in the sky, clearly inset from the text column
KEYFRAMES = {"key_6pm_sat": (1, 0), "key_1am_sun": (8, 0), "key_4am_sun": (11, 0), "key_7am_sun": (14, 0),
             "key_730am_sun": (14, 30)}   # UTC hour, minute
KEY_NOTE = "one scale all night · times MST · heights ×2"   # small, under the key's ticks (no headline)
KEY_BH = 1.17                      # key band height (in): 32 F mark, bar, ticks, note
KEY_X, KEY_LEN = 6.9, 3.4          # the bar's place and length, as in make_obliques.band
FABRIC_CACHE = M.CACHE / "fabric_wide_30_m_no_building_no.npz"


# ---------------------------------------------------------------------------------------------- field and scale
TF = k_f(D2["T2"]).astype(np.float64)                      # (61, ny, nx) deg F, the raw 333 m 2 m temperature
assert TF.shape[0] == 61 and len(T2UTC) == 61


def night_scale():
    lo_p, hi_p = np.percentile(TF, [.5, 99.5])
    lo, hi = float(np.floor(lo_p / 5) * 5), float(np.ceil(hi_p / 5) * 5)
    s = M.Scale("viridis", lo, hi, 5, "°F")
    info = dict(p0_5=round(float(lo_p), 2), p99_5=round(float(hi_p), 2), lo=lo, hi=hi,
                min=round(float(TF.min()), 2), max=round(float(TF.max()), 2),
                cells_below=int((TF < lo).sum()), cells_above=int((TF > hi).sum()), cells=int(TF.size))
    return s, info


SCALE, SCALE_INFO = night_scale()


def field_at(t):
    """Linear interpolation in time; t in 15-min output steps (0 = 5 pm Sat, 60 = 8 am Sun)."""
    k = min(int(np.floor(t)), 59)
    a = t - k
    return (1 - a) * TF[k] + a * TF[k + 1]


def clock_parts(t):
    """The nearest 15-min model output: (hour, minute, 'am'/'pm', weekday) in MST."""
    i = int(np.floor(t + .5 + 1e-9))
    m = T2UTC[i] - M.timedelta(hours=7)
    return f"{m.hour % 12 or 12}", f"{m.minute:02d}", "am" if m.hour < 12 else "pm", f"{m:%a}"


# ---------------------------------------------------------------------------------------------- geometry (once)
class Geometry:
    pass


def geometry(terr, view, layers, ss, width, framing=None, Hp_fixed=None, fill=False):
    """make_obliques.render(), step for step, keeping per supersampled pixel the sample it sees (not its colour)."""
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
    # texture = clip(A * field_rgb + B): A and B fold in the 88 % blend over the land, the OSM layers and the shade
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
    if framing is not None:                               # moving camera: blend the block's screen box toward the
        fx, fy, fz, u = framing                           # box of target points (same camera), u in 0..1
        a_, b_, _ = proj(fx, fy, fz)
        sx_lo, sx_hi = (1 - u) * sx_lo + u * a_.min(), (1 - u) * sx_hi + u * a_.max()
        sy_lo, sy_hi = (1 - u) * sy_lo + u * b_.min(), (1 - u) * sy_hi + u * b_.max()
    Wp = width * ss
    margin = .025
    f = Wp * (1 - 2 * margin) / (sx_hi - sx_lo)
    if Hp_fixed is None:
        Hp = int((sy_hi - sy_lo) * f + 2 * margin * Wp)
    else:                                                 # fixed picture size: fit the box, centred
        Hp = int(Hp_fixed)
        f_h = (Hp - 2 * margin * Wp) / (sy_hi - sy_lo)
        f = f_h if fill else min(f, f_h)                  # fill: fit the height, let the side corners run off
    if framing is None and Hp_fixed is None:              # exactly make_obliques.render()'s framing
        ox, oy = Wp * margin - sx_lo * f, Wp * margin - sy_lo * f
    else:
        ox, oy = Wp / 2 - f * (sx_lo + sx_hi) / 2, Hp / 2 - f * (sy_lo + sy_hi) / 2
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
        for r in range(len(kk)):                            # the first sample inside the block is its wall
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
    bg = ~hit.copy()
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
    # constant pixels: outside the block (white) and walls (hazed like render() does)
    walls = {2: Ob.WALL_W, 3: Ob.WALL_E, 4: Ob.WALL_S, 5: Ob.WALL_N}
    const_col = np.ones((len(code), 3), np.float32)
    for cval, colr in walls.items():
        m = code == cval
        const_col[m] = np.array(to_rgb(colr))[None, :] * (1 - hz[m, None]) + hz[m, None]
    g.const_pix, g.const_col = flat[~ter], const_col[~ter]
    # bilinear weights of every terrain pixel over the texels (scipy map_coordinates order 1, mode 'nearest')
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
    # the used texels' position on the 333 m grid (make_obliques.field_on: clipped into the frame, bilinear)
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
    bgm = bg.copy()
    bgm[rr, cc] = code == 1                               # outside the block: the backdrop (sky)
    g.bg = bgm
    cv = np.array([proj(np.array([x]), np.array([y]), np.array([zf]))[1][0] for x, y in
                   ((rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1))]) * f + oy
    g.far_row, g.near_row = float(cv.min()), float(cv.max())
    g.stats = dict(K=K, Hp=Hp, Wp=Wp, texels_used=int(len(used)), terrain_px=int(ter.sum()),
                   seconds=round(time.time() - t0, 1))
    return g


def recolour(g, field, scale=None, sky=None):
    """One frame: the 333 m field (deg F) -> the downsampled RGB terrain image (uint8, Hp/ss x Wp/ss). `sky`:
    (zenith, horizon) colours for the backdrop behind the block (never on the block itself)."""
    scale = scale or SCALE
    tv = (field.ravel()[g.g_idx] * g.g_w).sum(1)              # the field on the used texels (bilinear)
    tex = np.clip(g.A * scale.rgb(tv).astype(np.float32) + g.B, 0, 1)
    c = (tex[g.corners[:, 0]] * g.wts[:, 0:1] + tex[g.corners[:, 1]] * g.wts[:, 1:2]
         + tex[g.corners[:, 2]] * g.wts[:, 2:3] + tex[g.corners[:, 3]] * g.wts[:, 3:4])
    c = c * (1 - g.hz) + g.hz
    img = np.ones((g.Hp * g.Wp, 3), np.float32)
    img[g.ter_pix] = c
    img[g.const_pix] = g.const_col
    if sky is not None:
        bgi = np.flatnonzero(g.bg.ravel())
        img[bgi] = sky_rows(g, *sky)[bgi // g.Wp]
    return Ob.downsample(img.reshape(g.Hp, g.Wp, 3), g.ss)


# ---------------------------------------------------------------------------------------------- drape
def anim_fabric(terr):
    """make_obliques.fabric(terr, close=False) with one fix: OSM ways tagged building=no are left out. The shared
    Overpass query matched every way with a building key, so 125 building=no areas (site and campus outlines; the
    largest is Synergia Ranch, 0.75 x 0.69 km, which showed as a dark dash near the front edge) were filled as
    buildings. Streets are the shared cached raster; buildings are re-rasterised the same way (ss 4), cached apart
    so the existing stills' cache is untouched."""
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


# ---------------------------------------------------------------------------------------------- overlay (once)
def key_band(fig, top_in, vec, key_kw, scale=None, unit="°F", note=None):
    """The key without a headline: the bar with its unit beside it, ticks, the 32 F mark, a small note under the
    ticks, and the north arrow (make_obliques.band without the bold label and plain lines)."""
    scale, note = scale or SCALE, KEY_NOTE if note is None else note
    bh = KEY_BH
    kax = inch_axes(fig, 0, top_in - bh, W_IN - 1.25, bh)
    ky = bh - .5
    M.key_bar(kax, scale, KEY_X, ky, KEY_LEN, .15, 1.0, False, base=np.array(to_rgb(LAND_HI)), **key_kw)
    tri = .15 * .9 if key_kw.get("saturate_lo") else 0.0
    kax.text(KEY_X - tri - .1, ky + .075, unit, ha="right", va="center", color=INK2, fontproperties=mm.font(13.8))
    kax.text(KEY_X - tri, ky - .36, note, ha="left", va="top", color=INK2, fontproperties=mm.font(12.0))
    nax = inch_axes(fig, W_IN - 1.15, top_in - bh, 1.15, bh)
    L = .42
    bx0, by0 = .55 - vec[0] * L / 2, bh / 2 + vec[1] * L / 2
    nax.annotate("", xy=(bx0 + vec[0] * L, by0 - vec[1] * L), xytext=(bx0, by0),
                 arrowprops=dict(arrowstyle="-|>", lw=1.4, color=INK2, mutation_scale=16))
    nax.text(bx0 + vec[0] * (L + .12), by0 - vec[1] * (L + .12), "N", ha="center", va="center", color=INK2,
             fontproperties=mm.font(13.8, "SemiBold"))
    return kax
class Layout:
    pass


def clock_slots(fig, x_in, y_in, dpi):
    """Fixed character slots for 'hh:mm am Day': each digit centred in a slot one widest-digit wide, so nothing moves
    when the digits change (Inter's default digits are proportional)."""
    fp = mm.font(CLOCK_PT, "SemiBold")
    from matplotlib.textpath import TextPath
    adv = max(TextPath((0, 0), d, prop=fp).get_extents().width for d in "0123456789") / 72 * 1.22   # inches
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


def build_layout(g, dpi):
    """The figure around the terrain image, at `dpi` (12 in wide): key band, labels, roads, city limits, scale bar,
    north arrow and the clock position. Returns the static overlay (RGBA) and the clock geometry."""
    width = int(round(W_IN * dpi))
    assert width == g.width, (width, g.width)
    Hi, Wi = g.Hp // g.ss, g.Wp // g.ss
    vec = Ob.north_vector(g.cam)
    bh = KEY_BH
    band_px = int(round((TOP_IN + bh + .1) * dpi))      # top margin + key band + gap; the image starts here
    Htot = band_px + Hi
    H = (Htot + 1e-6) / dpi
    fig = plt.figure(figsize=(W_IN, H), dpi=dpi)
    fig.patch.set_alpha(0)
    key_kw = dict(label_ink=True, saturate_lo=SCALE_INFO["cells_below"] > 0, saturate_hi=SCALE_INFO["cells_above"] > 0)
    key_band(fig, H - TOP_IN, vec, key_kw)
    ax = inch_axes(fig, 0, 0, W_IN, Hi / dpi)
    ax.set_xlim(0, Wi)
    ax.set_ylim(Hi, 0)
    # the clock: in the empty sky over the block's left half, just under the band
    cax = inch_axes(fig, 0, 0, W_IN, H)
    fp, xs = clock_slots(fig, CLOCK_X_IN, 0.0, dpi)
    clock_y = H - TOP_IN - bh - .1 - .62
    widest = ("12", "45", "pm", "Sun")
    clock_arts = draw_clock(cax, widest, xs, fp, clock_y)
    vinfo = Ob.draw_vectors(ax, g.cam, g.dpx, close=False)
    shown, hidden, missed = Ob.draw_places(ax, g.cam, g.dpx, Ob.place_points(LABELS))
    sb = Ob.scale_bar_3d(ax, g.cam, 5.0)
    qa = M.fs.text_gate(fig)                                  # with the widest clock in place
    fig.canvas.draw()
    for t in clock_arts:
        t.remove()
    fig.canvas.draw()
    static = np.asarray(fig.canvas.buffer_rgba()).copy()
    assert static.shape[:2] == (Htot, width), (static.shape, Htot, width)
    plt.close(fig)
    lay = Layout()
    lay.dpi, lay.H, lay.Htot, lay.width, lay.band_px, lay.Hi, lay.Wi = dpi, H, Htot, width, band_px, Hi, Wi
    lay.static = static
    lay.clock_y, lay.xs = clock_y, xs
    lay.info = dict(shown=shown, hidden=hidden, missed=missed, vectors=vinfo, scale_bar=sb, text_gate=qa,
                    north_screen_vector=[round(float(v), 3) for v in vec])
    return lay


def clock_layer(lay, parts):
    fig = plt.figure(figsize=(W_IN, lay.H), dpi=lay.dpi)
    fig.patch.set_alpha(0)
    cax = inch_axes(fig, 0, 0, W_IN, lay.H)
    fp, _ = clock_slots(fig, 0.0, 0.0, lay.dpi)
    draw_clock(cax, parts, lay.xs, fp, lay.clock_y)
    fig.canvas.draw()
    rgba = np.asarray(fig.canvas.buffer_rgba()).copy()
    plt.close(fig)
    return rgba


def over(base, rgba):
    """Straight-alpha 'over' (matplotlib's Agg buffer is not premultiplied)."""
    a = rgba[..., 3:4].astype(np.float32) / 255.0
    return base * (1 - a) + rgba[..., :3].astype(np.float32) * a


def compose(lay, terrain, clock_rgba):
    canvas = np.full((lay.Htot, lay.width, 3), 255.0, np.float32)
    canvas[lay.band_px:lay.band_px + lay.Hi, :lay.Wi] = terrain
    canvas = over(canvas, lay.static)
    canvas = over(canvas, clock_rgba)
    return np.clip(np.rint(canvas), 0, 255).astype(np.uint8)


def crop_rows(img, dpi):
    """Rows to keep: the ink plus a pad (make_stills.save's rule), as one fixed crop for every frame; even height."""
    rows = np.where((img < 250).any(axis=2).any(axis=1))[0]
    pad = int(.08 * dpi)
    top, bot = max(rows[0] - pad, 0), min(rows[-1] + pad + 1, img.shape[0])
    if (bot - top) % 2:
        bot = bot + 1 if bot < img.shape[0] else bot
        top = top - 1 if (bot - top) % 2 else top
    return top, bot


# ---------------------------------------------------------------------------------------------- sun and radiation band
RAD_NPZ = ROOT / "pilot" / "overnight" / "t1-bref" / "t1-bref_d02_sfc.npz"   # bit-identical to nest_b, more fields
TOTAL_IN = 6.75                    # 12 x 6.75 in: 1920 x 1080 (video), 2400 x 1350 (stills)
SUN = "#b34a20"                    # the sun when it is up, and sunlight: the house deep orange
MUTED = "#c9c6bf"                  # the sun below the horizon
SKY = INK2                         # heat from the sky and clouds
PLAZA_LL = (-105.9378, 35.6872)    # where the sun is computed (OSM 'The Santa Fe Plaza')


def sun_position(t_utc, lat=PLAZA_LL[1], lon=PLAZA_LL[0]):
    """NOAA solar position (the NOAA spreadsheet's equations): geometric elevation and compass azimuth, degrees."""
    jd = (t_utc - M.datetime(2000, 1, 1, 12)).total_seconds() / 86400 + 2451545.0
    T = (jd - 2451545) / 36525
    L0 = (280.46646 + T * (36000.76983 + T * 0.0003032)) % 360
    Ma = 357.52911 + T * (35999.05029 - 0.0001537 * T)
    e = 0.016708634 - T * (0.000042037 + 0.0000001267 * T)
    C = (np.sin(np.radians(Ma)) * (1.914602 - T * (0.004817 + 0.000014 * T))
         + np.sin(np.radians(2 * Ma)) * (0.019993 - 0.000101 * T) + np.sin(np.radians(3 * Ma)) * 0.000289)
    om = 125.04 - 1934.136 * T
    lam = L0 + C - 0.00569 - 0.00478 * np.sin(np.radians(om))
    eps0 = 23 + (26 + (21.448 - T * (46.815 + T * (0.00059 - T * 0.001813))) / 60) / 60
    eps = eps0 + 0.00256 * np.cos(np.radians(om))
    dec = np.degrees(np.arcsin(np.sin(np.radians(eps)) * np.sin(np.radians(lam))))
    y = np.tan(np.radians(eps / 2)) ** 2
    eqt = 4 * np.degrees(y * np.sin(2 * np.radians(L0)) - 2 * e * np.sin(np.radians(Ma))
                         + 4 * e * y * np.sin(np.radians(Ma)) * np.cos(2 * np.radians(L0))
                         - .5 * y * y * np.sin(4 * np.radians(L0)) - 1.25 * e * e * np.sin(2 * np.radians(Ma)))
    mins = t_utc.hour * 60 + t_utc.minute + t_utc.second / 60 + t_utc.microsecond / 6e7
    tst = (mins + eqt + 4 * lon) % 1440
    ha = tst / 4 - 180
    la, de, h = np.radians(lat), np.radians(dec), np.radians(ha)
    el = np.degrees(np.arcsin(np.sin(la) * np.sin(de) + np.cos(la) * np.cos(de) * np.cos(h)))
    az = (np.degrees(np.arctan2(np.sin(h), np.cos(h) * np.sin(la) - np.tan(de) * np.cos(la))) + 180) % 360
    return float(el), float(az)


def t_utc(t):
    """Output step t (0 = 5 pm MST Sat) -> UTC datetime."""
    return T2UTC[0] + M.timedelta(minutes=15 * t)


def rad_series():
    """Area means of SWDOWN (sunlight at the ground) and GLW (downward longwave: heat from the sky and clouds),
    per 15-min output. Output 0 (5 pm) is the model's placeholder before its first radiation call (GLW a constant
    300, SWDOWN and OLR 0): it is checked and left out (NaN)."""
    if "rad" in _SETUP:
        return _SETUP["rad"]
    d = np.load(RAD_NPZ)
    assert np.array_equal(d["T2"], D2["T2"]) and np.array_equal(d["SWDOWN"], D2["SWDOWN"])
    sw, glw, olr = (d[k].astype(np.float64) for k in ("SWDOWN", "GLW", "OLR"))
    assert np.all(glw[0] == 300.0) and np.all(sw[0] == 0) and np.all(olr[0] == 0), "frame 0 is not the placeholder"
    assert np.all(olr[1] > 0)
    h = D2["HGT"][0].astype(float)
    XC, YC = np.meshgrid(M.XC2, M.YC2)
    city = M.CITY.contains_points(np.c_[XC.ravel(), YC.ravel()]).reshape(XC.shape)
    out = dict(sw=sw.reshape(61, -1).mean(1), glw=glw.reshape(61, -1).mean(1),
               glw_hi=glw[:, h > 3000].mean(1), glw_city=glw[:, city].mean(1), sw_hi=sw[:, h > 3000].mean(1),
               sw_city=sw[:, city].mean(1))
    for k in out:
        out[k][0] = np.nan
    out["glw_field"], out["sw_field"] = glw, sw
    _SETUP["rad"] = out
    return out


def series_at(arr, t):
    """Linear in time between 15-min outputs (NaN before 5:15 pm)."""
    if t < 1:
        return np.nan
    k = min(int(np.floor(t)), 59)
    a = t - k
    return (1 - a) * arr[k] + a * arr[k + 1]


def dial_geometry(cam):
    """The compass for the sun: the ground circle at the block centre as the scene's camera sees it, so every
    direction on it (north included) points as in the scene. Returns unit-scaled screen offsets (x right, y up)."""
    rx0, rx1, ry0, ry1 = cam["region"]
    xc, yc = (rx0 + rx1) / 2, (ry0 + ry1) / 2
    zc = Ob.surface_z(cam, xc, yc)[0]
    lon, lat = M.PM(xc * 1e3, yc * 1e3, inverse=True)
    az = np.radians(np.arange(0, 361, 2.0))
    # points 1 km from the centre along each true azimuth, through the projection (true north, not grid north)
    import pyproj
    geod = pyproj.Geod(ellps="WGS84")
    lo2, la2, _ = geod.fwd(np.full(az.size, lon), np.full(az.size, lat), np.degrees(az), np.full(az.size, 1000.0))
    px, py = M.PM(lo2, la2)
    u, v, _ = Ob.to_screen(cam, px / 1e3, py / 1e3, np.full(az.size, zc))
    u0, v0, _ = Ob.to_screen(cam, xc, yc, zc)
    dx, dy = (u - u0[0]), -(v - v0[0])                  # screen up = +y
    s = np.abs(dx).max()
    return dict(az_deg=np.degrees(az), x=dx / s, y=dy / s, aspect=float(np.abs(dy).max() / s))


def band_rgb(t, width, band_px, dial):
    """The band under the scene at output step t: sun height (with a moving cursor), the sun's direction on a
    compass oriented like the scene, and the area-mean radiation at the ground. RGB uint8, band_px x width."""
    dpi = width / W_IN
    Hb = band_px / dpi
    fig = plt.figure(figsize=(W_IN, (band_px + 1e-6) / dpi), dpi=dpi)
    fig.patch.set_facecolor("white")
    rad = rad_series()
    hrs = np.linspace(0, 15, 15 * 60 + 1)
    els = np.array([sun_position(T2UTC[0] + M.timedelta(minutes=60 * x))[0] for x in hrs])
    x_now = t / 4.0                                       # hours since 5 pm
    el_now, az_now = sun_position(t_utc(t))
    top, bot = .30, .30                                   # label row above, tick labels below the plots
    ph = Hb - top - bot
    fp_tick, fp_lab = mm.font(12.0), mm.font(13.0, "SemiBold")
    ticks = [(1, "6 pm"), (4, "9 pm"), (7, "12 am"), (10, "3 am"), (13, "6 am")]

    def strip(x0, w):
        ax = fig.add_axes([x0 / W_IN, bot / Hb, w / W_IN, ph / Hb])
        ax.set_xlim(0, 15)
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.tick_params(length=0)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.patch.set_alpha(0)
        for xv, lab in ticks:
            ax.text(xv, -.06, lab, transform=ax.get_xaxis_transform(), ha="center", va="top", color=INK2,
                    fontproperties=fp_tick)
        return ax
    # sun height
    a1 = strip(.62, 4.1)
    a1.set_ylim(-82, 14)
    a1.axhline(0, color=INK2, lw=.9, zorder=2)
    up = els >= 0
    a1.plot(hrs, np.where(~up, els, np.nan), color=MUTED, lw=2.0, solid_capstyle="round", zorder=3)
    a1.plot(hrs, np.where(up, els, np.nan), color=SUN, lw=2.4, solid_capstyle="round", zorder=4)
    for yv, lab in ((0, "0°"), (-60, M.minus("-60°"))):
        a1.text(-.08 / 4.1, yv, lab, transform=a1.get_yaxis_transform(), ha="right", va="center", color=INK2,
                fontproperties=fp_tick)
    a1.text(5.0, -4, "horizon", ha="center", va="top", color=INK2, fontproperties=fp_tick, zorder=7,
            path_effects=mm.halo(3.0))
    a1.axvline(x_now, color=INK, lw=1.0, alpha=.55, zorder=5)
    a1.plot([x_now], [el_now], "o", ms=6.5, color=SUN if el_now >= 0 else "white",
            mec=SUN if el_now >= 0 else "#8a877f", mew=1.4, zorder=6)
    fig.text(.0 / W_IN, (Hb - .04) / Hb, "Sun height", ha="left", va="top", color=INK, fontproperties=fp_lab)
    # compass
    cx, cy, rx = 5.62, bot + ph / 2 - .02, .62
    dax = fig.add_axes([0, 0, 1, 1])
    dax.set_xlim(0, W_IN)
    dax.set_ylim(0, Hb)
    dax.set_axis_off()
    dax.patch.set_alpha(0)
    ex, ey = cx + rx * dial["x"], cy + rx * dial["y"]
    dax.fill(ex, ey, color=LAND_HI, zorder=1, lw=0)
    dax.plot(ex, ey, color=MUTED, lw=1.1, zorder=2)
    k = int(np.argmin(np.abs(dial["az_deg"] - 0)))
    nx_, ny_ = dial["x"][k], dial["y"][k]
    dax.annotate("", xy=(cx + rx * nx_ * 1.0, cy + rx * ny_ * 1.0), xytext=(cx, cy),
                 arrowprops=dict(arrowstyle="-|>", lw=1.1, color=INK2, mutation_scale=11), zorder=3)
    nn = np.hypot(nx_, ny_)
    dax.text(cx + rx * nx_ + .13 * nx_ / nn, cy + rx * ny_ + .13 * ny_ / nn, "N", ha="center", va="center",
             color=INK2, fontproperties=mm.font(12.0, "SemiBold"))
    j = int(np.argmin(np.abs(((dial["az_deg"] - az_now) + 180) % 360 - 180)))
    sx, sy = cx + rx * dial["x"][j], cy + rx * dial["y"][j]
    dax.plot([cx, sx], [cy, sy], color=SUN if el_now >= 0 else "#8a877f", lw=1.0, alpha=.8, zorder=3)
    dax.plot([sx], [sy], "o", ms=8, color=SUN if el_now >= 0 else "white", mec=SUN if el_now >= 0 else "#8a877f",
             mew=1.4, zorder=4)
    fig.text(cx / W_IN, (Hb - .04) / Hb, "Sun direction", ha="center", va="top", color=INK, fontproperties=fp_lab)
    # radiation
    a2 = strip(7.05, 4.85)
    a2.set_ylim(0, 300)
    for yv in (0, 100, 200):
        a2.axhline(yv, color="#eceae5", lw=.8, zorder=1)
        a2.text(-.08 / 4.85, yv, f"{yv}", transform=a2.get_yaxis_transform(), ha="right", va="center", color=INK2,
                fontproperties=fp_tick)
    xs = np.arange(61) / 4.0
    a2.plot(xs, rad["glw"], color=SKY, lw=2.0, zorder=3)
    a2.plot(xs, rad["sw"], color=SUN, lw=2.0, zorder=3)
    a2.text(5.2, 182, "Heat from sky and clouds", ha="center", va="top", color=SKY, fontproperties=fp_tick,
            zorder=7, path_effects=mm.halo(3.0))
    a2.text(13.95, 72, "Sunlight", ha="right", va="center", color=SUN, fontproperties=fp_tick, zorder=7,
            path_effects=mm.halo(3.0))
    a2.axvline(x_now, color=INK, lw=1.0, alpha=.55, zorder=5)
    for key, col in (("glw", SKY), ("sw", SUN)):
        v = series_at(rad[key], t)
        if np.isfinite(v):
            a2.plot([x_now], [v], "o", ms=6.5, color=col, mec="white", mew=1.0, zorder=6)
    fig.text(7.05 / W_IN, (Hb - .04) / Hb, "At the ground, W/m², area mean", ha="left", va="top", color=INK,
             fontproperties=fp_lab)
    fig.canvas.draw()
    rgb = np.asarray(fig.canvas.buffer_rgba())[..., :3].copy()
    return rgb, fig


def band_layer(t, width, band_px, dial, gate=False):
    rgb, fig = band_rgb(t, width, band_px, dial)
    qa = M.fs.text_gate(fig) if gate else None
    plt.close(fig)
    assert rgb.shape[:2] == (band_px, width), (rgb.shape, band_px, width)
    return rgb, qa


# ---------------------------------------------------------------------------------------------- shared setup
_SETUP = {}


def setup(width):
    if width not in _SETUP:
        terr = Ob.wide_terrain()
        layers = anim_fabric(terr)
        view = dict(VIEW, region=(X0, X1, Y0, Y1))
        g = geometry(terr, view, layers, SS, width)
        lay = build_layout(g, width / W_IN)
        _SETUP[width] = (g, lay, view, terr, layers)
    return _SETUP[width]


def frame_times(sub):
    n = 60 * sub
    return [j / sub for j in range(n + 1)]


def band_height(lay, crop):
    """The band fills the frame to 16:9 (12 x 6.75 in) under the cropped scene."""
    bp = int(round(TOTAL_IN * lay.dpi)) - int(crop[1] - crop[0])
    assert bp >= 1.15 * lay.dpi, (bp, "band too short")
    return bp


def render_frame(g, lay, t, clocks, crop, dial):
    terrain = recolour(g, field_at(t))
    img = compose(lay, terrain, clocks[clock_parts(t)])[crop[0]:crop[1]]
    band, _ = band_layer(t, lay.width, band_height(lay, crop), dial)
    return np.vstack([img, band])


# ---------------------------------------------------------------------------------------------- jobs
def archive(png, rnd):
    """Move an earlier output to previous/<stem>_r<round><suffix>, never overwriting an archived one."""
    PREV.mkdir(parents=True, exist_ok=True)
    if png.exists():
        r = max(rnd - 1, 1)
        while (PREV / f"{png.stem}_r{r}{png.suffix}").exists():
            r += 1
        shutil.move(str(png), PREV / f"{png.stem}_r{r}{png.suffix}")


def keyframes(rnd, strict):
    width = 2400
    t0 = time.time()
    g, lay, view, terr, layers = setup(width)
    t_setup = time.time() - t0
    out = dict(geometry=g.stats, layout=lay.info, setup_s=round(t_setup, 1), scale=SCALE_INFO)
    first = None
    OUT.mkdir(parents=True, exist_ok=True)
    for stem, (hh, mi) in KEYFRAMES.items():
        i = next(k for k, t in enumerate(T2UTC) if (t.hour, t.minute) == (hh, mi))
        parts = clock_parts(float(i))
        t1 = time.time()
        clock = clock_layer(lay, parts)
        terrain = recolour(g, field_at(float(i)))
        img = compose(lay, terrain, clock)
        if first is None:
            first = crop_rows(img, lay.dpi)
            dial = dial_geometry(g.cam)
        band, bqa = band_layer(float(i), lay.width, band_height(lay, first), dial, gate=True)
        img = np.vstack([img[first[0]:first[1]], band])
        dt = time.time() - t1
        png = OUT / f"{stem}.png"
        archive(png, rnd)
        Image.fromarray(img).save(png)
        assert img.shape[:2] == (1350, 2400), img.shape
        f = TF[i]
        el, az = sun_position(T2UTC[i])
        out[stem] = dict(frame=i, mst=M.mst(T2UTC[i]), clock=" ".join(parts), px=[img.shape[1], img.shape[0]],
                         band_text_gate=bqa, sun_el=round(el, 2), sun_az=round(az, 1),
                         frame_s=round(dt, 2), field_min=round(float(f.min()), 1), field_max=round(float(f.max()), 1),
                         below_lo=int((f < SCALE.lo).sum()), above_hi=int((f > SCALE.hi).sum()))
        print(stem, json.dumps(out[stem]), flush=True)
    if strict:
        assert lay.info["text_gate"]["text_artists"] > 0
    qf = OUT / f"qa_round{rnd}.json"
    qf.write_text(json.dumps(out, indent=1, default=str, ensure_ascii=False) + "\n")
    return out


def verify():
    """Recolouring must reproduce make_obliques.render() for the same field and scale (7 am, the a_sw still's scale)."""
    width = 1200                                              # small, for speed; same code path
    terr = Ob.wide_terrain()
    layers = anim_fabric(terr)
    view = dict(VIEW, region=(X0, X1, Y0, Y1))
    t0 = time.time()
    g = geometry(terr, view, layers, SS, width)
    tg = time.time() - t0
    i = M.FR["cold"]
    t = TF[i]
    sc = M.temp_scale([t])
    t0 = time.time()
    mine = recolour(g, t, sc)
    tr = time.time() - t0
    t0 = time.time()
    img, dpx, cam = Ob.render(terr, sc.rgb(Ob.field_on(terr, t)), view, layers=layers, ss=SS, width=width)
    tref = time.time() - t0
    ref = Ob.downsample(img, SS)
    d = np.abs(mine.astype(int) - ref.astype(int))
    res = dict(width=width, geometry_s=round(tg, 1), recolour_s=round(tr, 2), render_s=round(tref, 1),
               max_abs_diff=int(d.max()), mean_abs_diff=round(float(d.mean()), 4),
               px_diff_gt1=int((d.max(2) > 1).sum()), dpx_equal=bool(np.array_equal(np.isfinite(dpx),
                                                                                  np.isfinite(g.dpx))))
    print(json.dumps(res), flush=True)
    return res


_W = {}


def _work(js):
    g, lay, clocks, crop, times, outdir, dial = _W["args"]
    done = []
    for j in js:
        t0 = time.time()
        img = render_frame(g, lay, times[j], clocks, crop, dial)
        Image.fromarray(img).save(outdir / f"{j:05d}.png", compress_level=3)
        done.append(time.time() - t0)
    return done


def frames(sub, workers):
    width = 1920
    t0 = time.time()
    g, lay, view, terr, layers = setup(width)
    t_setup = time.time() - t0
    times = frame_times(sub)
    keys = sorted({clock_parts(t) for t in times})
    t0 = time.time()
    clocks = {k: clock_layer(lay, k) for k in keys}
    t_clocks = time.time() - t0
    probe = compose(lay, recolour(g, field_at(0.0)), clocks[clock_parts(0.0)])
    crop = crop_rows(probe, lay.dpi)
    dial = dial_geometry(g.cam)
    assert int(round(TOTAL_IN * lay.dpi)) == 1080 and width % 2 == 0
    # per-frame timing, single process, before the parallel run
    t0 = time.time()
    for t in (0.0, 30.5, 56.0):
        render_frame(g, lay, t, clocks, crop, dial)
    t_frame = (time.time() - t0) / 3
    if FRAMES.exists():
        shutil.rmtree(FRAMES)
    FRAMES.mkdir(parents=True)
    _W["args"] = (g, lay, clocks, crop, times, FRAMES, dial)
    import multiprocessing as mp
    chunks = [list(range(w, len(times), workers)) for w in range(workers)]
    t0 = time.time()
    with mp.get_context("fork").Pool(workers) as pool:
        per = pool.map(_work, chunks)
    t_all = time.time() - t0
    per = [x for p in per for x in p]
    info = dict(sub=sub, frames=len(times), fps=FPS, workers=workers, width=width, crop_rows=list(map(int, crop)),
                frame_px=[width, int(crop[1] - crop[0]) + band_height(lay, crop)], setup_s=round(t_setup, 1), clocks_s=round(t_clocks, 1),
                clock_labels=len(keys), single_frame_s=round(t_frame, 2),
                worker_frame_s_mean=round(float(np.mean(per)), 2), parallel_wall_s=round(t_all, 1),
                geometry=g.stats, layout=lay.info, scale=SCALE_INFO)
    (OUT / "frames_info.json").write_text(json.dumps(info, indent=1, default=str, ensure_ascii=False) + "\n")
    print(json.dumps(info, default=str), flush=True)
    return info


def ffmpeg():
    return subprocess.run([str(VIDEO_PY), "-I", "-c", "import imageio_ffmpeg as i; print(i.get_ffmpeg_exe())"],
                          check=True, capture_output=True, text=True).stdout.strip()


def encode(poster_t):
    ff = ffmpeg()
    info = json.loads((OUT / "frames_info.json").read_text())
    n = len(list(FRAMES.glob("*.png")))
    assert n == info["frames"], (n, info["frames"])
    pad = f"tpad=start_mode=clone:start_duration={HOLD_S}:stop_mode=clone:stop_duration={HOLD_S}"
    res = {}
    for name, vf, crf in (("night_sw", pad, 18), ("night_sw_web", pad + ",scale=1280:-2:flags=lanczos", WEB_CRF)):
        out = OUT / f"{name}.mp4"
        archive(out, 2) if out.exists() else None
        t0 = time.time()
        subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(FRAMES / "%05d.png"),
                        "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf), "-preset", "slow",
                        "-profile:v", "high", "-movflags", "+faststart", "-an", str(out)], check=True)
        probe = subprocess.run([ff, "-i", str(out)], capture_output=True, text=True).stderr
        line = next(ln for ln in probe.splitlines() if "Video:" in ln)
        res[name] = dict(file=str(out), mb=round(out.stat().st_size / 1e6, 2), encode_s=round(time.time() - t0, 1),
                         stream=line.strip())
    sub = info["sub"]
    j = int(round(poster_t * sub))
    src = FRAMES / f"{j:05d}.png"
    poster = OUT / "night_sw_poster.png"
    archive(poster, 2) if poster.exists() else None
    shutil.copy(src, poster)
    im = Image.open(src).convert("RGB")
    w = 1280
    web = im.resize((w, int(round(im.height * w / im.width / 2) * 2)), Image.LANCZOS)
    web.save(OUT / "night_sw_poster_web.jpg", quality=86, optimize=True, progressive=True, subsampling=0)
    total = (info["frames"] + 2 * HOLD_S * FPS) / FPS
    res.update(poster=str(poster), poster_frame=j, poster_clock=" ".join(clock_parts(poster_t)),
               seconds=round(total, 2))
    (OUT / "encode_info.json").write_text(json.dumps(res, indent=1) + "\n")
    print(json.dumps(res, indent=1), flush=True)
    return res


def check():
    """Pull frames back out of the finished mp4 at chosen clock times and compare them with the PNG frames."""
    ff = ffmpeg()
    info = json.loads((OUT / "frames_info.json").read_text())
    sub = info["sub"]
    chk = OUT / "check"
    chk.mkdir(exist_ok=True)
    out = {}
    for lab, t in (("start_hold", None), ("8pm", 12.0), ("1am", 32.0), ("3_45am", 43.0), ("4_15am", 45.0),
                   ("7am", 56.0)):
        if t is None:
            vid_frame, src = 10, 0
        else:
            src = int(round(t * sub))
            vid_frame = src + int(HOLD_S * FPS)
        png = chk / f"mp4_{lab}.png"
        subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(OUT / "night_sw.mp4"), "-vf",
                        f"select=eq(n\\,{vid_frame})", "-vframes", "1", str(png)], check=True)
        a = np.asarray(Image.open(png).convert("RGB")).astype(int)
        b = np.asarray(Image.open(FRAMES / f"{src:05d}.png").convert("RGB")).astype(int)
        out[lab] = dict(video_frame=vid_frame, source_frame=src, shape=list(a.shape),
                        mean_abs_diff=round(float(np.abs(a - b).mean()), 2),
                        p99_abs_diff=float(np.percentile(np.abs(a - b), 99)))
    (OUT / "check_info.json").write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    return out


def notes():
    """Numbers the README quotes about what the animation shows: hourly region means, and when the calm-cell blocks
    switch on (s.d. of T2 about a linear fit on height, cells above 2,500 m, as in docs/OVERNIGHT_RESULTS.md)."""
    h = D2["HGT"][0].astype(float)
    XC, YC = np.meshgrid(M.XC2, M.YC2)
    city = M.CITY.contains_points(np.c_[XC.ravel(), YC.ravel()]).reshape(XC.shape)
    low = (h < 2300) & ~city
    xm = (X0 + X1) / 2
    reg = {"City (inside the city limits)": city, "Plains below 2,300 m, west half": low & (XC < xm),
           "Plains below 2,300 m, east half": low & (XC >= xm), "Above 3,000 m": h > 3000}
    for nm in ("Pojoaque", "Eldorado", "La Cienega"):
        x, y = M.PLACES[nm]["xy"]
        reg[f"Within 2 km of {nm}"] = np.hypot(XC - x, YC - y) < 2
    hourly = {}
    for i in range(0, 61, 4):
        hourly[M.mst(T2UTC[i], day=False)] = {k: round(float(TF[i][m].mean()), 1) for k, m in reg.items()}
    m = h > 2500
    A = np.c_[h[m], np.ones(m.sum())]
    sd = {}
    for i in range(0, 61, 2):
        c = np.linalg.lstsq(A, TF[i][m], rcond=None)[0]
        sd[M.mst(T2UTC[i], day=False)] = round(float((TF[i][m] - A @ c).std()), 2)
    out = dict(cells={k: int(v.sum()) for k, v in reg.items()}, hourly_mean_f=hourly, block_sd_above_2500m_f=sd,
               scale=SCALE_INFO)
    (OUT / "anim_numbers.json").write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return out


# ============================================================================================== v2
# Moving camera, a sky backdrop that follows the sun, the snow edge, and a second field (heat from the sky and clouds)
# rendered from the same per-frame geometry. The data colours on the block are never changed by the sky.
CAM_END = dict(look_az=48.0, dist=88.0, pitch=15.5)       # dawn end of the slow camera move (start: view a)
SKY_ANCHORS = [  # sun elevation (deg) -> (zenith, horizon) backdrop colours
    (-90.0, "#232c3b", "#3c4659"), (-14.0, "#232c3b", "#3c4659"), (-8.0, "#3d4a60", "#8c7f86"),
    (-4.0, "#6f809b", "#e6b796"), (0.0, "#9fb4cc", "#f4d8bb"), (3.0, "#bcd0e2", "#eef2f5"), (90.0, "#bcd0e2", "#eef2f5")]
SNOW_EDGE = "#ffffff"
FRAMES_SKY = ROOT / "data" / "anim_frames" / "sky_heat_sw"


def ease(x):
    x = float(np.clip(x, 0, 1))
    return x * x * (3 - 2 * x)


def sky_colours(el):
    els = [a[0] for a in SKY_ANCHORS]
    k = int(np.clip(np.searchsorted(els, el) - 1, 0, len(els) - 2))
    w = (el - els[k]) / (els[k + 1] - els[k])
    z = (1 - w) * np.array(to_rgb(SKY_ANCHORS[k][1])) + w * np.array(to_rgb(SKY_ANCHORS[k + 1][1]))
    h = (1 - w) * np.array(to_rgb(SKY_ANCHORS[k][2])) + w * np.array(to_rgb(SKY_ANCHORS[k + 1][2]))
    return z, h


def sky_rows(g, zen, hor):
    """Backdrop colour per supersampled row: zenith at the top, horizon colour at the block's far corner, then fading
    to white by the block's near corner (so the scale bar and the band below stay on white)."""
    r = np.arange(g.Hp, dtype=float) + .5
    far, near = max(g.far_row, 1.0), max(g.near_row, g.far_row + 1.0)
    w = np.clip(r / far, 0, 1) ** .8
    col = (1 - w)[:, None] * zen + w[:, None] * hor
    w2 = np.clip((r - far) / (near - far), 0, 1)[:, None]
    col = col * (1 - w2) + w2
    return col.astype(np.float32)


def cam_at(t, terr):
    """View and framing at output step t: eased from view a (t = 0) toward a closer view of the city and the ski
    basin at dawn (t = 60). The framing keeps the block's near corner (and the scale bar beside it) in the picture."""
    u = ease(t / 60.0)
    v = dict(VIEW, region=(X0, X1, Y0, Y1))
    for k, e in CAM_END.items():
        v[k] = (1 - u) * VIEW[k] + u * e
    ve = v["ve"]
    zf = v["floor_m"] / 1e3 * ve
    pts = [(X0, Y0, zf), (X0 + .2 * (X1 - X0), Y0, zf), (X0, Y0 + .2 * (Y1 - Y0), zf)]
    for n, dx, dy, lift in (("Santa Fe", -4.0, -3.0, 0), ("Santa Fe", 3.0, 0, 0), ("Ski Santa Fe", 0, 0, .5),
                            ("Santa Fe Baldy", 0, 2.0, .9), ("Lake Peak", 2.0, 0, .9)):
        x, y = M.PLACES[n]["xy"]
        z = float(terr.sample(terr.z, np.array([x + dx]), np.array([y + dy]))[0]) / 1e3 * ve + lift
        pts.append((x + dx, y + dy, z))
    if "top" not in _SETUP:                               # the block's highest terrain, so the skyline is never cut
        XX, YY = terr.grid()
        ins = (XX >= X0) & (XX <= X1) & (YY >= Y0) & (YY <= Y1)
        k = np.argmax(np.where(ins, terr.z, -1))
        _SETUP["top"] = (float(XX.ravel()[k]), float(YY.ravel()[k]), float(terr.z.ravel()[k]))
    tx, ty, tz = _SETUP["top"]
    pts.append((tx, ty, tz / 1e3 * ve + .6))
    P = np.array(pts)
    return v, (P[:, 0], P[:, 1], P[:, 2], u)


class Spec:
    """One video: the field through time, its colour scale and key."""
    def __init__(self, name, data, scale, unit, note, key_kw, t0, frames_dir, band=True):
        self.name, self.data, self.scale, self.unit, self.note = name, data, scale, unit, note
        self.key_kw, self.t0, self.frames_dir, self.band = key_kw, t0, frames_dir, band

    def field(self, t):
        k = min(int(np.floor(t)), 59)
        a = t - k
        return (1 - a) * self.data[k] + a * self.data[k + 1]


def lab_ramp(c0, c1, n=256):
    """Colours linear in CIELAB between two sRGB colours: lightness rises evenly (perceptually uniform, readable
    without colour vision)."""
    def to_lab(c):
        c = np.asarray(to_rgb(c))
        lin = np.where(c <= .04045, c / 12.92, ((c + .055) / 1.055) ** 2.4)
        X = lin @ np.array([[.4124, .2126, .0193], [.3576, .7152, .1192], [.1805, .0722, .9505]])
        Xn = np.array([.95047, 1.0, 1.08883])
        f = np.cbrt(X / Xn)
        f = np.where(X / Xn > (6 / 29) ** 3, f, X / Xn / (3 * (6 / 29) ** 2) + 4 / 29)
        return np.array([116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])])

    def to_rgb_(lab):
        L, a, b = lab[:, 0], lab[:, 1], lab[:, 2]
        fy = (L + 16) / 116
        fx, fz = fy + a / 500, fy - b / 200
        d = 6 / 29
        inv = lambda f: np.where(f > d, f ** 3, 3 * d * d * (f - 4 / 29))  # noqa: E731
        X = np.c_[inv(fx) * .95047, inv(fy), inv(fz) * 1.08883]
        lin = X @ np.array([[3.2406, -.9689, .0557], [-1.5372, 1.8758, -.2040], [-.4986, .0415, 1.0570]])
        lin = np.clip(lin, 0, 1)
        return np.where(lin <= .0031308, 12.92 * lin, 1.055 * lin ** (1 / 2.4) - .055)
    a, b = to_lab(c0), to_lab(c1)
    w = np.linspace(0, 1, n)[:, None]
    from matplotlib.colors import ListedColormap
    return ListedColormap(np.clip(to_rgb_((1 - w) * a + w * b), 0, 1), name="sky_heat"), (a, b)


SKY_CMAP, SKY_CMAP_LAB = lab_ramp("#26303f", "#eceff3")


def glw_specs():
    """Heat from the sky and clouds (GLW): the raw field and the field relative to the clear-sky value at each
    height. The clear-sky profile is one straight line on model height fitted to every cell of the outputs from
    5 to 8 am, when the sky is clear everywhere (height explains 98-99 % of GLW then)."""
    rad = rad_series()
    glw = rad["glw_field"].copy()
    h = D2["HGT"][0].astype(float) / 1e3
    clear = list(range(48, 61))
    A = np.c_[np.tile(h.ravel(), len(clear)), np.ones(h.size * len(clear))]
    coef = np.linalg.lstsq(A, glw[clear].reshape(-1), rcond=None)[0]
    rel = glw - (coef[0] * h + coef[1])[None]
    info = dict(clear_fit_w_per_km=round(float(coef[0]), 2), clear_fit_at_0km=round(float(coef[1]), 1),
                clear_fit_frames="5:00-8:00 am MST")
    out = {}
    for mode, arr in (("raw", glw), ("rel", rel)):
        v = arr[1:]
        lo_p, hi_p = np.percentile(v, [.5, 99.5])
        step = 25.0 if mode == "raw" else 20.0
        lo, hi = float(np.floor(lo_p / step) * step), float(np.ceil(hi_p / step) * step)
        sc = M.Scale("viridis", lo, hi, 50 if mode == "raw" else 20, "W/m²")
        sc.cmap = SKY_CMAP
        info[mode] = dict(p0_5=round(float(lo_p), 1), p99_5=round(float(hi_p), 1), lo=lo, hi=hi,
                          min=round(float(v.min()), 1), max=round(float(v.max()), 1),
                          below=int((v < lo).sum()), above=int((v > hi).sum()))
        note = ("dark: clear sky · pale: cloud · heights ×2" if mode == "raw" else
                "above clear sky at that height · pale: cloud")
        unit = "W/m²" if mode == "raw" else "+W/m²"
        kk = dict(saturate_lo=bool((v < lo).any()), saturate_hi=bool((v > hi).any()))
        if mode == "rel":
            kk["fmt"] = lambda x: "0" if x == 0 else M.minus(f"{x:+g}")
        out[mode] = Spec("sky_heat_sw", arr, sc, unit, note, kk, 1.0, FRAMES_SKY)
    return out, info


FRAMES_NWS = ROOT / "data" / "anim_frames" / "night_sw_nws"


def temp_spec_nws():
    """The same temperature video in the NWS NDFD temperature classes (web/v2/nws_colors.json, as
    make_stills.temp_scale(kind="nws")): stepped classes covering every value of the night, no 32 F mark."""
    sc = M.temp_scale([TF], "nws")
    return Spec("night_sw_nws", TF, sc, "°F", "NWS colours · times MST · heights ×2", dict(), 0.0, FRAMES_NWS)


def temp_spec():
    return Spec("night_sw", TF, SCALE, "°F", KEY_NOTE,
                dict(label_ink=True, saturate_lo=SCALE_INFO["cells_below"] > 0,
                     saturate_hi=SCALE_INFO["cells_above"] > 0), 0.0, FRAMES)


_SNOWSEG = {}


def snow_segments(i):
    """Edge of the snow cover (model SNOWC = 0.5) at output i, on the 100 m fine grid after light smoothing (sigma
    0.7 cells), loops shorter than 1 km dropped; display generalisation of the 333 m cells."""
    if i not in _SNOWSEG:
        sc = np.load(RAD_NPZ)["SNOWC"][i].astype(float)
        fine, xs, ys = M.fine_field(G2, gaussian_filter(sc, .7))
        _SNOWSEG[i] = cm.contour_lines(xs, ys, fine, .5, min_len=1.0)
    return _SNOWSEG[i]


def draw_places_pref(ax, cam, dpx, pts, prefs):
    """make_obliques.draw_places, but each label first tries the side it had in the first frame, so labels do not
    hop as the camera moves."""
    from matplotlib.transforms import Bbox
    marks = []
    H, W = dpx.shape
    for n, x, y, kind in pts:
        u, v, dep = Ob.to_screen(cam, x, y, Ob.surface_z(cam, x, y))
        if 0 <= u[0] < W and 0 <= v[0] < H and Ob.visible(cam, dpx, u, v, dep, rel=.006, absol=.08)[0]:
            m, ms = Ob.STYLE[kind]
            ms = ms * .9 + 1.2
            ax.plot([u[0] / cam["ss"]], [v[0] / cam["ss"]], marker=m, ms=ms, color=INK, mec="white", mew=1.0,
                    ls="none", zorder=19)
            marks.append((n, float(u[0] / cam["ss"]), float(v[0] / cam["ss"]), kind, ms))
    fig = ax.figure
    fig.canvas.draw()
    boxes = {}
    for n, u, v, kind, ms in marks:
        cx, cy = ax.transData.transform((u, v))
        r = ms / 2 * fig.dpi / 72 + 2
        boxes[n] = Bbox.from_extents(cx - r, cy - r, cx + r, cy + r)
    chosen = {}
    for n, u, v, kind, ms in marks:
        fp = mm.font(16.0, "SemiBold") if kind == "city" else mm.font(13.6)
        offs = ([prefs[n]] if n in prefs else []) + list(cm.OFFSETS)
        tx = cm.place_label(ax, n, u, v, fp, INK, halo_fx=mm.halo(3.2), offsets=offs,
                            avoid=[b for o, b in boxes.items() if o != n])
        if tx is not None:
            chosen[n] = (float(tx.xyann[0]), float(tx.xyann[1]), tx.get_ha(), tx.get_va())
    return chosen


def scale_bar_edge(ax, cam, km, side=None):
    """make_obliques.scale_bar_3d, except that the edge beside the near corner can be fixed (side +1 or -1), so the
    bar does not jump to the other edge while the camera turns. Returns (info, side used)."""
    rx0, rx1, ry0, ry1 = cam["region"]
    corners = [(rx0, ry0), (rx1, ry0), (rx1, ry1), (rx0, ry1)]
    deps = [cam["proj"](np.array([x]), np.array([y]), np.array([cam["zf"]]))[2][0] for x, y in corners]
    c = int(np.argmin(deps))
    p0 = np.array(corners[c])
    best = None
    for sd in ((side,) if side else (1, -1)):
        e = np.array(corners[(c + sd) % 4]) - p0
        L = np.hypot(*e)
        a_ = Ob.to_screen(cam, *(p0 + e * .08), cam["zf"])
        b_ = Ob.to_screen(cam, *(p0 + e * .08 + e / L), cam["zf"])
        ang = abs(np.degrees(np.arctan2(b_[1][0] - a_[1][0], b_[0][0] - a_[0][0])))
        ang = min(ang, 180 - ang)
        if best is None or ang < best[0]:
            best = (ang, e / L, L, sd)
    _, ed, L, sd = best
    s0 = p0 + ed * .06 * L
    la0, ph0 = M.PM(s0[0] * 1e3, s0[1] * 1e3, inverse=True)
    la1, ph1 = M.PM((s0[0] + ed[0]) * 1e3, (s0[1] + ed[1]) * 1e3, inverse=True)
    per = M.pdm.GEOD.inv(la0, ph0, la1, ph1)[2] / 1e3
    proj_km = km / per
    s1 = s0 + ed * proj_km
    lon0, lat0 = M.PM(s0[0] * 1e3, s0[1] * 1e3, inverse=True)
    lon1, lat1 = M.PM(s1[0] * 1e3, s1[1] * 1e3, inverse=True)
    ground = M.pdm.GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3
    assert abs(ground - km) / km < .002, (ground, km)
    u0, v0, _ = Ob.to_screen(cam, *s0, cam["zf"])
    u1, v1, _ = Ob.to_screen(cam, *s1, cam["zf"])
    ss = cam["ss"]
    P0, P1 = np.array([u0[0], v0[0]]) / ss, np.array([u1[0], v1[0]]) / ss
    d = P1 - P0
    nrm = np.array([-d[1], d[0]]) / np.hypot(*d)
    if nrm[1] < 0:
        nrm = -nrm
    off = nrm * 16
    A, B = P0 + off, P1 + off
    ax.plot([A[0], B[0]], [A[1], B[1]], color=INK2, lw=1.8, solid_capstyle="butt", zorder=25)
    for P in (A, B):
        ax.plot([P[0], P[0] - nrm[0] * 6], [P[1], P[1] - nrm[1] * 6], color=INK2, lw=1.2, zorder=25)
    mid = (A + B) / 2 + nrm * 22
    rot = -np.degrees(np.arctan2(d[1], d[0]))
    rot = rot - 180 if rot > 90 else rot + 180 if rot < -90 else rot
    ax.text(mid[0], mid[1], f"{km:g} km", ha="center", va="center", rotation=rot, rotation_mode="anchor",
            color=INK2, fontproperties=mm.font(12.8), zorder=25)
    return dict(km=km, ground_km=round(ground, 4), side=sd), sd


def overlay_v2(g, t, spec, prefs, dpi, gate=False):
    """Everything drawn over the block for one frame and one video: key band with the clock, roads and city limits,
    snow edge, place labels, scale bar, north arrow. RGBA over the scene canvas."""
    Hi, Wi = g.Hp // g.ss, g.Wp // g.ss
    band_px = int(round((TOP_IN + KEY_BH + .1) * dpi))
    Htot = band_px + Hi
    H = (Htot + 1e-6) / dpi
    fig = plt.figure(figsize=(W_IN, H), dpi=dpi)
    fig.patch.set_alpha(0)
    vec = Ob.north_vector(g.cam)
    key_band(fig, H - TOP_IN, vec, spec.key_kw, spec.scale, spec.unit, spec.note)
    cax = inch_axes(fig, 0, 0, W_IN, H)
    fp, xs = clock_slots(fig, CLOCK_X_IN, 0.0, dpi)
    draw_clock(cax, clock_parts(t), xs, fp, H - TOP_IN - .6)
    ax = inch_axes(fig, 0, 0, W_IN, Hi / dpi)
    ax.set_xlim(0, Wi)
    ax.set_ylim(Hi, 0)
    Ob.draw_vectors(ax, g.cam, g.dpx, close=False)
    i = int(np.floor(t + .5))
    segs = []
    for sg in snow_segments(max(i, 1)):
        segs += Ob.draped_runs(g.cam, g.dpx, sg, .03, lift_m=6.0)
    from matplotlib.collections import LineCollection
    ax.add_collection(LineCollection(segs, colors=[(1, 1, 1, .95)], linewidths=1.1, linestyles=[(0, (2.2, 1.6))],
                                     zorder=9))
    chosen = draw_places_pref(ax, g.cam, g.dpx, Ob.place_points(LABELS), prefs)
    sb, side = scale_bar_edge(ax, g.cam, 5.0, prefs.get("_scale_side"))
    chosen["_scale_side"] = side
    qa = None
    try:
        qa = M.fs.text_gate(fig)
    except AssertionError as e:
        if gate:
            raise
        qa = {"FAIL": str(e)[:300]}
    fig.canvas.draw()
    rgba = np.asarray(fig.canvas.buffer_rgba()).copy()
    plt.close(fig)
    return rgba, band_px, chosen, qa, sb


def frame_v2(t, specs, width, st, gate=False):
    """All videos' frames at output step t from ONE geometry: {spec name: RGB uint8 1080 (or 1350) x width}."""
    terr, layers, Hp0, prefs, crop, dial = st["terr"], st["layers"], st["Hp0"], st["prefs"], st["crop"], st["dial"]
    view, framing = cam_at(t, terr)
    if st.get("fill"):                                   # no-band layout: framed to the whole block's height in
        fx, fy, fz, _ = framing                           # every frame (u = 0); the camera itself still turns,
        g = geometry(terr, view, layers, SS, width, framing=(fx, fy, fz, 0.0), Hp_fixed=Hp0, fill=True)  # nears, tilts
    else:
        g = geometry(terr, view, layers, SS, width, framing=framing if t > 0 else None,
                     Hp_fixed=Hp0 if t > 0 else None)
    el, _ = sun_position(t_utc(t))
    sky = sky_colours(el)
    out, qas = {}, {}
    for spec in specs:
        if t < spec.t0 - 1e-9:
            continue
        terrain = recolour(g, spec.field(t), spec.scale, sky)
        rgba, band_px, chosen, qa, sb = overlay_v2(g, t, spec, prefs, width / W_IN, gate=gate)
        Hi, Wi = terrain.shape[:2]
        canvas = np.full((band_px + Hi, width, 3), 255.0, np.float32)
        canvas[band_px:band_px + Hi, :Wi] = terrain
        canvas = np.clip(np.rint(over(canvas, rgba)), 0, 255).astype(np.uint8)[crop[0]:crop[1]]
        if not spec.band:                                 # v3 temperature: the scene fills the frame, no band
            assert canvas.shape[0] == int(round(TOTAL_IN * width / W_IN)), canvas.shape
            out[spec.name] = canvas
            qas[spec.name] = dict(overlay=qa, band=None, chosen=chosen, scale_bar=sb)
            continue
        bp = int(round(TOTAL_IN * width / W_IN)) - canvas.shape[0]
        band, bqa = band_layer(t, width, bp, dial_geometry(g.cam), gate=gate)   # the dial follows the camera
        out[spec.name] = np.vstack([canvas, band])
        qas[spec.name] = dict(overlay=qa, band=bqa, chosen=chosen, scale_bar=sb)
    return out, qas, g


def setup_v2(width, specs):
    """Frame 0 fixes the picture size, the label sides and the crop; the dial follows the camera at t = 0."""
    terr = Ob.wide_terrain()
    layers = anim_fabric(terr)
    view, _ = cam_at(0.0, terr)
    g0 = geometry(terr, view, layers, SS, width)
    st = dict(terr=terr, layers=layers, Hp0=g0.Hp, prefs={}, dial=dial_geometry(g0.cam))
    dpi = width / W_IN
    ref = temp_spec()                                     # label sides and crop always from the house video, so
    rgba, band_px, chosen, qa, sb = overlay_v2(g0, 0.0, ref, {}, dpi, gate=True)   # every version shares one layout
    st["prefs"] = chosen
    Hi = g0.Hp // g0.ss
    probe = np.full((band_px + Hi, width, 3), 255.0, np.float32)
    probe[band_px:band_px + Hi] = recolour(g0, ref.field(0.0), ref.scale)
    probe = np.clip(np.rint(over(probe, rgba)), 0, 255).astype(np.uint8)
    st["crop"] = crop_rows(probe, dpi)
    return st


def setup_v3(width):
    """No-band layout for the temperature videos (v3): the scene takes the whole frame under the key band, 12 x 6.75
    in, framed to the block's height (the block's side corners run a little off the edges)."""
    terr = Ob.wide_terrain()
    layers = anim_fabric(terr)
    dpi = width / W_IN
    band_px = int(round((TOP_IN + KEY_BH + .1) * dpi))
    Htot = int(round(TOTAL_IN * dpi))
    Hp = (Htot - band_px) * SS
    view, framing = cam_at(0.0, terr)
    g0 = geometry(terr, view, layers, SS, width, framing=framing, Hp_fixed=Hp, fill=True)
    st = dict(terr=terr, layers=layers, Hp0=Hp, prefs={}, dial=None, fill=True, crop=(0, Htot))
    rgba, bp, chosen, qa, sb = overlay_v2(g0, 0.0, temp_spec(), {}, dpi, gate=True)
    assert bp == band_px and rgba.shape[0] == Htot, (bp, band_px, rgba.shape)
    st["prefs"] = chosen
    return st


def specs_v3():
    a, b = temp_spec(), temp_spec_nws()
    a.band = b.band = False
    return [b, a]                                         # NWS first (the site's default)


def keyframes_v3(rnd):
    width = 2400
    t0 = time.time()
    specs = specs_v3()
    st = setup_v3(width)
    out = dict(setup_s=round(time.time() - t0, 1), prefs=st["prefs"])
    keys = {"6pm_sat": 4.0, "9pm_sat": 16.0, "1am_sun": 32.0, "4am_sun": 44.0, "6_30am_sun": 54.0,
            "7am_sun": 56.0, "7_30am_sun": 58.0}
    for lab, t in keys.items():
        t1 = time.time()
        imgs, qas, g = frame_v2(t, specs, width, st, gate=True)
        for name, img in imgs.items():
            png = OUT / (f"key_{lab}_nws.png" if name.endswith("_nws") else f"key_{lab}.png")
            archive(png, rnd)
            Image.fromarray(img).save(png)
            assert img.shape[:2] == (1350, 2400), img.shape
        out[lab] = dict(t=t, seconds_both=round(time.time() - t1, 2),
                        qa={k: dict(overlay=v["overlay"], scale_bar=v["scale_bar"]) for k, v in qas.items()})
        print(lab, json.dumps(out[lab], default=str)[:300], flush=True)
    (OUT / f"qa_v3_round{rnd}.json").write_text(json.dumps(out, indent=1, default=str, ensure_ascii=False) + "\n")
    return out


def frames_v3(sub, workers):
    width = 1920
    specs = specs_v3()
    t0 = time.time()
    st = setup_v3(width)
    t_setup = time.time() - t0
    t0 = time.time()
    for t in (0.0, 30.5, 59.0):
        frame_v2(t, specs, width, st)
    t_frame = (time.time() - t0) / 3
    n = 60 * sub + 1
    est = n * t_frame / workers / 60
    info = dict(sub=sub, workers=workers, single_frame_both_s=round(t_frame, 2), setup_s=round(t_setup, 1),
                estimated_wall_min=round(est, 1), prefs=st["prefs"], layout="v3: no band, scene fills 1920 x 1080")
    print(json.dumps(info, default=str), flush=True)
    assert est < 60, est
    for spec in specs:
        if spec.frames_dir.exists():
            shutil.rmtree(spec.frames_dir)
        spec.frames_dir.mkdir(parents=True)
    _W2["args"] = (width, specs, st, sub)
    import multiprocessing as mp
    chunks = [list(range(w, n, workers)) for w in range(workers)]
    t0 = time.time()
    with mp.get_context("fork").Pool(workers) as pool:
        res = [r for rr in pool.map(_work_v2, chunks) for r in rr]
    info.update(parallel_wall_s=round(time.time() - t0, 1),
                worker_frame_s_mean=round(float(np.mean([r["s"] for r in res])), 2),
                overlay_gate_fails=sum(len(r["fails"]) for r in res),
                frames={s.name: len(list(s.frames_dir.glob("*.png"))) for s in specs})
    (OUT / "frames_v3_info.json").write_text(json.dumps(info, indent=1, default=str, ensure_ascii=False) + "\n")
    print(json.dumps(info, default=str), flush=True)
    return info


def keyframes_v2(rnd, glw_modes=("raw", "rel"), nws_only=False):
    width = 2400
    gspecs, ginfo = glw_specs()
    t0 = time.time()
    specs = [temp_spec()] + [gspecs[m] for m in glw_modes]
    if nws_only:
        specs, glw_modes = [temp_spec_nws()], ()
    st = setup_v2(width, specs)
    out = dict(setup_s=round(time.time() - t0, 1), glw=ginfo, prefs=st["prefs"], crop=list(map(int, st["crop"])))
    OUT.mkdir(parents=True, exist_ok=True)
    keys = {"6pm_sat": 4.0, "9pm_sat": 16.0, "1am_sun": 32.0, "3_30am_sun": 42.0, "4am_sun": 44.0, "6am_sun": 52.0,
            "7am_sun": 56.0, "7_30am_sun": 58.0}
    for lab, t in keys.items():
        t1 = time.time()
        for m in glw_modes:                              # each GLW mode is its own spec name
            gspecs[m].name = f"sky_heat_sw_{m}" if len(glw_modes) > 1 else "sky_heat_sw"
        imgs, qas, g = frame_v2(t, specs, width, st, gate=True)
        dt = time.time() - t1
        for name, img in imgs.items():
            stem = ("key_" if name == "night_sw" else f"key_{name.replace('sky_heat_sw', 'sky')}_") + lab
            if name == "night_sw_nws":
                stem = f"key_{lab}_nws"
            png = OUT / f"{stem}.png"
            archive(png, rnd)
            Image.fromarray(img).save(png)
            assert img.shape[:2] == (1350, 2400), img.shape
        el, az = sun_position(t_utc(t))
        out[lab] = dict(t=t, seconds_all_videos=round(dt, 2), sun_el=round(el, 2), sun_az=round(az, 1),
                        qa={k: dict(overlay=v["overlay"], band=v["band"], scale_bar=v["scale_bar"]) for k, v in
                            qas.items()})
        print(lab, json.dumps(out[lab], default=str)[:400], flush=True)
    (OUT / f"qa_v2_round{rnd}.json").write_text(json.dumps(out, indent=1, default=str, ensure_ascii=False) + "\n")
    return out


_W2 = {}


def _work_v2(js):
    width, specs, st, sub = _W2["args"]
    res = []
    for j in js:
        t = j / sub
        t1 = time.time()
        imgs, qas, _ = frame_v2(t, specs, width, st)
        for spec in specs:
            if spec.name in imgs:
                k = j - int(round(spec.t0 * sub))
                Image.fromarray(imgs[spec.name]).save(spec.frames_dir / f"{k:05d}.png", compress_level=3)
        res.append(dict(j=j, s=round(time.time() - t1, 2),
                        fails=[k for k, v in qas.items() if (v["overlay"] or {}).get("FAIL")]))
    return res


def frames_v2(sub, workers, glw_mode, measure_only=False, only=None):
    width = 1920
    gspecs, ginfo = glw_specs()
    specs = [temp_spec(), gspecs[glw_mode]]
    if only == "nws":
        specs = [temp_spec_nws()]
    t0 = time.time()
    st = setup_v2(width, specs)
    t_setup = time.time() - t0
    t0 = time.time()
    for t in (0.0, 30.5, 59.0):
        frame_v2(t, specs, width, st)
    t_frame = (time.time() - t0) / 3
    n = 60 * sub + 1
    est = n * t_frame / workers / 60
    info = dict(sub=sub, workers=workers, single_frame_both_videos_s=round(t_frame, 2), setup_s=round(t_setup, 1),
                estimated_wall_min=round(est, 1), glw_mode=glw_mode, glw=ginfo, prefs=st["prefs"],
                crop=list(map(int, st["crop"])))
    print(json.dumps(info, default=str), flush=True)
    if measure_only:
        return info
    assert est < 60, ("camera move would exceed 60 min", est)
    for spec in specs:
        if spec.frames_dir.exists():
            shutil.rmtree(spec.frames_dir)
        spec.frames_dir.mkdir(parents=True)
    _W2["args"] = (width, specs, st, sub)
    import multiprocessing as mp
    chunks = [list(range(w, n, workers)) for w in range(workers)]
    t0 = time.time()
    with mp.get_context("fork").Pool(workers) as pool:
        res = [r for rr in pool.map(_work_v2, chunks) for r in rr]
    info.update(parallel_wall_s=round(time.time() - t0, 1), worker_frame_s_mean=round(float(np.mean([r["s"] for r in
                res])), 2), overlay_gate_fails=sum(len(r["fails"]) for r in res),
                fail_frames=[r["j"] for r in res if r["fails"]][:50],
                frames={s.name: len(list(s.frames_dir.glob("*.png"))) for s in specs})
    (OUT / ("frames_v2_info.json" if only is None else f"frames_v2_{only}_info.json")).write_text(json.dumps(info, indent=1, default=str, ensure_ascii=False) + "\n")
    print(json.dumps(info, default=str), flush=True)
    return info


VIDEOS = {"night_sw": (FRAMES, 0.0), "sky_heat_sw": (FRAMES_SKY, 1.0), "night_sw_nws": (FRAMES_NWS, 0.0)}


def encode_v2(poster_t=56.0, names=("night_sw", "sky_heat_sw")):
    ff = ffmpeg()
    info = json.loads((OUT / "frames_v2_info.json").read_text())
    sub = info["sub"]
    pad = f"tpad=start_mode=clone:start_duration={HOLD_S}:stop_mode=clone:stop_duration={HOLD_S}"
    res = {}
    for name in names:
        fdir, t0 = VIDEOS[name]
        nfr = len(list(fdir.glob("*.png")))
        for suffix, vf, crf in (("", pad, 18), ("_web", pad + ",scale=1280:-2:flags=lanczos", WEB_CRF)):
            out = OUT / f"{name}{suffix}.mp4"
            archive(out, 2)
            t1 = time.time()
            subprocess.run([ff, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(fdir / "%05d.png"),
                            "-vf", vf, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", str(crf), "-preset", "slow",
                            "-profile:v", "high", "-movflags", "+faststart", "-an", str(out)], check=True)
            probe = subprocess.run([ff, "-i", str(out)], capture_output=True, text=True).stderr
            line = next(ln for ln in probe.splitlines() if "Video:" in ln)
            res[f"{name}{suffix}"] = dict(file=str(out), mb=round(out.stat().st_size / 1e6, 2),
                                          encode_s=round(time.time() - t1, 1), stream=line.strip(), frames=nfr,
                                          seconds=round((nfr + 2 * HOLD_S * FPS) / FPS, 2))
        j = int(round((poster_t - t0) * sub))
        src = fdir / f"{j:05d}.png"
        poster = OUT / f"{name}_poster.png"
        archive(poster, 2)
        shutil.copy(src, poster)
        im = Image.open(src).convert("RGB")
        im.resize((1280, 720), Image.LANCZOS).save(OUT / f"{name}_poster_web.jpg", quality=86, optimize=True,
                                                    progressive=True, subsampling=0)
        res[name + "_poster"] = dict(file=str(poster), clock=" ".join(clock_parts(poster_t)))
    f = OUT / "encode_v2_info.json"
    old = json.loads(f.read_text()) if f.exists() else {}
    old.update(res)
    f.write_text(json.dumps(old, indent=1) + "\n")
    print(json.dumps(res, indent=1), flush=True)
    return res


def check_v2(names=("night_sw", "sky_heat_sw")):
    ff = ffmpeg()
    sub = json.loads((OUT / "frames_v2_info.json").read_text())["sub"]
    chk = OUT / "check"
    chk.mkdir(exist_ok=True)
    f = OUT / "check_v2_info.json"
    out = json.loads(f.read_text()) if f.exists() else {}
    for name in names:
        fdir, t0 = VIDEOS[name]
        for lab, t in (("hold", None), ("8pm", 12.0), ("1am", 32.0), ("3_45am", 43.0), ("6_30am", 54.0),
                       ("7_45am", 59.0)):
            src = 0 if t is None else int(round((t - t0) * sub))
            vf_ = 10 if t is None else src + int(HOLD_S * FPS)
            png = chk / f"{name}_mp4_{lab}.png"
            subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(OUT / f"{name}.mp4"), "-vf",
                            f"select=eq(n\\,{vf_})", "-vframes", "1", str(png)], check=True)
            a = np.asarray(Image.open(png).convert("RGB")).astype(int)
            b = np.asarray(Image.open(fdir / f"{src:05d}.png").convert("RGB")).astype(int)
            out[f"{name}_{lab}"] = dict(video_frame=vf_, source_frame=src, shape=list(a.shape),
                                        mean_abs_diff=round(float(np.abs(a - b).mean()), 2))
    f.write_text(json.dumps(out, indent=1) + "\n")
    print(json.dumps(out, indent=1))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keyframes", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--frames", action="store_true")
    ap.add_argument("--encode", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--notes", action="store_true")
    ap.add_argument("--v2keys", action="store_true")
    ap.add_argument("--v2frames", action="store_true")
    ap.add_argument("--v2measure", action="store_true")
    ap.add_argument("--v2encode", action="store_true")
    ap.add_argument("--v2check", action="store_true")
    ap.add_argument("--glw-mode", default="rel", choices=["raw", "rel"])
    ap.add_argument("--glw-modes", default="raw,rel")
    ap.add_argument("--nws", action="store_true", help="v2 stages for the NWS-colour temperature video only")
    ap.add_argument("--v3keys", action="store_true", help="temperature videos without the band: key frames")
    ap.add_argument("--v3frames", action="store_true", help="temperature videos without the band: all frames")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--strict", action="store_true")
    ap.add_argument("--sub", type=int, default=8)
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--poster", type=float, default=56.0, help="poster at this output step (56 = 7 am Sun)")
    a = ap.parse_args()
    M.fs.configure(18)
    if a.verify:
        verify()
    if a.keyframes:
        keyframes(a.round, a.strict)
    if a.frames:
        frames(a.sub, a.workers)
    if a.encode:
        encode(a.poster)
    if a.check:
        check()
    if a.notes:
        notes()
    if a.v3keys:
        keyframes_v3(a.round)
    if a.v3frames:
        frames_v3(a.sub, a.workers)
    if a.v2keys:
        keyframes_v2(a.round, tuple(a.glw_modes.split(",")), nws_only=a.nws)
    if a.v2measure:
        frames_v2(a.sub, a.workers, a.glw_mode, measure_only=True)
    if a.v2frames:
        frames_v2(a.sub, a.workers, a.glw_mode, only="nws" if a.nws else None)
    names = ("night_sw_nws",) if a.nws else ("night_sw", "sky_heat_sw")
    if a.v2encode:
        encode_v2(a.poster, names)
    if a.v2check:
        check_v2(names)


if __name__ == "__main__":
    main()
