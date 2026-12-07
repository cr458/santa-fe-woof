"""Imhof Swiss colour relief with isotherms: 2 m temperature at a cold dawn of the event.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/style_imhof.py [outdir] [--strict]

Relief as in sw_rain_2026/scripts/style_imhof.py (hypsometric tints, aerial haze, warm lit and cool shaded slopes)
on the 100 m DEM. Temperature: HRRR 2 m, smoothed over ~2 km, washed in the diverging ramp centred exactly at
32 F and drawn as isotherms every 5 F, coloured from the same ramp; the 32 F isotherm is drawn heavier in ink.
"""
import numpy as np
from matplotlib.colors import LightSource, LinearSegmentedColormap, TwoSlopeNorm, to_rgb
from scipy.ndimage import gaussian_filter

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402

TINTS = [(1400, "#aabfa5"), (1700, "#c6cca1"), (2000, "#d7d4a6"), (2300, "#e3d8ac"), (2600, "#e5d0a5"),
         (2900, "#ddc39d"), (3200, "#d5ba9b"), (3500, "#dbc7b3"), (3800, "#e9e0d5"), (4100, "#f5f2ec")]
HAZE, WARM, SHADOW = np.array([.70, .76, .81]), np.array([1.0, .975, .86]), np.array([.36, .42, .57])
DIV = ["#1d4e89", "#5f97c9", "#c4dcf0", "#f6f3ee", "#f2c29e", "#e08a5a", "#b34a20"]
CMAP = LinearSegmentedColormap.from_list("div32", DIV)
INK, INK2, BROWN = "#2b2b2b", "#555550", "#6e5843"
RIVER = "#4a82b8"


def tint(e, desat=.18):
    xs = np.array([s[0] for s in TINTS], float)
    cs = np.array([to_rgb(s[1]) for s in TINTS])
    rgb = np.stack([np.interp(e, xs, cs[:, i]) for i in range(3)], -1)
    grey = (rgb @ np.array([.299, .587, .114]))[..., None]
    return rgb + desat * (grey - rgb)


def relief():
    z, xs, ys = c.dem()
    zs = gaussian_filter(z, 1.6)
    hs = LightSource(azdeg=315, altdeg=45).hillshade(zs, vert_exag=2.2, dx=c.DEM_DX * 1e3, dy=c.DEM_DX * 1e3)
    flat = np.sin(np.deg2rad(45))
    s = np.where(hs >= flat, (hs - flat) / (1 - flat), (hs - flat) / flat)
    rgb = tint(gaussian_filter(z, 4))
    rgb = rgb + .30 * np.clip(1 - (zs - 1500) / 1400, 0, 1)[..., None] * (HAZE - rgb)
    rgb = rgb + .42 * np.clip(s, 0, 1)[..., None] * (WARM - rgb)
    rgb = rgb + .62 * np.clip(-s, 0, 1)[..., None] * (SHADOW - rgb)
    return np.clip(rgb, 0, 1)


def render(phone):
    cv = c.Canvas(phone, key_in=1.45, key_in_phone=2.15)
    ax, fs = cv.ax, cv.fs
    ax.imshow(relief(), extent=c.extent(), origin="upper", interpolation="bilinear", zorder=0)
    for segs in c.rivers().values():
        for seg in segs:
            ax.plot(seg[:, 0], seg[:, 1], color=RIVER, lw=1.1 if not phone else .8, zorder=2)
    p = c.products()
    t = gaussian_filter(p["t_f"], 1.2)
    xs, ys = p["xs"], p["ys"]
    lim = max(abs(t.min() - 32), abs(t.max() - 32))
    lim = float(np.ceil(lim / 5) * 5)
    norm = TwoSlopeNorm(vcenter=32, vmin=32 - lim, vmax=32 + lim)
    wash = CMAP(norm(t))
    wash[..., 3] = .40
    ax.imshow(wash, extent=(xs[0] - .5, xs[-1] + .5, ys[-1] - .5, ys[0] + .5), origin="upper",
              interpolation="bilinear", zorder=3)
    levels = 32 + 5 * np.arange(np.ceil((t.min() - 32) / 5), np.floor((t.max() - 32) / 5) + 1)
    halo_fx = c.halo("#f4efe3", 2.4 if not phone else 1.8)
    lines = {}
    for lev in levels:
        segs = c.contour_lines(xs, ys, t, lev, min_len=8 if not phone else 14)
        is32 = abs(lev - 32) < .01
        col = INK if is32 else tuple(np.array(CMAP(norm(lev))[:3]) * .62)     # the ramp's colour, darkened to read
        for seg in segs:
            ax.plot(seg[:, 0], seg[:, 1], color=col, lw=(2.2 if is32 else 1.1) * (.75 if phone else 1),
                    zorder=5, solid_capstyle="round", solid_joinstyle="round")
        lines[lev] = (segs, col)
    # names first (they take priority), then isotherm values where they fit
    nfp = c.font("inter", fs(9.5))
    for name in (["Santa Fe", "Los Alamos", "Española", "Las Vegas", "Pecos", "Cuba", "Abiquiu", "Mora"]
                 if not phone else ["Santa Fe", "Los Alamos", "Las Vegas", "Española"]):
        x, y = c.towns()[name]
        ax.plot(x, y, "o", ms=4.5 if not phone else 3, color=INK, mec="white", mew=.7, zorder=21)
        c.place_label(ax, name, x, y, c.font("inter_semi" if name == "Santa Fe" else "inter", fs(10)), INK,
                      c.halo("#f6f2ea", 2.6 if not phone else 2))
    for name, (x, y, e) in c.peaks().items():
        if phone and name not in ("Santa Fe Baldy", "Truchas Peak"):
            continue
        ax.plot(x, y, marker="^", ms=6 if not phone else 4.5, color=BROWN, mec="none", zorder=21)
        c.place_label(ax, f"{name}  {e * 3.28084:,.0f} ft" if not phone else name, x, y,
                      c.font("inter_italic", fs(9)), BROWN, c.halo("#efe6d2", 2.2 if not phone else 1.8))
    for lev, (segs, col) in lines.items():
        for seg in sorted(segs, key=len, reverse=True)[:1 if phone else 2]:
            c.label_line(ax, seg, "32°F" if abs(lev - 32) < .01 else f"{lev:.0f}°", col,
                         c.font("inter_semi", fs(9.5)), halo_fx)

    # key
    k, K = cv.key, cv.fig
    ch = c.hrrr_choice()
    head = f"2 m temperature, {c.mst(ch['dawn_valid_utc'])}"
    if phone:
        k.text(.04, .88, head, fontproperties=c.font("inter_semi", fs(13)), color=INK, va="center")
        k.text(.04, .74, "HRRR 3 km, stand-in for WOOF 1 km", fontproperties=c.font("inter", fs(11)), color=INK2,
               va="center")
        bar = k.inset_axes([.04, .46, .92, .1])
        sx, sy, nx_ = .04, .12, .9
    else:
        k.text(.03, .80, head, fontproperties=c.font("inter_semi", fs(11.5)), color=INK, va="center")
        k.text(.03, .62, "HRRR 3 km, stand-in for WOOF 1 km", fontproperties=c.font("inter", fs(9.5)), color=INK2,
               va="center")
        bar = k.inset_axes([.03, .22, .42, .16])
        sx, sy, nx_ = .62, .36, .93
    vals = np.linspace(32 - lim, 32 + lim, 256)
    bar.imshow(CMAP(norm(vals))[None], aspect="auto", extent=(32 - lim, 32 + lim, 0, 1))
    bar.set_yticks([])
    ticks = np.arange(32 - lim, 32 + lim + .1, 10 if lim >= 20 else 5)
    if 32 not in ticks:
        ticks = np.sort(np.r_[ticks, 32])
    bar.set_xticks(ticks)
    bar.set_xticklabels([f"{v:.0f}°F" if v == 32 else f"{v:.0f}" for v in ticks],
                        fontproperties=c.font("inter", fs(9.5)), color=INK2)
    bar.axvline(32, color=INK, lw=2)
    bar.tick_params(length=0, pad=3)
    for sp in bar.spines.values():
        sp.set_visible(False)
    # scale bar and north arrow drawn in a key axes that shares the map's km scale horizontally
    sk_ = K.add_axes([sx * 0 + 0, 0, 1, cv.key_h / cv.h], label="scale")
    sk_.set_xlim(c.X0, c.X1)
    sk_.set_ylim(0, 1)
    sk_.set_axis_off()
    x0 = c.X0 + sx * c.FW
    km = 20 if not phone else 40
    sk_.plot([x0, x0 + km], [sy, sy], color=INK2, lw=1.8, solid_capstyle="butt")
    for xx in (x0, x0 + km / 2, x0 + km):
        sk_.plot([xx, xx], [sy, sy + .05], color=INK2, lw=1)
    sk_.text(x0, sy - .07, "0", ha="center", va="top", fontproperties=c.font("inter", fs(9.5)), color=INK2)
    sk_.text(x0 + km, sy - .07, f"{km} km", ha="center", va="top", fontproperties=c.font("inter", fs(9.5)),
             color=INK2)
    xn = c.X0 + nx_ * c.FW
    ah = .22 if not phone else .14
    sk_.add_patch(__import__("matplotlib").patches.Polygon([[xn - 1.6, sy - .02], [xn + 1.6, sy - .02],
                                                            [xn, sy + ah]], closed=True, fc=INK2, ec="none"))
    sk_.text(xn, sy + ah + .04, "N", ha="center", va="bottom", fontproperties=c.font("inter_semi", fs(10)), color=INK2)
    return cv


if __name__ == "__main__":
    c.run(render, "imhof", "temperature")
