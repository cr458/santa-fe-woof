#!/usr/bin/env python3
"""Figure 4: composite reflectivity at 7:00 pm MDT (tornado start) in each HRRR run (instantaneous REFC, 3 km),
and MRMS observed composite reflectivity (1 km) at the scan nearest 7:00 pm, on figure 1's frame and scale.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_refl_7pm.py [house] [nws]

Two colour versions (both by default):
- house: stepped viridis classes, figures/tornado/reflectivity_7pm.png
- nws:   the NWS radar reflectivity scale (1 dBZ bins) taken from the official NWS Radar legend,
         https://radar.weather.gov/ridge/standard/KABX_0.gif (see nws_reflectivity.py),
         figures/tornado/reflectivity_7pm_nws.png
Both mask values under 20 dBZ, so the versions differ only in colour.

Reads data/tornado/hrrr_<cycle>.npz, mrms.npz.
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


def main(colors="house"):
    tc.configure(18)
    city, _ = tc.city_path()
    cmap, norm = tc.stepped(LEVELS) if colors == "house" else nws.cmap_norm(NWS_LO, NWS_HI)
    F = tc.FRAME
    FW, FH = F[1] - F[0], F[3] - F[2]
    ncol, gap, lm = 4, .20, .04
    pw = (fs.FIG_W - 2 * lm - (ncol - 1) * gap) / ncol
    ph = pw * FH / FW
    band, nrow = .42, 3
    H = nrow * (ph + band) + (nrow - 1) * .14 + .10
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    z = np.load(tc.DATA / "mrms.npz")
    kr = int(np.argmin(np.abs(z["MergedReflectivityQCComposite_t"] - hc.T_START.timestamp())))
    tobs = float(z["MergedReflectivityQCComposite_t"][kr])
    assert abs(tobs - hc.T_START.timestamp()) < 120
    X1, Y1 = tc.cell_corners_latlon(z["lat_0.010"], z["lon_0.010"])
    panels = [(c, None) for c in hc.CYCLES] + [("obs", None)]
    for i, (c, _) in enumerate(panels):
        r, k = divmod(i, ncol)
        x0 = lm + k * (pw + gap)
        y0 = H - (r + 1) * (ph + band) - r * .14
        ax = tc.map_axes(fig, [x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, ph / H], F)
        tc.draw_relief(ax, F)
        if c == "obs":
            ax.pcolormesh(X1, Y1, np.ma.masked_less(z["MergedReflectivityQCComposite"][kr], LEVELS[0]), cmap=cmap,
                          norm=norm, shading="flat", zorder=3, rasterized=True)
            label, bold = f"Observed, {tc.mdt(tobs)}", True
        else:
            d = np.load(tc.DATA / f"hrrr_{c:%Y%m%d%H}.npz")
            k7 = np.where(np.abs(d["refc_valid"] - hc.T_START.timestamp()) < 1)[0]
            assert len(k7) == 1
            X, Y = tc.cell_corners_hrrr(d)
            ax.pcolormesh(X, Y, np.ma.masked_less(d["refc"][k7[0]], LEVELS[0]), cmap=cmap, norm=norm,
                          shading="flat", zorder=3, rasterized=True)
            label, bold = tc.run_label(c), False
        tc.draw_context(ax, city, k=.8)
        fig.text(x0 / fs.FIG_W, (y0 + ph + band - .06) / H, label, ha="left", va="top",
                 fontproperties=tc.font(17, "SemiBold"), color=tc.INK)
    # key in the last slot
    x0 = lm + 3 * (pw + gap)
    y0 = H - 3 * (ph + band) - 2 * .14
    kax = fig.add_axes([x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, (ph + band) / H])
    kax.set_xlim(0, pw)
    kax.set_ylim(0, ph + band)
    kax.set_axis_off()
    top = ph + band - .06
    kax.text(.05, top, "Reflectivity, dBZ", fontproperties=tc.font(16, "SemiBold"), color=tc.INK, va="top")
    kax.text(.05, top - .32, "composite, at 7 pm", fontproperties=tc.font(15), color=tc.INK2, va="top")
    n = len(LEVELS)
    bh, cw = .21, .30
    if colors == "house":
        for j in range(n):
            col = cmap(j) if j < n - 1 else cmap.get_over()
            y = top - .80 - j * (bh + .06)
            kax.add_patch(plt.Rectangle((.05, y), cw, bh, color=col, lw=0))
            lab = f"{LEVELS[j]}–{LEVELS[j + 1]}" if j < n - 1 else f"{LEVELS[j]}+"
            kax.text(.05 + cw + .15, y + bh / 2, lab, va="center", fontproperties=tc.font(14), color=tc.INK2)
    else:                                       # same height as the house class list, 20 dBZ at the bottom
        L = (n - 1) * (bh + .06) + bh
        tc.ramp_key(kax, .05, top - .80 - (n - 1) * (bh + .06), L, cw, True, cmap, NWS_LO, NWS_HI,
                    range(20, 80, 10))
    ys = top - .80 - (n - 1) * (bh + .06) - .62
    assert ys > .12, ys
    tc.key_scale_north(kax, .05, ys, 25, F, pw, note="every map", arrow_in=.26)
    tc.save(fig, "reflectivity_7pm" + ("" if colors == "house" else "_nws"))


if __name__ == "__main__":
    for c in sys.argv[1:] or ["house", "nws"]:
        assert c in ("house", "nws"), c
        main(c)
