#!/usr/bin/env python3
"""Stage A2 figures (house figure and cartography rules; figstyle.py; map helpers from scripts/forecast_maps).

    MPLBACKEND=Agg /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/stage_a2/figures.py --round N

  figures/stage_a2/heldout_mae.png     2 m temperature MAE at each station when it is held out: raw NBM (A), pooled
                                       model without terrain (B), pooled model with terrain (C); 95% block-bootstrap bars
  figures/stage_a2/correction_map.png  EXPLORATORY: what model C (fitted on all stations) adds to NBM at 13 UTC on the
                                       dawn picked by the rule in fetch_map_day.py
Every number is read from results/stage_a2/scores.csv, data/stage_a2/*.json/npz at render time.
"""
import argparse, datetime as dt, json, pathlib, shutil, sys
import numpy as np, pandas as pd
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, "/home/christopherren/aeromancy_p1b_figures_20261020")
sys.path.insert(0, str(ROOT / "scripts/forecast_maps"))
import figstyle as fs  # noqa: E402
import matplotlib  # noqa: E402
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

OUT = ROOT / "figures/stage_a2"
PREV = OUT / "previous"
COL = {"A": fs.INK2, "B": "#26ad81", "C": "#463480"}
NAME = {"A": "raw NBM", "B": "pooled, no terrain", "C": "pooled, terrain"}
KEYTXT = {"A": "raw NBM", "B": "one shared correction, no terrain", "C": "one shared correction, with terrain"}

def keep_previous(stem, rnd):
    PREV.mkdir(parents=True, exist_ok=True)
    p = OUT / f"{stem}.png"
    if p.exists():
        shutil.copy(p, PREV / f"{stem}_r{rnd - 1}.png")

def label(sid, meta):
    s = meta[sid]; ft = s["elev_m"] / 0.3048
    if s["kind"] == "asos":
        return f"{s['short']} airport · {ft:,.0f} ft"
    if sid == "SNOTEL 922":
        return f"Santa Fe, by the ski area · {ft:,.0f} ft"
    return f"{s['short']} · {ft:,.0f} ft"

def fig_heldout():
    sc = pd.read_csv(ROOT / "results/stage_a2/scores.csv")
    meta = {s["id"]: s for s in json.load(open(ROOT / "data/stage_a/stations_meta.json"))}
    t = sc[(sc.kind == "mae") & sc.group.isin(list(meta))]
    order = []
    for kind in ("asos", "snotel"):
        ids = [i for i in meta if meta[i]["kind"] == kind]
        a = t[t.name == NAME["A"]].set_index("group").value
        order += sorted(ids, key=lambda i: a[i])
    n = len(order)
    fig = fs.new_fig(10.4)
    ax = fig.add_axes([0.36, 0.09, 0.60, 0.815])
    fs.clean(ax)
    y = {sid: (n - 1 - k) + (0.0 if meta[sid]["kind"] == "snotel" else 1.1) for k, sid in enumerate(order)}
    off = {"A": 0.22, "B": 0.0, "C": -0.22}
    for m in ("A", "B", "C"):
        r = t[t.name == NAME[m]].set_index("group")
        for sid in order:
            yy = y[sid] + off[m]
            ax.plot([r.lo[sid], r.hi[sid]], [yy, yy], color=COL[m], lw=2.2, solid_capstyle="butt", zorder=2)
            ax.plot(r.value[sid], yy, "o", ms=9, color=COL[m], zorder=3)
    ax.set_yticks([y[s] for s in order]); ax.set_yticklabels([label(s, meta) for s in order])
    xmax = float(np.ceil(t.hi.max()))
    ax.set_xlim(0, xmax + 0.05); ax.set_xticks(np.arange(0, xmax + 0.01, 1))
    ax.set_ylim(-0.7, max(y.values()) + 1.5)
    for xv in np.arange(1, xmax, 1):
        ax.axvline(xv, color=fs.FAINT, lw=1, zorder=0)
    ax.set_xlabel("mean absolute error of 2 m temperature (°F), station held out")
    top_air = max(y[s] for s in order if meta[s]["kind"] == "asos"); top_sn = max(y[s] for s in order if meta[s]["kind"] == "snotel")
    ax.text(-0.02, top_air + 0.62, "Airports", transform=ax.get_yaxis_transform(), ha="right", va="bottom", fontsize=fs.BASE, weight="semibold")
    ax.text(-0.02, top_sn + 0.62, "SNOTEL mountain sites", transform=ax.get_yaxis_transform(), ha="right", va="bottom", fontsize=fs.BASE, weight="semibold")
    kx = [0.03, 0.175, 0.53]
    for m, x0 in zip(("A", "B", "C"), kx):
        fig.text(x0, 0.955, "●", color=COL[m], fontsize=fs.BASE, va="center")
        fig.text(x0 + 0.024, 0.955, KEYTXT[m], color=fs.INK, fontsize=fs.BASE * .9, va="center")
    return fig

def correction_on_render_grid():
    import make_maps as mm
    import plot_domain as pdm
    from scipy.interpolate import griddata
    from scipy.ndimage import map_coordinates
    from pyproj import Proj
    sys.path.insert(0, str(ROOT / "scripts/stage_a2"))
    from model import solar_elevation
    coef = json.load(open(ROOT / "data/stage_a2/coef_C_all.json"))
    md = np.load(ROOT / "data/stage_a2/map_day.npz")
    valid = str(md["valid"])
    lon, lat = pdm.PROJ(mm.RXX * 1e3, mm.RYY * 1e3, inverse=True)
    # terrain predictors at every render point, from the same 125 m fields as the stations
    dem = np.load(ROOT / "data/stage_a2/dem125.npz")
    P = Proj(proj="lcc", lat_1=float(dem["lat0"]), lat_2=float(dem["lat0"]), lat_0=float(dem["lat0"]), lon_0=float(dem["lon0"]), ellps="WGS84")
    px, py = P(lon, lat)
    rc = [((py - dem["ys"][0]) / float(dem["dx"])).ravel(), ((px - dem["xs"][0]) / float(dem["dx"])).ravel()]
    z = map_coordinates(dem["z"], rc, order=1).reshape(lon.shape)
    foot = map_coordinates(dem["m_foot"], rc, order=1).reshape(lon.shape)
    tpim = map_coordinates(dem["m_tpi"], rc, order=1).reshape(lon.shape)
    def onto(name):
        v = md[name].astype(float); la = md[name + "_lat"].astype(float); lo = md[name + "_lon"].astype(float)
        out = griddata(np.c_[lo.ravel(), la.ravel()], v.ravel(), (lon, lat), method="linear")
        assert np.isfinite(out).all(), name
        return out
    nbm_t = onto("nbm_t2") * 9 / 5 - 459.67; hrrr_t = onto("hrrr_t2") * 9 / 5 - 459.67; nbm_ws = onto("nbm_ws")
    t = pd.Series(pd.to_datetime([valid] * lon.size))
    sun = solar_elevation(lat.ravel(), lon.ravel(), t).reshape(lon.shape)
    hour_utc = pd.Timestamp(valid).hour; loc_h = (hour_utc - 7) % 24
    x = {"x1": hrrr_t - nbm_t, "x2": (z - foot) / 100.0, "x3": (z - tpim) / 100.0}
    x["x4"] = ((sun < 0) & (nbm_ws < 2.5)).astype(float) * x["x3"]
    x["x5"] = np.full(lon.shape, np.sin(2 * np.pi * loc_h / 24)); x["x6"] = np.full(lon.shape, np.cos(2 * np.pi * loc_h / 24))
    corr = coef["intercept"]["value"] + sum(coef[k]["value"] * x[k] for k in ("x1", "x2", "x3", "x4", "x5", "x6"))
    info = dict(valid=valid, night_frac=float((sun < 0).mean()), calm_frac=float((nbm_ws < 2.5).mean()),
                corr_p1_p99=[float(v) for v in np.percentile(corr, [1, 99])], nbm_mean_F=float(nbm_t.mean()))
    return corr, info

def fig_map():
    import make_maps as mm
    corr, info = correction_on_render_grid()
    lim = float(np.ceil(np.percentile(np.abs(corr), 99)))
    step = 1.0 if lim <= 4 else 2.0
    lim = float(np.ceil(lim / step) * step)
    b = list(np.arange(-lim, lim + 1e-9, step))
    vt = pd.Timestamp(info["valid"]) - pd.Timedelta(hours=7)
    when = f"{vt.hour % 12 or 12} am MST, {vt.strftime('%a')} {vt.day} {vt.strftime('%b %Y')}"
    spec = dict(kind="div", bounds=b, ticks=b, fmt=lambda v: f"{v:+g}".replace("-", "−") if v else "0", units="°F",
                cond=f"°F the shared correction (terrain model) adds to NBM, {when}", label="Correction to NBM",
                iso=[v for v in b if v != 0], ink=0, saturate=(bool((corr > lim).any()), bool((corr < -lim).any())), lim=lim)
    fig, dpi, missed = mm.figure("showpiece", "diff", spec, corr, phone=False)
    return fig, dpi, missed, info

def save_map(fig, dpi, rnd):
    from PIL import Image
    stem = "correction_map"
    keep_previous(stem, rnd)
    qa = fs.text_gate(fig)
    png = OUT / f"{stem}.png"
    fig.savefig(png, dpi=dpi, facecolor="white"); plt.close(fig)
    with Image.open(png) as im:
        rgb = np.asarray(im.convert("RGB"))
    rows = np.where((rgb < 250).any(axis=2).any(axis=1))[0]
    pad = int(.08 * dpi)
    rgb = rgb[max(rows[0] - pad, 0):min(rows[-1] + pad + 1, rgb.shape[0])]
    Image.fromarray(rgb).save(png)
    assert rgb.shape[1] == 2400, rgb.shape
    qa["saved_px"] = [int(rgb.shape[1]), int(rgb.shape[0])]
    return qa

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--round", type=int, default=1); ap.add_argument("--only", default="")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    if a.only in ("", "heldout"):
        fs.configure()
        keep_previous("heldout_mae", a.round)
        f = fig_heldout(); print("heldout_mae", fs.save(f, "heldout_mae", OUT))
    if a.only in ("", "map"):
        fig, dpi, missed, info = fig_map()
        qa = save_map(fig, dpi, a.round)
        info.update(qa=qa, missed_labels=missed)
        json.dump(info, open(OUT / "correction_map_qa.json", "w"), indent=1)
        print("correction_map", json.dumps(info))
