#!/usr/bin/env python3
"""Summary for a non-meteorologist: which forecasts saw the Santa Fe tornado storm?

One row per forecast: HRRR runs started 9 am to 6 pm MDT, then WOOF runs started 3 pm and 5 pm (333 m grid).
- Saw it?  Yes / Weak / No: storm spin (2-5 km updraft helicity, on a 3 km grid) within 25 km of the tornado path
  between 6 and 8 pm of at least 25 m2/s2 (Yes), 10-25 (Weak), under 10 (No). HRRR: analysis.json; WOOF: the 333 m
  grid's spin averaged to 3 km (woof_analysis.json).
- How close: the closest the forecast's spinning storm (spin 25+) came to the path between 5 and 9 pm. HRRR: nearest
  25+ cell in each hourly window; WOOF: closest approach of its main rotation track.
- When: for storms that came within 25 km, the time of that closest approach against the tornado (7:00 pm). HRRR
  stores hourly maxima, so its timing is the hour window (a bar); WOOF's is to the 5-minute output (a dot).
No new data: computed from data/tornado/analysis.json and woof_analysis.json at render time.
House colours only (no NWS colour convention applies).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/tornado/fig_summary.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tornado_common as tc  # noqa: E402

hc, fs, plt = tc.hc, tc.fs, tc.plt
C_HRRR, C_WOOF = "#463480", "#26ad81"
D_MAX, T_MAX = 30.0, 120.0                      # km, minutes either side of 7 pm
NEAR = 25.0


def rows():
    A = tc.load_analysis()
    W = tc.woof_analysis()["runs"]
    t7 = hc.T_START.timestamp()
    out = []
    for r in A["cycles"]:
        pk = r["peak_uh25_25km"]
        verdict = "Yes" if pk >= 25 else "Weak" if pk >= 10 else "No"
        best = None
        for k, w in r["windows"].items():
            end = datetime.fromisoformat(k)
            if not (hc.V(25, 0) <= end <= hc.V(25, 3)):
                continue
            d = w.get("uh25_ge25_min_dist_km")
            if d is None:
                continue
            key = (round(d, 1), abs((end.timestamp() - 1800) - t7))     # ties: the window nearest 7 pm
            if best is None or key < best[0]:
                best = (key, d, end)
        d, end = (best[1], best[2]) if best else (None, None)
        timing = None
        if d is not None and d <= NEAR:
            timing = ("bar", (end.timestamp() - 3600 - t7) / 60, (end.timestamp() - t7) / 60,
                      f"{tc.mdt(end.timestamp() - 3600, '%-I')}–{tc.mdt(end.timestamp(), '%-I %p')}")
        label = "HRRR, " + ("noon" if r["cycle_mdt"] == "12 pm" else r["cycle_mdt"]) + " start"
        out.append(dict(group="HRRR", label=label, verdict=verdict, dist=d, timing=timing))
    for tag, lab in (("tor21", "WOOF, 3 pm start"), ("tor23", "WOOF, 5 pm start")):
        R = W[tag]["d02"]
        pk = max(v["uh3km_max_25km"] for v in R["windows"].values())
        verdict = "Yes" if pk >= 25 else "Weak" if pk >= 10 else "No"
        dm = (R["closest_time"] - t7) / 60
        out.append(dict(group="WOOF", label=lab, verdict=verdict, dist=R["closest_km"],
                        timing=("dot", dm, dm, tc.mdt(R["closest_time"]))))
    return out


def main():
    tc.configure(15)
    R = rows()
    assert len(R) == 12
    lab_w, va_w, gap = 2.45, 1.6, .35
    dw, tw = 2.7, 3.35
    xa = lab_w                                   # verdict column start
    xd0 = xa + va_w + gap                        # distance axis start
    xt0 = xd0 + dw + gap + .45                   # timing axis start
    assert xt0 + tw <= fs.FIG_W - .5
    rh, gh, top, bottom = .43, .62, .95, 1.05
    n_g = 2
    H = top + len(R) * rh + n_g * gh + bottom
    fig = plt.figure(figsize=(fs.FIG_W, H), dpi=fs.DPI)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, fs.FIG_W)
    ax.set_ylim(0, H)
    ax.set_axis_off()
    F = tc.font
    xd = lambda d: xd0 + min(d, D_MAX) / D_MAX * dw                 # noqa: E731
    xt = lambda m: xt0 + (np.clip(m, -T_MAX, T_MAX) + T_MAX) / (2 * T_MAX) * tw   # noqa: E731
    # column headers
    yh = H - .12
    ax.text(xa, yh, "Saw the storm?", fontproperties=F(15, "SemiBold"), color=tc.INK, va="top")
    ax.text(xa, yh - .32, "storm spin, 6–8 pm", fontproperties=F(12.5), color=tc.INK2, va="top")
    ax.text(xd0, yh, "How close to the path", fontproperties=F(15, "SemiBold"), color=tc.INK, va="top")
    ax.text(xd0, yh - .32, "closest strong spin, 5–9 pm, km", fontproperties=F(12.5), color=tc.INK2, va="top")
    ax.text(xt0, yh, "When, against the tornado", fontproperties=F(15, "SemiBold"), color=tc.INK, va="top")
    ax.text(xt0, yh - .32, "when it was closest", fontproperties=F(12.5), color=tc.INK2, va="top")
    y = H - top
    y_rows = []
    for gi, (grp, gtitle) in enumerate((("HRRR", "HRRR, the national 3 km model"),
                                        ("WOOF", "WOOF, our 333 m Santa Fe model"))):
        ax.text(.1, y - gh / 2 - .02, gtitle, fontproperties=F(14, "SemiBold"),
                color=C_HRRR if grp == "HRRR" else C_WOOF, va="center")
        y -= gh
        for r in [q for q in R if q["group"] == grp]:
            yc = y - rh / 2
            y_rows.append(yc)
            col = C_HRRR if grp == "HRRR" else C_WOOF
            ax.plot([.1, fs.FIG_W - .1], [y - rh, y - rh], color=fs.FAINT, lw=.8, zorder=0)
            ax.text(.25, yc, r["label"], fontproperties=F(14), color=tc.INK, va="center")
            fill = {"Yes": "full", "Weak": "left", "No": "none"}[r["verdict"]]
            ax.plot([xa + .12], [yc], "o", ms=13, color=col, mec=col, mew=1.6, fillstyle=fill,
                    markerfacecoloralt="white", zorder=4)
            ax.text(xa + .38, yc, r["verdict"], fontproperties=F(14, "SemiBold" if r["verdict"] == "Yes" else "Regular"),
                    color=tc.INK if r["verdict"] != "No" else tc.INK2, va="center")
            d = r["dist"]
            if d is not None and d <= D_MAX:
                ax.plot([xd(d)], [yc], "o", ms=10, color=col, zorder=4)
                ax.text(xd(d) + .14, yc, f"{d:.0f} km", fontproperties=F(13), color=tc.INK2, va="center")
            else:
                far = "none" if d is None else f"{d:.0f} km"
                ax.text(xd0 + dw, yc, f"{far} ›", fontproperties=F(13), color=tc.INK2, va="center", ha="right")
            tm = r["timing"]
            if tm:
                kind, a, b, txt = tm
                if kind == "bar":
                    ax.plot([xt(a) + .03, xt(b) - .03], [yc, yc], color=col, lw=7, solid_capstyle="round", zorder=4)
                    tx = xt(b) + .12
                else:
                    ax.plot([xt(a)], [yc], "o", ms=10, color=col, zorder=4)
                    tx = xt(a) + .14
                ha = "left"
                if tx > xt0 + tw - .7:
                    tx, ha = (xt(a) - .12 if kind == "bar" else xt(a) - .14), "right"
                ax.text(tx, yc, txt, fontproperties=F(13), color=tc.INK2, va="center", ha=ha)
            y -= rh
        y -= .05
    y_bot = y + .05
    # reference lines: the path (0 km) and the tornado (7:00-7:08 pm)
    ax.plot([xd0, xd0], [y_bot, H - top - .05], color=tc.INK, lw=1.3, zorder=2)
    ax.add_patch(plt.Rectangle((xt(0), y_bot), xt(8) - xt(0), H - top - .05 - y_bot, color=fs.FAINT, lw=0, zorder=1))
    ax.plot([xt(0), xt(0)], [y_bot, H - top - .05], color=tc.INK, lw=1.3, zorder=2)
    # axes
    ya = y_bot - .12
    for v in (0, 10, 20, 30):
        ax.plot([xd(v), xd(v)], [ya, ya + .07], color=tc.INK2, lw=1)
        ax.text(xd(v), ya - .05, f"{v}", ha="center", va="top", fontproperties=F(13),
                color=tc.INK2)
    ax.plot([xd0, xd0 + dw], [ya, ya], color=tc.INK2, lw=1)
    for v, lab in ((-120, "2 h early"), (-60, "1 h early"), (0, "7 pm"), (60, "1 h late"), (120, "2 h late")):
        ax.plot([xt(v), xt(v)], [ya, ya + .07], color=tc.INK2, lw=1)
        ax.text(xt(v), ya - .05, lab, ha="center", va="top", fontproperties=F(13), color=tc.INK2)
    ax.plot([xt0, xt0 + tw], [ya, ya], color=tc.INK2, lw=1)
    # one-line key
    yk = .22
    kx = .25
    for fill, txt in (("full", "yes"), ("left", "weak"), ("none", "no spin within 25 km")):
        ax.plot([kx + .1], [yk], "o", ms=11, color=tc.INK2, mec=tc.INK2, mew=1.4, fillstyle=fill,
                markerfacecoloralt="white")
        t = ax.text(kx + .3, yk, txt, fontproperties=F(13), color=tc.INK, va="center")
        fig.canvas.draw()
        kx = t.get_window_extent().transformed(ax.transData.inverted()).x1 + .3
    ax.text(kx, yk, "·  bar: HRRR's hour   ·  dot: WOOF's time   ·  grey band: the tornado",
            fontproperties=F(13), color=tc.INK2, va="center")
    tc.save(fig, "summary_which_runs")
    for r in R:
        print(r["label"], r["verdict"], None if r["dist"] is None else round(r["dist"], 1), r["timing"])


if __name__ == "__main__":
    main()
