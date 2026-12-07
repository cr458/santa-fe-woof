"""Pick the Sangres snow event: the largest 24 h SWE gain at SNOTEL 922 / 854 / 1254, Oct 1 - Dec 5 2026.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/event.py

Source: the NRCS AWDB service (sw_rain_2026/scripts/build_addendum2.py) returned HTTP 502/504 for every request on
5 Dec 2026, so this reads the same SNOTEL transmissions from the Iowa Environmental Mesonet's SHEF archive
(network NM_DCP): SFSN5 = Santa Fe (922), WSSN5 = Wesner Springs (854), SBAN5 = Rio Santa Barbara (1254).
SHEF code SWIRMZZ = snow water equivalent (inches), SDIRMZZ = snow depth (inches), TAIRMZZ = air temperature (F);
times are UTC. A 24 h gain is SWE(t) - SWE(t - 24 h) on the hourly series; the event is the window with the
largest gain at any of the three sites (their SWE records have gaps: Rio Santa Barbara's pillow did not report
until Nov 18, Wesner Springs drops out often, so a three-site mean would only see the storms all three caught). Writes data/map_styles/snotel_iem_hourly.parquet and event.json.
"""
import io
import json
import time
import urllib.request
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "map_styles"
SITES = {"SFSN5": "922", "WSSN5": "854", "SBAN5": "1254"}
URL = ("https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py?network=NM_DCP&stations={s}"
       "&sts=2026-10-01T00:00Z&ets=2026-12-06T00:00Z")


def get(url):
    for attempt in range(4):
        try:
            with urllib.request.urlopen(url, timeout=180) as r:
                return r.read().decode()
        except Exception as e:  # noqa: BLE001
            if attempt == 3:
                raise
            print(f"{e}; retry", flush=True)
            time.sleep(10 * (attempt + 1))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    frames = []
    for s, sid in SITES.items():
        d = pd.read_csv(io.StringIO(get(URL.format(s=s))), parse_dates=["utc_valid"])
        keep = [c for c in ("SWIRMZZ", "SDIRMZZ", "TAIRMZZ") if c in d]
        d = d[["station", "utc_valid", *keep]].assign(snotel=sid)
        frames.append(d)
        print(s, sid, len(d), keep, flush=True)
    h = pd.concat(frames, ignore_index=True)
    h.to_parquet(OUT / "snotel_iem_hourly.parquet", index=False)
    w = h.pivot_table(index="utc_valid", columns="snotel", values="SWIRMZZ").sort_index()
    w = w[~w.index.duplicated()].asfreq("h")
    gain = w - w.shift(24)
    cols = list(SITES.values())
    dep = h.pivot_table(index="utc_valid", columns="snotel", values="SDIRMZZ").sort_index()
    dep = dep[~dep.index.duplicated()].asfreq("h")
    dgain = dep - dep.shift(24)
    best = gain[cols].max(axis=1).dropna()
    t = best.idxmax()
    ev = dict(source="IEM SHEF archive (NM_DCP), SNOTEL SWE hourly; NRCS AWDB was returning 502/504",
              rule="largest 24 h SWE gain at any of 922/854/1254", end_utc=str(t),
              start_utc=str(t - pd.Timedelta(hours=24)), max_gain_in=round(float(best.max()), 2),
              per_station_in={k: (None if pd.isna(gain.loc[t, k]) else round(float(gain.loc[t, k]), 1)) for k in cols},
              per_station_depth_gain_in={k: (None if pd.isna(dgain.loc[t, k]) else round(float(dgain.loc[t, k]), 0))
                                         for k in cols},
              best_per_station={k: dict(end_utc=str(gain[k].idxmax()), gain_in=round(float(gain[k].max()), 1))
                                for k in cols},
              hours_with_swe={k: int(w[k].notna().sum()) for k in cols})
    daily = best.groupby(best.index.floor("D")).max().sort_values(ascending=False).head(6)
    ev["top_days_max_site_gain_in"] = {str(k.date()): round(float(v), 2) for k, v in daily.items()}
    (OUT / "event.json").write_text(json.dumps(ev, indent=1) + "\n")
    print(json.dumps(ev, indent=1))


if __name__ == "__main__":
    main()
