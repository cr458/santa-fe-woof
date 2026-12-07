#!/usr/bin/env python3
"""Stage A2 exploratory map: choose the dawn by the stated rule and fetch the NBM and HRRR fields for it.

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/stage_a2/fetch_map_day.py

Rule (fixed before looking at any map): among the 90 days, candidates are days whose 13 UTC (12Z run, f001) NBM 10 m
wind is below 2.5 m/s at 7 or more of the 12 stations. Of those, take the day with the coldest NBM 13 UTC 2 m
temperature averaged over the 1 km frame (35.31-36.39 N, 107.00-105.07 W). For that day, NBM TMP/WIND f001 and HRRR
TMP f01 are cropped to the frame plus 0.15 degrees and saved to data/stage_a2/map_day.npz. GRIB is streamed by .idx
byte range and decoded in memory (NBM's alternating rows are un-flipped by Stage A's decode()).
"""
import datetime as dt, json, pathlib, sys
import numpy as np
import eccodes
ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts/stage_a"))
import extract_models as em  # noqa: E402

FRAME = (-107.00, -105.07, 35.31, 36.39)
PAD = .15
CALM_MS = 2.5

def field(model, day, lead, key, name):
    rg = em.ranges(model, day, lead, extra=[(key, name)])
    h, v = em.decode(em.get(em.url(model, day, lead), rg[name]))
    lat = eccodes.codes_get_array(h, "latitudes").reshape(v.shape)
    lon = eccodes.codes_get_array(h, "longitudes").reshape(v.shape)
    eccodes.codes_release(h)
    lon = np.where(lon > 180, lon - 360, lon)
    return lat, lon, v

def crop(lat, lon, v, pad):
    m = (lon >= FRAME[0] - pad) & (lon <= FRAME[1] + pad) & (lat >= FRAME[2] - pad) & (lat <= FRAME[3] + pad)
    r = np.where(m.any(1))[0]; c = np.where(m.any(0))[0]
    sl = (slice(r[0], r[-1] + 1), slice(c[0], c[-1] + 1))
    return lat[sl], lon[sl], v[sl]

def main():
    # calm counts per day at 13 UTC from Stage A's points (written by the sw_rain venv: this venv has no pandas)
    n_calm = json.load(open(ROOT / "data/stage_a2/calm_counts_13z.json"))
    cand = sorted(k for k, v in n_calm.items() if v >= 7)
    print(f"{len(cand)} candidate days with calm NBM wind at >= 7 of 12 stations at 13 UTC")
    means = {}
    for init in cand:
        day = dt.date.fromisoformat(init[:10])
        lat, lon, v = field("nbm", day, 1, "TMP:2 m above ground", "t2")
        m = (lon >= FRAME[0]) & (lon <= FRAME[1]) & (lat >= FRAME[2]) & (lat <= FRAME[3])
        means[init] = float(v[m].mean() * 9 / 5 - 459.67)
    pick = min(means, key=means.get)
    print("coldest:", pick, round(means[pick], 1), "F; next:", sorted(means.items(), key=lambda kv: kv[1])[1:4])
    day = dt.date.fromisoformat(pick[:10])
    out = {}
    for model, lead, key, name in (("nbm", 1, "TMP:2 m above ground", "nbm_t2"), ("nbm", 1, "WIND:10 m above ground", "nbm_ws"),
                                   ("hrrr", 1, "TMP:2 m above ground", "hrrr_t2")):
        lat, lon, v = crop(*field(model, day, lead, key, name), PAD)
        out[name], out[name + "_lat"], out[name + "_lon"] = v.astype(np.float32), lat.astype(np.float32), lon.astype(np.float32)
    np.savez_compressed(ROOT / "data/stage_a2/map_day.npz", init=pick, valid=f"{pick[:10]}T13", **out)
    json.dump(dict(rule="calm NBM 10 m wind (<2.5 m/s) at >=7 of 12 stations at 13 UTC; then coldest NBM 13 UTC frame-mean 2 m T",
                   candidates=means, pick=pick, n_calm_at_pick=int(n_calm[pick])),
              open(ROOT / "data/stage_a2/map_day.json", "w"), indent=1)

if __name__ == "__main__":
    main()
