#!/usr/bin/env python3
"""HRRR 10 m wind (UGRD, VGRD) for one forecast hour, cropped to the Santa Fe 1 km domain, for the wind resolution
comparison (make_wind.py).

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/nest_stills/fetch_hrrr_wind.py \
        2026-12-06T00 14 data/raw/hrrr_wind data/nest_stills/hrrr_wind10m_2026120600_f14.npz

Public AWS bucket noaa-hrrr-bdp-pds, the wrfsfcfNN file. Only the two records are downloaded, by the byte ranges in
the file's .idx. The .idx and the two GRIB2 messages are kept, as downloaded, in the download directory (argument 3).
They are decoded with eccodes; the crop uses the same box as scripts/fetch_hrrr_cycle.py.

HRRR writes its winds relative to its own grid (resolutionAndComponentFlags: uvRelativeToGrid = 1). This script
keeps them grid-relative and records the flag; make_wind.py rotates them to earth-relative with HRRR's own
projection.
"""
import json
import sys
import urllib.request
from pathlib import Path

import eccodes
import numpy as np

cyc, fh, dl, dst = sys.argv[1], int(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
ymd, hh = cyc[:10].replace("-", ""), cyc[11:13]
URL = f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{ymd}/conus/hrrr.t{hh}z.wrfsfcf{fh:02d}.grib2"
LAT0, LAT1, LON0, LON1, PAD = 35.31, 36.39, -107.00, -105.07, 0.12
UA = {"User-Agent": "Mozilla/5.0 (research script)"}


def get(url, rng=None):
    h = dict(UA)
    if rng:
        h["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120).read()


dl.mkdir(parents=True, exist_ok=True)
idx = get(URL + ".idx")
(dl / f"hrrr.t{hh}z.wrfsfcf{fh:02d}.grib2.idx").write_bytes(idx)
rec = [ln.split(":") for ln in idx.decode().strip().splitlines()]
got = {}
for i, r in enumerate(rec):
    name = ":".join(r[3:])
    var, lev, step = (r[3:] + ["", "", ""])[:3]
    if var in ("UGRD", "VGRD") and lev == "10 m above ground" and step == f"{fh} hour fcst":
        a, b = int(r[1]), int(rec[i + 1][1]) - 1
        buf = get(URL, (a, b))
        assert len(buf) == b - a + 1, (name, len(buf), b - a + 1)
        (dl / f"{var}_10m_f{fh:02d}.grib2").write_bytes(buf)
        got[var] = (buf, name, a, b)
assert sorted(got) == ["UGRD", "VGRD"], sorted(got)

out, meta = {}, {"cycle": cyc, "forecast_hour": fh, "source": URL, "records": {}}
crop = None
for var, (buf, name, a, b) in got.items():
    gid = eccodes.codes_new_from_message(buf)
    try:
        ni, nj = eccodes.codes_get(gid, "Ni"), eccodes.codes_get(gid, "Nj")
        vals = eccodes.codes_get_values(gid).reshape(nj, ni)
        rel = int(eccodes.codes_get(gid, "uvRelativeToGrid"))
        info = {k: eccodes.codes_get(gid, k) for k in ("shortName", "typeOfLevel", "level", "stepRange", "units",
                                                        "dataDate", "dataTime", "gridType")}
        if crop is None:
            lat = eccodes.codes_get_array(gid, "latitudes").reshape(nj, ni)
            lon = eccodes.codes_get_array(gid, "longitudes").reshape(nj, ni)
            lon = np.where(lon > 180, lon - 360, lon)
            m = (lat > LAT0 - PAD) & (lat < LAT1 + PAD) & (lon > LON0 - PAD * 1.3) & (lon < LON1 + PAD * 1.3)
            jj, ii = np.where(m)
            crop = (slice(jj.min(), jj.max() + 1), slice(ii.min(), ii.max() + 1), lat, lon)
            meta["grid"] = {k: eccodes.codes_get(gid, k) for k in ("LaDInDegrees", "LoVInDegrees", "Latin1InDegrees",
                                                                    "Latin2InDegrees", "DxInMetres", "DyInMetres")}
        out[var] = vals[crop[0], crop[1]].astype("float32")
        meta["records"][var] = dict(idx_line=name, bytes=[a, b], uvRelativeToGrid=rel, **{k: str(v) for k, v in
                                                                                           info.items()})
    finally:
        eccodes.codes_release(gid)
lat, lon = crop[2][crop[0], crop[1]], crop[3][crop[0], crop[1]]
dst.parent.mkdir(parents=True, exist_ok=True)
np.savez_compressed(dst, lat=lat.astype("float32"), lon=lon.astype("float32"), u=out["UGRD"], v=out["VGRD"],
                    meta=json.dumps(meta))
print(json.dumps(meta, indent=1))
print("saved", dst, dst.stat().st_size, "shape", lat.shape)
