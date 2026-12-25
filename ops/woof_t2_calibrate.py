#!/usr/bin/env python3
"""Pure-WOOF (0% NBM) Days 1-2 temperature terrain self-calibration module.

Corrects WRF YSU + Noah-MP nocturnal valley cold-air pooling and alpine elevation
bias using ONLY WOOF's own terrain (`HGT`), total cloud cover (`TCC`), and strictly
causal rolling 30-day Ridge regression against local Northern NM station observations
(`verify/cycles/*.json.gz`).

Zero external model blending (0% NBM / 0% AIFS). Snow depth, snowfall, rain, wind,
gusts, and cloud cover remain 100% untouched raw GPU WOOF.

Simplified physics formulation (`pure-woof-tpi3-clock-tcc-v2`):
  - 3-term linear terrain plane (no wind, no SWDOWN, no exp/sigmoids/softplus):
      x = [1, (elev_ft - 7500) / 1500, tpi3_m / 100]
      tpi3_m = HGT - GaussBlur(HGT, sigma = 2.0 km)
  - 3 verified check-in times learned causally over the rolling 30-day window
    (2.0 <= age_days <= 32.0, +-15 F obs glitch guard, Ridge diag [0.15, 0.30, 0.30]
    toward beta = 0, always trained on `woof_raw` so there is zero feedback loop):
      morn  (18Z / 11 AM MST, lead 6 h on 12Z runs)
      aft   (00Z /  5 PM MST, lead 12 h on 12Z runs)
      night (12Z /  5 AM MST, lead 24 h on 12Z runs)
  - Straight-line clock interpolation between 5 AM, 11 AM, and 5 PM MST, with one
    clear-sky cloud factor on the 5 AM nocturnal cold-pool plane:
      c_night_mod = c_night * (1 - TCC_smooth)   [sigma = 4.0 km sky-view blur]
      delta = clip(piecewise_linear(c_night_mod, c_morn, c_aft, mst_hour), -7, +7) F
  - Non-fatal fallback: if live state is missing/stale, falls back to repo seed
    `config/woof_t2_cal_seed.json`; if cold-started (<3 cycles), returns beta = 0
    (identity pass-through).

CLI:
  python ops/woof_t2_calibrate.py show [--as-of YYYY-MM-DDTHHZ]
  python ops/woof_t2_calibrate.py seed --cycles-dir ... --d01-static ... --d02-static ...
  python ops/woof_t2_calibrate.py update [--upload]
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

import numpy as np

OPS_DIR = Path(__file__).resolve().parent
ROOT_DIR = OPS_DIR.parent
if str(OPS_DIR) not in sys.path:
    sys.path.insert(0, str(OPS_DIR))

from stations_registry import STATIONS  # noqa: E402

PUBLIC_BASE = os.environ.get(
    "SF_WOOF_PUBLIC_BASE",
    "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof",
).rstrip("/")
S3_BUCKET = os.environ.get("SF_WOOF_S3_BUCKET", "geovibes")
S3_PREFIX = os.environ.get("SF_WOOF_S3_PREFIX", "aeromancy/forecasts/santa-fe-woof").strip("/")
UA = {"User-Agent": "santa-fe-woof-t2cal/2.0 (https://github.com/cr458/santa-fe-woof)"}

SEED_STATE_PATH = ROOT_DIR / "config" / "woof_t2_cal_seed.json"
LIVE_STATE_KEY = "verify/woof_t2_cal/state.json"
MADIS_META_PATH = OPS_DIR / "stations_madis_d02.json"

CALIBRATION_TAG = "pure-woof-tpi3-clock-tcc-v2"
SCHEMA_VERSION = "sfwx.woof_t2_cal_state/v2"
DEFAULT_RAW_PHYSICS_TAG = "ysu-noahmp-snodas-v1"

FT_PER_M = 3.28084
K_DIM = 3
RIDGE_DIAG = np.array([0.15, 0.30, 0.30], dtype=np.float64)
MIN_CAUSAL_AGE_DAYS = 2.0     # strictly causal: 24 h lead + obs settle buffer
WINDOW_DAYS = 30.0            # rolling 30-day window (age in [2.0, 32.0] days)
MIN_CYCLES_WARM = 3
CLAMP_OBS_ERR_F = 15.0        # +-15 F sensor-glitch guard during training
CLAMP_CORR_F = 7.0            # +-7 F hard output adjustment clamp
TPI_SIGMA_KM = 2.0            # Gaussian sigma = 2.0 km (~3 km valley drainage footprint)
TCC_SKYVIEW_SIGMA_KM = 4.0    # Hemispherical cloud sky-view blur [km] (prevents 333 m seams)
DEFAULT_TCC_FALLBACK = 0.25   # Santa Fe climatological cloud fraction when TCC absent
MAX_STATE_CYCLES = 400        # retain >1 year of compact sufficient statistics

REGIME_BY_LEAD = {6: "morn", 12: "aft", 24: "night"}
REGIMES = ("morn", "aft", "night")


def log(msg: str) -> None:
    now = dt.datetime.now(dt.timezone.utc)
    print(f"[{now:%H:%M:%S}Z] [t2cal] {msg}", flush=True)


def strip_cal_suffix(physics_tag: str | None) -> str:
    """Normalize a calibrated or raw physics_tag back to its underlying raw WRF physics tag."""
    tag = (physics_tag or DEFAULT_RAW_PHYSICS_TAG).strip()
    if tag.endswith("-t2cal"):
        return tag[: -len("-t2cal")]
    if tag.endswith("-t2cal-v1"):
        return tag[: -len("-t2cal-v1")] + "-v1"
    return tag or DEFAULT_RAW_PHYSICS_TAG


def _parse_utc(ts: str) -> dt.datetime:
    s = ts.strip()
    if len(s) >= 13 and s[10] == "T":
        return dt.datetime.strptime(s[:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(dt.timezone.utc)


def _http_get_bytes(url: str, timeout: int = 20, retries: int = 3) -> tuple[bytes | None, int | None]:
    last_status: int | None = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), int(getattr(r, "status", 200))
        except urllib.error.HTTPError as exc:
            last_status = int(exc.code)
            if exc.code in (400, 403, 404):
                return None, last_status
        except Exception:
            last_status = None
        if attempt + 1 < retries:
            time.sleep(min(6.0, 1.0 * (2 ** attempt)))
    return None, last_status


# --------------------------------------------------------------------------- Terrain & Interpolation Math


def gauss_blur_2d(arr: np.ndarray, sigma_px: float) -> np.ndarray:
    """Pure-NumPy separable 2D Gaussian blur (edge-padded, zero scipy dependency)."""
    a = np.asarray(arr, dtype=np.float64)
    if sigma_px <= 0.1 or a.size == 0:
        return a.copy()
    rad = max(1, int(math.ceil(3.0 * sigma_px)))
    x = np.arange(-rad, rad + 1, dtype=np.float64)
    k = np.exp(-0.5 * (x / sigma_px) ** 2)
    k /= k.sum()
    p1 = np.pad(a, ((0, 0), (rad, rad)), mode="edge")
    win1 = np.lib.stride_tricks.sliding_window_view(p1, k.size, axis=1)
    tmp = np.tensordot(win1, k, axes=([-1], [0]))
    p2 = np.pad(tmp, ((rad, rad), (0, 0)), mode="edge")
    win2 = np.lib.stride_tricks.sliding_window_view(p2, k.size, axis=0)
    return np.tensordot(win2, k, axes=([-1], [0]))


def compute_tpi3_grid(hgt_m: np.ndarray, dx_km: float) -> np.ndarray:
    """Topographic Position Index: elevation minus 2 km Gaussian-smoothed surroundings [m]."""
    z = np.asarray(hgt_m, dtype=np.float64)
    if z.ndim == 3:
        z = z[0]
    sigma_px = TPI_SIGMA_KM / max(0.05, float(dx_km))
    return z - gauss_blur_2d(z, sigma_px)


def basis3_scalar(elev_ft: float, tpi3_m: float) -> np.ndarray:
    """3-term linear terrain feature vector [1, elev_norm, tpi3_norm]."""
    return np.array(
        [1.0, (float(elev_ft) - 7500.0) / 1500.0, float(tpi3_m) / 100.0],
        dtype=np.float64,
    )


def clock_anchor_weights(valid_utc: dt.datetime) -> tuple[float, float, float]:
    """Piecewise-linear weights (w_morn, w_aft, w_night) between 5 AM, 11 AM, and 5 PM MST.

    Matches our three verified check-in hours (12Z=5 AM, 18Z=11 AM, 00Z=5 PM MST)
    exactly and interpolates linearly between them across all 24 hours.
    """
    utc_h = valid_utc.hour + valid_utc.minute / 60.0 + valid_utc.second / 3600.0
    mst = (utc_h - 7.0) % 24.0
    if 5.0 <= mst < 11.0:
        f = (mst - 5.0) / 6.0
        return f, 0.0, 1.0 - f
    if 11.0 <= mst < 17.0:
        f = (mst - 11.0) / 6.0
        return 1.0 - f, f, 0.0
    f = ((mst - 17.0) % 24.0) / 12.0
    return 0.0, 1.0 - f, f


def calibrate_station_delta(
    betas: dict[str, list[float] | np.ndarray],
    *,
    elev_ft: float,
    tpi3_m: float,
    valid_utc: dt.datetime,
    tcc: float | None = None,
    # Unused legacy kwargs kept optional so older callers never break
    wspd_mph: float | None = None,
    lead_h: float | None = None,
    sw_eff_wm2: float | None = None,
) -> float:
    """Compute scalar calibrated temperature delta [deg F] at a single station/hour."""
    del wspd_mph, lead_h, sw_eff_wm2
    b_morn = np.asarray(betas.get("morn", np.zeros(K_DIM)), dtype=np.float64)
    b_aft = np.asarray(betas.get("aft", np.zeros(K_DIM)), dtype=np.float64)
    b_ngt = np.asarray(betas.get("night", np.zeros(K_DIM)), dtype=np.float64)
    if b_morn.shape != (K_DIM,) or b_aft.shape != (K_DIM,) or b_ngt.shape != (K_DIM,):
        return 0.0
    if not (np.all(np.isfinite(b_morn)) and np.all(np.isfinite(b_aft)) and np.all(np.isfinite(b_ngt))):
        return 0.0
    if not (math.isfinite(elev_ft) and math.isfinite(tpi3_m)):
        return 0.0

    x = basis3_scalar(elev_ft, tpi3_m)
    tcc_v = DEFAULT_TCC_FALLBACK if (tcc is None or not math.isfinite(tcc)) else max(0.0, min(1.0, float(tcc)))
    c_morn = float(np.dot(b_morn, x))
    c_aft = float(np.dot(b_aft, x))
    c_ngt = float(np.dot(b_ngt, x)) * (1.0 - tcc_v)

    wm, wa, wn = clock_anchor_weights(valid_utc)
    delta = wm * c_morn + wa * c_aft + wn * c_ngt
    if not math.isfinite(delta):
        return 0.0
    return float(max(-CLAMP_CORR_F, min(CLAMP_CORR_F, delta)))


def calibrate_t2_grid(
    t2f: np.ndarray,
    hgt_m: np.ndarray,
    dx_km: float,
    valid_times_utc: list[dt.datetime],
    betas: dict[str, list[float] | np.ndarray],
    *,
    tcc: np.ndarray | None = None,
    tpi3_m: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Apply pure-WOOF terrain + clock + clear-sky calibration to a 3D (T, ny, nx) T2 grid [deg F].

    Bit-consistent with `calibrate_station_delta` to < 1e-5 F. Never mutates inputs.
    """
    t2_in = np.asarray(t2f, dtype=np.float32)
    nt, ny, nx = t2_in.shape
    if len(valid_times_utc) != nt:
        raise ValueError(f"Time axis mismatch: t2f has {nt} frames, got {len(valid_times_utc)} times")

    b_morn = np.asarray(betas.get("morn", np.zeros(K_DIM)), dtype=np.float64)
    b_aft = np.asarray(betas.get("aft", np.zeros(K_DIM)), dtype=np.float64)
    b_ngt = np.asarray(betas.get("night", np.zeros(K_DIM)), dtype=np.float64)
    if (
        b_morn.shape != (K_DIM,)
        or b_aft.shape != (K_DIM,)
        or b_ngt.shape != (K_DIM,)
        or not (np.all(np.isfinite(b_morn)) and np.all(np.isfinite(b_aft)) and np.all(np.isfinite(b_ngt)))
        or (np.all(b_morn == 0.0) and np.all(b_aft == 0.0) and np.all(b_ngt == 0.0))
    ):
        zeros = np.zeros_like(t2_in, dtype=np.float32)
        return t2_in.copy(), zeros, {"applied": False, "mean_delta_f": 0.0, "min_delta_f": 0.0, "max_delta_f": 0.0}

    hgt2d = np.asarray(hgt_m[0] if hgt_m.ndim == 3 else hgt_m, dtype=np.float64)
    tpi = compute_tpi3_grid(hgt2d, dx_km) if tpi3_m is None else np.asarray(tpi3_m, dtype=np.float64)
    z_norm = (hgt2d * FT_PER_M - 7500.0) / 1500.0
    tpi_norm = tpi / 100.0

    # Three static 2D terrain planes: (ny, nx)
    c_morn = b_morn[0] + b_morn[1] * z_norm + b_morn[2] * tpi_norm
    c_aft = b_aft[0] + b_aft[1] * z_norm + b_aft[2] * tpi_norm
    c_ngt = b_ngt[0] + b_ngt[1] * z_norm + b_ngt[2] * tpi_norm

    if tcc is not None:
        tcc_raw = np.clip(np.nan_to_num(np.asarray(tcc, dtype=np.float64), nan=DEFAULT_TCC_FALLBACK), 0.0, 1.0)
        # Hemispherical cloud-base sky-view blur (4 km sigma) prevents binary cloud edges
        # in WRF CLDFRA from stamping sharp cutouts into the 333 m T2 map.
        sig_tcc = TCC_SKYVIEW_SIGMA_KM / max(0.05, float(dx_km))
        tcc_arr = np.clip(np.stack([gauss_blur_2d(tcc_raw[t], sig_tcc) for t in range(nt)], axis=0), 0.0, 1.0)
    else:
        tcc_arr = np.full((nt, ny, nx), DEFAULT_TCC_FALLBACK, dtype=np.float64)

    wts = np.array([clock_anchor_weights(vt) for vt in valid_times_utc], dtype=np.float64)  # (nt, 3)
    wm = wts[:, 0, None, None]
    wa = wts[:, 1, None, None]
    wn = wts[:, 2, None, None]

    delta = wm * c_morn[None, :, :] + wa * c_aft[None, :, :] + wn * (c_ngt[None, :, :] * (1.0 - tcc_arr))
    delta = np.where(np.isfinite(delta) & np.isfinite(t2_in), np.clip(delta, -CLAMP_CORR_F, CLAMP_CORR_F), 0.0).astype(np.float32)
    t2_out = (t2_in + delta).astype(np.float32)

    fin = delta[np.isfinite(t2_in)]
    stats = {
        "applied": True,
        "mean_delta_f": round(float(fin.mean()), 3) if fin.size else 0.0,
        "min_delta_f": round(float(fin.min()), 2) if fin.size else 0.0,
        "max_delta_f": round(float(fin.max()), 2) if fin.size else 0.0,
    }
    return t2_out, delta, stats


# --------------------------------------------------------------------------- Rolling 30-Day State & Solver


def _load_all_station_meta() -> dict[str, dict[str, Any]]:
    meta: dict[str, dict[str, Any]] = {}
    for s in STATIONS:
        meta[s["id"]] = {
            "id": s["id"],
            "lat": float(s["lat"]),
            "lon": float(s["lon"]),
            "elev_ft": float(s.get("elev_ft", float(s["elev_m"]) * FT_PER_M)),
            "tier": "tier1",
        }
    if MADIS_META_PATH.exists():
        madis = json.loads(MADIS_META_PATH.read_text())
        pro_ids = set(madis.get("pro_ids", []))
        elev_fix = {k: float(v) for k, v in madis.get("elev_fix", {}).items()}
        for sid, m in madis.get("stations", {}).items():
            em = elev_fix.get(sid, float(m.get("elev_m", 2133.0)))
            meta[sid] = {
                "id": sid,
                "lat": float(m["lat"]),
                "lon": float(m["lon"]),
                "elev_ft": em * FT_PER_M,
                "tier": "tier1b" if sid in pro_ids else "tier2",
            }
    return meta


def compute_station_tpi3_table(d01_static_path: Path, d02_static_path: Path | None = None) -> dict[str, dict[str, float]]:
    """Precompute station-level (elev_ft, tpi3_m) from static DEM grids (preferring d02 333 m)."""
    st_meta = _load_all_station_meta()
    with np.load(d01_static_path, allow_pickle=False) as s1:
        lat1 = (s1["XLAT"][0] if s1["XLAT"].ndim == 3 else s1["XLAT"]).astype(np.float64)
        lon1 = (s1["XLONG"][0] if s1["XLONG"].ndim == 3 else s1["XLONG"]).astype(np.float64)
        tpi1 = compute_tpi3_grid(s1["HGT"], 1.0)
    lat2 = lon2 = tpi2 = None
    if d02_static_path is not None and d02_static_path.exists():
        with np.load(d02_static_path, allow_pickle=False) as s2:
            lat2 = (s2["XLAT"][0] if s2["XLAT"].ndim == 3 else s2["XLAT"]).astype(np.float64)
            lon2 = (s2["XLONG"][0] if s2["XLONG"].ndim == 3 else s2["XLONG"]).astype(np.float64)
            tpi2 = compute_tpi3_grid(s2["HGT"], 1.0 / 3.0)

    out: dict[str, dict[str, float]] = {}
    for sid, m in st_meta.items():
        la, lo = m["lat"], m["lon"]
        use_d2 = (
            lat2 is not None
            and (float(lat2.min()) + 0.02 <= la <= float(lat2.max()) - 0.02)
            and (float(lon2.min()) + 0.02 <= lo <= float(lon2.max()) - 0.02)
        )
        gla, glo, gtp = (lat2, lon2, tpi2) if use_d2 else (lat1, lon1, tpi1)
        d2 = (gla - la) ** 2 + ((glo - lo) * math.cos(math.radians(la))) ** 2
        iy, ix = divmod(int(np.argmin(d2)), gla.shape[1])
        out[sid] = {
            "elev_ft": round(float(m["elev_ft"]), 1),
            "tpi3_m": round(float(gtp[iy, ix]), 2),
        }
    return out


def summarize_cycle_record(
    cdoc: dict[str, Any],
    station_tpi: dict[str, dict[str, float]],
) -> dict[str, Any] | None:
    """Convert one `sfwx.verify_cycle/v1` record into compact 3x3 sufficient statistics per check-in.

    CRITICAL: Always trains on RAW physics temperature (`p["woof_raw"]` if present, else `p["woof"]`)
    so the online calibration NEVER feeds back into its own calibrated predictions.
    """
    cyc = str(cdoc.get("cycle") or "").strip()
    if not cyc or int(cdoc.get("init_hour_utc", 12)) != 12:
        return None
    raw_ptag = strip_cal_suffix(cdoc.get("physics_tag"))
    pairs = cdoc.get("pairs") or []

    reg_stats: dict[str, dict[str, Any]] = {}
    for lh, rname in REGIME_BY_LEAD.items():
        A = np.zeros((K_DIM, K_DIM), dtype=np.float64)
        b = np.zeros(K_DIM, dtype=np.float64)
        n = 0
        for p in pairs:
            if p.get("var") != "t2_adj" or int(p.get("lead_h", -1)) != lh:
                continue
            sid = str(p.get("sid") or "")
            st = station_tpi.get(sid)
            if st is None:
                continue
            obs_v = p.get("obs")
            raw_v = p.get("woof_raw") if p.get("woof_raw") is not None else p.get("woof")
            if obs_v is None or raw_v is None:
                continue
            err = max(-CLAMP_OBS_ERR_F, min(CLAMP_OBS_ERR_F, float(obs_v) - float(raw_v)))
            x = basis3_scalar(st["elev_ft"], st["tpi3_m"])
            A += np.outer(x, x)
            b += x * err
            n += 1
        if n >= 3:
            A_mean = A / n
            b_mean = b / n
            iu = np.triu_indices(K_DIM)
            reg_stats[rname] = {
                "n": n,
                "A_triu": [round(float(v), 6) for v in A_mean[iu]],
                "b": [round(float(v), 6) for v in b_mean],
            }
    if not reg_stats:
        return None
    return {
        "cycle": cyc,
        "raw_physics_tag": raw_ptag,
        "regimes": reg_stats,
    }


def _unpack_sym(triu_vals: list[float]) -> np.ndarray:
    M = np.zeros((K_DIM, K_DIM), dtype=np.float64)
    iu = np.triu_indices(K_DIM)
    M[iu] = np.asarray(triu_vals, dtype=np.float64)
    M[(iu[1], iu[0])] = M[iu]
    return M


def solve_causal_betas(
    state: dict[str, Any],
    *,
    as_of_utc: dt.datetime | None = None,
    raw_physics_tag: str = DEFAULT_RAW_PHYSICS_TAG,
) -> tuple[dict[str, list[float]], dict[str, Any]]:
    """Solve strictly causal rolling 30-day Ridge regression (2.0 <= age <= 32.0 d) for 5 AM / 11 AM / 5 PM."""
    t_now = as_of_utc or dt.datetime.now(dt.timezone.utc)
    target_ptag = strip_cal_suffix(raw_physics_tag)
    reg_mat = np.diag(RIDGE_DIAG)
    max_age_d = MIN_CAUSAL_AGE_DAYS + WINDOW_DAYS
    expected_triu = K_DIM * (K_DIM + 1) // 2

    cycles = state.get("cycles") or []
    betas_out: dict[str, list[float]] = {}
    n_used: dict[str, int] = {}
    last_train_cyc: str | None = None

    for rname in REGIMES:
        As: list[np.ndarray] = []
        bs: list[np.ndarray] = []
        cycs_r: list[str] = []
        for c in cycles:
            if strip_cal_suffix(c.get("raw_physics_tag")) != target_ptag:
                continue
            rrec = (c.get("regimes") or {}).get(rname)
            if not rrec or rrec.get("n", 0) < 3:
                continue
            if len(rrec.get("b") or []) != K_DIM or len(rrec.get("A_triu") or []) != expected_triu:
                continue
            try:
                t_c = _parse_utc(c["cycle"])
            except Exception:
                continue
            age_d = (t_now - t_c).total_seconds() / 86400.0
            if age_d < MIN_CAUSAL_AGE_DAYS or age_d > max_age_d:
                continue
            As.append(_unpack_sym(rrec["A_triu"]))
            bs.append(np.asarray(rrec["b"], dtype=np.float64))
            cycs_r.append(str(c["cycle"]))

        n_used[rname] = len(As)
        if len(As) < MIN_CYCLES_WARM:
            betas_out[rname] = [0.0] * K_DIM
            continue

        A_bar = np.mean(np.asarray(As), axis=0)
        b_bar = np.mean(np.asarray(bs), axis=0)
        beta = np.linalg.solve(A_bar + reg_mat, b_bar)
        if not np.all(np.isfinite(beta)):
            beta = np.zeros(K_DIM, dtype=np.float64)
        betas_out[rname] = [round(float(v), 5) for v in beta]
        c_max = max(cycs_r)
        if last_train_cyc is None or c_max > last_train_cyc:
            last_train_cyc = c_max

    meta = {
        "tag": CALIBRATION_TAG,
        "raw_physics_tag": target_ptag,
        "as_of_utc": t_now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": WINDOW_DAYS,
        "n_cycles": n_used,
        "eff_cycles": {r: float(n_used[r]) for r in REGIMES},
        "last_train_cycle": last_train_cyc,
        "betas": betas_out,
    }
    return betas_out, meta


def load_live_state(*, allow_seed_on_error: bool = True, state_path: Path | None = None) -> tuple[dict[str, Any], str]:
    """Load calibration state from explicit file, Source Coop live state, or repo seed.

    When `allow_seed_on_error=False` (used during `update --upload`), refuses to
    overwrite live S3 history with the repo seed on transient non-404 network errors.
    If the live S3 state has an older schema version, falls back to the matching repo seed.
    """
    if state_path is not None:
        return json.loads(state_path.read_text()), f"file:{state_path}"

    url = f"{PUBLIC_BASE}/{LIVE_STATE_KEY}"
    raw, status = _http_get_bytes(url, timeout=20, retries=3)
    if raw is not None:
        doc = json.loads(raw.decode("utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("cycles"), list) and doc.get("schema") == SCHEMA_VERSION:
            return doc, "live"
        if isinstance(doc, dict) and doc.get("schema") != SCHEMA_VERSION:
            log(f"Live state schema={doc.get('schema')} != {SCHEMA_VERSION}; upgrading from repo seed")
            if SEED_STATE_PATH.exists():
                return json.loads(SEED_STATE_PATH.read_text()), "seed"
    if not allow_seed_on_error and status != 404:
        raise RuntimeError(
            f"Refusing to fall back to seed on non-404 error fetching {url} (status={status})"
        )
    if SEED_STATE_PATH.exists():
        return json.loads(SEED_STATE_PATH.read_text()), "seed"
    return {"schema": SCHEMA_VERSION, "tag": CALIBRATION_TAG, "station_tpi": {}, "cycles": []}, "empty"


def fetch_causal_betas(
    *,
    as_of_utc: dt.datetime | None = None,
    raw_physics_tag: str = DEFAULT_RAW_PHYSICS_TAG,
    state_path: Path | None = None,
) -> tuple[dict[str, list[float]], dict[str, Any]]:
    """Fetch state (live -> seed fallback) and solve strictly causal 30-day betas."""
    state, source = load_live_state(allow_seed_on_error=True, state_path=state_path)
    betas, meta = solve_causal_betas(state, as_of_utc=as_of_utc, raw_physics_tag=raw_physics_tag)
    meta["source"] = source
    return betas, meta


# --------------------------------------------------------------------------- Seed & Live Updater


def build_seed_state(
    cycles_dir: Path,
    d01_static: Path,
    d02_static: Path | None,
    out_path: Path,
) -> dict[str, Any]:
    station_tpi = compute_station_tpi3_table(d01_static, d02_static)
    summaries: list[dict[str, Any]] = []
    for cf in sorted(cycles_dir.glob("*.json.gz")):
        cdoc = json.loads(gzip.decompress(cf.read_bytes()))
        s = summarize_cycle_record(cdoc, station_tpi)
        if s is not None:
            summaries.append(s)
    summaries = summaries[-MAX_STATE_CYCLES:]
    state = {
        "schema": SCHEMA_VERSION,
        "tag": CALIBRATION_TAG,
        "updated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_days": WINDOW_DAYS,
        "ridge_diag": [float(v) for v in RIDGE_DIAG],
        "station_tpi": station_tpi,
        "cycles": summaries,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(state, separators=(",", ":"), ensure_ascii=False) + "\n")
    log(f"Wrote seed state {out_path} ({out_path.stat().st_size / 1024:.1f} KB, {len(summaries)} cycles)")
    return state


def _upload_json_s3(rel_key: str, payload: dict[str, Any], max_age: int = 300) -> None:
    import boto3
    from mint_source_coop_sts import mint_sts

    body = (json.dumps(payload, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    last_err: Exception | None = None
    for attempt in range(4):
        try:
            sts = mint_sts(session_name="sf-t2cal-verify")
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
                Key=f"{S3_PREFIX}/{rel_key.lstrip('/')}",
                Body=body,
                ContentType="application/json",
                CacheControl=f"public, max-age={max_age}",
            )
            log(f"Uploaded s3://{S3_BUCKET}/{S3_PREFIX}/{rel_key.lstrip('/')} ({len(body) / 1024:.1f} KB)")
            return
        except Exception as exc:
            last_err = exc
            if attempt + 1 < 4:
                time.sleep(2.0 * (2 ** attempt))
    raise RuntimeError(f"S3 upload failed for {rel_key}: {last_err}")


def update_live_state(*, upload: bool = False, lookback_days: int = 45, out_local: Path | None = None) -> dict[str, Any]:
    """Ingest newly finalized `verify/cycles/<cycle>.json.gz` records into live calibration state."""
    state, src = load_live_state(allow_seed_on_error=not upload)
    station_tpi = state.get("station_tpi") or {}
    if not station_tpi and SEED_STATE_PATH.exists():
        station_tpi = json.loads(SEED_STATE_PATH.read_text()).get("station_tpi") or {}
        state["station_tpi"] = station_tpi

    by_cyc = {c["cycle"]: c for c in (state.get("cycles") or []) if isinstance(c, dict) and c.get("cycle")}
    now_utc = dt.datetime.now(dt.timezone.utc)
    base_day = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    added = 0
    for d_off in range(1, lookback_days + 1):
        cyc_z = (base_day - dt.timedelta(days=d_off) + dt.timedelta(hours=12)).strftime("%Y-%m-%dT%HZ")
        if cyc_z in by_cyc:
            continue
        raw, _ = _http_get_bytes(f"{PUBLIC_BASE}/verify/cycles/{cyc_z}.json.gz", timeout=20, retries=2)
        if raw is None:
            continue
        try:
            cdoc = json.loads(gzip.decompress(raw))
        except Exception:
            continue
        if not cdoc.get("final", True):
            continue
        s = summarize_cycle_record(cdoc, station_tpi)
        if s is not None:
            by_cyc[cyc_z] = s
            added += 1

    merged = [by_cyc[k] for k in sorted(by_cyc.keys())][-MAX_STATE_CYCLES:]
    state["schema"] = SCHEMA_VERSION
    state["tag"] = CALIBRATION_TAG
    state["updated_utc"] = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
    state["window_days"] = WINDOW_DAYS
    state["ridge_diag"] = [float(v) for v in RIDGE_DIAG]
    state["cycles"] = merged

    betas, meta = solve_causal_betas(state, as_of_utc=now_utc)
    log(
        f"Loaded state ({src}, {len(merged) - added} prior) + {added} new cycle(s) -> {len(merged)} total; "
        f"last_train={meta['last_train_cycle']}, n30={meta['n_cycles']}, beta_night={betas['night']}"
    )
    if out_local is not None:
        out_local.parent.mkdir(parents=True, exist_ok=True)
        out_local.write_text(json.dumps(state, separators=(",", ":"), ensure_ascii=False) + "\n")
    if upload:
        _upload_json_s3(LIVE_STATE_KEY, state, max_age=300)
    return state


def main() -> None:
    ap = argparse.ArgumentParser(description="Pure-WOOF Days 1-2 T2 terrain self-calibration")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_show = sub.add_parser("show", help="Print current causal 30-day calibration coefficients")
    p_show.add_argument("--as-of", default="", help="Optional ISO UTC timestamp (default: now)")
    p_show.add_argument("--state", type=Path, default=None)

    p_seed = sub.add_parser("seed", help="Build compact repo seed state from verify/cycles/*.json.gz")
    p_seed.add_argument("--cycles-dir", type=Path, required=True)
    p_seed.add_argument("--d01-static", type=Path, required=True)
    p_seed.add_argument("--d02-static", type=Path, default=None)
    p_seed.add_argument("--out", type=Path, default=SEED_STATE_PATH)

    p_upd = sub.add_parser("update", help="Ingest newly matured verify cycles into live calibration state")
    p_upd.add_argument("--upload", action="store_true")
    p_upd.add_argument("--lookback-days", type=int, default=45)
    p_upd.add_argument("--out-local", type=Path, default=None)

    args = ap.parse_args()
    if args.cmd == "show":
        t_ref = _parse_utc(args.as_of) if args.as_of else dt.datetime.now(dt.timezone.utc)
        _, meta = fetch_causal_betas(as_of_utc=t_ref, state_path=args.state)
        print(json.dumps(meta, indent=2))
    elif args.cmd == "seed":
        build_seed_state(args.cycles_dir, args.d01_static, args.d02_static, args.out)
    elif args.cmd == "update":
        update_live_state(upload=args.upload, lookback_days=args.lookback_days, out_local=args.out_local)


if __name__ == "__main__":
    main()
