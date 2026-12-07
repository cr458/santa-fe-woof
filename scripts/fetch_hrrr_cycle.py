#!/usr/bin/env python3
"""Fetch one HRRR cycle's surface fields for the Santa Fe 1 km domain, cropped, as one small .npz.

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/fetch_hrrr_cycle.py 2026-12-05T18 48

Public AWS bucket noaa-hrrr-bdp-pds (wrfsfcf files), byte ranges from each file's .idx so only these records are
downloaded: 2 m TMP, the hourly-max 10 m WIND, run-total ASNOW, and HGT (surface, f00 only). Records are decoded
with eccodes, cropped to the domain plus a margin, and written to data/hrrr/hrrr_<cycle>_sfc.npz with the HRRR
grid's own latitudes and longitudes (regridding happens in woof_to_site.py).
"""
import io, sys, json, urllib.request, concurrent.futures as cf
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

def records(f):
    lines = get(f"{BASE}{f:02d}.grib2.idx").decode().strip().splitlines()
    rec = [l.split(":") for l in lines]
    out = []
    for i, r in enumerate(rec):
        start = int(r[1]); end = int(rec[i + 1][1]) - 1 if i + 1 < len(rec) else None
        out.append((":".join(r[3:]), start, end))
    return out

def want(f, name):
    var, lev, step = (name.split(":") + ["", "", ""])[:3]
    if var == "TMP" and lev == "2 m above ground": return "t2"
    if f > 0 and var == "WIND" and lev == "10 m above ground" and step == f"{f-1}-{f} hour max fcst": return "wmax"
    if f > 0 and var == "ASNOW" and lev == "surface" and step in (f"0-{f} hour acc fcst", f"0-{f // 24} day acc fcst" if f % 24 == 0 else "-"): return "asnow"
    if f == 0 and var == "HGT" and lev == "surface": return "hgt"
    return None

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

def one(f):
    got = {}
    for name, a, b in records(f):
        k = want(f, name)
        if k: got[k] = get(f"{BASE}{f:02d}.grib2", (a, b))
    return f, got

raw = {}
with cf.ThreadPoolExecutor(8) as ex:
    for f, got in ex.map(one, range(nh + 1)):
        raw[f] = got
        print(f"f{f:02d}", sorted(got), flush=True)
out = {k: [] for k in ["t2", "wmax", "asnow"]}
for f in range(nh + 1):
    g = raw[f]
    out["t2"].append(decode(g["t2"]))
    if f == 0:
        hgt = decode(g["hgt"]); out["wmax"].append(np.full_like(hgt, np.nan)); out["asnow"].append(np.zeros_like(hgt))
    else:
        out["wmax"].append(decode(g["wmax"])); out["asnow"].append(decode(g["asnow"]))
lat, lon = crop[2][crop[0], crop[1]], crop[3][crop[0], crop[1]]
dst = ROOT / "data" / "hrrr" / f"hrrr_{ymd}{hh}_sfc.npz"
np.savez_compressed(dst, lat=lat.astype("float32"), lon=lon.astype("float32"), hgt=hgt,
                    t2=np.stack(out["t2"]), wmax=np.stack(out["wmax"]), asnow=np.stack(out["asnow"]),
                    meta=json.dumps({"cycle": cyc, "hours": nh, "source": BASE + "NN.grib2",
                                     "units": {"t2": "K", "wmax": "m/s, max over the past hour", "asnow": "m, since run start", "hgt": "m"}}))
print("saved", dst, dst.stat().st_size, "shape", lat.shape)
