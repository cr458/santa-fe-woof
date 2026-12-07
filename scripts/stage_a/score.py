#!/usr/bin/env python3
"""Stage A scoring under the frozen protocol (docs/STAGE_A_RESULTS.md).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/stage_a/score.py

Inputs: data/stage_a/model_points_{hrrr,nbm}.csv (extract_models.py), data/stage_a/obs_hourly.csv (fetch_obs.py).
Outputs: data/stage_a/points.parquet (matched table with the cross-validated adjusted forecasts),
results/stage_a/scores.csv (every score, with bootstrap intervals), results/stage_a/summary.json.

- Temperature in F; wind in mph. Bilinear interpolation is primary (nearest-point values are kept for reference).
- Common sample per variable: hours where obs, HRRR and NBM all exist.
- Adjustments (temperature): per station and lead block, OLS of obs on
  (i) 1, HRRR, sin, cos(hour of day); (ii) 1, NBM, sin, cos; (iii) 1, HRRR, NBM, sin, cos.
  Leave-one-week-out: week = (init date - 1 Dec 2025) // 7 (13 weeks; the last has 6 days). A held-out week is
  predicted by a model fitted on the other 12.
- Paired MAE differences: moving-block bootstrap over init days, 7-day blocks, 2,000 resamples, same days for every
  station (keeps the spatial correlation), 95% percentile interval. Difference = MAE(reference) - MAE(candidate), so
  positive means the candidate is better.
"""
import json, pathlib
import numpy as np, pandas as pd

ROOT = pathlib.Path(__file__).resolve().parents[2]
D = ROOT / "data/stage_a"; R = ROOT / "results/stage_a"; R.mkdir(parents=True, exist_ok=True)
K2F = lambda k: (k - 273.15) * 9 / 5 + 32
MS2MPH = 2.236936
BLOCKS = {"1-6 h": range(1, 7), "7-12 h": range(7, 13), "13-18 h": range(13, 19), "19-24 h": range(19, 25)}
rng = np.random.default_rng(20261206)

def load():
    h = pd.read_csv(D / "model_points_hrrr.csv"); n = pd.read_csv(D / "model_points_nbm.csv")
    for x in (h, n):
        assert not x.duplicated(["init", "lead", "station"]).any()
    h = h.rename(columns={"t2_K": "hrrr_t2", "t2_K_near": "hrrr_t2_near", "wspd_ms": "hrrr_ws", "wspd_ms_near": "hrrr_ws_near"}).drop(columns="model")
    n = n.rename(columns={"t2_K": "nbm_t2", "t2_K_near": "nbm_t2_near", "wspd_ms": "nbm_ws", "wspd_ms_near": "nbm_ws_near"}).drop(columns="model")
    m = h.merge(n, on=["init", "lead", "valid", "station"], how="outer")
    for c in ("hrrr_t2", "hrrr_t2_near", "nbm_t2", "nbm_t2_near"): m[c] = K2F(m[c])
    for c in ("hrrr_ws", "hrrr_ws_near", "nbm_ws", "nbm_ws_near"): m[c] = m[c] * MS2MPH
    o = pd.read_csv(D / "obs_hourly.csv")
    ot = o[o["var"] == "tmpf"][["station", "valid", "value"]].rename(columns={"value": "obs_t2"})
    ow = o[o["var"] == "wspd_mph"][["station", "valid", "value"]].rename(columns={"value": "obs_ws"})
    m = m.merge(ot, on=["station", "valid"], how="left").merge(ow, on=["station", "valid"], how="left")
    m["kind"] = np.where(m["station"].str.startswith("K"), "airport", "SNOTEL")
    m["day"] = (pd.to_datetime(m["init"].str[:10]) - pd.Timestamp("2025-12-01")).dt.days
    m["week"] = m["day"] // 7
    m["hour"] = pd.to_datetime(m["valid"]).dt.hour
    m["block"] = pd.cut(m["lead"], [0, 6, 12, 18, 24], labels=list(BLOCKS))
    return m

def cv_adjust(m):
    t = m.dropna(subset=["obs_t2", "hrrr_t2", "nbm_t2"]).copy()
    ang = 2 * np.pi * t["hour"] / 24
    t["s"], t["c"] = np.sin(ang), np.cos(ang)
    specs = {"adj_hrrr": ["hrrr_t2"], "adj_nbm": ["nbm_t2"], "adj_both": ["hrrr_t2", "nbm_t2"]}
    for name in specs: t[name] = np.nan
    for (st, bl), g in t.groupby(["station", "block"], observed=True):
        for name, cols in specs.items():
            X = np.column_stack([np.ones(len(g)), *[g[c] for c in cols], g["s"], g["c"]]); y = g["obs_t2"].to_numpy()
            pred = np.full(len(g), np.nan)
            for wk in np.unique(g["week"]):
                te = (g["week"] == wk).to_numpy(); tr = ~te
                beta, *_ = np.linalg.lstsq(X[tr], y[tr], rcond=None)
                pred[te] = X[te] @ beta
            t.loc[g.index, name] = pred
    assert t[list(specs)].notna().all().all()
    return t

def mae_by_day(err, day, ndays=90):
    s = np.bincount(day, weights=np.abs(err), minlength=ndays); c = np.bincount(day, minlength=ndays)
    return s, c

def boot_diff(ref_err, cand_err, day, nboot=2000, L=7, ndays=90):
    sr, c = mae_by_day(ref_err, day, ndays); sc, _ = mae_by_day(cand_err, day, ndays)
    point = sr.sum() / c.sum() - sc.sum() / c.sum()
    nb = int(np.ceil(ndays / L)); out = np.empty(nboot)
    starts = rng.integers(0, ndays - L + 1, size=(nboot, nb))
    for b in range(nboot):
        idx = (starts[b][:, None] + np.arange(L)[None, :]).ravel()[:ndays]
        cc = c[idx].sum()
        out[b] = sr[idx].sum() / cc - sc[idx].sum() / cc
    return point, np.percentile(out, 2.5), np.percentile(out, 97.5)

def boot_mae(err, day, nboot=2000, L=7, ndays=90):
    s, c = mae_by_day(err, day, ndays)
    nb = int(np.ceil(ndays / L)); starts = rng.integers(0, ndays - L + 1, size=(nboot, nb)); out = np.empty(nboot)
    for b in range(nboot):
        idx = (starts[b][:, None] + np.arange(L)[None, :]).ravel()[:ndays]
        out[b] = s[idx].sum() / c[idx].sum()
    return s.sum() / c.sum(), np.percentile(out, 2.5), np.percentile(out, 97.5)

def main():
    m = load()
    t = cv_adjust(m)
    m.to_parquet(D / "points_raw.parquet", index=False)
    t.to_parquet(D / "points.parquet", index=False)
    rows = []
    groups = [("overall", t)] + [(f"kind={k}", g) for k, g in t.groupby("kind")] + \
             [(f"block={k}", g) for k, g in t.groupby("block", observed=True)] + \
             [(f"station={k}", g) for k, g in t.groupby("station")] + \
             [(f"kind={k}|block={b}", g) for (k, b), g in t.groupby(["kind", "block"], observed=True)]
    fc = {"raw HRRR": "hrrr_t2", "raw NBM": "nbm_t2", "adjusted HRRR (i)": "adj_hrrr", "adjusted NBM (ii)": "adj_nbm",
          "adjusted HRRR+NBM (iii)": "adj_both"}
    comps = [("PRIMARY", "raw NBM", "adjusted HRRR+NBM (iii)"), ("secondary", "raw NBM", "raw HRRR"),
             ("secondary", "raw NBM", "adjusted HRRR (i)"), ("secondary", "raw NBM", "adjusted NBM (ii)")]
    for gname, g in groups:
        day = g["day"].to_numpy()
        for label, col in fc.items():
            e = (g[col] - g["obs_t2"]).to_numpy()
            mae, lo, hi = boot_mae(e, day)
            rows.append(dict(variable="t2_F", group=gname, kind="score", name=label, mae=mae, mae_lo=lo, mae_hi=hi,
                             bias=float(np.mean(e)), n=len(e), days=int(len(np.unique(day)))))
        for tag, ref, cand in comps:
            d, lo, hi = boot_diff((g[fc[ref]] - g["obs_t2"]).to_numpy(), (g[fc[cand]] - g["obs_t2"]).to_numpy(), day)
            mref = np.mean(np.abs(g[fc[ref]] - g["obs_t2"]))
            rows.append(dict(variable="t2_F", group=gname, kind=f"diff {tag}", name=f"{ref} minus {cand}", diff=d, diff_lo=lo,
                             diff_hi=hi, pct=100 * d / mref, n=len(g), days=int(len(np.unique(day)))))
    # wind, secondary, raw only, airports
    w = m[m["kind"] == "airport"].dropna(subset=["obs_ws", "hrrr_ws", "nbm_ws"])
    for gname, g in [("overall airports", w)] + [(f"station={k}", gg) for k, gg in w.groupby("station")]:
        day = g["day"].to_numpy()
        for label, col in (("raw HRRR", "hrrr_ws"), ("raw NBM", "nbm_ws")):
            e = (g[col] - g["obs_ws"]).to_numpy(); mae, lo, hi = boot_mae(e, day)
            rows.append(dict(variable="wspd_mph", group=gname, kind="score", name=label, mae=mae, mae_lo=lo, mae_hi=hi,
                             bias=float(np.mean(e)), n=len(e), days=int(len(np.unique(day)))))
        d, lo, hi = boot_diff((g["nbm_ws"] - g["obs_ws"]).to_numpy(), (g["hrrr_ws"] - g["obs_ws"]).to_numpy(), day)
        rows.append(dict(variable="wspd_mph", group=gname, kind="diff secondary", name="raw NBM minus raw HRRR", diff=d,
                         diff_lo=lo, diff_hi=hi, n=len(g), days=int(len(np.unique(day)))))
    sc = pd.DataFrame(rows); sc.to_csv(R / "scores.csv", index=False)
    # counts
    cnt = {"model_rows": int(len(m)), "rows_with_all_three_t2": int(len(t)),
           "per_station_t2": t.groupby("station").size().to_dict(),
           "per_station_missing_t2": (m.groupby("station").size() - t.groupby("station").size()).fillna(0).astype(int).to_dict(),
           "wind_rows_airports": int(len(w)), "init_days": int(t["day"].nunique())}
    hg = json.load(open(D / "hrrr_hgt.json"))
    from stations import stations as _st  # noqa
    json.dump({"counts": cnt}, open(R / "summary.json", "w"), indent=1, default=str)
    pd.set_option("display.width", 200)
    print(json.dumps(cnt, indent=1, default=str))
    print(sc[sc.kind.str.startswith("diff") & sc.group.isin(["overall", "kind=airport", "kind=SNOTEL"])][["variable", "group", "name", "diff", "diff_lo", "diff_hi", "pct"]].to_string())
    print(sc[(sc.kind == "score") & sc.group.isin(["overall", "kind=airport", "kind=SNOTEL", "overall airports"])][["variable", "group", "name", "mae", "mae_lo", "mae_hi", "bias", "n"]].to_string())

if __name__ == "__main__":
    import sys; sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
    main()
