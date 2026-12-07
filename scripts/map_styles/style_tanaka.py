"""Tanaka illuminated contours for 24 h new snow.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/style_tanaka.py [outdir] [--strict]

As sw_rain_2026/scripts/style_tanaka.py: the snow field (HRRR snowfall, smoothed over ~2 km) is filled in blue bands
and its contours are lit from the north-west, light where the "slope" faces the light and dark where it faces away,
thickest where it faces either squarely. The ground under it is a dim slate hillshade from the 100 m DEM.
"""
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.colors import LightSource
from scipy.ndimage import gaussian_filter, map_coordinates

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402

PAGE, GROUND = "#2c3239", np.array([.39, .43, .47])
FILLS = ["#c9dbea", "#a8c2d9", "#86a9ca", "#628fba", "#4474a7", "#2c5a90", "#1b406f"]
LIGHT, DARK = np.array([1, 1, 1]), np.array([.08, .10, .13])
TEXT, TEXT2 = "#eef1f4", "#b9c0c8"


def bands(vmax):
    cands = [1, 2, 4, 6, 8, 12, 18, 24, 30]
    return [b for b in cands if b < vmax][:7]


def lit_segments(xs, ys, z, level):
    gy, gx = np.gradient(z, -1.0, 1.0)                          # rows run north to south, 1 km spacing
    light = np.array([np.sin(np.deg2rad(315)), np.cos(np.deg2rad(315))])
    segs, cols, wids = [], [], []
    for line in c.contour_lines(xs, ys, z, level, min_len=4):
        mid = (line[1:] + line[:-1]) / 2
        fi, fj = (ys[0] - mid[:, 1]) / 1.0, (mid[:, 0] - xs[0]) / 1.0
        ge, gn = map_coordinates(gx, [fi, fj], order=1), map_coordinates(gy, [fi, fj], order=1)
        n = np.hypot(ge, gn) + 1e-9
        cc = (-np.stack([ge, gn], -1) / n[:, None]) @ light
        a = np.abs(cc)
        rgb = np.where((cc > 0)[:, None], LIGHT, DARK)
        segs += [line[i:i + 2] for i in range(len(line) - 1)]
        cols += [(*rgb[i], .35 + .65 * a[i]) for i in range(len(cc))]
        wids += list(.25 + 1.4 * a)
    return segs, cols, wids


def render(phone):
    cv = c.Canvas(phone, key_in=1.45, key_in_phone=2.2, bg=PAGE)
    ax, fs = cv.ax, cv.fs
    z, _, _ = c.dem()
    hs = LightSource(azdeg=315, altdeg=40).hillshade(gaussian_filter(z, 2), vert_exag=2,
                                                     dx=c.DEM_DX * 1e3, dy=c.DEM_DX * 1e3)
    ground = GROUND[None, None] * (.78 + .38 * hs[..., None])
    ax.imshow(np.clip(ground, 0, 1), extent=c.extent(), origin="upper", interpolation="bilinear", zorder=0)
    p = c.products()
    xs, ys = p["xs"], p["ys"]
    s = gaussian_filter(p["snow_in"], 1.0)
    lev = bands(s.max())
    ax.contourf(xs, ys[::-1], s[::-1], levels=lev + [1e4], colors=FILLS[:len(lev)], zorder=2)
    for L in lev:
        segs, cols, wids = lit_segments(xs, ys, s, L)
        ax.add_collection(LineCollection(segs, colors=cols, linewidths=np.array(wids) * (.7 if phone else 1),
                                         capstyle="round", zorder=3))
    hfx = c.halo((.11, .13, .16, .8), 2.2 if not phone else 1.7)
    for name in (["Santa Fe", "Los Alamos", "Española", "Las Vegas", "Pecos", "Cuba", "Mora"]
                 if not phone else ["Santa Fe", "Los Alamos", "Las Vegas"]):
        x, y = c.towns()[name]
        ax.plot(x, y, "o", ms=4.5 if not phone else 3, color="white", mec="#1d2228", mew=.7, zorder=21)
        c.place_label(ax, name, x, y, c.font("inter_semi" if name == "Santa Fe" else "inter", fs(10)), TEXT, hfx)
    for name, (x, y, e) in c.peaks().items():
        if phone and name not in ("Santa Fe Baldy", "Truchas Peak"):
            continue
        ax.plot(x, y, marker="^", ms=6 if not phone else 4.5, color=TEXT, mec="#1d2228", mew=.5, zorder=21)
        c.place_label(ax, name, x, y, c.font("inter_italic", fs(9.5)), TEXT, hfx)
    # the three SNOTEL sites of the event, with the forecast amount there
    for sid in ("922", "854", "1254"):
        n, x, y = c.snotel()[sid]
        v = float(c.sample(p["native"]["snow_in"], x, y)[0])
        ax.plot(x, y, "s", ms=5 if not phone else 3.6, color="#1d2228", mec=TEXT, mew=.9, zorder=21)
        if not phone:
            c.place_label(ax, f"{n} SNOTEL {v:.0f} in", x, y, c.font("inter", fs(9)), TEXT2, hfx)

    k = cv.key
    ch = c.hrrr_choice()
    w0, w1 = ch["window_utc"]
    head = f"New snow, 24 h to {c.mst(w1)}"
    if phone:
        k.text(.04, .9, head, fontproperties=c.font("inter_semi", fs(13)), color=TEXT, va="center")
        k.text(.04, .77, "HRRR snowfall, inches · HRRR 3 km, stand-in for WOOF 1 km",
               fontproperties=c.font("inter", fs(10.5)), color=TEXT2, va="center")
        y0, h, x0, wd = .5, .1, .04, .92
        sy, nx_ = .16, .9
    else:
        k.text(.03, .82, head, fontproperties=c.font("inter_semi", fs(11.5)), color=TEXT, va="center")
        k.text(.03, .65, "HRRR snowfall (its own snow depth), inches  ·  HRRR 3 km, stand-in for WOOF 1 km",
               fontproperties=c.font("inter", fs(9.5)), color=TEXT2, va="center")
        y0, h, x0, wd = .3, .14, .03, .5
        sy, nx_ = .36, .93
    cw = wd / len(lev)
    for i, (L, col) in enumerate(zip(lev, FILLS)):
        x = x0 + i * cw
        k.add_patch(__import__("matplotlib").patches.Rectangle((x, y0), cw * .94, h, fc=col, ec="none"))
        k.plot([x, x + cw * .94], [y0 + h] * 2, color="white", lw=1.1, alpha=.85)
        k.plot([x, x + cw * .94], [y0] * 2, color=tuple(DARK), lw=1.1)
        k.text(x, y0 - .06, f"{L}", ha="center", va="top", fontproperties=c.font("inter", fs(9.5)), color=TEXT2)
    k.text(x0 + len(lev) * cw - cw * .06, y0 - .06, "+ in", ha="center", va="top",
           fontproperties=c.font("inter", fs(9.5)), color=TEXT2)
    if not phone:
        k.plot([.585], [.37], "s", ms=5, color="#1d2228", mec=TEXT, mew=.9)
        k.text(.60, .3 + .07, "SNOTEL site", fontproperties=c.font("inter", fs(9.5)), color=TEXT2, va="center")
    sk_ = cv.fig.add_axes([0, 0, 1, cv.key_h / cv.h], label="scale")
    sk_.set_xlim(c.X0, c.X1)
    sk_.set_ylim(0, 1)
    sk_.set_axis_off()
    km = 20 if not phone else 40
    xs0 = c.X0 + (.72 if not phone else .04) * c.FW
    sk_.plot([xs0, xs0 + km], [sy, sy], color=TEXT2, lw=1.8, solid_capstyle="butt")
    sk_.text(xs0 + km / 2, sy + .05, f"{km} km", ha="center", va="bottom", fontproperties=c.font("inter", fs(9.5)),
             color=TEXT2)
    xn = c.X0 + nx_ * c.FW
    ah = .22 if not phone else .13
    sk_.annotate("", xy=(xn, sy + ah), xytext=(xn, sy - .03),
                 arrowprops=dict(arrowstyle="-|>", color=TEXT2, lw=1.3, mutation_scale=14))
    sk_.text(xn, sy + ah + .03, "N", ha="center", va="bottom", fontproperties=c.font("inter_semi", fs(10)), color=TEXT2)
    return cv


if __name__ == "__main__":
    c.run(render, "tanaka", "snow")
