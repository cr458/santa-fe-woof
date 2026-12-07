"""RUC start-state test 1 (docs/OVERNIGHT_RESULTS.md §9, item 1): t5-crash (HRRR suite + 100 m land, SNODAS start snow)
against t5-nosnow (the same, WOOF_SNOW_ANALYSIS=off: HRRR's own snow). Both start 5 pm MST Sat 5 Dec (00Z 6 Dec).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/overnight/compare_nosnow.py

Reads the extracted surface fields (pilot/overnight/<tag>/<tag>_<d>_sfc.npz, _static.npz) and writes
figures/overnight/ruc_nosnow.json. Checks: the start snow really differs (SNODAS off took effect), the crash-cell
start-state table, the skin-temperature maximum per frame on both grids, and the 7 pm 2 m temperature change.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RUNS = ROOT / "pilot" / "overnight"
OUT = ROOT / "figures" / "overnight" / "ruc_nosnow.json"
STRIP = (slice(103, 111), slice(121, 124))      # the failing strip in t5-crash (rows 103-110, cols 121-123)
WORST = (104, 122)


def load(tag, d):
    s = np.load(RUNS / tag / f"{tag}_{d}_sfc.npz")
    st = np.load(RUNS / tag / f"{tag}_{d}_static.npz")
    return {k: s[k] for k in s.files}, {k: st[k] for k in st.files}


def k_f(t):
    return np.asarray(t, float) * 9 / 5 - 459.67


def start_table(s, st):
    land = (st["LANDMASK"] > .5) & (s["SMOIS_top2"][0, 0] < .99)
    T, M, I = s["TSLB_top2"][0, 0], s["SMOIS_top2"][0, 0], s["SMFR3D_top2"][0, 0]
    swe = s["SNOW"][0]
    ice0 = land & (T < 271) & (I < .002) & (M > .03)
    return {"ice-free frozen top soil, SWE >= 10": int((ice0 & (swe >= 10)).sum()),
            "ice-free frozen top soil, 0 < SWE < 10": int((ice0 & (swe > 0) & (swe < 10)).sum()),
            "ice-free frozen top soil, no snow": int((ice0 & (swe == 0)).sum()),
            "land cells": int(land.sum()), "land SWE mean kg/m2": round(float(swe[land].mean()), 2),
            "land SWE max kg/m2": round(float(swe[land].max()), 1),
            "land snow-covered share": round(float((swe[land] > 0).mean()), 3)}


def main():
    out = {}
    for d in ("d01", "d02"):
        a, sa = load("t5-crash", d)
        b, sb = load("t5-nosnow", d)
        assert np.array_equal(sa["XLAT"], sb["XLAT"]) and np.array_equal(sa["XLONG"], sb["XLONG"]), d
        fa, fb = [str(f) for f in a["files"]], [str(f) for f in b["files"]]
        n = min(len(fa), len(fb))
        assert fa[:n] == fb[:n], (fa, fb)
        o = dict(frames_crash=fa, frames_nosnow=fb,
                 start=dict(crash=start_table(a, sa), nosnow=start_table(b, sb)),
                 tsk_max_k=dict(crash=[round(float(x.max()), 1) for x in a["TSK"]],
                                nosnow=[round(float(x.max()), 1) for x in b["TSK"]]),
                 cells_tsk_over_290=dict(crash=[int((x > 290).sum()) for x in a["TSK"]],
                                         nosnow=[int((x > 290).sum()) for x in b["TSK"]]),
                 hfx_max_wm2=dict(crash=[round(float(x.max())) for x in a["HFX"]],
                                  nosnow=[round(float(x.max())) for x in b["HFX"]]))
        if d == "d02":
            o["worst_cell"] = {k: dict(crash=[round(float(v), 2) for v in a[k][:, WORST[0], WORST[1]]],
                                       nosnow=[round(float(v), 2) for v in b[k][:, WORST[0], WORST[1]]])
                               for k in ("SNOW", "SNOWH", "TSK", "HFX", "LH", "GRDFLX")}
            o["strip_start_swe"] = dict(crash=[round(float(a["SNOW"][0][STRIP].min()), 1), round(float(a["SNOW"][0][STRIP].max()), 1)],
                                        nosnow=[round(float(b["SNOW"][0][STRIP].min()), 1), round(float(b["SNOW"][0][STRIP].max()), 1)])
        # 2 m temperature change, nosnow minus crash, at each common frame; land cells, mountain (>= 2,500 m) and the
        # rest, leaving out cells whose skin has run away (> 290 K) in the crash run
        land = sa["LANDMASK"] > .5
        mtn = land & (sa["HGT"] >= 2500)
        low = land & (sa["HGT"] < 2500)
        dt = []
        for i in range(n):
            x = (k_f(b["T2"][i]) - k_f(a["T2"][i]))
            ok = a["TSK"][i] < 290                              # leave out cells that have run away in the crash run
            dt.append(dict(frame=fa[i], mountain_mean_f=round(float(x[mtn & ok].mean()), 2),
                           below_2500_mean_f=round(float(x[low & ok].mean()), 2),
                           abs_p95_f=round(float(np.percentile(np.abs(x[land & ok]), 95)), 2)))
        o["t2_nosnow_minus_crash"] = dt
        out[d] = o
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    for d in out:
        o = out[d]
        print(d, "start", json.dumps(o["start"]))
        print(d, "TSK max crash ", o["tsk_max_k"]["crash"])
        print(d, "TSK max nosnow", o["tsk_max_k"]["nosnow"])
        print(d, ">290 K crash/nosnow", o["cells_tsk_over_290"]["crash"], o["cells_tsk_over_290"]["nosnow"])
        print(d, "T2 change", [(r["frame"][-8:], r["mountain_mean_f"], r["below_2500_mean_f"], r["abs_p95_f"])
                                for r in o["t2_nosnow_minus_crash"]])
    print("worst cell", json.dumps(out["d02"]["worst_cell"]["SNOW"]), json.dumps(out["d02"]["worst_cell"]["TSK"]))
    print("strip start SWE", out["d02"]["strip_start_swe"])


BANDS = ((0, 2400), (2400, 2800), (2800, 3200), (3200, 4100))


def fig(rnd, strict):
    """(a) skin temperature of the worst crash cell through the run, both runs; (b) start snow water by height band,
    SNODAS (crash run) and HRRR's own snow (no-SNODAS run). Category colours: SNODAS in ink, HRRR snow in a viridis
    sample (two series; no NWS convention for either)."""
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import analyse as A
    plt, mm, fs, ms = A.plt, A.mm, A.fs, A.ms
    fs.configure(18)
    c_snodas, c_hrrr = A.INK, A.colour("t3-bmyj")
    a, sa = load("t5-crash", "d02")
    b, sb = load("t5-nosnow", "d02")
    W, H = A.W, 5.2
    fig = plt.figure(figsize=(W, H), dpi=ms.DESK_DPI)
    # (a) the worst cell's skin temperature
    ax = fig.add_axes([1.0 / W, .85 / H, 4.3 / W, 3.6 / H])
    fs.clean(ax)
    for s, col, lab, ly, va in ((a, c_snodas, "SNODAS snow", 213.0, "center"), (b, c_hrrr, "HRRR snow", 36.0, "bottom")):
        t = [ms.utc(f) for f in s["files"]]
        x = [(v - t[0]).total_seconds() / 3600 for v in t]
        y = k_f(s["TSK"][:, WORST[0], WORST[1]])
        ax.plot(x, y, color=col, lw=2.2, marker="o", ms=5, mec="white", mew=.6)
        ax.text(2.1 if va == "center" else 2.95, ly, lab, color=col, fontproperties=mm.font(14.5), va=va,
                ha="left" if va == "center" else "right")
    ax.set_xlim(0, 3.0)
    ax.set_xticks([0, 1, 2, 3])
    ax.set_xticklabels(["5 pm", "6 pm", "7 pm", "8 pm"])
    ax.set_ylim(-10, 230)
    ax.set_yticks([50, 100, 150, 200])
    ax.set_ylabel("Skin temperature (°F)", fontproperties=mm.font(15.0), color=A.INK2)
    ax.grid(axis="y", color=fs.FAINT, lw=1.0)
    ax.set_axisbelow(True)
    for t in ax.get_xticklabels() + ax.get_yticklabels():
        t.set_fontproperties(mm.font(15.0))
    A.ftext(fig, .25, H - .3, "a", 17.0, "SemiBold", va="top")
    # (b) start snow water by height band
    bx = fig.add_axes([8.3 / W, .85 / H, 3.4 / W, 3.6 / H])
    fs.clean(bx)
    land = sa["LANDMASK"] > .5
    h = sa["HGT"]
    for k, (lo, hi) in enumerate(BANDS):
        m = land & (h >= lo) & (h < hi)
        for s, col, dy in ((a, c_snodas, .12), (b, c_hrrr, -.12)):
            v = float(s["SNOW"][0][m].mean())
            bx.plot([v], [-k + dy], marker="o", ms=9, color=col, mec="white", mew=.8, ls="none")
            if k == len(BANDS) - 1:                       # name the two series on the top band
                bx.text(v - 1.5 if col == c_snodas else v + 1.5, -k + dy, "SNODAS" if col == c_snodas else "HRRR",
                        color=col, fontproperties=mm.font(14.0), va="center", ha="right" if col == c_snodas else "left")
    bx.set_xlim(0, 52)
    bx.set_xticks([0, 10, 20, 30, 40, 50])
    bx.set_yticks([-k for k in range(len(BANDS))])
    bx.set_yticklabels(["below 2,400 m", "2,400–2,800", "2,800–3,200", "above 3,200"])
    bx.set_xlabel("Start snow water (mm)", fontproperties=mm.font(15.0), color=A.INK2)
    bx.grid(axis="x", color=fs.FAINT, lw=1.0)
    bx.set_axisbelow(True)
    for t in bx.get_xticklabels() + bx.get_yticklabels():
        t.set_fontproperties(mm.font(15.0))
    A.ftext(fig, 6.2, H - .3, "b", 17.0, "SemiBold", va="top")
    ms.OUT, ms.PREV = A.OUT, A.OUT / "previous"
    return ms.save(fig, "i_ruc_nosnow", rnd, strict, ms.DESK_DPI)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--fig", action="store_true")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--strict", action="store_true")
    o = ap.parse_args()
    main()
    if o.fig:
        print(fig(o.round, o.strict))
