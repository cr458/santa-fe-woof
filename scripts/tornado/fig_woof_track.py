#!/usr/bin/env python3
"""WOOF 5 pm run [HRRR 23 UTC start]: storm track against the observed storm and HRRR.

Left, map: observed 45 dBZ cell track (MRMS, hourly dots) over the observed 0-2 km rotation track for 2-8 pm (grey);
WOOF main-mesocyclone tracks on the 1 km grid (every 15 min) and the 333 m grid (every 5 min), from woof_check.py;
outlines of HRRR's 4 pm and 5 pm runs' 2-5 km UH >= 25 m2/s2 over 5-8 pm.
Right: distance north of the path start against time, for the observed cell, the observed low-level rotation
(largest 0-2 km azimuthal shear within 5 km of the path, 6:40-7:20 pm) and the WOOF mesocyclones.
House colours only (tracks and categories; no NWS convention applies).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_woof_track.py [tag]
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
C_W1, C_W3, C_H5, C_H4 = (fs.cat(k, 4) for k in range(4))
GREY_ROT = "#bdb8ac"
LAT0 = hc.PATH_START[0]


def km_north(lat):
    return (np.asarray(lat) - LAT0) * 111.2


def hrs(t):
    return (np.asarray(t) - datetime(2026, 10, 24, 23, tzinfo=timezone.utc).timestamp()) / 3600.0 + 5.0   # MDT hours


def main(tag="tor23"):
    tc.configure(18)
    city, _ = tc.city_path()
    A = tc.load_analysis()
    W = tc.woof_analysis()["runs"][tag]
    F = tc.frame_around((34.90, 36.0, -106.45, -105.62), 2.0)
    mw = 5.3
    mh = mw * (F[3] - F[2]) / (F[1] - F[0])
    band = .62
    H = mh + band + .1
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    ax = tc.map_axes(fig, [.04 / fs.FIG_W, .05 / H, mw / fs.FIG_W, mh / H], F)
    tc.draw_relief(ax, F)
    m = np.load(tc.DATA / "mrms.npz")
    X5, Y5 = tc.cell_corners_latlon(m["lat_0.005"], m["lon_0.005"])
    rot = m["RotationTrack360min"][0]
    from matplotlib.colors import ListedColormap
    ax.pcolormesh(X5, Y5, np.ma.masked_less(rot, 8), cmap=ListedColormap([GREY_ROT]), vmin=0, vmax=1, shading="flat",
                  zorder=2, rasterized=True)
    # HRRR outlines, UH >= 25 over 5-8 pm
    hruns = [("2026102423", C_H5, "HRRR 5 pm run"), ("2026102422", C_H4, "HRRR 4 pm run")]
    if tag == "tor21":                                   # the run's own starting cycle replaces the 4 pm run
        hruns[1] = ("2026102421", C_H4, "HRRR 3 pm run")
    for j, (cyc, col, lab) in enumerate(hruns):
        d = np.load(tc.DATA / f"hrrr_{cyc}.npz")
        ks = [int(np.where(np.abs(d["uh25_valid"] - hc.V(25, h).timestamp()) < 1)[0][0]) for h in (0, 1, 2)]
        cx, cy = tc.xy(d["lon"], d["lat"])
        uhm = d["uh25"][ks].max(0)
        inF = (cx > F[0]) & (cx < F[1]) & (cy > F[2]) & (cy < F[3])
        if (uhm[inF] >= 25).any():
            ax.contour(cx, cy, uhm, [25], colors=[col], linewidths=1.6, zorder=5)
        else:
            hruns[j] = (cyc, col, lab + " (none in this map)")
    tc.draw_context(ax, city, k=.8, circle=False, parent=False)
    z1 = tc.woof(tag, "d01")
    edge = tc.draw_grid_edge(ax, z1["lat"], z1["lon"], F, k=.8)
    tc.shade_outside_grid(ax, z1["lat"], z1["lon"], F, alpha=.5)
    t_o, x_o, y_o = tc.draw_obs_track(ax, k=.9)
    for h in (17, 18, 19):
        hh = datetime(2026, 10, 24 if h < 18 else 25, (h + 6) % 24, tzinfo=timezone.utc).timestamp()
        ax.annotate(tc.mdt(hh, "%-I %p"), (np.interp(hh, t_o, x_o), np.interp(hh, t_o, y_o)), xytext=(-9, 0),
                    textcoords="offset points", ha="right", va="center", fontproperties=tc.font(14), color=tc.INK,
                    path_effects=tc.halo(3), zorder=13)
    tracks = {}
    for dom, col, ms in (("d01", C_W1, 6), ("d02", C_W3, 4)):
        tr = W[dom]["meso_track"]
        x, y = tc.xy([p["lon"] for p in tr], [p["lat"] for p in tr])
        ax.plot(x, y, color="white", lw=4.4, zorder=8, solid_capstyle="round")
        ax.plot(x, y, color=col, lw=2.0, zorder=9, solid_capstyle="round")
        ax.plot(x, y, "o", ms=ms, color=col, mec="white", mew=.8, zorder=9)
        tracks[dom] = tr
    tc.scale_bar(ax, F, 25, x_frac=.55, y_frac=.03, k=.8, fs_pt=13)
    tc.north_arrow(ax, F, x_frac=.93, y_frac=.03, length_frac=.05, k=.8, fs_pt=13)
    fig.text(.04 / fs.FIG_W, (mh + band) / H, "Storm tracks", ha="left", va="top", fontproperties=tc.font(17, "SemiBold"),
             color=tc.INK)
    fig.text(.04 / fs.FIG_W, (mh + band - .30) / H, "5 to 8 pm", ha="left", va="top", fontproperties=tc.font(15),
             color=tc.INK2)
    # time-distance chart
    cx0, cw = mw + 1.15, fs.FIG_W - mw - 1.15 - .40
    ch = mh * .48
    ctop = mh - .55
    cax = fig.add_axes([cx0 / fs.FIG_W, (ctop - ch) / H, cw / fs.FIG_W, ch / H])
    fs.clean(cax)
    t7a, t7b = hrs(hc.T_START.timestamp()), hrs(hc.T_END.timestamp())
    cax.axvspan(t7a, t7b, color=fs.FAINT, lw=0, zorder=0)
    cax.axhline(0, color=tc.INK3, lw=1.0, zorder=1)
    sel = (t_o >= datetime(2026, 10, 24, 23, tzinfo=timezone.utc).timestamp())
    _, la_o, _ = tc.obs_track()
    cax.plot(hrs(t_o[sel]), km_north(la_o[sel]), color=tc.INK, lw=2.0, zorder=4)
    az = [p for p in A["mrms"]["azshear02"] if p["max_5km"] >= 10]
    cax.plot(hrs([datetime.fromisoformat(p["utc"]).timestamp() for p in az]), km_north([p["lat"] for p in az]), "o",
             ms=6, mfc="white", mec=tc.INK, mew=1.3, zorder=5)
    for dom, col in (("d01", C_W1), ("d02", C_W3)):
        tr = tracks[dom]
        cax.plot(hrs([p["time"] for p in tr]), km_north([p["lat"] for p in tr]), "-o", color=col, lw=2.0,
                 ms=5 if dom == "d01" else 3.5, mec="white", mew=.6, zorder=6)
    cax.set_xlim(5.0, 8.0)
    cax.set_ylim(-80, 35)
    cax.set_xticks([5, 6, 7, 8], ["5 pm", "6 pm", "7 pm", "8 pm"], fontsize=14)
    cax.set_yticks([-75, -50, -25, 0, 25], ["−75", "−50", "−25", "0", "25"], fontsize=14)
    cax.grid(axis="y", color=fs.FAINT, lw=1.0, zorder=0)
    cax.text(0, 1.12, "Distance north of the path start, km", transform=cax.transAxes, fontproperties=tc.font(16, "SemiBold"),
             color=tc.INK, ha="left", va="bottom")
    cax.text(t7b + .03, -70, "tornado", fontproperties=tc.font(13), color=tc.INK2, ha="left", va="center")
    # key under the chart
    kh = ctop - ch - .75
    kax = fig.add_axes([cx0 / fs.FIG_W, .05 / H, cw / fs.FIG_W, kh / H])
    kax.set_xlim(0, cw)
    kax.set_ylim(0, kh)
    kax.set_axis_off()
    rows = [("obs", tc.INK, "Observed storm (45 dBZ cell), hourly"), ("az", tc.INK, "Observed low-level rotation"),
            ("rot", GREY_ROT, "Observed 0–2 km rotation track, 2–8 pm"),
            ("w1", C_W1, f"WOOF {tc.RUN_INFO[tag]['label']}, 1 km: main rotation"),
            ("w3", C_W3, f"WOOF {tc.RUN_INFO[tag]['label']}, 333 m: main rotation"),
            ("h5", C_H5, hruns[0][2].replace(" (none", ", UH 25+ (none").replace("run", "run", 1) if "none" in hruns[0][2]
             else f"{hruns[0][2]}, UH 25+ (5–8 pm)"),
            ("h4", C_H4, hruns[1][2].replace(" (none in this map)", ", UH 25+: none here") if "none" in hruns[1][2]
             else f"{hruns[1][2]}, UH 25+ (5–8 pm)"),
            ("path", tc.INK, "Tornado path; 333 m nest")] + ([("grey", "#d9d6cf", "Outside the 1 km grid")] if edge else [])
    dy = .37 if len(rows) <= 8 else .34
    for j, (kind, col, text) in enumerate(rows):
        y = kh - .15 - j * dy
        x = np.array([.05, .50])
        if kind == "obs":
            kax.plot(x, [y, y], color=col, lw=2.0)
            kax.plot([.275], [y], "o", ms=6, mfc="white", mec=col, mew=1.3)
        elif kind == "az":
            kax.plot([.275], [y], "o", ms=6, mfc="white", mec=col, mew=1.3)
        elif kind == "rot":
            kax.add_patch(plt.Rectangle((.05, y - .08), .45, .16, color=col, lw=0))
        elif kind in ("w1", "w3"):
            kax.plot(x, [y, y], color=col, lw=2.0)
            kax.plot([.275], [y], "o", ms=5, color=col, mec="white", mew=.6)
        elif kind in ("h5", "h4"):
            kax.plot(x, [y, y], color=col, lw=1.6)
        elif kind == "grey":
            kax.add_patch(plt.Rectangle((.05, y - .08), .45, .16, facecolor=col, edgecolor=tc.INK2, lw=.6,
                                        ls=(0, (3, 2))))
        else:
            kax.plot([.12, .30], [y, y], color="white", lw=5.2, solid_capstyle="round")
            kax.plot([.12, .30], [y, y], color=tc.INK, lw=2.6, solid_capstyle="round")
        kax.text(.65, y, text, va="center", fontproperties=tc.font(14), color=tc.INK)
    assert kh - .15 - (len(rows) - 1) * dy > .15, kh
    tc.save(fig, "woof_track" + ("" if tag == "tor23" else f"_{tag}"))


if __name__ == "__main__":
    main(*(sys.argv[1:] or ["tor23"]))
