"""Storm hero still: the WOOF 333 m storm in the terrain block at one output time.

    NUMBA_NUM_THREADS=8 .venv_flow3d/bin/python -I scripts/flow3d/storm_still.py --round N [--time 19:00] [--nws]

Draws (all model output except the surveyed tornado path):
- liquid cloud water (QCLOUD) as a lit volume; the ice anvil is left out here (see README) and shown in storm_anvil;
- the updraft as the surface where air rises at 10 m/s;
- lowest-level reflectivity laid on the ground (house: blue water ramp; --nws: the NWS radar scale);
- streamlines of the wind relative to the moving storm at that instant, through the updraft, coloured by height.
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
from scene import fd, OB, M, mm, INK, INK2  # noqa: E402

VIEW = dict(look_az=320.0, dist=120.0, pitch=22.0, ve=1.0, floor_m=1300.0)
MOTION = (3.06e-3, 14.83e-3)                # km/s: median cell motion 6:00-8:00 pm (survey: cross-correlation of dBZ)
W_ISO = 10.0
PLACES = ["Santa Fe", "Eldorado", "Pojoaque", "Glorieta"]


def frame_index(hhmm):
    fs_, ts = fd.files()
    h, m = map(int, hhmm.split(":"))
    for i, t in enumerate(ts):
        loc = t.hour * 60 + t.minute - 360
        if loc % 1440 == h * 60 + m:
            return i
    raise SystemExit(f"no frame at {hhmm} MDT")


def streamlines(d, n_seed=30, seed=3, minutes_back=20, minutes_fwd=20, wmin=8.0, zlo=3000.0, zhi=6500.0, near=None,
                radius=14.0):
    """Storm-relative streamlines of the frozen wind field through the updraft. Seeds: random cells with w >= wmin
    between zlo and zhi (within `radius` km of `near` if given). Returns list of (n, 3) arrays, tail to head."""
    w = d["w"]
    XX, YY = np.meshgrid(S.GX0 + S.GDX * np.arange(S.G.shape[1]), S.GY0 + S.GDX * np.arange(S.G.shape[0]))
    m = (w >= wmin) & (fd.ZS[:, None, None] >= zlo) & (fd.ZS[:, None, None] <= zhi)
    if near is not None:
        m &= (np.hypot(XX - near[0], YY - near[1]) <= radius)[None]
    kk, jj, ii = np.nonzero(m)
    rng = np.random.default_rng(seed)
    cand = rng.choice(len(kk), size=min(4000, len(kk)), replace=False)
    P = np.stack([XX[jj[cand], ii[cand]], YY[jj[cand], ii[cand]], fd.ZS[kk[cand]] / 1e3], 1)
    pick_, dmin = [0], np.full(len(P), np.inf)
    while len(pick_) < min(n_seed, len(P)):                # farthest-point picks: seeds spread through the updrafts
        dmin = np.minimum(dmin, np.linalg.norm(P - P[pick_[-1]], axis=1))
        pick_.append(int(np.argmax(dmin)))
    pick = cand[pick_]
    p0 = np.stack([XX[jj[pick], ii[pick]], YY[jj[pick], ii[pick]], fd.ZS[kk[pick]]], 1).astype(np.float64)
    p0[:, :2] += rng.uniform(-.15, .15, (len(p0), 2))
    U, V, W = d["u"][None], d["v"][None], d["w"][None]
    t0 = np.zeros(len(p0))
    dt = 5.0
    args = (U, V, W, np.array([0.0]), d["hgt"], MOTION[0], MOTION[1], S.GX0, S.GY0, fd.Z0, S.GDX, fd.DZ)
    back, _ = TJ.advect(*args, p0, t0, -dt, int(minutes_back * 60 / dt), True)
    fwd, wf = TJ.advect(*args, p0, t0, dt, int(minutes_fwd * 60 / dt), True)
    out = []
    for b, f in zip(back, fwd):
        b = b[np.isfinite(b[:, 0])][::-1]
        f = f[np.isfinite(f[:, 0])]
        out.append(np.vstack([b[:-1], f])[::4])
    return out, p0


def updrafts(d, XX, YY, min_cells=150):
    """Connected bodies of air rising at W_ISO or faster, largest first, with the strongest low-level rotation
    (vertical vorticity 0.3-2 km above ground) within 3 km of each."""
    from scipy import ndimage as ndi
    lab, n = ndi.label(d["w"] >= W_ISO)
    vz = fd.vort_z(d["u"], d["v"], S.GDX * 1e3)
    agl = fd.ZS[:, None, None] - d["hgt"][None]
    vlow = np.where((agl > 300) & (agl < 2000), vz, 0).max(0)
    out = []
    for l in range(1, n + 1):
        m = lab == l
        if m.sum() < min_cells:
            continue
        kk, jj, ii = np.nonzero(m)
        x, y = float(XX[jj, ii].mean()), float(YY[jj, ii].mean())
        kt = kk.argmax()
        r = np.hypot(XX - x, YY - y) < 3.0
        out.append(dict(cells=int(m.sum()), volume_km3=float(m.sum() * S.GDX ** 2 * fd.DZ / 1e3), xy=[x, y],
                        base_m=float(fd.ZS[kk.min()]), top_m=float(fd.ZS[kk.max()]), w_max=float(d["w"][m].max()),
                        top_xyz=[float(XX[jj[kt], ii[kt]]), float(YY[jj[kt], ii[kt]]), float(fd.ZS[kk[kt]])],
                        from_path_start_km=[x - float(S.PATH_XY[0, 0]), y - float(S.PATH_XY[0, 1])],
                        vort_low_max=float(vlow[r].max())))
    return sorted(out, key=lambda u: -u["cells"])


def draw_lines(cam, lines3d, width=4.2, head=(20, 12.5)):
    L = S.empty_lines(cam)
    for p in lines3d:
        if len(p) < 6:
            continue
        cols = K.HEIGHT_CMAP(K.HEIGHT_NORM(p[:, 2] / 1e3))[:, :3]
        n = len(p)
        taper = np.clip(.45 + .55 * np.arange(n) / max(n * .35, 1), .45, 1.0)
        S.add_lines(L, cam, p, cols, width, taper=taper, head=head)
    return L


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--time", default="19:00")
    ap.add_argument("--nws", action="store_true")
    ap.add_argument("--stem", default=None)
    ap.add_argument("--width", type=int, default=2400)
    ap.add_argument("--ss", type=int, default=2)
    ap.add_argument("--anvil", action="store_true", help="draw ice and snow too (the anvil hides the storm)")
    ap.add_argument("--loose", action="store_true")
    ap.add_argument("--az", type=float, default=None)
    ap.add_argument("--pitch", type=float, default=None)
    ap.add_argument("--test", default=None, help="write to tests/ under this name")
    a = ap.parse_args()
    colors = "nws" if a.nws else "house"
    stem = a.stem or ("storm_anvil" if a.anvil else "storm_hero") + ("_nws" if a.nws else "")
    if a.az is not None:
        VIEW["look_az"] = a.az
    if a.pitch is not None:
        VIEW["pitch"] = a.pitch
    fs_, ts = fd.files()
    i = frame_index(a.time)
    t0 = time.time()
    d = fd.load(fs_[i], wind_fill=np.nan)
    img, dpx, cam = S.terrain(VIEW, width=a.width, ss=a.ss)
    t_terr = time.time() - t0
    # ---- air
    dens = d["cloud"] if a.anvil else d["liq"]
    kext = 1.2 if a.anvil else 3.0
    sun = S.sun_volume(dens, .45 * kext)
    cm, norm, lo, ticks, stepped = K.dbz_style(colors)
    drape = S.drape_rgba(d["dbz_low"], cm, norm, lo, alpha=.82)
    w10 = d["w"] >= W_ISO
    XX, YY = np.meshgrid(S.GX0 + S.GDX * np.arange(S.G.shape[1]), S.GY0 + S.GDX * np.arange(S.G.shape[0]))
    ups = updrafts(d, XX, YY)
    drape = S.over(S.footprint_rgba(w10.any(0), S.UPDRAFT), drape)
    lines3d, seeds = streamlines(d)
    L = draw_lines(cam, lines3d)
    t1 = time.time()
    out = S.air(img, dpx, cam, dens=dens, sunT=sun, kext=kext, cap=.93 if not a.anvil else .96,
                iso=[(d["w"], W_ISO, S.UPDRAFT, .9)], lines=L, xray=.75, drape=drape, shadow=.3, step_km=.06)
    t_air = time.time() - t1
    # ---- figure
    band_h = 1.5
    fig, kax, ax = K.figure(out, cam, band_h, crop_top_px=K.top_crop(out, cam))
    kax.text(0, band_h - .02, f"{fd.mdt(ts[i])} MDT", ha="left", va="top", color=INK,
             fontproperties=mm.font(19.5, "SemiBold"))
    for n, line in enumerate(("Sat 24 Oct 2026", "WOOF 333 m forecast from 5 pm", "Heights true to scale")):
        kax.text(0, band_h - .44 - .3 * n, line, ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    ky = band_h - 1.08
    K.ramp(kax, 4.3, ky, 2.6, .15, K.HEIGHT_CMAP, K.HEIGHT_NORM, 2, 12, [2, 4, 6, 8, 10, 12],
           "Air flow, height in km")
    hi = 75 if colors == "nws" else 70
    K.ramp(kax, 7.6, ky, 2.6, .15, cm, norm, 20, hi, ticks, "Rain at the ground, dBZ", over=True)
    K.swatch(kax, 4.3, band_h - .2, S.UPDRAFT, "Updraft, rising 10 m/s")
    K.swatch(kax, 7.6, band_h - .2, "#c3cad2", "Cloud water" if not a.anvil else "Cloud, ice and snow")
    K.north(kax, cam, K.W_IN - .6, band_h - .75)
    # ground marks and labels
    pu, pv, pd = K.px(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1], OB.surface_z(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1]) * 1e3
                      / cam["ve"])
    ax.plot(pu, pv, color="white", lw=5.0, zorder=26, solid_capstyle="round")
    ax.plot(pu, pv, color=INK, lw=2.4, zorder=27, solid_capstyle="round")
    K.leader(ax, (pu.mean() + 4, pv.mean() + 5), (pu.mean() + 150, pv.mean() + 330))
    K.lab(ax, pu.mean() + 150, pv.mean() + 336, "Tornado path, 7:00–7:08 pm", ha="center", va="top",
          weight="SemiBold", size=13.2)
    K.lab(ax, pu.mean() + 150, pv.mean() + 380, "surveyed; not in the model", ha="center", va="top", color=INK2,
          size=12.2)
    # updraft labels at each body's highest point; the one with the stronger low-level rotation is named for it
    col_top = np.where(w10, fd.ZS[:, None, None], 0).max(0)
    rot = max(ups, key=lambda u: u["vort_low_max"]) if ups else None
    for n, up in enumerate(ups[:2]):
        uu, uv, _ = K.px(cam, *up["top_xyz"])
        K.leader(ax, (uu[0], uv[0] - 4), (uu[0] - 60, uv[0] - 76))
        name = "Updraft" if up is not rot or len(ups) == 1 else "Rotating updraft"
        K.lab(ax, uu[0] - 64, uv[0] - 80, name, ha="right", va="bottom", weight="SemiBold", size=13.2)
    avoid = [t.get_window_extent(fig.canvas.get_renderer()) for t in ax.texts]
    shown, hidden, missed = OB.draw_places(ax, cam, dpx, OB.place_points(PLACES), extra_labels=avoid)
    sb = OB.scale_bar_3d(ax, cam, 10.0)
    rx0, rx1, ry0, ry1 = cam["region"]
    K.height_ruler(ax, cam, (rx0, ry0), VIEW["floor_m"], [4000, 8000, 12000], side=1)
    if a.test:
        K.save(fig, a.test, 1, strict=False, out=K.OUT / "tests")
        return
    qa = K.save(fig, stem, a.round, strict=not a.loose)
    # ---- numbers
    wmax = float(d["w"].max())
    k, j, ii = np.unravel_index(np.argmax(d["w"]), d["w"].shape)
    num = dict(time_mdt=fd.mdt(ts[i]), file=Path(fs_[i]).name, view=VIEW, vertical_exaggeration=VIEW["ve"],
               colors=colors, w_max=wmax, w_max_height_m=float(fd.ZS[k]), w_iso=W_ISO,
               updraft_volume_km3=float(w10.sum() * S.GDX ** 2 * fd.DZ / 1e3),
               updrafts=ups, updraft_top_m=float(col_top.max()), dbz_low_max=float(d["dbz_low"].max()),
               uh_max=float(d["UP_HELI_MAX"].max()), liquid_cloud_max_gkg=float(d["liq"].max()),
               n_streamlines=len(lines3d), storm_motion_ms=[MOTION[0] * 1e3, MOTION[1] * 1e3],
               places=dict(shown=shown, hidden=hidden, missed=missed), scale_bar=sb, qa=qa,
               seconds=dict(terrain=round(t_terr, 1), air=round(t_air, 1), total=round(time.time() - t0, 1)))
    (K.OUT / f"{stem}_numbers.json").write_text(json.dumps(num, indent=1, default=str))
    print(json.dumps(num["seconds"]))


if __name__ == "__main__":
    main()
