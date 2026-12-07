#!/usr/bin/env python3
"""Figure 2: what radar observed (MRMS). Top row, on the same frame as figure 1: 0-2 km and 3-6 km rotation tracks
(maximum azimuthal shear, 6-8 pm MDT) and composite reflectivity at 7:00 pm. Bottom left: the storm's path from
3 pm, i.e. the 45 dBZ cell tracked in hrrr_check.py over the 0-2 km rotation track for 2-8 pm, with the 333 m nest
and 1 km parent boxes.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_mrms.py [house] [nws]

Two colour versions (both by default): mrms_rotation.png (house) and mrms_rotation_nws.png, whose reflectivity panel
and key use the NWS radar reflectivity scale from https://radar.weather.gov/ridge/standard/KABX_0.gif (table and
extraction in nws_reflectivity.py). Azimuthal shear stays in house colours in both: it has no NWS colour convention.

Reads data/tornado/mrms.npz and analysis.json; writes figures/tornado/mrms_rotation.png.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402
import nws_reflectivity as nws  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
ROT_LEVELS = [5, 8, 11, 14, 17, 20]                 # 0.001 s-1
DBZ_LEVELS = [20, 30, 40, 45, 50, 55, 60]


def key_bar(kax, x0, y0, width, levels, cmap, title, sub, k_over=True):
    kax.text(x0, y0, title, fontproperties=tc.font(16, "SemiBold"), color=tc.INK, va="top")
    kax.text(x0, y0 - .32, sub, fontproperties=tc.font(15), color=tc.INK2, va="top")
    n = len(levels)
    by, bh = y0 - 1.0, .24
    for j in range(n):
        col = cmap(j) if j < n - 1 else cmap.get_over()
        kax.add_patch(plt.Rectangle((x0 + j * width / n, by), width / n - .03, bh, color=col, lw=0))
        lab = f"{levels[j]}" if j < n - 1 else f"{levels[j]}+"
        kax.text(x0 + j * width / n, by - .07, lab, ha="left", va="top", fontproperties=tc.font(14), color=tc.INK2)
    return by - .45


NWS_LO, NWS_HI = 20, 75


def main(colors="house"):
    """colors: "house" (viridis classes everywhere) or "nws" (reflectivity panel and its key in the NWS radar scale
    from https://radar.weather.gov/ridge/standard/KABX_0.gif, see nws_reflectivity.py; rotation stays house, as it has
    no NWS colour convention)."""
    tc.configure(18)
    A = tc.load_analysis()
    M = A["mrms"]
    z = np.load(tc.DATA / "mrms.npz")
    city, _ = tc.city_path()
    rcm, rnorm = tc.stepped(ROT_LEVELS)
    zcm, znorm = tc.stepped(DBZ_LEVELS) if colors == "house" else nws.cmap_norm(NWS_LO, NWS_HI)
    X5, Y5 = tc.cell_corners_latlon(z["lat_0.005"], z["lon_0.005"])
    X1, Y1 = tc.cell_corners_latlon(z["lat_0.010"], z["lon_0.010"])

    def one(tag, when):
        t = z[tag + "_t"]
        k = np.where(np.abs(t - when.timestamp()) <= 90)[0]
        assert len(k) == 1, (tag, when, t)
        return z[tag][k[0]], float(t[k[0]])

    F = tc.FRAME
    FW, FH = F[1] - F[0], F[3] - F[2]
    lm, gap = .04, .22
    pw = (fs.FIG_W - 2 * lm - 2 * gap) / 3
    ph = pw * FH / FW
    band = .62
    # storm-track frame: the parent box and the whole tracked path (3 pm onward), 8 km margin
    tr = M["track"]
    txs, tys = tc.xy([p["lon"] for p in tr], [p["lat"] for p in tr])
    bx, by_ = tc.box_xy(tc.PB)
    G = (min(txs.min(), bx.min()) - 8, max(txs.max(), bx.max()) + 8, min(tys.min(), by_.min()) - 8,
         max(tys.max(), by_.max()) + 8)
    gh = pw * (G[3] - G[2]) / (G[1] - G[0])
    H = (ph + band) + .16 + (gh + band) + .06
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    t2 = datetime(2026, 10, 25, 2, 0, tzinfo=timezone.utc)
    rot, trot = one("RotationTrack120min", t2)
    rml, trml = one("RotationTrackML120min", t2)
    kr = int(np.argmin(np.abs(z["MergedReflectivityQCComposite_t"] - hc.T_START.timestamp())))
    ref = z["MergedReflectivityQCComposite"][kr]
    tref = float(z["MergedReflectivityQCComposite_t"][kr])
    assert abs(tref - hc.T_START.timestamp()) < 120
    panels = [("Rotation 0–2 km", "highest, 6–8 pm", rot, rcm, rnorm, ROT_LEVELS[0]),
              ("Rotation 3–6 km", "highest, 6–8 pm", rml, rcm, rnorm, ROT_LEVELS[0]),
              ("Reflectivity", f"composite, {tc.mdt(tref)}", ref, zcm, znorm, DBZ_LEVELS[0])]
    for i, (title, sub, a, cm, nm, lo) in enumerate(panels):
        x0 = lm + i * (pw + gap)
        y0 = H - (ph + band)
        ax = tc.map_axes(fig, [x0 / fs.FIG_W, y0 / H, pw / fs.FIG_W, ph / H], F)
        tc.draw_relief(ax, F)
        Xc, Yc = (X5, Y5) if a.shape == (len(z["lat_0.005"]), len(z["lon_0.005"])) else (X1, Y1)
        ax.pcolormesh(Xc, Yc, np.ma.masked_less(a, lo), cmap=cm, norm=nm, shading="flat", zorder=3,
                      rasterized=True)
        tc.draw_context(ax, city, k=.8)
        fig.text(x0 / fs.FIG_W, (y0 + ph + band - .06) / H, title, ha="left", va="top",
                 fontproperties=tc.font(17, "SemiBold"), color=tc.INK)
        fig.text(x0 / fs.FIG_W, (y0 + ph + band - .36) / H, sub, ha="left", va="top",
                 fontproperties=tc.font(15), color=tc.INK2)
    # storm track
    y0 = .06
    ax = tc.map_axes(fig, [lm / fs.FIG_W, y0 / H, pw / fs.FIG_W, gh / H], G)
    tc.draw_relief(ax, G)
    r6, t6 = one("RotationTrack360min", t2)
    ax.pcolormesh(X5, Y5, np.ma.masked_less(r6, ROT_LEVELS[0]), cmap=rcm, norm=rnorm, shading="flat", zorder=3,
                  rasterized=True)
    tc.draw_context(ax, city, k=.8, circle=False)
    ax.plot(txs, tys, color="white", lw=4.2, zorder=10, solid_capstyle="round")
    ax.plot(txs, tys, color=tc.INK, lw=1.6, zorder=11, solid_capstyle="round")
    # hourly time marks along the track, labelled on the side away from the swath
    ts = np.array([datetime.fromisoformat(p["utc"]).timestamp() for p in tr])
    for h in range(21, 26):
        hh = datetime(2026, 10, 24 if h < 24 else 25, h % 24, 0, tzinfo=timezone.utc).timestamp()
        if not (ts[0] + 900 <= hh <= ts[-1]):                     # skip a mark within 15 min of the first point
            continue
        x, y = np.interp(hh, ts, txs), np.interp(hh, ts, tys)
        ax.plot(x, y, "o", ms=7, mfc="white", mec=tc.INK, mew=1.4, zorder=12)
        ax.annotate(tc.mdt(hh, "%-I %p"), (x, y), xytext=(10, -2), textcoords="offset points", ha="left",
                    va="center", fontproperties=tc.font(14), color=tc.INK, zorder=13, path_effects=tc.halo(3))
    x, y = txs[0], tys[0]
    ax.plot(x, y, "s", ms=6, mfc=tc.INK, mec="white", mew=1.0, zorder=12)
    ax.annotate(f"first 45 dBZ, {tc.mdt(ts[0])}", (x, y), xytext=(10, -2), textcoords="offset points",
                ha="left", va="center", fontproperties=tc.font(14), color=tc.INK, zorder=13,
                path_effects=tc.halo(3))
    tc.scale_bar(ax, G, 25, x_frac=.55, y_frac=.13, k=.8, fs_pt=13)
    tc.north_arrow(ax, G, x_frac=.90, y_frac=.10, length_frac=.06, k=.8, fs_pt=13)
    fig.text(lm / fs.FIG_W, (y0 + gh + band - .06) / H, "Storm path", ha="left", va="top",
             fontproperties=tc.font(17, "SemiBold"), color=tc.INK)
    fig.text(lm / fs.FIG_W, (y0 + gh + band - .36) / H, "rotation 0–2 km, 2–8 pm", ha="left", va="top",
             fontproperties=tc.font(15), color=tc.INK2)
    # keys
    kx = lm + pw + gap
    kw = 2 * pw + gap
    kax = fig.add_axes([kx / fs.FIG_W, y0 / H, kw / fs.FIG_W, (gh + band) / H])
    kax.set_xlim(0, kw)
    kax.set_ylim(0, gh + band)
    kax.set_axis_off()
    top = gh + band - .08
    yy = key_bar(kax, .25, top, kw - 1.1, ROT_LEVELS, rcm, "Azimuthal shear, 0.001/s",
                 "highest in the period")
    if colors == "house":
        yy = key_bar(kax, .25, yy - .15, kw - 1.1, DBZ_LEVELS, zcm, "Reflectivity, dBZ", "composite")
    else:                                          # same footprint as the house bar: title, subtitle, ramp, ticks
        y0k = yy - .15
        kax.text(.25, y0k, "Reflectivity, dBZ", fontproperties=tc.font(16, "SemiBold"), color=tc.INK, va="top")
        kax.text(.25, y0k - .32, "composite", fontproperties=tc.font(15), color=tc.INK2, va="top")
        tc.ramp_key(kax, .25, y0k - 1.0, kw - 1.1, .24, False, zcm, NWS_LO, NWS_HI, range(20, 80, 10))
        yy = y0k - 1.0 - .45
    print("key: colour bars end at", round(yy, 2), "in; key height", round(gh + band, 2), "in")
    items = [("path", "Tornado path"), ("nest", "333 m nest"), ("circle", "25 km from the path"),
             ("parent", "1 km parent"), ("track", "45 dBZ cell, hourly"), ("city", "Santa Fe city limits")]
    yy -= .35
    for j, (kind, text) in enumerate(items):
        cx = .25 + (j % 2) * (kw / 2)
        y = yy - (j // 2) * .42
        sx = np.array([cx, cx + .42])
        if kind == "path":
            kax.plot([cx + .12, cx + .30], [y, y], color="white", lw=5.2, solid_capstyle="round")
            kax.plot([cx + .12, cx + .30], [y, y], color=tc.INK, lw=2.6, solid_capstyle="round")
        elif kind == "circle":
            kax.plot(sx, [y, y], color=tc.INK, lw=.72, ls=(0, (1.2, 2.2)))
        elif kind == "track":
            kax.plot(sx, [y, y], color=tc.INK, lw=1.6)
            kax.plot([cx + .21], [y], "o", ms=7, mfc="white", mec=tc.INK, mew=1.4)
        elif kind == "nest":
            kax.plot(sx, [y, y], color=tc.INK, lw=.88)
        elif kind == "parent":
            kax.plot(sx, [y, y], color=tc.INK2, lw=.8, ls=(0, (5, 3)))
        elif kind == "city":
            kax.plot(sx, [y, y], color=tc.INK2, lw=.56)
        kax.text(cx + .55, y, text, va="center", fontproperties=tc.font(14), color=tc.INK)
    ys = yy - 3 * .42 - .45
    assert ys > .12, ys                                            # keep the bar clear of the canvas edge
    tc.key_scale_north(kax, .25, ys, 25, F, pw, note="top row", arrow_in=.30)
    # checks against the analysis numbers quoted in the report
    D5 = hc.dist_to_path_km(*np.meshgrid(z["lat_0.005"], z["lon_0.005"], indexing="ij"))
    rec = M["rotation"][f"RotationTrack120min@{datetime.fromtimestamp(trot, timezone.utc).isoformat()}"]
    assert abs(np.where(D5 <= 10, rot, -1).max() - rec["max_10km"]["value"]) < 1e-6
    print("0-2 km max within 10 km:", rec["max_10km"], "| 3-6 km max within 10 km:",
          float(np.where(D5 <= 10, rml, -1).max()), "| 7 pm scan", tc.mdt(tref), "| track", tc.mdt(ts[0]), "to",
          tc.mdt(ts[-1]))
    tc.save(fig, "mrms_rotation" + ("" if colors == "house" else "_nws"))


if __name__ == "__main__":
    for c in sys.argv[1:] or ["house", "nws"]:
        assert c in ("house", "nws"), c
        main(c)
