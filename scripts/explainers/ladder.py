"""Resolution ladder: one smooth zoom from HRRR's 3 km grid over northern New Mexico to the WOOF 1 km outer grid, the
333 m inner grid, and a 5 km box of 30 m terrain at Santa Fe.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/explainers/ladder.py [--round N] [--keys-only]
        [--workers 8]

Writes figures/explainers/ladder.mp4 (1920 x 1080, 30 fps, 20 s) and key frames ladder_k1_3km.png ...
ladder_k4_30m.png (2400 x 1350). Earlier renders move to figures/explainers/previous/ with a round suffix.

What is drawn (computed here from the files at render time):
  - Each grid's own terrain, one flat facet per cell: the cell's height gradient on its own grid lights it (sun from
    the north-west, 42 deg up), coloured with the project's warm relief (plot_domain.relief_rgb: pale warm shade
    with a faint height tint, as figures/domain_relief.png). Cells are sampled nearest-cell,
    so the cell size is what you see; faint white cell edges fade in once a cell is wider than about 10 px.
  - HRRR 3 km: the HGT:surface record of hrrr.t00z.wrfsfcf00 (00 UTC 6 Dec 2026 = 5 pm MST Sat 5 Dec), fetched by
    scripts/explainers/fetch_hrrr_hgt.py, drawn in HRRR's own Lambert grid (its cells are squares in that
    projection, turned about 5 deg against the WOOF grid).
  - WOOF 1 km and 333 m: HGT of the reference run (pilot/overnight/t1-bref, static fields).
  - 30 m terrain: data/nest_stills/dem30_model_proj.npz (Terrarium tiles sampled at 30 m on the model projection).
  - Everything is shown on the WOOF Lambert projection; north is up at the domain centre. Scale bar is ground km at
    the view centre (geodesic check).
  - The vertical exaggeration of the shading rises with cell size (a cartographic choice so that coarse grids are
    not flat grey); it does not change which cell is where.
Frames are drawn at 2x and box-filtered down (anti-aliasing). Text: Inter, white halos; a text gate checks every
label lies inside the frame and no two labels overlap.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "nest_stills"))
import make_stills as ms  # noqa: E402  (projection, grids, 30 m DEM, places, warm ramp; not edited)

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

pdm, mm = ms.pdm, ms.mm
OUT = ROOT / "figures" / "explainers"
PREV = OUT / "previous"
HGT_WIDE = ROOT / "data" / "explainers" / "hrrr_hgt_nm.npz"
RUN = ROOT / "pilot" / "overnight" / "t1-bref"
FONT_DIR = Path("/home/christopherren/aeromancy_p1b_figures_20261020/fonts")
FFMPEG_PY = Path("/home/christopherren/sw_rain_2026/.venv_video/bin/python")
FPS, W, H = 30, 1920, 1080
SS = 2                                           # supersampling factor
INK, INK2 = (26, 26, 26), (85, 85, 80)
SUN_AZ, SUN_ALT = 315.0, 42.0
ZF = {"hrrr": 4.5, "d01": 3.2, "d02": 2.4, "dem": 1.6}   # shading exaggeration per grid (see docstring)
VEIL = .42                                        # white veil over the grids outside the domain in focus
BOX_KM = 5.0                                      # ground km, side of the last box
BOX_OFF = (1.6, -0.6)                             # proj km from the Plaza to the box centre: Plaza inside, foothills east


# ---------------------------------------------------------------------------------------------- grids
class Layer:
    """A grid of flat-shaded cells. frac(X, Y) -> fractional (row, col) of model-projection km points."""

    def __init__(self, name, z, x0, y0, dx, sy, zf, poly=None):
        self.name, self.dx, self.sy, self.x0, self.y0, self.poly = name, dx, sy, x0, y0, poly
        self.z = np.asarray(z, float)
        north_first = self.z if sy < 0 else self.z[::-1]
        s = pdm.hillshade(north_first, dx * 1e3, az=SUN_AZ, alt=SUN_ALT, zf=zf)
        s = s if sy < 0 else s[::-1]
        self.rgb = pdm.relief_rgb(self.z, s).astype(np.float32)        # the project's warm relief (plot_domain)
        self.shape = self.z.shape

    def frac(self, X, Y):
        if self.poly is not None:
            X, Y = poly_eval(self.poly[0], X, Y), poly_eval(self.poly[1], X, Y)
        return (Y - self.y0) / (self.sy * self.dx), (X - self.x0) / self.dx

    def sample(self, X, Y, cell_px):
        fi, fj = self.frac(X, Y)
        ny, nx = self.shape
        ii, jj = np.rint(fi).astype(np.int32), np.rint(fj).astype(np.int32)
        valid = (ii >= 0) & (ii < ny) & (jj >= 0) & (jj < nx)
        rgb = self.rgb[np.clip(ii, 0, ny - 1), np.clip(jj, 0, nx - 1)]
        a = float(np.clip((cell_px - 9.0) / 18.0, 0, 1)) * .55       # cell edges fade in with cell size on screen
        if a > 0:
            lw = 1.0 * SS / 2                                       # half line width in supersampled px
            du = np.abs(((fi + .5) % 1.0) - .5)                     # 0 at the cell centre, .5 on an edge
            dv = np.abs(((fj + .5) % 1.0) - .5)
            edge = ((.5 - np.maximum(du, dv)) * cell_px * SS < lw)
            rgb = np.where(edge[..., None], rgb * (1 - a) + a, rgb)
        return rgb, valid


def poly_terms(X, Y):
    return [np.ones_like(X), X, Y, X * X, X * Y, Y * Y, X ** 3, X * X * Y, X * Y * Y, Y ** 3]


def poly_eval(c, X, Y):
    out = np.zeros_like(X)
    for ci, t in zip(c, poly_terms(X, Y)):
        out = out + ci * t
    return out


def build_layers():
    w = np.load(HGT_WIDE)
    meta = json.loads(str(w["meta"]))
    assert meta["record"].startswith("HGT:surface") and meta["grid"]["DxInMetres"] == 3000.0, meta
    gw = ms.Grid("HRRR wide", w["lat"], w["lon"], ms.HRRR_PROJ, 3.0)
    # the wide crop must be the same grid and heights as the project's HRRR file (data/hrrr, HGT at f00)
    hr = ms.HR
    d = np.hypot(w["lat"] - hr["lat"][0, 0], w["lon"] - hr["lon"][0, 0])
    i0, j0 = np.unravel_index(np.argmin(d), d.shape)
    sub = w["hgt"][i0:i0 + hr["hgt"].shape[0], j0:j0 + hr["hgt"].shape[1]]
    assert sub.shape == hr["hgt"].shape and np.abs(sub - hr["hgt"]).max() < .01, "wide HRRR crop != data/hrrr"
    # PM km -> HRRR projection km, as a cubic fitted over the widest view (checked to < 15 m)
    XX, YY = np.meshgrid(np.linspace(-300, 300, 61), np.linspace(-190, 190, 39))
    lon, lat = ms.PM(XX * 1e3, YY * 1e3, inverse=True)
    gx, gy = ms.HRRR_PROJ(lon, lat)
    A = np.stack([t.ravel() for t in poly_terms(XX, YY)], 1)
    cx = np.linalg.lstsq(A, gx.ravel() / 1e3, rcond=None)[0]
    cy = np.linalg.lstsq(A, gy.ravel() / 1e3, rcond=None)[0]
    Xt, Yt = np.meshgrid(np.linspace(-290, 290, 97), np.linspace(-185, 185, 71))
    lo2, la2 = ms.PM(Xt * 1e3, Yt * 1e3, inverse=True)
    tx, ty = ms.HRRR_PROJ(lo2, la2)
    err = max(np.abs(poly_eval(cx, Xt, Yt) - tx / 1e3).max(), np.abs(poly_eval(cy, Xt, Yt) - ty / 1e3).max()) * 1e3
    assert err < 15, err
    hrrr = Layer("HRRR 3 km", w["hgt"], gw.x0, gw.y0, 3.0, gw.sy, ZF["hrrr"], poly=(cx, cy))
    st1 = np.load(RUN / "t1-bref_d01_static.npz")
    st2 = np.load(RUN / "t1-bref_d02_static.npz")
    assert np.array_equal(st2["XLAT"], ms.D2["XLAT"][0]) and np.array_equal(st1["XLAT"], ms.D1["XLAT"][0])
    d01 = Layer("WOOF 1 km", st1["HGT"], ms.G1.x0, ms.G1.y0, ms.G1.dx, ms.G1.sy, ZF["d01"])
    d02 = Layer("WOOF 333 m", st2["HGT"], ms.G2.x0, ms.G2.y0, ms.G2.dx, ms.G2.sy, ZF["d02"])
    dd = ms.dem30()
    dem = Layer("30 m terrain", dd["z"], float(dd["xs"][0]), float(dd["ys"][0]), ms.DEM_DX, -1.0, ZF["dem"])
    rot = np.degrees(np.arctan2(cy[1], cx[1]))                  # HRRR grid x-axis against the WOOF x-axis
    info = dict(hrrr_shape=list(w["hgt"].shape), hrrr_fit_err_m=round(gw.fit_err_m, 2), poly_err_m=round(err, 2),
                hrrr_rot_deg=round(float(rot), 2), d01_shape=list(st1["HGT"].shape), d02_shape=list(st2["HGT"].shape),
                dem_shape=list(dd["z"].shape), hrrr_hgt_m=[round(float(w["hgt"].min())), round(float(w["hgt"].max()))],
                hrrr_source=meta["source"], hrrr_record=meta["record"])
    return dict(hrrr=hrrr, d01=d01, d02=d02, dem=dem), info


def outer(layer):
    """Outer cell edges (x0, x1, y0, y1) of an axis-aligned WOOF grid, proj km."""
    ny, nx = layer.shape
    ya, yb = layer.y0 - layer.sy * layer.dx / 2, layer.y0 + layer.sy * (ny - .5) * layer.dx
    return (layer.x0 - layer.dx / 2, layer.x0 + (nx - .5) * layer.dx, min(ya, yb), max(ya, yb))


L, INFO = build_layers()
PLAZA = ms.PLACES["Santa Fe"]["xy"]


def local_mf(x, y):
    a = ms.PM((x - .5) * 1e3, y * 1e3, inverse=True)
    b = ms.PM((x + .5) * 1e3, y * 1e3, inverse=True)
    return 1.0 / (pdm.GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3)         # proj km per ground km


_bs = BOX_KM * local_mf(PLAZA[0] + BOX_OFF[0], PLAZA[1] + BOX_OFF[1])
BOX = (PLAZA[0] + BOX_OFF[0] - _bs / 2, PLAZA[0] + BOX_OFF[0] + _bs / 2,
       PLAZA[1] + BOX_OFF[1] - _bs / 2, PLAZA[1] + BOX_OFF[1] + _bs / 2)
DOM = {"d01": outer(L["d01"]), "d02": outer(L["d02"]), "dem": BOX}
for k, (a, b, c, d) in DOM.items():
    assert a < PLAZA[0] < b and c < PLAZA[1] < d, (k, "the Plaza must be inside")


def fit_view(box, pad):
    x0, x1, y0, y1 = box
    h = max(y1 - y0, (x1 - x0) * H / W) * pad
    return ((x0 + x1) / 2, (y0 + y1) / 2, h)


V0 = (L["d01"].x0 + 60.0, 18.0, 300.0)            # northern New Mexico: d01 left of centre, view ~533 x 300 km
V1 = fit_view(DOM["d01"], 1.12)
V2 = fit_view(DOM["d02"], 1.12)
V3 = fit_view(DOM["dem"], 1.14)

# ---------------------------------------------------------------------------------------------- timeline (s)
SEG = [("hold", 0.0, 1.4), ("draw", 1.4, 2.4, "d01"), ("zoom", 2.4, 5.2, V0, V1), ("fade", 5.2, 6.4, "d01"),
       ("hold", 6.4, 6.9), ("draw", 6.9, 7.9, "d02"), ("zoom", 7.9, 10.7, V1, V2), ("fade", 10.7, 11.9, "d02"),
       ("hold", 11.9, 12.4), ("draw", 12.4, 13.4, "dem"), ("zoom", 13.4, 16.2, V2, V3), ("fade", 16.2, 17.4, "dem"),
       ("hold", 17.4, 20.0)]
DUR = SEG[-1][2]
NFRAMES = int(round(DUR * FPS))
LABELS = {"hrrr": "3 km", "d01": "1 km", "d02": "333 m", "dem": "30 m terrain"}
KEYS = [("k1_3km", 1.0), ("k2_1km", 6.7), ("k3_333m", 12.2), ("k4_30m", 19.0)]


def ease(u):
    u = min(max(u, 0.0), 1.0)
    return u * u * u * (u * (6 * u - 15) + 10)                    # smootherstep


def zoom_view(a, b, u):
    """Scale about the fixed point that maps a onto b: the zoom target grows in place."""
    r = b[2] / a[2]
    e = ease(u)
    h = a[2] * r ** e
    fx = (b[0] - a[0] * r) / (1 - r)
    fy = (b[1] - a[1] * r) / (1 - r)
    return (fx + (a[0] - fx) * h / a[2], fy + (a[1] - fy) * h / a[2], h)


def sf_alpha(t):
    """The Santa Fe label sits above its dot; it steps aside (fades) while the 5 km box is drawn and zoomed, so it
    never lies across the box outline, and returns inside the box with the 30 m terrain."""
    d = [s for s in SEG if s[0] == "draw" and s[3] == "dem"][0]
    f = [s for s in SEG if s[0] == "fade" and s[3] == "dem"][0]
    if t <= d[1]:
        return 1.0
    if t < d[2]:
        return 1.0 - ease((t - d[1]) / (.4 * (d[2] - d[1])))   # gone before the outline reaches the label
    if t < f[1]:
        return 0.0
    return ease((t - f[1]) / (f[2] - f[1]))


def state(t):
    s = dict(view=V0, w={"d01": 0.0, "d02": 0.0, "dem": 0.0}, draw={"d01": 0.0, "d02": 0.0, "dem": 0.0})
    for seg in SEG:
        kind, a, b = seg[:3]
        u = (t - a) / (b - a)
        if t < a:
            break
        if kind == "draw":
            s["draw"][seg[3]] = ease(u)
        elif kind == "zoom":
            s["view"] = zoom_view(seg[3], seg[4], u) if u < 1 else seg[4]
        elif kind == "fade":
            s["w"][seg[3]] = ease(u)
    return s


# ---------------------------------------------------------------------------------------------- drawing
def font(px, weight="SemiBold"):
    return ImageFont.truetype(str(FONT_DIR / f"Inter-{weight}.ttf"), int(round(px)))


def rect_path(box, p):
    """Clockwise from the top-left corner; the first fraction p of the perimeter."""
    x0, x1, y0, y1 = box
    pts = [(x0, y1), (x1, y1), (x1, y0), (x0, y0), (x0, y1)]
    seg = [np.hypot(pts[i + 1][0] - pts[i][0], pts[i + 1][1] - pts[i][1]) for i in range(4)]
    L_ = p * sum(seg)
    out = [pts[0]]
    for i in range(4):
        if L_ <= 0:
            break
        f = min(1.0, L_ / seg[i])
        out.append((pts[i][0] + f * (pts[i + 1][0] - pts[i][0]), pts[i][1] + f * (pts[i + 1][1] - pts[i][1])))
        L_ -= seg[i]
    return out


class Canvas:
    def __init__(self, view, Wp, Hp):
        self.cx, self.cy, self.h = view
        self.w = self.h * Wp / Hp
        self.Wp, self.Hp = Wp, Hp                                # final pixels
        self.k = Wp / 1920.0                                     # text scale against the 1920 design
        self.km_px = self.w / Wp                                 # proj km per final pixel

    def px(self, x, y):                                          # proj km -> supersampled pixel
        return ((x - (self.cx - self.w / 2)) / self.w * self.Wp * SS, ((self.cy + self.h / 2) - y) / self.h * self.Hp * SS)


def render(t, Wp=W, Hp=H, gate=None):
    s = state(t)
    cv = Canvas(s["view"], Wp, Hp)
    Ws, Hs = Wp * SS, Hp * SS
    xs = (cv.cx - cv.w / 2 + (np.arange(Ws, dtype=np.float64) + .5) / Ws * cv.w)
    ys = (cv.cy + cv.h / 2 - (np.arange(Hs, dtype=np.float64) + .5) / Hs * cv.h)
    X, Y = np.meshgrid(xs, ys)
    img, valid = L["hrrr"].sample(X, Y, 3.0 / cv.km_px)
    assert valid.all(), "the HRRR crop must cover every view"
    focus = None
    for k in ("d01", "d02", "dem"):
        w = s["w"][k]
        if w <= 0:
            continue
        lay = L[k]
        rgb, v = lay.sample(X, Y, lay.dx / cv.km_px)
        if k == "dem":
            x0, x1, y0, y1 = BOX
            v = v & (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)
        m = (v * w)[..., None].astype(np.float32)
        img = img * (1 - m) + rgb * m
        focus = (k, v, w)
    if focus is not None:                                        # veil outside the domain in focus
        k, v, w = focus
        a = (~v)[..., None] * (VEIL * w)
        img = img * (1 - a) + a
    im = Image.fromarray(np.clip(img * 255 + .5, 0, 255).astype(np.uint8))
    dr = ImageDraw.Draw(im)
    for k in ("d01", "d02", "dem"):                              # domain outlines, drawn as they are introduced
        p = s["draw"][k]
        if p <= 0:
            continue
        pts = [cv.px(x, y) for x, y in rect_path(DOM[k], p)]
        dr.line(pts, fill=INK, width=int(round(2.6 * SS * cv.k)), joint="curve")
    texts = []
    # Santa Fe: dot and label (label to the left of the dot, away from the boxes' interiors)
    px_, py_ = cv.px(*PLAZA)
    r = 7.0 * SS * cv.k
    dr.ellipse([px_ - r - 2 * SS, py_ - r - 2 * SS, px_ + r + 2 * SS, py_ + r + 2 * SS], fill=(255, 255, 255))
    dr.ellipse([px_ - r, py_ - r, px_ + r, py_ + r], fill=INK)
    f_sf = font(36 * SS * cv.k)
    a_sf = sf_alpha(t)
    if a_sf > .004:
        sf_layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
        bb = halo_text(ImageDraw.Draw(sf_layer), (px_, py_ - r - 10 * SS * cv.k), "Santa Fe", f_sf,
                       INK + (int(255 * a_sf),), "mb", cv, halo_a=int(255 * a_sf))
        im.paste(sf_layer, (0, 0), sf_layer)
        dr = ImageDraw.Draw(im)
        texts.append(("Santa Fe", "sf", bb))
    # grid label, top left: the current grid, cross-fading with the next one
    out_ = lambda w: min(max(1 - 2 * w, 0.0), 1.0)                # old label leaves in the first half of a fade
    in_ = lambda w: min(max(2 * w - 1, 0.0), 1.0)                 # the new one arrives in the second half
    w = s["w"]
    stages = [("hrrr", out_(w["d01"])), ("d01", in_(w["d01"]) * out_(w["d02"])),
              ("d02", in_(w["d02"]) * out_(w["dem"])), ("dem", in_(w["dem"]))]
    f_lab = font(64 * SS * cv.k)
    lab_layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(lab_layer)
    for k, a in stages:
        if a <= .004:
            continue
        bb = halo_text(ld, (56 * SS * cv.k, 44 * SS * cv.k), LABELS[k], f_lab, INK + (int(255 * a),), "lt", cv,
                       halo_a=int(255 * a))
        texts.append((LABELS[k], "grid", bb))
    im.paste(lab_layer, (0, 0), lab_layer)
    dr = ImageDraw.Draw(im)
    texts += scale_bar(dr, cv)
    texts += north_arrow(dr, cv)
    if gate is not None:
        gate.append(text_gate(texts, im.size))
    im = im.reduce(SS)
    return im


def halo_text(dr, xy, s, f, fill, anchor, cv, halo_a=255):
    sw = int(round(4 * SS * cv.k))
    dr.text(xy, s, font=f, fill=fill, anchor=anchor, stroke_width=sw, stroke_fill=(255, 255, 255, halo_a)
            if len(fill) == 4 else (255, 255, 255))
    return dr.textbbox(xy, s, font=f, anchor=anchor, stroke_width=sw)


def nice_km(target):
    for v in (1, 2, 5, 10, 20, 50, 100, 200):
        if v >= target * .7:
            return v
    return 200


def scale_bar(dr, cv):
    mf = local_mf(cv.cx, cv.cy)
    km = nice_km(.13 * cv.w / mf)
    Lpx = km * mf / cv.km_px * SS
    a = ms.PM((cv.cx - km * mf / 2) * 1e3, cv.cy * 1e3, inverse=True)
    b = ms.PM((cv.cx + km * mf / 2) * 1e3, cv.cy * 1e3, inverse=True)
    ground = pdm.GEOD.inv(a[0], a[1], b[0], b[1])[2] / 1e3
    assert abs(ground - km) / km < .003, (ground, km)
    x0, y0 = 56 * SS * cv.k, cv.Hp * SS - 70 * SS * cv.k
    lw = int(round(3 * SS * cv.k))
    tick = 12 * SS * cv.k
    hal = int(round(3 * SS * cv.k))
    for col, extra in (((255, 255, 255), hal), (INK2, 0)):
        dr.line([(x0, y0), (x0 + Lpx, y0)], fill=col, width=lw + 2 * extra)
        for xx in (x0, x0 + Lpx / 2, x0 + Lpx):
            dr.line([(xx, y0 + lw / 2), (xx, y0 - tick)], fill=col, width=max(1, int(lw * .7)) + 2 * extra)
    f = font(27 * SS * cv.k, "Regular")
    bb = halo_text(dr, (x0 + Lpx / 2, y0 + 12 * SS * cv.k), f"{km:g} km", f, INK2, "mt", cv)
    return [(f"{km:g} km", "scale", bb)]


def north_arrow(dr, cv):
    lon, lat = ms.PM(cv.cx * 1e3, cv.cy * 1e3, inverse=True)
    nx, ny = np.array(ms.PM(lon, lat + .05)) / 1e3
    ang = float(np.degrees(np.arctan2(nx - cv.cx, ny - cv.cy)))
    assert abs(ang) < 1.6, ang                                   # north is up within the arrow's drawing precision
    x, yb = cv.Wp * SS - 70 * SS * cv.k, cv.Hp * SS - 50 * SS * cv.k
    ln = 62 * SS * cv.k
    lw = int(round(3 * SS * cv.k))
    hw, hl = 11 * SS * cv.k, 20 * SS * cv.k
    for col, ex in (((255, 255, 255), int(round(3 * SS * cv.k))), (INK2, 0)):
        dr.line([(x, yb), (x, yb - ln + hl * .5)], fill=col, width=lw + 2 * ex)
        dr.polygon([(x, yb - ln - ex), (x - hw - ex, yb - ln + hl + ex * .5), (x + hw + ex, yb - ln + hl + ex * .5)],
                   fill=col)
    f = font(27 * SS * cv.k)
    bb = halo_text(dr, (x, yb - ln - 10 * SS * cv.k), "N", f, INK2, "mb", cv)
    return [("N", "north", bb)]


def text_gate(texts, size):
    Wc, Hc = size
    fails, over = [], []
    for s, slot, (a, b, c, d) in texts:
        if a < -.5 or b < -.5 or c > Wc + .5 or d > Hc + .5:
            fails.append(s)
    for i in range(len(texts)):
        for j in range(i + 1, len(texts)):
            if texts[i][1] == texts[j][1]:
                continue                                         # the cross-fading grid labels share one slot
            a, b = texts[i][2], texts[j][2]
            dx, dy = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
            if dx > 1 and dy > 1:
                over.append((texts[i][0], texts[j][0]))
    assert not fails and not over, (fails, over)
    return dict(n=len(texts), labels=[t[0] for t in texts])


# ---------------------------------------------------------------------------------------------- outputs
def frame_bytes(i):
    return np.asarray(render(i / FPS, gate=[])).tobytes()


def ffmpeg():
    return subprocess.run([str(FFMPEG_PY), "-I", "-c", "import imageio_ffmpeg as i; print(i.get_ffmpeg_exe())"],
                          check=True, capture_output=True, text=True).stdout.strip()


def keep(p, rnd):
    if p.exists():
        PREV.mkdir(parents=True, exist_ok=True)
        shutil.move(str(p), PREV / f"{p.stem}_r{rnd - 1}{p.suffix}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--keys-only", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    report = dict(info=INFO, views=dict(V0=V0, V1=V1, V2=V2, V3=V3), box_proj_km=BOX, box_ground_km=BOX_KM,
                  timeline=[list(s[:3]) + ([s[3]] if s[0] in ("draw", "fade") else []) for s in SEG], keys={})
    for name, t in KEYS:
        p = OUT / f"ladder_{name}.png"
        keep(p, a.round)
        gate = []
        im = render(t, 2400, 1350, gate=gate)
        im.save(p)
        report["keys"][name] = dict(t_s=t, file=str(p), px=list(im.size), gate=gate[0])
        print(name, gate[0], flush=True)
    if not a.keys_only:
        out = OUT / "ladder.mp4"
        keep(out, a.round)
        cmd = [ffmpeg(), "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
               "-framerate", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18",
               "-preset", "slow", "-movflags", "+faststart", str(out)]
        t0 = time.time()
        enc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        with mp.get_context("fork").Pool(min(a.workers, 8)) as pool:
            for n, b in enumerate(pool.imap(frame_bytes, range(NFRAMES), chunksize=2)):
                enc.stdin.write(b)
                if n % 60 == 0:
                    print(f"frame {n}/{NFRAMES} {time.time() - t0:.0f}s", flush=True)
        enc.stdin.close()
        assert enc.wait() == 0
        report["video"] = dict(file=str(out), frames=NFRAMES, fps=FPS, seconds=DUR, px=[W, H],
                               mb=round(out.stat().st_size / 1e6, 2), wall_s=round(time.time() - t0))
        print(json.dumps(report["video"]), flush=True)
    (OUT / f"ladder_qa_round{a.round}.json").write_text(json.dumps(report, indent=1, default=str) + "\n")


if __name__ == "__main__":
    main()
