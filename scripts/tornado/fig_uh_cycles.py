#!/usr/bin/env python3
"""Figure 1: HRRR 2-5 km updraft helicity, maximum over 6-8 pm MDT (the two hourly-max windows ending 7 and 8 pm),
for each run from 9 am to 6 pm MDT, around Santa Fe; surveyed tornado path, 25 km search circle, 333 m nest box,
1 km parent box and Santa Fe city limits.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_uh_cycles.py

Reads data/tornado/hrrr_<cycle>.npz and analysis.json (scripts/tornado/hrrr_check.py); writes
figures/tornado/uh_by_cycle.png (previous render moved to figures/tornado/previous/).
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
LEVELS = [10, 20, 30, 40, 50, 60]                    # nothing in the frame reaches 75 in any run
WIN = [hc.V(25, 1), hc.V(25, 2)]                    # hourly-max windows ending 7 pm and 8 pm MDT


def main():
    tc.configure(18)
    A = tc.load_analysis()
    rows = {r["cycle_utc"]: r for r in A["cycles"]}
    city, _ = tc.city_path()
    cmap, norm = tc.stepped(LEVELS)
    F = tc.FRAME
    FW, FH = F[1] - F[0], F[3] - F[2]
    ncol, gap, lm = 4, .20, .04
    pw = (fs.FIG_W - 2 * lm - (ncol - 1) * gap) / ncol
    ph = pw * FH / FW
    band = .66
    nrow = 3
    H = nrow * (ph + band) + (nrow - 1) * .14 + .10
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    vmax_all = 0.0
    for i, c in enumerate(hc.CYCLES):
        r, k = divmod(i, ncol)
        x0 = lm + k * (pw + gap)
        y0 = H - (r + 1) * (ph + band) - r * .14
        ax = tc.map_axes(fig, [x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, ph / H], F)
        tc.draw_relief(ax, F)
        d = np.load(tc.DATA / f"hrrr_{c:%Y%m%d%H}.npz")
        X, Y = tc.cell_corners_hrrr(d)
        ks = [int(np.where(np.abs(d["uh25_valid"] - w.timestamp()) < 1)[0][0]) for w in WIN]
        uh = d["uh25"][ks].max(0)
        cx, cy = tc.xy(d["lon"], d["lat"])
        inframe = (cx > F[0]) & (cx < F[1]) & (cy > F[2]) & (cy < F[3])
        vmax_all = max(vmax_all, float(uh[inframe].max()))
        ax.pcolormesh(X, Y, np.ma.masked_less(uh, LEVELS[0]), cmap=cmap, norm=norm, shading="flat", zorder=3,
                      rasterized=True)
        tc.draw_context(ax, city, k=.8)
        row = rows[c.isoformat()]
        # check the stored peak against this figure's own field (same cells, same windows)
        dist = hc.dist_to_path_km(d["lat"], d["lon"])
        assert abs(np.where(dist <= hc.SEARCH_KM, uh, -1).max() - row["peak_uh25_25km"]) < 1e-3
        if row["peak_uh25_25km"] >= LEVELS[0]:                      # ring every coloured peak (key: "Peak within 25 km")
            px, py = tc.xy(row["peak_lon"], row["peak_lat"])
            ax.plot(px, py, "o", ms=13, mfc="none", mec="white", mew=3.4, zorder=10)
            ax.plot(px, py, "o", ms=13, mfc="none", mec=tc.INK, mew=1.4, zorder=10)
        fig.text(x0 / fs.FIG_W, (y0 + ph + band - .06) / H, tc.run_label(c), ha="left", va="top",
                 fontproperties=tc.font(17, "SemiBold"), color=tc.INK)
        pk = row["peak_uh25_25km"]
        we = tc.mdt(datetime.fromisoformat(row["peak_window_end_utc"]), "%-I")    # hour window end, MDT
        ws = str(int(we) - 1)
        sub = (f"peak {pk:.0f}, {row['peak_dist_km']:.0f} km {row['peak_bearing_from_path']}, {ws}–{we} pm"
               if pk >= LEVELS[0] else f"peak {pk:.0f}, under {LEVELS[0]}")
        fig.text(x0 / fs.FIG_W, (y0 + ph + band - .38) / H, sub, ha="left", va="top",
                 fontproperties=tc.font(15), color=tc.INK2)
    # key in the two empty slots of the last row
    kx0 = lm + 2 * (pw + gap)
    ky_top = H - 2 * (ph + band) - 2 * .14
    kw = 2 * pw + gap
    kax = fig.add_axes([kx0 / fs.FIG_W, (ky_top - ph - band) / H, kw / fs.FIG_W, (ph + band) / H])
    kax.set_xlim(0, kw)
    kax.set_ylim(0, ph + band)
    kax.set_axis_off()
    top = ph + band - .08
    kax.text(.05, top, "2–5 km updraft helicity, m²/s²", fontproperties=tc.font(16, "SemiBold"), color=tc.INK,
             va="top")
    kax.text(.05, top - .34, "highest hourly maximum, 6–8 pm", fontproperties=tc.font(15), color=tc.INK2, va="top")
    bx0, bw, by, bh = .05, kw - .55, top - 1.12, .26
    n = len(LEVELS)
    for j in range(n):
        col = cmap(j) if j < n - 1 else cmap.get_over()
        kax.add_patch(plt.Rectangle((bx0 + j * bw / n, by), bw / n - .03, bh, color=col, lw=0))
        lab = f"{LEVELS[j]}" if j < n - 1 else f"{LEVELS[j]}+"
        kax.text(bx0 + j * bw / n, by - .07, lab, ha="left", va="top", fontproperties=tc.font(14), color=tc.INK2)
    # symbol key, drawn with the map's own styles
    items = [("path", "Tornado path"), ("nest", "333 m nest"), ("circle", "25 km from the path"),
             ("parent", "1 km parent"), ("ring", "Peak within 25 km"), ("city", "Santa Fe city limits")]
    yy = by - .62
    for j, (kind, text) in enumerate(items):
        col_x = .05 + (j % 2) * (kw / 2)
        y = yy - (j // 2) * .38
        sx = np.array([col_x, col_x + .42])
        if kind == "path":
            kax.plot(sx[[0]] + [.12, .30], [y, y], color="white", lw=6.5 * .8, solid_capstyle="round")
            kax.plot(sx[[0]] + [.12, .30], [y, y], color=tc.INK, lw=3.2 * .8, solid_capstyle="round")
        elif kind == "circle":
            kax.plot(sx, [y, y], color=tc.INK, lw=.9 * .8, ls=(0, (1.2, 2.2)))
        elif kind == "ring":
            kax.plot([col_x + .21], [y], "o", ms=13, mfc="none", mec="white", mew=3.4)
            kax.plot([col_x + .21], [y], "o", ms=13, mfc="none", mec=tc.INK, mew=1.4)
        elif kind == "nest":
            kax.plot(sx, [y, y], color=tc.INK, lw=1.1 * .8)
        elif kind == "parent":
            kax.plot(sx, [y, y], color=tc.INK2, lw=1.0 * .8, ls=(0, (5, 3)))
        elif kind == "city":
            kax.plot(sx, [y, y], color=tc.INK2, lw=.7 * .8)
        kax.text(col_x + .55, y, text, va="center", fontproperties=tc.font(14), color=tc.INK)
    tc.key_scale_north(kax, .05, yy - 3 * .38 - .42, 25, F, pw, arrow_in=.30)
    print("max 2-5 km UH in frame over 6-8 pm, all runs:", round(vmax_all, 1))
    assert vmax_all < 400
    tc.save(fig, "uh_by_cycle")


if __name__ == "__main__":
    main()
