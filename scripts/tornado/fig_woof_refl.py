#!/usr/bin/env python3
"""WOOF 5 pm run [HRRR 23 UTC start]: composite reflectivity at 7:00 pm MDT against MRMS.

Top row, figure 1's frame: MRMS (1 km), WOOF 1 km grid, and HRRR's own 5 pm run (3 km; the run WOOF started from).
Bottom row, the 333 m nest: MRMS, WOOF 1 km, WOOF 333 m. WOOF reflectivity is the column maximum of REFL_10CM
(instantaneous at 7:00 pm); MRMS is the scan nearest 7:00 pm; HRRR is REFC at 7:00 pm. Values under 20 dBZ are not
drawn.

Two colour versions (both by default): house (stepped viridis) -> woof_refl_7pm.png; NWS radar reflectivity scale
from https://radar.weather.gov/ridge/standard/KABX_0.gif (nws_reflectivity.py) -> woof_refl_7pm_nws.png.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_woof_refl.py [house] [nws] [--tag tor23]
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402
import nws_reflectivity as nws  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
LEVELS = [20, 30, 40, 45, 50, 55, 60]
NWS_LO, NWS_HI = 20, 75


def main(colors="house", tag="tor23"):
    tc.configure(18)
    city, _ = tc.city_path()
    cmap, norm = tc.stepped(LEVELS) if colors == "house" else nws.cmap_norm(NWS_LO, NWS_HI)
    t7 = hc.T_START.timestamp()
    # MRMS
    m = np.load(tc.DATA / "mrms.npz")
    kr = int(np.argmin(np.abs(m["MergedReflectivityQCComposite_t"] - t7)))
    assert abs(m["MergedReflectivityQCComposite_t"][kr] - t7) < 120
    Xm, Ym = tc.cell_corners_latlon(m["lat_0.010"], m["lon_0.010"])
    obs = m["MergedReflectivityQCComposite"][kr]
    # WOOF
    W = {}
    for dom in ("d01", "d02"):
        z = tc.woof(tag, dom)
        k = np.where(np.abs(z["time"] - t7) < 1)[0]
        assert len(k) == 1, dom
        W[dom] = (*tc.corners_from_centres(z["lat"], z["lon"]), z["refc"][k[0]])
    # HRRR 5 pm run [23 UTC]
    run = tc.RUN_INFO[tag]
    d = np.load(tc.DATA / f"hrrr_{run['hrrr']}.npz")
    kh = np.where(np.abs(d["refc_valid"] - t7) < 1)[0]
    assert len(kh) == 1
    Xh, Yh = tc.cell_corners_hrrr(d)
    hr = d["refc"][kh[0]]
    F, N = tc.FRAME, tc.NEST_FRAME
    z1 = tc.woof(tag, "d01")
    grid1, edge_drawn = (z1["lat"], z1["lon"]), False
    lm, gap = .04, .22
    pw = (fs.FIG_W - 2 * lm - 2 * gap) / 3
    hF = pw * (F[3] - F[2]) / (F[1] - F[0])
    hN = pw * (N[3] - N[2]) / (N[1] - N[0])
    band, keyh = .62, 1.55
    H = (hF + band) + .16 + (hN + band) + keyh
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    obs_lab = f"Observed, {tc.mdt(m['MergedReflectivityQCComposite_t'][kr])}"
    panels = [
        (F, H - band - hF, 0, obs_lab, "radar (MRMS), 1 km", (Xm, Ym, obs)),
        (F, H - band - hF, 1, "WOOF, 1 km grid", f"{run['label']}, 7:00 pm", W["d01"]),
        (F, H - band - hF, 2, "HRRR, 3 km", f"{run['label']}, 7:00 pm", (Xh, Yh, hr)),
        (N, keyh, 0, obs_lab, "radar (MRMS), 1 km", (Xm, Ym, obs)),
        (N, keyh, 1, "WOOF, 1 km grid", f"{run['label']}, 7:00 pm", W["d01"]),
        (N, keyh, 2, "WOOF, 333 m grid", f"{run['label']}, 7:00 pm", W["d02"]),
    ]
    for frame, y0, c, title, sub, (X, Y, a) in panels:
        h = hF if frame is F else hN
        x0 = lm + c * (pw + gap)
        ax = tc.map_axes(fig, [x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, h / H], frame)
        tc.draw_relief(ax, frame)
        ax.pcolormesh(X, Y, np.ma.masked_less(a, LEVELS[0]), cmap=cmap, norm=norm, shading="flat", zorder=3,
                      rasterized=True)
        tc.draw_context(ax, city, k=.8, parent=False, circle=frame is F)
        if title.startswith("WOOF"):
            edge_drawn |= tc.draw_grid_edge(ax, *grid1, frame, k=.8)
            tc.shade_outside_grid(ax, *grid1, frame)
        fig.text(x0 / fs.FIG_W, (y0 + h + band - .06) / H, title, ha="left", va="top",
                 fontproperties=tc.font(17, "SemiBold"), color=tc.INK)
        fig.text(x0 / fs.FIG_W, (y0 + h + band - .36) / H, sub, ha="left", va="top", fontproperties=tc.font(15),
                 color=tc.INK2)
        if c == 0:
            tc.scale_bar(ax, frame, 25 if frame is F else 10, x_frac=.55, y_frac=.05, k=.8, fs_pt=13)
            tc.north_arrow(ax, frame, x_frac=.93, y_frac=.05, length_frac=.08, k=.8, fs_pt=13)
    kax = fig.add_axes([0, 0, 1, keyh / H])
    kax.set_xlim(0, fs.FIG_W)
    kax.set_ylim(0, keyh)
    kax.set_axis_off()
    kax.text(lm, keyh - .12, "Reflectivity, dBZ", fontproperties=tc.font(16, "SemiBold"), color=tc.INK, va="top")
    kax.text(lm, keyh - .44, "composite, at 7 pm", fontproperties=tc.font(15), color=tc.INK2, va="top")
    bw = 2 * pw + gap - .4
    if colors == "house":
        n = len(LEVELS)
        for j in range(n):
            col = cmap(j) if j < n - 1 else cmap.get_over()
            kax.add_patch(plt.Rectangle((lm + j * bw / n, keyh - 1.12), bw / n - .03, .24, color=col, lw=0))
            kax.text(lm + j * bw / n, keyh - 1.19, f"{LEVELS[j]}" + ("+" if j == n - 1 else ""), ha="left", va="top",
                     fontproperties=tc.font(14), color=tc.INK2)
    else:
        tc.ramp_key(kax, lm + .25, keyh - 1.12, bw - .25, .24, False, cmap, NWS_LO, NWS_HI, range(20, 80, 10))
    # symbols, right of the colour key
    sx = lm + 2 * (pw + gap) + .1
    items = [("path", "Tornado path"), ("nest", "333 m nest"), ("circle", "25 km from the path")] + (
        [("grey", "Outside WOOF's 1 km grid")] if edge_drawn else [])
    for j, (kind, text) in enumerate(items):
        y = keyh - .25 - j * .34
        if kind == "path":
            kax.plot([sx + .12, sx + .30], [y, y], color="white", lw=5.2, solid_capstyle="round")
            kax.plot([sx + .12, sx + .30], [y, y], color=tc.INK, lw=2.6, solid_capstyle="round")
        elif kind == "nest":
            kax.plot([sx, sx + .42], [y, y], color=tc.INK, lw=.9)
        elif kind == "parent":
            kax.plot([sx, sx + .42], [y, y], color=tc.INK2, lw=.8, ls=(0, (5, 3)))
        elif kind == "grey":
            kax.add_patch(plt.Rectangle((sx, y - .08), .42, .16, facecolor="#d9d6cf", edgecolor=tc.INK2, lw=.6,
                                        ls=(0, (3, 2))))
        else:
            kax.plot([sx, sx + .42], [y, y], color=tc.INK, lw=.72, ls=(0, (1.2, 2.2)))
        kax.text(sx + .55, y, text, va="center", fontproperties=tc.font(14), color=tc.INK)
    near = hc.dist_to_path_km(tc.woof(tag, "d02")["lat"], tc.woof(tag, "d02")["lon"]) <= 10
    print(colors, "max within 10 km of the path at 7 pm: WOOF 333 m", float(W["d02"][2][near].max()))
    tc.save(fig, f"woof_refl_7pm{'' if tag == 'tor23' else '_' + tag}{'' if colors == 'house' else '_nws'}")


if __name__ == "__main__":
    args = sys.argv[1:]
    tag = "tor23"
    if "--tag" in args:
        tag = args[args.index("--tag") + 1]
        args = [a for a in args if a not in ("--tag", tag)]
    for c in args or ["house", "nws"]:
        assert c in ("house", "nws"), c
        main(c, tag)
