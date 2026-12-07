"""Weather-fax surface sheet: station models at the named points and isotherms, at the cold dawn of the event.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/style_fax.py [outdir] [--strict]

Thermal-paper ground with faint scan lines; isotherms every 5 F (32 F solid and heavy, others dashed) from HRRR 2 m
temperature smoothed over ~2 km; a dotted 9,000 ft terrain line for orientation. Each station model is sampled
(bilinear) from the HRRR's own 3 km fields at the point: temperature (upper left, F), dew point (lower left, F),
10 m wind barb (knots), gust (lower right, knots), and sky cover in the circle from total cloud cover
(clear < 1/8, then quarter, half, three-quarter, overcast > 7/8). Lettering: Courier Prime.
"""
import sys
from pathlib import Path

import numpy as np
from matplotlib.patches import Circle, Wedge
from scipy.ndimage import gaussian_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402

PAPER, INK, GREY = "#f1f0eb", "#141414", "#5c5c58"


def sky(ax, x, y, r, frac, lw, z=12):
    ax.add_patch(Circle((x, y), r, fc=PAPER, ec=INK, lw=lw, zorder=z))
    eighths = int(np.clip(np.round(frac * 8), 0, 8))
    if eighths >= 7:
        ax.add_patch(Circle((x, y), r, fc=INK, ec=INK, lw=lw, zorder=z + 1))
    elif eighths >= 1:
        ang = 360 * {1: .25, 2: .25, 3: .5, 4: .5, 5: .5, 6: .75}[eighths]
        ax.add_patch(Wedge((x, y), r, 90 - ang, 90, fc=INK, ec=INK, lw=0, zorder=z + 1))


def render(phone):
    cv = c.Canvas(phone, key_in=1.75, key_in_phone=2.45, bg=PAPER)
    ax, fs = cv.ax, cv.fs
    # scan lines: one faint line every 3 px of the output
    n = int(cv.map_h * cv.dpi / 3)
    yy = np.linspace(c.Y0, c.Y1, n)
    ax.hlines(yy, c.X0, c.X1, color="#000000", lw=.25, alpha=.035, zorder=0)
    p = c.products()
    xs, ys = p["xs"], p["ys"]
    t = gaussian_filter(p["t_f"], 1.2)
    z, zx, zy = c.dem()
    for seg in c.contour_lines(zx, zy, gaussian_filter(z, 6) * 3.28084, 9000, min_len=4):
        ax.plot(seg[:, 0], seg[:, 1], color=GREY, lw=.9, ls=(0, (1, 2.2)), zorder=1)
    levels = 32 + 5 * np.arange(np.ceil((t.min() - 32) / 5), np.floor((t.max() - 32) / 5) + 1)
    hfx = c.halo(PAPER, 3.5 if not phone else 2.6)
    iso = []
    for lev in levels:
        is32 = abs(lev - 32) < .01
        segs = c.contour_lines(xs, ys, t, lev, min_len=8 if not phone else 15)
        for seg in segs:
            ax.plot(seg[:, 0], seg[:, 1], color=INK, lw=(2.0 if is32 else .9) * (.8 if phone else 1),
                    ls="-" if is32 else (0, (6, 3)), zorder=2)
        iso.append((lev, segs))
    nat = p["native"]
    pts = [(n_, *c.towns()[n_]) for n_ in (["Santa Fe", "Los Alamos", "Española", "Las Vegas", "Pecos", "Mora",
                                             "Abiquiu"] if not phone else ["Santa Fe", "Los Alamos", "Las Vegas", "Española"])]
    pts += [(n_, x, y) for n_, (x, y, _) in c.peaks().items()
            if n_ in (("Santa Fe Baldy", "Truchas Peak", "Redondo Peak") if not phone else ("Truchas Peak",))]
    r = 1.1 if not phone else 1.8
    fp = c.font("courier_bold", fs(10.5))
    fps = c.font("courier", fs(9.5))
    for name, x, y in pts:
        tv = float(c.sample(nat["t_f"], x, y)[0])
        td = float(c.sample(nat["td_f"], x, y)[0])
        u = float(c.sample(nat["u_dawn_kt"], x, y)[0])
        v = float(c.sample(nat["v_dawn_kt"], x, y)[0])
        g = float(c.sample(nat["gust_dawn_mph"], x, y)[0]) / 1.15078
        cl = float(c.sample(nat["cloud_dawn"], x, y)[0]) / 100.0
        sky(ax, x, y, r, cl, 1.0 if not phone else .8)
        if np.hypot(u, v) >= 2.5:
            ax.barbs([x], [y], [u], [v], length=6.2 if not phone else 5, linewidth=.9 if not phone else .7, color=INK,
                     zorder=11, pivot="tip", sizes=dict(emptybarb=0))
        ax.annotate(f"{tv:.0f}", (x, y), xytext=(-7, 6), textcoords="offset points", ha="right", va="bottom",
                    fontproperties=fp, color=INK, zorder=14, path_effects=hfx)
        ax.annotate(f"{td:.0f}", (x, y), xytext=(-7, -6), textcoords="offset points", ha="right", va="top",
                    fontproperties=fp, color=INK, zorder=14, path_effects=hfx)
        if g >= 10:
            ax.annotate(f"G{g:.0f}", (x, y), xytext=(7, -6), textcoords="offset points", ha="left", va="top",
                        fontproperties=fps, color=INK, zorder=14, path_effects=hfx)
        c.place_label(ax, name.upper().replace("SANTA FE BALDY", "SF BALDY").replace(" PEAK", " PK"), x, y,
                      fps, GREY, hfx, offsets=[(0, -20, "center", "top"), (0, 18, "center", "bottom"),
                                               (22, 8, "left", "bottom"), (-22, 8, "right", "bottom")])
    for lev, segs in iso:
        for seg in sorted(segs, key=len, reverse=True)[:1 if phone else 2]:
            c.label_line(ax, seg, f"{lev:.0f}", INK, c.font("courier_bold", fs(10.5)), hfx)
    ax.add_patch(__import__("matplotlib").patches.Rectangle((c.X0, c.Y0), c.FW, c.FH, fill=False, ec=INK, lw=1.2,
                                                            zorder=30))

    # margin: header block, station model key, line key, scale, north
    k = cv.key
    ch = c.hrrr_choice()
    dv = __import__("pandas").Timestamp(ch["dawn_valid_utc"])
    init = __import__("pandas").Timestamp(ch["init_utc"])
    h1 = f"SFC TEMP / WIND   VALID {dv:%HZ %a %d %b %Y}".upper()
    h2 = f"({c.mst(ch['dawn_valid_utc']).upper()})   HRRR {init:%HZ %d %b} RUN".upper()
    h3 = "HRRR 3 KM, STAND-IN FOR WOOF 1 KM"
    if phone:
        for i, (txt, f) in enumerate(((h1, fp), (h2, fps), (h3, fps))):
            k.text(.04, .93 - i * .085, txt, fontproperties=f, color=INK, va="center")
        mx, my = .25, .4
    else:
        for i, (txt, f) in enumerate(((h1, c.font("courier_bold", fs(12))), (h2, fps), (h3, fps))):
            k.text(.03, .85 - i * .14, txt, fontproperties=f, color=INK, va="center")
        mx, my = .52, .5
    # sample station model with its legend, in the key's own (map-scale) axes
    sk_ = cv.fig.add_axes([0, 0, 1, cv.key_h / cv.h], label="model")
    sk_.set_xlim(c.X0, c.X1)
    yr = cv.key_h / cv.map_h * c.FH
    sk_.set_ylim(0, yr)
    sk_.set_axis_off()
    ex, ey = c.X0 + mx * c.FW, my * yr
    sky(sk_, ex, ey, r, .5, 1.0 if not phone else .8)
    sk_.barbs([ex], [ey], [10], [-10], length=6.2 if not phone else 5, linewidth=.9 if not phone else .7, color=INK,
              pivot="tip")
    for txt, (dx, dy, ha, va) in (("TEMP F", (-15, 9, "right", "bottom")), ("DEW PT F", (-7, -6, "right", "top")),
                                  ("GUST KT", (7, -6, "left", "top"))):
        sk_.annotate(txt, (ex, ey), xytext=(dx, dy), textcoords="offset points", ha=ha, va=va, fontproperties=fps,
                     color=INK)
    sk_.annotate("WIND KT (14 KT FROM NW)", (ex, ey), xytext=(26, 18 if not phone else 14),
                 textcoords="offset points", ha="left", va="bottom", fontproperties=fps, color=INK)
    sk_.annotate("SKY: CLEAR ... OVERCAST", (ex, ey), xytext=(26, 2), textcoords="offset points", ha="left",
                 va="center", fontproperties=fps, color=INK)
    lx = c.X0 + (.03 if not phone else .55) * c.FW
    ly = (.2 if not phone else .38) * yr
    sk_.plot([lx, lx + 6], [ly, ly], color=INK, lw=2.0)
    sk_.text(lx + 7.5, ly, "32 F", fontproperties=fps, color=INK, va="center")
    sk_.plot([lx + 22, lx + 28], [ly, ly], color=INK, lw=.9, ls=(0, (6, 3)))
    sk_.text(lx + 29.5, ly, "5 F STEPS", fontproperties=fps, color=INK, va="center")
    sk_.plot([lx + 55, lx + 61], [ly, ly], color=GREY, lw=.9, ls=(0, (1, 2.2)))
    sk_.text(lx + 62.5, ly, "9000 FT", fontproperties=fps, color=GREY, va="center")
    km = 20 if not phone else 40
    sx = c.X0 + (.8 if not phone else .55) * c.FW
    sy = (.2 if not phone else .12) * yr
    sk_.plot([sx, sx + km], [sy, sy], color=INK, lw=1.4, solid_capstyle="butt")
    sk_.text(sx + km / 2, sy + 1.2, f"{km} KM", ha="center", va="bottom", fontproperties=fps, color=INK)
    xn = c.X0 + (.96 if not phone else .45) * c.FW
    sk_.annotate("", xy=(xn, sy + 9), xytext=(xn, sy - 1), arrowprops=dict(arrowstyle="-|>", color=INK, lw=1.2,
                                                                         mutation_scale=12))
    sk_.text(xn, sy + 9.8, "N", ha="center", va="bottom", fontproperties=fp, color=INK)
    return cv


if __name__ == "__main__":
    c.run(render, "fax", "temperature")
