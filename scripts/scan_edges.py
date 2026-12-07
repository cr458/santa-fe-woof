"""Scan candidate north and west edges for the Santa Fe 1 km domain (one edge moved at a time, others as drawn).

    /home/christopherren/sw_rain_2026/.venv/bin/python -I scripts/scan_edges.py

Same DEM and projection as scripts/plot_domain.py (Terrarium z11, LCC centred 35.85N 105.90W), sampled at 100 m over
a grid that also covers the bands of the most northern and western candidates. A few extra z11 tiles beyond the map
frame are fetched for those bands.

For each candidate edge: within 10 km either side of the edge, along the edge's own length:
- highest elevation and where; km2 above 3,000 m; max slope of the DEM smoothed to 1 km;
- domain size (E-W x N-S km) and 1 km cell count;
- every station on the station map and every named peak at least 10 km inside? (lists the ones that are not)
Writes figures/domain_edge_scan.json.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
from scipy.ndimage import uniform_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))
import plot_domain as pd_  # noqa: E402

PROJ, DOM_HX, DOM_HY = pd_.PROJ, pd_.DOM_HX, pd_.DOM_HY
DX = .1                                            # km
XR, YR = (-120.0, 90.0), (-75.0, 110.0)            # km: covers every candidate band
NORTH = np.round(np.arange(36.10, 36.7001, .05), 2)
WEST = np.round(np.arange(-106.60, -107.0501, -.05), 2)


def grid():
    xs = np.arange(XR[0] + DX / 2, XR[1], DX)
    ys = np.arange(YR[1] - DX / 2, YR[0], -DX)    # top row first, as plot_domain.dem expects
    X, Y = np.meshgrid(xs, ys)
    lon, lat = PROJ(X * 1e3, Y * 1e3, inverse=True)
    z, ntiles = pd_.dem(lon, lat)
    k = int(round(1.0 / DX))
    z1 = uniform_filter(z, k)
    gy, gx = np.gradient(z1, DX * 1e3)
    slope = np.degrees(np.arctan(np.hypot(gx, gy)))
    return xs, ys, X, Y, z, slope, ntiles


def points(z, xs, ys):
    pk = pd_.peaks(z, xs, ys)
    snotel, asos = pd_.stations()
    pts = {f"SNOTEL {s['id']} {s['name']}": (s["x"], s["y"]) for s in snotel}
    pts.update({f"ASOS {s['id']}": (s["x"], s["y"]) for s in asos})
    pts.update({f"peak {n}": (x, y) for n, (x, y, _) in pk.items()})
    return pts


def inside_report(pts, x0, x1, y0, y1):
    short = {}
    for n, (x, y) in pts.items():
        d = min(x - x0, x1 - x, y - y0, y1 - y)
        if d < 10:
            short[n] = round(float(d), 1)          # negative = outside the domain
    return short


def band_stats(m, X, Y, z, slope):
    i = np.argmax(np.where(m, z, -1))
    lon, lat = PROJ(X.flat[i] * 1e3, Y.flat[i] * 1e3, inverse=True)
    return dict(max_elev_m=round(float(z.flat[i])), max_at_lat_lon=[round(lat, 3), round(lon, 3)],
                km2_above_3000m=round(float((m & (z > 3000)).sum() * DX * DX), 1),
                max_slope_deg_1km=round(float(slope[m].max()), 1))


def main():
    xs, ys, X, Y, z, slope, ntiles = grid()
    pts = points(z, xs, ys)
    x0, x1, y0, y1 = -DOM_HX, DOM_HX, -DOM_HY, DOM_HY
    out = dict(method=__doc__.split("\n\n")[2].strip(), dem=f"Terrarium z11, {ntiles} tiles, sampled at 100 m",
               drawn_domain=dict(north_lat=round(PROJ(0, y1 * 1e3, inverse=True)[1], 3),
                                 west_lon=round(PROJ(x0 * 1e3, 0, inverse=True)[0], 3),
                                 size_km=[2 * DOM_HX, 2 * DOM_HY]),
               always_short_of_10km=inside_report(pts, x0, x1, y0, y1), north=[], west=[])
    for lat in NORTH:
        yn = PROJ(pd_.LON0, lat)[1] / 1e3
        m = (np.abs(Y - yn) <= 10) & (X >= x0) & (X <= x1)
        ew, ns = x1 - x0, yn - y0
        out["north"].append(dict(north_lat=float(lat), edge_y_km=round(yn, 1), **band_stats(m, X, Y, z, slope),
                                 size_km=[round(ew), round(ns)], cells_1km=int(round(ew) * round(ns)),
                                 short_of_10km=inside_report(pts, x0, x1, y0, yn)))
    for lon in WEST:
        xw = PROJ(lon, pd_.LAT0)[0] / 1e3
        m = (np.abs(X - xw) <= 10) & (Y >= y0) & (Y <= y1)
        ew, ns = x1 - xw, y1 - y0
        out["west"].append(dict(west_lon=float(lon), edge_x_km=round(xw, 1), **band_stats(m, X, Y, z, slope),
                                size_km=[round(ew), round(ns)], cells_1km=int(round(ew) * round(ns)),
                                short_of_10km=inside_report(pts, xw, x1, y0, y1)))
    path = pd_.ROOT / "figures" / "domain_edge_scan.json"
    path.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(path)
    print("always short (drawn domain):", out["always_short_of_10km"])
    for k, key in (("north", "north_lat"), ("west", "west_lon")):
        for r in out[k]:
            print(f"{k} {r[key]:8.2f}  max {r['max_elev_m']:5d} m at {r['max_at_lat_lon']}  >3000m "
                  f"{r['km2_above_3000m']:6.1f} km2  slope {r['max_slope_deg_1km']:4.1f}  "
                  f"{r['size_km'][0]}x{r['size_km'][1]} = {r['cells_1km']:6d}  short: {r['short_of_10km']}")


if __name__ == "__main__":
    main()
