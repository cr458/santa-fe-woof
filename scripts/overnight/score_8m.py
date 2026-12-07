"""Product test (docs/PRODUCT_8M_TEST.md): score physics B's lowest-level (about 8 m) air, moved to 2 m with a fixed
lapse rate, against the same stations, hours and method as analyse.py stations(), next to B's T2, MYJ's T2 and HRRR.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/overnight/score_8m.py [--fig] [--round N] [--strict]

Writes figures/overnight/product_8m.json. Reuses analyse.py's station lists, observations and helpers (imported, not
copied), so the T2 rows must reproduce numbers.json exactly; that is asserted.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import analyse as A  # noqa: E402

PRODUCTS = {  # name -> (run tag, field)
    "B T2": ("t1-bref", "t2"),
    "MYJ T2": ("t3-bmyj", "t2"),
    "B 8 m -> 2 m": ("t1-bref", "low"),
    "MYJ 8 m -> 2 m": ("t3-bmyj", "low"),     # reported, not part of the decision
    "HRRR 3 km": ("hrrr", "t2"),
}


def low_to_2m_f(tag, when):
    """Lowest-level air temperature (F) moved to 2 m above ground at 6.5 K/km, per cell."""
    i = A.frame(tag, when)
    lo = A.R()[tag]["d02"]["low"]
    z1 = lo["Z"][i, 0].astype(float) - A.hgt(tag)          # m above ground of the lowest mass level
    t = A.t_lowest(tag, when) + A.LAPSE * (z1 - 2.0)
    return A.k_f(t), z1


def model_at(product, x, y, z_st, when):
    tag, field = PRODUCTS[product]
    if field == "t2":
        return A.model_at(tag, x, y, z_st, when)
    f, _ = low_to_2m_f(tag, when)
    t = A.sample_pt(f, x, y)
    z = A.sample_pt(A.hgt(tag), x, y)
    return t + A.LAPSE * 1.8 * (z - z_st), z


def main():
    named = A.station_meta()
    cit, dropped = A.citizen_stations()
    for s in named:
        s["x"], s["y"] = A.ms.xy(s["lon"], s["lat"])
        s["obs"] = A.named_obs(s)
    rows = []
    for s in named + cit:
        r = dict(id=s["id"], name=s["name"], kind=s["kind"], scores={})
        for p in PRODUCTS:
            e, dz = [], []
            for h, (ov, _, _) in sorted(s["obs"].items()):
                mv, z = model_at(p, s["x"], s["y"], s["elev_m"], h)
                e.append(mv - ov)
                dz.append(z - s["elev_m"])
            r["scores"][p] = dict(bias=float(np.mean(e)), mae=float(np.mean(np.abs(e))), n=len(e),
                                  mae_ci=A.block_boot(np.abs(e)),
                                  over_cap=bool(max(abs(v) for v in dz) > A.CAP_M),
                                  seven_am_err=float(e[sorted(s["obs"]).index(A.SEVEN_AM)]) if A.SEVEN_AM in s["obs"] else None)
        rows.append(r)
    # the T2 rows must reproduce the 6 Dec scoreboard
    old = {r["id"]: r for r in json.loads((A.OUT / "numbers.json").read_text())["stations"]["rows"]}
    for r in rows:
        for p, tag in (("B T2", "t1-bref"), ("MYJ T2", "t3-bmyj"), ("HRRR 3 km", "hrrr")):
            assert abs(r["scores"][p]["mae"] - old[r["id"]]["scores"][tag]["mae"]) < 1e-9, (r["id"], p)
    cw = [r for r in rows if r["kind"] == "CWOP"]
    group = {}
    rng = np.random.default_rng(1)
    for p in PRODUCTS:
        ok = [r for r in cw if not r["scores"][p]["over_cap"]]
        b = np.array([r["scores"][p]["bias"] for r in ok])
        a = np.array([r["scores"][p]["mae"] for r in ok])
        bi = rng.integers(0, len(b), size=(4000, len(b)))
        group[p] = dict(bias=float(b.mean()), mae=float(a.mean()), n_stations=len(ok),
                        mae_ci=[float(np.percentile(a[bi].mean(1), q)) for q in (2.5, 97.5)])
    # paired difference, 8 m minus T2, per citizen station (bootstrap over stations)
    d = np.array([r["scores"]["B 8 m -> 2 m"]["mae"] - r["scores"]["B T2"]["mae"] for r in cw])
    bi = rng.integers(0, len(d), size=(4000, len(d)))
    paired = dict(mean=float(d.mean()), ci=[float(np.percentile(d[bi].mean(1), q)) for q in (2.5, 97.5)],
                  stations_worse=int((d > 0).sum()), n=len(d))
    # how far the 8 m air sits above T2 overnight, on the 333 m grid (land cells), and the lowest level's height
    when = A.night_times()
    diffs, z1s = [], []
    for h in when:
        f, z1 = low_to_2m_f("t1-bref", h)
        diffs.append(float(np.mean(f - A.t2f("t1-bref", h))))
        z1s.append(float(np.median(z1)))
    named_ids = {"KSAF", "922", "921", "SFWN5"}
    ks = {r["id"]: {p: round(v["mae"], 2) for p, v in r["scores"].items()} for r in rows if r["id"] in named_ids}
    dec_cit = group["B 8 m -> 2 m"]["mae"] - group["B T2"]["mae"]
    dec_ksaf = ks["KSAF"]["B 8 m -> 2 m"] - ks["KSAF"]["B T2"]
    out = dict(products={k: list(v) for k, v in PRODUCTS.items()}, citizen_group=group, paired_8m_minus_t2=paired,
               named_mae=ks, named_bias={r["id"]: {p: round(v["bias"], 2) for p, v in r["scores"].items()}
                                         for r in rows if r["id"] in named_ids},
               domain_mean_8m_minus_t2_f={h.strftime("%H"): round(v, 2) for h, v in zip(when, diffs)},
               lowest_level_agl_m_median=round(float(np.median(z1s)), 2),
               decision=dict(citizen_mae_change_f=round(dec_cit, 2), ksaf_mae_change_f=round(dec_ksaf, 2),
                             passes=bool(dec_cit <= 0.3 and dec_ksaf <= 0.5)),
               rows=rows, dropped=dropped)
    (A.OUT / "product_8m.json").write_text(json.dumps(out, indent=1, default=str) + "\n")
    print(json.dumps({k: out[k] for k in ("citizen_group", "paired_8m_minus_t2", "named_mae", "named_bias",
                                          "domain_mean_8m_minus_t2_f", "lowest_level_agl_m_median", "decision")},
                     indent=1))


COL = {"B T2": None, "MYJ T2": None, "B 8 m -> 2 m": None, "MYJ 8 m -> 2 m": None, "HRRR 3 km": "#8a877f"}
LABEL = {"B T2": "B, 2 m", "MYJ T2": "MYJ, 2 m", "B 8 m -> 2 m": "B, 8 m air", "MYJ 8 m -> 2 m": "MYJ, 8 m air",
         "HRRR 3 km": "HRRR 3 km"}


def fig_8m(out, rnd, strict):
    """MAE with 95 % intervals per product: citizen group (bootstrap over stations), KSAF and the two SNOTEL sites
    (3 h block bootstrap over hours). B in ink, MYJ in a viridis sample; 2 m filled, 8 m air hollow; HRRR grey."""
    plt, mm, fs = A.plt, A.mm, A.fs
    myj = A.colour("t3-bmyj")
    col = dict(COL, **{"B T2": A.INK, "B 8 m -> 2 m": A.INK, "MYJ T2": myj, "MYJ 8 m -> 2 m": myj})
    rows = {r["id"]: r for r in out["rows"]}
    groups = [("CWOP", "Citizen stations"), ("KSAF", "Santa Fe airport"), ("922", "Santa Fe SNOTEL"),
              ("921", "Elk Cabin SNOTEL")]
    prods = list(PRODUCTS)
    W, step, ggap = A.W, .2, .42
    gh = step * (len(prods) - 1)
    top, bot = .95, .75
    H = top + len(groups) * gh + (len(groups) - 1) * ggap + bot
    fig = plt.figure(figsize=(W, H), dpi=A.ms.DESK_DPI)
    lx, pw = 3.1, 7.9
    ax = fig.add_axes([lx / W, bot / H, pw / W, (H - top - bot) / H])
    fs.clean(ax)
    ax.set_ylim(-(len(groups) - 1) * (gh + ggap) - gh - .1, .1)
    hi = 0.0
    for g, (gid, gname) in enumerate(groups):
        yb = -g * (gh + ggap)
        for k, p in enumerate(prods):
            y = yb - k * step
            sc = out["citizen_group"][p] if gid == "CWOP" else rows[gid]["scores"][p]
            v, ci = sc["mae"], sc["mae_ci"]
            hi = max(hi, ci[1])
            ax.plot(ci, [y, y], color=col[p], lw=1.6, alpha=.9, solid_capstyle="butt", zorder=2)
            hollow = "8 m" in p
            ax.plot([v], [y], marker="D" if p.startswith("HRRR") else "o", ms=8.5, color=col[p],
                    mfc="white" if hollow else col[p], mec=col[p] if hollow else "white", mew=1.8 if hollow else .8,
                    ls="none", zorder=3)
        yc = bot + (H - top - bot) * (yb - gh / 2 - ax.get_ylim()[0]) / np.ptp(ax.get_ylim())
        A.ftext(fig, lx - .2, yc, gname, 15.5, "Regular", ha="right", va="center")
        if gid == "CWOP":
            A.ftext(fig, lx - .2, yc - .3, f"{out['citizen_group']['B T2']['n_stations']} stations", 13.5, "Regular",
                    color=A.INK2, ha="right", va="center")
    ax.set_xlim(0, hi + .4)
    ax.set_xticks(np.arange(0, hi + .01, 1))
    ax.set_yticks([])
    ax.grid(axis="x", color=fs.FAINT, lw=1.0)
    ax.set_axisbelow(True)
    ax.set_xlabel("Mean absolute error, 7 pm to 8 am (°F)", fontproperties=mm.font(15.0), color=A.INK2)
    for t in ax.get_xticklabels():
        t.set_fontproperties(mm.font(15.0))
    # legend row: one marker per product
    x = .35
    for p in prods:
        hollow = "8 m" in p
        lax = fig.add_axes([x / W, (H - .5) / H, .2 / W, .2 / H])
        lax.axis("off")
        lax.plot([.5], [.5], marker="D" if p.startswith("HRRR") else "o", ms=8.5, color=col[p],
                 mfc="white" if hollow else col[p], mec=col[p] if hollow else "white", mew=1.8 if hollow else .8)
        lax.set_xlim(0, 1)
        lax.set_ylim(0, 1)
        t = A.ftext(fig, x + .25, H - .4, LABEL[p], 15.0, "Regular", ha="left", va="center")
        fig.canvas.draw()
        x += .25 + t.get_window_extent().width / fig.dpi + .38
    A.ms.OUT, A.ms.PREV = A.OUT, A.OUT / "previous"
    return A.ms.save(fig, "h_product_8m", rnd, strict, A.ms.DESK_DPI)


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--fig", action="store_true")
    ap.add_argument("--round", type=int, default=1)
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    main()
    if a.fig:
        A.fs.configure(18)
        print(fig_8m(json.loads((A.OUT / "product_8m.json").read_text()), a.round, a.strict))
