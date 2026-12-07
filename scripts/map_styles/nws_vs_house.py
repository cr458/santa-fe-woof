"""Classic NWS stepped colour classes against the house ramps, same HRRR event, 3 x 2 panels.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/nws_vs_house.py [outdir] [--strict]

Rows: 24 h new snow, 2 m temperature at the cold dawn, 24 h precipitation. Columns: NWS classes (nws_tables.py;
sources in figures/map_styles/NWS_TABLES.md) and the house ramps (blue for snow and precipitation on the same
classes; for temperature the diverging ramp centred exactly at 32 F on 5 F bands with an edge at 32 F). The fills
are 80% opaque over a plain light hillshade; below the first class nothing is filled. The 32 F isotherm is drawn
heavier in both temperature panels. Fields are HRRR on its 3 km grid, interpolated to the 1 km map grid.
"""
import sys
from pathlib import Path

import numpy as np
from matplotlib.colors import BoundaryNorm, LightSource, LinearSegmentedColormap, ListedColormap, to_rgb
from scipy.ndimage import gaussian_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402

BLUE = ["#e9f2fa", "#c4dcf0", "#93bde0", "#5f97c9", "#3a6fae", "#1d4e89", "#0d3260"]
DIV = ["#1d4e89", "#5f97c9", "#c4dcf0", "#f6f3ee", "#f2c29e", "#e08a5a", "#b34a20"]
INK, INK2 = "#1a1a1a", "#555550"
ALPHA = .8


def hillshade():
    z, _, _ = c.dem()
    hs = LightSource(azdeg=315, altdeg=45).hillshade(gaussian_filter(z, 1.5), vert_exag=2,
                                                     dx=c.DEM_DX * 1e3, dy=c.DEM_DX * 1e3)
    lo, hi = np.array(to_rgb("#b5b0a4")), np.array(to_rgb("#f7f5f0"))
    t = np.clip((hs - .2) / .7, 0, 1)[..., None]
    return lo + (hi - lo) * t


def classes(kind):
    """(bounds, nws colours, house colours, tick labels) for one product."""
    t = c.nws()
    if kind in ("snow", "prec"):
        rows = t["snow" if kind == "snow" else "precipitation"]
        bounds = [r["lo"] for r in rows] + [1e4]
        nws = [r["hex"] for r in rows]
        ramp = LinearSegmentedColormap.from_list("b", BLUE)
        house = [ramp(v) for v in np.linspace(.12, 1, len(rows))]
        labels = [f"{r['lo']:g}" for r in rows]
        return bounds, nws, house, labels
    p = c.products()["t_f"]
    lo5, hi5 = 5 * np.floor(p.min() / 5), 5 * np.ceil(p.max() / 5)
    rows = [r for r in t["temperature"] if r["lo"] >= lo5 and r["hi"] <= hi5]
    bounds = [r["lo"] for r in rows] + [rows[-1]["hi"]]
    nws = [r["hex"] for r in rows]
    # house: 5 F bands with an edge at 32 F, coloured at their centres on a ramp centred exactly at 32 F
    hb = np.arange(32 - 5 * np.ceil((32 - p.min()) / 5), 32 + 5 * np.ceil((p.max() - 32) / 5) + .1, 5)
    lim = max(32 - hb[0], hb[-1] - 32)
    ramp = LinearSegmentedColormap.from_list("d", DIV)
    house = [ramp(.5 + (b + 2.5 - 32) / (2 * lim)) for b in hb[:-1]]
    return (bounds, nws, list(hb), house), None, None, None


def panel(fig, rect, kind, scheme, hs, p, tag):
    ax = fig.add_axes(rect)
    ax.set_xlim(c.X0, c.X1)
    ax.set_ylim(c.Y0, c.Y1)
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.imshow(hs, extent=c.extent(), origin="upper", interpolation="bilinear", zorder=0)
    xs, ys = p["xs"], p["ys"]
    ext = (xs[0] - .5, xs[-1] + .5, ys[-1] - .5, ys[0] + .5)
    if kind == "temp":
        (nb, nws, hb, house), *_ = classes("temp")
        field = p["t_f"]
        bounds, cols = (nb, nws) if scheme == "nws" else (hb, house)
        extend_lo = extend_hi = False
    else:
        bounds, nws, house, _ = classes(kind)
        field = p["snow_in"] if kind == "snow" else p["prec_in"]
        cols = nws if scheme == "nws" else house
    cmap = ListedColormap(cols)
    cmap.set_under((0, 0, 0, 0))
    cmap.set_over(cols[-1])
    norm = BoundaryNorm(bounds, cmap.N)
    rgba = cmap(norm(field))
    rgba[..., 3] = np.where(field < bounds[0], 0, ALPHA)
    ax.imshow(rgba, extent=ext, origin="upper", interpolation="nearest", zorder=1)
    if kind == "temp":
        tsm = gaussian_filter(field, 1.0)
        for seg in c.contour_lines(xs, ys, tsm, 32, min_len=3):
            ax.plot(seg[:, 0], seg[:, 1], color=INK, lw=2.0, zorder=3)
    for name in ("Santa Fe", "Los Alamos", "Las Vegas"):
        x, y = c.towns()[name]
        ax.plot(x, y, "o", ms=3.6, color=INK, mec="white", mew=.7, zorder=5)
        c.place_label(ax, name, x, y, c.font("inter", 9), INK, c.halo("white", 2.2))
    return ax, bounds, cols


def keybar(fig, rect, bounds, cols, unit, mark32=False):
    k = fig.add_axes(rect)
    n = len(cols)
    for i, col in enumerate(cols):
        k.add_patch(plt.Rectangle((i, 0), 1, 1, fc=col, ec="white", lw=.6, alpha=ALPHA))
    k.set_xlim(0, n)
    k.set_ylim(0, 1)
    k.set_axis_off()
    lab = [f"{b:g}" for b in bounds[:n]]
    step = 1 if n <= 10 else 2
    for i in range(0, n, step):
        k.text(i, -.25, lab[i], ha="center", va="top", fontproperties=c.font("inter", 8.5), color=INK2)
    if len(bounds) > n and bounds[n] < 1e3:
        k.text(n, -.25, f"{bounds[n]:g}", ha="center", va="top", fontproperties=c.font("inter", 8.5), color=INK2)
    else:
        k.text(n, -.25, "+", ha="center", va="top", fontproperties=c.font("inter", 8.5), color=INK2)
    k.text(n + .25, .5, unit, ha="left", va="center", fontproperties=c.font("inter", 8.5), color=INK2)
    if mark32:
        i32 = list(bounds).index(32) if 32 in bounds else None
        if i32 is not None:
            k.plot([i32, i32], [-.05, 1.05], color=INK, lw=2)
        else:
            j = [i for i in range(n) if bounds[i] < 32 < bounds[i + 1]][0]
            xx = j + (32 - bounds[j]) / (bounds[j + 1] - bounds[j])
            k.plot([xx, xx], [-.05, 1.05], color=INK, lw=2)
    return k


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    outdir = Path(args[0]) if args else c.FIGS
    hs = hillshade()
    p = c.products()
    ch = c.hrrr_choice()
    W = 12.0
    gap, side, top = .25, .15, .55
    pw = (W - 2 * side - gap) / 2
    ph = pw * c.FH / c.FW
    keyh = .62
    rowh = ph + keyh + .55
    H = top + 3 * rowh + .1
    fig = plt.figure(figsize=(W, H), dpi=200)
    rows = [("snow", f"New snow, 24 h to {c.mst(ch['window_utc'][1])}", "in"),
            ("temp", f"2 m temperature, {c.mst(ch['dawn_valid_utc'])}", "°F"),
            ("prec", f"Precipitation, 24 h to {c.mst(ch['window_utc'][1])}", "in")]
    for j, head in enumerate(("Classic NWS classes", "House ramp")):
        fig.text((side + j * (pw + gap) + pw / 2) / W, 1 - .22 / H, head, ha="center", va="center",
                 fontproperties=c.font("inter_semi", 13), color=INK)
    for i, (kind, label, unit) in enumerate(rows):
        y_top = H - top - i * rowh - .3
        fig.text(side / W, (y_top + .12) / H, label, fontproperties=c.font("inter_semi", 12), color=INK,
                 va="bottom")
        for j, scheme in enumerate(("nws", "house")):
            x0 = side + j * (pw + gap)
            ax, bounds, cols = panel(fig, [x0 / W, (y_top - ph) / H, pw / W, ph / H], kind, scheme, hs, p,
                                     label if j == 0 else "")
            keybar(fig, [(x0 + .15) / W, (y_top - ph - .32) / H, (pw - 1.0) / W, .16 / H], bounds, cols, unit,
                   mark32=kind == "temp")
    fig.text(side / W, .1 / H, "HRRR 3 km, stand-in for WOOF 1 km  ·  run 18 UTC Nov 13  ·  NWS colour sources in "
             "NWS_TABLES.md", fontproperties=c.font("inter", 9), color=INK2, va="bottom")
    qa = c.text_gate(fig)
    if "--strict" in sys.argv:
        assert not qa["overflow"] and not qa["overlaps"], qa
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / "nws_vs_house.png"
    if out.exists():
        (outdir / "previous").mkdir(exist_ok=True)
        out.rename(outdir / "previous" / out.name)
    fig.savefig(out, dpi=200, facecolor="white")
    print(out, qa)


if __name__ == "__main__":
    main()
