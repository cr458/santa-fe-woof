#!/usr/bin/env python3
"""Did HRRR (3 km) forecast a rotating storm near Santa Fe for the EF1 tornado of Saturday 24 Oct 2026, and what
did radar see?  Fetch, decode and score; the figures are made by the fig_*.py scripts beside this one.

    PY="/home/christopherren/sw_rain_2026/.venv/bin/python -I"
    $PY scripts/tornado/hrrr_check.py fetch-hrrr  <raw_dir> <data_dir>
    $PY scripts/tornado/hrrr_check.py fetch-mrms  <raw_dir> <data_dir>
    $PY scripts/tornado/hrrr_check.py fetch-obs   <raw_dir> <data_dir>
    $PY scripts/tornado/hrrr_check.py analyze     <data_dir>

raw_dir  = /home/christopherren/santa_fe_woof/data/raw/tornado   (downloads only, treated as untrusted)
data_dir = /home/christopherren/santa_fe_woof/data/tornado       (decoded crops, scores; JSON + npz)

Sources (public, anonymous, generic user agent):
- HRRR wrfsfcf GRIB2, noaa-hrrr-bdp-pds; only the records named in RULES, by byte range from each file's .idx.
- MRMS GRIB2, noaa-mrms-pds (CONUS/<product>/<YYYYMMDD>/MRMS_<product>_<YYYYMMDD-HHMMSS>.grib2.gz).
- SPC storm reports (spc.noaa.gov/climo/reports) and day-1 outlook polygons (spc.noaa.gov/products/outlook/archive).
- ABQ 00 UTC sounding: IEM RAOB JSON; University of Wyoming text list for its computed indices (cross-check).

All times inside are UTC (datetime, tz-aware); figures and the report convert to MDT (UTC-6 on 24 Oct 2026).
"""
from __future__ import annotations

import concurrent.futures as cf
import gzip
import io
import json
import math
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

UTC = timezone.utc
MDT = timezone(timedelta(hours=-6), "MDT")
UA = {"User-Agent": "Mozilla/5.0 (research script)"}

# ------------------------------------------------------------------------------------------------ event (NWS ABQ survey)
PATH_START = (35.6339, -105.9786)          # lat, lon; 7:00 pm MDT
PATH_END = (35.6552, -105.9758)            # 7:08 pm MDT
T_START = datetime(2026, 10, 25, 1, 0, tzinfo=UTC)
T_END = datetime(2026, 10, 25, 1, 8, tzinfo=UTC)
ABQ = (35.0389, -106.6219)                 # KABQ upper-air site (Albuquerque Sunport)
SEARCH_KM = 25.0

# ------------------------------------------------------------------------------------------------ crop (generous: storm origin)
LAT0, LAT1, LON0, LON1 = 33.9, 37.4, -107.8, -104.0

# ------------------------------------------------------------------------------------------------ HRRR selection
CYCLES = [datetime(2026, 10, 24, h, tzinfo=UTC) for h in range(15, 24)] + [datetime(2026, 10, 25, 0, tzinfo=UTC)]
V = lambda d, h: datetime(2026, 10, d, h, tzinfo=UTC)               # noqa: E731
UH_VALID = [V(25, 0), V(25, 1), V(25, 2), V(25, 3)]                  # hourly-max windows 5-6, 6-7, 7-8, 8-9 pm MDT
UH_LITE_VALID = [V(24, 23)]                                          # 4-5 pm: 2-5 km UH only, for storm origin
ENV_VALID = [V(24, 23), V(25, 0), V(25, 1), V(25, 2)]               # 5, 6, 7, 8 pm MDT (instantaneous)

# key -> (var, level, kind); kind "max" = hourly max over the previous hour, "inst" = instantaneous
UH_SET = {
    "uh25": ("MXUPHL", "5000-2000 m above ground", "max"),
    "uh25min": ("MNUPHL", "5000-2000 m above ground", "min"),
    "uh03": ("MXUPHL", "3000-0 m above ground", "max"),
    "uh02": ("MXUPHL", "2000-0 m above ground", "max"),
    "vort01": ("RELV", "1000-0 m above ground", "max"),
    "maxuvv": ("MAXUVV", "100-1000 mb above ground", "max"),
    "refc": ("REFC", "entire atmosphere", "inst"),
}
UH_LITE = {k: UH_SET[k] for k in ("uh25", "uh03")}
ENV_SET = {
    "mlcape": ("CAPE", "90-0 mb above ground", "inst"),
    "mlcin": ("CIN", "90-0 mb above ground", "inst"),
    "mucape": ("CAPE", "255-0 mb above ground", "inst"),
    "sbcape": ("CAPE", "surface", "inst"),
    "sbcin": ("CIN", "surface", "inst"),
    "srh01": ("HLCY", "1000-0 m above ground", "inst"),
    "srh03": ("HLCY", "3000-0 m above ground", "inst"),
    "shr06u": ("VUCSH", "0-6000 m above ground", "inst"),
    "shr06v": ("VVCSH", "0-6000 m above ground", "inst"),
    "lcl_hgt": ("HGT", "level of adiabatic condensation from sfc", "inst"),
}
SLOW_ENV = ("shr06u", "shr06v", "lcl_hgt")                          # slowly varying and costly: 6 and 7 pm only
SLOW_VALID = [V(25, 0), V(25, 1)]
BUDGET_BYTES = 900e6


def hrrr_url(cyc: datetime, f: int) -> str:
    return (f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{cyc:%Y%m%d}/conus/"
            f"hrrr.t{cyc:%H}z.wrfsfcf{f:02d}.grib2")


def get(url: str, rng: tuple[int, int | None] | None = None, tries: int = 4) -> bytes:
    h = dict(UA)
    if rng:
        h["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
    for k in range(tries):
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=120).read()
        except Exception as e:  # noqa: BLE001
            if k == tries - 1:
                raise
            print(f"retry {k + 1} {url}: {e}", flush=True)
            time.sleep(2 + 3 * k)
    raise RuntimeError


def idx_records(cyc: datetime, f: int):
    lines = get(hrrr_url(cyc, f) + ".idx").decode().strip().splitlines()
    rec = [ln.split(":") for ln in lines]
    out = []
    for i, r in enumerate(rec):
        start = int(r[1])
        end = int(rec[i + 1][1]) - 1 if i + 1 < len(rec) else None
        out.append((r[3], r[4], r[5], start, end))          # var, level, step, byte range
    return out


def step_ok(step: str, kind: str, f: int) -> bool:
    if kind == "inst":
        return step == ("anl" if f == 0 else f"{f} hour fcst")
    return f > 0 and step == f"{f - 1}-{f} hour {'max' if kind == 'max' else 'min'} fcst"


def plan_hrrr():
    """[(cycle, f, valid, key, var, level, step, a, b)] for every record wanted; asserts each one exists once."""
    want = {}                                                    # (cycle, valid) -> {key: spec}
    for cyc in CYCLES:
        for v in UH_VALID + UH_LITE_VALID + ENV_VALID:
            f = int((v - cyc).total_seconds() // 3600)
            if f < 0:
                continue
            s = {}
            if v in UH_VALID:
                s.update(UH_SET)
            if v in UH_LITE_VALID:
                s.update(UH_LITE)
            if v in ENV_VALID:
                s.update({k: x for k, x in ENV_SET.items() if k not in SLOW_ENV or v in SLOW_VALID})
            if cyc == CYCLES[0] and v == ENV_VALID[0]:
                s["hgt"] = ("HGT", "surface", "inst")
            want[(cyc, v)] = s
    jobs = {}
    with cf.ThreadPoolExecutor(8) as ex:
        futs = {ex.submit(idx_records, c, int((v - c).total_seconds() // 3600)): (c, v) for c, v in want}
        for fu in cf.as_completed(futs):
            jobs[futs[fu]] = fu.result()
    plan = []
    for (c, v), spec in sorted(want.items()):
        f = int((v - c).total_seconds() // 3600)
        recs = jobs[(c, v)]
        for key, (var, lev, kind) in spec.items():
            if kind != "inst" and f == 0:
                continue                                         # no hourly-max window in an analysis file
            hits = [r for r in recs if r[0] == var and r[1] == lev and step_ok(r[2], kind, f)]
            assert len(hits) == 1, (c, f, key, var, lev, kind, hits)
            _, _, step, a, b = hits[0]
            plan.append((c, f, v, key, var, lev, step, a, b))
    return plan


def crop_index(lat, lon):
    m = (lat >= LAT0) & (lat <= LAT1) & (lon >= LON0) & (lon <= LON1)
    jj, ii = np.where(m)
    return slice(jj.min(), jj.max() + 1), slice(ii.min(), ii.max() + 1)


def fetch_hrrr(raw: Path, data: Path):
    import gribberish
    raw = raw / "hrrr"
    raw.mkdir(parents=True, exist_ok=True)
    plan = plan_hrrr()
    total = sum(b - a + 1 for *_, a, b in plan)
    print(f"{len(plan)} HRRR records, {total / 1e6:.1f} MB", flush=True)
    assert total < BUDGET_BYTES, total

    def dl(p):
        c, f, v, key, var, lev, step, a, b = p
        fn = raw / f"hrrr.{c:%Y%m%d}.t{c:%H}z.f{f:02d}.{key}.grib2"
        if not (fn.exists() and fn.stat().st_size == b - a + 1):
            buf = get(hrrr_url(c, f), (a, b))
            assert len(buf) == b - a + 1 and buf[:4] == b"GRIB", (fn, len(buf))
            fn.write_bytes(buf)
        return p, fn

    files = []
    with cf.ThreadPoolExecutor(8) as ex:
        for i, (p, fn) in enumerate(ex.map(dl, plan)):
            files.append((p, fn))
            if i % 50 == 0:
                print(f"  {i + 1}/{len(plan)} {fn.name}", flush=True)
    # decode
    sl, grid = None, None
    by_cycle = {}
    for (c, f, v, key, var, lev, step, a, b), fn in files:
        m = gribberish.parse_grib_message(fn.read_bytes(), 0)
        md = m.metadata
        assert md.var_abbrev == var, (fn, md.var_abbrev, var)
        ny, nx = md.grid_shape
        if sl is None:
            lat, lon = [np.asarray(x).reshape(ny, nx) for x in md.latlng()]
            lon = np.where(lon > 180, lon - 360, lon)
            sl = crop_index(lat, lon)
            x, y = [np.asarray(t) for t in md.xy()]
            grid = dict(lat=lat[sl].astype("f8"), lon=lon[sl].astype("f8"), x=x[sl[1]], y=y[sl[0]], proj=md.proj)
        vals = m.data().reshape(ny, nx)[sl].astype("f4")
        if md.forecast_date_end is not None and var in ("MXUPHL", "MNUPHL", "RELV", "MAXUVV"):
            assert md.forecast_date_end == v, (fn, md.forecast_date_end, v)
        by_cycle.setdefault(c, {}).setdefault(key, {})[v] = (vals, f"{var}:{lev}:{step}", md.units)
    data.mkdir(parents=True, exist_ok=True)
    hgt = by_cycle[CYCLES[0]]["hgt"][ENV_VALID[0]][0]
    for c, fields in by_cycle.items():
        out, meta = {}, {}
        for key, per_v in fields.items():
            if key == "hgt":
                continue
            valid = sorted(per_v)
            arr = np.stack([per_v[v][0] for v in valid])
            out[key] = arr
            out[key + "_valid"] = np.array([v.timestamp() for v in valid])
            meta[key] = {"grib": sorted({per_v[v][1] for v in valid}), "units": per_v[valid[0]][2]}
        out.update(lat=grid["lat"], lon=grid["lon"], x=grid["x"], y=grid["y"], hgt=hgt)
        np.savez_compressed(data / f"hrrr_{c:%Y%m%d%H}.npz", **out)
        (data / f"hrrr_{c:%Y%m%d%H}.json").write_text(json.dumps(
            {"cycle_utc": c.isoformat(), "proj": grid["proj"], "fields": meta,
             "source": "noaa-hrrr-bdp-pds wrfsfcf byte ranges"}, indent=1))
        print(f"wrote hrrr_{c:%Y%m%d%H}.npz {sorted(k for k in out if not k.endswith('_valid'))}", flush=True)
    (data / "hrrr_fetch.json").write_text(json.dumps({"records": len(plan), "bytes": total}, indent=1))


# ------------------------------------------------------------------------------------------------ MRMS
MRMS_BASE = "https://noaa-mrms-pds.s3.amazonaws.com"
# product -> target UTC times (nearest file within tolerance is taken)
_t = lambda d, h, m: datetime(2026, 10, d, h, m, tzinfo=UTC)          # noqa: E731
MRMS_WANT = {
    "MergedReflectivityQCComposite_00.50": [_t(24, 20, 0) + timedelta(minutes=5 * k) for k in range(85)],  # 2-9 pm
    "RotationTrack120min_00.50": [_t(25, 2, 0)],                     # 6-8 pm, 0-2 km AGL
    "RotationTrackML120min_00.50": [_t(25, 2, 0)],                   # 6-8 pm, 3-6 km AGL
    "RotationTrack240min_00.50": [_t(25, 2, 0)],                     # 4-8 pm (origin)
    "RotationTrackML240min_00.50": [_t(25, 2, 0)],
    "RotationTrack360min_00.50": [_t(25, 2, 0)],                     # 2-8 pm
    "RotationTrackML360min_00.50": [_t(25, 2, 0)],
    "RotationTrack30min_00.50": [_t(25, 0, 30), _t(25, 1, 0), _t(25, 1, 30), _t(25, 2, 0)],
    "RotationTrackML30min_00.50": [_t(25, 0, 30), _t(25, 1, 0), _t(25, 1, 30), _t(25, 2, 0)],
    "RotationTrack60min_00.50": [_t(25, 1, 0), _t(25, 2, 0)],
    "RotationTrackML60min_00.50": [_t(25, 1, 0), _t(25, 2, 0)],
    "MergedAzShear_0-2kmAGL_00.50": [_t(25, 0, 40) + timedelta(minutes=2 * k) for k in range(21)],  # 6:40-7:20 pm
}


def s3_list(prefix: str):
    keys, token = [], None
    while True:
        q = {"list-type": "2", "prefix": prefix}
        if token:
            q["continuation-token"] = token
        x = get(f"{MRMS_BASE}/?{urllib.parse.urlencode(q)}").decode()
        keys += [(k, int(s)) for k, s in re.findall(r"<Key>([^<]+)</Key>.*?<Size>(\d+)</Size>", x)]
        m = re.search(r"<NextContinuationToken>([^<]+)</NextContinuationToken>", x)
        if not m:
            return keys
        token = m.group(1)


def mrms_time(key: str) -> datetime:
    s = re.search(r"_(\d{8}-\d{6})\.grib2\.gz$", key).group(1)
    return datetime.strptime(s, "%Y%m%d-%H%M%S").replace(tzinfo=UTC)


def fetch_mrms(raw: Path, data: Path):
    import gribberish
    raw = raw / "mrms"
    raw.mkdir(parents=True, exist_ok=True)
    picks = []
    for prod, targets in MRMS_WANT.items():
        days = sorted({t.strftime("%Y%m%d") for t in targets} | {(t - timedelta(minutes=5)).strftime("%Y%m%d")
                                                                  for t in targets})
        keys = []
        for d in days:
            keys += s3_list(f"CONUS/{prod}/{d}/")
        assert keys, prod
        times = np.array([mrms_time(k).timestamp() for k, _ in keys])
        for t in targets:
            i = int(np.argmin(np.abs(times - t.timestamp())))
            dt = times[i] - t.timestamp()
            tol = 90 if "Composite" in prod or "AzShear" in prod else 60
            if abs(dt) > tol:
                print(f"  no {prod} within {tol}s of {t:%H:%M}Z (nearest {dt:+.0f}s)", flush=True)
                continue
            picks.append((prod, t, keys[i][0], keys[i][1]))
    total = sum(p[3] for p in picks)
    print(f"{len(picks)} MRMS files, {total / 1e6:.1f} MB", flush=True)
    assert total < 200e6

    def dl(p):
        prod, t, key, size = p
        fn = raw / Path(key).name
        if not (fn.exists() and fn.stat().st_size == size):
            buf = get(f"{MRMS_BASE}/{key}")
            assert len(buf) == size and buf[:2] == b"\x1f\x8b", (key, len(buf))
            fn.write_bytes(buf)
        return p, fn

    with cf.ThreadPoolExecutor(8) as ex:
        got = list(ex.map(dl, picks))
    out, meta = {}, {}
    crops = {}
    for (prod, t, key, size), fn in got:
        m = gribberish.parse_grib_message(gzip.decompress(fn.read_bytes()), 0)
        md = m.metadata
        la, lo = [np.asarray(x) for x in md.latlng()]
        lo = np.where(lo > 180, lo - 360, lo)
        ji = (np.where((la >= LAT0) & (la <= LAT1))[0], np.where((lo >= LON0) & (lo <= LON1))[0])
        sl = (slice(ji[0].min(), ji[0].max() + 1), slice(ji[1].min(), ji[1].max() + 1))
        vals = m.data().reshape(md.grid_shape)[sl].astype("f4")
        res = f"{abs(la[1] - la[0]):.3f}"
        crops.setdefault(res, (la[sl[0]], lo[sl[1]]))
        tag = prod.replace("_00.50", "")
        out.setdefault(tag, []).append((mrms_time(key), vals))
        meta.setdefault(tag, {"units": md.units, "var": md.var_abbrev, "res_deg": res, "files": []})
        meta[tag]["files"].append(Path(key).name)
    arrays = {}
    for tag, lst in out.items():
        lst.sort(key=lambda z: z[0])
        arrays[tag] = np.stack([v for _, v in lst])
        arrays[tag + "_t"] = np.array([t.timestamp() for t, _ in lst])
        r = meta[tag]["res_deg"]
        u = np.unique(arrays[tag])
        meta[tag]["min_max"] = [float(u.min()), float(u.max())]
        meta[tag]["negative_values"] = sorted(float(z) for z in u[u < 0])[:6]
    for r, (la, lo) in crops.items():
        arrays[f"lat_{r}"] = la
        arrays[f"lon_{r}"] = lo
    data.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(data / "mrms.npz", **arrays)
    (data / "mrms.json").write_text(json.dumps({"bytes": total, "products": meta}, indent=1))
    print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "files"} for k, v in meta.items()}, indent=1))


def fetch_mrms_refl(raw: Path, data: Path, t0: str, t1: str):
    """Every MRMS composite reflectivity scan (native ~2 min cadence) between t0 and t1 (UTC, YYYYMMDD-HHMMSS),
    cropped to 34.7-36.2 N, 106.7-105.3 W, for the smooth animation: data/mrms_refl_native.npz."""
    import gribberish
    raw = raw / "mrms"
    raw.mkdir(parents=True, exist_ok=True)
    prod = "MergedReflectivityQCComposite_00.50"
    keys = []
    for d in sorted({t0[:8], t1[:8]}):
        keys += [(k, s) for k, s in s3_list(f"CONUS/{prod}/{d}/")]
    keys = [(k, s) for k, s in keys if t0 <= k.rsplit("_", 1)[1].split(".")[0] <= t1]
    total = sum(s for _, s in keys)
    print(f"{len(keys)} scans, {total / 1e6:.1f} MB listed", flush=True)
    assert total < 250e6

    def dl(ks):
        key, size = ks
        fn = raw / Path(key).name
        if not (fn.exists() and fn.stat().st_size == size):
            buf = get(f"{MRMS_BASE}/{key}")
            assert len(buf) == size and buf[:2] == b"\x1f\x8b", key
            fn.write_bytes(buf)
        return key, fn

    with cf.ThreadPoolExecutor(8) as ex:
        got = list(ex.map(dl, keys))
    la0, la1, lo0, lo1 = 34.7, 36.2, -106.7, -105.3
    fields, times, crop = [], [], None
    for key, fn in got:
        m = gribberish.parse_grib_message(gzip.decompress(fn.read_bytes()), 0)
        md = m.metadata
        if crop is None:
            la, lo = [np.asarray(x) for x in md.latlng()]
            lo = np.where(lo > 180, lo - 360, lo)
            jj, ii = np.where((la >= la0) & (la <= la1))[0], np.where((lo >= lo0) & (lo <= lo1))[0]
            crop = (slice(jj.min(), jj.max() + 1), slice(ii.min(), ii.max() + 1), la[jj.min():jj.max() + 1],
                    lo[ii.min():ii.max() + 1])
        fields.append(m.data().reshape(md.grid_shape)[crop[0], crop[1]].astype("f4"))
        times.append(mrms_time(key).timestamp())
    o = np.argsort(times)
    np.savez_compressed(data / "mrms_refl_native.npz", refc=np.stack(fields)[o], time=np.array(times)[o],
                        lat=crop[2], lon=crop[3])
    dt = np.diff(np.array(times)[o])
    print(f"wrote mrms_refl_native.npz: {len(times)} scans, median step {np.median(dt):.0f} s, max {dt.max():.0f} s")


# ------------------------------------------------------------------------------------------------ SPC + sounding
def fetch_obs(raw: Path, data: Path):
    spc, raob = raw / "spc", raw / "raob"
    spc.mkdir(parents=True, exist_ok=True)
    raob.mkdir(parents=True, exist_ok=True)
    got = {}

    def save(url, fn):
        try:
            b = get(url, tries=2)
            fn.write_bytes(b)
            got[fn.name] = {"url": url, "bytes": len(b)}
        except Exception as e:  # noqa: BLE001
            got[fn.name] = {"url": url, "error": str(e)[:200]}
            print("FAILED", url, e, flush=True)

    for kind in ("rpts_filtered", "rpts"):
        save(f"https://www.spc.noaa.gov/climo/reports/261024_{kind}.csv", spc / f"261024_{kind}.csv")
    # day-1 outlooks covering the evening of 24 Oct (local): 13, 1630, 20 UTC on the 24th and 01 UTC on the 25th
    for ymd, hhmm in (("20261024", "1300"), ("20261024", "1630"), ("20261024", "2000"), ("20261025", "0100")):
        for lay in ("cat", "torn"):
            save(f"https://www.spc.noaa.gov/products/outlook/archive/2026/day1otlk_{ymd}_{hhmm}_{lay}.lyr.geojson",
                 spc / f"day1otlk_{ymd}_{hhmm}_{lay}.lyr.geojson")
    save("https://mesonet.agron.iastate.edu/json/raob.py?ts=202610250000&station=KABQ", raob / "iem_kabq_2026102500.json")
    save("https://mesonet.agron.iastate.edu/json/raob.py?ts=202610241800&station=KABQ", raob / "iem_kabq_2026102418.json")
    for ts, tag in (("2026-10-25%2000:00:00", "2026102500"), ("2026-10-24%2018:00:00", "2026102418")):
        save(f"https://weather.uwyo.edu/wsgi/sounding?datetime={ts}&id=72365&src=BUFR&type=TEXT:LIST",
             raob / f"uwyo_72365_{tag}.html")
    (data / "obs_fetch.json").write_text(json.dumps(got, indent=1))
    print(json.dumps(got, indent=1))


# ------------------------------------------------------------------------------------------------ geometry
R_EARTH = 6371.0


def gc_km(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 2 * R_EARTH * np.arcsin(np.sqrt(a))


def local_xy(lat, lon, lat0=PATH_START[0], lon0=PATH_START[1]):
    """km east/north of (lat0, lon0) in a local tangent plane (fine at < 200 km for distances to the path)."""
    return (np.radians(lon - lon0) * R_EARTH * math.cos(math.radians(lat0)), np.radians(lat - lat0) * R_EARTH)


def dist_to_path_km(lat, lon):
    """Distance (km) from points to the surveyed path segment (start -> end)."""
    px, py = local_xy(np.asarray(lat), np.asarray(lon))
    bx, by = local_xy(np.array(PATH_END[0]), np.array(PATH_END[1]))
    t = np.clip((px * bx + py * by) / (bx * bx + by * by), 0, 1)
    return np.hypot(px - t * bx, py - t * by)


def bearing_deg(lat1, lon1, lat2, lon2):
    p1, p2, dl = np.radians(lat1), np.radians(lat2), np.radians(lon2 - lon1)
    y = np.sin(dl) * np.cos(p2)
    x = np.cos(p1) * np.sin(p2) - np.sin(p1) * np.cos(p2) * np.cos(dl)
    return (np.degrees(np.arctan2(y, x)) + 360) % 360


def compass(b):
    pts = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE", "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return pts[int((b + 11.25) // 22.5) % 16]


def nest_box():
    g = json.loads((Path(__file__).resolve().parents[2] / "config" / "sf_nest333_box.geojson").read_text())
    c = np.array(g["geometry"]["coordinates"][0])
    return c[:, 1].min(), c[:, 1].max(), c[:, 0].min(), c[:, 0].max()     # lat0, lat1, lon0, lon1


def parent_box(buffer_km=50.0):
    """The 1 km parent: the nest box grown by ~50 km on every side (as `woof domain` buffers the polygon)."""
    la0, la1, lo0, lo1 = nest_box()
    dlat = buffer_km / 111.2
    return (la0 - dlat, la1 + dlat, lo0 - buffer_km / (111.32 * math.cos(math.radians(la0))),
            lo1 + buffer_km / (111.32 * math.cos(math.radians(la1))))


def in_box(lat, lon, box):
    la0, la1, lo0, lo1 = box
    return (lat >= la0) & (lat <= la1) & (lon >= lo0) & (lon <= lo1)


# ------------------------------------------------------------------------------------------------ sounding parameters
Rd, Cp, Lv, EPS, G = 287.04, 1005.7, 2.501e6, 0.622, 9.80665


def es_hpa(tc):
    return 6.112 * np.exp(17.67 * tc / (tc + 243.5))         # Bolton (1980)


def mixr(p, td):
    e = es_hpa(td)
    return EPS * e / (p - e)


def theta_k(p, tk):
    return tk * (1000.0 / p) ** (Rd / Cp)


def tv_k(tk, w):
    return tk * (1 + w / EPS) / (1 + w)


def lcl_bolton(p, tk, tdk):
    """LCL temperature (Bolton 1980 eq. 15) and pressure along the dry adiabat."""
    tl = 1.0 / (1.0 / (tdk - 56.0) + math.log(tk / tdk) / 800.0) + 56.0
    return tl, p * (tl / tk) ** (Cp / Rd)


def moist_lapse(p_levels, t0k, p0):
    """Saturated pseudo-adiabat from (p0, t0k) through p_levels (descending p), RK4 on dT/dp."""
    def dtdp(p, t):
        rs = mixr(p, t - 273.15)
        num = Rd * t + Lv * rs
        den = Cp + (Lv * Lv * rs * EPS) / (Rd * t * t)
        return num / (den * p)
    out, t, pc = [], t0k, p0
    for pn in p_levels:
        n = max(1, int(abs(pn - pc) / 2.0))
        h = (pn - pc) / n
        for _ in range(n):
            k1 = dtdp(pc, t)
            k2 = dtdp(pc + h / 2, t + h / 2 * k1)
            k3 = dtdp(pc + h / 2, t + h / 2 * k2)
            k4 = dtdp(pc + h, t + h * k3)
            t += h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
            pc += h
        out.append(t)
    return np.array(out)


def parcel_cape(p, z, tk, tdk, p0, t0k, td0k):
    """CAPE and CIN (J/kg) by the virtual-temperature buoyancy of a parcel lifted from (p0, t0k, td0k).
    CIN = negative area below the LFC; LCL height (m above the parcel's level, returned in m ASL)."""
    tl, pl = lcl_bolton(p0, t0k, td0k)
    w0 = mixr(p0, td0k - 273.15)
    sel = p <= p0
    pp, zz, tt, ttd = p[sel], z[sel], tk[sel], tdk[sel]
    tpar = np.where(pp >= pl, t0k * (pp / p0) ** (Rd / Cp), np.nan)
    moist = pp < pl
    if moist.any():
        tpar[moist] = moist_lapse(pp[moist], tl, pl)
    wpar = np.where(pp >= pl, w0, mixr(pp, tpar - 273.15))
    tvp = tv_k(tpar, wpar)
    tve = tv_k(tt, mixr(pp, ttd - 273.15))
    b = G * (tvp - tve) / tve
    dz = np.diff(zz)
    bm = 0.5 * (b[1:] + b[:-1])
    pos = bm > 0
    # LFC: first layer above which buoyancy turns positive (at or above the LCL); EL: last positive layer top
    if not pos.any():
        return 0.0, float(np.sum(np.minimum(bm, 0) * dz)), float(np.interp(pl, pp[::-1], zz[::-1]))
    idx = np.where(pos)[0]
    lcl_z = float(np.interp(pl, pp[::-1], zz[::-1]))
    i_lfc = idx[np.searchsorted(zz[idx], lcl_z - 1)] if (zz[idx] >= lcl_z - 1).any() else idx[0]
    cape = float(np.sum((bm * dz)[i_lfc:][(bm[i_lfc:] > 0)]))
    cin = float(np.sum(np.minimum(bm[:i_lfc], 0) * dz[:i_lfc]))
    return cape, cin, lcl_z


def bunkers_right(z_agl, u, v):
    """Bunkers et al. (2000) right-mover: 0-6 km non-pressure-weighted mean wind + 7.5 m/s normal to the 0-6 km
    shear (0-0.5 km mean to 5.5-6 km mean)."""
    def mean_layer(a, b):
        zz = np.linspace(a, b, 51)
        return np.interp(zz, z_agl, u).mean(), np.interp(zz, z_agl, v).mean()
    um, vm = mean_layer(0, 6000)
    ul, vl = mean_layer(0, 500)
    uh, vh = mean_layer(5500, 6000)
    su, sv = uh - ul, vh - vl
    mag = math.hypot(su, sv)
    return um + 7.5 * sv / mag, vm - 7.5 * su / mag


def srh(z_agl, u, v, top, cu, cv):
    zz = np.arange(0, top + 1, 10.0)
    uu, vv = np.interp(zz, z_agl, u) - cu, np.interp(zz, z_agl, v) - cv
    return float(np.sum(uu[1:] * vv[:-1] - uu[:-1] * vv[1:]))


def profile_from_iem(js: dict):
    prof = js["profiles"][0]["profile"]
    rows = [r for r in prof if all(r.get(k) is not None for k in ("pres", "hght", "tmpc", "dwpc"))]
    wind = [r for r in prof if r.get("drct") is not None and r.get("sknt") is not None and r.get("hght") is not None]
    return dict(p=[r["pres"] for r in rows], z=[r["hght"] for r in rows], t=[r["tmpc"] for r in rows],
                td=[r["dwpc"] for r in rows], wz=[r["hght"] for r in wind], drct=[r["drct"] for r in wind],
                spd=[r["sknt"] * 0.514444 for r in wind])


def profile_from_uwyo(html: str):
    """The University of Wyoming TEXT:LIST table (src=BUFR, ~1-2 s resolution): fixed 7-character columns
    PRES HGHT TEMP DWPT RELH MIXR DRCT SPED(m/s) ..."""
    i = html.find("<PRE>")
    j = html.find("</PRE>", i)
    assert i >= 0 and j > i
    lines = html[i + 5:j].strip("\n").splitlines()
    assert "PRES" in lines[1] and "SPED" in lines[1] and "m/s" in lines[2], lines[:3]
    out = dict(p=[], z=[], t=[], td=[], wz=[], drct=[], spd=[])
    for ln in lines[4:]:
        f = [ln[k:k + 7].strip() for k in range(0, 77, 7)]
        if len(f) < 8 or not f[0] or not f[1]:
            continue
        try:
            pr, hg = float(f[0]), float(f[1])
        except ValueError:
            continue
        if f[2] and f[3]:
            out["p"].append(pr); out["z"].append(hg); out["t"].append(float(f[2])); out["td"].append(float(f[3]))
        if f[6] and f[7]:
            out["wz"].append(hg); out["drct"].append(float(f[6])); out["spd"].append(float(f[7]))
    return out


def sounding_params(prof: dict):
    p, z = np.array(prof["p"], float), np.array(prof["z"], float)
    t, td = np.array(prof["t"], float) + 273.15, np.array(prof["td"], float) + 273.15
    o = np.argsort(z, kind="stable")
    p, z, t, td = p[o], z[o], t[o], td[o]
    keep = np.r_[True, (np.diff(z) > 0) & (np.diff(p) < 0)]
    p, z, t, td = p[keep], z[keep], t[keep], td[keep]
    assert np.all(np.diff(p) < 0) and np.all(np.diff(z) > 0)
    wz = np.array(prof["wz"], float)
    spd = np.array(prof["spd"], float)
    dr = np.radians(np.array(prof["drct"], float))
    wu, wv = -spd * np.sin(dr), -spd * np.cos(dr)
    o = np.argsort(wz, kind="stable")
    wz, wu, wv = wz[o], wu[o], wv[o]
    keep = np.r_[True, np.diff(wz) > 0]
    wz, wu, wv = wz[keep], wu[keep], wv[keep]
    zs = z[0]
    out = {"station_elev_m": float(zs), "sfc_p_hpa": float(p[0]), "levels": int(len(p)), "wind_levels": int(len(wz))}
    # thermodynamics on a uniform 2 hPa grid (log-p interpolation) so the parcel integrals cost the same for any
    # source resolution; the surface level itself is kept
    pg = np.r_[p[0], np.arange(np.floor(p[0] / 2) * 2, max(p[-1], 100.0), -2.0)]
    pg = pg[np.r_[True, np.diff(pg) < 0]]
    lp = np.log(p[::-1])
    z, t, td = (np.interp(np.log(pg), lp, a[::-1]) for a in (z, t, td))
    p = pg
    # surface-based
    cape, cin, lclz = parcel_cape(p, z, t, td, p[0], t[0], td[0])
    out.update(sbcape=cape, sbcin=cin, sb_lcl_agl_m=lclz - zs)
    # mixed layer: lowest 90 hPa (as HRRR's 90-0 mb layer) mean potential temperature and mixing ratio
    ml = p >= p[0] - 90
    pp = np.linspace(p[0], p[0] - 90, 91)
    th = np.interp(pp[::-1], p[::-1], theta_k(p, t)[::-1]).mean()
    wm = np.interp(pp[::-1], p[::-1], mixr(p, td - 273.15)[::-1]).mean()
    t0 = th * (p[0] / 1000.0) ** (Rd / Cp)
    e = wm * p[0] / (EPS + wm)
    a = np.log(e / 6.112)
    td0 = 243.5 * a / (17.67 - a) + 273.15
    cape, cin, lclz = parcel_cape(p, z, t, td, p[0], t0, td0)
    out.update(mlcape=cape, mlcin=cin, ml_lcl_agl_m=lclz - zs, ml_layer_levels=int(ml.sum()))
    # most unstable in the lowest 255 hPa (as HRRR's 255-0 mb)
    best = (0.0, 0.0, None)
    for k in np.where(p >= p[0] - 255)[0][::3]:                     # parcels every 6 hPa
        c, ci, _ = parcel_cape(p, z, t, td, p[k], t[k], td[k])
        if c > best[0]:
            best = (c, ci, float(p[k]))
    out.update(mucape=best[0], mucin=best[1], mu_parcel_hpa=best[2])
    za = wz - zs
    cu, cv = bunkers_right(za, wu, wv)
    out.update(srh01=srh(za, wu, wv, 1000, cu, cv), srh03=srh(za, wu, wv, 3000, cu, cv),
               bunkers_rm_u=cu, bunkers_rm_v=cv)
    u6, v6 = np.interp(6000, za, wu), np.interp(6000, za, wv)
    u1, v1 = np.interp(1000, za, wu), np.interp(1000, za, wv)
    out.update(shear06_ms=float(math.hypot(u6 - wu[0], v6 - wv[0])), shear01_ms=float(math.hypot(u1 - wu[0], v1 - wv[0])))
    out["sfc_t_c"], out["sfc_td_c"] = float(t[0] - 273.15), float(td[0] - 273.15)
    return out


def uwyo_indices_v2(html: str):
    """The 'Sounding Indices' block of the new Wyoming page: CODE / description / value / unit, one per line."""
    txt = [x.strip() for x in re.sub(r"<[^>]+>", "\n", html).splitlines() if x.strip()]
    out = {}
    for k in range(len(txt) - 3):
        if re.fullmatch(r"[A-Z]{3,6}", txt[k]):
            try:
                out[txt[k]] = {"what": txt[k + 1], "value": float(txt[k + 2]), "unit": txt[k + 3]}
            except ValueError:
                pass
    return out


def spc_summary(spc: Path):
    """SPC day-1 outlook category and tornado probability at the tornado path, and the storm reports."""
    from shapely.geometry import Point, shape
    pt = Point(PATH_START[1], PATH_START[0])
    out = {"outlooks": {}, "reports": []}
    for fn in sorted(spc.glob("day1otlk_*_cat.lyr.geojson")):
        stamp = fn.name.split("_")[1] + "_" + fn.name.split("_")[2]
        res = {}
        for lay in ("cat", "torn"):
            g = json.loads((spc / fn.name.replace("_cat.", f"_{lay}.")).read_text())
            hits = [f["properties"] for f in g["features"] if shape(f["geometry"]).contains(pt)]
            res[lay] = [{k: h.get(k) for k in ("LABEL", "LABEL2", "DN", "VALID", "EXPIRE", "ISSUE")} for h in hits]
        out["outlooks"][stamp] = res
    import csv
    kind = None
    for line in (spc / "261024_rpts_filtered.csv").read_text().splitlines():
        if line.startswith("Time,"):
            kind = {"F_Scale": "tornado", "Speed": "wind", "Size": "hail"}[line.split(",")[1]]
            continue
        r = next(csv.reader([line]))
        hh, mm = int(r[0][:2]), int(r[0][2:])
        day = 24 if hh >= 12 else 25
        t = datetime(2026, 10, day, hh, mm, tzinfo=UTC)
        out["reports"].append({"kind": kind, "utc": t.isoformat(), "mdt": t.astimezone(MDT).strftime("%-I:%M %p"),
                               "mag": r[1], "where": f"{r[2]}, {r[3]} Co., {r[4]}", "lat": float(r[5]),
                               "lon": float(r[6]), "dist_km": float(dist_to_path_km(float(r[5]), float(r[6]))),
                               "comment": r[7][:160]})
    return out


def mrms_summary(data: Path, nb, pb):
    """Observed storm: rotation near the path, and the 45 dBZ cell tracked backward and forward from 7 pm.

    Tracking: composite reflectivity (Gaussian sigma 1 cell = 1 km) >= 45 dBZ objects; from the object nearest the
    path start at the scan closest to 7:00 pm, step one scan (about 5 min) at a time to the object whose
    reflectivity-weighted centroid is nearest the previous centroid, within 12 km; stop when none is."""
    from scipy import ndimage as ndi
    z = np.load(data / "mrms.npz")
    la1, lo1 = z["lat_0.010"], z["lon_0.010"]
    LO1, LA1 = np.meshgrid(lo1, la1)
    la5, lo5 = z["lat_0.005"], z["lon_0.005"]
    LO5, LA5 = np.meshgrid(lo5, la5)
    D5 = dist_to_path_km(LA5, LO5)
    out = {"rotation": {}, "azshear02": [], "track": []}
    for tag in ("RotationTrack120min", "RotationTrackML120min", "RotationTrack30min", "RotationTrackML30min",
                "RotationTrack60min", "RotationTrackML60min", "RotationTrack360min", "RotationTrackML360min"):
        for k, t in enumerate(z[tag + "_t"]):
            a = z[tag][k]
            rec = {}
            for r in (3.0, 10.0, SEARCH_KM):
                j = np.unravel_index(np.argmax(np.where(D5 <= r, a, -1)), a.shape)
                rec[f"max_{r:g}km"] = {"value": float(a[j]), "lat": float(LA5[j]), "lon": float(LO5[j]),
                                       "dist_km": float(D5[j])}
            out["rotation"][f"{tag}@{datetime.fromtimestamp(float(t), UTC).isoformat()}"] = rec
    A = z["MergedAzShear_0-2kmAGL"]
    for k, t in enumerate(z["MergedAzShear_0-2kmAGL_t"]):
        j = np.unravel_index(np.argmax(np.where(D5 <= 5, A[k], -99)), A[k].shape)
        out["azshear02"].append({"utc": datetime.fromtimestamp(float(t), UTC).isoformat(), "max_5km": float(A[k][j]),
                                 "lat": float(LA5[j]), "lon": float(LO5[j]), "dist_km": float(D5[j])})
    R, T = z["MergedReflectivityQCComposite"], z["MergedReflectivityQCComposite_t"]
    D1 = dist_to_path_km(LA1, LO1)
    k7 = int(np.argmin(np.abs(T - T_START.timestamp())))
    jp = np.unravel_index(np.argmin(gc_km(LA1, LO1, *PATH_START)), D1.shape)
    out["refl_7pm"] = {"utc": datetime.fromtimestamp(float(T[k7]), UTC).isoformat(), "at_path_start_dbz": float(R[k7][jp]),
                       "max_5km_dbz": float(R[k7][D1 <= 5].max())}
    TH, GATE = 45.0, 12.0

    def objects(k):
        a = ndi.gaussian_filter(np.where(R[k] > -90, R[k], 0), 1.0)
        lab, n = ndi.label(a >= TH)
        objs = []
        for i, sl in enumerate(ndi.find_objects(lab), start=1):
            m = lab[sl] == i
            if m.sum() < 4:
                continue
            w = np.where(m, a[sl], 0)
            cy = float((w * LA1[sl]).sum() / w.sum())
            cx = float((w * LO1[sl]).sum() / w.sum())
            objs.append({"lat": cy, "lon": cx, "area_km2": float(m.sum()), "max_dbz": float(a[sl][m].max())})
        return objs

    o7 = objects(k7)
    start = min(o7, key=lambda o: gc_km(o["lat"], o["lon"], *PATH_START))
    track = {k7: start}
    for step in (-1, 1):
        prev, k = start, k7 + step
        while 0 <= k < len(T) and T[k] <= V(25, 2).timestamp() + 1:
            objs = objects(k)
            if not objs:
                break
            o = min(objs, key=lambda q: gc_km(q["lat"], q["lon"], prev["lat"], prev["lon"]))
            if gc_km(o["lat"], o["lon"], prev["lat"], prev["lon"]) > GATE:
                break
            track[k] = prev = o
            k += step
    for k in sorted(track):
        o = track[k]
        t = datetime.fromtimestamp(float(T[k]), UTC)
        out["track"].append({"utc": t.isoformat(), "mdt": t.astimezone(MDT).strftime("%-I:%M %p"), **o,
                             "dist_path_km": float(dist_to_path_km(o["lat"], o["lon"])),
                             "in_parent": bool(in_box(o["lat"], o["lon"], pb)), "in_nest": bool(in_box(o["lat"], o["lon"], nb))})
    tr = out["track"]
    first = tr[0]
    out["track_first"] = {"utc": first["utc"], "lat": first["lat"], "lon": first["lon"],
                          "dist_path_km": first["dist_path_km"],
                          "bearing_from_path": compass(float(bearing_deg(PATH_START[0], PATH_START[1],
                                                                          first["lat"], first["lon"])))}
    for key in ("in_parent", "in_nest"):
        ins = [p for p in tr if p[key]]
        out[f"first_{key}"] = ins[0]["utc"] if ins else None
        out[f"{key}_at_track_start"] = tr[0][key]
    # motion over the 90 minutes before 7 pm: least-squares velocity in a local plane
    sel = [p for p in tr if T_START.timestamp() - 5400 <= datetime.fromisoformat(p["utc"]).timestamp() <= T_START.timestamp() + 60]
    tt = np.array([datetime.fromisoformat(p["utc"]).timestamp() for p in sel]) / 3600
    ex, ny = local_xy(np.array([p["lat"] for p in sel]), np.array([p["lon"] for p in sel]))
    ue, vn = np.polyfit(tt, ex, 1)[0], np.polyfit(tt, ny, 1)[0]
    head = (math.degrees(math.atan2(ue, vn)) + 360) % 360
    out["motion_90min"] = {"speed_kmh": float(math.hypot(ue, vn)), "toward_deg": float(head),
                           "toward": compass(head), "from": compass((head + 180) % 360), "n_scans": len(sel)}
    out["track_rule"] = f">= {TH:g} dBZ objects (sigma 1 km), centroid gate {GATE:g} km per scan"
    return out


def track_match(data: Path, track):
    """Space-time match of each run's 2-5 km UH to the observed storm: for every observed track point (5-min
    scans), the run's UH in the hourly-max window that contains that time, within 10 and 20 km of the point."""
    out = {}
    pts = [(datetime.fromisoformat(p["utc"]), p["lat"], p["lon"]) for p in track]
    for c in CYCLES:
        d = load_hrrr(data, c)
        lat, lon = d["lat"], d["lon"]
        rec, hits, n_all = {}, 0, 0
        for v in UH_LITE_VALID + UH_VALID:
            a = field_at(d, "uh25", v)
            if a is None:
                continue
            inwin = [(t, la, lo) for t, la, lo in pts if v - timedelta(hours=1) < t <= v]
            if not inwin:
                continue
            m10 = m20 = 0.0
            for t, la, lo in inwin:
                dd = gc_km(lat, lon, la, lo)
                m10 = max(m10, float(a[dd <= 10].max()))
                m20 = max(m20, float(a[dd <= 20].max()))
                hits += bool(a[dd <= 15].max() >= 25)
                n_all += 1
            rec[v.isoformat()] = {"n_points": len(inwin), "max_uh25_10km": m10, "max_uh25_20km": m20}
        out[c.isoformat()] = {"windows": rec, "share_track_uh25_15km": round(hits / n_all, 2) if n_all else None,
                              "n_track_points": n_all}
    return out


# ------------------------------------------------------------------------------------------------ analysis
def load_hrrr(data: Path, c: datetime):
    z = np.load(data / f"hrrr_{c:%Y%m%d%H}.npz")
    return {k: z[k] for k in z.files}


def field_at(d, key, v):
    if key not in d:
        return None
    t = d[key + "_valid"]
    k = np.where(np.abs(t - v.timestamp()) < 1.0)[0]                # exact (np.isclose's rtol is hours here)
    return d[key][k[0]] if len(k) else None


def analyze(data: Path):
    TH_UH = (25.0, 75.0)                                   # m2/s2: weak / significant 2-5 km UH screening thresholds
    TH_UH03 = 50.0
    TH_VORT = 0.006                                        # s-1: 0-1 km max vorticity screening threshold
    pc = ((PATH_START[0] + PATH_END[0]) / 2, (PATH_START[1] + PATH_END[1]) / 2)
    nb, pb = nest_box(), parent_box()
    rows = []
    env = {}
    for c in CYCLES:
        d = load_hrrr(data, c)
        lat, lon = d["lat"], d["lon"]
        dist = dist_to_path_km(lat, lon)
        near = dist <= SEARCH_KM
        r = {"cycle_utc": c.isoformat(), "cycle_mdt": c.astimezone(MDT).strftime("%-I %p").lower(),
             "windows": {}}
        for v in UH_VALID + UH_LITE_VALID:
            w = {}
            for key in ("uh25", "uh03", "uh02", "vort01", "maxuvv", "uh25min"):
                a = field_at(d, key, v)
                if a is None:
                    continue
                av = np.where(near, a, -np.inf if key != "uh25min" else np.inf)
                j = np.unravel_index(np.argmax(av) if key != "uh25min" else np.argmin(av), a.shape)
                w[key] = {"max_25km": float(av[j]), "lat": float(lat[j]), "lon": float(lon[j]),
                          "dist_km": float(dist[j])}
                if key == "uh25":
                    for th in TH_UH:
                        hit = a >= th
                        w[f"uh25_ge{th:g}_min_dist_km"] = float(dist[hit].min()) if hit.any() else None
                    big = np.where(dist <= 80, a, -np.inf)
                    jb = np.unravel_index(np.argmax(big), a.shape)
                    w["uh25_80km"] = {"max": float(big[jb]), "lat": float(lat[jb]), "lon": float(lon[jb]),
                                      "dist_km": float(dist[jb])}
                    w["uh25_in_nest_max"] = float(a[in_box(lat, lon, nb)].max())
                    w["uh25_in_parent_max"] = float(a[in_box(lat, lon, pb)].max())
            a = field_at(d, "refc", v)
            if a is not None:
                w["refc_max_25km"] = float(a[near].max())
                w["refc_at_path_dbz"] = float(a[np.unravel_index(np.argmin(dist), a.shape)])
            r["windows"][v.isoformat()] = w
        # scoring over windows within +-1 h of the tornado (6-7 pm and 7-8 pm MDT)
        win = [V(25, 1), V(25, 2)]
        best = None
        for v in win:
            w = r["windows"].get(v.isoformat(), {})
            if "uh25" in w and (best is None or w["uh25"]["max_25km"] > best[1]["uh25"]["max_25km"]):
                best = (v, w)
        v, w = best
        r["peak_uh25_25km"] = w["uh25"]["max_25km"]
        r["peak_window_end_utc"] = v.isoformat()
        r["peak_lat"], r["peak_lon"], r["peak_dist_km"] = w["uh25"]["lat"], w["uh25"]["lon"], w["uh25"]["dist_km"]
        r["peak_bearing_from_path"] = compass(float(bearing_deg(pc[0], pc[1], r["peak_lat"], r["peak_lon"])))
        mins = [r["windows"][x.isoformat()].get("uh25_ge25_min_dist_km") for x in win]
        mins = [m for m in mins if m is not None]
        r["nearest_uh25_ge25_km"] = min(mins) if mins else None
        mins = [r["windows"][x.isoformat()].get("uh25_ge75_min_dist_km") for x in win]
        mins = [m for m in mins if m is not None]
        r["nearest_uh25_ge75_km"] = min(mins) if mins else None
        r["uh03_max_25km"] = max(r["windows"][x.isoformat()]["uh03"]["max_25km"] for x in win)
        r["vort01_max_25km"] = max(r["windows"][x.isoformat()]["vort01"]["max_25km"] for x in win)
        r["hit_weak"] = r["peak_uh25_25km"] >= TH_UH[0]
        r["hit_sig"] = r["peak_uh25_25km"] >= TH_UH[1]
        r["low_level"] = (r["uh03_max_25km"] >= TH_UH03) or (r["vort01_max_25km"] >= TH_VORT)
        # timing: which hour window holds the largest 2-5 km UH within 25 km over 5-9 pm
        allw = [(x, r["windows"][x.isoformat()]["uh25"]["max_25km"]) for x in UH_VALID
                if "uh25" in r["windows"].get(x.isoformat(), {})]
        xb, ub = max(allw, key=lambda z: z[1])
        r["peak_any_window_end_utc"], r["peak_any_uh25"] = xb.isoformat(), ub
        # tornado (7:00-7:08 pm) lies in the window ending 8 pm MDT (02 UTC)
        r["timing_error_h"] = int(round((xb - V(25, 2)).total_seconds() / 3600))
        rows.append(r)
        # environment: median within 20 km of the path midpoint, the nearest cell, and at ABQ
        e = {}
        dmid = gc_km(lat, lon, pc[0], pc[1])
        n20 = dmid <= 20
        jn = np.unravel_index(np.argmin(dmid), lat.shape)
        ja = np.unravel_index(np.argmin(gc_km(lat, lon, *ABQ)), lat.shape)
        for v in ENV_VALID:
            ev = {}
            for key in ("mlcape", "mlcin", "mucape", "sbcape", "sbcin", "srh01", "srh03", "lcl_hgt"):
                a = field_at(d, key, v)
                if a is None:
                    continue
                if key == "lcl_hgt":
                    # HRRR's "HGT:level of adiabatic condensation from sfc" is already above ground: it reads 161 m
                    # on the plains (ground 1553 m) and 1503 m at ABQ (ground 1593 m), so ASL is impossible
                    assert np.nanmin(a) >= 0 and np.nanmedian(a) < 3000, (np.nanmin(a), np.nanmedian(a))
                    key = "lcl_agl"
                ev[key] = {"median20": float(np.median(a[n20])), "p10": float(np.percentile(a[n20], 10)),
                           "p90": float(np.percentile(a[n20], 90)), "nearest": float(a[jn]), "abq": float(a[ja])}
            su, sv = field_at(d, "shr06u", v), field_at(d, "shr06v", v)
            if su is not None:
                a = np.hypot(su, sv)
                ev["shr06"] = {"median20": float(np.median(a[n20])), "p10": float(np.percentile(a[n20], 10)),
                               "p90": float(np.percentile(a[n20], 90)), "nearest": float(a[jn]), "abq": float(a[ja])}
            if ev:
                e[v.isoformat()] = ev
        env[c.isoformat()] = e
    out = {"thresholds": {"uh25_weak": TH_UH[0], "uh25_sig": TH_UH[1], "uh03": TH_UH03, "vort01": TH_VORT,
                          "search_km": SEARCH_KM},
           "path_mid": pc, "nest_box": nb, "parent_box": pb, "cycles": rows, "env": env}
    # soundings (KABQ 72365): University of Wyoming high-resolution list (primary), IEM (cross-check)
    rj = Path(data).parent / "raw" / "tornado" / "raob"
    snd = {}
    for tag in ("2026102500", "2026102418"):
        s_ = {}
        for src, fn, parse in (("uwyo", f"uwyo_72365_{tag}.html", lambda b: profile_from_uwyo(b)),
                               ("iem", f"iem_kabq_{tag}.json", lambda b: profile_from_iem(json.loads(b)))):
            try:
                pr = parse((rj / fn).read_text(errors="replace"))
                s_[src] = sounding_params(pr)
            except Exception as ex:  # noqa: BLE001
                s_[src + "_error"] = repr(ex)
        try:
            s_["uwyo_indices"] = uwyo_indices_v2((rj / f"uwyo_72365_{tag}.html").read_text(errors="replace"))
        except Exception as ex:  # noqa: BLE001
            s_["uwyo_indices_error"] = repr(ex)
        snd[tag] = s_
    out["sounding"] = snd
    out["spc"] = spc_summary(Path(data).parent / "raw" / "tornado" / "spc")
    out["mrms"] = mrms_summary(data, nb, pb)
    m = out["mrms"]
    out["track_match"] = track_match(data, m["track"])
    # sounding SRH recomputed with the OBSERVED storm motion (MRMS cell, 5:30-7 pm) instead of Bunkers
    mo = m["motion_90min"]
    cu = mo["speed_kmh"] / 3.6 * math.sin(math.radians(mo["toward_deg"]))
    cv = mo["speed_kmh"] / 3.6 * math.cos(math.radians(mo["toward_deg"]))
    pr = profile_from_uwyo((rj / "uwyo_72365_2026102500.html").read_text(errors="replace"))
    wz = np.array(pr["wz"]); o = np.argsort(wz, kind="stable"); wz = wz[o]
    spd, dr = np.array(pr["spd"])[o], np.radians(np.array(pr["drct"])[o])
    k = np.r_[True, np.diff(wz) > 0]
    za, wu, wv = wz[k] - wz[0], (-spd * np.sin(dr))[k], (-spd * np.cos(dr))[k]
    snd["2026102500"]["uwyo_observed_motion"] = {"storm_u": cu, "storm_v": cv,
                                                  "srh01": srh(za, wu, wv, 1000, cu, cv),
                                                  "srh03": srh(za, wu, wv, 3000, cu, cv)}
    b_u, b_v = snd["2026102500"]["uwyo"]["bunkers_rm_u"], snd["2026102500"]["uwyo"]["bunkers_rm_v"]
    snd["2026102500"]["uwyo"]["bunkers_toward_deg"] = (math.degrees(math.atan2(b_u, b_v)) + 360) % 360
    snd["2026102500"]["uwyo"]["bunkers_speed_kmh"] = math.hypot(b_u, b_v) * 3.6
    print("SRH with observed motion:", snd["2026102500"]["uwyo_observed_motion"], "Bunkers toward",
          round(snd["2026102500"]["uwyo"]["bunkers_toward_deg"]), "at", round(snd["2026102500"]["uwyo"]["bunkers_speed_kmh"]), "km/h")
    for c, tm in out["track_match"].items():
        print(c[11:13], {w[11:16]: (x["max_uh25_10km"], x["max_uh25_20km"], x["n_points"]) for w, x in tm["windows"].items()},
              "share>=25 within 15 km:", tm["share_track_uh25_15km"])
    print("track", m["track_first"], "first in parent", m["first_in_parent"], "first in nest", m["first_in_nest"],
          "motion", m["motion_90min"])
    for p in m["track"][::6]:
        print(f"  {p['mdt']:>8} {p['lat']:.3f} {p['lon']:.3f} d={p['dist_path_km']:.0f} km  max {p['max_dbz']:.0f}"
              f"  area {p['area_km2']:.0f}  parent {p['in_parent']} nest {p['in_nest']}")
    (data / "analysis.json").write_text(json.dumps(out, indent=1, default=float))
    for r in rows:
        print(f"{r['cycle_mdt']:>6}  UH25 peak {r['peak_uh25_25km']:6.1f} at {r['peak_dist_km']:5.1f} km "
              f"{r['peak_bearing_from_path']:>3} (win end {r['peak_window_end_utc'][11:16]}Z)  "
              f"near>=25 {r['nearest_uh25_ge25_km']}  near>=75 {r['nearest_uh25_ge75_km']}  "
              f"UH03 {r['uh03_max_25km']:.0f}  vort {r['vort01_max_25km']:.4f}  any-peak "
              f"{r['peak_any_window_end_utc'][11:16]}Z {r['peak_any_uh25']:.0f}")
    print(json.dumps(snd, indent=1, default=float))


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "fetch-hrrr":
        fetch_hrrr(Path(sys.argv[2]), Path(sys.argv[3]))
    elif cmd == "fetch-mrms":
        fetch_mrms(Path(sys.argv[2]), Path(sys.argv[3]))
    elif cmd == "fetch-mrms-refl":
        fetch_mrms_refl(Path(sys.argv[2]), Path(sys.argv[3]), sys.argv[4], sys.argv[5])
    elif cmd == "fetch-obs":
        fetch_obs(Path(sys.argv[2]), Path(sys.argv[3]))
    elif cmd == "analyze":
        analyze(Path(sys.argv[2]))
    else:
        raise SystemExit(__doc__)
