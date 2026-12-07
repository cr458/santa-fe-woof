#!/usr/bin/env python3
"""Figure 3: the HRRR environment near Santa Fe at 6 pm and 7 pm MDT, by run (9 am to 6 pm MDT), against the
Albuquerque (ABQ) 6 pm sounding and HRRR's own value at ABQ.

Near Santa Fe = cells within 20 km of the tornado path's midpoint: dot = median, whisker = 10th-90th percentile.
Sounding values are computed in hrrr_check.py from the University of Wyoming high-resolution (BUFR) list with the
same layer definitions as HRRR (90 hPa mixed layer, most unstable in the lowest 255 hPa, Bunkers right-mover SRH,
surface-to-6 km bulk shear, surface-parcel LCL).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_env.py

Reads data/tornado/analysis.json; writes figures/tornado/environment_by_cycle.png.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
# key in analysis env, sounding key, display name, unit
QUANT = [("mlcape", "mlcape", "Mixed-layer CAPE", "J/kg"),
         ("mucape", "mucape", "Most-unstable CAPE", "J/kg"),
         ("mlcin", "mlcin", "Mixed-layer CIN", "J/kg"),
         ("lcl_agl", "sb_lcl_agl_m", "Cloud base (LCL)", "m above ground"),
         ("srh01", "srh01", "Storm-relative helicity 0–1 km", "m²/s²"),
         ("srh03", "srh03", "Storm-relative helicity 0–3 km", "m²/s²"),
         ("shr06", "shear06_ms", "Bulk shear 0–6 km", "m/s")]
C6, C7, CABQ = "#463480", "#26ad81", fs.INK3                      # guideline viridis pair; grey = reference


def main():
    tc.configure(18)
    A = tc.load_analysis()
    snd = A["sounding"]["2026102500"]["uwyo"]
    cycles = hc.CYCLES
    v6, v7 = hc.V(25, 0).isoformat(), hc.V(25, 1).isoformat()
    ncol, nrow = 2, 4
    lm, gap_x, pw, ph, gap_y = .95, 1.05, 4.85, 1.95, 1.12
    H = nrow * (ph + gap_y) + .30
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    xs = np.arange(len(cycles))
    xt = [tc.run_label(c).replace(" run", "").replace(" am", "").replace(" pm", "").replace("Noon", "12")
          for c in cycles]
    for i, (key, skey, name, unit) in enumerate(QUANT):
        r, k = divmod(i, ncol)
        x0 = lm + k * (pw + gap_x)
        y0 = H - (r + 1) * (ph + gap_y) + .45
        ax = fig.add_axes([x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, ph / H])
        fs.clean(ax)
        vals = []
        for off, vk, col in ((-.17, v6, C6), (.17, v7, C7)):
            med = np.array([A["env"][c.isoformat()][vk][key]["median20"] for c in cycles])
            lo = np.array([A["env"][c.isoformat()][vk][key]["p10"] for c in cycles])
            hi = np.array([A["env"][c.isoformat()][vk][key]["p90"] for c in cycles])
            assert np.all(lo <= med + 1e-6) and np.all(med <= hi + 1e-6)
            ax.vlines(xs + off, lo, hi, color=col, lw=2.0, zorder=3)
            ax.plot(xs + off, med, "o", ms=7.5, color=col, mec="white", mew=.8, zorder=4)
            vals += [lo, hi]
        abq = np.array([A["env"][c.isoformat()][v6][key]["abq"] for c in cycles])
        ax.plot(xs, abq, "o", ms=6.5, mfc="white", mec=CABQ, mew=1.6, zorder=4)
        s = float(snd[skey])
        ax.axhline(s, color=tc.INK, lw=1.3, ls=(0, (5, 3)), zorder=2)
        vals += [abq, [s]]
        allv = np.concatenate([np.ravel(v) for v in vals])
        lo_, hi_ = float(allv.min()), float(allv.max())
        pad = .08 * (hi_ - lo_ if hi_ > lo_ else 1)
        lo_lim = min(0.0, lo_) - .4 * pad if key != "mlcin" else lo_ - pad
        hi_lim = hi_ + pad if key != "mlcin" else max(0.0, hi_) + .4 * pad
        ax.set_ylim(lo_lim, hi_lim)
        tk = plt.MaxNLocator(4).tick_values(lo_lim, hi_lim)
        ax.set_yticks(tk[(tk >= lo_lim) & (tk <= hi_lim)])                # only ticks inside the limits
        ax.set_xlim(-.6, len(cycles) - .4)
        ax.grid(axis="y", color=fs.FAINT, lw=1.0, zorder=0)
        ax.set_axisbelow(True)
        ax.set_xticks(xs, xt, fontsize=14)
        ax.tick_params(axis="y", labelsize=14)
        ax.text(0, 1.10, name, transform=ax.transAxes, fontproperties=tc.font(16, "SemiBold"), color=tc.INK,
                ha="left", va="bottom")
        ax.text(1, 1.10, unit, transform=ax.transAxes, fontproperties=tc.font(14), color=tc.INK2, ha="right",
                va="bottom")
        if r == nrow - 1 or (r == nrow - 2 and k == 1):
            ax.set_xlabel("HRRR run, MDT (9 am to 6 pm)", fontsize=14, color=tc.INK2, labelpad=6)
    # key in the empty last slot
    x0 = lm + (pw + gap_x)
    y0 = H - nrow * (ph + gap_y) + .45
    kax = fig.add_axes([x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, ph / H])
    kax.set_xlim(0, pw)
    kax.set_ylim(0, ph)
    kax.set_axis_off()
    rows = [("dot", C6, "Near Santa Fe, 6 pm"), ("dot", C7, "Near Santa Fe, 7 pm"),
            ("ring", CABQ, "HRRR at Albuquerque, 6 pm"), ("line", tc.INK, "Albuquerque sounding, 6 pm")]
    for j, (kind, col, text) in enumerate(rows):
        y = ph - .15 - j * .42
        if kind == "dot":
            kax.vlines(.25, y - .16, y + .16, color=col, lw=2.0)
            kax.plot(.25, y, "o", ms=7.5, color=col, mec="white", mew=.8)
        elif kind == "ring":
            kax.plot(.25, y, "o", ms=6.5, mfc="white", mec=col, mew=1.6)
        else:
            kax.plot([.05, .45], [y, y], color=col, lw=1.3, ls=(0, (5, 3)))
        kax.text(.62, y, text, va="center", fontproperties=tc.font(15), color=tc.INK)
    kax.text(.62, ph - .15 - 4 * .42 + .02, "whisker: 10th–90th percentile within 20 km", va="center",
             fontproperties=tc.font(13), color=tc.INK2)
    tc.save(fig, "environment_by_cycle")
    print({q[0]: round(float(snd[q[1]]), 1) for q in QUANT})


if __name__ == "__main__":
    main()
