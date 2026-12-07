#!/usr/bin/env python3
"""Stage A figures (house figure rules; figstyle.py from the Aeromancy P1b figures).

    MPLBACKEND=Agg /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/stage_a/figures.py

Reads results/stage_a/scores.csv (made by score.py) at render time; no number is typed in.
  figures/stage_a/mae_by_station.png  2 m temperature MAE per station: raw HRRR, raw NBM, adjusted HRRR+NBM (iii)
  figures/stage_a/headroom.png        paired MAE differences against raw NBM, with 95% block-bootstrap intervals
"""
import json, pathlib, sys
import numpy as np, pandas as pd
sys.path.insert(0, "/home/christopherren/aeromancy_p1b_figures_20261020")
import figstyle as fs
import matplotlib.pyplot as plt

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT = ROOT / "figures/stage_a"
sc = pd.read_csv(ROOT / "results/stage_a/scores.csv")
st = {s["id"]: s for s in json.load(open(ROOT / "data/stage_a/stations_meta.json"))}
fs.configure()
# baselines in neutral grey, the candidate in the deep accent (house rule: controls/baselines grey)
C = {"raw HRRR": "#b5b0a4", "raw NBM": fs.INK2, "adjusted HRRR+NBM (iii)": "#463480"}

def label(sid):
    s = st[sid]
    ft = s["elev_m"] / 0.3048
    if s["kind"] == "asos":
        return f"{s['short']} airport · {ft:,.0f} ft"
    if s["id"] == "SNOTEL 922":
        return f"Santa Fe, by the ski area · {ft:,.0f} ft"
    return f"{s['short']} · {ft:,.0f} ft"

def fig_station():
    t = sc[(sc.variable == "t2_F") & (sc.kind == "score") & sc.group.str.startswith("station=")].copy()
    t["station"] = t.group.str.replace("station=", "", regex=False)
    order = []
    for kind in ("asos", "snotel"):
        ids = [i for i in t.station.unique() if st[i]["kind"] == kind]
        nbm = t[(t.name == "raw NBM")].set_index("station").mae
        order += sorted(ids, key=lambda i: nbm[i])
    n = len(order)
    fig = fs.new_fig(10.2)
    ax = fig.add_axes([0.36, 0.10, 0.60, 0.80])
    fs.clean(ax)
    y = {sid: (n - 1 - k) + (0.0 if st[sid]["kind"] == "snotel" else 1.1) for k, sid in enumerate(order)}
    off = {"raw HRRR": 0.22, "raw NBM": 0.0, "adjusted HRRR+NBM (iii)": -0.22}
    for name, col in C.items():
        r = t[t.name == name].set_index("station")
        for sid in order:
            yy = y[sid] + off[name]
            ax.plot([r.mae_lo[sid], r.mae_hi[sid]], [yy, yy], color=col, lw=2.2, solid_capstyle="butt", zorder=2)
            ax.plot(r.mae[sid], yy, "o", ms=9, color=col, zorder=3)
    ax.set_yticks([y[s] for s in order]); ax.set_yticklabels([label(s) for s in order])
    xmax = float(np.ceil(t.mae_hi.max()))
    ax.set_xlim(0, xmax + 0.05)
    ax.set_xticks(np.arange(0, xmax + 0.01, 1))
    ax.set_ylim(-0.7, max(y.values()) + 1.5)
    for xv in np.arange(1, xmax, 1):
        ax.axvline(xv, color=fs.FAINT, lw=1, zorder=0)
    ax.set_xlabel("mean absolute error of 2 m temperature (°F)")
    # group labels
    top_air = max(y[s] for s in order if st[s]["kind"] == "asos"); top_sn = max(y[s] for s in order if st[s]["kind"] == "snotel")
    ax.text(-0.02, top_air + 0.62, "Airports", transform=ax.get_yaxis_transform(), ha="right", va="bottom", fontsize=fs.BASE, weight="semibold")
    ax.text(-0.02, top_sn + 0.62, "SNOTEL mountain sites", transform=ax.get_yaxis_transform(), ha="right", va="bottom", fontsize=fs.BASE, weight="semibold")
    # direct key at the top, matching the marks
    kx = [0.36, 0.50, 0.64]
    for (name, col), x0 in zip(C.items(), kx):
        txt = {"raw HRRR": "raw HRRR", "raw NBM": "raw NBM", "adjusted HRRR+NBM (iii)": "HRRR + NBM, locally adjusted"}[name]
        fig.text(x0, 0.955, "●", color=col, fontsize=fs.BASE, va="center")
        fig.text(x0 + 0.026, 0.955, txt, color=fs.INK, fontsize=fs.BASE * .9, va="center")
    return fig

def fig_headroom():
    d = sc[(sc.variable == "t2_F") & sc.kind.str.startswith("diff")].copy()
    rows = [("overall", "All stations"), ("kind=airport", "Airports"), ("kind=SNOTEL", "SNOTEL sites"),
            ("block=1-6 h", "Lead 1–6 h"), ("block=7-12 h", "Lead 7–12 h"), ("block=13-18 h", "Lead 13–18 h"), ("block=19-24 h", "Lead 19–24 h")]
    panels = [("raw NBM minus adjusted HRRR+NBM (iii)", "Local adjustment vs NBM"), ("raw NBM minus raw HRRR", "Raw HRRR vs NBM")]
    fig = fs.new_fig(7.6)
    lims = d[d.name.isin([p[0] for p in panels]) & d.group.isin([r[0] for r in rows])]
    lo, hi = min(lims.diff_lo.min(), 0), max(lims.diff_hi.max(), 0)
    pad = 0.12 * (hi - lo); lo, hi = lo - pad, hi + pad
    for k, (name, title) in enumerate(panels):
        ax = fig.add_axes([0.25 + k * 0.375, 0.13, 0.30, 0.74])
        fs.clean(ax)
        r = d[d.name == name].set_index("group")
        ys = np.arange(len(rows))[::-1].astype(float); ys[3:] -= 0.5
        for (g, _), yy in zip(rows, ys):
            col = "#463480" if k == 0 else fs.INK2
            ax.plot([r.diff_lo[g], r.diff_hi[g]], [yy, yy], color=col, lw=2.4, solid_capstyle="butt", zorder=2)
            ax.plot(r["diff"][g], yy, "o", ms=10, color=col, zorder=3)
            val = r["diff"][g]
            if val >= 0:   # label on the side away from the zero line
                ax.text(r.diff_hi[g] + 0.03 * (hi - lo), yy, f"{val:+.2f}", va="center", ha="left", fontsize=fs.BASE * .8, color=fs.INK2)
            else:
                ax.text(r.diff_lo[g] - 0.03 * (hi - lo), yy, f"{val:+.2f}".replace("-", "−"), va="center", ha="right", fontsize=fs.BASE * .8, color=fs.INK2)
        fs.zero_line(ax, "x")
        ax.set_xlim(lo - 0.10 * (hi - lo), hi + 0.12 * (hi - lo))
        ax.set_xticks(np.arange(np.ceil(lo / 0.5) * 0.5, hi + 0.12 * (hi - lo) - 0.05, 0.5))
        ax.xaxis.set_major_formatter(lambda v, _: f"{v:+.1f}".replace("-", "−") if abs(v) > 1e-9 else "0")
        for xv in ax.get_xticks():
            if abs(xv) > 1e-9: ax.axvline(xv, color=fs.FAINT, lw=1, zorder=0)
        ax.set_ylim(ys.min() - 0.7, ys.max() + 0.7)
        ax.set_yticks(ys); ax.set_yticklabels([lab for _, lab in rows] if k == 0 else [])
        ax.set_xlabel("°F less error than raw NBM", fontsize=fs.BASE * .9)
        ax.text(0, 1.04, title, transform=ax.transAxes, ha="left", va="bottom", weight="semibold")
    return fig

if __name__ == "__main__":
    for name, fn in (("mae_by_station", fig_station), ("headroom", fig_headroom)):
        f = fn(); print(name, fs.save(f, name, OUT)); plt.close(f)
