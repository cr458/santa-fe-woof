"""The 333 m box now and two ways to extend it west over Los Alamos: map with the 1 km grid each choice implies.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/plot_nest_options.py [--draft]

Grids:
- now: the live run of 7 Dec 2026 12Z; extents measured from its d01/d02 static files (XLAT/XLONG). The 1 km grid is
  the 333 m box plus 50 km on every side (woof domain --buffer-km 50).
- options: the same box with its west edge at 106.36 W (Los Alamos and White Rock) or at 106.45 W (also the Pajarito
  ski area and Bandelier); their 1 km grids follow the same 50 km rule.
Relief, places, peaks, projection, scale bar and north arrow reuse scripts/plot_domain.py. Writes
figures/nest_options.png and figures/nest_options.json (cell counts and the compute estimate).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plot_domain as pdm  # noqa: E402

import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.lines import Line2D  # noqa: E402
from matplotlib.patches import PathPatch  # noqa: E402
from PIL import Image  # noqa: E402

fs, PROJ, GEOD = pdm.fs, pdm.PROJ, pdm.GEOD
ROOT = Path(__file__).resolve().parents[1]
RAW_RUN = Path("/tmp/claude-1001/-home-christopherren/5e487f96-4338-47a8-b64c-09be8273faa5/scratchpad/sc_raw_20261207T12Z")
STRICT = "--draft" not in sys.argv

# measured from the live run (asserted below when the static files are present)
NOW_NEST = (-106.14, -105.64, 35.48, 35.95)       # W, E, S, N: config/sf_nest333_box.geojson
BUF_KM = 50.0
OPTIONS = {"A": -106.36, "B": -106.45}            # new west edges: just Los Alamos and White Rock; or with the Pajarito ski area
C_NOW, C_A, C_B = fs.INK, fs.cat(1, 3), fs.cat(2, 3)
POI = {  # name -> (lon, lat, dx pt, dy pt, ha); positions from USGS GNIS / OSM, checked against the map
    "Pajarito ski area": (-106.3920, 35.8878, -8, 10, "right"),
    "Valle Grande": (-106.4900, 35.8610, 0, -14, "center"),
    "Bandelier": (-106.2706, 35.7790, 8, -10, "left"),
}
LABELS = {k: pdm.LABELS[k] for k in ("Santa Fe", "Española", "Los Alamos", "White Rock", "Pecos", "Eldorado at Santa Fe")}
LABELS["Los Alamos"] = ("Los Alamos", 0, 14, "center", "normal")
LABELS["White Rock"] = ("White Rock", 10, -4, "left", "normal")


def buffered(w, e, s, n, km=BUF_KM):
    latc = (s + n) / 2
    dlon = km / (111.195 * np.cos(np.radians(latc)))
    dlat = km / 111.195
    return (w - dlon, e + dlon, s - dlat, n + dlat)


def ring(w, e, s, n, k=60):
    """A lon/lat rectangle as a projected (km) polygon, sides densified so the projection's curvature shows."""
    lons = np.r_[np.linspace(w, e, k), np.full(k, e), np.linspace(e, w, k), np.full(k, w)]
    lats = np.r_[np.full(k, s), np.linspace(s, n, k), np.full(k, n), np.linspace(n, s, k)]
    x, y = PROJ(lons, lats)
    return np.c_[np.asarray(x) / 1e3, np.asarray(y) / 1e3]


def cells(w, e, s, n, dx_km):
    latc = (s + n) / 2
    return int(round((e - w) * 111.195 * np.cos(np.radians(latc)) / dx_km)), int(round((n - s) * 111.195 / dx_km))


def main():
    # the live run's grids, to anchor the 'now' outlines on what actually ran
    meas = {}
    if (RAW_RUN / "d01_static.npz").exists():
        for d in ("d01", "d02"):
            z = np.load(RAW_RUN / f"{d}_static.npz")
            la, lo = (z["XLAT"][0] if z["XLAT"].ndim == 3 else z["XLAT"]), (z["XLONG"][0] if z["XLONG"].ndim == 3 else z["XLONG"])
            meas[d] = dict(shape=list(la.shape), lat=[float(la.min()), float(la.max())], lon=[float(lo.min()), float(lo.max())])
        par = buffered(*NOW_NEST)
        assert abs(meas["d01"]["lon"][0] - par[0]) < .05 and abs(meas["d01"]["lat"][1] - par[3]) < .05, (meas, par)
    grids = {"now": dict(nest=NOW_NEST, parent=buffered(*NOW_NEST))}
    for k, west in OPTIONS.items():
        nb = (west,) + NOW_NEST[1:]
        grids[k] = dict(nest=nb, parent=buffered(*nb))
    # cell counts and a compute estimate: work per step ~ cells; the 333 m grid takes 3 steps per 1 km step
    rows = {}
    for k, g in grids.items():
        n1, n2 = cells(*g["parent"], 1.0), cells(*g["nest"], 1 / 3)
        rows[k] = dict(parent_cells=n1[0] * n1[1], parent_nx_ny=n1, nest_cells=n2[0] * n2[1], nest_nx_ny=n2,
                       work=n1[0] * n1[1] + 3 * n2[0] * n2[1])
    for k in rows:
        rows[k]["work_vs_now"] = round(rows[k]["work"] / rows["now"]["work"], 2)
    # frame: the widest 1 km grid plus a margin
    allx, ally = [], []
    for g in grids.values():
        p = ring(*g["parent"])
        allx += list(p[:, 0]); ally += list(p[:, 1])
    m = 7.0
    X0, X1, Y0, Y1 = min(allx) - m, max(allx) + m, min(ally) - m, max(ally) + m
    FIG_W, PX_W = 12.0, 2400
    PX_H = int(round(PX_W * (Y1 - Y0) / (X1 - X0)))
    FIG_H = FIG_W * (Y1 - Y0) / (X1 - X0)
    xs = (np.arange(PX_W) + .5) / PX_W * (X1 - X0) + X0
    ys = Y1 - (np.arange(PX_H) + .5) / PX_H * (Y1 - Y0)
    XX, YY = np.meshgrid(xs, ys)
    lon, lat = PROJ(XX * 1e3, YY * 1e3, inverse=True)
    z, ntiles = pdm.dem(lon, lat)
    rgb = pdm.relief_rgb(z, pdm.hillshade(z, (xs[1] - xs[0]) * 1e3))
    pls = pdm.places()
    pk = pdm.peaks(z, xs, ys)

    fs.configure()
    fig = plt.figure(figsize=(FIG_W, FIG_H), dpi=fs.DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.imshow(rgb, extent=(X0, X1, Y0, Y1), origin="upper", interpolation="lanczos", zorder=0)
    ax.set_xlim(X0, X1); ax.set_ylim(Y0, Y1); ax.set_aspect("equal"); ax.axis("off")
    for p in pls:
        ax.add_patch(PathPatch(p["path"], facecolor=pdm.PLACE_INK, alpha=.14, edgecolor="none", zorder=2))
    # 1 km grids (thin) and 333 m boxes (heavy, dashed: coverage limits, not physical boundaries)
    for k, c in (("B", C_B), ("A", C_A)):
        p = ring(*grids[k]["parent"]); ax.plot(p[:, 0], p[:, 1], color=c, lw=1.3, ls=(0, (1.5, 2.5)), zorder=3)
    p = ring(*grids["now"]["parent"]); ax.plot(p[:, 0], p[:, 1], color=C_NOW, lw=1.6, zorder=3)
    for k, c in (("B", C_B), ("A", C_A)):
        p = ring(*grids[k]["nest"]); ax.plot(p[:, 0], p[:, 1], color=c, lw=2.6, ls=(0, (6, 3)), zorder=4)
    p = ring(*grids["now"]["nest"]); ax.plot(p[:, 0], p[:, 1], color=C_NOW, lw=2.6, ls=(0, (6, 3)), zorder=4.1)
    # direct labels: the current box at its north-west corner; the options vertically along their own west edges
    w, e, s, n = grids["now"]["nest"]
    x, y = np.array(PROJ(w + .012, n - .012)) / 1e3
    ax.text(x, y, "333 m box now", ha="left", va="top", fontsize=fs.BASE * .78, color=C_NOW, fontweight="semibold",
            path_effects=pdm.HALO, zorder=8)
    for k, c in (("A", C_A), ("B", C_B)):
        w, e, s, n = grids[k]["nest"]
        x, y = np.array(PROJ(w, 35.60)) / 1e3
        ax.text(x + 2.6, y, f"333 m box to {abs(w):.2f}° W", rotation=90, ha="center", va="center", fontsize=fs.BASE * .74,
                color=c, fontweight="semibold", path_effects=pdm.HALO, zorder=8)
    w, e, s, n = grids["now"]["parent"]
    x, y = np.array(PROJ(e - .015, n - .015)) / 1e3
    ax.text(x, y, "1 km grid now", ha="right", va="top", fontsize=fs.BASE * .72, color=C_NOW, path_effects=pdm.HALO, zorder=8)
    for k, c, dy in (("B", C_B, .015), ("A", C_A, .075)):
        w, e, s, n = grids[k]["parent"]
        x, y = np.array(PROJ(w + .015, n - dy)) / 1e3
        ax.text(x, y, f"1 km grid with the {abs(grids[k]['nest'][0]):.2f}° W box", ha="left", va="top",
                fontsize=fs.BASE * .64, color=c, path_effects=pdm.HALO, zorder=8)
    # places, points of interest, peaks
    for p in pls:
        if p["name"] in LABELS:
            lab, dx, dy, ha, wt = LABELS[p["name"]]
            ax.annotate(lab, p["pt"], xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                        fontsize=fs.BASE * (.86 if wt == "bold" else .74), color=fs.INK,
                        fontweight="semibold" if wt == "bold" else "normal", path_effects=pdm.HALO, zorder=7)
    for name, (lo_, la_, dx, dy, ha) in POI.items():
        x, y = np.array(PROJ(lo_, la_)) / 1e3
        ax.plot(x, y, marker="o", ms=6.5, color=fs.INK, mec="white", mew=1.0, zorder=6)
        ax.annotate(name, (x, y), xytext=(dx, dy), textcoords="offset points", ha=ha, va="center",
                    fontsize=fs.BASE * .68, color=fs.INK2, path_effects=pdm.HALO, zorder=7)
    for name, (x, y, _) in pk.items():
        if name not in ("Santa Fe Baldy", "Truchas Peak", "Redondo Peak"):
            continue
        ax.plot(x, y, marker="^", ms=8, color=fs.INK, mec="white", mew=1.0, zorder=6)
        left = name == "Redondo Peak"
        ax.annotate(name, (x, y), xytext=(-8 if left else 8, -2), textcoords="offset points", ha="right" if left else "left",
                    va="center", fontsize=fs.BASE * .66, color=fs.INK2, fontstyle="italic", path_effects=pdm.HALO, zorder=7)
    # key: line styles only (colours are labelled on the map)
    handles = [Line2D([], [], color=fs.INK, lw=2.6, ls=(0, (6, 3)), label="333 m box"),
               Line2D([], [], color=fs.INK, lw=1.6, label="1 km grid now"),
               Line2D([], [], color=fs.INK, lw=1.3, ls=(0, (1.5, 2.5)), label="1 km grid with a wider box")]
    leg = ax.legend(handles=handles, loc="lower right", bbox_to_anchor=(.995, .005), fontsize=fs.BASE * .66, frameon=True,
                    framealpha=.92, facecolor="white", edgecolor="none", borderpad=.5, handlelength=2.6, labelcolor=fs.INK)
    leg.set_zorder(10)
    # scale bar and north arrow, bottom left (same construction as plot_domain.furniture)
    x0, y0, km = X0 + 6, Y0 + 7, 20.0
    lon0, lat0 = PROJ(x0 * 1e3, y0 * 1e3, inverse=True); lon1, lat1 = PROJ((x0 + km) * 1e3, y0 * 1e3, inverse=True)
    ground = GEOD.inv(lon0, lat0, lon1, lat1)[2] / 1e3
    assert abs(ground - km) / km < .004, ground
    ax.plot([x0, x0 + km], [y0, y0], color=fs.INK2, lw=2.4, solid_capstyle="butt", zorder=9)
    for xx in (x0, x0 + km):
        ax.plot([xx, xx], [y0 - .9, y0 + .9], color=fs.INK2, lw=2.4, zorder=9)
    ax.text(x0 + km / 2, y0 + 2.0, "20 km", ha="center", va="bottom", fontsize=fs.BASE * .7, color=fs.INK2, path_effects=pdm.HALO, zorder=9)
    xn, yn = x0 + km + 24, y0 - 3
    lon_, lat_ = PROJ(xn * 1e3, yn * 1e3, inverse=True)
    x2, y2 = np.array(PROJ(lon_, lat_ + .05)) / 1e3
    ang, L = np.arctan2(x2 - xn, y2 - yn), 8.0
    ax.annotate("", xy=(xn + L * np.sin(ang), yn + L * np.cos(ang)), xytext=(xn, yn),
                arrowprops=dict(arrowstyle="-|>", lw=1.5, color=fs.INK2, mutation_scale=20), zorder=9)
    ax.text(xn + (L + 1.0) * np.sin(ang), yn + (L + 1.0) * np.cos(ang), "N", ha="center", va="bottom",
            fontsize=fs.BASE * .7, color=fs.INK2, path_effects=pdm.HALO, zorder=9)
    try:
        qa = fs.text_gate(fig)
    except AssertionError as e:
        qa = {"text_gate_FAILED": str(e)}
        if STRICT:
            raise
    out = ROOT / "figures" / "nest_options.png"
    prev = ROOT / "figures" / "previous"
    if out.exists():
        prev.mkdir(exist_ok=True); out.replace(prev / f"nest_options_{len(list(prev.glob('nest_options_*.png'))) + 1}.png")
    fig.savefig(out, dpi=fs.DPI); plt.close(fig)
    with Image.open(out) as im:
        assert im.width == 2400, im.size
        qa["saved_px"] = list(im.size)
    info = dict(grids={k: {kk: [round(v, 3) for v in vv] for kk, vv in g.items()} for k, g in grids.items()}, cells=rows,
                measured_now=meas, dem=f"Terrarium z{pdm.ZOOM}, {ntiles} tiles", qa=qa)
    (ROOT / "figures" / "nest_options.json").write_text(json.dumps(info, indent=1) + "\n")
    print(json.dumps({"figure": str(out), "cells": rows, "qa": qa}, indent=1))


if __name__ == "__main__":
    main()
