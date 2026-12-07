"""Rotation close-up: the model's low-level rotating updraft as it passes the surveyed tornado path.

    NUMBA_NUM_THREADS=8 .venv_flow3d/bin/python -I scripts/flow3d/rotation.py --round N [--time 19:25] [--nws]

Draws, in a 26 x 30 km cut of the block (all model output except the surveyed path):
- the surface where vertical vorticity is 0.01 per second, below 6 km above sea level (violet);
- the 10 m/s updraft surface, see-through (orange); thin liquid cloud;
- streamlines of the wind relative to the moving rotation, seeded inside the low-level rotation, coloured by height;
- the track of the rotation's centre on the ground every 5 minutes (largest low-level vorticity patch, followed
  from frame to frame), and lowest-level reflectivity on the ground.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import figkit as K  # noqa: E402
import scene as S  # noqa: E402
import traj as TJ  # noqa: E402
import storm_still as SS  # noqa: E402
from scene import fd, OB, M, mm, INK, INK2  # noqa: E402
from scipy import ndimage as ndi  # noqa: E402

P0 = S.PATH_XY[0]
REGION = (float(P0[0]) - 13.5, float(P0[0]) + 12.5, max(float(P0[1]) - 18.0, M.Y0 + .01), float(P0[1]) + 11.5)
VIEW = dict(look_az=320.0, dist=64.0, pitch=26.0, ve=1.0, floor_m=1500.0, region=REGION, haze=.1)
VORT_ISO, VORT_ZMAX = 0.01, 6000.0
LOW = (300.0, 2000.0)                              # m above ground: the layer "low-level rotation" is measured in
PATCH = 0.012                                      # 1/s: a patch is cells whose low-level maximum exceeds this
XX, YY = np.meshgrid(S.GX0 + S.GDX * np.arange(S.G.shape[1]), S.GY0 + S.GDX * np.arange(S.G.shape[0]))


def low_vort(d):
    vz = fd.vort_z(d["u"], d["v"], S.GDX * 1e3)
    agl = fd.ZS[:, None, None] - d["hgt"][None]
    return vz, np.where((agl > LOW[0]) & (agl < LOW[1]), vz, 0).max(0)


def patches(vlow, d):
    lab, n = ndi.label(vlow >= PATCH)
    out = []
    for l in range(1, n + 1):
        m = lab == l
        if m.sum() < 30:
            continue
        out.append(dict(cells=int(m.sum()), xy=[float(XX[m].mean()), float(YY[m].mean())], vort_max=float(vlow[m].max()),
                        w_above=float(d["w"][:, m].max())))
    return out


def track(i_ref, fs_, ts, span=6):
    """Follow the largest low-level rotation patch near the path at frame i_ref backward and forward in time
    (nearest patch within 6 km of the last position); one frame forward only, `span` frames back."""
    def at(i):
        d = fd.load(fs_[i], want=("u", "v", "w"))
        return patches(low_vort(d)[1], d)
    ref = [p for p in at(i_ref) if np.hypot(p["xy"][0] - P0[0], p["xy"][1] - P0[1]) < 16]
    assert ref, "no rotation patch near the path"
    ref = max(ref, key=lambda p: p["cells"])
    out = {i_ref: ref}
    for step in (-1, 1):
        cur = ref
        for i in range(i_ref + step, i_ref + step * ((span if step < 0 else 1) + 1), step):
            if not 0 <= i < len(fs_):
                break
            c = [p for p in at(i) if np.hypot(p["xy"][0] - cur["xy"][0], p["xy"][1] - cur["xy"][1]) < 6.0]
            if not c:
                break
            cur = min(c, key=lambda p: np.hypot(p["xy"][0] - cur["xy"][0], p["xy"][1] - cur["xy"][1]))
            out[i] = cur
    return [dict(out[i], time=fd.mdt(ts[i]), i=i) for i in sorted(out)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--time", default="19:25")
    ap.add_argument("--nws", action="store_true")
    ap.add_argument("--ss", type=int, default=2)
    ap.add_argument("--loose", action="store_true")
    a = ap.parse_args()
    colors = "nws" if a.nws else "house"
    stem = "rotation" + ("_nws" if a.nws else "")
    fs_, ts = fd.files()
    i = SS.frame_index(a.time)
    t0 = time.time()
    tr = track(i, fs_, ts)
    here = next(p for p in tr if p["i"] == i)
    k = [n for n, p in enumerate(tr) if p["i"] == i][0]
    lo, hi = tr[max(k - 2, 0)], tr[min(k + 2, len(tr) - 1)]
    dt = (hi["i"] - lo["i"]) * 300.0
    motion = ((hi["xy"][0] - lo["xy"][0]) / dt, (hi["xy"][1] - lo["xy"][1]) / dt)       # km/s, the rotation's own
    d = fd.load(fs_[i], wind_fill=np.nan)
    vz, vlow = low_vort(d)
    img, dpx, cam = S.terrain(VIEW, ss=a.ss, ztop_m=11000.0)
    cm, norm, lo_, ticks, _ = K.dbz_style(colors)
    drape = S.drape_rgba(d["dbz_low"], cm, norm, lo_, alpha=.82)
    # streamlines relative to the rotation, seeded inside it
    agl = fd.ZS[:, None, None] - d["hgt"][None]
    near = np.hypot(XX - here["xy"][0], YY - here["xy"][1]) < 3.0
    m = (vz >= PATCH) & (agl > LOW[0]) & (agl < LOW[1]) & near[None]
    kk, jj, ii = np.nonzero(m)
    rng = np.random.default_rng(5)
    pick = rng.choice(len(kk), size=min(16, len(kk)), replace=False)
    p0 = np.stack([XX[jj[pick], ii[pick]], YY[jj[pick], ii[pick]], fd.ZS[kk[pick]]], 1).astype(np.float64)
    args = (d["u"][None], d["v"][None], d["w"][None], np.array([0.0]), d["hgt"], motion[0], motion[1], S.GX0, S.GY0,
            fd.Z0, S.GDX, fd.DZ)
    back, _ = TJ.advect(*args, p0, np.zeros(len(p0)), -5.0, 12 * 12, True)
    fwd, _ = TJ.advect(*args, p0, np.zeros(len(p0)), 5.0, 12 * 12, True)
    lines3d = []
    for b, f in zip(back, fwd):
        b, f = b[np.isfinite(b[:, 0])][::-1], f[np.isfinite(f[:, 0])]
        lines3d.append(np.vstack([b[:-1], f])[::3])
    rx0, rx1, ry0, ry1 = REGION
    inside = ((XX > rx0) & (XX < rx1) & (YY > ry0) & (YY < ry1)).astype(np.float32)     # air only over the cut block
    clipped = []
    for p in lines3d:
        ok = (p[:, 0] > rx0) & (p[:, 0] < rx1) & (p[:, 1] > ry0) & (p[:, 1] < ry1)
        lab_, n_ = ndi.label(ok)
        if n_:
            best = max(range(1, n_ + 1), key=lambda l: (lab_ == l).sum())
            clipped.append(p[lab_ == best])
    lines3d = clipped
    L = SS.draw_lines(cam, lines3d, width=4.4, head=(22, 13))
    liq = d["liq"] * inside[None]
    vz = vz * inside[None]
    d["w"] = d["w"] * inside[None]
    sun = S.sun_volume(liq, 1.35)
    out = S.air(img, dpx, cam, dens=liq, sunT=sun, kext=3.0, cap=.5,
                iso=[(vz, VORT_ISO, S.ROTATION, .96, VORT_ZMAX), (d["w"], SS.W_ISO, S.UPDRAFT, .38)],
                lines=L, xray=.9, drape=drape, shadow=.25, step_km=.04)
    t_all = time.time() - t0
    # ---- figure
    band_h = 1.5
    fig, kax, ax = K.figure(out, cam, band_h, crop_top_px=K.top_crop(out, cam))
    kax.text(0, band_h - .02, f"{fd.mdt(ts[i])} MDT", ha="left", va="top", color=INK,
             fontproperties=mm.font(19.5, "SemiBold"))
    for n, line in enumerate(("Sat 24 Oct 2026", "WOOF 333 m forecast from 5 pm", "Heights true to scale")):
        kax.text(0, band_h - .44 - .3 * n, line, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    ky = band_h - 1.08
    K.ramp(kax, 4.3, ky, 2.6, .15, K.HEIGHT_CMAP, K.HEIGHT_NORM, 2, 12, [2, 4, 6, 8, 10, 12], "Air flow, height in km")
    K.ramp(kax, 7.6, ky, 2.6, .15, cm, norm, 20, 75 if colors == "nws" else 70, ticks, "Rain at the ground, dBZ",
           over=True)
    K.swatch(kax, 4.3, band_h - .2, S.ROTATION, "Rotation, 0.01 per second")
    K.swatch(kax, 7.6, band_h - .2, "#efc3a6", "Updraft, rising 10 m/s")
    K.north(kax, cam, K.W_IN - .6, band_h - .75)
    gz = lambda x, y: OB.surface_z(cam, np.atleast_1d(x), np.atleast_1d(y)) * 1e3 / cam["ve"]
    pu, pv, _ = K.px(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1], gz(S.PATH_XY[:, 0], S.PATH_XY[:, 1]))
    ax.plot(pu, pv, color="white", lw=5.4, zorder=26, solid_capstyle="round")
    ax.plot(pu, pv, color=INK, lw=2.6, zorder=27, solid_capstyle="round")
    K.leader(ax, (pu.mean() - 5, pv.mean() - 4), (pu.mean() - 150, pv.mean() - 130))
    K.lab(ax, pu.mean() - 154, pv.mean() - 178, "Tornado path, 7:00–7:08 pm", ha="right", va="bottom",
          weight="SemiBold", size=13.2)
    K.lab(ax, pu.mean() - 154, pv.mean() - 134, "surveyed; not in the model", ha="right", va="bottom", color=INK2,
          size=12.2)
    # the rotation's track on the ground
    T = [p for p in tr if rx0 + .5 < p["xy"][0] < rx1 - .5 and ry0 + .5 < p["xy"][1] < ry1 - .5]
    tx, ty = np.array([p["xy"][0] for p in T]), np.array([p["xy"][1] for p in T])
    tu, tv, _ = K.px(cam, tx, ty, gz(tx, ty))
    ax.plot(tu, tv, color="white", lw=3.4, zorder=24)
    ax.plot(tu, tv, color=S.ROTATION, lw=1.5, zorder=25)
    for p, u, v in zip(T, tu, tv):
        now = p["i"] == i
        ax.plot([u], [v], marker="o", ms=8.5 if now else 6.0, color=S.ROTATION, mec="white", mew=1.2, ls="none",
                zorder=26)
        if now or (p["i"] % 2 == 0 and abs(p["i"] - i) > 1):          # every 10 minutes, and the time shown
            K.lab(ax, u + 14, v + 4, p["time"].replace(" pm", ""), size=12.4, weight="SemiBold" if now else None,
                  color=S.ROTATION)
    K.lab(ax, tu[0] - 14, tv[0], "low-level rotation centre", size=12.2, color=S.ROTATION, ha="right")
    avoid = [t.get_window_extent(fig.canvas.get_renderer()) for t in ax.texts]
    shown, hidden, missed = OB.draw_places(ax, cam, dpx, OB.place_points(["Santa Fe", "Eldorado", "Agua Fria"]),
                                           extra_labels=avoid)
    sb = OB.scale_bar_3d(ax, cam, 5.0)
    K.height_ruler(ax, cam, (rx0, ry0), VIEW["floor_m"], [2000, 4000, 6000, 8000], side=1)
    qa = K.save(fig, stem, a.round, strict=not a.loose)
    sp = [np.hypot(b["xy"][0] - a_["xy"][0], b["xy"][1] - a_["xy"][1]) / ((b["i"] - a_["i"]) * 300.0) * 3600
          for a_, b in zip(tr[:-1], tr[1:])]
    closest = min(tr, key=lambda p: np.hypot(p["xy"][0] - P0[0], p["xy"][1] - P0[1]))
    num = dict(time_mdt=fd.mdt(ts[i]), colors=colors, view=VIEW, vort_iso=VORT_ISO, low_layer_m_agl=LOW,
               patch_threshold=PATCH, track=[dict(time=p["time"], cells=p["cells"], vort_max=p["vort_max"],
                                                  w_above=p["w_above"], east_of_path_start_km=p["xy"][0] - float(P0[0]),
                                                  north_of_path_start_km=p["xy"][1] - float(P0[1])) for p in tr],
               track_speed_kmh_mean=float(np.mean(sp)), motion_used_ms=[motion[0] * 1e3, motion[1] * 1e3],
               closest=dict(time=closest["time"], km=float(np.hypot(closest["xy"][0] - P0[0],
                                                                      closest["xy"][1] - P0[1]))),
               n_streamlines=len(lines3d), places=dict(shown=shown, hidden=hidden, missed=missed), scale_bar=sb, qa=qa,
               seconds=round(t_all, 1))
    (K.OUT / f"{stem}_numbers.json").write_text(json.dumps(num, indent=1, default=str))
    print(json.dumps(num["track"]), num["track_speed_kmh_mean"], num["closest"])


if __name__ == "__main__":
    main()
