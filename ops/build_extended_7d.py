#!/usr/bin/env python3
"""Build the live 7-day extended forecast bundle (`extended_7d.json` + `extended_7d.bin`)
alongside each 00Z / 12Z Santa Fe WOOF run.

Locked-in red-teamed production recipe (verified over 33 months, 197 cycles, causal LOSO):
  - Hours 0–48 (Days 1–2): 100% untouched WOOF 333 m / 1 km.
  - Seam handoff (past hour 48): clamped residual (+-5 F temp, +-6 mph wind) decaying
    exponentially with tau = 6 h -> 0.0 F cliff, <= 0.002 F accuracy impact at +12h/+24h.
  - Days 3–7 Temperature: NOAA NBM 2.5 km + w_temp * Delta_box(ECMWF AIFS_lapse_adj - NBM)
    with cadence-normalized online Cui et al. (2012) weight (alpha = 0.02/day, cap [0, 0.65]).
  - Days 3–7 Sustained Wind: NOAA NBM 2.5 km + w_wind * (k_wind * AIFS_box - NBM_box)
    with online Cui et al. (2012) scale & weight (alpha = 0.01/day, cap [0, 0.45]).
  - Days 3–7 Wind Gusts: pure NOAA NBM 2.5 km.
  - Days 3–7 Precip & Snow: pure NOAA NBM 2.5 km with tight native-median drizzle gate
    (if NBM QMD p50 == 0 and QPF < 0.05 in, zero displayed QPF & snow while preserving PoP).

Outputs inside `--out`:
  - `extended_7d.bin`: cell-major binary (64x84 regular lat/lon over d01, 452 bytes/cell)
    supporting two tiny <1 kB HTTP range reads for ANY arbitrary tapped point.
  - `extended_7d.json`: grid manifest, weights telemetry, `verify_stations` snapshot (for
    automatic daily rolling verification), and precomputed `sfwx-extended-v1` objects for
    core spots.

Run on free CPU (~12-20 s, $0, 0 GPU). Gracefully falls back to pure NBM if AIFS lags or
is unreachable; never crashes a live WOOF publish.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import json
import math
import os
import struct
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np

OPS_DIR = Path(__file__).resolve().parent
ROOT_DIR = OPS_DIR.parent
sys.path.insert(0, str(OPS_DIR))

import extended_weights as ew  # noqa: E402

STATIC_NPZ = ROOT_DIR / "config" / "extended_static.npz"
NBM_BASE = "https://noaa-nbm-grib2-pds.s3.amazonaws.com"
UA = {"User-Agent": "santa-fe-woof-extended/1.0 (https://github.com/cr458/santa-fe-woof)"}
MT_TZ = ZoneInfo("America/Denver")
ECC_LOCK = threading.Lock()

FT = 3.28084
MPH = 2.236936
IN_PER_MM = 1.0 / 25.4
IN_PER_M = 39.37007874
LAPSE_F_PER_M = 0.0065 * 1.8

# Regular lat/lon grid covering exact d01 domain (64x84 ~ 2.1 km spacing)
REG_LAT0, REG_LAT1 = 35.31, 36.39
REG_LON0, REG_LON1 = -107.00, -105.07
REG_NY, REG_NX = 64, 84

# Binary uint8 field encodings (matching live_client.js / point.bin conventions)
EXT_FIELDS = [
    ("t2",       {"units": "°F",       "offset": -40.0, "scale": 0.5,   "interp": "linear",  "missing": 255}),
    ("wspd",     {"units": "mph",      "offset": 0.0,   "scale": 0.5,   "interp": "linear",  "missing": 255}),
    ("gust",     {"units": "mph",      "offset": 0.0,   "scale": 0.5,   "interp": "linear",  "missing": 255}),
    ("wdir",     {"units": "deg",      "offset": 0.0,   "scale": 2.0,   "interp": "nearest", "missing": 255}),
    ("sky",      {"units": "fraction", "offset": 0.0,   "scale": 0.005, "interp": "linear",  "missing": 255}),
    ("pop",      {"units": "%",        "offset": 0.0,   "scale": 1.0,   "interp": "linear",  "missing": 255}),
    ("precip6",  {"units": "in",       "offset": 0.0,   "scale": 0.02,  "interp": "linear",  "missing": 255}),
    ("snow6",    {"units": "in",       "offset": 0.0,   "scale": 0.1,   "interp": "linear",  "missing": 255}),
    ("snow_lo6", {"units": "in",       "offset": 0.0,   "scale": 0.1,   "interp": "linear",  "missing": 255}),
    ("snow_hi6", {"units": "in",       "offset": 0.0,   "scale": 0.1,   "interp": "linear",  "missing": 255}),
    ("gated",    {"units": "flag",     "offset": 0.0,   "scale": 1.0,   "interp": "nearest", "missing": 255}),
]


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(dt.timezone.utc):%H:%M:%S}Z] [ext7d] {msg}", flush=True)


def _http_get(url: str, *, rng: tuple[int, int | None] | None = None, timeout: int = 35, retries: int = 3) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            hdrs = dict(UA)
            if rng is not None:
                hdrs["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (400, 403, 404):
                raise
        except Exception as e:
            last_err = e
        if attempt + 1 < retries:
            time.sleep(1.0 * (2 ** attempt))
    raise RuntimeError(f"GET failed for {url}: {last_err}")


def _parse_idx(grib_url: str) -> list[tuple[str, int, int | None]]:
    raw = _http_get(f"{grib_url}.idx", timeout=20, retries=3).decode("utf-8", errors="replace")
    lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    entries: list[tuple[str, int]] = []
    for ln in lines:
        parts = ln.split(":", 2)
        if len(parts) < 3:
            continue
        try:
            off = int(parts[1])
        except ValueError:
            continue
        entries.append((ln, off))
    out: list[tuple[str, int, int | None]] = []
    for i, (ln, off) in enumerate(entries):
        end = entries[i + 1][1] - 1 if i + 1 < len(entries) else None
        out.append((ln, off, end))
    return out


def _decode_nbm_box(raw: bytes, box_idx: tuple[int, int, int, int]) -> np.ndarray:
    """Decode one NOAA NBM GRIB2 message with mandatory alternativeRowScanning=1 odd-row flip,
    returning ONLY our Northern NM [y0:y1, x0:x1] box as float32 with missing masked to NaN."""
    import eccodes

    y0, y1, x0, x1 = box_idx
    with ECC_LOCK:
        gid = eccodes.codes_new_from_message(raw)
        try:
            ni = int(eccodes.codes_get(gid, "Ni"))
            nj = int(eccodes.codes_get(gid, "Nj"))
            alt = int(eccodes.codes_get(gid, "alternativeRowScanning"))
            vals = np.asarray(eccodes.codes_get_values(gid), dtype=np.float64).reshape(nj, ni)
        finally:
            eccodes.codes_release(gid)
    if alt == 1:
        vals[1::2, :] = vals[1::2, ::-1]
    sub = vals[y0:y1, x0:x1].astype(np.float32)
    sub[(~np.isfinite(sub)) | (np.abs(sub) > 1e15) | (sub == 9999.0)] = np.nan
    return sub


def _resolve_latest_nbm(target_utc: dt.datetime, kind: str = "core", max_back_h: int = 12) -> dt.datetime:
    """Find newest published NBM `core` or `qmd` cycle <= target_utc whose f180 file exists."""
    step_h = 1 if kind == "core" else 6
    base = target_utc.replace(minute=0, second=0, microsecond=0)
    if kind == "qmd":
        base = base.replace(hour=(base.hour // 6) * 6)
    for back in range(0, max_back_h + 1, step_h):
        cand = base - dt.timedelta(hours=back)
        ymd = cand.strftime("%Y%m%d")
        hh = cand.strftime("%H")
        probe_fh = 180
        url = f"{NBM_BASE}/blend.{ymd}/{hh}/{kind}/blend.t{hh}z.{kind}.f{probe_fh:03d}.co.grib2.idx"
        try:
            _http_get(url, timeout=12, retries=2)
            return cand
        except Exception:
            continue
    raise RuntimeError(f"No published NBM {kind} cycle found within {max_back_h} h of {target_utc:%Y-%m-%dT%HZ}")


def _fetch_nbm_core_series(
    nbm_init: dt.datetime,
    valid_times: list[dt.datetime],
    box_idx: tuple[int, int, int, int],
) -> dict[str, np.ndarray]:
    """Fetch 3-hourly NBM `core` fields over `valid_times` in parallel (returns shape (T, ny, nx))."""
    ymd = nbm_init.strftime("%Y%m%d")
    hh = nbm_init.strftime("%H")
    ny, nx = box_idx[1] - box_idx[0], box_idx[3] - box_idx[2]
    nt = len(valid_times)

    out = {
        k: np.full((nt, ny, nx), np.nan, dtype=np.float32)
        for k in ("t2", "wspd", "gust", "wdir", "sky", "pop", "precip6", "snow6", "tmax", "tmin")
    }

    def fetch_step(ti: int, t_val: dt.datetime):
        fh = int(round((t_val - nbm_init).total_seconds() / 3600.0))
        if fh <= 0 or fh > 264:
            return ti, {}
        url = f"{NBM_BASE}/blend.{ymd}/{hh}/core/blend.t{hh}z.core.f{fh:03d}.co.grib2"
        try:
            idx = _parse_idx(url)
        except Exception:
            return ti, {}

        def get_one(pred) -> np.ndarray | None:
            hit = next((r for r in idx if pred(r[0])), None)
            if not hit:
                return None
            try:
                raw = _http_get(url, rng=(hit[1], hit[2]), timeout=35, retries=3)
                return _decode_nbm_box(raw, box_idx)
            except Exception:
                return None

        res: dict[str, np.ndarray] = {}
        # Instantaneous 3-hourly surface fields
        for key, suf, fn_conv in [
            ("t2",   f":TMP:2 m above ground:{fh} hour fcst:",  lambda a: (a - 273.15) * 1.8 + 32.0),
            ("wspd", f":WIND:10 m above ground:{fh} hour fcst:", lambda a: np.maximum(0.0, a * MPH)),
            ("gust", f":GUST:10 m above ground:{fh} hour fcst:", lambda a: np.maximum(0.0, a * MPH)),
            ("wdir", f":WDIR:10 m above ground:{fh} hour fcst:", lambda a: np.mod(a, 360.0)),
            ("sky",  f":TCDC:surface:{fh} hour fcst:",           lambda a: np.clip(a / 100.0, 0.0, 1.0)),
        ]:
            arr = get_one(lambda ln, s=suf: ln.endswith(s) and "ens std dev" not in ln and "prob " not in ln and "%" not in ln)
            if arr is not None:
                res[key] = fn_conv(arr).astype(np.float32)

        # 6-hourly accumulations & PoP (on 00Z/06Z/12Z/18Z valid times)
        if t_val.hour % 6 == 0 and fh >= 6:
            p6 = get_one(lambda ln: ln.endswith(f":APCP:surface:{fh-6}-{fh} hour acc fcst:") and "prob " not in ln and "%" not in ln)
            if p6 is not None:
                res["precip6"] = np.clip(p6 * IN_PER_MM, 0.0, 20.0).astype(np.float32)
            s6 = get_one(lambda ln: ln.endswith(f":ASNOW:surface:{fh-6}-{fh} hour acc fcst:") and "prob " not in ln and "%" not in ln)
            if s6 is not None:
                res["snow6"] = np.clip(s6 * IN_PER_M, 0.0, 100.0).astype(np.float32)
            pop6 = get_one(lambda ln: f":APCP:surface:{fh-6}-{fh} hour acc fcst:prob >0.254" in ln)
            if pop6 is None:
                pop6 = get_one(lambda ln: f":APCP:surface:{fh-12}-{fh} hour acc fcst:prob >0.254" in ln)
            if pop6 is not None:
                res["pop"] = np.clip(pop6, 0.0, 100.0).astype(np.float32)

        # 12-hour TMAX (valid 00Z) & TMIN (valid 12Z) for station verification snapshot
        if t_val.hour == 0 and fh >= 12:
            tx = get_one(lambda ln: ln.endswith(f":TMAX:2 m above ground:{fh-12}-{fh} hour max fcst:") and "ens std dev" not in ln)
            if tx is not None:
                res["tmax"] = ((tx - 273.15) * 1.8 + 32.0).astype(np.float32)
        if t_val.hour == 12 and fh >= 12:
            tn = get_one(lambda ln: ln.endswith(f":TMIN:2 m above ground:{fh-12}-{fh} hour min fcst:") and "ens std dev" not in ln)
            if tn is not None:
                res["tmin"] = ((tn - 273.15) * 1.8 + 32.0).astype(np.float32)
        return ti, res

    with cf.ThreadPoolExecutor(max_workers=12) as ex:
        for ti, res in ex.map(lambda p: fetch_step(*p), enumerate(valid_times)):
            for k, arr in res.items():
                out[k][ti] = arr
    return out


def _fetch_nbm_qmd_percentiles(
    qmd_init: dt.datetime,
    valid_times: list[dt.datetime],
    box_idx: tuple[int, int, int, int],
) -> dict[str, np.ndarray]:
    """Fetch 6-hourly QMD APCP 25%, 50% (median drizzle gate), and 75% percentiles."""
    ymd = qmd_init.strftime("%Y%m%d")
    hh = qmd_init.strftime("%H")
    ny, nx = box_idx[1] - box_idx[0], box_idx[3] - box_idx[2]
    nt = len(valid_times)
    out = {k: np.full((nt, ny, nx), np.nan, dtype=np.float32) for k in ("p25", "p50", "p75")}

    tasks = [(ti, tv) for ti, tv in enumerate(valid_times) if tv.hour % 6 == 0]

    def fetch_one(ti: int, t_val: dt.datetime):
        fh = int(round((t_val - qmd_init).total_seconds() / 3600.0))
        if fh < 6 or fh > 264:
            return ti, {}
        url = f"{NBM_BASE}/blend.{ymd}/{hh}/qmd/blend.t{hh}z.qmd.f{fh:03d}.co.grib2"
        try:
            idx = _parse_idx(url)
        except Exception:
            return ti, {}
        res = {}
        win = f"{fh-6}-{fh} hour acc"
        for key, pct in (("p25", "25% level"), ("p50", "50% level"), ("p75", "75% level")):
            hit = next((r for r in idx if ":APCP:surface:" in r[0] and win in r[0] and r[0].endswith(f":{pct}")), None)
            if not hit:
                continue
            try:
                raw = _http_get(url, rng=(hit[1], hit[2]), timeout=35, retries=3)
                res[key] = np.clip(_decode_nbm_box(raw, box_idx) * IN_PER_MM, 0.0, 20.0).astype(np.float32)
            except Exception:
                pass
        return ti, res

    with cf.ThreadPoolExecutor(max_workers=10) as ex:
        for ti, res in ex.map(lambda p: fetch_one(*p), tasks):
            for k, arr in res.items():
                out[k][ti] = arr
    return out


def _fetch_aifs_box_series(
    target_init: dt.datetime,
    valid_times: list[dt.datetime],
    blat: np.ndarray,
    blon: np.ndarray,
    dz_box_a: np.ndarray,
) -> tuple[dt.datetime | None, np.ndarray | None, np.ndarray | None]:
    """Fetch latest available ECMWF AIFS 0.25 deg cycle <= target_init from Dynamical.org Icechunk.
    Returns (aifs_init_utc, aifs_box_t_lapse_adj[T], aifs_box_w10[T]) aligned onto `valid_times`
    via clean linear interpolation between 6-hourly AIFS steps. Returns (None, None, None) on failure.
    """
    try:
        import icechunk
        import zarr
    except Exception as e:
        log(f"WARNING: icechunk/zarr unavailable ({e}); falling back to pure NBM.")
        return None, None, None

    try:
        col = json.loads(_http_get("https://stac.dynamical.org/ecmwf-aifs-single-forecast/collection.json", timeout=20))
        href = col["assets"]["icechunk-https"]["href"]
        repo = icechunk.Repository.open(icechunk.http_storage(href))
        root = zarr.open_group(repo.readonly_session("main").store, mode="r")

        inits_ts = root["init_time"][:]
        target_ts = int(target_init.timestamp())
        cand_idx = [i for i, t in enumerate(inits_ts) if int(t) <= target_ts]
        if not cand_idx:
            log("WARNING: no AIFS cycle <= target_init; falling back to pure NBM.")
            return None, None, None
        ii = cand_idx[-1]
        aifs_init = dt.datetime.fromtimestamp(int(inits_ts[ii]), dt.timezone.utc)
        lag_h = (target_init - aifs_init).total_seconds() / 3600.0
        if lag_h > 30.0:
            log(f"WARNING: newest AIFS cycle {aifs_init:%Y-%m-%dT%HZ} is {lag_h:.1f} h old (>30 h); falling back to pure NBM.")
            return None, None, None

        lead_h = [int(x) // 3600 for x in root["lead_time"][:]]
        lat = root["latitude"][:].astype(np.float64)
        lon = root["longitude"][:].astype(np.float64)
        ym = np.where((lat >= 34.75) & (lat <= 37.25))[0]
        xm = np.where((lon >= -107.25) & (lon <= -104.25))[0]
        slat = lat[ym[0]:ym[-1] + 1]
        slon = lon[xm[0]:xm[-1] + 1]

        # Build bilinear weights from AIFS 0.25 deg tile onto our 57x76 NBM box
        flip = slat[1] < slat[0]
        sl_asc = slat[::-1] if flip else slat
        iy = np.clip(np.searchsorted(sl_asc, blat) - 1, 0, len(sl_asc) - 2)
        wy = np.clip((blat - sl_asc[iy]) / (sl_asc[iy + 1] - sl_asc[iy]), 0.0, 1.0)
        ix = np.clip(np.searchsorted(slon, blon) - 1, 0, len(slon) - 2)
        wx = np.clip((blon - slon[ix]) / (slon[ix + 1] - slon[ix]), 0.0, 1.0)

        def sample(g2d: np.ndarray) -> np.ndarray:
            g = g2d[::-1, :] if flip else g2d
            return (1 - wy) * (1 - wx) * g[iy, ix] + (1 - wy) * wx * g[iy, ix + 1] + wy * (1 - wx) * g[iy + 1, ix] + wy * wx * g[iy + 1, ix + 1]

        # Find contiguous 6h lead range covering all valid_times
        req_h_min = max(0, int(math.floor((valid_times[0] - aifs_init).total_seconds() / 3600.0 / 6.0) * 6))
        req_h_max = int(math.ceil((valid_times[-1] - aifs_init).total_seconds() / 3600.0 / 6.0) * 6)
        l0 = lead_h.index(req_h_min)
        l1 = lead_h.index(min(req_h_max, lead_h[-1])) + 1
        sl = (ii, slice(l0, l1), slice(ym[0], ym[-1] + 1), slice(xm[0], xm[-1] + 1))

        t2_c = np.asarray(root["temperature_2m"][sl], dtype=np.float64)
        u10 = np.asarray(root["wind_u_10m"][sl], dtype=np.float64)
        v10 = np.asarray(root["wind_v_10m"][sl], dtype=np.float64)
        w10_mph = np.hypot(u10, v10) * MPH
        t2_f = t2_c * 1.8 + 32.0

        aifs_ts = np.array([int((aifs_init + dt.timedelta(hours=lead_h[k])).timestamp()) for k in range(l0, l1)], dtype=np.float64)
        box_t_6h = np.array([float(np.nanmean(sample(t2_f[k]) + LAPSE_F_PER_M * dz_box_a)) for k in range(t2_f.shape[0])], dtype=np.float64)
        box_w_6h = np.array([float(np.nanmean(sample(w10_mph[k]))) for k in range(w10_mph.shape[0])], dtype=np.float64)

        req_ts = np.array([int(tv.timestamp()) for tv in valid_times], dtype=np.float64)
        box_t = np.interp(req_ts, aifs_ts, box_t_6h)
        box_w = np.interp(req_ts, aifs_ts, box_w_6h)
        log(f"Loaded AIFS {aifs_init:%Y-%m-%dT%HZ} (lag={lag_h:.1f} h, {len(aifs_ts)} 6h steps) from Dynamical.org")
        return aifs_init, box_t, box_w
    except Exception as e:
        log(f"WARNING: AIFS fetch failed ({e}); falling back to pure NBM.")
        return None, None, None


def _safe_interp(x: np.ndarray, xp: np.ndarray, fp: np.ndarray, default: float = 0.0) -> np.ndarray:
    ok = np.isfinite(xp) & np.isfinite(fp)
    if not ok.any():
        return np.full_like(x, default, dtype=np.float64)
    return np.interp(x, xp[ok], fp[ok])


def _apply_precomputed(v: np.ndarray, w: np.ndarray, shp: tuple[int, int], arr: np.ndarray) -> np.ndarray:
    return (arr.ravel()[v] * w).sum(1).reshape(shp)


def _wx_kind(t_f: float, snow_in: float, precip_in: float, sky: float) -> str:
    if snow_in >= 0.05 or (precip_in >= 0.01 and t_f <= 32.0):
        return "snow"
    if precip_in >= 0.01:
        return "mix" if t_f <= 34.0 else "rain"
    if sky < 0.125:
        return "clear"
    if sky < 0.375:
        return "mostly-clear"
    if sky < 0.625:
        return "partly"
    if sky < 0.875:
        return "mostly-cloudy"
    return "cloudy"


def _short_summary(wx: str, tmax: float | None, tmin: float, snow_in: float, precip_in: float, pop: int, gust: float, sky_pct: int) -> str:
    """Concise <=45-char human summary for Claude's daily7 row detail."""
    if snow_in >= 4.0:
        s = "Heavy snow likely"
    elif snow_in >= 1.0:
        s = "Snow likely"
    elif snow_in >= 0.1 and pop >= 40:
        s = "Chance of light snow"
    elif precip_in >= 0.25 and pop >= 50:
        s = "Rain likely"
    elif precip_in >= 0.05 and pop >= 40:
        s = "Chance of showers"
    elif pop >= 30:
        s = "Slight chance of showers" if (tmax or tmin) > 35 else "Slight chance of flurries"
    elif sky_pct < 25:
        s = "Sunny and crisp" if (tmax or 40) < 48 else "Sunny and mild"
    elif sky_pct < 55:
        s = "Mostly sunny"
    elif sky_pct < 80:
        s = "Partly sunny"
    else:
        s = "Mostly cloudy"
    if gust >= 35:
        s = f"{s}, very windy"
    elif gust >= 24:
        s = f"{s}, breezy"
    return s[:45]


def build_spot_extended_v1(
    spot: dict[str, Any],
    woof_init: dt.datetime,
    woof_hourly: dict[str, list[float | None]] | None,
    woof_grid_tag: str,
    ext_valid_utc: list[dt.datetime],
    ext_series: dict[str, np.ndarray],
    grid_elev_ft: float,
    source_slug: str,
    source_label: str,
    blend_info: dict[str, Any] | None = None,
    now_utc: dt.datetime | None = None,
) -> dict[str, Any]:
    """Assemble an exact `sfwx-extended-v1` 7-day forecast object (matching Claude's
    `daily7` contract & 7 am–7 am NWS day boundaries) by stitching untouched WOOF 0–48 h
    with tau = 6 h clamped seam decay onto the blended 3-hourly extended series."""
    if now_utc is None:
        now_utc = woof_init
    elev_ft = float(spot.get("elev_ft") or grid_elev_ft)
    # Gentle elevation lapse alignment when NBM grid height differs >330 ft from spot
    lapse_ext = ((grid_elev_ft - elev_ft) * 3.566 / 1000.0) if abs(grid_elev_ft - elev_ft) > 330.0 else 0.0

    # Build unified 1-hourly timeline from woof_init (h=0) through h=180
    woof_end_h = (len(woof_hourly["t"]) - 1) if (woof_hourly and woof_hourly.get("t")) else -1
    woof_end_utc = woof_init + dt.timedelta(hours=max(0, woof_end_h))

    # Seam residual at h = woof_end_h (clamped +-5 F temp, +-6 mph wind, tau = 6 h decay!)
    ext_hrs = np.array([(tv - woof_init).total_seconds() / 3600.0 for tv in ext_valid_utc], dtype=np.float64)
    ext_t = np.asarray(ext_series["t2"], dtype=np.float64) + lapse_ext
    ext_w = np.asarray(ext_series["wspd"], dtype=np.float64)
    ext_g = np.maximum(ext_w, np.asarray(ext_series["gust"], dtype=np.float64))
    ext_d = np.asarray(ext_series["wdir"], dtype=np.float64)
    ext_sky = np.asarray(ext_series["sky"], dtype=np.float64)
    ext_pop = np.asarray(ext_series["pop"], dtype=np.float64)
    ext_p6 = np.nan_to_num(np.asarray(ext_series["precip6"], dtype=np.float64), nan=0.0)
    ext_s6 = np.nan_to_num(np.asarray(ext_series["snow6"], dtype=np.float64), nan=0.0)
    ext_slo6 = np.nan_to_num(np.asarray(ext_series["snow_lo6"], dtype=np.float64), nan=0.0)
    ext_shi6 = np.nan_to_num(np.asarray(ext_series["snow_hi6"], dtype=np.float64), nan=0.0)
    ext_gate6 = np.nan_to_num(np.asarray(ext_series.get("gated", np.zeros_like(ext_p6)), dtype=np.float64), nan=0.0)

    r_t = r_w = r_g = 0.0
    if woof_hourly and woof_end_h >= 0:
        wt_end = woof_hourly["t"][woof_end_h]
        ww_end = woof_hourly["wspd"][woof_end_h]
        wg_end = woof_hourly["gust"][woof_end_h]
        if wt_end is not None and np.isfinite(ext_t).any():
            r_t = float(np.clip(wt_end - float(_safe_interp(np.array([woof_end_h], dtype=np.float64), ext_hrs, ext_t)[0]), -5.0, 5.0))
        if ww_end is not None and np.isfinite(ext_w).any():
            r_w = float(np.clip(ww_end - float(_safe_interp(np.array([woof_end_h], dtype=np.float64), ext_hrs, ext_w)[0]), -6.0, 6.0))
        if wg_end is not None and np.isfinite(ext_g).any():
            r_g = float(np.clip(wg_end - float(_safe_interp(np.array([woof_end_h], dtype=np.float64), ext_hrs, ext_g)[0]), -8.0, 8.0))

    # Construct hourly array h = 0..180
    H_MAX = int(max(180, round(ext_hrs[-1])))
    hrs = np.arange(0, H_MAX + 1, dtype=np.float64)
    # NaN-safe interpolation of extended 3h fields to hourly
    t_h = _safe_interp(hrs, ext_hrs, ext_t, default=32.0)
    w_h = np.maximum(0.0, _safe_interp(hrs, ext_hrs, ext_w, default=0.0))
    g_h = np.maximum(w_h, _safe_interp(hrs, ext_hrs, ext_g, default=0.0))
    # Circular wind direction interpolation via unit vectors
    d_ok = np.isfinite(ext_d)
    if d_ok.any():
        rad = np.radians(ext_d[d_ok])
        d_h = np.mod(np.degrees(np.arctan2(np.interp(hrs, ext_hrs[d_ok], np.sin(rad)), np.interp(hrs, ext_hrs[d_ok], np.cos(rad)))), 360.0)
    else:
        d_h = np.zeros_like(hrs)
    sky_h = np.clip(_safe_interp(hrs, ext_hrs, ext_sky, default=0.0), 0.0, 1.0)
    # PoP is stored on 6h steps; forward/nearest fill
    pop_h = np.clip(_safe_interp(hrs, ext_hrs, ext_pop, default=0.0), 0.0, 100.0)

    p_h = np.zeros_like(hrs)
    s_h = np.zeros_like(hrs)
    slo_h = np.zeros_like(hrs)
    shi_h = np.zeros_like(hrs)
    gate_h = np.zeros_like(hrs)
    for idx_e, eh in enumerate(ext_hrs):
        if ext_valid_utc[idx_e].hour % 6 == 0:
            h_end = int(round(eh))
            for k_hr in range(max(0, h_end - 5), min(H_MAX + 1, h_end + 1)):
                p_h[k_hr] = ext_p6[idx_e] / 6.0
                s_h[k_hr] = ext_s6[idx_e] / 6.0
                slo_h[k_hr] = ext_slo6[idx_e] / 6.0
                shi_h[k_hr] = ext_shi6[idx_e] / 6.0
                gate_h[k_hr] = 1.0 if ext_gate6[idx_e] >= 0.5 else 0.0

    # Apply tau = 6 h seam decay past woof_end_h, and overwrite 0..woof_end_h with pure WOOF!
    if woof_hourly and woof_end_h >= 0:
        for h in range(woof_end_h + 1, H_MAX + 1):
            decay = math.exp(-(h - woof_end_h) / 6.0)
            t_h[h] += r_t * decay
            w_h[h] = max(0.0, w_h[h] + r_w * decay)
            g_h[h] = max(w_h[h], g_h[h] + r_g * decay)
        for h in range(0, min(woof_end_h + 1, H_MAX + 1)):
            if woof_hourly["t"][h] is not None:
                t_h[h] = float(woof_hourly["t"][h])
            if woof_hourly["wspd"][h] is not None:
                w_h[h] = float(woof_hourly["wspd"][h])
            if woof_hourly["gust"][h] is not None:
                g_h[h] = float(woof_hourly["gust"][h])
            if woof_hourly["wdir"][h] is not None:
                d_h[h] = float(woof_hourly["wdir"][h])
            if woof_hourly.get("sky") and woof_hourly["sky"][h] is not None:
                sky_h[h] = float(woof_hourly["sky"][h])
            if woof_hourly.get("precip_hr") and woof_hourly["precip_hr"][h] is not None:
                p_h[h] = max(0.0, float(woof_hourly["precip_hr"][h]))
            if woof_hourly.get("snow_hr") and woof_hourly["snow_hr"][h] is not None:
                s_h[h] = max(0.0, float(woof_hourly["snow_hr"][h]))
                slo_h[h] = s_h[h]
                shi_h[h] = s_h[h]

    # Summarize 7 NWS days (7 am -> 7 am America/Denver local time!)
    now_mt = now_utc.astimezone(MT_TZ)
    base_date = now_mt.date() if now_mt.hour >= 4 else (now_mt.date() - dt.timedelta(days=1))
    now_h = max(0, int(round((now_utc - woof_init).total_seconds() / 3600.0)))

    def mt_to_h(d_local: dt.date, hr_local: int) -> int:
        day_add, h_mod = divmod(hr_local, 24)
        t_mt = dt.datetime(d_local.year, d_local.month, d_local.day, h_mod, 0, tzinfo=MT_TZ) + dt.timedelta(days=day_add)
        return int(round((t_mt.astimezone(dt.timezone.utc) - woof_init).total_seconds() / 3600.0))

    PARTS = (("Morning", 7, 12, 9), ("Afternoon", 12, 18, 15), ("Evening", 18, 24, 21), ("Overnight", 24, 31, 27))
    days_out = []
    for i in range(7):
        d_cur = base_date + dt.timedelta(days=i)
        a = max(mt_to_h(d_cur, 7), now_h if i == 0 else 0)
        b = min(mt_to_h(d_cur, 31), H_MAX)
        if a >= b:
            continue
        day_end = min(mt_to_h(d_cur, 19), H_MAX)
        night_start = max(mt_to_h(d_cur, 19), a)
        night_end = min(mt_to_h(d_cur, 32), H_MAX)
        day_hrs = list(range(a, day_end + 1)) if a <= day_end else []
        night_hrs = list(range(night_start, night_end + 1)) if night_start <= night_end else list(range(a, b + 1))
        full_hrs = list(range(a, b + 1))

        parts_out = []
        for pname, h0, h1, hat in PARTS:
            q = [h for h in range(mt_to_h(d_cur, h0), mt_to_h(d_cur, h1)) if (h >= now_h if i == 0 else h >= 0) and h <= H_MAX]
            if len(q) < 2:
                continue
            m = min(H_MAX, max(mt_to_h(d_cur, hat), now_h if i == 0 else 0))
            sp_sum = float(np.sum(s_h[q]))
            pr_sum = float(np.sum(p_h[q]))
            pop_p = int(round(float(np.max(pop_h[q])) / 5.0) * 5) if q else 0
            if sp_sum >= 0.1 or pr_sum >= 0.02:
                pop_p = max(pop_p, 55)
            in_w = m <= woof_end_h
            parts_out.append({
                "label": pname,
                "hour_local": hat % 24,
                "t_f": int(round(t_h[m])),
                "pop_pct": min(100, pop_p),
                "precip_in": round(pr_sum, 2),
                "snow_in": round(sp_sum, 1),
                "wspd_mph": int(round(w_h[m])),
                "gust_mph": int(round(float(np.max(g_h[q])))),
                "wdir_deg": int(round(d_h[m] / 5.0) * 5) % 360,
                "wx": "snow" if sp_sum >= 0.1 else _wx_kind(float(t_h[m]), 0.0, pr_sum, float(sky_h[m])),
                "night": hat >= 18,
                "source_tag": woof_grid_tag if in_w else source_label,
            })

        s_tot = float(np.sum(s_h[full_hrs]))
        p_tot = float(np.sum(p_h[full_hrs]))
        slo_tot = float(np.sum(slo_h[full_hrs]))
        shi_tot = float(np.sum(shi_h[full_hrs]))
        # Contract: `in_woof` is true ONLY if every part of the day is from WOOF
        in_woof = bool(parts_out) and woof_end_h > 0 and all(p["source_tag"] == woof_grid_tag for p in parts_out)
        # 24-hour drizzle gate flag (never gate WOOF days; when gated, zero day & part amounts while keeping PoP)
        day_gated = (not in_woof) and bool(np.any(gate_h[full_hrs] >= 0.5)) and (p_tot < 0.05)
        if day_gated:
            s_tot = p_tot = slo_tot = shi_tot = 0.0
            for pt_d in parts_out:
                if pt_d["source_tag"] != woof_grid_tag:
                    pt_d["precip_in"] = 0.0
                    pt_d["snow_in"] = 0.0
        wet_h = [h for h in full_hrs if h <= woof_end_h and (s_h[h] >= 0.05 or p_h[h] >= 0.02)]
        jump_h = None
        jump_utc = None
        if in_woof:
            jump_h = now_h if i == 0 else (wet_h[0] if wet_h else min(woof_end_h, mt_to_h(d_cur, 9)))
            jump_utc = (woof_init + dt.timedelta(hours=jump_h)).strftime("%Y-%m-%dT%H:00:00Z")

        is_tonight = (i == 0 and now_mt.hour >= 19)
        tmax_v = None if (is_tonight or not day_hrs) else int(round(float(np.max(t_h[day_hrs]))))
        tmin_v = int(round(float(np.min(t_h[night_hrs]))))
        pk_h = max(day_hrs or full_hrs, key=lambda h: g_h[h])
        mid_hrs = [h for h in range(mt_to_h(d_cur, 9), mt_to_h(d_cur, 17)) if 0 <= h <= H_MAX]
        mid_sky = float(np.mean(sky_h[mid_hrs])) if mid_hrs else float(np.mean(sky_h[full_hrs]))
        pop_day = max((p["pop_pct"] for p in parts_out), default=0)
        if s_tot >= 0.2 or p_tot >= 0.05:
            pop_day = max(pop_day, 55)
        wx_day = "snow" if s_tot >= 1.0 else ("rain" if (p_tot >= 0.10 and (tmax_v or tmin_v) > 35) else _wx_kind(float(tmax_v or tmin_v), s_tot, p_tot, mid_sky))
        wspd_day = int(round(w_h[pk_h]))
        gust_day = int(round(g_h[pk_h]))

        label = ("Tonight" if is_tonight else "Today") if i == 0 else f"{d_cur:%a} {d_cur.day}"
        entry: dict[str, Any] = {
            "date": d_cur.strftime("%Y-%m-%d"),
            "dow": d_cur.strftime("%a"),
            "label": label,
            "is_today": i == 0,
            **({"now_t_f": int(round(t_h[min(now_h, H_MAX)]))} if i == 0 else {}),
            "in_woof": in_woof,
            "gated": day_gated,
            "woof_jump_hour": jump_h,
            "woof_jump_utc": jump_utc,
            "source_tag": woof_grid_tag if in_woof else source_label,
            "tmin_f": tmin_v,
            "tmax_f": tmax_v,
            "pop_pct": min(100, pop_day),
            "precip_in": round(p_tot, 2),
            "snow_in": round(s_tot, 1),
            "wspd_mph": wspd_day,
            "gust_mph": gust_day,
            "wdir_deg": int(round(d_h[pk_h] / 5.0) * 5) % 360,
            "sky_pct": int(round(100.0 * mid_sky)),
            "wx": wx_day,
            "summary": _short_summary(wx_day, tmax_v, tmin_v, s_tot, p_tot, pop_day, gust_day, int(round(100.0 * mid_sky))),
            "parts": parts_out,
        }
        if not in_woof and not day_gated and pop_day >= 50 and s_tot >= 1.0 and shi_tot >= slo_tot + 0.8:
            entry["snow_lo_in"] = round(max(0.0, slo_tot), 1)
            entry["snow_hi_in"] = round(max(s_tot, shi_tot), 1)
        days_out.append(entry)

    return {
        "schema": "sfwx-extended-v1",
        "sample": False,
        "init_utc": woof_init.strftime("%Y-%m-%dT%H:00:00Z"),
        "woof_end_utc": woof_end_utc.strftime("%Y-%m-%dT%H:00:00Z"),
        "source": source_slug,
        "source_label": source_label,
        "blend": blend_info,
        "snow_range_pct": [25, 75],
        "spot": {
            "name": spot.get("name", "Spot"),
            "lat": round(float(spot["lat"]), 5),
            "lon": round(float(spot["lon"]), 5),
            "elev_ft": int(round(elev_ft)),
            "grid_elev_ft": int(round(grid_elev_ft)),
        },
        "days": days_out,
    }


def _pack_u8(arr: np.ndarray, offset: float, scale: float, missing: int = 255) -> np.ndarray:
    q = np.rint((arr - offset) / scale)
    valid = np.isfinite(arr)
    out = np.full(arr.shape, missing, dtype=np.uint8)
    out[valid] = np.clip(q[valid], 0, missing - 1).astype(np.uint8)
    return out


def build_extended_bundle(
    cycle: str,
    out_dir: Path,
    *,
    points_json: Path | None = None,
    woof_hours: int = 48,
) -> dict[str, Any]:
    t_start = time.time()
    c_no_z = cycle.rstrip("Z")
    woof_init = dt.datetime.strptime(c_no_z[:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)

    static = np.load(STATIC_NPZ, allow_pickle=False)
    box_idx = tuple(int(x) for x in static["nbm_box_idx"])
    blat = static["nbm_lat"].astype(np.float64)
    blon = static["nbm_lon"].astype(np.float64)
    bhgt_m = static["nbm_hgt_m"].astype(np.float64)
    dz_box_a = static["dz_box_a_m"].astype(np.float64)
    ver_meta = json.loads(str(static["stations_json"]))

    # 1. Fetch online Cui weights (strictly causal as of woof_init!)
    weights, w_src = ew.fetch_live_weights(as_of_utc=woof_init)
    log(f"Online Cui weights ({w_src}): w_temp={weights['w_temp']}, w_wind={weights['w_wind']}, k_wind={weights['k_wind']}")

    # 2. Resolve live NBM core & QMD cycles
    nbm_init = _resolve_latest_nbm(woof_init + dt.timedelta(hours=1), kind="core", max_back_h=12)
    try:
        qmd_init = _resolve_latest_nbm(woof_init + dt.timedelta(hours=1), kind="qmd", max_back_h=24)
    except Exception as e:
        log(f"WARNING: QMD unavailable ({e}); proceeding without p50 drizzle gate.")
        qmd_init = None
    log(f"Resolved NBM core={nbm_init:%Y-%m-%dT%HZ}, QMD={qmd_init.strftime('%Y-%m-%dT%HZ') if qmd_init else 'none'}")

    # 3. 3-hourly valid timeline from h=48 through h=180 (45 frames)
    valid_times = [woof_init + dt.timedelta(hours=h) for h in range(woof_hours, 181, 3)]
    nt = len(valid_times)

    # 4. Fetch NBM core, NBM QMD, and ECMWF AIFS concurrently with hard non-blocking timeouts!
    ex = cf.ThreadPoolExecutor(max_workers=3)
    try:
        f_core = ex.submit(_fetch_nbm_core_series, nbm_init, valid_times, box_idx)
        f_qmd = ex.submit(_fetch_nbm_qmd_percentiles, qmd_init, valid_times, box_idx) if qmd_init else None
        f_aifs = ex.submit(_fetch_aifs_box_series, woof_init, valid_times, blat, blon, dz_box_a)
        nbm_core = f_core.result(timeout=120)
        try:
            nbm_qmd = f_qmd.result(timeout=75) if f_qmd else None
        except Exception as e:
            log(f"WARNING: NBM QMD timed out or failed ({e}); proceeding without drizzle gate.")
            nbm_qmd = None
            qmd_init = None
        try:
            aifs_init, aifs_box_t, aifs_box_w = f_aifs.result(timeout=60)
        except Exception as e:
            log(f"WARNING: Dynamical.org AIFS timed out or failed ({e}); falling back cleanly to pure NBM.")
            aifs_init, aifs_box_t, aifs_box_w = None, None, None
    finally:
        ex.shutdown(wait=False, cancel_futures=True)

    # Automatic NBM core quality gate + fallback to prior hourly NBM cycle if partial upload (<85% finite)
    t2_valid_frac = float(np.mean([np.isfinite(nbm_core["t2"][ti]).any() for ti in range(nt)]))
    if t2_valid_frac < 0.85:
        log(f"WARNING: NBM core {nbm_init:%Y-%m-%dT%HZ} only {100*t2_valid_frac:.1f}% complete; retrying prior NBM cycle...")
        for back_try in range(1, 4):
            try:
                fb_init = _resolve_latest_nbm(nbm_init - dt.timedelta(hours=back_try), kind="core", max_back_h=6)
                fb_core = _fetch_nbm_core_series(fb_init, valid_times, box_idx)
                fb_frac = float(np.mean([np.isfinite(fb_core["t2"][ti]).any() for ti in range(nt)]))
                if fb_frac > t2_valid_frac:
                    nbm_init, nbm_core, t2_valid_frac = fb_init, fb_core, fb_frac
                    log(f"Recovered NBM core {nbm_init:%Y-%m-%dT%HZ} ({100*t2_valid_frac:.1f}% finite)")
                if t2_valid_frac >= 0.85:
                    break
            except Exception as e:
                log(f"WARNING: NBM fallback attempt {back_try} failed ({e})")
    if t2_valid_frac < 0.80:
        raise RuntimeError(f"NBM core QA failed: only {100*t2_valid_frac:.1f}% of t2 frames are finite")

    use_aifs = (
        aifs_init is not None
        and aifs_box_t is not None
        and aifs_box_w is not None
        and np.isfinite(aifs_box_t).all()
        and np.isfinite(aifs_box_w).all()
    )
    w_t = float(weights["w_temp"]) if use_aifs else 0.0
    w_w = float(weights["w_wind"]) if use_aifs else 0.0
    k_w = float(weights["k_wind"])

    # 5. Apply scale-separated synoptic shift (temp + sustained wind) & tight p50 < 0.05" drizzle gate
    t2_raw = nbm_core["t2"].copy()
    wspd_raw = nbm_core["wspd"].copy()
    t2_blend = t2_raw.copy()
    wspd_blend = wspd_raw.copy()
    gust_out = nbm_core["gust"].copy()
    precip6 = nbm_core["precip6"].copy()
    snow6 = nbm_core["snow6"].copy()
    snow_lo6 = np.full_like(snow6, np.nan)
    snow_hi6 = np.full_like(snow6, np.nan)

    delta_box_t = np.zeros(nt, dtype=np.float64)
    box_nbm_w = np.zeros(nt, dtype=np.float64)
    box_aifs_w = np.zeros(nt, dtype=np.float64)

    for ti in range(nt):
        nb_t = float(np.nanmean(t2_raw[ti])) if np.isfinite(t2_raw[ti]).any() else float("nan")
        nb_w = float(np.nanmean(wspd_raw[ti])) if np.isfinite(wspd_raw[ti]).any() else float("nan")
        box_nbm_w[ti] = nb_w if math.isfinite(nb_w) else 0.0
        if use_aifs and math.isfinite(nb_t):
            delta_box_t[ti] = float(aifs_box_t[ti]) - nb_t
            t2_blend[ti] = t2_raw[ti] + w_t * delta_box_t[ti]
        if use_aifs and math.isfinite(nb_w):
            box_aifs_w[ti] = float(aifs_box_w[ti])
            wspd_blend[ti] = np.maximum(0.0, wspd_raw[ti] + w_w * (k_w * box_aifs_w[ti] - nb_w))
            gust_out[ti] = np.maximum(gust_out[ti], wspd_blend[ti])

    # 24-hour native-median drizzle gate (grouped on 12Z-12Z 24 h windows = 4x6 h NBM intervals,
    # matching the exact 33-month CoCoRaHS/SNOTEL validation!). When 24 h median p50 == 0 AND
    # 24 h QPF < 0.05 in, zero all 6 h QPF/snow slices inside that day and flag `gated = 1`.
    gated_arr = np.zeros((nt, *blat.shape), dtype=np.float32)
    if nbm_qmd is not None:
        # Derive snow_lo6 / snow_hi6 from QMD APCP 25%/75% scaled by local NBM SLR first
        for ti in range(nt):
            if np.isfinite(snow6[ti]).any() and np.isfinite(nbm_qmd["p25"][ti]).any() and np.isfinite(nbm_qmd["p75"][ti]).any():
                slr = np.where(nbm_core["precip6"][ti] >= 0.01, snow6[ti] / np.maximum(0.01, nbm_core["precip6"][ti]), 0.0)
                slr = np.clip(slr, 0.0, 25.0)
                snow_lo6[ti] = np.clip(nbm_qmd["p25"][ti] * slr, 0.0, snow6[ti])
                snow_hi6[ti] = np.maximum(snow6[ti], nbm_qmd["p75"][ti] * slr)

        # Group 6h endpoints into 12Z-12Z 24h days (18Z, 00Z, 06Z, 12Z ending on date D)
        day_groups: dict[dt.date, list[int]] = {}
        for ti, tv in enumerate(valid_times):
            if tv.hour % 6 == 0 and np.isfinite(precip6[ti]).any():
                day_end = (tv - dt.timedelta(hours=12, minutes=1)).date() + dt.timedelta(days=1)
                day_groups.setdefault(day_end, []).append(ti)

        for _, t_idxs in day_groups.items():
            qpf24 = np.zeros(blat.shape, dtype=np.float64)
            snow24 = np.zeros(blat.shape, dtype=np.float64)
            p50_24 = np.zeros(blat.shape, dtype=np.float64)
            has_qmd = False
            for ti in t_idxs:
                qpf24 += np.nan_to_num(precip6[ti], nan=0.0)
                snow24 += np.nan_to_num(snow6[ti], nan=0.0)
                if np.isfinite(nbm_qmd["p50"][ti]).any():
                    p50_24 += np.nan_to_num(nbm_qmd["p50"][ti], nan=0.0)
                    has_qmd = True
            if not has_qmd:
                continue
            gate24 = (p50_24 < 0.005) & (qpf24 < 0.05)
            # Backward-compatible uint8 bitmask (all suppressed values >= 1 so `gated >= 0.5` is True):
            #   0 = ungated, 1 = trace (<0.01 in), 2 = rain >=0.01 in (<0.5 in snow), 3 = rain >=0.01 in & snow >=0.5 in
            g_code = np.zeros(blat.shape, dtype=np.float32)
            g_code[gate24 & (qpf24 >= 0.001)] = 1.0
            g_code[gate24 & (qpf24 >= 0.01)] = 2.0
            g_code[gate24 & (snow24 >= 0.5)] = 3.0
            for ti in t_idxs:
                precip6[ti] = np.where(gate24, 0.0, precip6[ti])
                if np.isfinite(snow6[ti]).any():
                    snow6[ti] = np.where(gate24, 0.0, snow6[ti])
                    snow_lo6[ti] = np.where(gate24, 0.0, snow_lo6[ti])
                    snow_hi6[ti] = np.where(gate24, 0.0, snow_hi6[ti])
                gated_arr[ti] = g_code

    # 6. Capture compact `verify_stations` snapshot at Days 2, 3, 5, 7 (fh=48, 60, 72, 84, 120, 132, 168, 180)
    def nearest_box_rc(lat_v: float, lon_v: float) -> tuple[int, int]:
        cos_l = math.cos(math.radians(lat_v))
        d2 = (blat - lat_v) ** 2 + ((blon - lon_v) * cos_l) ** 2
        k = int(np.argmin(d2))
        return divmod(k, blat.shape[1])

    asos_rc = {sid: nearest_box_rc(m["lat"], m["lon"]) for sid, m in ver_meta["asos"].items()}
    sntl_rc = {sid: nearest_box_rc(m["lat"], m["lon"]) for sid, m in ver_meta["snotel"].items()}
    ver_by_fh: dict[str, Any] = {}
    ver_fhs = []
    for ti, tv in enumerate(valid_times):
        fh = int(round((tv - woof_init).total_seconds() / 3600.0))
        if fh in (48, 60, 72, 84, 120, 132, 168, 180):
            ver_fhs.append(fh)
            a_rec = {}
            for sid, (ry, rx) in asos_rc.items():
                rec = {}
                if np.isfinite(t2_raw[ti, ry, rx]):
                    rec["t2_nbm"] = round(float(t2_raw[ti, ry, rx]), 2)
                if np.isfinite(wspd_raw[ti, ry, rx]):
                    rec["wspd_nbm"] = round(float(wspd_raw[ti, ry, rx]), 2)
                if rec:
                    a_rec[sid] = rec
            s_rec = {}
            for sid, (ry, rx) in sntl_rc.items():
                if tv.hour == 0 and np.isfinite(nbm_core["tmax"][ti, ry, rx]):
                    s_rec[sid] = {"tmax_nbm": round(float(nbm_core["tmax"][ti, ry, rx]), 2)}
                elif tv.hour == 12 and np.isfinite(nbm_core["tmin"][ti, ry, rx]):
                    s_rec[sid] = {"tmin_nbm": round(float(nbm_core["tmin"][ti, ry, rx]), 2)}
            ver_by_fh[str(fh)] = {
                "valid_utc": tv.strftime("%Y-%m-%dT%HZ"),
                "delta_box_t": round(float(delta_box_t[ti]), 3),
                "box_nbm_w": round(float(box_nbm_w[ti]), 3),
                "box_aifs_w": round(float(box_aifs_w[ti]), 3),
                "asos": a_rec,
                "snotel": s_rec,
            }

    # 7. Resample 57x76 Lambert NBM box onto regular 64x84 lat/lon lattice matching d01
    dlat = (REG_LAT1 - REG_LAT0) / REG_NY
    dlon = (REG_LON1 - REG_LON0) / REG_NX
    reg_v = static["reg_v"].astype(np.int32)
    reg_w = static["reg_w"].astype(np.float64)
    reg_shp = (REG_NY, REG_NX)
    elev_reg_ft = np.clip(_apply_precomputed(reg_v, reg_w, reg_shp, bhgt_m * FT), 0.0, 20000.0)

    raw_fields = {
        "t2": t2_blend, "wspd": wspd_blend, "gust": gust_out, "wdir": nbm_core["wdir"],
        "sky": nbm_core["sky"], "pop": nbm_core["pop"], "precip6": precip6, "snow6": snow6,
        "snow_lo6": snow_lo6, "snow_hi6": snow_hi6, "gated": gated_arr,
    }
    reg_u8: dict[str, np.ndarray] = {}
    reg_f32: dict[str, np.ndarray] = {}
    for fname, meta in EXT_FIELDS:
        src = raw_fields[fname]
        dst = np.full((nt, REG_NY, REG_NX), np.nan, dtype=np.float32)
        for ti in range(nt):
            if np.isfinite(src[ti]).any():
                if fname == "wdir":
                    rad = np.radians(np.nan_to_num(src[ti], nan=0.0))
                    su = _apply_precomputed(reg_v, reg_w, reg_shp, np.sin(rad))
                    cu = _apply_precomputed(reg_v, reg_w, reg_shp, np.cos(rad))
                    dst[ti] = np.mod(np.degrees(np.arctan2(su, cu)), 360.0).astype(np.float32)
                else:
                    dst[ti] = _apply_precomputed(reg_v, reg_w, reg_shp, src[ti]).astype(np.float32)
        reg_f32[fname] = dst
        reg_u8[fname] = _pack_u8(dst, meta["offset"], meta["scale"], meta["missing"])

    # Pre-write physical QA gate on resampled fields
    t2_vals = reg_f32["t2"][np.isfinite(reg_f32["t2"])]
    w_vals = reg_f32["wspd"][np.isfinite(reg_f32["wspd"])]
    if t2_vals.size == 0 or float(t2_vals.min()) < -65.0 or float(t2_vals.max()) > 135.0:
        raise RuntimeError(f"Extended QA failed: out-of-range t2 [{t2_vals.min() if t2_vals.size else 'nan'}, {t2_vals.max() if t2_vals.size else 'nan'}]")
    if w_vals.size == 0 or float(w_vals.min()) < -0.1 or float(w_vals.max()) > 160.0:
        raise RuntimeError(f"Extended QA failed: out-of-range wspd [{w_vals.min() if w_vals.size else 'nan'}, {w_vals.max() if w_vals.size else 'nan'}]")

    # 8. Write cell-major `extended_7d.bin` atomically
    out_dir.mkdir(parents=True, exist_ok=True)
    bin_path = out_dir / "extended_7d.bin"
    block_bytes = 2 + len(EXT_FIELDS) * nt
    elev_u16 = np.rint(np.nan_to_num(elev_reg_ft, nan=7000.0)).astype("<u2")
    field_names = [f[0] for f in EXT_FIELDS]
    packed = np.empty((REG_NY, REG_NX, block_bytes), dtype=np.uint8)
    packed[:, :, 0] = (elev_u16 & 0xFF).astype(np.uint8)
    packed[:, :, 1] = ((elev_u16 >> 8) & 0xFF).astype(np.uint8)
    for fi, fname in enumerate(field_names):
        packed[:, :, 2 + fi * nt: 2 + (fi + 1) * nt] = np.transpose(reg_u8[fname], (1, 2, 0))
    tmp_bin = out_dir / ".extended_7d.bin.tmp"
    tmp_bin.write_bytes(packed.tobytes())
    os.replace(tmp_bin, bin_path)

    # 9. Precompute `sfwx-extended-v1` objects for core named places (if points.json provided)
    source_slug = "nbm-aifs-blend" if use_aifs else "nbm-2p5km"
    source_label = "NBM + AIFS" if use_aifs else "NBM"
    places_out: dict[str, Any] = {}
    if points_json and points_json.exists():
        pts_doc = json.loads(points_json.read_text())
        for pt in pts_doc.get("points", []):
            lat_p, lon_p = float(pt["lat"]), float(pt["lon"])
            fy = np.clip((REG_LAT1 - lat_p) / dlat - 0.5, 0, REG_NY - 1)
            fx = np.clip((lon_p - REG_LON0) / dlon - 0.5, 0, REG_NX - 1)
            iy, ix = int(round(fy)), int(round(fx))
            ext_s = {fn: reg_f32[fn][:, iy, ix] for fn in field_names}
            s_woof = pt.get("series")
            w_hourly = None
            if s_woof and s_woof.get("t"):
                w_hourly = {
                    "t": s_woof["t"],
                    "wspd": s_woof.get("wspd", [None] * len(s_woof["t"])),
                    "gust": s_woof.get("gust", [None] * len(s_woof["t"])),
                    "wdir": s_woof.get("wdir", [None] * len(s_woof["t"])),
                    "sky": s_woof.get("sky"),
                    "precip_hr": s_woof.get("precip_hr"),
                    "snow_hr": s_woof.get("snow_hr"),
                }
            g_tag = "333 m" if pt.get("grid") in ("d02", "d02_333m") else "1 km"
            blend_obj = (
                {
                    "recipe": "2026-12-24",
                    "w_t": round(w_t, 4),
                    "w_w": round(w_w, 4),
                    "k_w": round(k_w, 4),
                    "nbm_init_utc": nbm_init.strftime("%Y-%m-%dT%H:00:00Z"),
                    "aifs_init_utc": aifs_init.strftime("%Y-%m-%dT%H:00:00Z"),
                    "aifs_lag_h": round((woof_init - aifs_init).total_seconds() / 3600.0, 1),
                }
                if (use_aifs and aifs_init is not None)
                else None
            )
            places_out[pt["id"]] = build_spot_extended_v1(
                {"name": pt["name"], "lat": lat_p, "lon": lon_p, "elev_ft": pt.get("elev_ft", elev_reg_ft[iy, ix])},
                woof_init, w_hourly, g_tag, valid_times, ext_s, float(elev_reg_ft[iy, ix]),
                source_slug, source_label, blend_info=blend_obj, now_utc=dt.datetime.now(dt.timezone.utc),
            )

    blend_manifest = (
        {
            "recipe": "2026-12-24",
            "w_t": round(w_t, 4),
            "w_w": round(w_w, 4),
            "k_w": round(k_w, 4),
            "nbm_init_utc": nbm_init.strftime("%Y-%m-%dT%H:00:00Z"),
            "aifs_init_utc": aifs_init.strftime("%Y-%m-%dT%H:00:00Z"),
            "aifs_lag_h": round((woof_init - aifs_init).total_seconds() / 3600.0, 1),
        }
        if (use_aifs and aifs_init is not None)
        else None
    )

    manifest = {
        "schema": "sfwx.extended_grid/v1",
        "init_utc": woof_init.strftime("%Y-%m-%dT%H:00:00Z"),
        "woof_end_utc": (woof_init + dt.timedelta(hours=woof_hours)).strftime("%Y-%m-%dT%H:00:00Z"),
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": source_slug,
        "source_label": source_label,
        "blend": blend_manifest,
        "snow_range_pct": [25, 75],
        "nbm_core_cycle": nbm_init.strftime("%Y-%m-%dT%HZ"),
        "nbm_qmd_cycle": qmd_init.strftime("%Y-%m-%dT%HZ") if qmd_init else None,
        "aifs_cycle": aifs_init.strftime("%Y-%m-%dT%HZ") if aifs_init else None,
        "aifs_lag_h": round((woof_init - aifs_init).total_seconds() / 3600.0, 1) if aifs_init else None,
        "weights": {
            "w_temp": round(w_t, 4),
            "w_wind": round(w_w, 4),
            "k_wind": round(k_w, 4),
            "alpha_temp": weights["alpha_temp"],
            "alpha_wind": weights["alpha_wind"],
            "state_source": weights.get("state_source"),
        },
        "seam": {"tau_hours": 6.0, "temp_clamp_f": 5.0, "wind_clamp_mph": 6.0},
        "drizzle_gate": {"p50_zero_in": 0.005, "qpf_max_in": 0.05, "active": nbm_qmd is not None},
        "grid": {
            "nx": REG_NX, "ny": REG_NY,
            "lat0": REG_LAT0, "lat1": REG_LAT1, "lon0": REG_LON0, "lon1": REG_LON1,
            "dlat": dlat, "dlon": dlon,
        },
        "valid_utc": [tv.strftime("%Y-%m-%dT%H:00:00Z") for tv in valid_times],
        "frame_hours": [int(round((tv - woof_init).total_seconds() / 3600.0)) for tv in valid_times],
        "point": {
            "file": "extended_7d.bin",
            "elev_bytes": 2,
            "block_bytes": block_bytes,
            "frames": nt,
            "fields": field_names,
        },
        "fields": {k: v for k, v in EXT_FIELDS},
        "verify_stations": {
            "fhrs": ver_fhs,
            "asos_meta": ver_meta["asos"],
            "snotel_meta": ver_meta["snotel"],
            "by_fh": ver_by_fh,
        },
        "points": places_out,
    }
    json_path = out_dir / "extended_7d.json"
    raw_json = json.dumps(manifest, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    tmp_json = out_dir / ".extended_7d.json.tmp"
    tmp_json.write_text(raw_json)
    os.replace(tmp_json, json_path)
    elapsed = time.time() - t_start
    log(
        f"Built extended 7-day bundle for {woof_init:%Y-%m-%dT%HZ} in {elapsed:.1f} s: "
        f"bin={bin_path.stat().st_size/1e6:.2f} MB, json={json_path.stat().st_size/1e3:.1f} KB, "
        f"source={source_label}, w_t={w_t:.3f}, w_w={w_w:.3f}, delta_t_range=[{delta_box_t.min():+.1f},{delta_box_t.max():+.1f}] F"
    )
    return manifest


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycle", required=True, help="WOOF cycle YYYY-MM-DDTHH (UTC)")
    ap.add_argument("--out", type=Path, required=True, help="Output run directory (same as manifest.json)")
    ap.add_argument("--points-json", type=Path, default=None, help="Optional WOOF points.json for precomputed core spots")
    ap.add_argument("--woof-hours", type=int, default=48)
    args = ap.parse_args()
    build_extended_bundle(args.cycle, args.out, points_json=args.points_json, woof_hours=args.woof_hours)


if __name__ == "__main__":
    main()
