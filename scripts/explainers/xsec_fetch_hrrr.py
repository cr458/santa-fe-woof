#!/usr/bin/env python3
"""Fetch HRRR native-level (hybrid) 3D fields for the cross-section explainers, cropped to the WOOF 1 km domain.

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/explainers/xsec_fetch_hrrr.py 2026-12-06T00 14
    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/explainers/xsec_fetch_hrrr.py 2026-12-06T00 4 35
(the optional third argument caps the HGT/PRES/TMP levels too, to keep the raw download small)

Public AWS bucket noaa-hrrr-bdp-pds, wrfnatfFF files. Only the records listed below are downloaded, by byte range from
each file's .idx:
  levels 1-50:  HGT, PRES, TMP          (so the level geometry and temperature reach the model top)
  levels 1-35:  UGRD, VGRD, VVEL, SPFH, CLMR, CIMIXR, RWMR, SNMR, GRLE
  surface:      HGT, PRES
The raw records are concatenated (still valid GRIB2) in data/raw/hrrr_nat/ and decoded with eccodes; each field is
cropped to the 1 km domain plus a margin and written, with the HRRR grid's own latitudes and longitudes, to
data/explainers/xsec/hrrr_nat_<cycle>_f<FF>.npz. Nothing is regridded here.
"""
import concurrent.futures as cf
import json
import sys
import urllib.request
from pathlib import Path

import eccodes
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "raw" / "hrrr_nat"
OUT = ROOT / "data" / "explainers" / "xsec"
UA = {"User-Agent": "Mozilla/5.0 (research script)"}
# the WOOF 1 km domain (t1-bref d01 XLAT/XLONG extremes) plus a margin of about two HRRR cells
D01 = np.load(ROOT / "pilot" / "overnight" / "t1-bref" / "t1-bref_d01_static.npz")
LAT0, LAT1 = float(D01["XLAT"].min()) - .08, float(D01["XLAT"].max()) + .08
LON0, LON1 = float(D01["XLONG"].min()) - .1, float(D01["XLONG"].max()) + .1
FULL = {"HGT", "PRES", "TMP"}
LOW = {"UGRD", "VGRD", "VVEL", "SPFH", "CLMR", "CIMIXR", "RWMR", "SNMR", "GRLE"}
NLOW = 35


def get(url, rng=None):
    h = dict(UA)
    if rng:
        h["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=180).read()


def main():
    cyc, fh = sys.argv[1], int(sys.argv[2])
    nfull = int(sys.argv[3]) if len(sys.argv) > 3 else 50
    ymd, hh = cyc[:10].replace("-", ""), cyc[11:13]
    url = f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{ymd}/conus/hrrr.t{hh}z.wrfnatf{fh:02d}.grib2"
    RAW.mkdir(parents=True, exist_ok=True)
    OUT.mkdir(parents=True, exist_ok=True)
    idx_f = RAW / f"hrrr.t{hh}z.wrfnatf{fh:02d}.grib2.idx"
    if not idx_f.exists():
        idx_f.write_bytes(get(url + ".idx"))
    rec = [l.split(":") for l in idx_f.read_text().strip().splitlines()]
    want = []
    for i, r in enumerate(rec):
        var, lev = r[3], r[4]
        a, b = int(r[1]), (int(rec[i + 1][1]) - 1 if i + 1 < len(rec) else None)
        if lev.endswith("hybrid level"):
            k = int(lev.split()[0])
            if (var in FULL and k <= nfull) or (var in LOW and k <= NLOW):
                want.append((var, k, a, b))
        elif lev == "surface" and var in ("HGT", "PRES") and r[5].strip() in ("anl", f"{fh} hour fcst"):
            want.append((var, 0, a, b))
    assert len(want) == 3 * nfull + len(LOW) * NLOW + 2, len(want)
    raw_f = RAW / f"hrrr.t{hh}z.wrfnatf{fh:02d}.subset.grib2"
    if raw_f.exists():
        blob = raw_f.read_bytes()
        sizes = json.loads((RAW / (raw_f.name + ".json")).read_text())
    else:
        with cf.ThreadPoolExecutor(8) as ex:
            bufs = list(ex.map(lambda w: get(url, (w[2], w[3])), want))
        blob = b"".join(bufs)
        sizes = [len(b) for b in bufs]
        raw_f.write_bytes(blob)
        (RAW / (raw_f.name + ".json")).write_text(json.dumps(sizes))
    print(f"{raw_f}: {len(blob) / 1e6:.1f} MB, {len(want)} records", flush=True)
    crop = None
    fields = {}
    off = 0
    for (var, k, _, _), n in zip(want, sizes):
        gid = eccodes.codes_new_from_message(blob[off:off + n])
        off += n
        try:
            assert eccodes.codes_get(gid, "shortName") is not None
            ni, nj = eccodes.codes_get(gid, "Ni"), eccodes.codes_get(gid, "Nj")
            vals = eccodes.codes_get_values(gid).reshape(nj, ni)
            if crop is None:
                lat = eccodes.codes_get_array(gid, "latitudes").reshape(nj, ni)
                lon = eccodes.codes_get_array(gid, "longitudes").reshape(nj, ni)
                lon = np.where(lon > 180, lon - 360, lon)
                m = (lat > LAT0) & (lat < LAT1) & (lon > LON0) & (lon < LON1)
                jj, ii = np.where(m)
                crop = (slice(jj.min(), jj.max() + 1), slice(ii.min(), ii.max() + 1))
                fields["lat"], fields["lon"] = lat[crop].astype("f8"), lon[crop].astype("f8")
                valid = f"{eccodes.codes_get(gid, 'validityDate')} {eccodes.codes_get(gid, 'validityTime'):04d}"
        finally:
            eccodes.codes_release(gid)
        fields.setdefault(var, {})[k] = vals[crop].astype("f4")
    out = {"lat": fields["lat"], "lon": fields["lon"]}
    for var in sorted(FULL | LOW):
        ks = sorted(k for k in fields[var] if k > 0)
        assert ks == list(range(1, len(ks) + 1)), (var, ks)
        out[var] = np.stack([fields[var][k] for k in ks])
    out["HGT_sfc"], out["PRES_sfc"] = fields["HGT"][0], fields["PRES"][0]
    meta = dict(cycle=cyc, fhour=fh, valid_utc=valid, source=url, records=len(want), raw_mb=round(len(blob) / 1e6, 1),
                crop_rows_cols=[int(crop[0].start), int(crop[0].stop), int(crop[1].start), int(crop[1].stop)],
                units=dict(HGT="m (geopotential height of the hybrid mass level)", PRES="Pa", TMP="K", UGRD="m/s",
                           VGRD="m/s", VVEL="Pa/s", SPFH="kg/kg", CLMR="kg/kg", CIMIXR="kg/kg", RWMR="kg/kg",
                           SNMR="kg/kg", GRLE="kg/kg"),
                winds="HRRR grid-relative (Lambert, lon_0 -97.5, lat_1 = lat_2 = 38.5)")
    f = OUT / f"hrrr_nat_{cyc[:10].replace('-', '')}{hh}_f{fh:02d}.npz"
    np.savez_compressed(f, meta=json.dumps(meta), **out)
    print(f, {k: v.shape for k, v in out.items()}, meta["valid_utc"], flush=True)


if __name__ == "__main__":
    main()
