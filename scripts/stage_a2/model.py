#!/usr/bin/env python3
"""Stage A2: one pooled terrain-aware correction of NBM 2 m temperature, scored only at held-out stations.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/stage_a2/model.py

Frozen protocol (docs/STAGE_A2_RESULTS.md). Inputs: data/stage_a/points.parquet (Stage A's matched points: 12Z,
2025-12-01..2026-02-28, leads 1-24, 12 stations, Stage A QC) and data/stage_a2/station_terrain.json (terrain.py).
Target  y = obs - raw NBM (F).  Model C (OLS, intercept + 6 predictors):
  x1 HRRR - NBM (F); x2 dz_nbm (station elevation - mean DEM within 1.25 km, per 100 m); x3 TPI (station elevation
  - mean DEM within 2.5 km, per 100 m); x4 night_and_calm * TPI (per 100 m; night = sun below the horizon at the
  station, calm = NBM 10 m wind < 2.5 m/s); x5, x6 sin, cos(2 pi local hour / 24), local = UTC - 7.
Model B: intercept + x1, x5, x6. A: raw NBM. Stage A model (iii) (per station, leave-one-week-out) is the
at-station reference only.
Cross-validation: every prediction for station s in week w comes from a model fitted without s's cluster and
without week w. Clusters: stations closer than 10 km are joined (single linkage).
Uncertainty: moving-block bootstrap over days (7-day blocks, 2,000 resamples, seed 20261206), 95% intervals.
Outputs: results/stage_a2/scores.csv, results/stage_a2/summary.json, data/stage_a2/predictions.parquet,
data/stage_a2/coef_C_all.json (the model fitted on all stations, for the exploratory map).
"""
import json, math, pathlib
import numpy as np
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUT_R = ROOT / "results/stage_a2"; OUT_D = ROOT / "data/stage_a2"
CALM_MPH = 2.5 * 2.236936
VALLEY = ["KAXX", "SNOTEL 921", "SNOTEL 1083"]
NBOOT, BLOCK, SEED = 2000, 7, 20261206
FEATS_C = ["x1", "x2", "x3", "x4", "x5", "x6"]
FEATS_B = ["x1", "x5", "x6"]

def solar_elevation(lat, lon, t_utc):
    """NOAA solar position (low-precision) in degrees."""
    t = pd.to_datetime(t_utc)
    doy = t.dt.dayofyear.to_numpy(); hr = (t.dt.hour + t.dt.minute / 60).to_numpy()
    g = 2 * np.pi / 365 * (doy - 1 + (hr - 12) / 24)
    eqt = 229.18 * (0.000075 + 0.001868 * np.cos(g) - 0.032077 * np.sin(g) - 0.014615 * np.cos(2 * g) - 0.040849 * np.sin(2 * g))
    decl = (0.006918 - 0.399912 * np.cos(g) + 0.070257 * np.sin(g) - 0.006758 * np.cos(2 * g) + 0.000907 * np.sin(2 * g)
            - 0.002697 * np.cos(3 * g) + 0.00148 * np.sin(3 * g))
    tst = hr * 60 + eqt + 4 * lon
    ha = np.deg2rad(tst / 4 - 180)
    la = np.deg2rad(lat)
    cz = np.sin(la) * np.sin(decl) + np.cos(la) * np.cos(decl) * np.cos(ha)
    return 90 - np.rad2deg(np.arccos(np.clip(cz, -1, 1)))

def clusters(terr):
    ids = list(terr); n = len(ids); parent = list(range(n))
    def find(i):
        while parent[i] != i: i = parent[i]
        return i
    for i in range(n):
        for j in range(i + 1, n):
            a, b = terr[ids[i]], terr[ids[j]]
            d = 6371 * math.hypot(math.radians(a["lat"] - b["lat"]), math.radians(a["lon"] - b["lon"]) * math.cos(math.radians(a["lat"])))
            if d < 10: parent[find(j)] = find(i)
    groups = {}
    for i in range(n): groups.setdefault(find(i), []).append(ids[i])
    return {sid: k for k, g in enumerate(sorted(groups.values())) for sid in g}, sorted(groups.values())

def design(d, feats):
    return np.column_stack([np.ones(len(d))] + [d[f].to_numpy() for f in feats])

def main():
    OUT_R.mkdir(parents=True, exist_ok=True)
    d = pd.read_parquet(ROOT / "data/stage_a/points.parquet")
    terr = json.load(open(OUT_D / "station_terrain.json"))
    d = d.dropna(subset=["obs_t2", "nbm_t2", "hrrr_t2", "nbm_ws"]).reset_index(drop=True)
    lat = d.station.map(lambda s: terr[s]["lat"]).to_numpy(); lon = d.station.map(lambda s: terr[s]["lon"]).to_numpy()
    d["sun_elev"] = solar_elevation(lat, lon, d.valid)
    d["night"] = d.sun_elev < 0; d["calm"] = d.nbm_ws < CALM_MPH
    loc_h = (d.hour - 7) % 24
    d["x1"] = d.hrrr_t2 - d.nbm_t2
    d["x2"] = d.station.map(lambda s: terr[s]["dz_nbm"]) / 100.0
    d["x3"] = d.station.map(lambda s: terr[s]["tpi"]) / 100.0
    d["x4"] = (d.night & d.calm).astype(float) * d.x3
    d["x5"] = np.sin(2 * np.pi * loc_h / 24); d["x6"] = np.cos(2 * np.pi * loc_h / 24)
    d["y"] = d.obs_t2 - d.nbm_t2
    cl, groups = clusters(terr)
    d["cluster"] = d.station.map(cl)
    # ---- cross-validation: leave one cluster AND one week out
    pred = {"B": np.full(len(d), np.nan), "C": np.full(len(d), np.nan)}
    for k in sorted(d.cluster.unique()):
        for w in sorted(d.week.unique()):
            te = ((d.cluster == k) & (d.week == w)).to_numpy()
            if not te.any(): continue
            tr = ((d.cluster != k) & (d.week != w)).to_numpy()
            for name, f in (("B", FEATS_B), ("C", FEATS_C)):
                beta, *_ = np.linalg.lstsq(design(d[tr], f), d.y[tr].to_numpy(), rcond=None)
                pred[name][te] = d.nbm_t2[te].to_numpy() + design(d[te], f) @ beta
    d["pB"], d["pC"] = pred["B"], pred["C"]
    assert np.isfinite(d.pB).all() and np.isfinite(d.pC).all()
    d["eA"] = (d.obs_t2 - d.nbm_t2).abs(); d["eB"] = (d.obs_t2 - d.pB).abs(); d["eC"] = (d.obs_t2 - d.pC).abs()
    d["eS"] = (d.obs_t2 - d.adj_both).abs()      # Stage A per-station model (iii), at-station reference only
    d.to_parquet(OUT_D / "predictions.parquet")
    # ---- moving-block bootstrap over days
    rng = np.random.default_rng(SEED)
    ndays = int(d.day.max()) + 1
    starts = rng.integers(0, ndays - BLOCK + 1, size=(NBOOT, math.ceil(ndays / BLOCK)))
    mult = np.zeros((NBOOT, ndays))
    for b in range(NBOOT):
        days = (starts[b][:, None] + np.arange(BLOCK)[None, :]).ravel()[:ndays]
        np.add.at(mult[b], days, 1)
    def per_day(sub, col):
        s = np.zeros(ndays); c = np.zeros(ndays)
        np.add.at(s, sub.day.to_numpy(), sub[col].to_numpy()); np.add.at(c, sub.day.to_numpy(), 1)
        return s, c
    meta = {s: terr[s] for s in terr}
    grp = {"all stations": d, "airports": d[d.kind == "airport"], "SNOTEL": d[d.kind != "airport"],
           "valley sites": d[d.station.isin(VALLEY)], "other sites": d[~d.station.isin(VALLEY)]}
    for s in sorted(d.station.unique()): grp[s] = d[d.station == s]
    rows = []
    for g, sub in grp.items():
        sums = {}
        for m in ("A", "B", "C", "S"):
            sums[m] = per_day(sub, "e" + m)
        cnt = sums["A"][1]
        mae = {m: sums[m][0].sum() / cnt.sum() for m in sums}
        boot = {m: (mult @ sums[m][0]) / (mult @ cnt) for m in sums}
        for m, label in (("A", "raw NBM"), ("B", "pooled, no terrain"), ("C", "pooled, terrain"), ("S", "per-station (Stage A iii)")):
            lo, hi = np.percentile(boot[m], [2.5, 97.5])
            rows.append(dict(group=g, kind="mae", name=label, value=mae[m], lo=lo, hi=hi, n=int(cnt.sum())))
        for a, b, label in (("A", "C", "C vs A: raw NBM MAE minus C MAE"), ("A", "B", "B vs A"), ("B", "C", "C vs B: B MAE minus C MAE"),
                            ("A", "S", "per-station vs A (at-station reference)")):
            diff = boot[a] - boot[b]; lo, hi = np.percentile(diff, [2.5, 97.5])
            rows.append(dict(group=g, kind="diff", name=label, value=mae[a] - mae[b], lo=lo, hi=hi, n=int(cnt.sum())))
    # ---- coefficients of B and C fitted on all data, day-block bootstrap intervals (weighted refits)
    coef = {}
    for name, f in (("B", FEATS_B), ("C", FEATS_C)):
        X = design(d, f); y = d.y.to_numpy(); day = d.day.to_numpy()
        XtX = np.zeros((ndays, X.shape[1], X.shape[1])); Xty = np.zeros((ndays, X.shape[1]))
        for k in range(ndays):
            m = day == k; XtX[k] = X[m].T @ X[m]; Xty[k] = X[m].T @ y[m]
        beta = np.linalg.solve(XtX.sum(0), Xty.sum(0))
        bb = np.array([np.linalg.solve(np.tensordot(mult[b], XtX, 1), mult[b] @ Xty) for b in range(NBOOT)])
        lo, hi = np.percentile(bb, [2.5, 97.5], axis=0)
        names = ["intercept"] + f
        coef[name] = {n: dict(value=float(beta[i]), lo=float(lo[i]), hi=float(hi[i])) for i, n in enumerate(names)}
        for i, n in enumerate(names):
            rows.append(dict(group="all stations (fit on all)", kind=f"coef {name}", name=n, value=beta[i], lo=lo[i], hi=hi[i], n=len(d)))
    json.dump(coef["C"], open(OUT_D / "coef_C_all.json", "w"), indent=1)
    sc = pd.DataFrame(rows); sc.to_csv(OUT_R / "scores.csv", index=False)
    summary = dict(n=len(d), stations=sorted(d.station.unique()), clusters=groups,
                   night_frac=float(d.night.mean()), calm_frac=float(d.calm.mean()), night_calm_frac=float((d.night & d.calm).mean()),
                   night_calm_frac_by_station={s: float((g.night & g.calm).mean()) for s, g in d.groupby("station")},
                   terrain={s: dict(dz_nbm=terr[s]["dz_nbm"], tpi=terr[s]["tpi"]) for s in terr}, coef=coef)
    json.dump(summary, open(OUT_R / "summary.json", "w"), indent=1)
    pd.set_option("display.width", 200)
    print("clusters:", groups)
    print("n", len(d), "night", round(d.night.mean(), 3), "calm", round(d.calm.mean(), 3), "night&calm", round((d.night & d.calm).mean(), 3))
    print(sc[sc.kind == "diff"].to_string(index=False, float_format=lambda v: f"{v:.3f}"))
    print(sc[sc.kind.str.startswith("coef")].to_string(index=False, float_format=lambda v: f"{v:.3f}"))

if __name__ == "__main__":
    main()
