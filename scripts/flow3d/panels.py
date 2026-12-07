"""Synchronized small multiples of the storm: one camera, one time, one terrain block; one quantity per panel.

    P=.venv_flow3d/bin/python
    NUMBA_NUM_THREADS=8 $P -I scripts/flow3d/panels.py still 360 --round N     # storm_panels.png (+ _house), 2400 px
    NUMBA_NUM_THREADS=2 $P -I scripts/flow3d/panels.py render 0 180            # video frames [0, 180), run 4
    $P -I scripts/flow3d/panels.py encode

Panels (all WOOF 333 m output except the surveyed tornado path):
  1 Cloud and rain   liquid cloud water as a lit volume; lowest-level reflectivity on the ground
  2 Rising air       particles from anim.py (a fixed half of its 450) and the 10 m/s updraft surface + footprint
  3 Rotation         the surface where vertical vorticity is 0.01 per second below 6 km above sea level, and the track
                     of the low-level rotation centre (rotation.track, 6:55-7:30 pm, drawn whole at all times)
  4 Where            the plain block: city, places, tornado path, scale, height ruler
Time interpolation is anim.py's: cloud and rain are blended along the local motion; the updraft and rotation surfaces
are each 5-minute frame's own surface carried along, one fading into the next.
"""
from __future__ import annotations

import os
import sys

os.environ.setdefault("NUMBA_NUM_THREADS", "2")
import json  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
import anim as A  # noqa: E402
import figkit as K  # noqa: E402
import rotation as R  # noqa: E402
import scene as S  # noqa: E402
import storm_still as SS  # noqa: E402
from scene import fd, OB, M, mm, INK, INK2, plt  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FRAMES = {"nws": A.DATA / "panel_frames_nws", "house": A.DATA / "panel_frames_house"}
TRACK = A.DATA / "rotation_track.json"
FIT = .86                                         # the block takes 86% of a panel's width
TITLES = ["Cloud and rain", "Rising air", "Rotation near the ground", "Where"]
N_PART = 2                                        # every 2nd of anim.py's 450 drawn risers
ROT_COL = "#5d4aa6"                               # the house violet, lightened so the surface shading reads


class Geo:
    def __init__(self, W):
        self.W, self.H = W, W * 9 // 16
        self.band = W // 16
        self.pw, self.ph = W // 2, (self.H - self.band) // 2
        self.k = W / 1920                         # text scale
        self.rw = int(self.pw * FIT * 1.5)        # render width (1.5x supersampling)

    def origin(self, n):
        return (n % 2) * self.pw, self.band + (n // 2) * self.ph


# ---------------------------------------------------------------------------------------------- data
_CACHE = {}


def frame_fields(i):
    """As anim.frame_fields, plus vertical vorticity (winds held to the lowest level's value below ground, so the
    terrain does not make false shear)."""
    if i not in _CACHE:
        if len(_CACHE) >= 2:
            _CACHE.pop(min(_CACHE))
        fs_, _ = fd.files()
        d = fd.load(fs_[i], want=("u", "v", "w", "cloud", "dbz"), wind_fill=np.nan)
        vz = fd.vort_z(d["u"], d["v"], S.GDX * 1e3).astype(np.float32)
        vz[fd.ZS[:, None, None] < d["hgt"][None]] = 0
        _CACHE[i] = dict(liq=d["liq"], w=d["w"], dbz_low=d["dbz_low"], vz=vz)
    return _CACHE[i]


A.frame_fields = frame_fields


def fields_at(t):
    f = A.fields_at(t)
    a = min(int(t // 300), A.I1 - A.I0 - 1)
    s = (t - 300.0 * a) / 300.0
    dy, dx = A.local_motion(a)
    f["vz_a"] = A.warped(frame_fields(A.I0 + a)["vz"], dy, dx, s)
    f["vz_b"] = A.warped(frame_fields(A.I0 + a + 1)["vz"], dy, dx, -(1 - s))
    return f


def track():
    if not TRACK.exists():
        fs_, ts = fd.files()
        tr = R.track(SS.frame_index("19:25"), fs_, ts)
        TRACK.write_text(json.dumps(tr, indent=1))
    return json.loads(TRACK.read_text())


# ---------------------------------------------------------------------------------------------- drawing
_SC = {}


def scene(g):
    if g.W not in _SC:
        img, dpx, cam = S.terrain(SS.VIEW, width=g.rw, ss=1, ztop_m=12300.0)
        _SC[g.W] = dict(img=img, dpx=dpx, cam=cam, paths=np.load(A.PATHS)["paths"][::N_PART])
    return _SC[g.W]


def particle_lines(cam, paths, k, wpx):
    L = S.empty_lines(cam)
    seg = paths[:, max(0, k - A.TAIL):k + 1]
    for p in seg:
        ok = np.isfinite(p[:, 0])
        if ok.sum() < 3 or (not ok[-1] and (len(ok) - 1 - np.flatnonzero(ok)[-1]) > 6):
            continue
        p = p[ok]
        cols = K.HEIGHT_CMAP(K.HEIGHT_NORM(p[:, 2] / 1e3))[:, :3]
        n = len(p)
        S.add_lines(L, cam, p, cols, wpx, taper=.22 + .78 * (np.arange(n) / (n - 1)) ** 1.3, rim=.4)
        if ok[-1]:
            S.add_lines(L, cam, p[-2:], cols[-2:], wpx * 1.7, rim=.55)
    return L


def air_panels(g, k):
    """The four block renders (float images at render size); panel 1 in both colour versions."""
    sc = scene(g)
    img, dpx, cam = sc["img"], sc["dpx"], sc["cam"]
    f = fields_at(k * A.DT)
    fade = f["fade"]
    out = {}
    # 1 cloud and rain
    sun = S.sun_volume(f["liq"], 1.35)
    drapes = {}
    for colors in ("nws", "house"):
        cm, norm, lo, _, _ = K.dbz_style(colors)
        drapes[colors] = S.drape_rgba(f["dbz_low"], cm, norm, lo, alpha=.85)
    o, T, base = S.air(img, dpx, cam, dens=f["liq"], sunT=sun, kext=3.0, cap=.8, drape=drapes["nws"], shadow=.2,
                       step_km=.08, full=True)
    out["cloud_nws"] = o
    out["cloud_house"] = o + T[..., None] * (S.ground(img, dpx, cam, sun, drapes["house"], .2) - base)
    # 2 rising air
    foot = S.footprint_rgba((f["w_a"] >= SS.W_ISO).any(0), S.UPDRAFT) * (1 - fade) + \
        S.footprint_rgba((f["w_b"] >= SS.W_ISO).any(0), S.UPDRAFT) * fade
    iso = [(f["w_a"], SS.W_ISO, S.UPDRAFT, .55 * (1 - fade)), (f["w_b"], SS.W_ISO, S.UPDRAFT, .55 * fade)]
    L = particle_lines(cam, sc["paths"], k, 6.2)
    out["flow"] = S.air(img, dpx, cam, iso=[i for i in iso if i[3] > .004], lines=L, xray=1.0, drape=foot,
                        shadow=0.0, step_km=.08)
    # 3 rotation
    iso = [(f["vz_a"], R.VORT_ISO, ROT_COL, .95 * (1 - fade), R.VORT_ZMAX),
           (f["vz_b"], R.VORT_ISO, ROT_COL, .95 * fade, R.VORT_ZMAX)]
    out["rot"] = S.air(img, dpx, cam, iso=[i for i in iso if i[3] > .004], shadow=0.0, step_km=.06)
    out["where"] = img
    return out


def place(img, g):
    im = Image.fromarray((np.clip(img, 0, 1) * 255).astype(np.uint8))
    sc = FIT * g.pw / im.width
    im = im.resize((round(im.width * sc), round(im.height * sc)), Image.LANCZOS)
    area = Image.new("RGB", (g.pw, g.ph), "white")
    area.paste(im, (0, g.ph - im.height))
    return area, sc, g.ph - im.height


_OV = {}


def overlay(g, colors, sc_, yoff):
    """Static layer for the whole frame (titles, keys, ground marks, timeline), text-gated with a sample clock."""
    cam, dpx = scene(g)["cam"], scene(g)["dpx"]
    k = g.k
    fig = plt.figure(figsize=(g.W / 200, g.H / 200), dpi=200)
    fig.patch.set_alpha(0)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, g.W)
    ax.set_ylim(g.H, 0)
    ax.set_axis_off()
    F = lambda s, w="Regular": mm.font(s * k, w)
    T = lambda x, y, s, size, w="Regular", col=INK, ha="left", va="top", halo=False: ax.text(
        x, y, s, ha=ha, va=va, color=col, fontproperties=F(size, w), zorder=30,
        path_effects=mm.halo(2.6 * k) if halo else None)
    sample = T(14 * k, 8 * k, "7:00 pm MDT", 17, "SemiBold")
    T(14 * k, 70 * k, "Sat 24 Oct 2026, WOOF 333 m forecast, heights true to scale", 9.6, col=INK2)
    # timeline
    x0, x1, ty = 1010 * k, 1760 * k, 62 * k
    tl = lambda sec: x0 + (x1 - x0) * sec / (A.NF * A.DT)
    ax.plot([x0, x1], [ty, ty], color="#c9c6bf", lw=2.0 * k, solid_capstyle="butt")
    ax.plot([tl(A.TOR[0]), tl(A.TOR[1])], [ty, ty], color=INK, lw=4.6 * k, solid_capstyle="butt")
    T(tl(sum(A.TOR) / 2), ty - 30 * k, "tornado (observed)", 9.6, ha="center", va="bottom")
    for lab_, sec in (("6:15", 0), ("6:30", 900), ("7:00", 2700), ("7:30", 4500), ("7:45 pm", 5400)):
        ax.plot([tl(sec)] * 2, [ty, ty + 9 * k], color=INK2, lw=.8)
        T(tl(sec), ty + 13 * k, lab_, 9.6, col=INK2, ha="center")
    vec = OB.north_vector(cam)
    nx, ny, Ln = g.W - 62 * k, 62 * k, 44 * k
    ax.annotate("", xy=(nx + vec[0] * Ln / 2, ny + vec[1] * Ln / 2), xytext=(nx - vec[0] * Ln / 2, ny - vec[1] * Ln / 2),
                arrowprops=dict(arrowstyle="-|>", lw=1.3, color=INK2, mutation_scale=14 * k))
    T(nx + vec[0] * (Ln / 2 + 22 * k), ny + vec[1] * (Ln / 2 + 22 * k), "N", 11, "SemiBold", INK2, "center", "center")
    gz = lambda x, y: OB.surface_z(cam, np.atleast_1d(x), np.atleast_1d(y)) * 1e3 / cam["ve"]
    pu, pv, _ = K.px(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1], gz(S.PATH_XY[:, 0], S.PATH_XY[:, 1]))
    sx, sy = M.PLACES["Santa Fe"]["xy"]
    su, sv, _ = K.px(cam, sx, sy, gz(sx, sy))
    marks = dict(paths=[])
    rx0, rx1, ry0, ry1 = cam["region"]
    for n in range(4):
        ox, oy = g.origin(n)
        X = lambda u: ox + np.asarray(u) * sc_
        Y = lambda v: oy + yoff + np.asarray(v) * sc_
        T(ox + 14 * k, oy + 10 * k, TITLES[n], 12.5, "SemiBold")
        ax.plot(X(pu), Y(pv), color="white", lw=3.6 * k, zorder=26, solid_capstyle="round")
        ax.plot(X(pu), Y(pv), color=INK, lw=1.7 * k, zorder=27, solid_capstyle="round")
        marks["paths"].append(np.c_[X(pu), Y(pv)])
        ax.plot(X(su), Y(sv), marker="o", ms=4.4 * k, color=INK, mec="white", mew=.8, ls="none", zorder=27)
        kx, ky = ox + g.pw - 345 * k, oy + g.ph - 112 * k                       # key corner (below the block)

        def ramp(cm, norm, lo, hi, ticks, title, over=False, y=ky):
            v = np.linspace(lo, hi, 400)
            v = v if over else np.clip(v, lo, hi - 1e-6)
            ax.imshow(cm(norm(v))[None, :, :3], extent=(kx, kx + 270 * k, y + 14 * k, y), aspect="auto", zorder=28)
            for t_ in ticks:
                T(kx + 270 * k * (t_ - lo) / (hi - lo), y + 19 * k, f"{t_:g}", 9.0, col=INK2, ha="center")
            T(kx, y - 8 * k, title, 9.6, va="bottom")

        def swatch(col, label, y):
            ax.add_patch(plt.Rectangle((kx, y), 34 * k, 14 * k, facecolor=col, edgecolor="none", zorder=28))
            T(kx + 46 * k, y + 7 * k, label, 9.6, va="center")
        if n == 0:
            cm, norm, lo, ticks, _ = K.dbz_style(colors)
            ramp(cm, norm, 20, 75 if colors == "nws" else 70, ticks, "Rain at the ground, dBZ", over=True)
            swatch("#c3cad2", "Cloud water", ky + 62 * k)
        elif n == 1:
            ramp(K.HEIGHT_CMAP, K.HEIGHT_NORM, 2, 12, [2, 4, 6, 8, 10, 12], "Rising air, height in km")
            swatch("#ecc0a4", "Updraft, rising 10 m/s", ky + 62 * k)
            for z in (4000, 8000, 12000):
                u, v, _ = K.px(cam, rx0, ry0, z)
                ax.plot([X(u[0]), X(u[0]) + 6 * k], [Y(v[0])] * 2, color=INK2, lw=.9, zorder=26)
                T(X(u[0]) + 10 * k, Y(v[0]), f"{z // 1000} km" if z == 12000 else f"{z // 1000}", 9.0, col=INK2,
                  va="center", halo=True)
            u0, v0, _ = K.px(cam, rx0, ry0, SS.VIEW["floor_m"])
            u1, v1, _ = K.px(cam, rx0, ry0, 12000)
            ax.plot([X(u0[0]), X(u1[0])], [Y(v0[0]), Y(v1[0])], color=INK2, lw=.9, zorder=26)
        elif n == 2:
            swatch(ROT_COL, "Rotation, 0.01 per second", ky + 4 * k)
            tr = track()
            tx, tyy = np.array([p["xy"][0] for p in tr]), np.array([p["xy"][1] for p in tr])
            tu, tv, _ = K.px(cam, tx, tyy, gz(tx, tyy))
            ax.plot(X(tu), Y(tv), color="white", lw=3.0 * k, zorder=24)
            ax.plot(X(tu), Y(tv), color=S.ROTATION, lw=1.4 * k, zorder=25)
            for p, u, v in zip(tr, tu, tv):
                ax.plot([X(u)], [Y(v)], marker="o", ms=4.6 * k, color=S.ROTATION, mec="white", mew=.9, ls="none",
                        zorder=26)
            for j in (0, len(tr) - 1):
                T(X(tu[j]) + 12 * k, Y(tv[j]) + (16 if j == 0 else -6) * k, tr[j]["time"].replace(" pm", ""), 9.4,
                  col=S.ROTATION, va="center", halo=True)
            ax.plot([kx + 2 * k, kx + 32 * k], [ky + 46 * k] * 2, color=S.ROTATION, lw=1.4 * k)
            ax.plot([kx + 17 * k], [ky + 46 * k], marker="o", ms=4.6 * k, color=S.ROTATION, mec="white", mew=.9)
            T(kx + 46 * k, ky + 46 * k, "Low-level centre, 5 min", 9.6, va="center")
            marks["track"] = (tr, np.c_[X(tu), Y(tv)])
        else:
            T(X(su[0]) + 12 * k, Y(sv[0]), "Santa Fe", 11.5, "SemiBold", va="center", halo=True)
            for name in ("Eldorado", "Pojoaque", "Glorieta"):
                x, y = M.PLACES[name]["xy"]
                u, v, _ = K.px(cam, x, y, gz(x, y))
                ax.plot(X(u), Y(v), marker="o", ms=3.4 * k, color=INK, mec="white", mew=.8, ls="none", zorder=27)
                T(X(u[0]) + 10 * k, Y(v[0]), name, 9.6, va="center", halo=True)
            px_, py_ = float(X(pu).mean()), float(Y(pv).mean())
            K.leader(ax, (px_ - 3 * k, py_ - 4 * k), (px_ - 60 * k, py_ - 66 * k))
            T(px_ - 60 * k, py_ - 140 * k, "Tornado path, 7:00–7:08 pm", 9.8, "SemiBold", ha="center", halo=True)
            T(px_ - 60 * k, py_ - 102 * k, "surveyed; not in the model", 9.2, col=INK2, ha="center", halo=True)
            bar = A.scale_bar(ax, cam, 10.0, X, Y)
    qa = K.fs.text_gate(fig)
    sample.remove()
    fig.canvas.draw()
    rgba = np.asarray(fig.canvas.buffer_rgba()).copy()
    plt.close(fig)
    assert rgba.shape[:2] == (g.H, g.W), rgba.shape
    marks.update(qa=qa, bar=bar, tl=(x0, x1, ty))
    return Image.fromarray(rgba), marks


def compose(g, k, imgs):
    res = {}
    for colors in ("nws", "house"):
        fr = Image.new("RGB", (g.W, g.H), "white")
        for n, key in enumerate((f"cloud_{colors}", "flow", "rot", "where")):
            area, sc_, yoff = place(imgs[key], g)
            fr.paste(area, g.origin(n))
        if (g.W, colors) not in _OV:
            _OV[(g.W, colors)] = overlay(g, colors, sc_, yoff)
        ov, marks = _OV[(g.W, colors)]
        dr = ImageDraw.Draw(fr)
        t = k * A.DT
        if A.TOR[0] <= t <= A.TOR[1]:
            for p in marks["paths"]:
                q = [tuple(v) for v in p]
                dr.line(q, fill=(255, 255, 255), width=round(11 * g.k))
                dr.line(q, fill=(26, 26, 26), width=round(7 * g.k))
        fr.paste(ov, (0, 0), ov)
        dr = ImageDraw.Draw(fr)
        tr, P = marks["track"]                                   # the rotation centre now (between 5-min fixes)
        ft = A.I0 + t / 300.0
        idx = np.array([p["i"] for p in tr], float)
        if idx[0] <= ft <= idx[-1]:
            x, y = np.interp(ft, idx, P[:, 0]), np.interp(ft, idx, P[:, 1])
            r = 9 * g.k
            dr.ellipse([x - r, y - r, x + r, y + r], fill=(70, 52, 128), outline=(255, 255, 255), width=round(3 * g.k))
        fnt = ImageFont.truetype(str(A.FONTS / "Inter-SemiBold.ttf"), round(17 * g.k * 200 / 72))
        dr.text((14 * g.k, 2 * g.k), f"{A.clock_label(k)} MDT", fill=(26, 26, 26), font=fnt)
        x0, x1, ty = marks["tl"]
        x = x0 + (x1 - x0) * t / (A.NF * A.DT)
        s = g.k
        dr.polygon([(x - 9 * s, ty - 24 * s), (x + 9 * s, ty - 24 * s), (x, ty - 6 * s)], fill=(224, 138, 90))
        dr.line([(x, ty - 8 * s), (x, ty + 6 * s)], fill=(224, 138, 90), width=round(3 * s))
        res[colors] = fr
    return res


def still(k, rnd):
    g = Geo(2400)
    t0 = time.time()
    res = compose(g, k, air_panels(g, k))
    prev = S.OUT / "previous"
    prev.mkdir(exist_ok=True)
    for colors, fr in res.items():
        stem = "storm_panels" + ("_house" if colors == "house" else "")
        png = S.OUT / f"{stem}.png"
        if png.exists():
            png.rename(prev / f"{stem}_r{rnd - 1}.png")
        fr.save(png)
    m = _OV[(2400, "nws")][1]
    num = dict(frame=k, time_mdt=A.clock_label(k), seconds=round(time.time() - t0, 1), qa=m["qa"], scale_bar=m["bar"],
               particles_drawn=int(len(scene(g)["paths"])), track=track())
    (S.OUT / "storm_panels_numbers.json").write_text(json.dumps(num, indent=1, default=str))
    print(json.dumps({k_: num[k_] for k_ in ("time_mdt", "seconds", "qa", "scale_bar")}, default=str))


def render(a, b):
    g = Geo(1920)
    for d in FRAMES.values():
        d.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    for k in range(a, b):
        if all((d / f"{k:05d}.png").exists() for d in FRAMES.values()):
            continue
        for colors, fr in compose(g, k, air_panels(g, k)).items():
            fr.save(FRAMES[colors] / f"{k:05d}.png")
        if (k - a) % 10 == 0:
            print(f"frame {k} {A.clock_label(k)} {(time.time() - t0) / (k - a + 1):.1f} s/frame", flush=True)


def encode():
    ff = A.ffmpeg()
    for colors, d in FRAMES.items():
        assert len(list(d.glob("*.png"))) == A.NF, colors
        stem = "storm_panels" + ("_house" if colors == "house" else "")
        full, web = S.OUT / f"{stem}.mp4", S.OUT / f"{stem}_web.mp4"
        base = [ff, "-y", "-loglevel", "error", "-framerate", str(A.FPS), "-i", str(d / "%05d.png")]
        subprocess.run(base + ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "17", "-preset", "slow",
                               "-movflags", "+faststart", str(full)], check=True)
        subprocess.run(base + ["-vf", "scale=1280:720:flags=lanczos", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                               "-crf", "21", "-preset", "slow", "-movflags", "+faststart", str(web)], check=True)
        print(full, full.stat().st_size, web, web.stat().st_size)


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "still":
        still(int(sys.argv[2]), int(sys.argv[sys.argv.index("--round") + 1]) if "--round" in sys.argv else 1)
    elif cmd == "render":
        render(int(sys.argv[2]), int(sys.argv[3]))
    elif cmd == "encode":
        encode()
