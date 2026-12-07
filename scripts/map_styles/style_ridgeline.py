"""Ridgelines of 24 h new snow, as in sw_rain_2026/scripts/style_ridgeline.py.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/style_ridgeline.py [outdir] [--strict]

One line per west-east row of the 1 km grid, every `GAP` km from north (far) to south (near); each is lifted by the
HRRR snowfall along its row (smoothed over ~1 km) and filled black beneath, so nearer lines hide farther ones.
Baselines sit at their true north-south position on the map's own scale, so the snow keeps its real place.
"""
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402

INK, BG, DIM = "#f4f1ea", "#0b0b0b", "#8c8a85"
LIFT = 1.0                                     # km of lift per inch of new snow


def render(phone):
    cv = c.Canvas(phone, key_in=1.25, key_in_phone=1.9, bg=BG)
    ax, fs = cv.ax, cv.fs
    ax.set_facecolor(BG)
    p = c.products()
    xs, ys = p["xs"], p["ys"]
    s = gaussian_filter(p["snow_in"], 1.2)
    gap = 4.0 if phone else 2.6
    rows = np.arange(c.Y1 - 4, c.Y0 + 1, -gap)                     # north (far) first
    top = c.Y1 - 2
    for k, y in enumerate(rows):
        i = int(np.argmin(np.abs(ys - y)))
        prof = s[i]
        h = y + LIFT * prof
        h = np.minimum(h, top)
        ax.fill_between(xs, y - .3, h, color=BG, lw=0, zorder=2 * k)
        ax.plot(xs, h, color=INK, lw=1.0 if not phone else .8, zorder=2 * k + 1, solid_capstyle="round")
    hfx = c.halo(BG, 2.4 if not phone else 1.8)
    for name in (["Santa Fe", "Los Alamos", "Las Vegas", "Española"] if not phone else ["Santa Fe", "Las Vegas"]):
        x, y = c.towns()[name]
        ax.plot(x, y, "o", ms=3.5, color=DIM, zorder=500)
        c.place_label(ax, name, x, y, c.font("inter", fs(9.5)), DIM, hfx, zorder=501)
    j, i = np.unravel_index(np.argmax(s), s.shape)
    pk = c.peaks()
    near = min(pk, key=lambda n: np.hypot(pk[n][0] - xs[i], pk[n][1] - ys[j]))
    # key strip
    k = cv.key
    ch = c.hrrr_choice()
    head = f"NEW SNOW  ·  24 H TO {c.mst(ch['window_utc'][1]).upper()}"
    sub = f"MOST {s.max():.0f} IN NEAR {near.upper()}  ·  HRRR 3 KM, STAND-IN FOR WOOF 1 KM"
    if phone:
        k.text(.5, .86, head, ha="center", fontproperties=c.font("inter", fs(10.5)), color=DIM, va="center")
        k.text(.5, .74, sub, ha="center", fontproperties=c.font("inter", fs(9)), color=DIM, va="center")
        sy = .3
    else:
        k.text(.5, .82, head, ha="center", fontproperties=c.font("inter", fs(9.5)), color=DIM, va="center")
        k.text(.5, .64, sub, ha="center", fontproperties=c.font("inter", fs(9.5)), color=DIM, va="center")
        sy = .3
    sk_ = cv.fig.add_axes([0, 0, 1, cv.key_h / cv.h], label="scale")
    sk_.set_xlim(c.X0, c.X1)
    sk_.set_ylim(0, cv.key_h / cv.map_h * c.FH)                    # same km per inch vertically as the map
    sk_.set_axis_off()
    yy = sy * cv.key_h / cv.map_h * c.FH
    km = 20 if not phone else 40
    x0 = c.X0 + .04 * c.FW
    sk_.plot([x0, x0 + km], [yy, yy], color=INK, lw=1.4, solid_capstyle="butt")
    sk_.text(x0 + km / 2, yy + 1.2, f"{km} km", ha="center", va="bottom", fontproperties=c.font("inter", fs(9.5)),
             color=INK)
    bar = LIFT * 6
    xb = c.X1 - .06 * c.FW
    sk_.plot([xb, xb], [yy, yy + bar], color=INK, lw=1.4)
    for v in (yy, yy + bar):
        sk_.plot([xb - 1, xb + 1], [v, v], color=INK, lw=1.4)
    sk_.text(xb - 2, yy + bar / 2, "6 in", ha="right", va="center", fontproperties=c.font("inter", fs(9.5)),
             color=INK)
    xn = x0 + km + (12 if not phone else 18)
    sk_.annotate("", xy=(xn, yy + bar), xytext=(xn, yy - .2),
                 arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.2, mutation_scale=12))
    sk_.text(xn + 1.5, yy + bar * .45, "N", ha="left", va="center", fontproperties=c.font("inter", fs(9.5)),
             color=INK)
    return cv


if __name__ == "__main__":
    c.run(render, "ridgeline", "snow")
