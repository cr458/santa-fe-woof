#!/usr/bin/env python3
"""WOOF 5 pm run [HRRR 23 UTC start]: 2-5 km updraft helicity swath over 6-8 pm MDT, on the 1 km grid (left column on
figure 1's frame) and the 333 m grid (bottom row, the nest). Left: the model's own UP_HELI_MAX (maximum over the time
steps of each output interval) at native resolution. Right: the same storms after block-averaging u, v, w to 3 km
(woof_check.py), on figure 1's HRRR scale, so they can be compared with HRRR's 3 km thresholds. House colours only:
updraft helicity has no NWS colour convention.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_woof_swath.py [tag]

Reads data/tornado/woof_<tag>_d0N.npz; writes figures/tornado/woof_uh_swath.png (tor23) or woof_uh_swath_<tag>.png.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
NATIVE = [25, 50, 100, 200, 400, 800]
EQ3 = [10, 20, 30, 40, 50, 60]                       # figure 1's HRRR scale
T0 = datetime(2026, 10, 25, 0, tzinfo=timezone.utc).timestamp()
T1 = datetime(2026, 10, 25, 2, tzinfo=timezone.utc).timestamp()


def key(kax, x0, y0, width, levels, cmap, title, sub):
    kax.text(x0, y0, title, fontproperties=tc.font(16, "SemiBold"), color=tc.INK, va="top")
    kax.text(x0, y0 - .32, sub, fontproperties=tc.font(15), color=tc.INK2, va="top")
    n = len(levels)
    by = y0 - 1.0
    for j in range(n):
        col = cmap(j) if j < n - 1 else cmap.get_over()
        kax.add_patch(plt.Rectangle((x0 + j * width / n, by), width / n - .03, .24, color=col, lw=0))
        kax.text(x0 + j * width / n, by - .07, f"{levels[j]}" + ("+" if j == n - 1 else ""), ha="left", va="top",
                 fontproperties=tc.font(14), color=tc.INK2)


EDGE = False


def legend_row(kax, x0, y, k=.8):
    items = [("obs", "Observed storm, hourly"), ("path", "Tornado path"), ("nest", "333 m nest"),
             ("circle", "25 km from the path")] + ([("grey", "Outside the 1 km grid")] if EDGE else [])
    x = x0
    for kind, text in items:
        if x + .52 + .11 * len(text) > fs.FIG_W - .1:          # wrap to a second row
            x, y = x0, y - .34
        if kind == "obs":
            kax.plot([x, x + .42], [y, y], color="white", lw=4.0 * k)
            kax.plot([x, x + .42], [y, y], color=tc.INK, lw=1.6 * k)
            kax.plot([x + .21], [y], "o", ms=6 * k, mfc="white", mec=tc.INK, mew=1.3)
        elif kind == "path":
            kax.plot([x + .12, x + .30], [y, y], color="white", lw=6.5 * k, solid_capstyle="round")
            kax.plot([x + .12, x + .30], [y, y], color=tc.INK, lw=3.2 * k, solid_capstyle="round")
        elif kind == "nest":
            kax.plot([x, x + .42], [y, y], color=tc.INK, lw=1.1 * k)
        elif kind == "parent":
            kax.plot([x, x + .42], [y, y], color=tc.INK2, lw=1.0 * k, ls=(0, (5, 3)))
        elif kind == "grey":
            kax.add_patch(plt.Rectangle((x, y - .08), .42, .16, facecolor="#d9d6cf", edgecolor=tc.INK2, lw=.6,
                                        ls=(0, (3, 2))))
        else:
            kax.plot([x, x + .42], [y, y], color=tc.INK, lw=.9 * k, ls=(0, (1.2, 2.2)))
        t = kax.text(x + .52, y, text, va="center", fontproperties=tc.font(14), color=tc.INK)
        kax.figure.canvas.draw()
        bb = t.get_window_extent().transformed(kax.transData.inverted())
        x = bb.x1 + .35


def main(tag="tor23"):
    tc.configure(18)
    city, _ = tc.city_path()
    ncm, nnm = tc.stepped(NATIVE)
    ecm, enm = tc.stepped(EQ3)
    F, N = tc.FRAME, tc.NEST_FRAME
    lm, gap = .04, .30
    pw = (fs.FIG_W - 2 * lm - gap) / 2
    hF = pw * (F[3] - F[2]) / (F[1] - F[0])
    hN = pw * (N[3] - N[2]) / (N[1] - N[0])
    band, keyh = .62, 2.25
    H = (hF + band) + .18 + (hN + band) + keyh
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    stats, edges = {}, {}
    z1 = tc.woof(tag, "d01")
    grid1 = (z1["lat"], z1["lon"])                    # this run's 1 km grid: drawn where it falls inside a frame
    rows = [("d01", F, hF, H - band - hF, "1 km grid"), ("d02", N, hN, keyh, "333 m grid")]
    for dom, frame, h, y0, gname in rows:
        z = tc.woof(tag, dom)
        sel = (z["time"] > T0) & (z["time"] <= T1)
        assert sel.sum() >= 8, sel.sum()
        nat = z["uh25_max"][sel].max(0)
        eq = z["uh25_3km"][sel].max(0)
        Xn, Yn = tc.corners_from_centres(z["lat"], z["lon"])
        Xe, Ye = tc.corners_from_centres(z["lat3"], z["lon3"])
        stats[dom] = (float(nat.max()), float(eq.max()))
        for c, (arr, X, Y, cm, nm, lo, title, sub) in enumerate((
                (nat, Xn, Yn, ncm, nnm, NATIVE[0], f"{gname}, as modelled", "2–5 km updraft helicity, 6–8 pm"),
                (eq, Xe, Ye, ecm, enm, EQ3[0], f"{gname}, at 3 km", "averaged to HRRR's grid, 6–8 pm"))):
            x0 = lm + c * (pw + gap)
            ax = tc.map_axes(fig, [x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, h / H], frame)
            tc.draw_relief(ax, frame)
            ax.pcolormesh(X, Y, np.ma.masked_less(arr, lo), cmap=cm, norm=nm, shading="flat", zorder=3,
                          rasterized=True)
            tc.draw_context(ax, city, k=.8, parent=False, circle=(dom == "d01"))
            edges[dom] = tc.draw_grid_edge(ax, *grid1, frame, k=.8)
            tc.shade_outside_grid(ax, *grid1, frame)
            tc.draw_obs_track(ax, k=.8)
            fig.text(x0 / fs.FIG_W, (y0 + h + band - .06) / H, title, ha="left", va="top",
                     fontproperties=tc.font(17, "SemiBold"), color=tc.INK)
            fig.text(x0 / fs.FIG_W, (y0 + h + band - .36) / H, sub, ha="left", va="top",
                     fontproperties=tc.font(15), color=tc.INK2)
            fr = frame
            if dom == "d01":                               # empty corners: north-east on the 1 km frame,
                tc.scale_bar(ax, fr, 25, x_frac=.58, y_frac=.93, k=.8, fs_pt=13)
                tc.north_arrow(ax, fr, x_frac=.93, y_frac=.84, length_frac=.07, k=.8, fs_pt=13)
            else:                                          # south-east on the nest
                tc.scale_bar(ax, fr, 10, x_frac=.55, y_frac=.06, k=.8, fs_pt=13)
                tc.north_arrow(ax, fr, x_frac=.93, y_frac=.06, length_frac=.07, k=.8, fs_pt=13)
    # keys under each column
    kax = fig.add_axes([0, 0, 1, keyh / H])
    kax.set_xlim(0, fs.FIG_W)
    kax.set_ylim(0, keyh)
    kax.set_axis_off()
    key(kax, lm, keyh - .12, pw - .4, NATIVE, ncm, "Updraft helicity, m²/s²", "as modelled (1 km and 333 m)")
    key(kax, lm + pw + gap, keyh - .12, pw - .4, EQ3, ecm, "Updraft helicity, m²/s²", "at 3 km, HRRR scale")
    global EDGE
    EDGE = any(edges.values())
    legend_row(kax, lm, .52)
    print("max native (d01, d02):", stats["d01"][0], stats["d02"][0], "| max at 3 km:", stats["d01"][1], stats["d02"][1])
    tc.save(fig, "woof_uh_swath" + ("" if tag == "tor23" else f"_{tag}"))


if __name__ == "__main__":
    main(*(sys.argv[1:] or ["tor23"]))
