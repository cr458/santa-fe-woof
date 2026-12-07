"""1870s Wheeler Survey sheet: hachures from the real slope, copperplate lettering, 24 h new snow as washes.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/style_wheeler.py [outdir] [--strict]

Hachures (Lehmann's rule: steeper slopes darker) are short strokes along the fall line of the 100 m DEM smoothed to
~300 m, on a jittered grid; stroke weight grows with slope. New snow (HRRR snowfall, smoothed over ~2 km) is laid on
as Prussian-blue washes in bands with inked isolines. Lettering: IM Fell English (roman, italic, small caps).
"""
import numpy as np
from matplotlib.collections import LineCollection
from matplotlib.patches import Rectangle
from scipy.ndimage import gaussian_filter, map_coordinates

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402

PAPER, SEPIA, INK, PRUSSIAN, RIVER = "#efe5cc", "#4b311c", "#2c2118", "#23406e", "#3c6c9e"
WASH = ["#c9dbeb", "#9fc0de", "#6f9cc8", "#4677ad"]


def hachures(phone):
    """Lehmann hachures laid in rows along contours (every `dz` m) of the DEM smoothed to ~300 m: from points every
    `ds` km along each contour a stroke runs downhill toward the next row, its weight growing with slope."""
    z, xs, ys = c.dem()
    zs = gaussian_filter(z, 3)
    gy, gx = np.gradient(zs, -c.DEM_DX * 1e3, c.DEM_DX * 1e3)      # north, east components (m per m)
    dz, ds = (150, .55) if phone else (100, .32)
    segs, slopes = [], []
    for lev in np.arange(1700, 4000, dz):
        for line in c.contour_lines(xs, ys, zs, lev, min_len=1.0):
            d = np.r_[0, np.cumsum(np.hypot(*np.diff(line, axis=0).T))]
            t = np.arange(ds / 2, d[-1], ds)
            px, py = np.interp(t, d, line[:, 0]), np.interp(t, d, line[:, 1])
            fi, fj = (ys[0] - py) / c.DEM_DX, (px - xs[0]) / c.DEM_DX
            ge, gn = map_coordinates(gx, [fi, fj], order=1), map_coordinates(gy, [fi, fj], order=1)
            g = np.hypot(ge, gn)
            sl = np.degrees(np.arctan(g))
            ok = sl > 4
            run = np.minimum(dz / 1e3 / np.maximum(g, 1e-3), 1.1)       # km to the next row down, capped
            ux, uy = -ge / np.maximum(g, 1e-9), -gn / np.maximum(g, 1e-9)   # downhill
            a = np.c_[px, py]
            b = np.c_[px + ux * run * .92, py + uy * run * .92]
            segs += [np.stack([a[k], b[k]]) for k in np.flatnonzero(ok)]
            slopes += list(sl[ok])
    sl = np.array(slopes)
    w = np.clip((sl - 4) / 28, 0, 1) ** .8
    return segs, (.18 + 1.05 * w) * (.7 if phone else 1), .45 + .5 * w


def render(phone):
    cv = c.Canvas(phone, key_in=1.55, key_in_phone=2.25, bg=PAPER)
    ax, fs = cv.ax, cv.fs
    ax.add_patch(Rectangle((c.X0, c.Y0), c.FW, c.FH, fc=PAPER, ec="none", zorder=0))
    p = c.products()
    xs, ys = p["xs"], p["ys"]
    s = gaussian_filter(p["snow_in"], 1.0)
    cands = [2, 6, 12, 18, 24, 36]
    lev = [v for v in cands if v < s.max()][:4]
    ax.contourf(xs, ys[::-1], s[::-1], levels=lev + [1e4], colors=WASH[:len(lev)], alpha=.74, zorder=1)
    segs, lw, al = hachures(phone)
    ax.add_collection(LineCollection(segs, colors=[(*__import__("matplotlib").colors.to_rgb(SEPIA), a) for a in al],
                                     linewidths=lw, capstyle="butt", zorder=2))
    for L in lev:
        for seg in c.contour_lines(xs, ys, s, L, min_len=6 if not phone else 12):
            ax.plot(seg[:, 0], seg[:, 1], color=PRUSSIAN, lw=.9 if not phone else .65, zorder=3,
                    ls=(0, (4, 1.5)) if L == lev[0] else "-")
    for name, ss in c.rivers().items():
        for seg in ss:
            ax.plot(seg[:, 0], seg[:, 1], color=RIVER, lw=1.2 if not phone else .9, zorder=4)
    hfx = c.halo(PAPER, 2.4 if not phone else 1.8)
    if not phone:
        for name, frac in (("Rio Grande", .62), ("Pecos", .5)):
            segs_r = sorted(c.rivers().get(name, []), key=len, reverse=True)
            for seg in segs_r:
                inside = seg[(seg[:, 0] > c.X0 + 5) & (seg[:, 0] < c.X1 - 5) & (seg[:, 1] > c.Y0 + 5) &
                             (seg[:, 1] < c.Y1 - 5)]
                if len(inside) > 20:
                    c.label_line(ax, inside, name, RIVER, c.font("fell_italic", fs(12)), hfx,
                                 fracs=(frac, .4, .6, .3, .7))
                    break
    for name in (["Santa Fe", "Los Alamos", "Española", "Las Vegas", "Pecos", "Cuba", "Abiquiu", "Mora"]
                 if not phone else ["Santa Fe", "Las Vegas", "Española", "Los Alamos"]):
        x, y = c.towns()[name]
        ax.plot(x, y, "o", ms=5.5 if not phone else 4, mfc=PAPER, mec=INK, mew=1.0, zorder=21)
        ax.plot(x, y, "o", ms=1.6, color=INK, zorder=22)
        big = name == "Santa Fe"
        c.place_label(ax, name.upper() if big else name, x, y, c.font("fell", fs(13 if big else 11)), INK, hfx)
    for name, (x, y, e) in c.peaks().items():
        if phone and name not in ("Santa Fe Baldy", "Truchas Peak"):
            continue
        ax.plot(x, y, marker="^", ms=5 if not phone else 4, color=INK, mec="none", zorder=21)
        lab = name.replace("Peak", "Pk.").replace("Santa Fe Baldy", "Santa Fe Baldy")
        c.place_label(ax, f"{lab}  {e * 3.28084:,.0f}" if not phone else lab, x, y,
                      c.font("fell_sc", fs(10.5)), INK, hfx)
    # neat line: thin inner, heavy outer
    for inset, lw in ((0, 2.2), (1.2, .6)):
        ax.add_patch(Rectangle((c.X0 + inset, c.Y0 + inset), c.FW - 2 * inset, c.FH - 2 * inset, fill=False,
                               ec=INK, lw=lw * (.8 if phone else 1), zorder=30))

    k = cv.key
    ch = c.hrrr_choice()
    w1 = c.mst(ch["window_utc"][1])
    if phone:
        k.text(.5, .9, "N E W   S N O W", ha="center", fontproperties=c.font("fell_sc", fs(17)), color=INK,
               va="center")
        k.text(.5, .78, f"in the twenty-four hours to {w1}", ha="center",
               fontproperties=c.font("fell_italic", fs(12)), color=INK, va="center")
        k.text(.5, .68, "HRRR 3 km, stand-in for WOOF 1 km  ·  HRRR snowfall, inches", ha="center",
               fontproperties=c.font("fell_italic", fs(10.5)), color=SEPIA, va="center")
        y0, h, x0, wd = .5, .09, .1, .8
        sy, mx = .1, .06
    else:
        k.text(.03, .80, "N E W   S N O W", fontproperties=c.font("fell_sc", fs(17)), color=INK, va="center")
        k.text(.03, .60, f"in the twenty-four hours to {w1}", fontproperties=c.font("fell_italic", fs(12.5)),
               color=INK, va="center")
        k.text(.03, .43, "HRRR 3 km, stand-in for WOOF 1 km  ·  HRRR snowfall, inches",
               fontproperties=c.font("fell_italic", fs(10.5)), color=SEPIA, va="center")
        y0, h, x0, wd = .22, .13, .03, .34
        sy, mx = .4, .6
    cw = wd / len(lev)
    for i, (L, col) in enumerate(zip(lev, WASH)):
        k.add_patch(Rectangle((x0 + i * cw, y0), cw * .92, h, fc=col, alpha=.62, ec=PRUSSIAN, lw=.6))
        nxt = lev[i + 1] if i + 1 < len(lev) else None
        k.text(x0 + i * cw + cw * .46, y0 - .05, f"{L}–{nxt}" if nxt else f"{L}+", ha="center", va="top",
               fontproperties=c.font("fell", fs(11)), color=INK)
    # scale of miles and kilometres, alternating bars, in a key axes on the map's km scale
    sk_ = cv.fig.add_axes([0, 0, 1, cv.key_h / cv.h], label="scale")
    sk_.set_xlim(c.X0, c.X1)
    sk_.set_ylim(0, 1)
    sk_.set_axis_off()
    xs0 = c.X0 + mx * c.FW
    mi = 1.609344
    nseg = 4 if not phone else 4
    step_mi = 5 if not phone else 10
    for i in range(nseg):
        sk_.add_patch(Rectangle((xs0 + i * step_mi * mi, sy), step_mi * mi, .045, fc=INK if i % 2 == 0 else PAPER,
                                ec=INK, lw=.7))
        sk_.text(xs0 + i * step_mi * mi, sy + .07, f"{i * step_mi}", ha="center", va="bottom",
                 fontproperties=c.font("fell", fs(10.5)), color=INK)
    sk_.text(xs0 + nseg * step_mi * mi, sy + .07, f"{nseg * step_mi}", ha="center", va="bottom",
             fontproperties=c.font("fell", fs(10.5)), color=INK)
    sk_.text(xs0 + nseg * step_mi * mi / 2, sy + .2, "Scale of Statute Miles", ha="center", va="bottom",
             fontproperties=c.font("fell_italic", fs(11)), color=INK)
    km = 20 if not phone else 40
    sk_.plot([xs0, xs0 + km], [sy - .07] * 2, color=INK, lw=1.2, solid_capstyle="butt")
    sk_.text(xs0 + km + 1.5, sy - .07, f"{km} kilometres", ha="left", va="center",
             fontproperties=c.font("fell_italic", fs(10.5)), color=INK)
    xn = c.X0 + (.93 if not phone else .9) * c.FW
    sk_.annotate("", xy=(xn, sy + .26), xytext=(xn, sy - .08),
                 arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.2, mutation_scale=15))
    sk_.text(xn, sy + .29, "N", ha="center", va="bottom", fontproperties=c.font("fell", fs(13)), color=INK)
    return cv


if __name__ == "__main__":
    c.run(render, "wheeler", "snow")
