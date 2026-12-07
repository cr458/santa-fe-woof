"""The same storm in the 1 km parent grid and the 333 m nest, same block, same camera, same time.

    NUMBA_NUM_THREADS=8 .venv_flow3d/bin/python -I scripts/flow3d/compare_1km.py --round N [--time 19:00]

Both grids are WOOF output from the same run. The 1 km fields are put on the drawing grid by bilinear interpolation
between 1 km columns (after the same height interpolation as the 333 m fields); nothing else is done to them.
House colours only: no reflectivity is coloured here.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import figkit as K  # noqa: E402
import scene as S  # noqa: E402
import storm_still as SS  # noqa: E402
from scene import fd, OB, M, mm, INK, INK2, plt  # noqa: E402
from scipy.ndimage import map_coordinates  # noqa: E402

XX, YY = np.meshgrid(S.GX0 + S.GDX * np.arange(S.G.shape[1]), S.GY0 + S.GDX * np.arange(S.G.shape[0]))


def parent_on_nest(path):
    d = fd.load(path, want=("w", "cloud"))
    g1 = M.Grid("WOOF 1 km (tornado run)", d["lat"], d["lon"], M.PM, 1.0)
    fi, fj = g1.frac(XX, YY)
    assert fi.min() > 0 and fj.min() > 0 and fi.max() < g1.shape[0] - 1 and fj.max() < g1.shape[1] - 1
    out = {}
    for k in ("w", "liq"):
        out[k] = np.stack([map_coordinates(lev, [fi, fj], order=1) for lev in d[k]]).astype(np.float32)
    hg = map_coordinates(d["hgt"], [fi, fj], order=1)
    below = fd.ZS[:, None, None] < hg[None]
    out["w"][below] = 0
    out["liq"][below] = 0
    return out, d, g1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--round", type=int, required=True)
    ap.add_argument("--time", default="19:00")
    ap.add_argument("--loose", action="store_true")
    a = ap.parse_args()
    fs2, ts2 = fd.files("d02")
    fs1, ts1 = fd.files("d01")
    i2 = SS.frame_index(a.time)
    i1 = ts1.index(ts2[i2])
    fine = fd.load(fs2[i2], want=("w", "cloud"))
    coarse, raw1, g1 = parent_on_nest(fs1[i1])
    img, dpx, cam = S.terrain(SS.VIEW, ss=2, ztop_m=12500.0)
    panels, nums = [], {}
    for name, f in (("WOOF 1 km", coarse), ("WOOF 333 m", fine)):
        sun = S.sun_volume(f["liq"], 1.35)
        foot = S.footprint_rgba((f["w"] >= SS.W_ISO).any(0), S.UPDRAFT)
        panels.append(S.air(img, dpx, cam, dens=f["liq"], sunT=sun, kext=3.0, cap=.93,
                            iso=[(f["w"], SS.W_ISO, S.UPDRAFT, .9)], drape=foot, shadow=.3, step_km=.06))
        nums[name] = dict(w_max_on_drawing_grid=float(f["w"].max()),
                          updraft_volume_km3=float((f["w"] >= SS.W_ISO).sum() * S.GDX ** 2 * fd.DZ / 1e3),
                          liquid_cloud_max_gkg=float(f["liq"].max()))
    inb = (raw1["lat"] >= fine["lat"].min()) & (raw1["lat"] <= fine["lat"].max()) & \
          (raw1["lon"] >= fine["lon"].min()) & (raw1["lon"] <= fine["lon"].max())
    nums["WOOF 1 km"]["w_max_native_in_block"] = float(raw1["w"][:, inb].max())
    crop = min(K.top_crop(p, cam) for p in panels)
    ims = [OB.downsample(p, cam["ss"])[crop:] for p in panels]
    h = K.W_IN * ims[0].shape[0] / ims[0].shape[1]
    band_h, lab_h = 1.1, .42
    Hh = band_h + 2 * (h + lab_h)
    fig = plt.figure(figsize=(K.W_IN, Hh), dpi=K.DPI)
    kax = M.inch_axes(fig, 0, Hh - band_h, K.W_IN, band_h)
    kax.text(0, band_h - .02, f"{fd.mdt(ts2[i2])} MDT", ha="left", va="top", color=INK,
             fontproperties=mm.font(19.5, "SemiBold"))
    kax.text(0, band_h - .44, "Sat 24 Oct 2026, one WOOF run, two grids", ha="left", va="top", color=INK2,
             fontproperties=mm.font(13.8))
    kax.text(0, band_h - .74, "Heights true to scale", ha="left", va="top", color=INK2, fontproperties=mm.font(13.8))
    K.swatch(kax, 5.6, band_h - .2, S.UPDRAFT, "Updraft, rising 10 m/s")
    K.swatch(kax, 8.6, band_h - .2, "#c3cad2", "Cloud water")
    K.north(kax, cam, K.W_IN - .6, band_h - .7)
    for n, (name, im) in enumerate(zip(("WOOF 1 km", "WOOF 333 m"), ims)):
        y0 = Hh - band_h - (n + 1) * (h + lab_h)
        lx = M.inch_axes(fig, 0, y0 + h, K.W_IN, lab_h)
        lx.text(0, lab_h - .06, name, ha="left", va="top", color=INK, fontproperties=mm.font(17, "SemiBold"))
        ax = M.inch_axes(fig, 0, y0, K.W_IN, h)
        ax.set_xlim(0, im.shape[1])
        ax.set_ylim(im.shape[0] + crop, crop)
        ax.imshow(im, extent=(0, im.shape[1], im.shape[0] + crop, crop), interpolation="nearest", zorder=1)
        pu, pv, _ = K.px(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1],
                         OB.surface_z(cam, S.PATH_XY[:, 0], S.PATH_XY[:, 1]) * 1e3 / cam["ve"])
        ax.plot(pu, pv, color="white", lw=5.0, zorder=26, solid_capstyle="round")
        ax.plot(pu, pv, color=INK, lw=2.4, zorder=27, solid_capstyle="round")
        if n == 0:
            K.leader(ax, (pu.mean() + 4, pv.mean() + 5), (pu.mean() + 150, pv.mean() + 330))
            K.lab(ax, pu.mean() + 150, pv.mean() + 336, "Tornado path, 7:00–7:08 pm", ha="center", va="top",
                  weight="SemiBold", size=13.2)
            K.lab(ax, pu.mean() + 150, pv.mean() + 380, "surveyed; not in the model", ha="center", va="top",
                  color=INK2, size=12.2)
        avoid = [t.get_window_extent(fig.canvas.get_renderer()) for t in ax.texts]
        OB.draw_places(ax, cam, dpx, OB.place_points(SS.PLACES), extra_labels=avoid)
        sb = OB.scale_bar_3d(ax, cam, 10.0)
        rx0, rx1, ry0, ry1 = cam["region"]
        K.height_ruler(ax, cam, (rx0, ry0), SS.VIEW["floor_m"], [4000, 8000, 12000], side=1)
    qa = K.save(fig, "grid_1km_vs_333m", a.round, strict=not a.loose)
    nums.update(time_mdt=fd.mdt(ts2[i2]), files=[Path(fs1[i1]).name, Path(fs2[i2]).name], scale_bar=sb, qa=qa,
                parent_grid=dict(shape=list(g1.shape), fit_err_m=g1.fit_err_m))
    (K.OUT / "grid_1km_vs_333m_numbers.json").write_text(json.dumps(nums, indent=1, default=str))
    print(json.dumps(nums, default=str))


if __name__ == "__main__":
    main()
