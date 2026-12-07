#!/usr/bin/env python3
"""Smooth animation, 5-9 pm MDT: composite reflectivity observed (MRMS) beside the WOOF 5 pm and 3 pm runs.

Real outputs: MRMS every ~2 min (native scan cadence), WOOF 333 m every 5 min, WOOF 1 km every 15 min. The frames in
between (every 18 s of storm time, shown at 30 frames per second, ~28 s in all) are ESTIMATED by motion-compensated
interpolation: flow_interp.py (OpenCV Farneback optical flow between consecutive real outputs, both neighbours warped
to the in-between time and blended by time weight; no cross-fades). Each source is interpolated on its own grid and
cadence. The 7:00 pm frame is held for 1 s. WOOF panels: the 1 km grid everywhere, the 333 m grid inside the nest
box; outside a run's 1 km grid is shaded grey. Values under 20 dBZ are not drawn.

Two colour versions (both by default): house (stepped viridis) -> woof_refl_anim.mp4; NWS radar reflectivity scale
from https://radar.weather.gov/ridge/standard/KABX_0.gif (nws_reflectivity.py) -> woof_refl_anim_nws.mp4; a still of
the 7:00 pm frame is kept beside each (..._7pm.png).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_woof_anim.py <work_dir> [house] [nws]
<work_dir> holds flow/<source>.npy from flow_interp.py (sources: mrms, tor23_d01, tor23_d02, tor21_d01, tor21_d02);
frames are written to <work_dir>/frames_<colors>/. Encoding: ffmpeg from /home/christopherren/sw_rain_2026/.venv_video
(imageio_ffmpeg), H.264, 30 frames/s. Up to 8 worker processes.
"""
from __future__ import annotations

import concurrent.futures as cf
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402
import nws_reflectivity as nws  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
FFMPEG = ("/home/christopherren/sw_rain_2026/.venv_video/lib/python3.12/site-packages/imageio_ffmpeg/binaries/"
          "ffmpeg-linux-x86_64-v9.0.2")
LEVELS = [20, 30, 40, 45, 50, 55, 60]
NWS_LO, NWS_HI = 20, 75
FIG_W, DPI, FPS, HOLD_S = 9.6, 200, 30, 1.0
F = tc.frame_around((34.85, 36.05, -106.55, -105.45), 0.0)
RUNS = [("tor23", "WOOF, 5 pm run"), ("tor21", "WOOF, 3 pm run")]


def _setup(work, colors):
    """Everything static, per worker: figure, relief, meshes (updated per frame), track line, clock."""
    tc.configure(13)
    flow = Path(work) / "flow"
    cmap, norm = tc.stepped(LEVELS) if colors == "house" else nws.cmap_norm(NWS_LO, NWS_HI)
    city, _ = tc.city_path()
    S = {"cmap": cmap, "norm": norm}
    S["t"] = np.load(flow / "mrms_time.npy")
    S["data"] = {k: np.load(flow / f"{k}.npy", mmap_mode="r") for k in
                 ("mrms", "tor23_d01", "tor23_d02", "tor21_d01", "tor21_d02")}
    for k in S["data"]:
        assert np.allclose(np.load(flow / f"{k}_time.npy"), S["t"]), k
    m = np.load(tc.DATA / "mrms_refl_native.npz")
    lm, gap = .05, .16
    pw = (FIG_W - 2 * lm - 2 * gap) / 3
    ph = pw * (F[3] - F[2]) / (F[1] - F[0])
    top, keyh = .80, 1.22
    H = round((ph + top + keyh) * DPI / 2) * 2 / DPI
    fig = plt.figure(figsize=(FIG_W, H), dpi=DPI)
    meshes = []
    t_o, la_o, lo_o = tc.obs_track()
    xo, yo = tc.xy(lo_o, la_o)
    lines = []
    for c in range(3):
        x0 = lm + c * (pw + gap)
        ax = tc.map_axes(fig, [x0 / FIG_W, keyh / H, pw / FIG_W, ph / H], F)
        tc.draw_relief(ax, F)
        if c == 0:
            X, Y = tc.cell_corners_latlon(m["lat"], m["lon"])
            meshes.append(("mrms", None, ax.pcolormesh(X, Y, np.ma.masked_all((len(m["lat"]), len(m["lon"]))), cmap=cmap,
                                                       norm=norm, shading="flat", zorder=3, rasterized=True)))
            title = "Observed (radar)"
        else:
            tag, title = RUNS[c - 1]
            z1, z2 = tc.woof(tag, "d01"), tc.woof(tag, "d02")
            X1, Y1 = tc.corners_from_centres(z1["lat"], z1["lon"])
            X2, Y2 = tc.corners_from_centres(z2["lat"], z2["lon"])
            from matplotlib.path import Path as MPath
            e = np.r_[np.c_[z2["lon"][0, :], z2["lat"][0, :]], np.c_[z2["lon"][:, -1], z2["lat"][:, -1]],
                      np.c_[z2["lon"][-1, ::-1], z2["lat"][-1, ::-1]], np.c_[z2["lon"][::-1, 0], z2["lat"][::-1, 0]]]
            in_nest = MPath(e).contains_points(np.c_[z1["lon"].ravel(), z1["lat"].ravel()]).reshape(z1["lon"].shape)
            meshes.append((f"{tag}_d01", in_nest, ax.pcolormesh(X1, Y1, np.ma.masked_all(z1["lat"].shape), cmap=cmap,
                                                               norm=norm, shading="flat", zorder=3, rasterized=True)))
            meshes.append((f"{tag}_d02", None, ax.pcolormesh(X2, Y2, np.ma.masked_all(z2["lat"].shape), cmap=cmap,
                                                            norm=norm, shading="flat", zorder=4, rasterized=True)))
            # outside this run's 1 km grid: pale grey, so no data never looks like no echo
            from matplotlib.patches import PathPatch
            ex, ey = tc.xy(np.r_[z1["lon"][0, :], z1["lon"][:, -1], z1["lon"][-1, ::-1], z1["lon"][::-1, 0]],
                           np.r_[z1["lat"][0, :], z1["lat"][:, -1], z1["lat"][-1, ::-1], z1["lat"][::-1, 0]])
            outer = [(F[0], F[2]), (F[1], F[2]), (F[1], F[3]), (F[0], F[3]), (F[0], F[2])]
            verts = outer + list(zip(ex[::-1], ey[::-1])) + [(ex[-1], ey[-1])]
            codes = [MPath.MOVETO] + [MPath.LINETO] * 3 + [MPath.CLOSEPOLY] + [MPath.MOVETO] + \
                [MPath.LINETO] * (len(ex) - 1) + [MPath.CLOSEPOLY]
            ax.add_patch(PathPatch(MPath(verts, codes), facecolor="#d9d6cf", edgecolor="none", alpha=.85, zorder=5))
            tc.draw_grid_edge(ax, z1["lat"], z1["lon"], F, k=.6)
        tc.draw_context(ax, city, k=.6, parent=False, circle=False)
        ax.plot(*tc.PATH_XY, color="white", lw=4.2, zorder=8, solid_capstyle="round")
        ax.plot(*tc.PATH_XY, color=tc.INK, lw=2.0, zorder=9, solid_capstyle="round")
        lw_, = ax.plot([], [], color="white", lw=2.6, zorder=10)
        li_, = ax.plot([], [], color=tc.INK, lw=1.1, zorder=11)
        lines.append((lw_, li_))
        fig.text(x0 / FIG_W, (keyh + ph + .06) / H, title, ha="left", va="bottom",
                 fontproperties=tc.font(13.5, "SemiBold"), color=tc.INK)
    clock = fig.text(lm / FIG_W, (H - .04) / H, "", ha="left", va="top", fontproperties=tc.font(17, "SemiBold"),
                     color=tc.INK)
    fig.text((lm + 1.45) / FIG_W, (H - .10) / H, "MDT, Saturday 24 Oct 2026", ha="left", va="top",
             fontproperties=tc.font(12), color=tc.INK2)
    # key
    kax = fig.add_axes([0, 0, 1, keyh / H])
    kax.set_xlim(0, FIG_W)
    kax.set_ylim(0, keyh)
    kax.set_axis_off()
    kax.text(lm, keyh - .06, "Reflectivity, dBZ", fontproperties=tc.font(12, "SemiBold"), color=tc.INK, va="top")
    bw = pw + .6
    if colors == "house":
        n = len(LEVELS)
        for j in range(n):
            col = cmap(j) if j < n - 1 else cmap.get_over()
            kax.add_patch(plt.Rectangle((lm + j * bw / n, keyh - .52), bw / n - .02, .16, color=col, lw=0))
            kax.text(lm + j * bw / n, keyh - .56, f"{LEVELS[j]}" + ("+" if j == n - 1 else ""), ha="left", va="top",
                     fontproperties=tc.font(10.5), color=tc.INK2)
    else:
        tc.ramp_key(kax, lm + .15, keyh - .52, bw - .15, .16, False, cmap, NWS_LO, NWS_HI, range(20, 80, 10),
                    fs_pt=10.5)
    sx = lm + bw + .45
    kax.plot([sx, sx + .3], [keyh - .18, keyh - .18], color=tc.INK, lw=1.1)
    kax.text(sx + .38, keyh - .18, "Observed storm track so far", va="center", fontproperties=tc.font(10.5), color=tc.INK)
    kax.plot([sx + .08, sx + .22], [keyh - .46, keyh - .46], color=tc.INK, lw=2.0, solid_capstyle="round")
    kax.text(sx + .38, keyh - .46, "Tornado path; box: 333 m grid", va="center", fontproperties=tc.font(10.5),
             color=tc.INK)
    kax.add_patch(plt.Rectangle((sx, keyh - .80), .3, .14, facecolor="#d9d6cf", edgecolor="none"))
    kax.text(sx + .38, keyh - .73, "Outside the model's 1 km grid", va="center", fontproperties=tc.font(10.5),
             color=tc.INK)
    kax.text(lm, .13, "Frames between real outputs (radar every ~2 min, WOOF every 5 min at 333 m and 15 min at 1 km) "
             "are estimated from storm motion.", va="center", fontproperties=tc.font(10.5), color=tc.INK2)
    L = 25 * tc.map_factor(F) / (F[1] - F[0]) * pw
    xs = FIG_W - lm - L - .45
    kax.plot([xs, xs + L], [keyh - .60, keyh - .60], color=tc.INK2, lw=1.4)
    kax.text(xs + L / 2, keyh - .52, "25 km", ha="center", va="bottom", fontproperties=tc.font(10.5), color=tc.INK2)
    kax.annotate("", xy=(xs + L + .28, keyh - .22), xytext=(xs + L + .28, keyh - .62),
                 arrowprops=dict(arrowstyle="-|>", lw=1.0, color=tc.INK2, mutation_scale=9))
    kax.text(xs + L + .36, keyh - .42, "N", va="center", fontproperties=tc.font(10.5, "SemiBold"), color=tc.INK2)
    S.update(fig=fig, meshes=meshes, lines=lines, clock=clock, t_o=t_o, xo=xo, yo=yo)
    return S


def _render(args):
    work, colors, idx = args
    S = _setup(work, colors)
    out = Path(work) / f"frames_{colors}"
    gate = {}
    for n in idx:
        t = S["t"][n]
        for key, in_nest, mesh in S["meshes"]:
            a = np.asarray(S["data"][key][n], dtype="f4")
            mask = a < 20
            if in_nest is not None:
                mask |= in_nest
            mesh.set_array(np.ma.array(a, mask=mask))
        sel = S["t_o"] <= t
        if sel.sum() > 1:
            x = np.r_[S["xo"][sel], np.interp(t, S["t_o"], S["xo"])]
            y = np.r_[S["yo"][sel], np.interp(t, S["t_o"], S["yo"])]
            for lw_, li_ in S["lines"]:
                lw_.set_data(x, y)
                li_.set_data(x, y)
        S["clock"].set_text(tc.mdt(t, "%-I:%M %p"))
        if n == idx[0] or abs(t - hc.T_START.timestamp()) < 1:
            gate[int(n)] = fs.text_gate(S["fig"])
        S["fig"].savefig(out / f"r{n:04d}.png", dpi=DPI)
    plt.close(S["fig"])
    return gate


def main(work, colors="house"):
    out = Path(work) / f"frames_{colors}"
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    t = np.load(Path(work) / "flow" / "mrms_time.npy")
    chunks = np.array_split(np.arange(len(t)), 8)
    with cf.ProcessPoolExecutor(max_workers=8) as ex:
        gates = list(ex.map(_render, [(work, colors, c) for c in chunks]))
    print("text gate:", {k: v for g in gates for k, v in g.items()})
    # frame sequence with the 7:00 pm frame held for HOLD_S seconds
    k7 = int(np.argmin(np.abs(t - hc.T_START.timestamp())))
    assert abs(t[k7] - hc.T_START.timestamp()) < 1
    seq = list(range(k7 + 1)) + [k7] * int(FPS * HOLD_S - 1) + list(range(k7 + 1, len(t)))
    for j, n in enumerate(seq):
        os.link(out / f"r{n:04d}.png", out / f"s{j:05d}.png")
    name = "woof_refl_anim" + ("" if colors == "house" else "_nws")
    prev = tc.OUT / "previous"
    prev.mkdir(exist_ok=True)
    for p in (tc.OUT / f"{name}.mp4", tc.OUT / f"{name}_7pm.png"):
        if p.exists():
            p.rename(prev / f"{p.stem}_{datetime.fromtimestamp(p.stat().st_mtime):%Y%m%d_%H%M%S}{p.suffix}")
    mp4 = tc.OUT / f"{name}.mp4"
    subprocess.run([FFMPEG, "-y", "-loglevel", "error", "-framerate", str(FPS), "-i", str(out / "s%05d.png"),
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-preset", "slow", str(mp4)], check=True)
    shutil.copy(out / f"r{k7:04d}.png", tc.OUT / f"{name}_7pm.png")
    print(f"{mp4}: {len(seq)} frames at {FPS} fps = {len(seq) / FPS:.1f} s, {mp4.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    w = sys.argv[1]
    for c in sys.argv[2:] or ["house", "nws"]:
        assert c in ("house", "nws"), c
        main(w, c)
