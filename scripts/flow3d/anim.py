"""Air-path animation: particles released near the ground and carried by the WOOF 333 m wind, 6:15-7:45 pm MDT.

    P=.venv_flow3d/bin/python
    NUMBA_NUM_THREADS=8 $P -I scripts/flow3d/anim.py prep                 # paths -> data/flow3d/anim_paths.npz
    NUMBA_NUM_THREADS=8 $P -I scripts/flow3d/anim.py still 360 --round N  # one frame as a still (text gate)
    NUMBA_NUM_THREADS=2 $P -I scripts/flow3d/anim.py render 0 180         # frames [0, 180) (run 4 of these)
    $P -I scripts/flow3d/anim.py encode

What is drawn (model output, except the surveyed tornado path):
- particles: released every 30 s at random points 50-1500 m above the ground all over the 333 m grid and carried by
  the model wind (RK4, 7.5 s steps, wind interpolated between the 5-minute frames along the storm motion). Only those
  that rise at least 3 km above their release height are drawn, each with the last 4 minutes of its path, coloured
  by height. A fixed random subset is drawn to keep the picture readable (numbers in anim_numbers.json).
- liquid cloud water and lowest-level reflectivity on the ground: the two bracketing 5-minute frames, each carried
  along the local updraft motion to the frame's time, then blended.
- the 10 m/s updraft surface and its ground footprint: each 5-minute frame's own surface, carried the same way; one
  fades into the next over the middle half of the interval (never a blend of the two wind fields).
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("NUMBA_NUM_THREADS", "2")
import json  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from datetime import timedelta  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import figkit as K  # noqa: E402
import scene as S  # noqa: E402
import traj as TJ  # noqa: E402
import storm_still as SS  # noqa: E402
from scene import fd, OB, M, mm, INK, INK2, plt  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402
from scipy import ndimage as ndi  # noqa: E402

I0, I1 = 15, 33                                   # model frames 6:15 pm ... 7:45 pm MDT
NF, DT = 720, 7.5                                 # video frames and model seconds per video frame
FPS = 30
VIEW = dict(SS.VIEW)
W, H, BAND = 1920, 1080, 176
RW = 2880                                         # the block is drawn 2880 px wide and reduced to 1920
DATA = S.ROOT / "data" / "flow3d"
PATHS = DATA / "anim_paths.npz"
FRAMES = {"house": DATA / "frames_house", "nws": DATA / "frames_nws"}
FONTS = Path("/home/christopherren/aeromancy_p1b_figures_20261020/fonts")
TAIL = 32                                         # video frames of tail (4 model minutes)
RISE_M = 3000.0
TOR = ((19 * 60 + 0 - (18 * 60 + 15)) * 60.0, (19 * 60 + 8 - (18 * 60 + 15)) * 60.0)   # s after 6:15 pm
N_DRAW = 450                                      # risers drawn (fixed random subset)


def model_times():
    fs_, ts = fd.files()
    assert fd.mdt(ts[I0]) == "6:15 pm" and fd.mdt(ts[I1]) == "7:45 pm"
    return fs_, ts


def prep():
    fs_, ts = model_times()
    DATA.mkdir(parents=True, exist_ok=True)
    U, V, Wn = [], [], []
    for i in range(I0, I1 + 1):
        d = fd.load(fs_[i], want=("u", "v", "w"), wind_fill=np.nan)
        U.append(d["u"]); V.append(d["v"]); Wn.append(d["w"])
        print("loaded", fd.mdt(ts[i]), flush=True)
    U, V, Wn = np.stack(U), np.stack(V), np.stack(Wn)
    times = 300.0 * np.arange(I1 - I0 + 1)
    hgt = d["hgt"]
    rng = np.random.default_rng(11)
    xs0, xs1 = S.GX0 + 1.0, S.GX0 + S.GDX * (S.G.shape[1] - 1) - 1.0
    ys0, ys1 = S.GY0 + 1.0, S.GY0 + S.GDX * (S.G.shape[0] - 1) - 1.0
    keep, n_rel = [], 0
    for kf in range(0, NF - 40, 4):               # a release every 30 s
        n = 500
        x, y = rng.uniform(xs0, xs1, n), rng.uniform(ys0, ys1, n)
        fj, fi = (y - S.GY0) / S.GDX, (x - S.GX0) / S.GDX
        zg = ndi.map_coordinates(hgt, [fj, fi], order=1)
        p0 = np.stack([x, y, zg + rng.uniform(50, 1500, n)], 1)
        nstep = NF - kf
        path, _ = TJ.advect(U, V, Wn, times, hgt, SS.MOTION[0], SS.MOTION[1], S.GX0, S.GY0, fd.Z0, S.GDX, fd.DZ,
                            p0, np.full(n, kf * DT), DT, nstep, False)
        n_rel += n
        rise = np.nanmax(path[:, :, 2], axis=1) - p0[:, 2]
        for m in np.flatnonzero(rise >= RISE_M):
            full = np.full((NF + 1, 3), np.nan, np.float32)
            full[kf:] = path[m]
            keep.append(full)
    keep = np.stack(keep)
    sel = np.sort(rng.choice(len(keep), size=min(N_DRAW, len(keep)), replace=False))
    alive = np.isfinite(keep[sel][:, :, 0]).sum(0)
    np.savez_compressed(PATHS, paths=keep[sel])
    num = dict(released=n_rel, risers=int(len(keep)), drawn=int(len(sel)), rise_m=RISE_M,
               riser_fraction=len(keep) / n_rel, mean_on_screen=float(alive.mean()), max_on_screen=int(alive.max()),
               top_height_m=float(np.nanmax(keep[:, :, 2])), dt_s=DT, storm_motion_ms=[SS.MOTION[0] * 1e3,
                                                                                         SS.MOTION[1] * 1e3])
    (S.OUT / "anim_numbers.json").write_text(json.dumps(num, indent=1))
    print(json.dumps(num))


# ---------------------------------------------------------------------------------------------- fields in time
_CACHE = {}


def frame_fields(i):
    if i not in _CACHE:
        if len(_CACHE) >= 2:
            _CACHE.pop(min(_CACHE))
        fs_, _ = fd.files()
        d = fd.load(fs_[i], want=("w", "cloud", "dbz"))
        _CACHE[i] = dict(liq=d["liq"], w=d["w"], dbz_low=d["dbz_low"])
    return _CACHE[i]


_FLOW = {}
JJ, II = np.mgrid[0:S.G.shape[0], 0:S.G.shape[1]].astype(np.float32)


def local_motion(a):
    """Displacement (cells, dy and dx) of the updrafts from model frame a to a + 1, as a smooth field: the column
    maximum of w (above 3 m/s) is matched tile by tile (12 km tiles every 6 km, shifts within 3 km of the mean cell
    motion), and the tile answers are spread with weights equal to the tile's updraft amount. Where there is no
    updraft the mean cell motion is used."""
    if a not in _FLOW:
        from scipy.signal import fftconvolve
        A, B = frame_fields(I0 + a), frame_fields(I0 + a + 1)
        fa, fb = np.clip(A["w"].max(0) - 3.0, 0, None), np.clip(B["w"].max(0) - 3.0, 0, None)
        g = np.array([SS.MOTION[1], SS.MOTION[0]]) / S.GDX * 300.0           # mean motion, cells per frame (dy, dx)
        ny, nx = fa.shape
        half, stride, R = 18, 18, 9
        num, den = np.zeros((2, ny, nx), np.float32), np.zeros((ny, nx), np.float32)
        yy, xx = np.mgrid[-half:half + 1, -half:half + 1]
        win = (np.cos(np.pi * yy / (2 * half + 2)) * np.cos(np.pi * xx / (2 * half + 2))) ** 2
        gy, gx = int(round(g[0])), int(round(g[1]))
        for cj in range(half, ny - half, stride):
            for ci in range(half, nx - half, stride):
                ta = fa[cj - half:cj + half + 1, ci - half:ci + half + 1] * win
                wgt = float(ta.sum())
                if wgt < 20.0:
                    continue
                j0, i0 = cj + gy - half - R, ci + gx - half - R
                j1, i1 = j0 + 2 * (half + R) + 1, i0 + 2 * (half + R) + 1
                tb = np.zeros((2 * (half + R) + 1, 2 * (half + R) + 1), np.float32)
                sj0, si0, sj1, si1 = max(j0, 0), max(i0, 0), min(j1, ny), min(i1, nx)
                if sj1 <= sj0 or si1 <= si0:
                    continue
                tb[sj0 - j0:sj1 - j0, si0 - i0:si1 - i0] = fb[sj0:sj1, si0:si1]
                cc = fftconvolve(tb, ta[::-1, ::-1], mode="valid")           # (2R+1, 2R+1): shifts -R..R about g
                j, i = np.unravel_index(np.argmax(cc), cc.shape)
                if cc[j, i] <= 0:
                    continue
                dy, dx = gy + j - R, gx + i - R
                blob = np.exp(-((JJ - cj) ** 2 + (II - ci) ** 2) / (2 * 12.0 ** 2)) * wgt
                num[0] += blob * dy
                num[1] += blob * dx
                den += blob
        base = 30.0                                                           # weight of the mean motion everywhere
        _FLOW[a] = ((num[0] + base * g[0]) / (den + base), (num[1] + base * g[1]) / (den + base))
        if len(_FLOW) > 3:
            _FLOW.pop(min(_FLOW))
    return _FLOW[a]


def warped(f, dy, dx, frac):
    """f carried along the displacement field by `frac` of it (backward look-up; edge values held off-grid)."""
    co = [JJ - frac * dy, II - frac * dx]
    if f.ndim == 2:
        return ndi.map_coordinates(f, co, order=1, mode="nearest")
    return np.stack([ndi.map_coordinates(lev, co, order=1, mode="nearest") for lev in f])


def fields_at(t):
    """Fields at t seconds after 6:15 pm: both bracketing 5-minute frames carried along the local motion of the
    updrafts to time t, then blended. Near the edge that a carried frame has no data for (the edge it moved in
    from), its weight fades to zero over about 3 km and the other frame takes over."""
    a = min(int(t // 300), I1 - I0 - 1)
    s = (t - 300.0 * a) / 300.0
    A, B = frame_fields(I0 + a), frame_fields(I0 + a + 1)
    dy, dx = local_motion(a)

    def soft(frac):                                     # 0 where the carried frame has no data, 1 from ~3 km inside
        sj, si = JJ - frac * dy, II - frac * dx
        v = ((sj >= 0) & (sj <= S.G.shape[0] - 1) & (si >= 0) & (si <= S.G.shape[1] - 1)).astype(np.float32)
        v = ndi.minimum_filter(v, size=3)
        return np.clip(ndi.gaussian_filter(v, 5.0, mode="constant", cval=1.0) * 2.4 - 1.4, 0, 1) * (v > .99)
    va, vb = soft(s), soft(-(1 - s))
    wa, wb = (1 - s) * va, s * vb
    tot = wa + wb
    wa, wb = np.where(tot > 1e-3, wa / np.maximum(tot, 1e-3), 1 - s), np.where(tot > 1e-3, wb / np.maximum(tot, 1e-3), s)
    out = {}
    for k in ("liq", "dbz_low"):
        out[k] = (warped(A[k], dy, dx, s) * wa + warped(B[k], dy, dx, -(1 - s)) * wb).astype(np.float32)
    # The updraft surface is not blended: a blend of two frames' updrafts is weaker than either (the volume rising
    # at 10 m/s drops by about 40% half-way), which would make the surface pulse every 5 minutes. Each frame's own
    # surface is carried along instead, and one fades into the next over the middle half of the interval.
    x = np.clip((s - .25) / .5, 0, 1)
    f = float(x * x * (3 - 2 * x))
    out["w_a"], out["w_b"] = warped(A["w"], dy, dx, s) * (va > 0), warped(B["w"], dy, dx, -(1 - s)) * (vb > 0)
    out["fade"] = f
    return out


# ---------------------------------------------------------------------------------------------- drawing
_SCENE = {}


def scene():
    if not _SCENE:
        img, dpx, cam = S.terrain(VIEW, width=RW, ss=1, ztop_m=12300.0)
        _SCENE.update(img=img, dpx=dpx, cam=cam, paths=np.load(PATHS)["paths"])
    return _SCENE


def particle_lines(cam, paths, k, width=4.6):
    L = S.empty_lines(cam)
    k0 = max(0, k - TAIL)
    seg = paths[:, k0:k + 1]
    for p in seg:
        ok = np.isfinite(p[:, 0])
        if ok.sum() < 3:
            continue
        p = p[ok]
        if not ok[-1] and (len(ok) - 1 - np.flatnonzero(ok)[-1]) > 6:      # left the grid a while ago: gone
            continue
        cols = K.HEIGHT_CMAP(K.HEIGHT_NORM(p[:, 2] / 1e3))[:, :3]
        n = len(p)
        taper = .22 + .78 * (np.arange(n) / (n - 1)) ** 1.3
        S.add_lines(L, cam, p, cols, width * RW / 2400 * 1.25, taper=taper, rim=.4)
        if ok[-1]:
            S.add_lines(L, cam, p[-2:], cols[-2:], width * RW / 2400 * 2.0, rim=.55)
    return L


def air_frame(k):
    sc = scene()
    cam = sc["cam"]
    f = fields_at(k * DT)
    kext = 3.0
    sun = S.sun_volume(f["liq"], .45 * kext)
    fade = f["fade"]
    foot = S.footprint_rgba((f["w_a"] >= SS.W_ISO).any(0), S.UPDRAFT) * (1 - fade) + \
        S.footprint_rgba((f["w_b"] >= SS.W_ISO).any(0), S.UPDRAFT) * fade
    iso = [(f["w_a"], SS.W_ISO, S.UPDRAFT, .9 * (1 - fade)), (f["w_b"], SS.W_ISO, S.UPDRAFT, .9 * fade)]
    iso = [i for i in iso if i[3] > .004]
    drapes = {}
    for colors in ("house", "nws"):
        cm, norm, lo, _, _ = K.dbz_style(colors)
        drapes[colors] = S.over(foot, S.drape_rgba(f["dbz_low"], cm, norm, lo, alpha=.82))
    L = particle_lines(cam, sc["paths"], k)
    out, T, base = S.air(sc["img"], sc["dpx"], cam, dens=f["liq"], sunT=sun, kext=kext, cap=.93,
                         iso=iso, lines=L, xray=.75, drape=drapes["house"],
                         shadow=.3, step_km=.08, full=True)
    base2 = S.ground(sc["img"], sc["dpx"], cam, sun, drapes["nws"], .3)
    return {"house": out, "nws": out + T[..., None] * (base2 - base)}


FIT = .9                                          # the block takes 90% of the frame width: head-room for high air


def fit(cam):
    """Scale from render px to frame px."""
    return FIT * W / cam["Wp"]


def to_frame(img):
    """The render reduced to 90% of the frame width, left- and bottom-aligned in the 1920 x (1080 - BAND) picture
    area; empty canvas above the picture area is cut (air above about 11 km over the far corner can be cut too)."""
    im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
    sc = FIT * W / im.width
    im = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
    area = Image.new("RGB", (W, H - BAND), "white")
    area.paste(im, (0, H - BAND - im.height))
    return area, H - BAND - im.height                      # y offset of the render inside the picture area


def clock_label(k):
    _, ts = fd.files()
    return fd.mdt(ts[I0] + timedelta(seconds=round(k * DT / 60) * 60))


TL = dict(x0=4.6, x1=8.75, y=.36)                           # timeline in the band, inches (fig is 9.6 in wide)


def overlay(colors, yoff, clock="7:00 pm"):
    """Everything that does not move, as an RGBA layer the size of the frame (text-gated with a sample clock)."""
    sc = scene()
    cam, dpx = sc["cam"], sc["dpx"]
    fig = plt.figure(figsize=(W / 200, H / 200), dpi=200)
    fig.patch.set_alpha(0)
    band_in = BAND / 200
    kax = M.inch_axes(fig, 0, H / 200 - band_in, W / 200, band_in)
    ax = fig.add_axes([0, 0, 1, (H - BAND) / H])
    ax.set_xlim(0, W)
    ax.set_ylim(H - BAND, 0)
    ax.set_axis_off()
    sample = kax.text(0.08, band_in - .06, f"{clock} MDT", ha="left", va="top", color=INK,
                      fontproperties=mm.font(19.5, "SemiBold"))
    kax.text(0.08, band_in - .46, "Sat 24 Oct 2026, WOOF 333 m forecast", ha="left", va="top", color=INK2,
             fontproperties=mm.font(11.6))
    # timeline
    tl = lambda sec: TL["x0"] + (TL["x1"] - TL["x0"]) * sec / (NF * DT)
    kax.plot([TL["x0"], TL["x1"]], [TL["y"]] * 2, color="#c9c6bf", lw=2.0, solid_capstyle="butt")
    kax.plot([tl(TOR[0]), tl(TOR[1])], [TL["y"]] * 2, color=INK, lw=4.6, solid_capstyle="butt")
    kax.text(tl(sum(TOR) / 2), TL["y"] + .09, "tornado (observed)", ha="center", va="bottom", color=INK,
             fontproperties=mm.font(10.6))
    for lab_, sec in (("6:15", 0), ("6:30", 900), ("7:00", 2700), ("7:30", 4500), ("7:45 pm", 5400)):
        kax.plot([tl(sec)] * 2, [TL["y"] - .05, TL["y"] + .0], color=INK2, lw=.8)
        kax.text(tl(sec), TL["y"] - .08, lab_, ha="center", va="top", color=INK2, fontproperties=mm.font(10.6))
    # keys, on the picture's empty upper corners
    cm, norm, lo, ticks, _ = K.dbz_style(colors)
    kx = M.inch_axes(fig, 0, 0, W / 200, (H - BAND) / 200)
    top = (H - BAND) / 200
    x0, top = W / 200 - 2.3, 2.02
    K.ramp(kx, x0, top - .42, 1.9, .11, K.HEIGHT_CMAP, K.HEIGHT_NORM, 2, 12, [2, 4, 6, 8, 10, 12],
           "Rising air, height in km", size=10.6)
    K.ramp(kx, x0, top - 1.12, 1.9, .11, cm, norm, 20, 75 if colors == "nws" else 70, ticks,
           "Rain at the ground, dBZ", over=True, size=10.6)
    K.swatch(kx, x0, top - 1.56, S.UPDRAFT, "Updraft, rising 10 m/s", w=.26, h=.11, size=10.6)
    K.swatch(kx, x0, top - 1.80, "#c3cad2", "Cloud water", w=.26, h=.11, size=10.6)
    K.north(kax, cam, W / 200 - .36, .36, L=.26)
    # ground marks (picture px; the render is reduced by W / RW and shifted down by yoff)
    sc_ = fit(cam)
    fx = lambda u: np.asarray(u) * sc_
    fy = lambda v: np.asarray(v) * sc_ + yoff
    pu, pv, _ = K.px(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1],
                     OB.surface_z(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1]) * 1e3 / cam["ve"])
    pu, pv = fx(pu), fy(pv)
    ax.plot(pu, pv, color="white", lw=4.0, zorder=26, solid_capstyle="round")
    ax.plot(pu, pv, color=INK, lw=1.9, zorder=27, solid_capstyle="round")
    K.leader(ax, (pu.mean() + 3, pv.mean() + 4), (pu.mean() + 108, pv.mean() + 236))
    K.lab(ax, pu.mean() + 108, pv.mean() + 242, "Tornado path, 7:00–7:08 pm", ha="center", va="top",
          weight="SemiBold", size=11.2)
    K.lab(ax, pu.mean() + 108, pv.mean() + 280, "surveyed; not in the model", ha="center", va="top", color=INK2,
          size=10.4)
    for n, x, y, kind in OB.place_points(["Santa Fe", "Eldorado", "Pojoaque", "Glorieta"]):
        u, v, dep = OB.to_screen(cam, x, y, OB.surface_z(cam, x, y))
        ax.plot([fx(u[0])], [fy(v[0])], marker="o", ms=5.2 if kind == "city" else 3.8, color=INK, mec="white",
                mew=.9, ls="none", zorder=19)
        K.lab(ax, fx(u[0]) + 12, fy(v[0]), n, size=13.0 if kind == "city" else 11.0,
              weight="SemiBold" if kind == "city" else None)
    # 10 km bar along the near-right edge and the height ruler: make_obliques draws in its own px; redo scaled
    rx0, rx1, ry0, ry1 = cam["region"]
    for z in (4000, 8000, 12000):
        u, v, _ = K.px(cam, rx0, ry0, z)
        ax.plot([fx(u[0]), fx(u[0]) + 7], [fy(v[0])] * 2, color=INK2, lw=.9, zorder=26)
        K.lab(ax, fx(u[0]) + 11, fy(v[0]), f"{z // 1000}", color=INK2, size=10.4)
    u0, v0, _ = K.px(cam, rx0, ry0, VIEW["floor_m"])
    u1, v1, _ = K.px(cam, rx0, ry0, 12000)
    ax.plot([fx(u0[0]), fx(u1[0])], [fy(v0[0]), fy(v1[0])], color=INK2, lw=.9, zorder=26)
    K.lab(ax, fx(u1[0]) + 11, fy(v1[0]) - 34, "km above sea level", color=INK2, size=10.4)
    bar = scale_bar(ax, cam, 10.0, fx, fy)
    qa = K.fs.text_gate(fig)
    sample.remove()
    fig.canvas.draw()
    rgba = np.asarray(fig.canvas.buffer_rgba()).copy()
    plt.close(fig)
    assert rgba.shape[:2] == (H, W), rgba.shape
    marks = dict(path=np.c_[pu, pv + BAND], bar=bar, qa=qa)
    return Image.fromarray(rgba), marks


def scale_bar(ax, cam, km, fx, fy):
    """10 km along the block's near-right bottom edge (true ground distance there), checked on the ellipsoid."""
    rx0, rx1, ry0, ry1 = cam["region"]
    p0 = np.array([rx1 - 6.0, ry0])                           # on the south edge, from 6 km west of the SE corner
    lon0, lat0 = M.PM(p0[0] * 1e3, p0[1] * 1e3, inverse=True)
    lon1, lat1 = M.PM((p0[0] - 1.0) * 1e3, p0[1] * 1e3, inverse=True)
    per = M.pdm.GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3
    p1 = p0 - np.array([km / per, 0.0])
    lon1, lat1 = M.PM(p1[0] * 1e3, p1[1] * 1e3, inverse=True)
    ground = M.pdm.GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3
    assert abs(ground - km) / km < .002, ground
    u, v, _ = OB.to_screen(cam, np.array([p0[0], p1[0]]), np.array([p0[1], p1[1]]), np.full(2, cam["zf"]))
    A, B = np.array([fx(u[0]), fy(v[0])]), np.array([fx(u[1]), fy(v[1])])
    d = B - A
    nrm = np.array([-d[1], d[0]]) / np.hypot(*d)
    nrm = nrm if nrm[1] > 0 else -nrm
    A, B = A + nrm * 14, B + nrm * 14
    ax.plot([A[0], B[0]], [A[1], B[1]], color=INK2, lw=1.6, solid_capstyle="butt", zorder=25)
    for P in (A, B):
        ax.plot([P[0], P[0] - nrm[0] * 5], [P[1], P[1] - nrm[1] * 5], color=INK2, lw=1.0, zorder=25)
    mid = (A + B) / 2 + nrm * 20
    rot = -np.degrees(np.arctan2(d[1], d[0]))
    rot = rot - 180 if rot > 90 else rot + 180 if rot < -90 else rot
    ax.text(mid[0], mid[1], f"{km:g} km", ha="center", va="center", rotation=rot, rotation_mode="anchor",
            color=INK2, fontproperties=mm.font(10.6), zorder=25)
    return dict(km=km, ground_km=round(ground, 4))


_OV = {}


def compose(k, imgs, out_dirs=None):
    res = {}
    for colors, img in imgs.items():
        area, yoff = to_frame(img)
        if colors not in _OV:
            _OV[colors] = overlay(colors, yoff)
        ov, marks = _OV[colors]
        fr = Image.new("RGB", (W, H), "white")
        fr.paste(area, (0, BAND))
        dr = ImageDraw.Draw(fr)
        t = k * DT
        if TOR[0] <= t <= TOR[1]:                             # the path stands out while the tornado was down
            p = [tuple(q) for q in marks["path"]]
            dr.line(p, fill=(255, 255, 255), width=13)
            dr.line(p, fill=(26, 26, 26), width=8)
        fr.paste(ov, (0, 0), ov)
        dr = ImageDraw.Draw(fr)
        fnt = ImageFont.truetype(str(FONTS / "Inter-SemiBold.ttf"), round(19.5 * 200 / 72))
        dr.text((16, 12 - 6), f"{clock_label(k)} MDT", fill=(26, 26, 26), font=fnt)
        x = (TL["x0"] + (TL["x1"] - TL["x0"]) * t / (NF * DT)) * 200
        y = BAND - TL["y"] * 200
        dr.polygon([(x - 9, y - 24), (x + 9, y - 24), (x, y - 6)], fill=(224, 138, 90))
        dr.line([(x, y - 8), (x, y + 6)], fill=(224, 138, 90), width=3)
        res[colors] = fr
        if out_dirs:
            fr.save(out_dirs[colors] / f"{k:05d}.png")
    return res


def still(k, rnd):
    t0 = time.time()
    imgs = air_frame(k)
    t1 = time.time()
    res = compose(k, imgs)
    for colors, fr in res.items():
        stem = "anim_still" + ("_nws" if colors == "nws" else "")
        png = S.OUT / f"{stem}.png"
        if png.exists():
            (S.OUT / "previous").mkdir(exist_ok=True)
            png.rename(S.OUT / "previous" / f"{stem}_r{rnd - 1}.png")
        fr.save(png)
    print("still", k, clock_label(k), "air s", round(t1 - t0, 1), "compose s", round(time.time() - t1, 1),
          _OV["house"][1]["qa"], _OV["house"][1]["bar"])


def render(a, b):
    for d in FRAMES.values():
        d.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for k in range(a, b):
        if all((d / f"{k:05d}.png").exists() for d in FRAMES.values()):
            continue
        compose(k, air_frame(k), FRAMES)
        if (k - a) % 10 == 0:
            print(f"frame {k} {clock_label(k)} {(time.time() - t0) / (k - a + 1):.1f} s/frame", flush=True)


def ffmpeg():
    py = "/home/christopherren/sw_rain_2026/.venv_video/bin/python"
    return subprocess.run([py, "-c", "import imageio_ffmpeg as i; print(i.get_ffmpeg_exe())"], check=True,
                          capture_output=True, text=True).stdout.strip()


def encode():
    ff = ffmpeg()
    for colors, d in FRAMES.items():
        n = len(list(d.glob("*.png")))
        assert n == NF, (colors, n)
        stem = "air_paths" + ("_nws" if colors == "nws" else "")
        full, web = S.OUT / f"{stem}.mp4", S.OUT / f"{stem}_web.mp4"
        base = [ff, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(d / "%05d.png")]
        subprocess.run(base + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-preset", "slow",
                               "-movflags", "+faststart", str(full)], check=True)
        subprocess.run(base + ["-vf", "scale=1280:720:flags=lanczos", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                               "-crf", "21", "-preset", "slow", "-movflags", "+faststart", str(web)], check=True)
        print(full, full.stat().st_size, web, web.stat().st_size)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "prep":
        prep()
    elif cmd == "still":
        still(int(sys.argv[2]), int(sys.argv[sys.argv.index("--round") + 1]) if "--round" in sys.argv else 1)
    elif cmd == "render":
        render(int(sys.argv[2]), int(sys.argv[3]))
    elif cmd == "encode":
        encode()
