#!/usr/bin/env python3
"""Convert a WOOF-ArWen nested run (d01 1 km + optional d02 333 m) into web/v2 site files.

Extends `scripts/woof_to_site.py` backward-compatibly:
  - Emits 1 km lattice sprites (`f_<field>.png`) and `elev.png` (identical to v2.1 contract).
  - When `--d02-sfc` is provided, ALSO emits `nest/` sprites (`nest/f_<field>.png`, `nest/elev.png`,
    `nest/manifest.json`) on a regular ~333 m lat/lon lattice matching `config/sf_nest333_box.geojson`,
    and uses the 333 m grid for named points that fall inside the nest (with `"grid": "d02"` tag).
  - `--hrrr` is optional: if missing (e.g. baseline fetch lags), emits all WOOF fields cleanly
    and marks `dt2`/`dsnow` in `not_available` instead of crashing the live cycle.
  - Supports `--base-url` (e.g. `https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof`)
    and `--fallback-note` so the site shows honest run age and fallback provenance.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
import zlib
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.spatial import Delaunay

OPS_DIR = Path(__file__).resolve().parent
ROOT = OPS_DIR.parent
if str(OPS_DIR) not in sys.path:
    sys.path.insert(0, str(OPS_DIR))
STATIC_DEFAULT = ROOT / "web" / "v2" / "data"

FT = 3.28084
MPH = 2.236936
LAPSE_F_PER_M = 6.5e-3 * 1.8

ENC = {
    "t2":     ("Temperature", "temperature", "°F", -40.0, 0.5, "temp32", "linear", None),
    "wspd":   ("Wind", "wind", "mph", 0.0, 0.5, "viridis", "linear", None),
    "gust":   ("Max wind, past hour", "max wind", "mph", 0.0, 0.5, "viridis", "linear",
               "WOOF WSPD10MAX: strongest 10 m wind in past hour (not a gust); missing at hour 0"),
    "wdir":   ("Wind direction", "wind direction", "° from", 0.0, 2.0, "none", "nearest", None),
    "snow":   ("New snow since run start", "new snow", "in", 0.0, 0.2, "blues", "linear",
               "WOOF SNOWFALLAC, or SNOWNC via Noah-MP fresh-snow density [mm -> in]"),
    "precip": ("Water since run start", "water", "in", 0.0, 0.01, "blues", "linear", "WOOF RAINNC (+ RAINC)"),
    "snowd":  ("Snow on the ground", "snow depth", "in", 0.0, 0.5, "blues", "linear", "WOOF SNOWH [m -> in]"),
    "snowlvl": ("Snow level", "snow level", "ft", 3000.0, 50.0, "viridis", "linear",
                "WOOF wet-bulb 0 °C height (m ASL -> ft); model ground where column <= 0 °C"),
    "sky":    ("Cloud cover", "cloud cover", "fraction", 0.0, 0.005, "none", "linear",
               "WOOF CLDFRA total cloud cover (maximum-random overlap)"),
    "rh":     ("Relative humidity", "humidity", "%", 0.0, 0.5, "viridis", "linear", "from Q2, PSFC, T2"),
    "wchill": ("Wind chill", "wind chill", "°F", -60.0, 0.5, "temp32", "linear", "NWS 2001 formula, 10 m wind (tapered 0–3 mph)"),
    "dt2":    ("Temperature, WOOF minus HRRR", "temperature vs HRRR", "°F", -15.0, 0.12, "div0", "linear",
               "HRRR shifted to WOOF ground at 6.5 K/km before differencing"),
    "dsnow":  ("New snow, WOOF minus HRRR", "snow vs HRRR", "in", -15.0, 0.12, "div0", "linear", "HRRR ASNOW"),
}


def build_weights(slat: np.ndarray, slon: np.ndarray, tlat: np.ndarray, tlon: np.ndarray):
    clat = float(np.mean(tlat))
    clon = float(np.mean(tlon))
    cos = np.cos(np.radians(clat))
    sp = np.c_[((slon - clon) * cos).ravel(), (slat - clat).ravel()]
    tp = np.c_[((tlon - clon) * cos).ravel(), (tlat - clat).ravel()]
    tri = Delaunay(sp)
    s = tri.find_simplex(tp)
    T = tri.transform[s, :2]
    b = np.einsum("nij,nj->ni", T, tp - tri.transform[s, 2])
    w = np.c_[b, 1.0 - b.sum(1)]
    v = tri.simplices[s]
    w[s < 0] = np.nan
    return v, w, tlat.shape


def apply_weights(wt, arr: np.ndarray) -> np.ndarray:
    v, w, shp = wt
    return (arr.ravel()[v] * w).sum(1).reshape(shp)


def es_pa(tk: np.ndarray) -> np.ndarray:
    return 611.2 * np.exp(17.67 * (tk - 273.15) / (tk - 29.65))


_WC_V3_POW = float(3.0 ** 0.16)


def wind_chill_f(tf: np.ndarray, mph: np.ndarray) -> np.ndarray:
    t_arr = np.asarray(tf)
    t = t_arr.astype(np.float64, copy=False)
    v = np.maximum(np.asarray(mph, dtype=np.float64), 0.0)
    vp = np.power(np.maximum(v, 3.0), 0.16)
    wc_hi = np.minimum(35.74 + 0.6215 * t - 35.75 * vp + 0.4275 * t * vp, t)
    wc3 = np.minimum(35.74 + 0.6215 * t - 35.75 * _WC_V3_POW + 0.4275 * t * _WC_V3_POW, t)
    wc_lo = t + (v / 3.0) * (wc3 - t)
    out = np.where(t <= 50.0, np.where(v >= 3.0, wc_hi, wc_lo), t)
    return out.astype(np.float32) if t_arr.dtype == np.float32 else out


def tdew_f(e_pa: float) -> float:
    l = np.log(max(e_pa, 1e-3) / 611.2)
    return float(243.5 * l / (17.67 - l) * 1.8 + 32.0)


def rh_from_f(tf: float, tdf: float) -> float:
    tc, dc = (tf - 32.0) / 1.8, (tdf - 32.0) / 1.8
    return float(100.0 * np.exp(17.67 * dc / (dc + 243.5) - 17.67 * tc / (tc + 243.5)))


def _noahmp_slr(t_k: np.ndarray) -> np.ndarray:
    """Hedstrom & Pomeroy (1998) fresh-snow density ratio used by Noah-MP."""
    t_c = np.clip(np.nan_to_num(t_k - 273.15, nan=-5.0), -40.0, 2.5)
    rho_new = 67.92 + 51.25 * np.exp(t_c / 2.59)
    return (1000.0 / rho_new).astype(np.float32)


def _snownc_to_snowfall_mm(snownc_mm: np.ndarray, t2_k: np.ndarray) -> np.ndarray:
    """Convert cumulative snow water equivalent (`SNOWNC`, mm) into snowfall depth (mm)."""
    swe = np.maximum(0.0, np.nan_to_num(np.asarray(snownc_mm, dtype=np.float32), nan=0.0))
    out = np.zeros_like(swe, dtype=np.float32)
    out[0] = swe[0] * _noahmp_slr(t2_k[0])
    if swe.shape[0] > 1:
        d_swe = np.maximum(0.0, np.diff(swe, axis=0))
        t_mid = 0.5 * (t2_k[:-1] + t2_k[1:])
        out[1:] = out[0:1] + np.cumsum(d_swe * _noahmp_slr(t_mid), axis=0, dtype=np.float32)
    return out


def load_domain(sfc_path: Path, static_path: Path | None = None, subsample: int = 1) -> dict:
    W = np.load(sfc_path, allow_pickle=False)
    S = np.load(static_path, allow_pickle=False) if static_path else W
    files = [str(x) for x in W["files"]][::subsample]
    init = datetime.strptime(files[0][11:30], "%Y-%m-%d_%H_%M_%S").replace(tzinfo=timezone.utc)
    xlat = S["XLAT"][0] if S["XLAT"].ndim == 3 else S["XLAT"]
    xlon = S["XLONG"][0] if S["XLONG"].ndim == 3 else S["XLONG"]
    hgt = S["HGT"][0] if S["HGT"].ndim == 3 else S["HGT"]
    ca = S["COSALPHA"][0] if S["COSALPHA"].ndim == 3 else S["COSALPHA"]
    sa = S["SINALPHA"][0] if S["SINALPHA"].ndim == 3 else S["SINALPHA"]

    t2k = np.asarray(W["T2"][::subsample], dtype=np.float32)
    q2 = np.asarray(W["Q2"][::subsample], dtype=np.float32)
    psfc = np.asarray(W["PSFC"][::subsample], dtype=np.float32)
    u10 = np.asarray(W["U10"][::subsample], dtype=np.float32)
    v10 = np.asarray(W["V10"][::subsample], dtype=np.float32)
    rain = np.asarray(W["RAINNC"][::subsample], dtype=np.float32)
    if "RAINC" in W:
        rain = rain + np.asarray(W["RAINC"][::subsample], dtype=np.float32)
    snownc_mm = np.asarray(W["SNOWNC"][::subsample], dtype=np.float32) if "SNOWNC" in W else None
    snownc_max = float(np.nanmax(snownc_mm)) if (snownc_mm is not None and np.isfinite(snownc_mm).any()) else 0.0
    sfac = np.asarray(W["SNOWFALLAC"][::subsample], dtype=np.float32) if "SNOWFALLAC" in W else None
    sfac_fin = bool(sfac is not None and np.isfinite(sfac).any())
    sfac_max = float(np.nanmax(sfac)) if sfac_fin else 0.0
    if sfac_fin and (sfac_max > 0.0 or snownc_max <= 0.0):
        snow_mm = np.nan_to_num(sfac, nan=0.0)
    elif snownc_mm is not None:
        snow_mm = _snownc_to_snowfall_mm(snownc_mm, t2k)
    else:
        snow_mm = np.zeros_like(rain)
    if "SNOWH" in W:
        snowh_in = np.asarray(W["SNOWH"][::subsample], dtype=np.float32) * 39.3701
    else:
        snowh_in = np.zeros_like(rain)
    if "WSPD10MAX" in W:
        wmax = np.asarray(W["WSPD10MAX"][::subsample], dtype=np.float32) * MPH
        wmax[0] = np.nan
    else:
        wmax = np.full_like(t2k, np.nan)

    snowlvl_ft = np.asarray(W["SNOWLVL_WBZ"][::subsample], dtype=np.float32) * FT if "SNOWLVL_WBZ" in W else None
    sky = np.clip(np.asarray(W["TCC"][::subsample], dtype=np.float32), 0.0, 1.0) if "TCC" in W else None
    swdown = np.asarray(W["SWDOWN"][::subsample], dtype=np.float32) if "SWDOWN" in W else None
    valid_times = [
        datetime.strptime(fn[11:30], "%Y-%m-%d_%H_%M_%S").replace(tzinfo=timezone.utc)
        for fn in files
    ]
    lead_hours = [(vt - init).total_seconds() / 3600.0 for vt in valid_times]

    ue = u10 * ca[None, :, :] - v10 * sa[None, :, :]
    ve = v10 * ca[None, :, :] + u10 * sa[None, :, :]
    e = q2 * psfc / (0.622 + q2)
    rh = np.clip(100.0 * e / es_pa(t2k), 0.0, 100.0)
    return {
        "files": files, "init": init, "nt": len(files),
        "valid_times": valid_times, "lead_hours": lead_hours,
        "xlat": xlat, "xlon": xlon, "hgt": hgt,
        "t2f": (t2k - 273.15) * 1.8 + 32.0,
        "ue": ue, "ve": ve, "wmax": wmax, "e": e, "rh": rh,
        "snow_in": snow_mm / 25.4, "snowh_in": snowh_in, "prec_in": rain / 25.4,
        "snowlvl_ft": snowlvl_ft, "sky": sky, "swdown": swdown,
    }


def _apply_pure_woof_t2_cal(
    dom: dict,
    *,
    dx_km: float,
    betas: dict[str, list[float]],
    meta: dict,
) -> dict | None:
    """Apply pure-WOOF 0% NBM cold-pool T2 calibration in-place on `dom` (t2f + rh)."""
    import woof_t2_calibrate as t2c

    wspd_mph = np.hypot(dom["ue"], dom["ve"]) * MPH
    t2f_cal, _delta, stats = t2c.calibrate_t2_grid(
        dom["t2f"],
        dom["hgt"],
        dx_km,
        wspd_mph,
        dom["valid_times"],
        dom["lead_hours"],
        betas,
        swdown=dom.get("swdown"),
        tcc=dom.get("sky"),
    )
    if not stats.get("applied"):
        return None
    dom["t2f"] = t2f_cal
    t2k_cal = (t2f_cal.astype(np.float32) - 32.0) / 1.8 + 273.15
    dom["rh"] = np.clip(100.0 * dom["e"] / es_pa(t2k_cal), 0.0, 100.0).astype(np.float32)
    return {
        "tag": meta["tag"],
        "source": meta.get("source", "unknown"),
        "raw_physics_tag": meta.get("raw_physics_tag"),
        "last_train_cycle": meta.get("last_train_cycle"),
        "eff_cycles": meta.get("eff_cycles"),
        "betas": betas,
        "mean_delta_f": stats["mean_delta_f"],
        "min_delta_f": stats["min_delta_f"],
        "max_delta_f": stats["max_delta_f"],
    }


def emit_grid_sprites(dom: dict, bbox: tuple[float, float, float, float], nx: int, ny: int, out_dir: Path, hrrr: dict | None):
    lat0, lat1, lon0, lon1 = bbox
    dlat, dlon = (lat1 - lat0) / ny, (lon1 - lon0) / nx
    glat = (lat1 - (np.arange(ny) + 0.5) * dlat)[:, None] * np.ones((1, nx))
    glon = (lon0 + (np.arange(nx) + 0.5) * dlon)[None, :] * np.ones((ny, 1))
    wg = build_weights(dom["xlat"], dom["xlon"], glat, glon)
    zw = apply_weights(wg, dom["hgt"])

    hg = zh = None
    if hrrr is not None:
        hg = build_weights(hrrr["lat"], hrrr["lon"], glat, glon)
        zh = apply_weights(hg, hrrr["hgt"])

    keys = ["t2", "wspd", "gust", "wdir", "snow", "precip", "snowd", "rh", "wchill"]
    if dom.get("snowlvl_ft") is not None:
        keys.append("snowlvl")
    if dom.get("sky") is not None:
        keys.append("sky")
    if hrrr is not None:
        keys += ["dt2", "dsnow"]
    g = {k: [] for k in keys}
    nt = dom["nt"]
    for t in range(nt):
        t2 = apply_weights(wg, dom["t2f"][t])
        ue = apply_weights(wg, dom["ue"][t])
        ve = apply_weights(wg, dom["ve"][t])
        sp = np.hypot(ue, ve) * MPH
        g["t2"].append(t2)
        g["wspd"].append(sp)
        g["gust"].append(apply_weights(wg, dom["wmax"][t]) if t else np.full((ny, nx), np.nan))
        g["wdir"].append(np.degrees(np.arctan2(-ue, -ve)) % 360.0)
        sn = apply_weights(wg, dom["snow_in"][t])
        g["snow"].append(sn)
        g["precip"].append(apply_weights(wg, dom["prec_in"][t]))
        g["snowd"].append(apply_weights(wg, dom["snowh_in"][t]))
        g["rh"].append(apply_weights(wg, dom["rh"][t]))
        g["wchill"].append(wind_chill_f(t2, sp))
        if dom.get("snowlvl_ft") is not None:
            g["snowlvl"].append(apply_weights(wg, dom["snowlvl_ft"][t]))
        if dom.get("sky") is not None:
            g["sky"].append(np.clip(apply_weights(wg, dom["sky"][t]), 0.0, 1.0))
        if hrrr is not None and t < hrrr["t2f"].shape[0]:
            ht2_adj = apply_weights(hg, hrrr["t2f"][t]) - LAPSE_F_PER_M * (zw - zh)
            g["dt2"].append(t2 - ht2_adj)
            g["dsnow"].append(sn - apply_weights(hg, hrrr["snow_in"][t]))
        elif hrrr is not None:
            g["dt2"].append(np.full((ny, nx), np.nan))
            g["dsnow"].append(np.full((ny, nx), np.nan))

    out_dir.mkdir(parents=True, exist_ok=True)
    eb = np.where(np.isfinite(zw), np.clip(np.round((zw * FT - 4000.0) / 40.0), 0, 254), 255).astype(np.uint8)
    Image.fromarray(eb, "L").save(out_dir / "elev.png", optimize=True)
    meta_f = {}
    planes = []
    for k in keys:
        label, short, units, off, sc, ramp, interp, note = ENC[k]
        stack = np.concatenate(g[k], axis=0)
        b = np.where(np.isfinite(stack), np.clip(np.round((stack - off) / sc), 0, 254), 255).astype(np.uint8)
        Image.fromarray(b, "L").save(out_dir / f"f_{k}.png", optimize=True)
        planes.append(b.reshape(nt, ny, nx))
        fin = stack[np.isfinite(stack)]
        meta_f[k] = {
            "label": label, "short": short, "units": units, "file": f"f_{k}.png",
            "offset": off, "scale": sc, "missing": 255, "ramp": ramp, "interp": interp,
            "min": round(float(fin.min()), 2) if fin.size else None,
            "max": round(float(fin.max()), 2) if fin.size else None,
            "frame0_sum": int(b[:ny].astype(np.int64).sum()),
        }
        if note:
            meta_f[k]["note"] = note

    # Point file for /api/forecast: the sprites' bytes, cell-major (see docs/HANDOFF_AGY_POINT_FILE.md)
    cube = np.stack(planes)  # (F, T, ny, nx), same bytes as f_<k>.png
    blk = np.concatenate([eb[:, :, None], cube.transpose(2, 3, 0, 1).reshape(ny, nx, len(keys) * nt)], axis=2)
    (out_dir / "point.bin").write_bytes(np.ascontiguousarray(blk, dtype=np.uint8).tobytes())
    point_meta = {
        "file": "point.bin",
        "fields": keys,
        "frames": nt,
        "block_bytes": 1 + len(keys) * nt,
        "layout": "cell-major: for cell iy*nx+ix (row 0 north) one block: model ground (elev encoding), then each field's frames in 'fields' order, in that field's sprite encoding",
    }
    grid_meta = {
        "nx": nx, "ny": ny, "lat0": lat0, "lat1": lat1, "lon0": lon0, "lon1": lon1,
        "dlat": dlat, "dlon": dlon, "row0": "north", "cell": "centre",
    }
    return meta_f, grid_meta, point_meta


FRAME_SKIP_FIELDS = {"wdir"}


def _paeth_vec(a: np.ndarray, b: np.ndarray, c: np.ndarray) -> np.ndarray:
    p = a.astype(np.int16) + b.astype(np.int16) - c.astype(np.int16)
    pa = np.abs(p - a)
    pb = np.abs(p - b)
    pc = np.abs(p - c)
    return np.where((pa <= pb) & (pa <= pc), a, np.where(pb <= pc, b, c)).astype(np.uint8)


def encode_frame_paeth_deflate_raw(img2d: np.ndarray) -> bytes:
    """Paeth-predict a 2-D uint8 grid and compress with raw DEFLATE (Z_FILTERED, level 9).

    Decodes bit-identically in browsers via `DecompressionStream('deflate-raw')` + Paeth unfilter.
    """
    left = np.zeros_like(img2d)
    left[:, 1:] = img2d[:, :-1]
    up = np.zeros_like(img2d)
    up[1:, :] = img2d[:-1, :]
    ul = np.zeros_like(img2d)
    ul[1:, 1:] = img2d[:-1, :-1]
    resid = ((img2d.astype(np.int16) - _paeth_vec(left, up, ul).astype(np.int16)) & 0xFF).astype(np.uint8)
    co = zlib.compressobj(9, zlib.DEFLATED, -15, 9, zlib.Z_FILTERED)
    return co.compress(resid.tobytes()) + co.flush()


def build_frames_bin(dom_dir: Path, manifest: dict) -> dict | None:
    """Emit additive `frames.bin` with individually HTTP-Range-readable compressed map frames."""
    grid = manifest.get("grid") or {}
    nx, ny = int(grid.get("nx", 0)), int(grid.get("ny", 0))
    nt = len(manifest.get("frame_hours") or [])
    fields_meta = manifest.get("fields") or {}
    if not (nx and ny and nt and fields_meta):
        return None
    fkeys = [k for k in fields_meta if k not in FRAME_SKIP_FIELDS and fields_meta[k].get("file")]
    if not fkeys:
        return None
    blobs: list[bytes] = []
    lens: dict[str, list[int]] = {}
    for k in fkeys:
        png_path = dom_dir / fields_meta[k]["file"]
        if not png_path.exists():
            continue
        arr = np.asarray(Image.open(png_path), dtype=np.uint8)
        if arr.ndim == 3:
            arr = arr[..., 0]
        if arr.shape != (nt * ny, nx):
            continue
        cube = arr.reshape(nt, ny, nx)
        klens: list[int] = []
        for t in range(nt):
            blob = encode_frame_paeth_deflate_raw(cube[t])
            blobs.append(blob)
            klens.append(len(blob))
        lens[k] = klens
    if not lens:
        return None
    (dom_dir / "frames.bin").write_bytes(b"".join(blobs))
    return {
        "file": "frames.bin",
        "codec": "paeth-deflate-raw",
        "fields": list(lens.keys()),
        "lens": lens,
    }


def emit_dem_bins(run_dir: Path, static_dir: Path, manifest: dict) -> None:
    """Emit additive little-endian uint16 DEM files (`dem_crest.bin`, `dem_region.bin`) for Range reads."""
    dem = manifest.get("dem")
    if not isinstance(dem, dict):
        return
    for kind in ("crest", "region"):
        info = dem.get(kind)
        if not isinstance(info, dict):
            continue
        dst = run_dir / f"dem_{kind}.bin"
        u16_src = static_dir / f"dem_{kind}.u16"
        png_src = (run_dir / info["file"]) if info.get("file") and (run_dir / info["file"]).exists() else (static_dir / f"dem_{kind}.png")
        if u16_src.exists():
            shutil.copy2(u16_src, dst)
        elif png_src.exists():
            rgb = np.asarray(Image.open(png_src).convert("RGB"), dtype=np.uint16)
            ft = (rgb[..., 0] * 256 + rgb[..., 1]).astype("<u2")
            dst.write_bytes(ft.tobytes())
        else:
            continue
        info["bin"] = dst.name


def build_boot_doc(run_dir: Path, d01: dict, d02: dict | None, latest: dict | None = None) -> dict:
    """Build combined `boot.json` coalescing initial boot JSONs (trails stored summary-only)."""
    def _read_opt(name: str):
        p = run_dir / name
        return json.loads(p.read_text()) if p.exists() else None

    trails_raw = _read_opt("trails.json")
    trails_summary = None
    if isinstance(trails_raw, dict):
        trails_summary = {
            "schema": trails_raw.get("schema", "sfwx.trails/v1"),
            "init": trails_raw.get("init"),
            "trails": [{k: v for k, v in t.items() if k != "series"} for t in trails_raw.get("trails", [])],
        }
    if latest is None:
        cyc = run_dir.name
        latest = {
            "schema": "sf-woof-latest-v1",
            "cycle": cyc,
            "init_utc": d01.get("init"),
            "hours": max(0, len(d01.get("frame_hours") or []) - 1),
            "status": "live",
            "d01_manifest": f"runs/{cyc}/manifest.json",
            **({"d02_manifest": f"runs/{cyc}/nest/manifest.json"} if d02 else {}),
        }
    towns_raw = _read_opt("towns.json")
    towns_slim = None
    if isinstance(towns_raw, dict):
        towns_slim = {
            "schema": towns_raw.get("schema", "sfwx.towns/v1"),
            "towns": [{k: v for k, v in t.items() if k != "polys"} for t in towns_raw.get("towns", [])],
        }
    return {
        "schema": "sfwx.boot/v1",
        "latest": latest,
        "d01": d01,
        "d02": d02,
        "points": _read_opt("points.json"),
        "towns": towns_slim if towns_slim is not None else towns_raw,
        "rivers": _read_opt("rivers.json"),
        "verify": _read_opt("verify.json"),
        **({"trails": trails_summary} if trails_summary is not None else {}),
    }


def _slim_frames_meta(frames_meta: dict | None, keep_field: str = "t2") -> dict | None:
    """Keep only `keep_field` frame lengths plus precomputed byte offsets for all fields."""
    if not isinstance(frames_meta, dict):
        return None
    lens = frames_meta.get("lens") or {}
    flds = frames_meta.get("fields") or list(lens.keys())
    offsets: dict[str, int] = {}
    off = 0
    for fn in flds:
        ls = lens.get(fn)
        if not isinstance(ls, list):
            continue
        offsets[fn] = off
        off += sum(ls)
    out_lens = {keep_field: lens[keep_field]} if keep_field in lens else {}
    return {
        "file": frames_meta.get("file", "frames.bin"),
        "codec": frames_meta.get("codec", "paeth-deflate-raw"),
        "fields": [keep_field] if keep_field in out_lens else [],
        "offsets": offsets,
        "lens": out_lens,
    }


def build_boot_min_and_extra(boot: dict) -> tuple[dict, dict]:
    """Split combined `boot.json` into slim critical `boot-min.json` and deferred `boot-extra.json`."""
    d01 = boot["d01"]
    d02 = boot.get("d02")
    points_doc = boot.get("points") or {"schema": "sfwx.points/v2", "sample": False, "points": []}
    plaza = [p for p in (points_doc.get("points") or []) if p.get("id") == "plaza"]

    d01_min = dict(d01)
    if "frames" in d01:
        d01_min["frames"] = _slim_frames_meta(d01["frames"], "t2")
    d02_min = None
    if isinstance(d02, dict):
        d02_min = dict(d02)
        if "frames" in d02:
            d02_min["frames"] = _slim_frames_meta(d02["frames"], "t2")

    boot_min = {
        "schema": "sfwx.boot-min/v1",
        "latest": boot["latest"],
        "d01": d01_min,
        **({"d02": d02_min} if d02_min is not None else {}),
        "points": {
            "schema": points_doc.get("schema", "sfwx.points/v2"),
            "sample": points_doc.get("sample", False),
            "points": plaza,
        },
    }
    boot_extra = {
        "schema": "sfwx.boot-extra/v1",
        "cycle": boot["latest"]["cycle"],
        **({"d01_frames": d01["frames"]} if "frames" in d01 else {}),
        **({"d02_frames": d02["frames"]} if isinstance(d02, dict) and "frames" in d02 else {}),
        "points": points_doc,
        "towns": boot.get("towns"),
        "rivers": boot.get("rivers"),
        "verify": boot.get("verify"),
        **({"trails": boot["trails"]} if "trails" in boot else {}),
    }
    return boot_min, boot_extra


def augment_run_dir(
    run_dir: Path,
    static_dir: Path,
    *,
    latest_path: Path | None = None,
    live_boot_out: Path | None = None,
) -> dict:
    """Add frame-indexed sprites, range-readable DEM bins, optional manifest keys, and `boot*.json`."""
    t0 = time.perf_counter()
    d01_path = run_dir / "manifest.json"
    d01 = json.loads(d01_path.read_text())
    f1 = build_frames_bin(run_dir, d01)
    if f1 is not None:
        d01["frames"] = f1
    emit_dem_bins(run_dir, static_dir, d01)
    d01_path.write_text(json.dumps(d01, separators=(",", ":"), ensure_ascii=False))

    d02 = None
    d02_path = run_dir / "nest" / "manifest.json"
    if d02_path.exists():
        d02 = json.loads(d02_path.read_text())
        f2 = build_frames_bin(run_dir / "nest", d02)
        if f2 is not None:
            d02["frames"] = f2
        d02_path.write_text(json.dumps(d02, separators=(",", ":"), ensure_ascii=False))

    latest = json.loads(latest_path.read_text()) if (latest_path and latest_path.exists()) else None
    boot = build_boot_doc(run_dir, d01, d02, latest=latest)
    boot_min, boot_extra = build_boot_min_and_extra(boot)
    boot_bytes = json.dumps(boot, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    boot_min_bytes = json.dumps(boot_min, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    boot_extra_bytes = json.dumps(boot_extra, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    (run_dir / "boot.json").write_bytes(boot_bytes)
    (run_dir / "boot-min.json").write_bytes(boot_min_bytes)
    (run_dir / "boot-extra.json").write_bytes(boot_extra_bytes)
    if live_boot_out is not None:
        live_boot_out.write_bytes(boot_bytes)
        live_boot_out.with_name("boot-min.json").write_bytes(boot_min_bytes)
        live_boot_out.with_name("boot-extra.json").write_bytes(boot_extra_bytes)
    dt_s = time.perf_counter() - t0
    stats = {
        "seconds": round(dt_s, 3),
        "d01_frames_bytes": (run_dir / "frames.bin").stat().st_size if (run_dir / "frames.bin").exists() else 0,
        "d02_frames_bytes": (run_dir / "nest" / "frames.bin").stat().st_size if (run_dir / "nest" / "frames.bin").exists() else 0,
        "dem_crest_bin_bytes": (run_dir / "dem_crest.bin").stat().st_size if (run_dir / "dem_crest.bin").exists() else 0,
        "dem_region_bin_bytes": (run_dir / "dem_region.bin").stat().st_size if (run_dir / "dem_region.bin").exists() else 0,
        "boot_json_bytes": len(boot_bytes),
        "boot_min_json_bytes": len(boot_min_bytes),
        "boot_extra_json_bytes": len(boot_extra_bytes),
    }
    print(f"Augmented run {run_dir} in {dt_s:.2f}s: {stats}")
    return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--d01-sfc", type=Path)
    ap.add_argument("--d01-static", type=Path)
    ap.add_argument("--d02-sfc", type=Path)
    ap.add_argument("--d02-static", type=Path)
    ap.add_argument("--d02-subsample", type=int, default=0,
                    help="Subsample factor for d02 (0 = auto-match hourly d01 cadence, 1 = keep native, 4 = 15-min -> hourly)")
    ap.add_argument("--hrrr", type=Path)
    ap.add_argument("--static-dir", type=Path, default=STATIC_DEFAULT)
    ap.add_argument("--trails", type=Path, default=ROOT / "config" / "sf_trails.geojson",
                    help="Optional curated GeoJSON trail catalog to emit per-trail forecasts (`trails.json`)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--augment-run", type=Path,
                    help="Offline mode: add additive frames.bin, dem_*.bin, and boot.json to an existing run directory")
    ap.add_argument("--latest-json", type=Path, help="Optional latest.json to embed in boot.json during --augment-run")
    ap.add_argument("--live-boot-out", type=Path, help="Optional path to also write top-level live/boot.json")
    ap.add_argument("--base-url", default="https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof")
    ap.add_argument("--note", default="WOOF-ArWen research forecast, not an official NWS product")
    ap.add_argument("--provenance", type=Path, help="Optional provenance.json path carrying snow_start receipts")
    ap.add_argument("--snow-start", help="Optional JSON string or JSON file path with per-domain snow_analysis receipts")
    ap.add_argument("--t2-cal-state", default="auto",
                    help="Pure-WOOF T2 cold-pool calibration state: 'auto' (live->seed), 'off', or local JSON path")
    ap.add_argument("--fallback", action="store_true")
    args = ap.parse_args()

    def _load_snow_start() -> dict:
        if args.snow_start:
            raw = args.snow_start.strip()
            if raw.startswith("{"):
                return json.loads(raw)
            p = Path(raw)
            if p.is_file():
                return json.loads(p.read_text())
        prov_path = args.provenance
        if prov_path is None and args.d01_sfc is not None:
            cand = args.d01_sfc.parent / "provenance.json"
            if cand.is_file():
                prov_path = cand
        if prov_path is not None and prov_path.is_file():
            try:
                data = json.loads(prov_path.read_text())
                if isinstance(data.get("snow_start"), dict):
                    return data["snow_start"]
            except Exception:
                pass
        return {}

    def _public_snow_receipt(rec: dict | None) -> dict | None:
        if not isinstance(rec, dict) or not rec:
            return None
        return {k: v for k, v in rec.items() if k != "file"}

    snow_start_all = _load_snow_start() if args.d01_sfc is not None else {}
    snow_d1 = _public_snow_receipt(
        snow_start_all.get("d01") if isinstance(snow_start_all.get("d01"), dict)
        else (snow_start_all if "analysis" in snow_start_all else None)
    )
    snow_d2 = _public_snow_receipt(snow_start_all.get("d02"))

    if args.augment_run is not None:
        augment_run_dir(
            args.augment_run,
            args.static_dir,
            latest_path=args.latest_json,
            live_boot_out=args.live_boot_out,
        )
        return
    if not args.d01_sfc or not args.out:
        ap.error("--d01-sfc and --out are required unless --augment-run is set")

    d1 = load_domain(args.d01_sfc, args.d01_static, subsample=1)
    d2_sub = args.d02_subsample
    if args.d02_sfc and d2_sub <= 0:
        with np.load(args.d02_sfc, allow_pickle=False) as w2_peek:
            n2 = len(w2_peek["files"])
        d2_sub = max(1, int(round((n2 - 1) / max(1, d1["nt"] - 1)))) if n2 > d1["nt"] else 1
    d2 = load_domain(args.d02_sfc, args.d02_static, subsample=d2_sub) if args.d02_sfc else None

    # Optional pure-WOOF (0% NBM) Days 1-2 T2 cold-pool self-calibration (non-fatal fallback to raw T2)
    t2_cal_d1 = None
    t2_cal_d2 = None
    if str(args.t2_cal_state).strip().lower() not in ("off", "none", "false", "0"):
        try:
            import woof_t2_calibrate as t2c

            raw_ptag = t2c.DEFAULT_RAW_PHYSICS_TAG
            prov_p = args.provenance
            if prov_p is None and args.d01_sfc is not None:
                cand_p = args.d01_sfc.parent / "provenance.json"
                if cand_p.is_file():
                    prov_p = cand_p
            if prov_p is not None and prov_p.is_file():
                try:
                    from verify_rolling import derive_physics_tag
                    raw_ptag = t2c.strip_cal_suffix(derive_physics_tag(json.loads(prov_p.read_text()))[0])
                except Exception:
                    pass
            st_path = None if str(args.t2_cal_state).strip().lower() == "auto" else Path(args.t2_cal_state)
            betas, cal_meta = t2c.fetch_causal_betas(
                as_of_utc=d1["init"],
                raw_physics_tag=raw_ptag,
                state_path=st_path,
            )
            t2_cal_d1 = _apply_pure_woof_t2_cal(d1, dx_km=1.0, betas=betas, meta=cal_meta)
            if d2 is not None:
                t2_cal_d2 = _apply_pure_woof_t2_cal(d2, dx_km=1.0 / 3.0, betas=betas, meta=cal_meta)
            if t2_cal_d1 is not None:
                print(
                    f"Applied pure-WOOF T2 calibration ({t2_cal_d1['tag']}, src={t2_cal_d1['source']}, "
                    f"last_train={t2_cal_d1['last_train_cycle']}): "
                    f"d01 mean={t2_cal_d1['mean_delta_f']:+.2f}F [{t2_cal_d1['min_delta_f']:+.1f}..{t2_cal_d1['max_delta_f']:+.1f}]"
                    + (f", d02 mean={t2_cal_d2['mean_delta_f']:+.2f}F [{t2_cal_d2['min_delta_f']:+.1f}..{t2_cal_d2['max_delta_f']:+.1f}]" if t2_cal_d2 else ""),
                    flush=True,
                )
        except Exception as exc:
            print(f"WARNING: pure-WOOF T2 calibration failed (falling back to raw WOOF T2): {exc}", file=sys.stderr, flush=True)
            t2_cal_d1 = None
            t2_cal_d2 = None

    hrrr = None
    hmeta = {}
    if args.hrrr and args.hrrr.exists():
        H = np.load(args.hrrr, allow_pickle=False)
        hmeta = json.loads(str(H["meta"])) if "meta" in H else {}
        hrrr = {
            "lat": H["lat"], "lon": H["lon"], "hgt": H["hgt"],
            "t2f": (H["t2"] - 273.15) * 1.8 + 32.0,
            "wmax": H["wmax"] * MPH,
            "snow_in": H["asnow"] * 39.3701,
        }

    # Auto-clamp d01 lattice inside model grid footprint (handles both 50 km buffer & sf_1km_box)
    lat0 = max(35.31, float(d1["xlat"].max(axis=1).min()) + 0.02)
    lat1 = min(36.39, float(d1["xlat"].min(axis=1).max()) - 0.02)
    lon0 = max(-107.00, float(d1["xlon"].max(axis=0).min()) + 0.02)
    lon1 = min(-105.07, float(d1["xlon"].min(axis=0).max()) - 0.02)
    nx1 = max(80, int(round((lon1 - lon0) * np.cos(np.radians(0.5 * (lat0 + lat1))) * 111.0)))
    ny1 = max(80, int(round((lat1 - lat0) * 111.0)))
    meta_f1, grid1, point_meta1 = emit_grid_sprites(d1, (lat0, lat1, lon0, lon1), nx1, ny1, args.out, hrrr)
    grid1["dx_km"] = 1.0

    nest_block = None
    if d2 is not None:
        nlat0, nlat1, nlon0, nlon1 = 35.49, 35.94, -106.13, -105.65
        nx2, ny2 = 132, 150  # ~333 m regular lat/lon lattice strictly inside d02
        meta_f2, grid2, point_meta2 = emit_grid_sprites(d2, (nlat0, nlat1, nlon0, nlon1), nx2, ny2, args.out / "nest", hrrr)
        grid2["dx_km"] = 0.333
        nest_manifest = {
            "schema": "sfwx.nest/v1",
            "init": d2["init"].strftime("%Y-%m-%dT%H:%M:%SZ"),
            "frame_hours": list(range(d2["nt"])),
            "grid": grid2,
            "elev": {"file": "elev.png", "units": "ft", "offset": 4000.0, "scale": 40.0, "missing": 255},
            "fields": meta_f2,
            "point": point_meta2,
            **({"snow_start": snow_d2} if snow_d2 is not None else {}),
            **({"t2_calibration": t2_cal_d2} if t2_cal_d2 is not None else {}),
        }
        (args.out / "nest" / "manifest.json").write_text(json.dumps(nest_manifest, indent=1, ensure_ascii=False))
        nest_block = {"manifest": "nest/manifest.json", "dx_km": 0.333, "bbox": [nlon0, nlat0, nlon1, nlat1], "nx": nx2, "ny": ny2}

    # Named points: prefer 333 m d02 if strictly inside d02 hull, else d01!
    pts = []
    if (args.static_dir / "points.json").exists():
        P0 = json.loads((args.static_dir / "points.json").read_text())["points"]
        plat = np.array([p["lat"] for p in P0])
        plon = np.array([p["lon"] for p in P0])
        wp1 = build_weights(d1["xlat"], d1["xlon"], plat, plon)
        wp2 = build_weights(d2["xlat"], d2["xlon"], plat, plon) if d2 is not None else None
        hp = build_weights(hrrr["lat"], hrrr["lon"], plat, plon) if hrrr is not None else None
        z1 = apply_weights(wp1, d1["hgt"])
        z2 = apply_weights(wp2, d2["hgt"]) if wp2 is not None else np.full(len(P0), np.nan)
        zh = apply_weights(hp, hrrr["hgt"]) if hp is not None else np.full(len(P0), np.nan)
        r1 = lambda x: None if not np.isfinite(x) else round(float(x), 1)
        r2 = lambda x: None if not np.isfinite(x) else round(float(x), 2)
        for i, p in enumerate(P0):
            use_d2 = d2 is not None and np.isfinite(z2[i])
            src_dom, wp, zm = (d2, wp2, z2[i]) if use_d2 else (d1, wp1, z1[i])
            if not np.isfinite(zm):
                continue
            zt = p["elev_ft"] / FT
            S = {k: [] for k in ["t", "td", "rh", "wspd", "gust", "wdir", "sky", "snow_hr", "snow_acc", "snow_depth",
                                 "precip_acc", "snowlvl", "wchill", "wx", "hrrr_t", "hrrr_gust", "hrrr_snow_acc"]}
            prev_sn = prev_pr = 0.0
            for t in range(src_dom["nt"]):
                tt = float(apply_weights(wp, src_dom["t2f"][t])[i]) - LAPSE_F_PER_M * (zt - zm)
                td = min(tdew_f(float(apply_weights(wp, src_dom["e"][t])[i])), tt)
                ue = float(apply_weights(wp, src_dom["ue"][t])[i])
                ve = float(apply_weights(wp, src_dom["ve"][t])[i])
                sp = float(np.hypot(ue, ve) * MPH)
                sn = float(apply_weights(wp, src_dom["snow_in"][t])[i])
                pr = float(apply_weights(wp, src_dom["prec_in"][t])[i])
                sh, ph = max(0.0, sn - prev_sn), max(0.0, pr - prev_pr)
                prev_sn, prev_pr = sn, pr
                S["t"].append(r1(tt))
                S["td"].append(r1(td))
                S["rh"].append(int(round(float(np.clip(rh_from_f(tt, td), 0, 100)))))
                S["wspd"].append(r1(sp))
                S["gust"].append(r1(apply_weights(wp, src_dom["wmax"][t])[i]) if t else None)
                S["wdir"].append(int(round(float(np.degrees(np.arctan2(-ue, -ve)) % 360.0))))
                if src_dom.get("sky") is not None:
                    sky_v = float(apply_weights(wp, src_dom["sky"][t])[i])
                    S["sky"].append(r2(float(np.clip(sky_v, 0.0, 1.0))) if np.isfinite(sky_v) else None)
                else:
                    S["sky"].append(None)
                if src_dom.get("snowlvl_ft") is not None:
                    sl_v = float(apply_weights(wp, src_dom["snowlvl_ft"][t])[i])
                    S["snowlvl"].append(int(round(sl_v)) if np.isfinite(sl_v) else None)
                else:
                    S["snowlvl"].append(None)
                S["snow_hr"].append(r2(sh))
                S["snow_acc"].append(r1(sn))
                S["snow_depth"].append(r1(apply_weights(wp, src_dom["snowh_in"][t])[i]))
                S["precip_acc"].append(r2(pr))
                S["wchill"].append(r1(float(wind_chill_f(np.array(tt), np.array(sp)))))
                S["wx"].append("SN" if (sh >= 0.05 or (ph >= 0.01 and (sh >= 0.02 or tt <= 32.0))) else ("RA" if ph >= 0.01 else "--"))
                if hrrr is not None and t < hrrr["t2f"].shape[0] and np.isfinite(zh[i]):
                    S["hrrr_t"].append(r1(float(apply_weights(hp, hrrr["t2f"][t])[i]) - LAPSE_F_PER_M * (zt - zh[i])))
                    S["hrrr_gust"].append(r1(apply_weights(hp, hrrr["wmax"][t])[i]) if t else None)
                    S["hrrr_snow_acc"].append(r1(apply_weights(hp, hrrr["snow_in"][t])[i]))
                else:
                    S["hrrr_t"].append(None)
                    S["hrrr_gust"].append(None)
                    S["hrrr_snow_acc"].append(None)
            q = {k: p[k] for k in ["id", "name", "short", "kind", "lat", "lon", "elev_ft"]}
            q["grid"] = "d02_333m" if use_d2 else "d01_1km"
            q["model_ground_ft"] = int(round(zm * FT))
            q["hrrr_ground_ft"] = int(round(zh[i] * FT)) if np.isfinite(zh[i]) else None
            q["series"] = S
            pts.append(q)

    for fn in ("places.json", "rivers.json", "towns.json", "dem_region.png", "dem_crest.png"):
        src_f = args.static_dir / fn
        if src_f.exists():
            shutil.copy2(src_f, args.out / fn)

    # Curated trail forecasts (trailhead + high point lapse-adjusted, condition heuristic, best window)
    trails_out = []
    if args.trails and args.trails.exists():
        tfc = json.loads(args.trails.read_text())
        feats = tfc.get("features", [])
        if feats:
            th_lat = np.array([f["properties"]["trailhead"]["lat"] for f in feats])
            th_lon = np.array([f["properties"]["trailhead"]["lon"] for f in feats])
            hi_lat = np.array([f["properties"]["high_point"]["lat"] for f in feats])
            hi_lon = np.array([f["properties"]["high_point"]["lon"] for f in feats])
            wth1 = build_weights(d1["xlat"], d1["xlon"], th_lat, th_lon)
            whi1 = build_weights(d1["xlat"], d1["xlon"], hi_lat, hi_lon)
            wth2 = build_weights(d2["xlat"], d2["xlon"], th_lat, th_lon) if d2 is not None else None
            whi2 = build_weights(d2["xlat"], d2["xlon"], hi_lat, hi_lon) if d2 is not None else None
            zth1, zhi1 = apply_weights(wth1, d1["hgt"]), apply_weights(whi1, d1["hgt"])
            zth2 = apply_weights(wth2, d2["hgt"]) if wth2 is not None else np.full(len(feats), np.nan)
            zhi2 = apply_weights(whi2, d2["hgt"]) if whi2 is not None else np.full(len(feats), np.nan)
            r1 = lambda x: None if not np.isfinite(x) else round(float(x), 1)
            r2 = lambda x: None if not np.isfinite(x) else round(float(x), 2)

            for i, feat in enumerate(feats):
                p = feat["properties"]
                use_d2 = d2 is not None and np.isfinite(zth2[i]) and np.isfinite(zhi2[i])
                dom = d2 if use_d2 else d1
                w_th, z_th = (wth2, zth2[i]) if use_d2 else (wth1, zth1[i])
                w_hi, z_hi = (whi2, zhi2[i]) if use_d2 else (whi1, zhi1[i])
                if not (np.isfinite(z_th) and np.isfinite(z_hi)):
                    continue
                zt_th = p["trailhead"]["elev_ft"] / FT
                zt_hi = p["high_point"]["elev_ft"] / FT
                S = {k: [] for k in ("th_t", "hi_t", "hi_wchill", "hi_wspd", "hi_gust",
                                     "hi_precip_hr", "hi_snow_acc", "hi_snow_depth", "hi_rh")}
                prev_pr = 0.0
                for t in range(dom["nt"]):
                    t_th = float(apply_weights(w_th, dom["t2f"][t])[i]) - LAPSE_F_PER_M * (zt_th - z_th)
                    t_hi = float(apply_weights(w_hi, dom["t2f"][t])[i]) - LAPSE_F_PER_M * (zt_hi - z_hi)
                    ue = float(apply_weights(w_hi, dom["ue"][t])[i])
                    ve = float(apply_weights(w_hi, dom["ve"][t])[i])
                    sp = float(np.hypot(ue, ve) * MPH)
                    gs = float(apply_weights(w_hi, dom["wmax"][t])[i]) if t else np.nan
                    pr = float(apply_weights(w_hi, dom["prec_in"][t])[i])
                    sn = float(apply_weights(w_hi, dom["snow_in"][t])[i])
                    sd = float(apply_weights(w_hi, dom["snowh_in"][t])[i])
                    rh = float(apply_weights(w_hi, dom["rh"][t])[i])
                    S["th_t"].append(r1(t_th))
                    S["hi_t"].append(r1(t_hi))
                    S["hi_wchill"].append(r1(float(wind_chill_f(np.array(t_hi), np.array(sp)))))
                    S["hi_wspd"].append(r1(sp))
                    S["hi_gust"].append(r1(gs))
                    S["hi_precip_hr"].append(r2(max(0.0, pr - prev_pr)))
                    S["hi_snow_acc"].append(r2(sn))
                    S["hi_snow_depth"].append(r1(sd))
                    S["hi_rh"].append(int(round(float(np.clip(rh, 0, 100)))))
                    prev_pr = pr

                th_vals = [x for x in S["th_t"] if x is not None]
                hi_vals = [x for x in S["hi_t"] if x is not None]
                w_vals = [x for x in S["hi_wspd"] if x is not None]
                g_vals = [x for x in S["hi_gust"] if x is not None]
                sd_max = max((x for x in S["hi_snow_depth"] if x is not None), default=0.0)
                sn_tot = max((x for x in S["hi_snow_acc"] if x is not None), default=0.0)
                pr_tot = round(sum(x for x in S["hi_precip_hr"] if x is not None), 2)
                w_max = max(w_vals, default=0.0)
                g_max = max(g_vals, default=w_max)
                t_min_th, t_max_th = (min(th_vals), max(th_vals)) if th_vals else (None, None)
                t_min_hi, t_max_hi = (min(hi_vals), max(hi_vals)) if hi_vals else (None, None)

                # Santa Fe trail condition heuristic (snowpack / freeze-thaw mud / wet / windy / dry)
                freeze_thaw = (t_min_th is not None and t_max_th is not None and t_min_th <= 31.0 and t_max_th >= 37.0)
                shady = p.get("dominant_aspect") in ("N", "NE", "NW")
                if sd_max >= 3.0 or sn_tot >= 2.0:
                    cond, note = "snow-packed", f"{max(sd_max, sn_tot):.1f} in snow at high point"
                elif freeze_thaw and (pr_tot >= 0.08 or sd_max >= 0.4 or (shady and sd_max >= 0.2)):
                    cond, note = "freeze-thaw-mud", "Freeze-thaw mud risk: below freezing overnight, afternoon thaw with moisture"
                elif pr_tot >= 0.15:
                    cond, note = "wet", f"{pr_tot:.2f} in moisture forecast"
                elif g_max >= 32.0 or w_max >= 24.0:
                    cond, note = "windy-ridge", f"Exposed gusts to {g_max:.0f} mph at high point"
                else:
                    cond, note = "dry", "Dry · favorable trail conditions"

                # Best 3-hour window (lowest discomfort: dry + calm + near 55°F, within first 36 h)
                best_h = [0, min(3, dom["nt"] - 1)]
                if dom["nt"] >= 4:
                    best_score = 1e9
                    lim = min(dom["nt"] - 3, 34)
                    for h0 in range(0, max(1, lim)):
                        sl_t = [x for x in S["th_t"][h0:h0 + 3] if x is not None]
                        sl_w = [x for x in S["hi_wspd"][h0:h0 + 3] if x is not None]
                        sl_p = sum(x for x in S["hi_precip_hr"][h0:h0 + 3] if x is not None)
                        if not sl_t:
                            continue
                        sc = abs(np.mean(sl_t) - 55.0) + 1.5 * (np.mean(sl_w) if sl_w else 0.0) + 250.0 * sl_p
                        if sc < best_score:
                            best_score = sc
                            best_h = [h0, h0 + 3]

                trails_out.append({
                    "id": p["id"],
                    "name": p["name"],
                    "area": p["area"],
                    "activities": p["activities"],
                    "distance_mi": p["distance_mi"],
                    "elev_span_ft": p["elev_span_ft"],
                    "dominant_aspect": p["dominant_aspect"],
                    "grid": "d02_333m" if use_d2 else "d01_1km",
                    "trailhead": {**p["trailhead"], "model_ground_ft": int(round(z_th * FT))},
                    "high_point": {**p["high_point"], "model_ground_ft": int(round(z_hi * FT))},
                    "summary": {
                        "condition": cond,
                        "condition_note": note,
                        "th_temp_range_f": [t_min_th, t_max_th],
                        "hi_temp_range_f": [t_min_hi, t_max_hi],
                        "max_wind_mph": round(w_max, 1),
                        "max_gust_mph": round(g_max, 1),
                        "precip_total_in": pr_tot,
                        "snow_new_in": round(sn_tot, 1),
                        "snow_depth_hi_in": round(sd_max, 1),
                        "best_window_hours": best_h,
                    },
                    "series": S,
                })
            shutil.copy2(args.trails, args.out / "trails.geojson")
            (args.out / "trails.json").write_text(
                json.dumps({"schema": "sfwx.trails/v1", "init": d1["init"].strftime("%Y-%m-%dT%H:%M:%SZ"), "trails": trails_out}, separators=(",", ":"))
            )

    not_avail = {}
    if "snowlvl" not in meta_f1:
        not_avail["snowlvl"] = "Snow level needs 3-D upper-air fields not retained in the slim surface extract."
    if "sky" not in meta_f1:
        not_avail["sky"] = "Cloud cover is not retained in the slim surface extract."
    if hrrr is None:
        not_avail["dt2"] = "Same-cycle HRRR baseline not attached to this bundle."
        not_avail["dsnow"] = "Same-cycle HRRR baseline not attached to this bundle."

    m0 = json.loads((args.static_dir / "manifest.json").read_text()) if (args.static_dir / "manifest.json").exists() else {}
    manifest = {
        "schema": "sfwx.manifest/v2",
        "sample": False,
        "fallback": args.fallback,
        "note": args.note,
        "model": "WOOF-ArWen 1 km + 333 m nest" if d2 is not None else "WOOF-ArWen 1 km",
        "driver": f"HRRR {d1['init']:%H}Z",
        "init": d1["init"].strftime("%Y-%m-%dT%H:%M:%SZ"),
        "generated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "data_base_url": args.base_url.rstrip("/"),
        "icechunk_url": f"{args.base_url.rstrip('/')}/store.icechunk",
        "tz": {"name": "MST", "offset_hours": -7},
        "frame_hours": list(range(d1["nt"])),
        "series_hours": list(range(d1["nt"])),
        "default_frame": 0,
        "grid": grid1,
        "nest": nest_block,
        "elev": {"file": "elev.png", "units": "ft", "offset": 4000.0, "scale": 40.0, "missing": 255},
        "fields": meta_f1,
        "point": point_meta1,
        "not_available": not_avail,
        "source": {"d01_frames": [d1["files"][0], d1["files"][-1]], "hrrr": hmeta.get("source")},
        "points": "points.json", "places": "places.json", "dem": m0.get("dem"),
        "rivers": "rivers.json", "towns": "towns.json", "verify": "verify.json",
        **({"snow_start": snow_d1} if snow_d1 is not None else {}),
        **({"t2_calibration": t2_cal_d1} if t2_cal_d1 is not None else {}),
        **({"trails": "trails.json", "trails_geojson": "trails.geojson"} if trails_out else {}),
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=1, ensure_ascii=False))
    (args.out / "points.json").write_text(json.dumps({"schema": "sfwx.points/v2", "sample": False, "points": pts}, separators=(",", ":")))
    if not (args.out / "verify.json").exists():
        (args.out / "verify.json").write_text(json.dumps({"schema": "sfwx.verify/v1", "sample": False, "rows": []}, indent=1))
    try:
        augment_run_dir(args.out, args.static_dir)
    except Exception as e:
        print(f"WARNING: augment_run_dir failed (continuing with base bundle): {e}", file=sys.stderr, flush=True)
    total_bytes = sum(f.stat().st_size for f in args.out.rglob("*") if f.is_file())
    print(f"Built v2 site bundle at {args.out}: init={d1['init']:%Y-%m-%dT%HZ}, d01={nx1}x{ny1} ({d1['nt']} frames), d02={'yes' if d2 else 'no'}, pts={len(pts)}, {total_bytes/1e6:.2f} MB")


if __name__ == "__main__":
    main()
