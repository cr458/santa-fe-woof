#!/usr/bin/env python3
"""The Scores section's numbers: AGY's season scores -> web/v2/data/scores.json (small; the page reads it below the fold).

  python scripts/build_scores.py [--pairs PAIRS_JSONL] [SEASON_DIR ...]
      (default: data/verify_30d_noahmp; needs numpy, as ops/ does)

Each SEASON_DIR holds score_<season>.json (sfwx.season_score/v1, ops/verify_score.py), pairs.jsonl (the Tier 1
station pairs: station names, heights and grids, and snow depth by lead) and, if there, scoreboard.json (its
madis_by_lead: the highway/agency and home stations by lead). Seasons are listed in the order given; the page shows the
first and offers the others as tabs.

The scorecard (each measure's "leads": 6, 12 and 24 h ahead) uses the same paired comparison and the same verdict rule
as the 30-day numbers; snow depth by lead is recomputed here with verify_score.paired_delta_mae (cycle-block bootstrap,
same seed), on the days a SNOTEL site had snow, as the 30-day figure is.

"This model" is what the page shows at a place: the 333 m grid where it covers the place, else the 1 km grid
(verify_score.py's woof_best; d02 for the networks scored on the 333 m grid only). Each measure's verdict is
"closer: this model" or "closer: HRRR" only when the 95% interval of the paired difference (cycle-block bootstrap)
leaves out zero AND the difference is big enough to notice (MIN_DIFF); otherwise "about the same".
A measure scored on fewer than MIN_DAYS days is listed as not scored yet, whatever its numbers.

Day by day (each measure's "daily", for the chart under the scorecard): the typical miss of each model on each run's
day, per lead and for all leads, with the number of checks, so the page can pool any run of days (it shows 7 at a time).
It needs every scored pair of the season with its tier: SEASON_DIR/pairs_all.jsonl, or --pairs (one file per season,
in the same order), rows {tier, var, cycle, lead_h, sid, obs, woof, hrrr} written from the season scorer's own pairing.
Without it the measures have no "daily" and the page shows the scorecard alone. Pooled over all days, the daily numbers
must give the season figures back (checked below).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ops"))
from verify_score import paired_delta_mae  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "v2" / "data" / "scores.json"
MIN_DIFF = {"temp": 0.2, "wind": 0.3, "depth": 0.2, "precip": 0.02, "snow": 0.1}  # °F, mph, in, in, in
MIN_DAYS = 8
KIND = {"t2_adj": "temp", "wspd": "wind"}
NAMES = {"Santa Fe Regional Airport": "Santa Fe airport", "Los Alamos Airport": "Los Alamos airport", "Las Vegas Municipal": "Las Vegas airport",
         "Angel Fire Airport": "Angel Fire airport", "Santa Fe Watershed RAWS": "Santa Fe watershed RAWS", "Rio Santa Barbara": "Rio Santa Barbara SNOTEL"}


def verdict(delta, ci, days, kind):
    lo, hi = ci
    if days < MIN_DAYS:
        return "too few days"
    if hi < 0 and -delta >= MIN_DIFF[kind]:
        return "this model"
    if lo > 0 and delta >= MIN_DIFF[kind]:
        return "HRRR"
    return "same"


def cell(s, arm, kind):
    """One comparison -> {woof, hrrr, delta, delta_ci, n, days, verdict}; s from verify_score (either key style)."""
    if not s:
        return None
    ci = s.get("delta_mae_ci") or s.get("delta_ci")
    return {"woof": s[f"{arm}_mae"], "hrrr": s["hrrr_mae"], "delta": s["delta_mae"], "delta_ci": ci, "n": s["n"], "days": s["cycles"],
            "verdict": verdict(s["delta_mae"], ci, s["cycles"], kind)}


def measure(key, what, where, kind, units, s, arm, label, detail, leads=None):
    out = {"key": key, "row": ROW[key], "what": what, "where": where, "label": label, "detail": detail, "kind": kind, "units": units, "n": s["n"], "days": s["cycles"],
           "woof": s[f"{arm}_mae"], "woof_ci": s[f"{arm}_mae_ci"], "woof_bias": s[f"{arm}_bias"],
           "hrrr": s["hrrr_mae"], "hrrr_ci": s["hrrr_mae_ci"], "hrrr_bias": s["hrrr_bias"],
           "delta": s["delta_mae"], "delta_ci": s["delta_mae_ci"], "verdict": verdict(s["delta_mae"], s["delta_mae_ci"], s["cycles"], kind)}
    if leads:
        out["leads"] = {str(h): c for h, c in leads.items() if c}
    return out


# which scored pairs make each measure (tier and variable as the season scorer files them; the same filters)
DAILY = {"t_official": ("tier1", "t2_adj", None), "t_home": ("tier2", "t2_adj", None), "t_pro": ("tier1b", "t2_adj", None),
         "w_official": ("tier1", "wspd", None), "w_pro": ("tier1b", "wspd", None), "w_home": ("tier2", "wspd", None),
         "depth": ("tier1", "snowd", lambda o: o > 0), "precip": ("cocorahs", "precip", lambda o: o >= 0.01),
         "snow": ("cocorahs", "snow", lambda o: o >= 0.1)}


# the scorecard's row names (short, one line on a phone; the measure is the group heading above them)
ROW = {"t_official": "Official", "t_home": "Home", "t_pro": "Road & agency", "w_official": "Official", "w_pro": "Road & agency",
       "w_home": "Home", "depth": "Snow depth", "precip": "Rain, 24 h", "snow": "New snow, 24 h"}


def daily(rows: list[dict], cycles: list[str], m: dict) -> dict | None:
    """{"all"|"6"|"12"|"24": {"n": [...], "w": [...], "h": [...]}}: checks and each model's typical miss per run day."""
    tier, var, keep = DAILY[m["key"]]
    rows = [r for r in rows if r["tier"] == tier and r["var"] == var and (keep is None or keep(r["obs"]))]
    if not rows:
        return None
    out = {}
    for lk in ["all"] + (sorted({str(r["lead_h"]) for r in rows}, key=int) if m.get("leads") else []):
        sel = [r for r in rows if lk == "all" or str(r["lead_h"]) == lk]
        n, w, h = [], [], []
        for c in cycles:
            day = [r for r in sel if r["cycle"] == c]
            n.append(len(day))
            w.append(round(sum(abs(r["woof"] - r["obs"]) for r in day) / len(day), 3) if day else None)
            h.append(round(sum(abs(r["hrrr"] - r["obs"]) for r in day) / len(day), 3) if day else None)
        out[lk] = {"n": n, "w": w, "h": h}
        # how sure: the share of re-drawn seasons in which this model's typical miss comes out smaller (the season's days
        # drawn at random with replacement, 1,000 times, seed 2026: the same cycle-block bootstrap as the 95% intervals).
        # A difference is clear at 97.5% or more either way (= the 95% interval leaves out zero) and big enough to notice.
        cyc = [c for c in cycles if any(r["cycle"] == c for r in sel)]
        sw = np.array([sum(abs(r["woof"] - r["obs"]) for r in sel if r["cycle"] == c) for c in cyc])
        sh = np.array([sum(abs(r["hrrr"] - r["obs"]) for r in sel if r["cycle"] == c) for c in cyc])
        cnt = np.array([sum(1 for r in sel if r["cycle"] == c) for c in cyc], dtype=float)
        idx = np.random.default_rng(2026).integers(0, len(cyc), size=(1000, len(cyc)))
        bd = (sw[idx].sum(1) - sh[idx].sum(1)) / cnt[idx].sum(1)
        ref = m if lk == "all" else (m.get("leads") or {}).get(lk)
        if ref:
            ref["p_ahead"] = round(float((bd < 0).mean()), 3)
            ci = [round(float(np.percentile(bd, 2.5)), 2), round(float(np.percentile(bd, 97.5)), 2)]
            if max(abs(a - b) for a, b in zip(ci, ref["delta_ci"])) > 0.015:
                print(f"  note: {m['key']} {lk}: re-drawn interval {ci} vs the season score's {ref['delta_ci']}")
    # pooled over the season, the days must give the season's own numbers back
    for lk, ref in [("all", m)] + [(k, c) for k, c in (m.get("leads") or {}).items()]:
        d = out.get(lk)
        if not d:
            continue
        tot = sum(d["n"])
        pw = sum(x * k for x, k in zip(d["w"], d["n"]) if x is not None) / tot
        ph = sum(x * k for x, k in zip(d["h"], d["n"]) if x is not None) / tot
        assert tot == ref["n"] and abs(pw - ref["woof"]) < 0.006 and abs(ph - ref["hrrr"]) < 0.006, (m["key"], lk, tot, ref["n"], pw, ref["woof"], ph, ref["hrrr"])
    return out


def season(d: Path, pairs_all: Path | None = None) -> dict:
    sc = json.loads(next(d.glob("score_*.json")).read_text())
    t1, pro, cwop, coco = sc["tier1"], sc["tier1b_pro_d02"], sc["tier2_cwop_d02"], sc["cocorahs_d02"]
    board = json.loads((d / "scoreboard.json").read_text()) if (d / "scoreboard.json").exists() else {}
    madis = board.get("madis_by_lead", {})
    LEADS = sc["leads_h"]
    by1 = lambda var: {h: cell(t1["by_lead"].get(str(h), {}).get(var), "woof_best", KIND[var]) for h in LEADS}
    byM = lambda tier, var: {h: cell(madis.get(tier, {}).get(str(h), {}).get(var), "woof_d02", KIND[var]) for h in LEADS} if madis else None
    pairs = [json.loads(line) for line in (d / "pairs.jsonl").open()]
    for p in pairs:
        p["woof_best"] = p.get("woof_d02") or p.get("woof_d01")
    snowy = [p for p in pairs if ((p.get("obs") or {}).get("snowd_in") or 0) > 0]
    depth_leads = {h: cell(paired_delta_mae([p for p in snowy if p["lead_h"] == h], "woof_best", "hrrr", "snowd_in", "snowd_in"), "woof_best", "depth") for h in LEADS}
    info = {}
    for p in pairs:
        info.setdefault(p["station_id"], {"name": p["station_name"], "network": p["network"], "elev_ft": round(p["elev_m"] * 3.28084), "grid": "333 m" if p.get("in_d02") else "1 km"})
    n_t1 = len(t1["by_station"])
    n_wind = sum(1 for v in t1["by_station"].values() if v.get("wspd"))
    n_depth = sum(1 for v in t1["by_station"].values() if v.get("snowd"))
    measures = [
        measure("t_official", "Temperature", f"{n_t1} airport, SNOTEL and fire-weather stations", "temp", "°F", t1["woof_best_vs_hrrr_t2_adj"], "woof_best",
                f"{n_t1} official stations", "airports, SNOTEL snow sites, fire weather", by1("t2_adj")),
        measure("t_home", "Temperature", "18 home weather stations around Santa Fe", "temp", "°F", cwop["d02_vs_hrrr_t2_adj"], "woof_d02",
                "18 home stations", "citizen weather stations (CWOP)", byM("tier2", "t2_adj")),
        measure("t_pro", "Temperature", "6 highway and agency stations around Santa Fe", "temp", "°F", pro["d02_vs_hrrr_t2_adj"], "woof_d02",
                "6 highway and agency stations", "road weather and other networks (MADIS)", byM("tier1b", "t2_adj")),
        measure("w_official", "Wind", f"{n_wind} airport and fire-weather stations", "wind", "mph", t1["woof_best_vs_hrrr_wspd"], "woof_best",
                f"{n_wind} official stations", "airports and the Santa Fe watershed RAWS", by1("wspd")),
        measure("w_home", "Wind", "18 home weather stations around Santa Fe", "wind", "mph", cwop["d02_vs_hrrr_wspd"], "woof_d02",
                "18 home stations", "citizen weather stations (CWOP)", byM("tier2", "wspd")),
        measure("w_pro", "Wind", "6 highway and agency stations around Santa Fe", "wind", "mph", pro["d02_vs_hrrr_wspd"], "woof_d02",
                "6 highway and agency stations", "road weather and other networks (MADIS)", byM("tier1b", "wspd")),
        measure("depth", "Snow on the ground", f"{n_depth} SNOTEL stations, when they had snow", "depth", "in", t1["woof_best_vs_hrrr_snowd_obs_gt_0"], "woof_best",
                "Snow on the ground", f"{n_depth} SNOTEL snow sites, when they had snow", depth_leads),
        measure("precip", "Rain and melted snow in 24 h", "CoCoRaHS observers around Santa Fe, wet days", "precip", "in", coco["precip"]["wet_obs_ge_0.01"], "woof_d02",
                "Rain and melted snow, 24 h", "CoCoRaHS observers, wet days"),
        measure("snow", "New snow in 24 h", "CoCoRaHS observers around Santa Fe, snowy days", "snow", "in", coco["snowfall"]["snow_obs_ge_0.1"], "woof_d02",
                "New snow, 24 h", "CoCoRaHS observers, snowy days"),
    ]
    stations = []
    for sid, v in t1["by_station"].items():
        s, i = v["t2_adj"], info[sid]
        stations.append({"id": sid, "name": NAMES.get(i["name"], i["name"]), "network": i["network"], "elev_ft": i["elev_ft"], "grid": i["grid"], "n": s["n"],
                         "woof": s["woof_best_mae"], "woof_ci": s["woof_best_mae_ci"], "hrrr": s["hrrr_mae"], "hrrr_ci": s["hrrr_mae_ci"],
                         "delta": s["delta_mae"], "delta_ci": s["delta_mae_ci"]})
    stations.sort(key=lambda r: -r["elev_ft"])
    pairs_all = pairs_all or (d / "pairs_all.jsonl")
    if pairs_all.exists():
        rows = [json.loads(line) for line in pairs_all.open()]
        for m in measures:
            m["daily"] = daily(rows, sc["cycles"], m)
    first, last = sc["cycles"][0], sc["cycles"][-1]
    return {"key": sc["season"], "first_run": first, "last_run": last, "runs": sc["n_cycles"], "leads_h": sc["leads_h"],
            "days": sc["cycles"], "scored_utc": sc["scored_utc"], "physics": "Thompson, YSU, Noah-MP, SNODAS snow", "measures": measures, "stations": stations}


def main() -> None:
    args, pairs = sys.argv[1:], []
    while "--pairs" in args:
        i = args.index("--pairs")
        pairs.append(Path(args[i + 1]))
        del args[i:i + 2]
    dirs = [Path(a) for a in args] or [ROOT / "data" / "verify_30d_noahmp"]
    doc = {"schema": "sfwx.scores/v1", "note": "built by scripts/build_scores.py from ops/verify_score.py season scores",
           "min_days": MIN_DAYS, "min_diff": MIN_DIFF, "leads_note": "each run checked 6, 12 and 24 h after it starts", "seasons": [season(d, pairs[k] if k < len(pairs) else None) for k, d in enumerate(dirs)]}
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n")
    print(OUT, OUT.stat().st_size, "bytes")
    for s in doc["seasons"]:
        for m in s["measures"]:
            print(f"  {m['what']:28s} {m['label'][:30]:30s} {m['woof']:5.2f} vs {m['hrrr']:5.2f} {m['units']:3s}  Δ {m['delta']:+.2f} {m['delta_ci']}  days {m['days']:2d}  -> {m['verdict']}")
            if m.get("daily"):
                checks = ", ".join(f"{k} ({sum(v['n'])} checks)" for k, v in m["daily"].items())
                print(f"      daily: {checks}")
            for h, c in (m.get("leads") or {}).items():
                print(f"      {h:>2} h   {c['woof']:5.2f} vs {c['hrrr']:5.2f}       Δ {c['delta']:+.2f} {c['delta_ci']}  n {c['n']:4d}  -> {c['verdict']}")


if __name__ == "__main__":
    main()
