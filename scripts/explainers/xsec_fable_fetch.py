"""Fetch HRRR native-level 3D fields for the cross-section explainers, cropped to the WOOF 1 km domain.

    /home/christopherren/sw_rain_2026/.venv_grib/bin/python -I scripts/explainers/xsec_fable_fetch.py 14 [8 4]
    ... xsec_fable_fetch.py sfc 14 [8 4]      (afterwards: model terrain, surface pressure, 2 m temperature)

For each forecast hour of the 00 UTC 6 Dec 2026 cycle it reads the .idx, downloads only the byte ranges of the wanted
fields on the 50 native hybrid levels (8 parallel ranged GETs), decodes each message with ecCodes, crops it to the
1 km domain plus 3 HRRR cells, and writes one npz into data/raw/hrrr_nat_fable/. The whole-CONUS messages are never
written to disk. Nothing is executed from the downloads.
"""
from __future__ import annotations

import json
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import eccodes
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "data" / "raw" / "hrrr_nat_fable"
CYCLE = "20261206"
URL = "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{d}/conus/hrrr.t00z.wrfnatf{h:02d}.grib2"
VARS = ["PRES", "HGT", "TMP", "SPFH", "UGRD", "VGRD", "VVEL", "CLMR", "CIMIXR", "RWMR", "SNMR", "GRLE"]
NLEV = 50
UA = {"User-Agent": "python-urllib"}
PAD = 3                                                   # HRRR cells beyond the 1 km domain


def get(url, rng=None):
    h = dict(UA)
    if rng:
        h["Range"] = f"bytes={rng[0]}-{rng[1]}"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120) as r:
                return r.read()
        except Exception:  # noqa: BLE001
            if attempt == 3:
                raise


def decode(buf, want_ll=False):
    gid = eccodes.codes_new_from_message(buf)
    try:
        ni, nj = eccodes.codes_get(gid, "Ni"), eccodes.codes_get(gid, "Nj")
        v = eccodes.codes_get_values(gid).reshape(nj, ni)
        if want_ll:
            lat = eccodes.codes_get_array(gid, "latitudes").reshape(nj, ni)
            lon = eccodes.codes_get_array(gid, "longitudes").reshape(nj, ni)
            return v, lat, (lon + 180) % 360 - 180
        return v
    finally:
        eccodes.codes_release(gid)


def surface(hours):
    """Model terrain and surface pressure on the same crop (from the same wrfnat file)."""
    for h in hours:
        url = URL.format(d=CYCLE, h=h)
        rows = [r.split(":") for r in get(url + ".idx").decode().strip().splitlines()]
        offs = [int(r[1]) for r in rows]
        crop = json.loads(str(np.load(OUT / f"hrrr_nat_2026120600_f{h:02d}.npz")["meta"]))["crop"]
        out = {}
        for n, r in enumerate(rows):
            if (r[3], r[4]) in (("HGT", "surface"), ("PRES", "surface"), ("TMP", "2 m above ground")):
                v = decode(get(url, (offs[n], offs[n + 1] - 1)))
                out[f"{r[3]}_{r[4].split()[0]}"] = v[crop["j0"]:crop["j1"], crop["i0"]:crop["i1"]].astype(np.float32)
        assert set(out) == {"HGT_surface", "PRES_surface", "TMP_2"}, list(out)
        np.savez_compressed(OUT / f"hrrr_nat_2026120600_f{h:02d}_sfc.npz", **out)
        print("surface", h, {k: v.shape for k, v in out.items()}, flush=True)


def main():
    if sys.argv[1:2] == ["sfc"]:
        return surface([int(a) for a in sys.argv[2:]])
    hours = [int(a) for a in sys.argv[1:]] or [14]
    OUT.mkdir(parents=True, exist_ok=True)
    st = np.load(ROOT / "pilot" / "overnight" / "t1-bref" / "t1-bref_d01_static.npz")
    la, lo = st["XLAT"], st["XLONG"]
    for h in hours:
        url = URL.format(d=CYCLE, h=h)
        idx = get(url + ".idx").decode()
        (OUT / f"hrrr.t00z.wrfnatf{h:02d}.grib2.idx").write_text(idx)
        rows = [r.split(":") for r in idx.strip().splitlines()]
        offs = [int(r[1]) for r in rows]
        jobs = []
        for n, r in enumerate(rows):
            lev = r[4].split(" hybrid level")
            if len(lev) == 2 and r[3] in VARS and int(lev[0]) <= NLEV:
                jobs.append((r[3], int(lev[0]), offs[n], offs[n + 1] - 1))
        assert len(jobs) == len(VARS) * NLEV, len(jobs)
        first = decode(get(url, jobs[0][2:]), want_ll=True)
        _, lat, lon = first
        m = (lat >= la.min()) & (lat <= la.max()) & (lon >= lo.min()) & (lon <= lo.max())
        jj, ii = np.where(m)
        j0, j1, i0, i1 = jj.min() - PAD, jj.max() + PAD + 1, ii.min() - PAD, ii.max() + PAD + 1
        out = {v: np.zeros((NLEV, j1 - j0, i1 - i0), np.float32) for v in VARS}
        nbytes = [0]

        def one(job):
            v, k, a, b = job
            buf = get(url, (a, b))
            nbytes[0] += len(buf)
            out[v][k - 1] = decode(buf)[j0:j1, i0:i1]

        with ThreadPoolExecutor(8) as ex:
            list(ex.map(one, jobs))
        meta = dict(url=url, cycle="2026-12-06T00", fhour=h, vars=VARS, levels="native hybrid 1..50 (1 = lowest)",
                    crop=dict(j0=int(j0), j1=int(j1), i0=int(i0), i1=int(i1)), bytes_downloaded=nbytes[0],
                    units=dict(PRES="Pa", HGT="gpm", TMP="K", SPFH="kg/kg", UGRD="m/s grid-relative",
                               VGRD="m/s grid-relative", VVEL="Pa/s", CLMR="kg/kg", CIMIXR="kg/kg", RWMR="kg/kg",
                               SNMR="kg/kg", GRLE="kg/kg"))
        f = OUT / f"hrrr_nat_2026120600_f{h:02d}.npz"
        np.savez_compressed(f, lat=lat[j0:j1, i0:i1].astype(np.float32), lon=lon[j0:j1, i0:i1].astype(np.float32),
                            meta=json.dumps(meta), **out)
        print(f, out["TMP"].shape, f"{nbytes[0] / 1e6:.0f} MB fetched", flush=True)


if __name__ == "__main__":
    main()
