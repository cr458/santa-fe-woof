"""1970s USGS quadrangle / Forest Service recreation sheet: new snow in classic NWS classes, wind barbs on the ridges.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/style_quad.py [outdir] [--strict]

Brown contours in feet from the 100 m DEM (index contours labelled), blue drainage (Natural Earth), snow (HRRR
snowfall over the 24 h window) filled in the NWS snowfall classes read by nws_tables.py, and HRRR 10 m wind barbs
(knots) at the hour of strongest ridge gusts on every other HRRR cell above 3,050 m, with the five strongest gusts
(mph) printed. Lettering: Inter for names (the sheets' Univers), Old Standard italic for water.
"""
import sys
from pathlib import Path

import numpy as np
from matplotlib.colors import BoundaryNorm, ListedColormap
from scipy.ndimage import gaussian_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402

PAPER, BROWN, BLUE, INK, INK2 = "#fdfcf7", "#a8622b", "#3f86c4", "#1a1a1a", "#555550"
FT = 3.28084


def render(phone):
    cv = c.Canvas(phone, key_in=1.7, key_in_phone=2.5, bg=PAPER)
    ax, fs = cv.ax, cv.fs
    ax.add_patch(__import__("matplotlib").patches.Rectangle((c.X0, c.Y0), c.FW, c.FH, fc=PAPER, ec="none",
                                                            zorder=0))
    p = c.products()
    xs, ys = p["xs"], p["ys"]
    t = c.nws()["snow"]
    bounds = [r["lo"] for r in t] + [1e4]
    cmap = ListedColormap([r["hex"] for r in t])
    cmap.set_under((0, 0, 0, 0))
    sm = gaussian_filter(p["snow_in"], .8)
    ax.contourf(xs, ys[::-1], sm[::-1], levels=bounds, colors=[r["hex"] for r in t], alpha=.55, zorder=1)
    z, zx, zy = c.dem()
    zf = gaussian_filter(z, 2.5) * FT
    step, index = (1000, 5000) if phone else (400, 2000)
    labels = []
    for lev in np.arange(5600, 13200, step):
        idx = lev % index == 0
        segs = c.contour_lines(zx, zy, zf, lev, min_len=1.5)
        for seg in segs:
            ax.plot(seg[:, 0], seg[:, 1], color=BROWN, lw=(.9 if idx else .35) * (.8 if phone else 1),
                    alpha=.95 if idx else .75, zorder=2)
        if idx and segs:
            labels.append((lev, max(segs, key=len)))
    for name, ss in c.rivers().items():
        for seg in ss:
            ax.plot(seg[:, 0], seg[:, 1], color=BLUE, lw=1.3 if not phone else 1, zorder=3)
    hfx = c.halo(PAPER, 2.4 if not phone else 1.8)
    # wind barbs on the ridges (every other HRRR cell above 3,050 m), five strongest gusts printed
    nat = p["native"]
    cx, cy = c.cells_on_map()
    ze = c.sample(np.zeros_like(cx), 0, 0)                       # warm the cache
    zc = np.array([[0.0]])
    from scipy.ndimage import map_coordinates
    fi, fj = (zy[0] - cy) / c.DEM_DX, (cx - zx[0]) / c.DEM_DX
    zc = map_coordinates(gaussian_filter(z, 8), [fi, fj], order=1, cval=0)
    sel = np.zeros_like(zc, bool)
    k = 3 if phone else 2
    sel[::k, ::k] = True
    inside = (cx > c.X0 + 3) & (cx < c.X1 - 3) & (cy > c.Y0 + 3) & (cy < c.Y1 - 3)
    sel &= (zc > 3050) & inside
    ax.barbs(cx[sel], cy[sel], nat["u_gust_kt"][sel], nat["v_gust_kt"][sel], length=5.2 if not phone else 4.2,
             linewidth=.8 if not phone else .6, color=INK, zorder=8, pivot="middle")
    g = nat["gust_mph"]
    high = (zc > 3050) & inside                                  # gust labels: any high cell, not only barbed ones
    order = np.argsort(g[high])[::-1]
    gx, gy, gv = cx[high][order], cy[high][order], g[high][order]
    shown = []
    for x, y, v in zip(gx, gy, gv):
        if len(shown) >= (5 if not phone else 3):
            break
        if any(np.hypot(x - a, y - b) < 12 for a, b in shown):
            continue
        tt = c.place_label(ax, f"{v:.0f}", x, y, c.font("inter_semi", fs(10)), "#7a1f12", hfx,
                           offsets=[(0, -12, "center", "top"), (12, 0, "left", "center"), (-12, 0, "right", "center")])
        if tt is not None:
            shown.append((x, y))
    for name in (["Santa Fe", "Los Alamos", "Española", "Las Vegas", "Pecos", "Cuba", "Abiquiu", "Mora"]
                 if not phone else ["Santa Fe", "Los Alamos", "Las Vegas"]):
        x, y = c.towns()[name]
        ax.plot(x, y, "s", ms=4.5 if not phone else 3.4, color=INK, zorder=21)
        c.place_label(ax, name.upper() if name == "Santa Fe" else name, x, y,
                      c.font("inter_semi" if name == "Santa Fe" else "inter", fs(10.5)), INK, hfx)
    for name, (x, y, e) in c.peaks().items():
        if phone and name not in ("Santa Fe Baldy", "Truchas Peak"):
            continue
        ax.plot(x, y, marker="^", ms=5.5 if not phone else 4.5, color=INK, mec="none", zorder=21)
        c.place_label(ax, f"{name}\n{e * FT:,.0f}" if not phone else name, x, y, c.font("inter", fs(9)), INK, hfx,
                      linespacing=1.0)
    if not phone:
        for nm, frac in (("Rio Grande", .6), ("Pecos", .5)):
            for seg in sorted(c.rivers().get(nm, []), key=len, reverse=True):
                inn = seg[(seg[:, 0] > c.X0 + 5) & (seg[:, 0] < c.X1 - 5) & (seg[:, 1] > c.Y0 + 5) & (seg[:, 1] < c.Y1 - 5)]
                if len(inn) > 20:
                    c.label_line(ax, inn, nm, BLUE, c.font("oldstd_italic", fs(12)), hfx, fracs=(frac, .4, .7, .3))
                    break
    for lev, seg in labels:
        c.label_line(ax, seg, f"{lev:,}", BROWN, c.font("inter", fs(8.5)), hfx)
    ax.add_patch(__import__("matplotlib").patches.Rectangle((c.X0, c.Y0), c.FW, c.FH, fill=False, ec=INK, lw=1.4,
                                                            zorder=30))

    # collar
    k = cv.key
    ch = c.hrrr_choice()
    lines = [("SNOW AND RIDGE WINDS", c.font("inter_semi", fs(12.5)), INK),
             (f"New snow, 24 h to {c.mst(ch['window_utc'][1])}  ·  winds {c.mst(ch['gust_valid_utc'])}",
              c.font("inter", fs(9.5)), INK2),
             ("HRRR 3 km, stand-in for WOOF 1 km  ·  snow in classic NWS classes", c.font("inter", fs(9.5)), INK2)]
    if phone:
        for i, (txt, fp, col) in enumerate(lines):
            k.text(.04, .93 - i * .085, txt, fontproperties=fp, color=col, va="center")
        bx, by, bw, bh = .04, .52, .92, .07
        sy, nx_ = .1, .9
    else:
        for i, (txt, fp, col) in enumerate(lines):
            k.text(.03, .86 - i * .13, txt, fontproperties=fp, color=col, va="center")
        bx, by, bw, bh = .03, .3, .5, .1
        sy, nx_ = .34, .95
    n = len(t)
    for i, r in enumerate(t):
        k.add_patch(__import__("matplotlib").patches.Rectangle((bx + i * bw / n, by), bw / n, bh, fc=r["hex"],
                                                               alpha=.55, ec=PAPER, lw=.6))
        k.text(bx + i * bw / n, by - .03, f"{r['lo']:g}", ha="center", va="top", fontproperties=c.font("inter", fs(9)),
               color=INK2)
    k.text(bx + bw, by - .03, "+ in", ha="center", va="top", fontproperties=c.font("inter", fs(9)), color=INK2)
    # barb legend
    lx = .58 if not phone else .06
    ly = .88 if not phone else .4
    bk = k.inset_axes([lx, ly - .07, .04 if not phone else .1, .14 if not phone else .1])
    bk.set_xlim(-1, 1)
    bk.set_ylim(-1, 1)
    bk.set_axis_off()
    bk.barbs([0], [0], [-25], [0], length=5.2 if not phone else 4.2, linewidth=.8, color=INK, pivot="middle")
    k.text(lx + (.05 if not phone else .12), ly, "Wind 25 kt from the east: half barb 5, barb 10, pennant 50 kt",
           fontproperties=c.font("inter", fs(9)), color=INK2, va="center")
    k.text(lx + (.05 if not phone else .12), ly - (.12 if not phone else .09),
           "Red numbers: strongest ridge gusts, mph", fontproperties=c.font("inter", fs(9)), color="#7a1f12",
           va="center")
    sk_ = cv.fig.add_axes([0, 0, 1, cv.key_h / cv.h], label="scale")
    sk_.set_xlim(c.X0, c.X1)
    sk_.set_ylim(0, 1)
    sk_.set_axis_off()
    x0 = c.X0 + (.58 if not phone else .45) * c.FW
    mi = 1.609344
    for i in range(4):
        sk_.add_patch(__import__("matplotlib").patches.Rectangle((x0 + i * 5 * mi, sy), 5 * mi, .035,
                                                                 fc=INK if i % 2 == 0 else PAPER, ec=INK, lw=.6))
    sk_.text(x0 + 10 * mi, sy + .06, "0     5     10     15     20 MILES", ha="center", va="bottom",
             fontproperties=c.font("inter", fs(8.5)), color=INK)
    sk_.plot([x0, x0 + 30], [sy - .07] * 2, color=INK, lw=1.2, solid_capstyle="butt")
    sk_.text(x0 + 31.5, sy - .07, "30 KILOMETERS", ha="left", va="center", fontproperties=c.font("inter", fs(8.5)),
             color=INK)
    if not phone:
        sk_.text(x0, sy + .2, f"CONTOUR INTERVAL {step} FEET", ha="left", va="bottom",
                 fontproperties=c.font("inter", fs(8.5)), color=BROWN)
    xn = c.X0 + nx_ * c.FW
    top = sy + (.25 if not phone else .18)
    sk_.plot([xn, xn], [sy - .03, top], color=INK, lw=1)
    sk_.plot([xn], [top + .03], marker="*", ms=8 if not phone else 6, color=INK)
    sk_.text(xn - 1.5, top + .03, "TRUE N", ha="right", va="center", fontproperties=c.font("inter", fs(8.5)),
             color=INK)
    return cv


if __name__ == "__main__":
    c.run(render, "quad", "snow_gusts")
