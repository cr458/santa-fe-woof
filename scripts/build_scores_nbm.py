#!/usr/bin/env python3
"""This model against NOAA's National Blend of Models (NBM) at the same stations and hours, for the Accuracy section.

  python3 scripts/build_scores_nbm.py CYCLES_DIR NBM_DIR [OUT]   (default OUT web/v2/data/scores_nbm.json; needs numpy)

CYCLES_DIR  verify/cycles/<cycle>.json.gz from Source Cooperative (sfwx.verify_cycle/v1: station pairs of this model, HRRR and obs)
NBM_DIR     <cycle>.json: NBM core at the same stations, from the run of the same hour (ops/, AGY's validate_woof_vs_nbm.py, 22 Dec)

Both forecasts start at 12Z and are read 6, 12 and 24 h ahead (rain: 24 h totals). Temperatures of both are moved to the
station's height with the same lapse rate. Written in the shape of one season of scores.json, with NBM in the place of HRRR
("hrrr" = the yardstick), so scores.js draws it as it is. Verdicts follow the 30-day scorecard: the 95% interval of the
difference (1,000 resamples of whole run days) leaves out zero, and the gap is at least min_diff.
NBM has carried snow depth since 5 May 2026. A one-off for 2026: it is not updated daily.
"""
import datetime as dt
import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

TAG, LEADS, BIN = "ysu-noahmp-snodas-v1", (6, 12, 24), 5
MIN_DIFF = {"temp": 0.2, "wind": 0.3, "depth": 0.2, "precip": 0.02}
FINDING = "NOAA’s blend is closer on temperature and on wind at official stations; this model on snow depth and on wind at home stations."   # check against the table this prints
MEAS = [  # key, tier, var, kind, row, what, units, where
    ("t_official", "tier1", "t2_adj", "temp", "Official", "Temperature", "°F", "{n} airport, SNOTEL and fire-weather stations"),
    ("t_home", "tier2", "t2_adj", "temp", "Home", "Temperature", "°F", "{n} home weather stations around Santa Fe"),
    ("t_pro", "tier1b", "t2_adj", "temp", "Road & agency", "Temperature", "°F", "{n} highway and agency stations around Santa Fe"),
    ("w_official", "tier1", "wspd", "wind", "Official", "Wind", "mph", "{n} airport and fire-weather stations"),
    ("w_home", "tier2", "wspd", "wind", "Home", "Wind", "mph", "{n} home weather stations around Santa Fe"),
    ("w_pro", "tier1b", "wspd", "wind", "Road & agency", "Wind", "mph", "{n} highway and agency stations around Santa Fe"),
    ("depth", "tier1", "snowd", "depth", "Snow depth", "Snow on the ground", "in", "{n} SNOTEL stations, when they had snow, from May 5"),
    ("precip", None, "precip", "precip", "Rain, 24 h", "Rain and melted snow in 24 h", "in", "CoCoRaHS observers around Santa Fe, wet days"),
]


def cell(rows, kind, rng):
    cyc = sorted({r[0] for r in rows})
    ix = {c: i for i, c in enumerate(cyc)}
    i = np.array([ix[r[0]] for r in rows])
    ew, en = np.array([r[2] for r in rows]), np.array([r[3] for r in rows])
    n, sw, sn = np.bincount(i), np.bincount(i, np.abs(ew)), np.bincount(i, np.abs(en))
    pick = rng.integers(0, len(cyc), (1000, len(cyc)))
    k = n[pick].sum(1)
    bw, bn = sw[pick].sum(1) / k, sn[pick].sum(1) / k
    ci = lambda a: [round(float(np.percentile(a, q)), 2) for q in (2.5, 97.5)]
    d = float(np.abs(ew).mean() - np.abs(en).mean())
    lo, hi = np.percentile(bw - bn, [2.5, 97.5])
    verdict = "same" if lo <= 0 <= hi or abs(d) < MIN_DIFF[kind] else "this model" if d < 0 else "HRRR"
    dp = 3 if kind == "precip" else 2
    return {"n": len(rows), "days": len(cyc), "woof": round(float(np.abs(ew).mean()), dp), "woof_ci": ci(bw), "woof_bias": round(float(ew.mean()), dp),
            "hrrr": round(float(np.abs(en).mean()), dp), "hrrr_ci": ci(bn), "hrrr_bias": round(float(en.mean()), dp),
            "delta": round(d, dp), "delta_ci": ci(bw - bn), "p_ahead": round(float((bw < bn).mean()), 3), "verdict": verdict}


def main(cycles, nbm, out):
    rows, names, runs = defaultdict(list), {}, []
    for f in sorted(Path(cycles).glob("*.json.gz")):
        d = json.loads(gzip.decompress(f.read_bytes()))
        if d["physics_tag"] != TAG or d["init_hour_utc"] != 12:
            continue
        b = json.loads((Path(nbm) / f"{d['cycle']}.json").read_text())
        runs.append(d["cycle"])
        names.update(d["stations_meta"])
        for p in d["pairs"]:
            for key, tier, var, *_ in MEAS:
                if p["var"] != var or (tier and p["tier"] != tier):
                    continue
                if var == "precip":
                    v = b["acc24"].get(p["sid"], {}).get("precip")
                    if p["obs"] is None or p["obs"] < 0.01:
                        continue
                else:
                    if p["lead_h"] not in LEADS:
                        continue
                    v = b["leads"].get(str(p["lead_h"]), {}).get(p["sid"], {}).get({"snowd": "snowd", "wspd": "wspd"}.get(var, var))
                    if var == "snowd" and p["obs"] is not None and p["obs"] <= 0:
                        continue
                if None in (v, p["obs"], p["woof"], p["hrrr"]):
                    continue
                rows[key].append((d["cycle"], p.get("lead_h"), p["woof"] - p["obs"], v - p["obs"], p["sid"]))
    day = lambda c: dt.date.fromisoformat(c[:10])
    d0, d1 = day(runs[0]), day(runs[-1])
    nb = (d1 - d0).days // BIN + 1
    bins = [f"{d0 + dt.timedelta(days=BIN * i + BIN // 2)}T12Z" for i in range(nb)]     # calendar days, so a gap in the runs is a gap in the chart
    rng, measures = np.random.default_rng(2026), []

    def daily(rs):
        n, w, h = np.zeros(nb), np.zeros(nb), np.zeros(nb)
        for r in rs:
            i = (day(r[0]) - d0).days // BIN
            n[i] += 1; w[i] += abs(r[2]); h[i] += abs(r[3])
        q = np.maximum(n, 1)
        return {"n": n.astype(int).tolist(), "w": np.round(w / q, 2).tolist(), "h": np.round(h / q, 2).tolist()}

    for key, tier, var, kind, row, what, units, where in MEAS:
        rs = rows[key]
        m = {"key": key, "row": row, "what": what, "where": where.format(n=len({r[4] for r in rs})), "kind": kind, "units": units, **cell(rs, kind, rng), "leads": {}}
        if var != "precip":
            by = {str(h): [r for r in rs if r[1] == h] for h in LEADS}
            m["leads"] = {h: cell(q, kind, rng) for h, q in by.items()}
            m["daily"] = {"all": daily(rs), **{h: daily(q) for h, q in by.items()}}
        measures.append(m)
        print(f"{key:11s} n {m['n']:6d} runs {m['days']} ours {m['woof']} NBM {m['hrrr']} {m['delta_ci']} {m['verdict']}")
    sta = []
    for sid in sorted({r[4] for r in rows["t_official"]}):
        i, c = names[sid], cell([r for r in rows["t_official"] if r[4] == sid], "temp", rng)
        sta.append({"id": sid, "name": i["name"], "network": i["network"], "elev_ft": i["elev_ft"], "grid": i["grid"], **{k: c[k] for k in ("n", "woof", "woof_ci", "hrrr", "hrrr_ci")}})
    order = {"SNOTEL": 1}
    sta.sort(key=lambda s: (order.get(s["network"], 0), -s["elev_ft"]))
    doc = {"key": "nbm_2026", "ref": "nbm", "label": "vs NOAA’s blend", "first_run": runs[0], "last_run": runs[-1], "runs": len(runs), "leads_h": list(LEADS),
           "days": bins, "every_h": 24 * BIN, "physics": "Thompson, YSU, Noah-MP, SNODAS snow", "physics_tag": TAG, "min_diff": MIN_DIFF, "finding": FINDING, "stations": sta, "measures": measures}
    Path(out).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")))
    print(out, Path(out).stat().st_size, "bytes;", len(gzip.compress(Path(out).read_bytes())), "gzip;", len(runs), "runs")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], sys.argv[3] if len(sys.argv) > 3 else Path(__file__).resolve().parents[1] / "web/v2/data/scores_nbm.json")
