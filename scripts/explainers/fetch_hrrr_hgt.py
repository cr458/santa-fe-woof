"""Fetch one HRRR surface-height (HGT) field for the resolution-ladder explainer, cropped to northern New Mexico.

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/explainers/fetch_hrrr_hgt.py

Public AWS bucket noaa-hrrr-bdp-pds, cycle 00 UTC 6 Dec 2026 (5 pm MST Sat 5 Dec), wrfsfcf00. Only the
"HGT:surface" record is downloaded, by the byte range in the file's .idx. The raw GRIB2 record goes to
data/raw/hrrr_hgt/ (untrusted download, its own directory); the decoded crop, with the HRRR grid's own latitudes and
longitudes, goes to data/explainers/hrrr_hgt_nm.npz. Generic user agent; no personal details are sent.
"""
import json
import sys
import urllib.request
from pathlib import Path

import eccodes
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "hrrr_hgt"
OUT = ROOT / "data" / "explainers" / "hrrr_hgt_nm.npz"
URL = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.20261206/conus/hrrr.t00z.wrfsfcf00.grib2"
UA = {"User-Agent": "Mozilla/5.0 (research script)"}
LAT0, LAT1, LON0, LON1 = 33.6, 38.0, -110.2, -101.6          # generous: the ladder's widest view is inside this


def get(url, rng=None):
    h = dict(UA)
    if rng:
        h["Range"] = f"bytes={rng[0]}-{rng[1]}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120).read()


def main():
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    idx = get(URL + ".idx").decode()
    (RAW / "hrrr.t00z.wrfsfcf00.grib2.idx").write_text(idx)
    rec = [ln.split(":") for ln in idx.strip().splitlines()]
    hits = [i for i, r in enumerate(rec) if r[3] == "HGT" and r[4] == "surface"]
    assert len(hits) == 1, hits
    i = hits[0]
    a, b = int(rec[i][1]), int(rec[i + 1][1]) - 1
    buf = get(URL, (a, b))
    assert len(buf) == b - a + 1, (len(buf), a, b)
    f = RAW / "hrrr.t00z.wrfsfcf00.HGT_surface.grib2"
    f.write_bytes(buf)
    gid = eccodes.codes_new_from_message(buf)
    try:
        assert eccodes.codes_get(gid, "shortName") in ("orog", "h", "gh"), eccodes.codes_get(gid, "shortName")
        ni, nj = eccodes.codes_get(gid, "Ni"), eccodes.codes_get(gid, "Nj")
        vals = eccodes.codes_get_values(gid).reshape(nj, ni)
        lat = eccodes.codes_get_array(gid, "latitudes").reshape(nj, ni)
        lon = eccodes.codes_get_array(gid, "longitudes").reshape(nj, ni)
        grid = {k: eccodes.codes_get(gid, k) for k in ("gridType", "DxInMetres", "DyInMetres", "Latin1InDegrees",
                                                           "Latin2InDegrees", "LoVInDegrees", "LaDInDegrees")}
    finally:
        eccodes.codes_release(gid)
    lon = np.where(lon > 180, lon - 360, lon)
    m = (lat > LAT0) & (lat < LAT1) & (lon > LON0) & (lon < LON1)
    jj, ii = np.where(m)
    sl = (slice(jj.min(), jj.max() + 1), slice(ii.min(), ii.max() + 1))
    meta = dict(source=URL, record=":".join(rec[i][3:]), bytes=[a, b], grid=grid, crop_rows=[int(jj.min()), int(jj.max())],
                crop_cols=[int(ii.min()), int(ii.max())], full_shape=[nj, ni], units="m")
    np.savez_compressed(OUT, lat=lat[sl].astype("float32"), lon=lon[sl].astype("float32"),
                        hgt=vals[sl].astype("float32"), meta=json.dumps(meta))
    print(json.dumps(meta), vals[sl].shape, float(vals[sl].min()), float(vals[sl].max()))


if __name__ == "__main__":
    sys.exit(main())
