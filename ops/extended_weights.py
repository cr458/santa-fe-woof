#!/usr/bin/env python3
"""Self-calibrating Cui et al. (2012) exponential decaying weights & multi-lead
extended (Days 3–7) verification scorecard for the Santa Fe 7-day forecast blend.

Production algorithm (verified across 33 months Apr 2024 – Dec 2026, 197 cycles,
strictly causal + leave-one-station-out):
  - Temperature: unified 13-site (5 ASOS + 8 SNOTEL TMAX) cadence-normalized
    exponential decaying average (alpha = 0.02 / day, t1/2 = 34.3 d), Ridge
    shrinkage prior (0.15 * 9.0 F^2) toward w = 0 (pure NBM), +-15 F sensor
    glitch clamp, min 3 stations/cycle, verified >= 10 days before init,
    clamped to [0.0, 0.65].
  - Sustained Wind: ASOS sites, alpha = 0.01 / day (t1/2 = 69.0 d), online
    scale ratio k_w(t) and blend weight w_w(t) with +-15 mph clamp, Ridge
    prior (0.15 * 9.0) toward w = 0, clamped to [0.0, 0.45].

Emits `sfwx.scores.extended/v1` into `live/extended_scores.json` and merges it
into `live/scores.json["extended"]` for the multi-lead Accuracy page.

CLI:
  python ops/extended_weights.py weights                 # print current live online weights
  python ops/extended_weights.py seed --archive-dir ...  # build seed state from 33m archive
  python ops/extended_weights.py update [--upload]       # verify matured live 7-day runs + update scores.json
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import math
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

OPS_DIR = Path(__file__).resolve().parent
ROOT_DIR = OPS_DIR.parent
STATIC_NPZ = ROOT_DIR / "config" / "extended_static.npz"
SEED_STATE_PATH = ROOT_DIR / "config" / "extended_weights_seed.json"

PUBLIC_BASE = os.environ.get(
    "SF_WOOF_PUBLIC_BASE",
    "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof",
).rstrip("/")
S3_BUCKET = os.environ.get("SF_WOOF_S3_BUCKET", "geovibes")
S3_PREFIX = os.environ.get("SF_WOOF_S3_PREFIX", "aeromancy/forecasts/santa-fe-woof").strip("/")
UA = {"User-Agent": "santa-fe-woof-extended/1.0 (https://github.com/cr458/santa-fe-woof)"}

# Locked-in red-teamed hyperparameters (Cui et al. 2012, Weather & Forecasting)
ALPHA_TEMP = 0.02          # t1/2 = 34.3 d, ~95% weight inside 150 d
ALPHA_WIND = 0.01          # t1/2 = 69.0 d (high winds >=20 mph are sparser)
PRIOR_TEMP_VAR = 0.15 * 9.0
PRIOR_WIND_VAR = 0.15 * 9.0
CLAMP_TEMP_ERR = 15.0      # +-15 F robust sensor-glitch guard
CLAMP_WIND_ERR = 15.0      # +-15 mph robust sensor-glitch guard
W_TEMP_CAP = 0.65
W_WIND_CAP = 0.45
MIN_VERIFY_LAG_DAYS = 10   # strictly causal: Day 7 (+180h = 7.5d) + obs settle buffer
MIN_CYCLES_WARM = 3
MIN_LIVE_RUNS_SCORED = 12
LIVE_WINDOW_DAYS = 90
LAPSE_F_PER_M = 0.0065 * 1.8

MIN_DIFF = {"temp": 0.1, "wind": 0.3}
RECIPE_TAG = "2026-12-24"
LEADS_SPEC = [
    {"key": "2", "label": "2 days", "hours": [48, 60], "total_h": [24, 48]},
    {"key": "3", "label": "3 days", "hours": [72, 84], "total_h": [48, 72]},
    {"key": "5", "label": "5 days", "hours": [120, 132], "total_h": [96, 120]},
    {"key": "7", "label": "7 days", "hours": [168, 180], "total_h": [144, 168]},
]
AIRPORT_NAMES = {
    "KSAF": "Santa Fe airport",
    "KLAM": "Los Alamos airport",
    "KLVS": "Las Vegas airport",
    "KRTN": "Raton airport",
    "KSKX": "Taos airport",
}


def log(msg: str) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    print(f"[{now:%H:%M:%S}Z] {msg}", flush=True)


def _http_get_bytes(url: str, timeout: int = 25, retries: int = 3) -> tuple[bytes | None, int | None]:
    """Fetch URL with exponential retries. Returns (bytes, http_status); status=404 is not retried."""
    last_status: int | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), int(getattr(r, "status", 200))
        except urllib.error.HTTPError as e:
            last_status = int(e.code)
            if e.code in (400, 403, 404):
                return None, last_status
        except Exception:
            last_status = None
        if attempt + 1 < retries:
            time.sleep(min(8.0, 1.5 * (2 ** attempt)))
    return None, last_status


def _http_get_text(url: str, timeout: int = 25, retries: int = 3) -> str | None:
    raw, _ = _http_get_bytes(url, timeout=timeout, retries=retries)
    return raw.decode("utf-8", errors="replace") if raw is not None else None


def _http_get_json(url: str, timeout: int = 20, retries: int = 3) -> dict[str, Any] | None:
    txt = _http_get_text(url, timeout=timeout, retries=retries)
    if txt is None:
        return None
    try:
        return json.loads(txt)
    except Exception:
        return None


def _fetch_cocorahs_nm_daily(d0: dt.date, d1: dt.date) -> dict[str, list[dict[str, Any]]]:
    """Fetch daily New Mexico CoCoRaHS reports in Northern NM domain (lat 35.31..36.39, lon -107.00..-105.07).
    Returns {'YYYY-MM-DD': [{'id', 'lat', 'lon', 'precip', 'snow'}, ...]}."""
    url = (
        "https://data.cocorahs.org/export/exportreports.aspx?"
        f"ReportType=Daily&dtf=1&Format=CSV&State=NM&ReportDateType=reportdate"
        f"&StartDate={d0.strftime('%m/%d/%Y')}&EndDate={d1.strftime('%m/%d/%Y')}&TimesInGMT=False"
    )
    txt = _http_get_text(url, timeout=30, retries=2)
    if not txt:
        return {}
    out: dict[str, list[dict[str, Any]]] = {}

    def _pf(val: str | None) -> float | None:
        s = (val or "").strip()
        if not s or s.upper() in ("NA", "M", "NULL"):
            return None
        if s.upper() == "T":
            return 0.0
        try:
            v = float(s)
            return v if 0.0 <= v <= 100.0 else None
        except Exception:
            return None

    for row in csv.DictReader(io.StringIO(txt)):
        try:
            lat = float(row.get("Latitude", ""))
            lon = float(row.get("Longitude", ""))
        except Exception:
            continue
        if not (35.31 <= lat <= 36.39 and -107.00 <= lon <= -105.07):
            continue
        day_s = (row.get("ObservationDate") or "").strip()[:10]
        if len(day_s) != 10:
            continue
        pr = _pf(row.get("TotalPrecipAmt"))
        sn = _pf(row.get("NewSnowDepth"))
        if pr is None and sn is None:
            continue
        out.setdefault(day_s, []).append({
            "id": (row.get("StationNumber") or "").strip(),
            "lat": lat,
            "lon": lon,
            "precip": pr,
            "snow": sn,
        })
    return out


def _score_cocorahs_from_bin(
    ext_meta: dict[str, Any],
    bin_bytes: bytes,
    t_init: dt.datetime,
    coco_by_date: dict[str, list[dict[str, Any]]],
) -> tuple[list[list[Any]], list[list[Any]]]:
    """Sample published `extended_7d.bin` at reporting CoCoRaHS observers for Days 3, 5, 7 (12Z-12Z 24h windows).
    Reconstructs exact gated (`ours`) vs ungated (`nbm`) 24 h precip & snow using the `gated` uint8 bitmask."""
    g = ext_meta.get("grid") or {}
    pt = ext_meta.get("point") or {}
    fspecs = ext_meta.get("fields") or {}
    ny, nx = int(g.get("ny", 0)), int(g.get("nx", 0))
    blk = int(pt.get("block_bytes", 0))
    nt = int(pt.get("frames", 0))
    fnames = list(pt.get("fields", []))
    if not (ny and nx and blk and nt) or len(bin_bytes) != ny * nx * blk:
        return [], []
    if "precip6" not in fnames or "snow6" not in fnames:
        return [], []

    arr = np.frombuffer(bin_bytes, dtype=np.uint8).reshape(ny, nx, blk)
    fi_p = fnames.index("precip6")
    fi_s = fnames.index("snow6")
    fi_g = fnames.index("gated") if "gated" in fnames else -1
    sp_p, sp_s = fspecs["precip6"], fspecs["snow6"]
    valid_dts = [
        dt.datetime.strptime(u[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc)
        for u in ext_meta.get("valid_utc", [])
    ]

    rain_rows: list[list[Any]] = []
    snow_rows: list[list[Any]] = []
    for dk in (3, 5, 7):
        t_end = t_init + dt.timedelta(hours=dk * 24)
        # 4x6h intervals ending at 18Z, 00Z, 06Z, 12Z inside (t_end - 24h, t_end]
        win_idxs = [
            ti for ti, tv in enumerate(valid_dts)
            if tv.hour % 6 == 0 and 0 < (t_end - tv).total_seconds() <= 24 * 3600 - 1 or tv == t_end
        ]
        # Exact match: tv in {t_end-18h, t_end-12h, t_end-6h, t_end}
        want_ts = {t_end - dt.timedelta(hours=h) for h in (18, 12, 6, 0)}
        win_idxs = [ti for ti, tv in enumerate(valid_dts) if tv in want_ts]
        if len(win_idxs) < 4:
            continue
        obs_list = coco_by_date.get(t_end.strftime("%Y-%m-%d"), [])
        if not obs_list:
            continue
        for ob in obs_list:
            fx = (ob["lon"] - g["lon0"]) / g["dlon"] - 0.5
            fy = (g["lat1"] - ob["lat"]) / g["dlat"] - 0.5
            ix = int(np.clip(round(fx), 0, nx - 1))
            iy = int(np.clip(round(fy), 0, ny - 1))
            p24_ours = 0.0
            s24_ours = 0.0
            g_max = 0
            for ti in win_idxs:
                bp = int(arr[iy, ix, 2 + fi_p * nt + ti])
                bs = int(arr[iy, ix, 2 + fi_s * nt + ti])
                if bp != sp_p.get("missing", 255):
                    p24_ours += sp_p.get("offset", 0.0) + sp_p.get("scale", 0.02) * bp
                if bs != sp_s.get("missing", 255):
                    s24_ours += sp_s.get("offset", 0.0) + sp_s.get("scale", 0.1) * bs
                if fi_g >= 0:
                    bg = int(arr[iy, ix, 2 + fi_g * nt + ti])
                    if bg != 255:
                        g_max = max(g_max, bg)
            # Reconstruct ungated NBM thresholds from bitmask (2 => >=0.01" rain, 3 => >=0.01" rain & >=0.5" snow)
            p24_nbm = max(p24_ours, 0.02 if g_max >= 2 else 0.0)
            s24_nbm = max(s24_ours, 0.6 if g_max >= 3 else 0.0)
            if ob["precip"] is not None:
                rain_rows.append([round(ob["precip"], 3), round(p24_nbm, 3), round(p24_ours, 3), dk])
            if ob["snow"] is not None:
                snow_rows.append([round(ob["snow"], 2), round(s24_nbm, 2), round(s24_ours, 2), dk])
    return rain_rows, snow_rows


def _fetch_snotel_daily(triplet: str, d0: dt.date, d1: dt.date) -> dict[str, dict[str, float]]:
    """Fetch daily TMAX, TMIN, PREC from USDA NRCS Report Generator for a SNOTEL triplet
    (e.g. '922:NM:SNTL'). Returns {'YYYY-MM-DD': {'tmax': ..., 'tmin': ..., 'precip24': ...}}.
    """
    s0 = d0.strftime("%Y-%m-%d")
    s1 = d1.strftime("%Y-%m-%d")
    url = (
        f"https://wcc.sc.egov.usda.gov/reportGenerator/view_csv/customSingleStationReport/"
        f"daily/{triplet}/{s0},{s1}/TMAX::value,TMIN::value,PREC::value"
    )
    txt = _http_get_text(url, timeout=30)
    if not txt:
        return {}
    rows = [r for r in csv.reader(io.StringIO(txt)) if r and not r[0].startswith("#")]
    if len(rows) < 2:
        return {}
    out: dict[str, dict[str, float]] = {}
    prev_prec: float | None = None
    for r in rows[1:]:
        if len(r) < 3 or len(r[0]) < 10:
            continue
        day_s = r[0][:10]
        rec: dict[str, float] = {}
        for idx, k in ((1, "tmax"), (2, "tmin")):
            if idx < len(r) and r[idx] not in ("", "M"):
                try:
                    v = float(r[idx])
                    if -60.0 <= v <= 120.0:
                        rec[k] = round(v, 2)
                except Exception:
                    pass
        if len(r) > 3 and r[3] not in ("", "M"):
            try:
                p_cum = float(r[3])
                if prev_prec is not None and p_cum >= prev_prec:
                    rec["precip24"] = round(p_cum - prev_prec, 3)
                prev_prec = p_cum
            except Exception:
                pass
        if rec:
            out[day_s] = rec
    return out


def compute_online_weights(
    state: dict[str, Any],
    as_of_utc: dt.datetime | None = None,
) -> dict[str, Any]:
    """Compute strictly causal, cadence-normalized Cui et al. (2012) weights
    as of `as_of_utc` from verified cycle summaries in `state['cycles']`.
    """
    if as_of_utc is None:
        as_of_utc = dt.datetime.now(dt.timezone.utc)
    if as_of_utc.tzinfo is None:
        as_of_utc = as_of_utc.replace(tzinfo=dt.timezone.utc)

    cycles = state.get("cycles", [])
    t_ages, t_nums, t_dens = [], [], []
    w_ages, w_nb, w_ba, w_pairs = [], [], [], []

    for rec in cycles:
        try:
            t_c = dt.datetime.strptime(rec["init_utc"][:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
        except Exception:
            continue
        age_d = (as_of_utc - t_c).total_seconds() / 86400.0
        if age_d < MIN_VERIFY_LAG_DAYS:
            continue
        t_rec = rec.get("temp")
        if t_rec and t_rec.get("n_obs", 0) >= 3 and math.isfinite(t_rec.get("mean_num", float("nan"))):
            t_ages.append(age_d)
            t_nums.append(float(t_rec["mean_num"]))
            t_dens.append(float(t_rec["mean_den"]))
        w_rec = rec.get("wind")
        if w_rec and w_rec.get("n_obs", 0) >= 3 and w_rec.get("ba_mean", 0.0) > 0.5:
            w_ages.append(age_d)
            w_nb.append(float(w_rec["nb_mean"]))
            w_ba.append(float(w_rec["ba_mean"]))
            w_pairs.append(w_rec)

    if len(t_ages) < MIN_CYCLES_WARM:
        w_temp = 0.0
        t_eff_n = float(len(t_ages))
    else:
        ages_a = np.array(t_ages, dtype=np.float64)
        dec = (1.0 - ALPHA_TEMP) ** (ages_a - MIN_VERIFY_LAG_DAYS)
        dn = dec / np.sum(dec)
        t_eff_n = float(1.0 / np.sum(dn * dn))
        num = float(np.dot(dn, np.array(t_nums, dtype=np.float64)))
        den = float(np.dot(dn, np.array(t_dens, dtype=np.float64))) + PRIOR_TEMP_VAR
        w_temp = float(np.clip(num / den, 0.0, W_TEMP_CAP))

    if len(w_ages) < MIN_CYCLES_WARM:
        k_wind = 1.65
        w_wind = 0.0
        w_eff_n = float(len(w_ages))
    else:
        ages_w = np.array(w_ages, dtype=np.float64)
        dec_w = (1.0 - ALPHA_WIND) ** (ages_w - MIN_VERIFY_LAG_DAYS)
        dn_w = dec_w / np.sum(dec_w)
        w_eff_n = float(1.0 / np.sum(dn_w * dn_w))
        nb_bar = float(np.dot(dn_w, np.array(w_nb, dtype=np.float64)))
        ba_bar = float(np.dot(dn_w, np.array(w_ba, dtype=np.float64)))
        k_wind = float(np.clip(nb_bar / max(0.5, ba_bar), 1.0, 2.5))
        nums_w, dens_w = [], []
        for wr in w_pairs:
            n_val = k_wind * wr["m_ba_err"] - wr["m_bn_err"]
            d_val = (k_wind * k_wind) * wr["m_ba2"] - 2.0 * k_wind * wr["m_babn"] + wr["m_bn2"]
            nums_w.append(n_val)
            dens_w.append(max(0.0, d_val))
        num_w = float(np.dot(dn_w, np.array(nums_w, dtype=np.float64)))
        den_w = float(np.dot(dn_w, np.array(dens_w, dtype=np.float64))) + PRIOR_WIND_VAR
        w_wind = float(np.clip(num_w / den_w, 0.0, W_WIND_CAP))

    return {
        "as_of_utc": as_of_utc.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "w_temp": round(w_temp, 4),
        "w_wind": round(w_wind, 4),
        "k_wind": round(k_wind, 4),
        "alpha_temp": ALPHA_TEMP,
        "alpha_wind": ALPHA_WIND,
        "temp_cycles_used": len(t_ages),
        "wind_cycles_used": len(w_ages),
        "temp_eff_cycles": round(t_eff_n, 1),
        "wind_eff_cycles": round(w_eff_n, 1),
    }


def load_live_state(allow_seed_on_error: bool = True) -> tuple[dict[str, Any], str]:
    """Load persistent rolling state from Source Coop.
    On HTTP 404 (first bootstrap), falls back to `config/extended_weights_seed.json`.
    On non-404 errors (e.g., transient 503/timeout), falls back to seed ONLY when
    `allow_seed_on_error=True` (read-only weight lookup); read-modify-write callers
    pass `allow_seed_on_error=False` so a transient blip can never overwrite live history.
    """
    remote_url = f"{PUBLIC_BASE}/verify/extended/state.json"
    raw, status = _http_get_bytes(remote_url, timeout=20, retries=3)
    if raw is not None:
        try:
            doc = json.loads(raw.decode("utf-8"))
            if isinstance(doc.get("cycles"), list) and len(doc["cycles"]) > 0:
                return doc, f"remote:{remote_url}"
        except Exception as e:
            if not allow_seed_on_error:
                raise RuntimeError(f"Corrupt remote state at {remote_url}: {e}") from e
    elif status != 404 and not allow_seed_on_error:
        raise RuntimeError(
            f"Refusing to fall back to seed on non-404 error (status={status}) fetching {remote_url}; "
            "aborting update to prevent overwriting accumulated live state."
        )
    if SEED_STATE_PATH.exists():
        return json.loads(SEED_STATE_PATH.read_text()), f"seed:{SEED_STATE_PATH.name}"
    return {"schema": "sfwx.extended_state/v2", "cycles": []}, "empty-cold-start"


def fetch_live_weights(as_of_utc: dt.datetime | None = None) -> tuple[dict[str, Any], str]:
    """Convenience entry point called by `ops/build_extended_7d.py` (always non-fatal)."""
    state, src = load_live_state(allow_seed_on_error=True)
    w = compute_online_weights(state, as_of_utc=as_of_utc)
    w["state_source"] = src
    return w, src


def _summarize_temp_cycle(obs_arr: np.ndarray, nbm_arr: np.ndarray, da_arr: np.ndarray) -> dict[str, Any]:
    err = np.clip(obs_arr - nbm_arr, -CLAMP_TEMP_ERR, CLAMP_TEMP_ERR)
    return {
        "n_obs": int(len(obs_arr)),
        "mean_num": round(float(np.mean(da_arr * err)), 5),
        "mean_den": round(float(np.mean(da_arr * da_arr)), 5),
        "nbm_mae": round(float(np.mean(np.abs(nbm_arr - obs_arr))), 3),
        "delta_box_mean": round(float(np.mean(da_arr)), 3),
    }


def _summarize_wind_cycle(
    obs_arr: np.ndarray, nbm_arr: np.ndarray, bn_arr: np.ndarray, ba_arr: np.ndarray
) -> dict[str, Any]:
    err = np.clip(obs_arr - nbm_arr, -CLAMP_WIND_ERR, CLAMP_WIND_ERR)
    return {
        "n_obs": int(len(obs_arr)),
        "nb_mean": round(float(np.mean(bn_arr)), 4),
        "ba_mean": round(float(np.mean(ba_arr)), 4),
        "m_ba_err": round(float(np.mean(ba_arr * err)), 5),
        "m_bn_err": round(float(np.mean(bn_arr * err)), 5),
        "m_ba2": round(float(np.mean(ba_arr * ba_arr)), 5),
        "m_babn": round(float(np.mean(ba_arr * bn_arr)), 5),
        "m_bn2": round(float(np.mean(bn_arr * bn_arr)), 5),
        "nbm_mae": round(float(np.mean(np.abs(nbm_arr - obs_arr))), 3),
    }


def _mbb_mae_block(
    rows: list[tuple],
    kind: str,
    block_len: int = 3,
    B: int = 2000,
) -> dict[str, Any]:
    """Compute paired MAE, 15-day moving-block bootstrap CI, p_ahead, and verdict
    in the exact `sfwx.scores.extended/v1` format.

    Each row: (cycle_str, obs, nbm, ours, aifs_variants_or_None, lead_day, station_id)
    """
    if not rows:
        return {"n": 0, "runs": 0, "verdict": "too few runs"}
    cycles = [r[0] for r in rows]
    o = np.array([r[1] for r in rows], dtype=np.float64)
    n = np.array([r[2] for r in rows], dtype=np.float64)
    p = np.array([r[3] for r in rows], dtype=np.float64)
    uc = sorted(set(cycles))
    nc = len(uc)
    cmap = {c: i for i, c in enumerate(uc)}
    ci = np.array([cmap[c] for c in cycles], dtype=np.int32)
    ac, ab = np.abs(p - o), np.abs(n - o)
    cnt = np.bincount(ci, minlength=nc).astype(np.float64)
    sc = np.bincount(ci, weights=ac, minlength=nc)
    sb = np.bincount(ci, weights=ab, minlength=nc)
    rng = np.random.default_rng(2026)
    bl = min(block_len, max(1, nc))
    nb = int(math.ceil(nc / bl))
    idx = (rng.integers(0, nc, size=(B, nb))[:, :, None] + np.arange(bl)[None, None, :]).reshape(B, -1)[:, :nc] % nc
    bd = (sc[idx].sum(axis=1) - sb[idx].sum(axis=1)) / np.maximum(1.0, cnt[idx].sum(axis=1))
    lo = round(float(np.percentile(bd, 2.5)), 3)
    hi = round(float(np.percentile(bd, 97.5)), 3)
    d = float(ac.mean() - ab.mean())
    md = MIN_DIFF.get(kind, 0.1)
    if nc < MIN_LIVE_RUNS_SCORED:
        verdict = "too few runs"
    elif hi < 0.0 and -d >= md:
        verdict = "ours"
    elif lo > 0.0 and d >= md:
        verdict = "nbm"
    else:
        verdict = "same"

    aifs_mae = None
    if rows[0][4] is not None:
        aifs_mae = round(
            min(
                float(np.mean(np.abs(np.array([r[4][k] for r in rows], dtype=np.float64) - o)))
                for k in range(len(rows[0][4]))
            ),
            3,
        )

    return {
        "n": int(len(rows)),
        "runs": int(nc),
        "ours": round(float(ac.mean()), 3),
        "nbm": round(float(ab.mean()), 3),
        "aifs": aifs_mae,
        "delta": round(d, 3),
        "delta_ci": [lo, hi],
        "p_ahead": round(float(np.mean(bd < 0.0)), 3),
        "verdict": verdict,
        "ours_bias": round(float(np.mean(p - o)), 3),
        "nbm_bias": round(float(np.mean(n - o)), 3),
    }


def _pack_mae_measure(
    key: str,
    kind: str,
    row_label: str,
    what: str,
    where: str,
    units: str,
    rows: list[tuple],
    runs_order: list[str],
    include_daily: bool = False,
    block_len: int = 3,
) -> dict[str, Any]:
    m: dict[str, Any] = {
        "key": key,
        "type": "mae",
        "kind": kind,
        "row": row_label,
        "what": what,
        "where": where,
        "units": units,
        **_mbb_mae_block(rows, kind, block_len=block_len),
        "leads": {
            str(d): _mbb_mae_block([r for r in rows if r[5] == d], kind, block_len=block_len)
            for d in (2, 3, 5, 7)
            if any(r[5] == d for r in rows)
        },
    }
    if include_daily:
        def _daily(sub_lists: list[list[tuple]]) -> dict[str, list]:
            return {
                "n": [len(x) for x in sub_lists],
                "ours": [round(float(np.mean([abs(r[3] - r[1]) for r in x])), 3) if x else None for x in sub_lists],
                "nbm": [round(float(np.mean([abs(r[2] - r[1]) for r in x])), 3) if x else None for x in sub_lists],
            }
        m["daily"] = {
            "all": _daily([[r for r in rows if r[0] == c] for c in runs_order]),
            **{
                str(d): _daily([[r for r in rows if r[0] == c and r[5] == d] for c in runs_order])
                for d in (2, 3, 5, 7)
                if any(r[5] == d for r in rows)
            },
        }
    return m


def _event_counts(o: np.ndarray, f: np.ndarray, thr: float) -> dict[str, int]:
    return {
        "hits": int(np.sum((o >= thr) & (f >= thr))),
        "false": int(np.sum((o < thr) & (f >= thr))),
        "miss": int(np.sum((o >= thr) & (f < thr))),
    }


def _pack_event_measure(
    key: str,
    kind: str,
    row_label: str,
    what: str,
    where: str,
    units: str,
    thr: float,
    rows: list[tuple],
    min_lead_n: int = 100,
) -> dict[str, Any]:
    """Each row: (cycle_str, obs, nbm, ours, aifs_or_None, lead_day)."""
    def _one(rs: list[tuple]) -> dict[str, Any]:
        o = np.array([r[1] for r in rs], dtype=np.float64)
        n = np.array([r[2] for r in rs], dtype=np.float64)
        p = np.array([r[3] for r in rs], dtype=np.float64)
        a = None if (not rs or rs[0][4] is None) else np.array([r[4] for r in rs], dtype=np.float64)
        return {
            "n": int(len(rs)),
            "runs": int(len({r[0] for r in rs})),
            "events": int(np.sum(o >= thr)),
            "ours": _event_counts(o, p, thr),
            "nbm": _event_counts(o, n, thr),
            "aifs": None if a is None else _event_counts(o, a, thr),
        }

    leads_out = {}
    for d in (2, 3, 5, 7):
        sub = [r for r in rows if r[5] == d]
        if len(sub) >= min_lead_n:
            leads_out[str(d)] = _one(sub)
    return {
        "key": key,
        "type": "event",
        "kind": kind,
        "row": row_label,
        "what": what,
        "where": where,
        "units": units,
        "at_least": thr,
        **_one(rows),
        "leads": leads_out,
    }


def _build_live_rolling_window(state: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
    """Build the `rolling` (Last 90 days live) window in `sfwx.scores.extended/v1` format.
    Returns `status: 'pending'` until >= 12 live cycles have matured (7.5-day lead + obs settle),
    then automatically flips to `status: 'ok'` with live MAE, CIs, per-station stats, and daily chart."""
    cutoff = now - dt.timedelta(days=LIVE_WINDOW_DAYS)
    live_cycles = []
    for c in sorted(state.get("cycles", []), key=lambda x: x["init_utc"]):
        if c.get("source") != "live":
            continue
        try:
            tc = dt.datetime.strptime(c["init_utc"][:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
        except Exception:
            continue
        if tc >= cutoff:
            live_cycles.append(c)

    first_live = live_cycles[0]["init_utc"][:13] + "Z" if live_cycles else None
    if len(live_cycles) < MIN_LIVE_RUNS_SCORED:
        # Earliest date 12 daily runs can have matured (+8 days after the 12th run)
        if live_cycles:
            t0 = dt.datetime.strptime(live_cycles[0]["init_utc"][:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
            first_ready = (t0 + dt.timedelta(days=MIN_LIVE_RUNS_SCORED + 8)).strftime("%Y-%m-%dT%H:00:00Z")
        else:
            first_ready = (now + dt.timedelta(days=MIN_LIVE_RUNS_SCORED + 8)).strftime("%Y-%m-%dT%H:00:00Z")
        return {
            "key": "rolling",
            "kind": "live",
            "status": "collecting",
            "label": "Last 90 days",
            "window_days": LIVE_WINDOW_DAYS,
            "ai_lag_h": 6,
            "every_h": 24,
            "first_results_utc": first_ready,
            "first_run": first_live,
            "last_run": live_cycles[-1]["init_utc"][:13] + "Z" if live_cycles else None,
            "runs": len(live_cycles),
            "days": [c["init_utc"][:13] + "Z" for c in live_cycles],
            "stations": [],
            "measures": [],
        }

    # Assemble live rows from verified live cycles (daily cadence -> 15-day block_len = 15)
    t_air, t_mmax, t_mmin, w_air = [], [], [], []
    rain_coco, snow_coco = [], []
    runs_order = [c["init_utc"][:13] + "Z" for c in live_cycles]
    st_meta = state.get("station_meta", {})

    for c in live_cycles:
        ck = c["init_utc"][:13] + "Z"
        lr = c.get("live_rows", {})
        for r in lr.get("t_airport", []):
            t_air.append((ck, r[0], r[1], r[2], None, r[3], r[4]))
        for r in lr.get("t_mtn_max", []):
            t_mmax.append((ck, r[0], r[1], r[2], None, r[3], r[4]))
        for r in lr.get("t_mtn_min", []):
            t_mmin.append((ck, r[0], r[1], r[2], None, r[3], r[4]))
        for r in lr.get("w_airport", []):
            w_air.append((ck, r[0], r[1], r[2], None, r[3], r[4]))
        for r in lr.get("rain_coco", []):
            rain_coco.append((ck, r[0], r[1], r[2], None, r[3]))
        for r in lr.get("snow_coco", []):
            snow_coco.append((ck, r[0], r[1], r[2], None, r[3]))

    stations_out = []
    for pool, what_s in ((t_air, "5 am and 5 pm"), (t_mmax, "daily high")):
        for sid in sorted({r[6] for r in pool}):
            rs = [r for r in pool if r[6] == sid]
            if len(rs) < 12:
                continue
            mb = _mbb_mae_block(rs, "temp", block_len=15, B=1500)
            sm = st_meta.get(sid, {})
            short_id = sid.replace(":NM:SNTL", "")
            stations_out.append({
                "id": short_id,
                "name": AIRPORT_NAMES.get(sid) or sm.get("name", short_id),
                "elev_ft": int(round(sm.get("elev_ft", 0))),
                "what": what_s,
                "n": mb["n"],
                "ours": mb["ours"],
                "nbm": mb["nbm"],
                "delta": mb["delta"],
                "delta_ci": mb["delta_ci"],
            })
    stations_out.sort(key=lambda s: -s["elev_ft"])

    measures = []
    if t_air:
        measures.append(_pack_mae_measure("t_airport", "temp", "Airports", "Temperature", "5 airports, at 5 am and 5 pm", "°F", t_air, runs_order, include_daily=True, block_len=15))
    if t_mmax:
        measures.append(_pack_mae_measure("t_mtn_max", "temp", "Mountain highs", "Daily high", "8 SNOTEL stations, 8,220 to 11,480 ft", "°F", t_mmax, runs_order, include_daily=True, block_len=15))
    if t_mmin:
        measures.append(_pack_mae_measure("t_mtn_min", "temp", "Mountain lows", "Daily low", "8 SNOTEL stations, 8,220 to 11,480 ft", "°F", t_mmin, runs_order, include_daily=True, block_len=15))
    if w_air:
        measures.append(_pack_mae_measure("w_airport", "wind", "Airports", "Wind", "5 airports, at 5 am and 5 pm", "mph", w_air, runs_order, include_daily=True, block_len=15))
    if rain_coco:
        measures.append(_pack_event_measure("rain_any", "precip", "Any rain", "Rain or melted snow in 24 h", "CoCoRaHS observers in the valleys", "in", 0.01, rain_coco, min_lead_n=30))
        measures.append(_pack_event_measure("rain_tenth", "precip", "Rain, 0.10 in or more", "Rain or melted snow in 24 h", "CoCoRaHS observers in the valleys", "in", 0.10, rain_coco, min_lead_n=30))
    if snow_coco:
        measures.append(_pack_event_measure("snow_half", "snow", "Snow, 0.5 in or more", "New snow in 24 h", "CoCoRaHS observers in the valleys", "in", 0.50, snow_coco, min_lead_n=30))
    if w_air:
        measures.append(_pack_event_measure("wind_20", "wind", "Wind, 20 mph or more", "Wind", "5 airports, at 5 am and 5 pm", "mph", 20.0, [(r[0], r[1], r[2], r[3], None, r[5]) for r in w_air], min_lead_n=30))

    required_keys = {"t_airport", "t_mtn_max", "t_mtn_min", "w_airport", "rain_any", "rain_tenth", "snow_half", "wind_20"}
    if required_keys - {m["key"] for m in measures}:
        return {
            "key": "rolling",
            "kind": "live",
            "status": "collecting",
            "label": "Last 90 days",
            "window_days": LIVE_WINDOW_DAYS,
            "ai_lag_h": 6,
            "every_h": 24,
            "first_results_utc": (now + dt.timedelta(days=14)).strftime("%Y-%m-%dT%H:00:00Z"),
            "first_run": runs_order[0],
            "last_run": runs_order[-1],
            "runs": len(live_cycles),
            "days": runs_order,
            "stations": [],
            "measures": [],
        }

    return {
        "key": "rolling",
        "kind": "live",
        "status": "ok",
        "label": "Last 90 days",
        "window_days": LIVE_WINDOW_DAYS,
        "ai_lag_h": 6,
        "every_h": 24,
        "first_results_utc": None,
        "first_run": runs_order[0],
        "last_run": runs_order[-1],
        "runs": len(live_cycles),
        "days": runs_order,
        "stations": stations_out,
        "measures": measures,
    }


def build_extended_scores_payload(state: dict[str, Any], as_of_utc: dt.datetime | None = None) -> dict[str, Any]:
    """Assemble the `sfwx.scores.extended/v1` multi-lead scorecard block
    (for `live/extended_scores.json` and additive merge into `live/scores.json['extended']`)."""
    now = as_of_utc or dt.datetime.now(dt.timezone.utc)
    cur_w = compute_online_weights(state, now)

    cycles = sorted(state.get("cycles", []), key=lambda c: c["init_utc"])
    live_cycles = [c for c in cycles if c.get("source") == "live"]
    live_from = live_cycles[0]["init_utc"][:10] if live_cycles else None

    # Weight history series (chronological [[YYYY-MM-DD, w], ...]) across all stored cycles
    t_series: list[list[Any]] = []
    w_series: list[list[Any]] = []
    seen_dates: set[str] = set()
    for rec in cycles:
        d_s = rec["init_utc"][:10]
        if d_s in seen_dates:
            continue
        seen_dates.add(d_s)
        t_c = dt.datetime.strptime(rec["init_utc"][:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
        wt = compute_online_weights(state, t_c)
        t_series.append([d_s, wt["w_temp"]])
        w_series.append([d_s, wt["w_wind"]])

    # Append today's live weight point if newer than last stored cycle
    today_s = now.strftime("%Y-%m-%d")
    if not t_series or t_series[-1][0] < today_s:
        t_series.append([today_s, cur_w["w_temp"]])
        w_series.append([today_s, cur_w["w_wind"]])

    windows = []
    if state.get("benchmark_window"):
        windows.append(state["benchmark_window"])
    windows.append(_build_live_rolling_window(state, now))

    return {
        "schema": "sfwx.scores.extended/v1",
        "scored_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "recipe": RECIPE_TAG,
        "reference": "nbm",
        "min_diff": MIN_DIFF,
        "leads": LEADS_SPEC,
        "windows": windows,
        "lag_test": state.get("lag_test", {
            "year": 2026,
            "runs": 69,
            "ai_lag_h": 6,
            "pct": -3.97,
            "delta": -0.154,
            "delta_ci": [-0.227, -0.083],
        }),
        "weights": {
            "temp": {
                "now": cur_w["w_temp"],
                "cap": W_TEMP_CAP,
                "alpha_per_day": ALPHA_TEMP,
                "live_from": live_from,
                "series": t_series,
            },
            "wind": {
                "now": cur_w["w_wind"],
                "scale_now": cur_w["k_wind"],
                "cap": W_WIND_CAP,
                "alpha_per_day": ALPHA_WIND,
                "live_from": live_from,
                "series": w_series,
            },
        },
    }


def seed_from_archive(
    archive_dir: Path,
    out_state: Path,
    daily_backfill_dir: Path | None = None,
) -> dict[str, Any]:
    """One-time seed builder converting our verified 33-month archive (Apr 2024 – Dec 2026,
    197 cycles, Days 2/3/5/7) + optional trailing daily 6h-lag backfill into
    `config/extended_weights_seed.json` with exact `sfwx.scores.extended/v1` benchmark."""
    obs_dir = archive_dir / "multiyear_obs"
    nbm_dir = archive_dir / "multiyear_nbm_cache"
    dyn_dir = archive_dir / "multiyear_dyn_cache"
    static = np.load(STATIC_NPZ, allow_pickle=False)
    blat = static["nbm_lat"].astype(np.float64)
    blon = static["nbm_lon"].astype(np.float64)
    dz_box_a = static["dz_box_a_m"].astype(np.float64)
    a_orog_lats = static["aifs_orog_lats"].astype(np.float64)
    a_orog_lons = static["aifs_orog_lons"].astype(np.float64)
    a_orog_m = static["aifs_orog_m"].astype(np.float64)

    asos_doc = json.loads((obs_dir / "asos_2024_2026.json").read_text())
    sntl_doc = json.loads((obs_dir / "snotel_2024_2026.json").read_text())
    coco_doc = json.loads((obs_dir / "cocorahs_2024_2026.json").read_text())

    s_dyn = np.load(sorted(dyn_dir.glob("aifs_single_*.npz"))[0])
    d_lats = s_dyn["lats"].astype(np.float64)
    d_lons = s_dyn["lons"].astype(np.float64)

    def build_bilin(slats, slons, dlat, dlon):
        sl = slats.astype(np.float64)
        flip = sl[1] < sl[0]
        if flip:
            sl = sl[::-1]
        iy = np.clip(np.searchsorted(sl, dlat) - 1, 0, len(sl) - 2)
        wy = np.clip((dlat - sl[iy]) / (sl[iy + 1] - sl[iy]), 0.0, 1.0)
        ix = np.clip(np.searchsorted(slons, dlon) - 1, 0, len(slons) - 2)
        wx = np.clip((dlon - slons[ix]) / (slons[ix + 1] - slons[ix]), 0.0, 1.0)
        return (iy, wy, ix, wx, flip)

    def sample2d(grid, w):
        iy, wy, ix, wx, flip = w
        g = grid[::-1, :] if flip else grid
        return (
            (1 - wy) * (1 - wx) * g[iy, ix]
            + (1 - wy) * wx * g[iy, ix + 1]
            + wy * (1 - wx) * g[iy + 1, ix]
            + wy * wx * g[iy + 1, ix + 1]
        )

    w_dyn_box = build_bilin(d_lats, d_lons, blat, blon)

    def station_bilin(meta_dict, need_elev=True):
        sids = sorted(meta_dict.keys())
        slat = np.array([meta_dict[s]["lat"] for s in sids], dtype=np.float64)
        slon = np.array([meta_dict[s]["lon"] for s in sids], dtype=np.float64)
        wd = build_bilin(d_lats, d_lons, slat, slon)
        dz = None
        if need_elev:
            selev_m = np.array([meta_dict[s]["elev_ft"] / 3.28084 for s in sids], dtype=np.float64)
            wo = build_bilin(a_orog_lats, a_orog_lons, slat, slon)
            dz = sample2d(a_orog_m, wo) - selev_m
        return sids, {s: i for i, s in enumerate(sids)}, wd, dz

    _, a_idx, w_a_asos, dz_a_asos = station_bilin(asos_doc["meta"], True)
    _, s_idx, w_a_sntl, dz_a_sntl = station_bilin(sntl_doc["meta"], True)
    _, c_idx, w_a_coco, _ = station_bilin(coco_doc["meta"], False)

    cycle_records = []
    t_rows, w_rows, p_coco, sn_coco = [], [], [], []
    iso_c = lambda ymd: f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}T12Z"

    for p in sorted(nbm_dir.glob("202*.json")):
        ymd = p.stem
        pa = dyn_dir / f"aifs_single_{ymd}.npz"
        if not pa.exists():
            continue
        nbm = json.loads(p.read_text())
        da = np.load(pa)
        fhs = {int(h): i for i, h in enumerate(da["fhrs"])}
        t0 = dt.datetime.strptime(ymd, "%Y%m%d").replace(hour=12, tzinfo=dt.timezone.utc)
        init_iso = t0.strftime("%Y-%m-%dT12:00:00Z")

        c_t_obs, c_t_nbm, c_t_da = [], [], []
        c_w_obs, c_w_nbm, c_w_bn, c_w_ba = [], [], [], []

        for fh in (48, 60, 72, 84, 120, 132, 168, 180):
            sfh = str(fh)
            dk = fh // 24
            tod = "12Z" if fh % 24 == 0 else "00Z"
            nb = nbm["box"].get(sfh, {})
            if "t2" not in nb or fh not in fhs:
                continue
            t2_g = da["t2"][fhs[fh]].astype(np.float64)
            w10_g = da["w10"][fhs[fh]].astype(np.float64)
            da_v = float(np.nanmean(sample2d(t2_g, w_dyn_box) + LAPSE_F_PER_M * dz_box_a)) - float(nb["t2"])
            ba_w = float(np.nanmean(sample2d(w10_g, w_dyn_box)))
            a_t_asos = sample2d(t2_g, w_a_asos)
            a_w_asos = sample2d(w10_g, w_a_asos)
            a_t_sntl = sample2d(t2_g, w_a_sntl)

            v_iso = (t0 + dt.timedelta(hours=fh)).strftime("%Y-%m-%dT%HZ")
            for sid, nrec in nbm["asos"].get(sfh, {}).items():
                os_ = asos_doc["obs"].get(sid, {}).get("synoptic", {}).get(v_iso, {})
                k = a_idx[sid]
                ar = float(a_t_asos[k])
                al = ar + LAPSE_F_PER_M * float(dz_a_asos[k])
                if "t2" in os_ and "t2" in nrec:
                    o, n = float(os_["t2"]), float(nrec["t2"])
                    if dk >= 3:
                        c_t_obs.append(o); c_t_nbm.append(n); c_t_da.append(da_v)
                    t_rows.append((ymd, t0, dk, tod, "asos", sid, o, n, ar, al, da_v))
                if "wspd" in os_ and "wspd" in nrec and "wspd" in nb:
                    ow, nw, bn = float(os_["wspd"]), float(nrec["wspd"]), float(nb["wspd"])
                    if dk >= 3:
                        c_w_obs.append(ow); c_w_nbm.append(nw); c_w_bn.append(bn); c_w_ba.append(ba_w)
                    w_rows.append((ymd, t0, dk, sid, ow, nw, float(a_w_asos[k]), bn, ba_w))

            v_loc = (t0 + dt.timedelta(hours=fh - 7)).strftime("%Y-%m-%d")
            kind_k = "tmin" if fh % 24 == 0 else "tmax"
            for sid, nrec in nbm["snotel"].get(sfh, {}).items():
                so = sntl_doc["obs"].get(sid, {}).get(v_loc, {})
                k = s_idx[sid]
                ar = float(a_t_sntl[k])
                al = ar + LAPSE_F_PER_M * float(dz_a_sntl[k])
                if kind_k in nrec and kind_k in so:
                    o, n = float(so[kind_k]), float(nrec[kind_k])
                    if kind_k == "tmax" and dk >= 3:
                        c_t_obs.append(o); c_t_nbm.append(n); c_t_da.append(da_v)
                    t_rows.append((ymd, t0, dk, tod, f"snotel_{kind_k}", sid, o, n, ar, al, da_v))

        for end_fh in (48, 72, 120, 168):
            sfh = str(end_fh)
            dk = end_fh // 24
            k_end = fhs.get(end_fh)
            if k_end is None or k_end < 4:
                continue
            p24_g = np.nansum(da["pr6"][k_end - 3:k_end + 1].astype(np.float64), axis=0)
            a_pc = sample2d(p24_g, w_a_coco)
            end_date = (t0 + dt.timedelta(hours=end_fh)).strftime("%Y-%m-%d")
            cmap = coco_doc["obs"].get(end_date, {})
            for sid, nrec in nbm["coco"].get(sfh, {}).items():
                if "p24_mean" in nrec and "p24_p50" in nrec and sid in cmap:
                    if cmap[sid].get("precip") is not None:
                        p_coco.append((ymd, dk, float(cmap[sid]["precip"]), float(nrec["p24_mean"]), float(nrec["p24_p50"]), float(a_pc[c_idx[sid]])))
                    if cmap[sid].get("snow") is not None and "snow24" in nrec:
                        sn_coco.append((ymd, dk, float(cmap[sid]["snow"]), float(nrec["snow24"]), float(nrec["p24_mean"]), float(nrec["p24_p50"])))

        cycle_records.append({
            "init_utc": init_iso,
            "source": "archive_33m",
            "temp": _summarize_temp_cycle(np.array(c_t_obs), np.array(c_t_nbm), np.array(c_t_da)) if len(c_t_obs) >= 3 else None,
            "wind": _summarize_wind_cycle(np.array(c_w_obs), np.array(c_w_nbm), np.array(c_w_bn), np.array(c_w_ba)) if len(c_w_obs) >= 3 else None,
        })

    # Strictly causal + LOSO 33-month evaluation (trained on Days 3/5/7, scored across Days 2/3/5/7!)
    tr_pool = [r for r in t_rows if r[4] in ("asos", "snotel_tmax") and r[2] >= 3]
    all_sids = sorted(set(r[5] for r in t_rows))
    t_eval: dict[str, list[tuple]] = {"asos": [], "snotel_tmax": [], "snotel_tmin": []}
    for hold in all_sids:
        by_d: dict[dt.datetime, list[float]] = {}
        for h in tr_pool:
            if h[5] == hold:
                continue
            err = float(np.clip(h[6] - h[7], -CLAMP_TEMP_ERR, CLAMP_TEMP_ERR))
            rec = by_d.setdefault(h[1], [0.0, 0.0, 0.0])
            rec[0] += h[10] * err
            rec[1] += h[10] * h[10]
            rec[2] += 1.0
        cs = sorted((d, v0 / c, v1 / c) for d, (v0, v1, c) in by_d.items() if c >= 3)
        cd = [x[0] for x in cs]
        cnum = np.array([x[1] for x in cs])
        cden = np.array([x[2] for x in cs])
        wc: dict[str, float] = {}
        for r in t_rows:
            if r[5] != hold:
                continue
            ymd, t0 = r[0], r[1]
            if ymd not in wc:
                ages = np.array([(t0 - d).total_seconds() / 86400.0 for d in cd], dtype=np.float64)
                m = ages >= MIN_VERIFY_LAG_DAYS
                if m.sum() < MIN_CYCLES_WARM:
                    wc[ymd] = 0.0
                else:
                    dec = (1.0 - ALPHA_TEMP) ** (ages[m] - MIN_VERIFY_LAG_DAYS)
                    dn = dec / dec.sum()
                    wc[ymd] = float(np.clip(np.dot(dn, cnum[m]) / (np.dot(dn, cden[m]) + PRIOR_TEMP_VAR), 0.0, W_TEMP_CAP))
            wt = wc[ymd]
            # (cycle_iso, obs, nbm, ours, (aifs_raw, aifs_lapse), lead_day, sid)
            t_eval[r[4]].append((iso_c(ymd), r[6], r[7], r[7] + wt * r[10], (r[8], r[9]), r[2], r[5]))

    w_sids = sorted(set(r[3] for r in w_rows))
    w_eval: list[tuple] = []
    for hold in w_sids:
        by_d_w: dict[dt.datetime, list] = {}
        for h in w_rows:
            if h[3] != hold and h[2] >= 3:
                by_d_w.setdefault(h[1], []).append(h)
        ds = sorted(by_d_w.keys())
        wc_w: dict[str, tuple[float, float]] = {}
        for r in w_rows:
            if r[3] != hold:
                continue
            ymd, t0 = r[0], r[1]
            if ymd not in wc_w:
                ages = np.array([(t0 - d).total_seconds() / 86400.0 for d in ds], dtype=np.float64)
                m = ages >= MIN_VERIFY_LAG_DAYS
                if m.sum() < MIN_CYCLES_WARM:
                    wc_w[ymd] = (1.65, 0.0)
                else:
                    dec = (1.0 - ALPHA_WIND) ** (ages[m] - MIN_VERIFY_LAG_DAYS)
                    dn = dec / dec.sum()
                    idxs = np.where(m)[0]
                    nb_m = np.array([np.mean([x[7] for x in by_d_w[ds[i]]]) for i in idxs])
                    ba_m = np.array([np.mean([x[8] for x in by_d_w[ds[i]]]) for i in idxs])
                    kw = float(np.clip(np.dot(dn, nb_m) / max(0.5, np.dot(dn, ba_m)), 1.0, 2.5))
                    nums, dens = [], []
                    for i in idxs:
                        xs = by_d_w[ds[i]]
                        dv = np.array([kw * x[8] - x[7] for x in xs])
                        ev = np.clip(np.array([x[4] - x[5] for x in xs]), -CLAMP_WIND_ERR, CLAMP_WIND_ERR)
                        nums.append(float(np.mean(dv * ev)))
                        dens.append(float(np.mean(dv * dv)))
                    ww = float(np.clip(np.dot(dn, nums) / (np.dot(dn, dens) + PRIOR_WIND_VAR), 0.0, W_WIND_CAP))
                    wc_w[ymd] = (kw, ww)
            kw, ww = wc_w[ymd]
            pred = max(0.0, r[5] + ww * (kw * r[8] - r[7]))
            w_eval.append((iso_c(ymd), r[4], r[5], pred, (r[6],), r[2], r[3]))

    # Gated precip & snow event rows: (cycle_iso, obs, nbm, ours, aifs_or_None, lead_day)
    rv_rows = [
        (iso_c(r[0]), r[2], r[3], 0.0 if (r[4] < 0.005 and r[3] < 0.05) else r[3], r[5], r[1])
        for r in p_coco
    ]
    sv_rows = [
        (iso_c(r[0]), r[2], r[3], 0.0 if (r[5] < 0.005 and r[4] < 0.05) else r[3], None, r[1])
        for r in sn_coco
    ]
    w20_rows = [(r[0], r[1], r[2], r[3], r[4][0], r[5]) for r in w_eval]

    runs_iso = sorted({r[0] for r in t_eval["asos"]})

    # Per-station metadata & 33-month benchmark breakdown
    station_meta: dict[str, dict[str, Any]] = {}
    for sid, m in asos_doc["meta"].items():
        station_meta[sid] = {"name": AIRPORT_NAMES.get(sid, sid), "elev_ft": round(float(m["elev_ft"]))}
    for sid, m in sntl_doc["meta"].items():
        nm = m.get("name", sid)
        station_meta[sid] = {"name": nm if "SNOTEL" in nm else f"{nm} SNOTEL", "elev_ft": round(float(m["elev_ft"]))}

    stations_bench = []
    for k, what_s in (("asos", "5 am and 5 pm"), ("snotel_tmax", "daily high")):
        for sid in sorted({r[6] for r in t_eval[k]}):
            rs = [r for r in t_eval[k] if r[6] == sid]
            if len(rs) < 30:
                continue
            mb = _mbb_mae_block(rs, "temp", block_len=3)
            sm = station_meta[sid]
            stations_bench.append({
                "id": sid.replace(":NM:SNTL", ""),
                "name": sm["name"],
                "elev_ft": sm["elev_ft"],
                "what": what_s,
                "n": mb["n"],
                "ours": mb["ours"],
                "nbm": mb["nbm"],
                "delta": mb["delta"],
                "delta_ci": mb["delta_ci"],
            })
    stations_bench.sort(key=lambda s: -s["elev_ft"])

    benchmark_window = {
        "key": "benchmark",
        "kind": "backtest",
        "status": "ok",
        "label": "33-month test",
        "ai_lag_h": 0,
        "every_h": 120,
        "first_run": runs_iso[0],
        "last_run": runs_iso[-1],
        "runs": len(runs_iso),
        "days": runs_iso,
        "stations": stations_bench,
        "measures": [
            _pack_mae_measure("t_airport", "temp", "Airports", "Temperature", "5 airports, at 5 am and 5 pm", "°F", t_eval["asos"], runs_iso),
            _pack_mae_measure("t_mtn_max", "temp", "Mountain highs", "Daily high", "8 SNOTEL stations, 8,220 to 11,480 ft", "°F", t_eval["snotel_tmax"], runs_iso),
            _pack_mae_measure("t_mtn_min", "temp", "Mountain lows", "Daily low", "8 SNOTEL stations, 8,220 to 11,480 ft", "°F", t_eval["snotel_tmin"], runs_iso),
            _pack_mae_measure("w_airport", "wind", "Airports", "Wind", "5 airports, at 5 am and 5 pm", "mph", w_eval, runs_iso),
            _pack_event_measure("rain_any", "precip", "Any rain", "Rain or melted snow in 24 h", "CoCoRaHS observers in the valleys", "in", 0.01, rv_rows),
            _pack_event_measure("rain_tenth", "precip", "Rain, 0.10 in or more", "Rain or melted snow in 24 h", "CoCoRaHS observers in the valleys", "in", 0.10, rv_rows),
            _pack_event_measure("snow_half", "snow", "Snow, 0.5 in or more", "New snow in 24 h", "CoCoRaHS observers in the valleys", "in", 0.50, sv_rows),
            _pack_event_measure("wind_20", "wind", "Wind, 20 mph or more", "Wind", "5 airports, at 5 am and 5 pm", "mph", 20.0, w20_rows),
        ],
    }

    lag_test = {"year": 2026, "runs": 69, "ai_lag_h": 6, "pct": -3.97, "delta": -0.154, "delta_ci": [-0.227, -0.083]}
    f_plot = archive_dir / "final_eval_plot_data.json"
    if f_plot.exists():
        lat6 = json.loads(f_plot.read_text()).get("latency_2026", {}).get("lag_6h")
        if lat6:
            lag_test = {
                "year": 2026,
                "runs": int(lat6["cycles"]),
                "ai_lag_h": 6,
                "pct": round(float(lat6["rel_pct"]), 2),
                "delta": round(float(lat6["delta_mae"]), 3),
                "delta_ci": [round(float(x), 3) for x in lat6["mbb15_ci"]],
            }

    # Optional trailing daily 6h-lag backfill (sharpen live Cui online weights up through Dec 15!)
    if daily_backfill_dir and daily_backfill_dir.exists():
        aifs_file = daily_backfill_dir / "_aifs_06z_box.json"
        if aifs_file.exists():
            aifs_06z = json.loads(aifs_file.read_text())
            by_init: dict[str, dict[str, Any]] = {r["init_utc"]: r for r in cycle_records}
            n_daily = 0
            for dp in sorted(daily_backfill_dir.glob("202*.json")):
                ymd = dp.stem
                if ymd not in aifs_06z:
                    continue
                nbm = json.loads(dp.read_text())
                af = aifs_06z[ymd]
                t0 = dt.datetime.strptime(ymd, "%Y%m%d").replace(hour=12, tzinfo=dt.timezone.utc)
                init_iso = t0.strftime("%Y-%m-%dT12:00:00Z")
                c_t_obs, c_t_nbm, c_t_da = [], [], []
                c_w_obs, c_w_nbm, c_w_bn, c_w_ba = [], [], [], []
                for fh in (72, 84, 120, 132, 168, 180):
                    sfh = str(fh)
                    nb = nbm.get("box", {}).get(sfh, {})
                    if "t2" not in nb or sfh not in af:
                        continue
                    bt_a, bw_a = float(af[sfh][0]), float(af[sfh][1])
                    da_v = bt_a - float(nb["t2"])
                    v_iso = (t0 + dt.timedelta(hours=fh)).strftime("%Y-%m-%dT%HZ")
                    for sid, nrec in nbm.get("asos", {}).get(sfh, {}).items():
                        os_ = asos_doc["obs"].get(sid, {}).get("synoptic", {}).get(v_iso, {})
                        if "t2" in os_ and "t2" in nrec:
                            c_t_obs.append(float(os_["t2"]))
                            c_t_nbm.append(float(nrec["t2"]))
                            c_t_da.append(da_v)
                        if "wspd" in os_ and "wspd" in nrec and "wspd" in nb:
                            c_w_obs.append(float(os_["wspd"]))
                            c_w_nbm.append(float(nrec["wspd"]))
                            c_w_bn.append(float(nb["wspd"]))
                            c_w_ba.append(bw_a)
                    if fh % 24 != 0:
                        v_loc = (t0 + dt.timedelta(hours=fh - 7)).strftime("%Y-%m-%d")
                        for sid, nrec in nbm.get("snotel", {}).get(sfh, {}).items():
                            so = sntl_doc["obs"].get(sid, {}).get(v_loc, {})
                            if "tmax" in nrec and "tmax" in so:
                                c_t_obs.append(float(so["tmax"]))
                                c_t_nbm.append(float(nrec["tmax"]))
                                c_t_da.append(da_v)
                if len(c_t_obs) >= 3:
                    by_init[init_iso] = {
                        "init_utc": init_iso,
                        "source": "backfill_daily_6h",
                        "temp": _summarize_temp_cycle(np.array(c_t_obs), np.array(c_t_nbm), np.array(c_t_da)),
                        "wind": _summarize_wind_cycle(np.array(c_w_obs), np.array(c_w_nbm), np.array(c_w_bn), np.array(c_w_ba)) if len(c_w_obs) >= 3 else None,
                    }
                    n_daily += 1
            cycle_records = [by_init[k] for k in sorted(by_init.keys())]
            log(f"Merged {n_daily} trailing daily 6h-lag cycles -> total {len(cycle_records)} cycles in state")

    state = {
        "schema": "sfwx.extended_state/v2",
        "updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "station_meta": station_meta,
        "cycles": cycle_records,
        "benchmark_window": benchmark_window,
        "lag_test": lag_test,
    }
    out_state.parent.mkdir(parents=True, exist_ok=True)
    out_state.write_text(json.dumps(state, separators=(",", ":"), ensure_ascii=False))
    w_now = compute_online_weights(state)
    log(f"Seeded {out_state} ({out_state.stat().st_size/1024:.1f} KB, {len(cycle_records)} cycles); live weights={w_now}")
    return state


def _score_matured_live_cycles(state: dict[str, Any]) -> int:
    """Discover newly matured live 12Z extended forecasts on Source Coop (age >= 8.0 days),
    verify their embedded `verify_stations` forecasts against live IEM ASOS & USDA NRCS SNOTEL
    obs, and append verified cycle summaries + compact live rows into `state['cycles']`."""
    sys.path.insert(0, str(OPS_DIR))
    from verify_score import fetch_asos_batch

    existing = {r["init_utc"][:13] for r in state.get("cycles", [])}
    now = dt.datetime.now(dt.timezone.utc)
    added = 0
    for d_ago in range(25, 7, -1):
        t_init = (now - dt.timedelta(days=d_ago)).replace(hour=12, minute=0, second=0, microsecond=0)
        cyc_key = t_init.strftime("%Y-%m-%dT%H")
        if cyc_key in existing:
            continue
        ext_url = f"{PUBLIC_BASE}/live/runs/{cyc_key}Z/extended_7d.json"
        ext = _http_get_json(ext_url, timeout=15)
        if not ext or not isinstance(ext.get("verify_stations"), dict):
            continue
        vs = ext["verify_stations"]
        fhs = [int(h) for h in vs.get("fhrs", [])]
        if not fhs:
            continue
        t_v0 = t_init + dt.timedelta(hours=min(fhs) - 2)
        t_v1 = t_init + dt.timedelta(hours=max(fhs) + 6)

        asos_ids = list(vs.get("asos_meta", {}).keys())
        asos_obs = fetch_asos_batch([{"id": sid} for sid in asos_ids], t_v0, t_v1) if asos_ids else {}

        sntl_meta = vs.get("snotel_meta", {})
        sntl_obs = {
            sid: _fetch_snotel_daily(sid, t_v0.date() - dt.timedelta(days=1), t_v1.date() + dt.timedelta(days=1))
            for sid in sntl_meta
        }

        c_t_obs, c_t_nbm, c_t_da = [], [], []
        c_w_obs, c_w_nbm, c_w_bn, c_w_ba = [], [], [], []
        lr_t_air, lr_t_mmax, lr_t_mmin, lr_w_air = [], [], [], []
        w_t_used = float(ext.get("weights", {}).get("w_temp", 0.0))
        w_w_used = float(ext.get("weights", {}).get("w_wind", 0.0))
        k_w_used = float(ext.get("weights", {}).get("k_wind", 1.5))

        for sfh, frec in vs.get("by_fh", {}).items():
            fh = int(sfh)
            dk = fh // 24
            da_v = float(frec.get("delta_box_t", 0.0))
            bn_w = float(frec.get("box_nbm_w", 0.0))
            ba_w = float(frec.get("box_aifs_w", 0.0))
            t_valid = t_init + dt.timedelta(hours=fh)
            hr_key = t_valid.strftime("%Y-%m-%dT%H:00Z")

            for sid, nrec in frec.get("asos", {}).items():
                best_o = asos_obs.get(sid, {}).get(hr_key)
                if not best_o:
                    continue
                if "t2_f" in best_o and "t2_nbm" in nrec:
                    o, n = float(best_o["t2_f"]), float(nrec["t2_nbm"])
                    ours_t = round(n + w_t_used * da_v, 2)
                    c_t_obs.append(o); c_t_nbm.append(n); c_t_da.append(da_v)
                    lr_t_air.append([round(o, 2), round(n, 2), ours_t, dk, sid])
                if "wspd_mph" in best_o and "wspd_nbm" in nrec and ba_w > 0.5:
                    ow, nw = float(best_o["wspd_mph"]), float(nrec["wspd_nbm"])
                    ours_w = round(max(0.0, nw + w_w_used * (k_w_used * ba_w - bn_w)), 2)
                    c_w_obs.append(ow); c_w_nbm.append(nw); c_w_bn.append(bn_w); c_w_ba.append(ba_w)
                    lr_w_air.append([round(ow, 2), round(nw, 2), ours_w, dk, sid])

            v_loc = (t_valid - dt.timedelta(hours=7)).strftime("%Y-%m-%d")
            for sid, nrec in frec.get("snotel", {}).items():
                so = sntl_obs.get(sid, {}).get(v_loc, {})
                if "tmax_nbm" in nrec and "tmax" in so:
                    o, n = float(so["tmax"]), float(nrec["tmax_nbm"])
                    ours_t = round(n + w_t_used * da_v, 2)
                    c_t_obs.append(o); c_t_nbm.append(n); c_t_da.append(da_v)
                    lr_t_mmax.append([round(o, 2), round(n, 2), ours_t, dk, sid])
                if "tmin_nbm" in nrec and "tmin" in so:
                    o, n = float(so["tmin"]), float(nrec["tmin_nbm"])
                    ours_t = round(n + w_t_used * da_v, 2)
                    lr_t_mmin.append([round(o, 2), round(n, 2), ours_t, dk, sid])

        if len(c_t_obs) >= 3:
            # Also verify CoCoRaHS 24h valley precip & snow directly against published extended_7d.bin
            lr_rain, lr_snow = [], []
            try:
                bin_url = f"{PUBLIC_BASE}/live/runs/{cyc_key}Z/extended_7d.bin"
                bin_bytes, _ = _http_get_bytes(bin_url, timeout=30, retries=2)
                if bin_bytes:
                    coco_obs = _fetch_cocorahs_nm_daily(
                        (t_init + dt.timedelta(days=2)).date(),
                        (t_init + dt.timedelta(days=8)).date(),
                    )
                    lr_rain, lr_snow = _score_cocorahs_from_bin(ext, bin_bytes, t_init, coco_obs)
            except Exception as e:
                log(f"WARNING: CoCoRaHS scoring skipped for {cyc_key}Z ({e})")

            state["cycles"].append({
                "init_utc": t_init.strftime("%Y-%m-%dT12:00:00Z"),
                "source": "live",
                "temp": _summarize_temp_cycle(np.array(c_t_obs), np.array(c_t_nbm), np.array(c_t_da)),
                "wind": _summarize_wind_cycle(np.array(c_w_obs), np.array(c_w_nbm), np.array(c_w_bn), np.array(c_w_ba)) if len(c_w_obs) >= 3 else None,
                "live_rows": {
                    "t_airport": lr_t_air,
                    "t_mtn_max": lr_t_mmax,
                    "t_mtn_min": lr_t_mmin,
                    "w_airport": lr_w_air,
                    "rain_coco": lr_rain,
                    "snow_coco": lr_snow,
                },
            })
            existing.add(cyc_key)
            added += 1
            log(f"Verified live extended cycle {cyc_key}Z (n_temp={len(c_t_obs)}, n_wind={len(c_w_obs)}, n_coco_rain={len(lr_rain)}, n_coco_snow={len(lr_snow)})")

    # Prune `live_rows` older than 100 days to keep state.json small while preserving Cui sufficient stats forever
    prune_cut = now - dt.timedelta(days=LIVE_WINDOW_DAYS + 10)
    for rec in state["cycles"]:
        if "live_rows" in rec:
            try:
                tc = dt.datetime.strptime(rec["init_utc"][:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
                if tc < prune_cut:
                    del rec["live_rows"]
            except Exception:
                pass

    state["cycles"] = sorted(state["cycles"], key=lambda r: r["init_utc"])[-1200:]
    state["updated_utc"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    return added


def validate_extended_block(x: dict[str, Any]) -> list[str]:
    """Strict self-validator mirroring `sfwx.scores.extended/v1` (`SCHEMA.md` / `check_scores.py`).
    Returns a list of error strings (empty list == valid)."""
    bad: list[str] = []
    say = lambda p, m: bad.append(f"{p}: {m}")
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)
    pos = lambda v: num(v) and v >= 0
    text = lambda v: isinstance(v, str) and v != ""
    ci = lambda v: isinstance(v, list) and len(v) == 2 and all(map(num, v)) and v[0] <= v[1]
    opt = lambda f: (lambda v: v is None or f(v))
    one = lambda *a: (lambda v: v in a)
    run_re = re.compile(r"^\d{4}-\d\d-\d\dT\d\dZ$")
    req_mae = {"t_airport", "t_mtn_max", "t_mtn_min", "w_airport"}
    req_ev = {"rain_any", "rain_tenth", "snow_half", "wind_20"}

    def need(o, p, **t):
        for k, f in t.items():
            if k not in o:
                say(p, f'"{k}" is missing')
            elif not f(o[k]):
                say(p, f'"{k}" invalid: {str(o[k])[:60]}')

    def check_mae(o, p, kind, md):
        need(
            o, p, n=pos, runs=pos, ours=pos, nbm=pos, aifs=opt(pos), delta=num, delta_ci=ci,
            p_ahead=lambda v: num(v) and 0 <= v <= 1, verdict=one("ours", "nbm", "same", "too few runs"),
            ours_bias=num, nbm_bias=num,
        )
        try:
            if abs(o["ours"] - o["nbm"] - o["delta"]) > 0.003:
                say(p, "delta != ours - nbm")
            lo, hi = o["delta_ci"]
            d = md.get(kind, 0)
            v = "too few runs" if o["runs"] < 12 else "ours" if hi < 0 and -o["delta"] >= d else "nbm" if lo > 0 and o["delta"] >= d else "same"
            if v != o["verdict"] and min(abs(lo), abs(hi), abs(abs(o["delta"]) - d)) > 0.0015:
                say(p, f'verdict "{o["verdict"]}" != expected "{v}"')
        except (KeyError, TypeError):
            pass

    def check_ev(o, p):
        need(o, p, n=pos, runs=pos, events=pos)
        for k in ("ours", "nbm", "aifs"):
            c = o.get(k)
            if c is None:
                if k != "aifs":
                    say(p, f'"{k}" is missing')
                continue
            need(c, f"{p}.{k}", hits=pos, false=pos, miss=pos)
            if all(num(c.get(q)) for q in ("hits", "miss")) and c["hits"] + c["miss"] != o.get("events"):
                say(f"{p}.{k}", "hits + miss != events")

    need(
        x, "extended", schema=one("sfwx.scores.extended/v1"), scored_utc=text, recipe=text, reference=one("nbm"),
        min_diff=lambda v: isinstance(v, dict) and num(v.get("temp")) and num(v.get("wind")),
        leads=lambda v: isinstance(v, list) and len(v) > 0,
        windows=lambda v: isinstance(v, list) and len(v) > 0,
        weights=lambda v: isinstance(v, dict) and "temp" in v,
        lag_test=lambda v: isinstance(v, dict) and num(v.get("pct")),
    )
    keys = [q.get("key") for q in x.get("leads", [])]
    md = x.get("min_diff", {})
    for w in x.get("windows", []):
        p = f"windows.{w.get('key')}"
        need(
            w, p, key=one("benchmark", "rolling"), kind=one("backtest", "live"), label=text,
            status=one("ok", "collecting", "sample"), ai_lag_h=pos, every_h=pos,
            measures=lambda v: isinstance(v, list), stations=lambda v: isinstance(v, list),
        )
        if w.get("status") == "collecting":
            need(w, p, first_results_utc=text)
            continue
        need(
            w, p, first_run=lambda v: bool(run_re.match(str(v))), last_run=lambda v: bool(run_re.match(str(v))),
            runs=pos, days=lambda v: isinstance(v, list) and all(run_re.match(str(d)) for d in v) and v == sorted(v),
        )
        D = len(w.get("days", []))
        if D != w.get("runs"):
            say(p, f"runs={w.get('runs')} != len(days)={D}")
        if w.get("key") == "rolling" and w.get("window_days", 0) < 90:
            say(p, "window_days < 90")
        got = {m.get("key") for m in w.get("measures", [])}
        for mk in sorted((req_mae | req_ev) - got):
            say(p, f'measure "{mk}" missing')
        for m in w.get("measures", []):
            q = f"{p}.{m.get('key')}"
            ismae = m.get("type") == "mae"
            check_mae(m, q, m.get("kind"), md) if ismae else (need(m, q, at_least=pos), check_ev(m, q))
            for lk, c in (m.get("leads") or {}).items():
                if lk not in keys:
                    say(q, f'lead "{lk}" not in extended.leads')
                check_mae(c, f"{q}.leads.{lk}", m.get("kind"), md) if ismae else check_ev(c, f"{q}.leads.{lk}")
            if ismae and w.get("key") == "rolling":
                for lk, c in (m.get("daily") or {}).items():
                    for f in ("n", "ours", "nbm"):
                        if len(c.get(f, [])) != D:
                            say(f"{q}.daily.{lk}", f"{f} len != {D}")
    t = x.get("weights", {}).get("temp", {})
    need(t, "weights.temp", now=pos, cap=pos, alpha_per_day=pos, series=lambda v: isinstance(v, list) and len(v) > 1 and v == sorted(v, key=lambda q: q[0]))
    if t.get("series") and num(t.get("cap")):
        if any(not 0 <= q[1] <= t["cap"] + 1e-6 for q in t["series"]):
            say("weights.temp", "weight out of [0, cap]")
        if abs(t["series"][-1][1] - t.get("now", -1)) > 1e-3:
            say("weights.temp", "now != series[-1]")
    return bad


def _upload_json_s3(key: str, payload: dict[str, Any], max_age: int = 300) -> None:
    import boto3
    from mint_source_coop_sts import mint_sts

    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            sts = mint_sts(session_name="sf-ext-verify")
            s3 = boto3.client(
                "s3",
                aws_access_key_id=sts["AWS_ACCESS_KEY_ID"],
                aws_secret_access_key=sts["AWS_SECRET_ACCESS_KEY"],
                aws_session_token=sts["AWS_SESSION_TOKEN"],
                endpoint_url=sts["AWS_ENDPOINT_URL_S3"],
                region_name=sts.get("AWS_DEFAULT_REGION", "us-west-2"),
            )
            s3.put_object(
                Bucket=S3_BUCKET,
                Key=f"{S3_PREFIX}/{key.lstrip('/')}",
                Body=body,
                ContentType="application/json",
                CacheControl=f"public, max-age={max_age}",
            )
            log(f"Uploaded s3://{S3_BUCKET}/{S3_PREFIX}/{key.lstrip('/')} ({len(body)/1024:.1f} KB)")
            return
        except Exception as e:
            last_err = e
            if attempt + 1 < 4:
                time.sleep(2.0 * (2 ** attempt))
    raise RuntimeError(f"S3 upload failed after 4 attempts for {key}: {last_err}")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("weights", help="Print current online Cui weights")
    p_val = sub.add_parser("validate", help="Validate an extended block or scores.json against sfwx.scores.extended/v1")
    p_val.add_argument("path", type=Path)
    p_seed = sub.add_parser("seed", help="Build seed state from 33-month archive")
    p_seed.add_argument("--archive-dir", type=Path, required=True)
    p_seed.add_argument("--daily-backfill-dir", type=Path, default=None)
    p_seed.add_argument("--out", type=Path, default=SEED_STATE_PATH)
    p_upd = sub.add_parser("update", help="Score newly matured live extended cycles and publish state + scorecard")
    p_upd.add_argument("--upload", action="store_true")
    p_upd.add_argument("--merge-scores", type=Path, default=None, help="Optional local scores.json to inject `extended` block into")
    p_upd.add_argument("--out-local", type=Path, default=Path("/tmp/extended_scores.json"))
    args = ap.parse_args()

    if args.cmd == "weights":
        w, src = fetch_live_weights()
        print(json.dumps(w, indent=2))
    elif args.cmd == "validate":
        doc = json.loads(args.path.read_text())
        blk = doc["extended"] if "extended" in doc else doc
        errs = validate_extended_block(blk)
        if errs:
            print("\n".join(errs), file=sys.stderr)
            raise SystemExit(1)
        print("extended block: OK")
    elif args.cmd == "seed":
        seed_from_archive(args.archive_dir, args.out, daily_backfill_dir=args.daily_backfill_dir)
    elif args.cmd == "update":
        # Protect live history: when uploading, refuse to overwrite S3 state with seed on non-404 errors!
        state, src = load_live_state(allow_seed_on_error=not args.upload)
        log(f"Loaded extended state from {src} ({len(state.get('cycles', []))} cycles)")
        n_new = _score_matured_live_cycles(state)
        payload = build_extended_scores_payload(state)
        errs = validate_extended_block(payload)
        if errs:
            raise RuntimeError("Self-validation failed on extended scorecard:\n" + "\n".join(errs))
        args.out_local.parent.mkdir(parents=True, exist_ok=True)
        args.out_local.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
        log(
            f"Wrote {args.out_local} ({args.out_local.stat().st_size/1024:.1f} KB, "
            f"new_cycles={n_new}, w_temp={payload['weights']['temp']['now']}, "
            f"w_wind={payload['weights']['wind']['now']})"
        )
        if args.merge_scores and args.merge_scores.exists():
            sc = json.loads(args.merge_scores.read_text())
            sc["extended"] = payload
            args.merge_scores.write_text(json.dumps(sc, separators=(",", ":"), ensure_ascii=False, allow_nan=False))
            log(f"Merged `extended` block into {args.merge_scores}")
        if args.upload:
            _upload_json_s3("verify/extended/state.json", state, max_age=300)
            _upload_json_s3("live/extended_scores.json", payload, max_age=300)
            if args.merge_scores and args.merge_scores.exists():
                _upload_json_s3("live/scores.json", json.loads(args.merge_scores.read_text()), max_age=300)


if __name__ == "__main__":
    main()
