#!/usr/bin/env python3
"""Fetch one HRRR cycle's total cloud cover (TCDC, entire atmosphere, %) for the Santa Fe 1 km domain, as one .npz.

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/fetch_hrrr_sky.py 2026-12-07T12 48

Same method as scripts/fetch_hrrr_cycle.py: public AWS bucket noaa-hrrr-bdp-pds (wrfsfcf files), byte ranges from each
file's .idx so only the TCDC record is downloaded, decoded with eccodes, cropped to the domain plus a margin, written to
data/hrrr/hrrr_<cycle>_tcdc.npz with the HRRR grid's own latitudes and longitudes. Used for the site's sky icons
until WOOF's own cloud fraction is in the run's extract (scripts/add_sky_to_site.py).
"""
import sys, json, urllib.request, concurrent.futures as cf
from pathlib import Path
import numpy as np
import eccodes

ROOT = Path(__file__).resolve().parents[1]
cyc, nh = sys.argv[1], int(sys.argv[2])
ymd, hh = cyc[:10].replace("-", ""), cyc[11:13]
BASE = f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{ymd}/conus/hrrr.t{hh}z.wrfsfcf"
LAT0, LAT1, LON0, LON1, PAD = 35.31, 36.39, -107.00, -105.07, 0.12
UA = {"User-Agent": "Mozilla/5.0 (research script)"}

def get(url, rng=None):
    h = dict(UA)
    if rng: h["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120).read()

def one(f):
    rec = [l.split(":") for l in get(f"{BASE}{f:02d}.grib2.idx").decode().strip().splitlines()]
    for i, r in enumerate(rec):
        if r[3] == "TCDC" and r[4] == "entire atmosphere":
            end = int(rec[i + 1][1]) - 1 if i + 1 < len(rec) else None
            return f, get(f"{BASE}{f:02d}.grib2", (int(r[1]), end))
    raise RuntimeError(f"no TCDC in f{f:02d}")

crop = None
def decode(buf):
    global crop
    gid = eccodes.codes_new_from_message(buf)
    try:
        ni, nj = eccodes.codes_get(gid, "Ni"), eccodes.codes_get(gid, "Nj")
        vals = eccodes.codes_get_values(gid).reshape(nj, ni)
        if crop is None:
            lat = eccodes.codes_get_array(gid, "latitudes").reshape(nj, ni)
            lon = eccodes.codes_get_array(gid, "longitudes").reshape(nj, ni)
            lon = np.where(lon > 180, lon - 360, lon)
            m = (lat > LAT0 - PAD) & (lat < LAT1 + PAD) & (lon > LON0 - PAD * 1.3) & (lon < LON1 + PAD * 1.3)
            jj, ii = np.where(m)
            crop = (slice(jj.min(), jj.max() + 1), slice(ii.min(), ii.max() + 1), lat, lon)
        return vals[crop[0], crop[1]].astype("float32")
    finally:
        eccodes.codes_release(gid)

with cf.ThreadPoolExecutor(8) as ex:
    raw = dict(ex.map(one, range(nh + 1)))
tcdc = np.stack([decode(raw[f]) for f in range(nh + 1)])
lat, lon = crop[2][crop[0], crop[1]], crop[3][crop[0], crop[1]]
dst = ROOT / "data" / "hrrr" / f"hrrr_{ymd}{hh}_tcdc.npz"
dst.parent.mkdir(parents=True, exist_ok=True)
np.savez_compressed(dst, lat=lat.astype("float32"), lon=lon.astype("float32"), tcdc=tcdc,
                    meta=json.dumps({"cycle": cyc, "hours": nh, "source": BASE + "NN.grib2", "field": "TCDC entire atmosphere", "units": "%"}))
print("saved", dst, dst.stat().st_size, "shape", tcdc.shape, "range", float(np.nanmin(tcdc)), float(np.nanmax(tcdc)),
      "domain mean by 6 h", [round(float(np.nanmean(tcdc[f])), 1) for f in range(0, nh + 1, 6)])
