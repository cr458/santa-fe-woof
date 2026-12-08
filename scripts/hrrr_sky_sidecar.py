#!/usr/bin/env python3
"""HRRR total cloud cover for the site's sky icons, as a small side file the page reads when a run has no sky of its own.

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/fetch_hrrr_sky.py 2026-12-08T00 48
    python -I scripts/hrrr_sky_sidecar.py 2026-12-08T00Z     (numpy)

Reads data/hrrr/hrrr_<YYYYMMDDHH>_tcdc.npz (scripts/fetch_hrrr_sky.py: HRRR TCDC, entire atmosphere, %, on HRRR's own
3 km grid, hours 0-48 from the cycle) and writes web/v2/data/sky_hrrr/<cycle>.json: the same hours on a regular
0.04° latitude-longitude grid over the 1 km domain (nearest HRRR cell), whole percent, as base64 bytes in
[hour][row from south][column from west] order. Interim only: once WOOF's own cloud cover (TCC) is in the run, the
page uses that and ignores these files.
"""
import base64, json, sys
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
cyc = sys.argv[1]                                  # e.g. 2026-12-08T00Z
key = cyc[:10].replace("-", "") + cyc[11:13]
z = np.load(ROOT / "data" / "hrrr" / f"hrrr_{key}_tcdc.npz")
lat, lon, tc = z["lat"].astype(float), z["lon"].astype(float), z["tcdc"].astype(float)   # (ny, nx), (nh, ny, nx)
LAT0, LAT1, LON0, LON1, D = 35.31, 36.39, -107.00, -105.07, 0.04
glat = np.round(np.arange(LAT0, LAT1 + D / 2, D), 4)
glon = np.round(np.arange(LON0, LON1 + D / 2, D), 4)
GY, GX = np.meshgrid(glat, glon, indexing="ij")
# nearest HRRR cell for each grid point (equirectangular distance; the area is small)
c = np.cos(np.radians(35.85))
d2 = (GY.ravel()[:, None] - lat.ravel()[None, :]) ** 2 + ((GX.ravel()[:, None] - lon.ravel()[None, :]) * c) ** 2
nn = np.argmin(d2, axis=1)
out = np.clip(np.round(tc.reshape(tc.shape[0], -1)[:, nn]), 0, 100).astype(np.uint8).reshape(tc.shape[0], len(glat), len(glon))
dst = ROOT / "web" / "v2" / "data" / "sky_hrrr" / f"{cyc}.json"
dst.parent.mkdir(parents=True, exist_ok=True)
dst.write_text(json.dumps(dict(schema="sfwx.sky-sidecar/v1", cycle=cyc, source="HRRR TCDC (entire atmosphere), NOAA",
                               units="percent", lat0=float(glat[0]), lon0=float(glon[0]), dlat=D, dlon=D, ny=len(glat),
                               nx=len(glon), hours=int(out.shape[0]),
                               data=base64.b64encode(out.tobytes()).decode()), separators=(",", ":")))
print(dst, dst.stat().st_size, "bytes", out.shape, "mean cover %.0f%%" % out.mean(), "| hours with any cloud:", int((out.max(axis=(1, 2)) > 10).sum()))
