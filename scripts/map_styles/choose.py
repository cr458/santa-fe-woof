"""Pick the HRRR run and the product times for the chosen snow event, fetch the run, write hrrr_choice.json.

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/map_styles/choose.py

- run: the latest 6-hourly HRRR start (48 h runs) at least 6 h before the event's 24 h window opens, so the whole
  window is forecast (leads about 6-35 h), as a site would have shown it the evening before;
- new snow: HRRR snowfall (its own snow depth from its microphysics, averaged rate x 1 h, summed over the window);
- cold dawn: of the 13 UTC (6 am MST) times in the run from the window's start on, the one with the lowest
  frame-mean 2 m temperature;
- ridge gusts: the hour in the window with the highest 95th-percentile surface gust over ground above 3,000 m.
"""
import json

import numpy as np
import pandas as pd

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))   # -I leaves the script directory off the path
import common as c  # noqa: E402


def main():
    ev = c.event()
    end = pd.Timestamp(ev["end_utc"])
    start = end - pd.Timedelta(hours=24)
    init = (start - pd.Timedelta(hours=6)).floor("6h")
    ds = c.fetch_hrrr(init)
    lh = (ds.lead_time.values / np.timedelta64(1, "h")).astype(int)
    s, e = int((start - init) / pd.Timedelta(hours=1)), int((end - init) / pd.Timedelta(hours=1))
    assert 6 <= s and e <= 48, (s, e)
    snow_leads = list(range(s + 1, e + 1))
    assert all(h in lh for h in snow_leads)
    z, xs, ys = c.dem()
    # frame-mean temperature at each 6 am MST from the window's start
    dawns = [h for h in lh if h >= s and (init + pd.Timedelta(hours=int(h))).hour == 13]
    t_mean = {}
    for h in dawns:
        f, _, _ = c.to_map(ds.temperature_2m.isel(lead_time=int(np.flatnonzero(lh == h)[0])).values, ds)
        t_mean[h] = float(f.mean())
    dawn = min(t_mean, key=t_mean.get)
    # gusts over high ground
    zc, _, _ = c.to_map(np.zeros((ds.sizes["y"], ds.sizes["x"])), ds)           # grid shape check
    ny, nx = zc.shape
    zk = z[:ny * 10, :nx * 10].reshape(ny, 10, nx, 10).mean((1, 3))           # DEM on the 1 km grid
    assert zk.shape == zc.shape, (zk.shape, zc.shape)
    high = zk > 3000
    g95 = {}
    for h in range(s + 1, e + 1):
        g, _, _ = c.to_map(ds.wind_gust_surface.isel(lead_time=int(np.flatnonzero(lh == h)[0])).values, ds)
        g95[h] = float(np.percentile(g[high], 95) * 2.23694)
    gust = max(g95, key=g95.get)
    choice = dict(init_utc=str(init), window_utc=[str(start), str(end)], snow_leads=snow_leads,
                  dawn_lead=int(dawn), dawn_valid_utc=str(init + pd.Timedelta(hours=int(dawn))),
                  gust_lead=int(gust), gust_valid_utc=str(init + pd.Timedelta(hours=int(gust))),
                  dawn_frame_mean_f={str(k): round(v * 9 / 5 + 32, 1) for k, v in t_mean.items()},
                  gust_p95_high_mph={str(k): round(v, 1) for k, v in g95.items()})
    (c.DATA / "hrrr_choice.json").write_text(json.dumps(choice, indent=1) + "\n")
    c.hrrr.cache_clear()
    p = c.products()
    # what the maps will show, and the 10:1 cross-check
    snow, p10 = p["snow_in"], p["prec10_in"]
    pts = {}
    for sid in ("922", "854", "1254"):
        n, x, y = c.snotel()[sid]
        pts[sid] = dict(name=n, hrrr_snow_in=round(float(c.sample(p["native"]["snow_in"], x, y)[0]), 1))
    choice["summary"] = dict(snow_max_in=round(float(snow.max()), 1), snow_p99_in=round(float(np.percentile(snow, 99)), 1),
                             ten_to_one_max_in=round(float(p10.max()), 1),
                             t_dawn_min_f=round(float(p["t_f"].min()), 1), t_dawn_max_f=round(float(p["t_f"].max()), 1),
                             gust_max_mph=round(float(p["gust_mph"].max()), 1), snotel_points=pts,
                             snotel_observed_24h_gain_in=ev["per_station_in"])
    (c.DATA / "hrrr_choice.json").write_text(json.dumps(choice, indent=1) + "\n")
    print(json.dumps(choice, indent=1))


if __name__ == "__main__":
    main()
