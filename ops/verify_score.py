#!/usr/bin/env python3
"""Apples-to-apples station verification: WOOF (333 m d02 & 1 km d01) vs same-cycle HRRR (3 km).

Scores at configurable lead hours (default: 6, 12, 24, 36 h) across all verified Northern NM
stations (ASOS via IEM, 10 NRCS SNOTELs, verified SFWN5 RAWS):
  - Reports BOTH lapse-adjusted (6.5 K/km = 3.566 F/1000 ft) and raw (unadjusted) metrics.
  - Compares WOOF d02 (333 m), WOOF d01 (1 km), and same-cycle HRRR (3 km) on identical pairs.
  - Computes paired cycle-block bootstrap 95% CIs on WOOF MAE, HRRR MAE, and delta = WOOF - HRRR.
  - Emits `pairs.jsonl`, `scoreboard.json`, and web-compatible `verify.json` (`sfwx.verify/v1`).

Works out of the box with local `.npz` dirs, live Source Coop runs (`--source-coop`),
or `store.icechunk` (`--icechunk`). Uses `eccodes` natively or delegates HRRR GRIB decoding
to `--grib-python` (auto-detecting `/home/christopherren/sw_rain_2026/.venv_grib/bin/python`).
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import io
import json
import math
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ops"))
from stations_registry import LAPSE_F_PER_M, STATIONS  # noqa: E402

PUBLIC_BASE = "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof"
DEFAULT_GRIB_PY = Path("/home/christopherren/sw_rain_2026/.venv_grib/bin/python")
DEFAULT_CACHE = ROOT / "data" / "verify_cache"
UA = {"User-Agent": "santa-fe-woof-verify/1.0 (https://github.com/cr458/santa-fe-woof)"}
FT = 3.28084
MPH = 2.236936

SKY_OKTA_MAP = {
    "CLR": 0.0, "SKC": 0.0, "NSC": 0.0,
    "FEW": 0.1875, "SCT": 0.4375, "BKN": 0.75, "OVC": 1.0, "VV": 1.0,
}


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(dt.timezone.utc):%H:%M:%S}Z] {msg}", flush=True)


def http_get(url: str, rng: tuple[int, int | None] | None = None, timeout: int = 30) -> bytes:
    hdrs = dict(UA)
    if rng is not None:
        hdrs["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def nearest_idx(lat2d: np.ndarray, lon2d: np.ndarray, slat: float, slon: float, max_deg: float = 0.06) -> tuple[int, int, float] | None:
    cos_lat = math.cos(math.radians(slat))
    d2 = (lat2d - slat) ** 2 + ((lon2d - slon) * cos_lat) ** 2
    idx = int(np.argmin(d2))
    iy, ix = divmod(idx, lat2d.shape[1])
    dist_deg = math.sqrt(float(d2[iy, ix]))
    if dist_deg > max_deg:
        return None
    return iy, ix, dist_deg * 111.1


def tdew_f_from_q_p(q: float, p_pa: float) -> float | None:
    if not (math.isfinite(q) and math.isfinite(p_pa) and q > 0 and p_pa > 0):
        return None
    e = max(q * p_pa / (0.62198 + q), 1e-3)
    ln_e = math.log(e / 611.2)
    return 243.5 * ln_e / (17.67 - ln_e) * 1.8 + 32.0


# --------------------------------------------------------------------------- Observation Fetchers

def fetch_asos_batch(stations: list[dict], start_utc: dt.datetime, end_utc: dt.datetime) -> dict[str, dict[str, dict]]:
    """Fetch clean routine METARs (`report_type=3`) for all ASOS stations in one IEM call."""
    out: dict[str, dict[str, dict]] = {s["id"]: {} for s in stations}
    if not stations:
        return out
    st_params = "&".join(f"station={s['id'].lstrip('K')}" for s in stations)
    id_map = {s["id"].lstrip("K"): s["id"] for s in stations}
    t0 = start_utc - dt.timedelta(hours=2)
    t1 = end_utc + dt.timedelta(days=1)
    url = (
        f"https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?{st_params}"
        f"&data=tmpf&data=dwpf&data=sknt&data=gust&data=p01i&data=skyc1&data=skyc2&data=skyc3"
        f"&report_type=3"
        f"&year1={t0.year}&month1={t0.month}&day1={t0.day}"
        f"&year2={t1.year}&month2={t1.month}&day2={t1.day}"
        f"&tz=Etc%2FUTC&format=onlycomma&latlon=no&elev=no&missing=M&trace=0.0001&direct=no"
    )
    try:
        txt = http_get(url, timeout=45).decode("utf-8", errors="replace")
        for row in csv.DictReader(io.StringIO(txt)):
            sid = id_map.get(row.get("station", ""))
            if not sid:
                continue
            try:
                ts = dt.datetime.strptime(row["valid"][:16], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
            except Exception:
                continue
            hr = (ts + dt.timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
            if abs((ts - hr).total_seconds()) > 900:
                continue
            key = hr.strftime("%Y-%m-%dT%H:00Z")
            rec = out[sid].setdefault(key, {})

            def pf(col: str) -> float | None:
                v = row.get(col, "M")
                if v in ("", "M", "null", None):
                    return None
                try:
                    return float(v)
                except Exception:
                    return None

            tf = pf("tmpf")
            df = pf("dwpf")
            sk = pf("sknt")
            gu = pf("gust")
            p1 = pf("p01i")
            if tf is not None:
                rec["t2_f"] = round(tf, 2)
            if df is not None:
                rec["td_f"] = round(df, 2)
            if sk is not None:
                rec["wspd_mph"] = round(sk * 1.15078, 2)
            if gu is not None:
                rec["gust_mph"] = round(gu * 1.15078, 2)
            if p1 is not None:
                rec["precip_hr_in"] = round(p1, 3)
            skies = [SKY_OKTA_MAP[row[c].strip()] for c in ("skyc1", "skyc2", "skyc3") if row.get(c, "").strip() in SKY_OKTA_MAP]
            if skies:
                rec["sky"] = round(max(skies), 3)
    except Exception as e:
        log(f"[warn] ASOS batch fetch failed: {e}")
    return out


def fetch_snotel_one(st: dict, start_utc: dt.datetime, end_utc: dt.datetime) -> tuple[str, dict[str, dict]]:
    """Fetch hourly TOBS/WTEQ/PREC/SNWD from USDA NRCS (MST = UTC-7 year-round)."""
    site_num = st["id"].split(":")[1]
    s0 = (start_utc - dt.timedelta(days=1)).strftime("%Y-%m-%d")
    s1 = (end_utc + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    url = (
        f"https://wcc.sc.egov.usda.gov/reportGenerator/view_csv/customSingleStationReport/"
        f"hourly/{site_num}:NM:SNTL/{s0},{s1}/TOBS::value,WTEQ::value,PREC::value,SNWD::value"
    )
    obs: dict[str, dict] = {}
    try:
        txt = http_get(url, timeout=30).decode("utf-8", errors="replace")
        rows = [r for r in csv.reader(io.StringIO(txt)) if r and not r[0].startswith("#")]
        for r in rows[1:]:
            if len(r) < 4:
                continue
            try:
                ts_mst = dt.datetime.strptime(r[0][:16], "%Y-%m-%d %H:%M")
                ts_utc = (ts_mst + dt.timedelta(hours=7)).replace(tzinfo=dt.timezone.utc)
                key = ts_utc.strftime("%Y-%m-%dT%H:00Z")
            except Exception:
                continue
            rec: dict[str, float] = {}
            for col_i, name in ((1, "t2_f"), (2, "swe_in"), (3, "prec_cum_in"), (4, "snowd_in")):
                if col_i < len(r) and r[col_i] not in ("", "M"):
                    try:
                        val = float(r[col_i])
                        if name == "t2_f" and (-60.0 <= val <= 120.0):
                            rec[name] = round(val, 2)
                        elif name != "t2_f" and val >= 0.0:
                            rec[name] = round(val, 2)
                    except Exception:
                        pass
            if rec:
                obs[key] = rec
    except Exception as e:
        log(f"[warn] SNOTEL {st['id']} fetch failed: {e}")
    return st["id"], obs


def fetch_raws_one(st: dict, start_utc: dt.datetime, end_utc: dt.datetime) -> tuple[str, dict[str, dict]]:
    """Fetch RAWS hourly obs via NWS API (recent 7 days) + IEM HADS fallback (historical)."""
    sid = st["id"]
    obs: dict[str, dict] = {}
    now = dt.datetime.now(dt.timezone.utc)
    if (now - start_utc).days <= 7:
        try:
            url = f"https://api.weather.gov/stations/{sid}/observations?limit=200"
            data = json.loads(http_get(url, timeout=20))
            for feat in data.get("features", []):
                p = feat.get("properties") or {}
                ts_s = p.get("timestamp")
                if not ts_s:
                    continue
                ts = dt.datetime.fromisoformat(ts_s.replace("Z", "+00:00"))
                hr = (ts + dt.timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
                if abs((ts - hr).total_seconds()) > 900:
                    continue
                key = hr.strftime("%Y-%m-%dT%H:00Z")
                rec = obs.setdefault(key, {})
                tc = (p.get("temperature") or {}).get("value")
                tdc = (p.get("dewpoint") or {}).get("value")
                ws = (p.get("windSpeed") or {}).get("value")  # km/h in NWS API
                wg = (p.get("windGust") or {}).get("value")
                if tc is not None:
                    rec["t2_f"] = round(tc * 1.8 + 32.0, 2)
                if tdc is not None:
                    rec["td_f"] = round(tdc * 1.8 + 32.0, 2)
                if ws is not None:
                    rec["wspd_mph"] = round(ws * 0.621371, 2)
                if wg is not None:
                    rec["gust_mph"] = round(wg * 0.621371, 2)
        except Exception as e:
            log(f"[warn] NWS RAWS {sid} fetch failed: {e}")

    # Historical fallback via IEM HADS
    if not obs or (now - start_utc).days > 6:
        try:
            time.sleep(1.5)
            t0 = start_utc - dt.timedelta(hours=2)
            t1 = end_utc + dt.timedelta(days=1)
            url = (
                f"https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py?stations={sid}"
                f"&network=NM_DCP&year1={t0.year}&month1={t0.month}&day1={t0.day}"
                f"&year2={t1.year}&month2={t1.month}&day2={t1.day}&what=txt&delim=comma"
            )
            txt = http_get(url, timeout=30).decode("utf-8", errors="replace")
            reader = csv.DictReader(io.StringIO(txt))
            for row in reader:
                try:
                    ts = dt.datetime.strptime(row["valid"][:16], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
                except Exception:
                    continue
                hr = (ts + dt.timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
                if abs((ts - hr).total_seconds()) > 900:
                    continue
                key = hr.strftime("%Y-%m-%dT%H:00Z")
                rec = obs.setdefault(key, {})
                for col, val in row.items():
                    if not col or val in ("", "M", "None", None):
                        continue
                    try:
                        fv = float(val)
                    except Exception:
                        continue
                    if col.startswith("TA") and "t2_f" not in rec and -60 <= fv <= 120:
                        rec["t2_f"] = round(fv, 2)
                    elif col.startswith("TD") and "td_f" not in rec and -80 <= fv <= 100:
                        rec["td_f"] = round(fv, 2)
                    elif col.startswith("US") and "wspd_mph" not in rec and 0 <= fv <= 150:
                        rec["wspd_mph"] = round(fv, 2)
                    elif col.startswith("UG") and "gust_mph" not in rec and 0 <= fv <= 180:
                        rec["gust_mph"] = round(fv, 2)
        except Exception as e:
            log(f"[warn] IEM HADS {sid} fetch failed: {e}")
    return sid, obs


def load_or_fetch_obs(
    stations: list[dict],
    start_utc: dt.datetime,
    end_utc: dt.datetime,
    cache_dir: Path,
    refresh: bool = False,
) -> dict[str, dict[str, dict]]:
    cache_dir.mkdir(parents=True, exist_ok=True)
    tag = f"obs_{start_utc:%Y%m%d%H}_{end_utc:%Y%m%d%H}.json"
    cpath = cache_dir / tag
    if cpath.exists() and not refresh:
        return json.loads(cpath.read_text())

    asos_list = [s for s in stations if s["network"] == "ASOS"]
    sntl_list = [s for s in stations if s["network"] == "SNOTEL"]
    raws_list = [s for s in stations if s["network"] == "RAWS"]

    obs = fetch_asos_batch(asos_list, start_utc, end_utc)
    with cf.ThreadPoolExecutor(max_workers=5) as ex:
        for sid, data in ex.map(lambda s: fetch_snotel_one(s, start_utc, end_utc), sntl_list):
            obs[sid] = data
    for s in raws_list:
        sid, data = fetch_raws_one(s, start_utc, end_utc)
        obs[sid] = data

    cpath.write_text(json.dumps(obs, separators=(",", ":")))
    return obs


# --------------------------------------------------------------------------- HRRR Baseline Fetcher

HRRR_EXTRACT_HELPER = r"""
import concurrent.futures as cf, json, math, sys, urllib.request
import eccodes, numpy as np

cyc = sys.argv[1]
leads = [int(x) for x in sys.argv[2].split(",")]
stations = json.loads(sys.argv[3])
out_path = sys.argv[4]
ymd, hh = cyc[:10].replace("-", ""), cyc[11:13]
BASE = f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{ymd}/conus/hrrr.t{hh}z.wrfsfcf"
UA = {"User-Agent": "sf-woof-verify/1.0"}

def get(url, rng=None):
    h = dict(UA)
    if rng:
        h["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60).read()

def records(f):
    lines = get(f"{BASE}{f:02d}.grib2.idx").decode().strip().splitlines()
    rec = [l.split(":") for l in lines]
    out = []
    for i, r in enumerate(rec):
        a = int(r[1])
        b = int(rec[i + 1][1]) - 1 if i + 1 < len(rec) else None
        out.append((":".join(r[3:]), a, b))
    return out

def want(f, name):
    var, lev, step = (name.split(":") + ["", "", ""])[:3]
    if f == 0 and var == "HGT" and lev == "surface": return "hgt"
    if var == "TMP" and lev == "2 m above ground": return "t2"
    if var == "DPT" and lev == "2 m above ground": return "td2"
    if var == "UGRD" and lev == "10 m above ground": return "u10"
    if var == "VGRD" and lev == "10 m above ground": return "v10"
    if f > 0 and var == "WIND" and lev == "10 m above ground" and step == f"{f-1}-{f} hour max fcst": return "wmax"
    if f > 0 and var == "APCP" and lev == "surface" and step in (f"0-{f} hour acc fcst", f"0-{f // 24} day acc fcst" if f % 24 == 0 else "-"): return "apcp"
    if var == "SNOD" and lev == "surface": return "snod"
    if var == "TCDC" and lev == "entire atmosphere": return "tcdc"
    return None

need_f = sorted(set([0] + leads))
def fetch_one(f):
    got = {}
    for name, a, b in records(f):
        k = want(f, name)
        if k and k not in got:
            got[k] = get(f"{BASE}{f:02d}.grib2", (a, b))
    return f, got

raw = {}
with cf.ThreadPoolExecutor(6) as ex:
    for f, got in ex.map(fetch_one, need_f):
        raw[f] = got

# Locate station indices once from f00 HGT
gid0 = eccodes.codes_new_from_message(raw[0]["hgt"])
ni, nj = eccodes.codes_get(gid0, "Ni"), eccodes.codes_get(gid0, "Nj")
lats = eccodes.codes_get_array(gid0, "latitudes").reshape(nj, ni)
lons = eccodes.codes_get_array(gid0, "longitudes").reshape(nj, ni)
lons = np.where(lons > 180.0, lons - 360.0, lons)
hgt = eccodes.codes_get_values(gid0).reshape(nj, ni)
eccodes.codes_release(gid0)

st_ij = {}
for s in stations:
    cos_lat = math.cos(math.radians(s["lat"]))
    d2 = (lats - s["lat"]) ** 2 + ((lons - s["lon"]) * cos_lat) ** 2
    idx = int(np.argmin(d2))
    iy, ix = divmod(idx, ni)
    st_ij[s["id"]] = (iy, ix, float(hgt[iy, ix]))

result = {"cycle": cyc, "leads": {}}
for f in leads:
    g = raw[f]
    dec = {}
    for k, buf in g.items():
        if k == "hgt":
            continue
        gid = eccodes.codes_new_from_message(buf)
        dec[k] = eccodes.codes_get_values(gid).reshape(nj, ni)
        eccodes.codes_release(gid)
    f_out = {}
    for s in stations:
        sid = s["id"]
        iy, ix, zh = st_ij[sid]
        rec = {"hgt_m": round(zh, 1)}
        if "t2" in dec:
            t_raw = (float(dec["t2"][iy, ix]) - 273.15) * 1.8 + 32.0
            rec["t2_f"] = round(t_raw, 2)
            rec["t2_adj_f"] = round(t_raw - (6.5e-3 * 1.8) * (s["elev_m"] - zh), 2)
        if "td2" in dec:
            rec["td_f"] = round((float(dec["td2"][iy, ix]) - 273.15) * 1.8 + 32.0, 2)
        if "u10" in dec and "v10" in dec:
            u, v = float(dec["u10"][iy, ix]), float(dec["v10"][iy, ix])
            rec["wspd_mph"] = round(math.hypot(u, v) * 2.236936, 2)
        if "wmax" in dec:
            rec["gust_mph"] = round(float(dec["wmax"][iy, ix]) * 2.236936, 2)
        if "apcp" in dec:
            rec["precip_in"] = round(float(dec["apcp"][iy, ix]) / 25.4, 3)
        if "snod" in dec:
            rec["snowd_in"] = round(float(dec["snod"][iy, ix]) * 39.3701, 2)
        if "tcdc" in dec:
            rec["sky"] = round(max(0.0, min(1.0, float(dec["tcdc"][iy, ix]) / 100.0)), 3)
        f_out[sid] = rec
    result["leads"][str(f)] = f_out

with open(out_path, "w") as fp:
    json.dump(result, fp, separators=(",", ":"))
"""


def load_or_fetch_hrrr_stations(
    cycle: str,
    leads: list[int],
    stations: list[dict],
    cache_dir: Path,
    grib_python: Path,
    refresh: bool = False,
) -> dict:
    cyc_clean = cycle.rstrip("Z")
    cache_dir.mkdir(parents=True, exist_ok=True)
    lead_tag = "-".join(str(x) for x in sorted(leads))
    cpath = cache_dir / f"hrrr_{cyc_clean.replace(':', '')}_L{lead_tag}.json"
    if cpath.exists() and not refresh:
        return json.loads(cpath.read_text())

    py = str(grib_python) if grib_python.exists() else sys.executable
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as tf:
        tf.write(HRRR_EXTRACT_HELPER)
        helper = Path(tf.name)
    try:
        r = subprocess.run(
            [py, str(helper), cyc_clean, ",".join(str(x) for x in leads), json.dumps(stations), str(cpath)],
            capture_output=True, text=True, timeout=180,
        )
        if r.returncode != 0:
            raise RuntimeError(f"HRRR extract failed for {cyc_clean}: {r.stderr[-600:]}")
        return json.loads(cpath.read_text())
    finally:
        helper.unlink(missing_ok=True)


# --------------------------------------------------------------------------- WOOF Domain Extraction

def extract_woof_domain_stations(sfc_path: Path, static_path: Path, stations: list[dict], leads: list[int]) -> dict[int, dict[str, dict]]:
    W = np.load(sfc_path, allow_pickle=False)
    S = np.load(static_path, allow_pickle=False)
    xlat = S["XLAT"][0] if S["XLAT"].ndim == 3 else S["XLAT"]
    xlon = S["XLONG"][0] if S["XLONG"].ndim == 3 else S["XLONG"]
    hgt = S["HGT"][0] if S["HGT"].ndim == 3 else S["HGT"]
    nt = int(W["T2"].shape[0])
    # Map lead hours cleanly (handle 15-min d02 if ever encountered)
    files = [str(x) for x in W["files"]]
    t0 = dt.datetime.strptime(files[0][11:30], "%Y-%m-%d_%H_%M_%S").replace(tzinfo=dt.timezone.utc)
    lead_to_idx: dict[int, int] = {}
    for idx, fn in enumerate(files):
        tf = dt.datetime.strptime(fn[11:30], "%Y-%m-%d_%H_%M_%S").replace(tzinfo=dt.timezone.utc)
        dh = (tf - t0).total_seconds() / 3600.0
        if abs(dh - round(dh)) < 1e-3:
            lead_to_idx[int(round(dh))] = idx

    st_ij: dict[str, tuple[int, int, float]] = {}
    for s in stations:
        hit = nearest_idx(xlat, xlon, s["lat"], s["lon"], max_deg=0.04)
        if hit is not None:
            iy, ix, _ = hit
            st_ij[s["id"]] = (iy, ix, float(hgt[iy, ix]))

    out: dict[int, dict[str, dict]] = {}
    for f in leads:
        idx = lead_to_idx.get(f)
        if idx is None or idx >= nt:
            continue
        f_out: dict[str, dict] = {}
        t2_arr = W["T2"][idx]
        q2_arr = W["Q2"][idx] if "Q2" in W else None
        p_arr = W["PSFC"][idx] if "PSFC" in W else None
        u10_arr = W["U10"][idx] if "U10" in W else None
        v10_arr = W["V10"][idx] if "V10" in W else None
        wmax_arr = W["WSPD10MAX"][idx] if "WSPD10MAX" in W else None
        rain_arr = W["RAINNC"][idx] if "RAINNC" in W else None
        snowh_arr = W["SNOWH"][idx] if "SNOWH" in W else None
        tcc_arr = W["TCC"][idx] if "TCC" in W else None

        for s in stations:
            sid = s["id"]
            if sid not in st_ij:
                continue
            iy, ix, zm = st_ij[sid]
            t_raw = (float(t2_arr[iy, ix]) - 273.15) * 1.8 + 32.0
            rec: dict[str, Any] = {
                "hgt_m": round(zm, 1),
                "hgt_diff_m": round(zm - s["elev_m"], 1),
                "t2_f": round(t_raw, 2),
                "t2_adj_f": round(t_raw - LAPSE_F_PER_M * (s["elev_m"] - zm), 2),
            }
            if q2_arr is not None and p_arr is not None:
                td = tdew_f_from_q_p(float(q2_arr[iy, ix]), float(p_arr[iy, ix]))
                if td is not None:
                    rec["td_f"] = round(min(td, t_raw), 2)
            if u10_arr is not None and v10_arr is not None:
                rec["wspd_mph"] = round(math.hypot(float(u10_arr[iy, ix]), float(v10_arr[iy, ix])) * MPH, 2)
            if wmax_arr is not None and f > 0:
                rec["gust_mph"] = round(float(wmax_arr[iy, ix]) * MPH, 2)
            if rain_arr is not None:
                rec["precip_in"] = round(float(rain_arr[iy, ix]) / 25.4, 3)
            if snowh_arr is not None:
                rec["snowd_in"] = round(float(snowh_arr[iy, ix]) * 39.3701, 2)
            if tcc_arr is not None:
                rec["sky"] = round(max(0.0, min(1.0, float(tcc_arr[iy, ix]))), 3)
            f_out[sid] = rec
        out[f] = f_out
    return out


# --------------------------------------------------------------------------- Scoring & Bootstrap

def block_bootstrap_mae(pairs: list[dict], model_key: str, var_obs: str, var_mod: str, n_boot: int = 1000) -> dict | None:
    """Paired cycle-block bootstrap MAE, RMSE, Bias, and 95% CI."""
    by_cyc: dict[str, list[float]] = {}
    for p in pairs:
        obs_v = (p.get("obs") or {}).get(var_obs)
        mod_v = (p.get(model_key) or {}).get(var_mod)
        if obs_v is None or mod_v is None:
            continue
        by_cyc.setdefault(p["cycle"], []).append(float(mod_v) - float(obs_v))
    if not by_cyc:
        return None
    all_e = np.concatenate([np.array(v, dtype=float) for v in by_cyc.values()])
    mae = float(np.mean(np.abs(all_e)))
    bias = float(np.mean(all_e))
    rmse = float(np.sqrt(np.mean(all_e ** 2)))
    cycs = list(by_cyc.keys())
    if len(cycs) >= 2:
        rng = np.random.default_rng(2026)
        b_maes = []
        arrs = [np.abs(np.array(by_cyc[c], dtype=float)) for c in cycs]
        for _ in range(n_boot):
            idx = rng.integers(0, len(arrs), size=len(arrs))
            s = np.concatenate([arrs[i] for i in idx])
            b_maes.append(float(np.mean(s)))
        ci = [round(float(np.percentile(b_maes, 2.5)), 2), round(float(np.percentile(b_maes, 97.5)), 2)]
    else:
        ci = [round(mae, 2), round(mae, 2)]
    return {"n": int(all_e.size), "cycles": len(cycs), "mae": round(mae, 2), "bias": round(bias, 2), "rmse": round(rmse, 2), "ci": ci}


def paired_delta_mae(pairs: list[dict], arm_a: str, arm_b: str, var_obs: str, var_mod: str, n_boot: int = 1000) -> dict | None:
    """Strict paired comparison (only rows where BOTH arm_a and arm_b + obs exist). Negative delta = arm_a beats arm_b."""
    by_cyc: dict[str, list[tuple[float, float]]] = {}
    for p in pairs:
        ov = (p.get("obs") or {}).get(var_obs)
        av = (p.get(arm_a) or {}).get(var_mod)
        bv = (p.get(arm_b) or {}).get(var_mod)
        if ov is None or av is None or bv is None:
            continue
        by_cyc.setdefault(p["cycle"], []).append((abs(float(av) - float(ov)), abs(float(bv) - float(ov))))
    if not by_cyc:
        return None
    flat = [x for v in by_cyc.values() for x in v]
    a_mae = float(np.mean([x[0] for x in flat]))
    b_mae = float(np.mean([x[1] for x in flat]))
    delta = a_mae - b_mae
    cycs = list(by_cyc.keys())
    if len(cycs) >= 2:
        rng = np.random.default_rng(2026)
        arrs = [np.array(by_cyc[c], dtype=float) for c in cycs]
        deltas = []
        for _ in range(n_boot):
            idx = rng.integers(0, len(arrs), size=len(arrs))
            cat = np.vstack([arrs[i] for i in idx])
            deltas.append(float(np.mean(cat[:, 0]) - np.mean(cat[:, 1])))
        d_ci = [round(float(np.percentile(deltas, 2.5)), 2), round(float(np.percentile(deltas, 97.5)), 2)]
    else:
        d_ci = [round(delta, 2), round(delta, 2)]
    return {
        "n": len(flat), "cycles": len(cycs),
        f"{arm_a}_mae": round(a_mae, 2), f"{arm_b}_mae": round(b_mae, 2),
        "delta_mae": round(delta, 2), "delta_ci": d_ci,
    }


def summarize_pairs(pairs: list[dict], leads: list[int], stations: list[dict], window_label: str) -> tuple[dict, dict]:
    st_by_id = {s["id"]: s for s in stations}
    # For each row, define best WOOF arm ("woof_best": d02 if present else d01)
    for p in pairs:
        p["woof_best"] = p.get("woof_d02") or p.get("woof_d01")

    scoreboard: dict[str, Any] = {
        "schema": "sfwx.scoreboard/v1",
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window": window_label,
        "cycles": sorted({p["cycle"] for p in pairs}),
        "leads": leads,
        "overall_t2_adj": paired_delta_mae(pairs, "woof_best", "hrrr", "t2_f", "t2_adj_f"),
        "overall_t2_raw": paired_delta_mae(pairs, "woof_best", "hrrr", "t2_f", "t2_f"),
        "d02_vs_hrrr_t2_adj": paired_delta_mae([p for p in pairs if p.get("woof_d02")], "woof_d02", "hrrr", "t2_f", "t2_adj_f"),
        "d02_vs_d01_t2_adj": paired_delta_mae([p for p in pairs if p.get("woof_d02") and p.get("woof_d01")], "woof_d02", "woof_d01", "t2_f", "t2_adj_f"),
        "overall_wspd": paired_delta_mae(pairs, "woof_best", "hrrr", "wspd_mph", "wspd_mph"),
        "overall_sky": paired_delta_mae(pairs, "woof_best", "hrrr", "sky", "sky"),
        "by_lead": {},
        "by_network": {},
        "by_station": {},
    }

    for L in leads:
        lp = [p for p in pairs if p["lead_h"] == L]
        if not lp:
            continue
        scoreboard["by_lead"][str(L)] = {
            "t2_adj": paired_delta_mae(lp, "woof_best", "hrrr", "t2_f", "t2_adj_f"),
            "t2_raw": paired_delta_mae(lp, "woof_best", "hrrr", "t2_f", "t2_f"),
            "d02_t2_adj": paired_delta_mae([p for p in lp if p.get("woof_d02")], "woof_d02", "hrrr", "t2_f", "t2_adj_f"),
            "wspd": paired_delta_mae(lp, "woof_best", "hrrr", "wspd_mph", "wspd_mph"),
        }

    for net in ("ASOS", "SNOTEL", "RAWS"):
        npairs = [p for p in pairs if p.get("network") == net]
        if npairs:
            scoreboard["by_network"][net] = {
                "t2_adj": paired_delta_mae(npairs, "woof_best", "hrrr", "t2_f", "t2_adj_f"),
                "t2_raw": paired_delta_mae(npairs, "woof_best", "hrrr", "t2_f", "t2_f"),
                "wspd": paired_delta_mae(npairs, "woof_best", "hrrr", "wspd_mph", "wspd_mph"),
            }

    verify_rows = []
    for s in stations:
        sid = s["id"]
        sp = [p for p in pairs if p["station_id"] == sid]
        if not sp:
            continue
        w_adj = block_bootstrap_mae(sp, "woof_best", "t2_f", "t2_adj_f")
        h_adj = block_bootstrap_mae(sp, "hrrr", "t2_f", "t2_adj_f")
        d_adj = paired_delta_mae(sp, "woof_best", "hrrr", "t2_f", "t2_adj_f")
        d_raw = paired_delta_mae(sp, "woof_best", "hrrr", "t2_f", "t2_f")
        w_sp = paired_delta_mae(sp, "woof_best", "hrrr", "wspd_mph", "wspd_mph")
        scoreboard["by_station"][sid] = {
            "name": s["name"], "network": s["network"], "in_d02": s["in_d02"],
            "elev_ft": int(round(s["elev_m"] * FT)),
            "woof": w_adj, "hrrr": h_adj, "delta_t2_adj": d_adj, "delta_t2_raw": d_raw, "wspd": w_sp,
        }
        if w_adj and h_adj and s.get("headline", True):
            verify_rows.append({
                "id": sid,
                "name": s["name"],
                "network": s["network"],
                "grid": "d02_333m" if s["in_d02"] else "d01_1km",
                "elev_ft": int(round(s["elev_m"] * FT)),
                "n": d_adj["n"] if d_adj else w_adj["n"],
                "woof": w_adj["mae"],
                "hrrr": h_adj["mae"],
                "woof_ci": w_adj["ci"],
                "hrrr_ci": h_adj["ci"],
                "delta": d_adj["delta_mae"] if d_adj else round(w_adj["mae"] - h_adj["mae"], 2),
                "delta_ci": d_adj["delta_ci"] if d_adj else None,
            })

    verify_json = {
        "schema": "sfwx.verify/v1",
        "sample": False,
        "generated_utc": scoreboard["generated_utc"],
        "window": window_label,
        "leads": leads,
        "metric": "2 m temperature MAE (lapse-adjusted 6.5 K/km)",
        "units": "°F",
        "overall": scoreboard["overall_t2_adj"],
        "by_lead": scoreboard["by_lead"],
        "rows": verify_rows,
    }
    return scoreboard, verify_json


def fetch_source_coop_run(cycle: str, mode: str, dest: Path) -> Path:
    cyc_z = cycle if cycle.endswith("Z") else f"{cycle}Z"
    base = f"{PUBLIC_BASE}/{mode}/runs/{cyc_z}"
    dest.mkdir(parents=True, exist_ok=True)
    for fn in ("d01_sfc.npz", "d01_static.npz", "d02_sfc.npz", "d02_static.npz"):
        fp = dest / fn
        if fp.exists():
            continue
        try:
            data = http_get(f"{base}/{fn}", timeout=120)
            fp.write_bytes(data)
        except Exception as e:
            if fn.startswith("d01"):
                raise RuntimeError(f"Failed downloading {base}/{fn}: {e}")
    return dest


def main() -> None:
    ap = argparse.ArgumentParser(description="Score WOOF (333 m & 1 km) vs same-cycle HRRR at station obs.")
    ap.add_argument("--cycles", nargs="+", required=True, help="Cycle(s) YYYY-MM-DDTHH[Z]")
    ap.add_argument("--leads", default="6,12,24,36", help="Comma-separated lead hours (default: 6,12,24,36)")
    ap.add_argument("--run-dir", type=Path, default=None, help="Local dir with d01/d02 .npz (single-cycle mode)")
    ap.add_argument("--source-coop", choices=("live", "backfill"), default="live", help="Source Coop mode when --run-dir unset")
    ap.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--grib-python", type=Path, default=DEFAULT_GRIB_PY)
    ap.add_argument("--out-dir", type=Path, default=ROOT / "data" / "verify_out")
    ap.add_argument("--append-pairs", type=Path, default=None, help="Optional existing pairs.jsonl to merge/upsert")
    ap.add_argument("--refresh-obs", action="store_true")
    ap.add_argument("--window-label", default="")
    args = ap.parse_args()

    leads = [int(x.strip()) for x in args.leads.split(",") if x.strip()]
    now = dt.datetime.now(dt.timezone.utc)
    cycles = [c.rstrip("Z") for c in args.cycles]

    # Determine overall obs date span across all cycles
    t_inits = [dt.datetime.strptime(c, "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc) for c in cycles]
    obs_start = min(t_inits)
    obs_end = min(now, max(t_inits) + dt.timedelta(hours=max(leads) + 2))
    log(f"Fetching obs for {len(STATIONS)} verified stations ({obs_start:%Y-%m-%d %HZ} -> {obs_end:%Y-%m-%d %HZ})...")
    obs_by_st = load_or_fetch_obs(STATIONS, obs_start, obs_end, args.cache_dir, refresh=args.refresh_obs)
    obs_counts = {sid: len(v) for sid, v in obs_by_st.items() if v}
    log(f"Loaded obs for {len(obs_counts)}/{len(STATIONS)} stations: {obs_counts}")

    existing_map: dict[tuple[str, int, str], dict] = {}
    if args.append_pairs and args.append_pairs.exists():
        for ln in args.append_pairs.read_text().splitlines():
            if ln.strip():
                r = json.loads(ln)
                existing_map[(r["cycle"], int(r["lead_h"]), r["station_id"])] = r

    for cyc in cycles:
        t_init = dt.datetime.strptime(cyc, "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
        valid_leads = [L for L in leads if t_init + dt.timedelta(hours=L) <= now - dt.timedelta(minutes=15)]
        if not valid_leads:
            log(f"Skipping {cyc}Z: no requested leads ({leads}) have elapsed yet.")
            continue
        log(f"Scoring cycle {cyc}Z at elapsed leads {valid_leads}...")

        if args.run_dir and len(cycles) == 1:
            rdir = args.run_dir
        else:
            rdir = fetch_source_coop_run(cyc, args.source_coop, args.cache_dir / "runs" / f"{cyc}Z")

        w_d1 = extract_woof_domain_stations(rdir / "d01_sfc.npz", rdir / "d01_static.npz", STATIONS, valid_leads)
        w_d2 = (
            extract_woof_domain_stations(rdir / "d02_sfc.npz", rdir / "d02_static.npz", STATIONS, valid_leads)
            if (rdir / "d02_sfc.npz").exists() and (rdir / "d02_static.npz").exists()
            else {}
        )
        hrrr = load_or_fetch_hrrr_stations(cyc, valid_leads, STATIONS, args.cache_dir, args.grib_python, refresh=args.refresh_obs)

        for L in valid_leads:
            valid_key = (t_init + dt.timedelta(hours=L)).strftime("%Y-%m-%dT%H:00Z")
            h_lead = (hrrr.get("leads") or {}).get(str(L), {})
            d1_lead = w_d1.get(L, {})
            d2_lead = w_d2.get(L, {})
            for s in STATIONS:
                sid = s["id"]
                ob = (obs_by_st.get(sid) or {}).get(valid_key)
                if not ob or sid not in d1_lead:
                    continue
                rec = {
                    "cycle": f"{cyc}Z",
                    "lead_h": L,
                    "valid_utc": valid_key,
                    "station_id": sid,
                    "station_name": s["name"],
                    "network": s["network"],
                    "in_d02": s["in_d02"],
                    "elev_m": s["elev_m"],
                    "obs": ob,
                    "woof_d01": d1_lead.get(sid),
                    "woof_d02": d2_lead.get(sid),
                    "hrrr": h_lead.get(sid),
                }
                existing_map[(rec["cycle"], L, sid)] = rec

    all_pairs = sorted(existing_map.values(), key=lambda r: (r["cycle"], r["lead_h"], r["station_id"]))
    args.out_dir.mkdir(parents=True, exist_ok=True)
    pairs_path = args.append_pairs or (args.out_dir / "pairs.jsonl")
    pairs_path.parent.mkdir(parents=True, exist_ok=True)
    pairs_path.write_text("\n".join(json.dumps(r, separators=(",", ":")) for r in all_pairs) + ("\n" if all_pairs else ""))

    win = args.window_label or (f"{cycles[0]}Z" if len(cycles) == 1 else f"{len(cycles)} cycles ({min(cycles)}..{max(cycles)})")
    sb, vj = summarize_pairs(all_pairs, leads, STATIONS, win)
    (args.out_dir / "scoreboard.json").write_text(json.dumps(sb, indent=2) + "\n")
    (args.out_dir / "verify.json").write_text(json.dumps(vj, indent=1, ensure_ascii=False) + "\n")

    print("\n=== VERIFICATION SUMMARY (WOOF vs same-cycle HRRR) ===")
    print(f"Pairs scored: {len(all_pairs)} | Cycles: {len(sb['cycles'])}")
    print(f"Overall T2 MAE (lapse-adj 6.5 K/km): {sb['overall_t2_adj']}")
    print(f"Overall T2 MAE (raw unadjusted):     {sb['overall_t2_raw']}")
    print(f"d02 (333m) vs HRRR T2 MAE (adj):     {sb['d02_vs_hrrr_t2_adj']}")
    print(f"d02 (333m) vs d01 (1km) T2 MAE:      {sb['d02_vs_d01_t2_adj']}")
    print(f"Overall Wind Speed MAE (mph):        {sb['overall_wspd']}")
    for L, blk in sb["by_lead"].items():
        print(f"  Lead f{int(L):02d}: T2_adj={blk['t2_adj']} | T2_raw={blk['t2_raw']} | WSPD={blk['wspd']}")
    for net, blk in sb["by_network"].items():
        print(f"  Net {net:6s}: T2_adj={blk['t2_adj']} | T2_raw={blk['t2_raw']}")
    for row in vj["rows"]:
        print(f"  {row['id']:9s} ({row['grid']:8s}, {row['elev_ft']:5d}ft, n={row['n']:2d}): WOOF={row['woof']:4.2f}F vs HRRR={row['hrrr']:4.2f}F (delta={row['delta']:+5.2f}F)")


if __name__ == "__main__":
    main()
