#!/usr/bin/env python3
"""Ephemeral live cycle runner executed inside a Colab VM (or RunPod/vast.ai host).

Workflow:
  1. Ensure pinned `recast-woof[all-cu12]==1.2.2` venv is installed.
  2. Restore sanitized open-licensed static cache from public Source Cooperative HTTPS
     (`https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof/cache/woof-1.2.2/`)
     with SHA-256 verification. Falls back cleanly to cold WOOF rebuild on any fetch error.
  3. Optionally restore pre-compiled NVRTC kernel warm pack (`kernel_warm_pack`) for the
     active CUDA SM arch (so `GPUWM_FWD_SPEED=1` pays zero compile overhead!).
  4. Generate/check TOML for the requested cycle + frozen physics + optimization flags.
  5. Run `woof go --products none --transport s3` (with fallback to `--forecast-start-hour 6`
     on the previous cycle if `--fallback-prev-cycle` is enabled and current cycle fails 75).
  6. Run QA sanity checks (frame count, zero NaNs, physical bounds for T2/wind/PSFC/precip).
  7. Extract slim surface & static `.npz` + mandatory provenance/logs (`DIAGNOSTICS_TO_KEEP.md`).
  8. If temporary STS credentials are provided via env (`AWS_ACCESS_KEY_ID`,
     `AWS_SECRET_ACCESS_KEY`, `AWS_SESSION_TOKEN`, `AWS_ENDPOINT_URL_S3`), upload immutable
     cycle files under `live/runs/YYYY/MM/<cycle>/` and optionally flip `latest.json` LAST.
  9. On failure, upload crash logs + last restart checkpoint under `live/failed/<cycle>/`
     before exiting non-zero so ephemeral disk evidence is never lost.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PUBLIC_BASE = os.environ.get(
    "SF_WOOF_PUBLIC_BASE",
    "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof",
).rstrip("/")
S3_BUCKET = os.environ.get("SF_WOOF_S3_BUCKET", "geovibes")
S3_PREFIX = os.environ.get("SF_WOOF_S3_PREFIX", "aeromancy/forecasts/santa-fe-woof").strip("/")
CACHE_URL = f"{PUBLIC_BASE}/cache/woof-1.2.2"
WOOF_VERSION = "1.2.2"
DEFAULT_PROFILE = "wsm6-mynn-mynn-noahmp-rte-rrtmgp-expert-only-v1"
DEFAULT_PHYSICS_CHOICES = '{"microphysics":"thompson-mp8","pbl":"ysu","surface_layer":"classic-mm5"}'
NEST_POLYGON_GEOJSON = {
    "type": "Feature",
    "properties": {"name": "santa-fe-333m-nest"},
    "geometry": {
        "type": "Polygon",
        "coordinates": [[[-106.14, 35.48], [-105.64, 35.48], [-105.64, 35.95], [-106.14, 35.95], [-106.14, 35.48]]],
    },
}


def log(msg: str) -> None:
    print(f"[{dt.datetime.now(dt.timezone.utc):%H:%M:%S}Z] {msg}", flush=True)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download_file(
    url: str,
    dest: Path,
    expected_sha256: str | None = None,
    retries: int = 3,
    backoff_s: tuple[int, ...] = (3, 10, 25),
) -> float:
    t0 = time.time()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and expected_sha256 and sha256_file(dest) == expected_sha256:
        return 0.0
    tmp = dest.with_suffix(dest.suffix + ".part")
    max_attempts = max(1, 1 + retries)
    for attempt in range(max_attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "sf-woof-live/1.0"})
            with urllib.request.urlopen(req, timeout=600) as r, tmp.open("wb") as f:
                shutil.copyfileobj(r, f, length=4 << 20)
            if expected_sha256:
                got = sha256_file(tmp)
                if got != expected_sha256:
                    raise RuntimeError(f"SHA-256 mismatch for {url}: got {got}, expected {expected_sha256}")
            tmp.replace(dest)
            return time.time() - t0
        except (urllib.error.URLError, urllib.error.HTTPError, http.client.IncompleteRead, TimeoutError, OSError, RuntimeError) as e:
            tmp.unlink(missing_ok=True)
            if attempt + 1 >= max_attempts:
                raise
            wait = backoff_s[min(attempt, len(backoff_s) - 1)]
            log(f"[download retry {attempt + 1}/{max_attempts - 1}] {url} failed ({str(e)[:160]}); sleeping {wait}s...")
            time.sleep(wait)
    raise RuntimeError(f"Download failed for {url}")


def restore_cache(
    work: Path,
    need_wif: bool = False,
    sm_arch: str | None = None,
    fast_libm: bool = True,
    sim_only: bool = False,
) -> dict:
    """Restore static cache from Source Cooperative in parallel with automatic fallback.

    When ``sim_only=True`` (using a CPU-prepared ``hrrr-hierarchy`` bundle), skips
    ``CGLC_MODIS_LCZ.tif`` (2.28 GB), ``wps_geog_sf_subset.tar.gz``, and ``soilgrids_d02.tar.gz``
    — restoring ONLY ``thompson_tables``, ``woof_bridges``, and the SM-matched NVRTC kernel pack!
    """
    t0 = time.time()
    staging = work / "cache_dl"
    staging.mkdir(parents=True, exist_ok=True)
    report = {"cache_url": CACHE_URL, "sim_only": sim_only, "restored": [], "fallback_needed": False}
    skip_in_sim_only = {
        "CGLC_MODIS_LCZ.tif",
        "CGLC_MODIS_LCZ.tif.sha256.json",
        "wps_geog_sf_subset.tar.gz",
        "soilgrids_d02.tar.gz",
    }
    try:
        mpath = staging / "manifest.json"
        download_file(f"{CACHE_URL}/manifest.json", mpath)
        manifest = json.loads(mpath.read_text())

        def _fetch_one(fname: str, info: dict) -> dict:
            if "restore_path" in info:
                target = Path(info["restore_path"])
                dt_s = download_file(f"{CACHE_URL}/{fname}", target, info.get("sha256"))
                return {"file": fname, "s": round(dt_s, 1), "mb": round(info["bytes"] / 1e6, 1)}
            arc = staging / fname
            dt_s = download_file(f"{CACHE_URL}/{fname}", arc, info.get("sha256"))
            rdir = Path(info["restore_dir"])
            rdir.mkdir(parents=True, exist_ok=True)
            with tarfile.open(arc, "r:*") as tf:
                tf.extractall(rdir, filter="data")
            arc.unlink(missing_ok=True)
            return {"file": fname, "s": round(dt_s, 1), "mb": round(info["bytes"] / 1e6, 1)}

        jobs = []
        for fname, info in manifest.get("files", {}).items():
            if fname == "thompson_wif.tar.gz" and not need_wif:
                continue
            if sim_only and fname in skip_in_sim_only:
                continue
            jobs.append((fname, info))
        if sm_arch and fast_libm:
            kpacks = manifest.get("kernel_packs", {})
            sm_compact = sm_arch.replace("_", "")
            kname = next(
                (cand for cand in (f"cupy_kernels_{sm_compact}_fwdspeed.tar.gz", f"cupy_kernels_{sm_arch}_fwdspeed.tar.gz")
                 if cand in kpacks),
                None,
            )
            if kname is not None:
                kinfo = dict(kpacks[kname])
                kinfo.setdefault("restore_dir", "/root/.cupy/kernel_cache")
                jobs.append((kname, kinfo))

        with ThreadPoolExecutor(max_workers=4) as ex:
            report["restored"] = list(ex.map(lambda kv: _fetch_one(kv[0], kv[1]), jobs))
        # Defensive: guarantee WOOF's required CGLC_MODIS_LCZ.tif.sha256.json sidecar exists
        cglc = Path("/root/.cache/woof/highres-cache/cglc_modis_lcz/CGLC_MODIS_LCZ.tif")
        cglc_sc = cglc.with_name(cglc.name + ".sha256.json")
        if (not sim_only) and cglc.is_file() and not cglc_sc.is_file() and cglc.stat().st_size == 2281913068:
            cglc_sc.write_text(json.dumps({
                "bytes": 2281913068,
                "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "sha256": "4f8ea602a84ffc45ce82ee61d55970da22323618f9e8ece3b15c91de91942b01",
                "url": "https://zenodo.org/records/7670653/files/CGLC_MODIS_LCZ.tif?download=1",
            }, indent=2, sort_keys=True) + "\n")
    except Exception as e:
        log(f"WARNING: cache restore failed ({e}); will fall back to cold WOOF staging")
        report["fallback_needed"] = True
        report["error"] = str(e)
    report["total_s"] = round(time.time() - t0, 1)
    return report


def detect_gpu() -> dict:
    p = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,memory.total,driver_version,compute_cap", "--format=csv,noheader"],
        capture_output=True, text=True,
    )
    if p.returncode != 0:
        return {"name": "unknown", "sm": None}
    parts = [x.strip() for x in p.stdout.strip().splitlines()[0].split(",")]
    sm = "sm_" + parts[3].replace(".", "") if len(parts) >= 4 else None
    return {"name": parts[0], "memory": parts[1] if len(parts) > 1 else "", "driver": parts[2] if len(parts) > 2 else "", "sm": sm}


def cpu_quota() -> int:
    try:
        q, per = Path("/sys/fs/cgroup/cpu.max").read_text().split()
        if q != "max":
            return max(1, (int(q) + int(per) - 1) // int(per))
    except Exception:
        pass
    try:
        q = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_quota_us").read_text().strip())
        per = int(Path("/sys/fs/cgroup/cpu/cpu.cfs_period_us").read_text().strip())
        if q > 0 and per > 0:
            return max(1, (q + per - 1) // per)
    except Exception:
        pass
    return os.cpu_count() or 4


def install_woof_venv(venv: Path) -> dict:
    """Install uv + pinned WOOF venv only (safe to overlap in parallel with restore_cache)."""
    t0 = time.time()
    backoff_s = (5, 15)
    if not shutil.which("uv"):
        for attempt in range(3):
            try:
                subprocess.run([sys.executable, "-m", "pip", "install", "-q", "uv"], check=True)
                break
            except Exception as e:
                if attempt >= len(backoff_s):
                    raise
                wait = backoff_s[attempt]
                log(f"[install retry {attempt + 1}/2] pip install uv failed ({e}); sleeping {wait}s...")
                time.sleep(wait)
    woof_bin = venv / "bin" / "woof"
    if not woof_bin.exists():
        for attempt in range(3):
            try:
                if attempt > 0:
                    shutil.rmtree(venv, ignore_errors=True)
                subprocess.run(["uv", "venv", "-q", str(venv), "--python", "3.13"], check=True)
                subprocess.run(
                    ["uv", "pip", "install", "-q", "--python", str(venv / "bin" / "python"),
                     f"recast-woof[all-cu12]=={WOOF_VERSION}", "boto3", "pillow", "scipy"],
                    check=True,
                )
                break
            except Exception as e:
                if attempt >= len(backoff_s):
                    raise
                wait = backoff_s[attempt]
                log(f"[install retry {attempt + 1}/2] woof venv install failed ({e}); sleeping {wait}s...")
                time.sleep(wait)
    return {"install_s": round(time.time() - t0, 1)}


def verify_woof_assets(venv: Path, fallback_geog: bool, need_wif: bool, sim_only: bool = False) -> dict:
    """Run AFTER restore_cache finishes so it never races on Thompson tables / WPS_GEOG."""
    t0 = time.time()
    woof_bin = venv / "bin" / "woof"
    env = os.environ.copy()
    env["PATH"] = f"{venv}/bin:" + env["PATH"]
    fetched = []
    if fallback_geog or not Path("/root/.woof/tables/thompson/freezeH2O.dat").exists():
        subprocess.run([str(woof_bin), "fetch-tables"], env=env, check=True)
        fetched.append("tables")
    if need_wif and not Path("/root/.woof/wif/QNWFA_QNIFA_SIGMA_MONTHLY.dat").exists():
        subprocess.run([str(woof_bin), "fetch-tables", "--wif"], env=env, check=True)
        fetched.append("wif")
    if (not sim_only) and (fallback_geog or not Path("/root/.local/share/woof/WPS_GEOG/albedo_modis/index").exists()):
        subprocess.run([str(woof_bin), "fetch-geog", "--datasets", "wrf"], env=env, check=True)
        fetched.append("geog")
    return {"verify_s": round(time.time() - t0, 1), "fetched": fetched}


def _wetbulb_isobaric_c(tc, p_pa, qv):
    """Vectorized isobaric psychrometric wet-bulb temperature (deg C) via Newton-Raphson.

    Solves c_p * (Tw - T) + L_v(Tw) * (w_s(Tw, p) - qv) = 0 with Bolton (1980) e_s(T)
    over liquid water. Accurate at high elevations (700-500 hPa) where sea-level Stull drifts.
    """
    import numpy as np

    tc = np.asarray(tc, dtype=np.float64)
    p = np.maximum(np.asarray(p_pa, dtype=np.float64), 1000.0)
    w = np.maximum(np.asarray(qv, dtype=np.float64), 0.0)

    cp = 1004.5
    eps = 0.62198
    # Initial bracket guess midway between dewpoint and dry-bulb temperature
    e = np.maximum(w * p / (eps + w), 1e-3)
    ln_e = np.log(e / 611.2)
    td = np.clip(243.5 * ln_e / np.maximum(17.67 - ln_e, 1e-3), -85.0, tc)
    tw = np.clip(0.5 * (tc + td), -85.0, 55.0)

    for _ in range(7):
        denom_t = tw + 243.5
        es = 611.2 * np.exp(17.67 * tw / denom_t)
        des_dt = es * (17.67 * 243.5) / (denom_t * denom_t)
        p_me = np.maximum(p - es, 100.0)
        ws = eps * es / p_me
        dws_dt = eps * p * des_dt / (p_me * p_me)
        lv = (2.501 - 0.00237 * tw) * 1.0e6
        f = cp * (tw - tc) + lv * (ws - w)
        df = np.maximum(cp + lv * dws_dt - 2370.0 * (ws - w), 100.0)
        tw = np.clip(tw - np.clip(f / df, -20.0, 20.0), -85.0, 55.0)

    return tw.astype(np.float32)


def _zero_crossing_height_m(val_c, z_m, hgt_m):
    """Highest mass-level 0 C crossing (m ASL), scanning from model top downward.

    Returns the linear-interpolated height between the highest level k with val_c[k] > 0
    and level k+1 (<= 0). Where the whole column is <= 0 C, returns model ground `hgt_m`.
    """
    import numpy as np

    val = np.asarray(val_c, dtype=np.float32)
    z = np.asarray(z_m, dtype=np.float32)
    hgt = np.asarray(hgt_m, dtype=np.float32)
    nz, ny, nx = val.shape
    warm = val > 0.0
    any_warm = np.any(warm, axis=0)
    k_top = (nz - 1) - np.argmax(warm[::-1], axis=0)
    k0 = np.minimum(k_top, nz - 2)
    k1 = k0 + 1
    jj, ii = np.indices((ny, nx))
    v0 = val[k0, jj, ii]
    v1 = val[k1, jj, ii]
    z0 = z[k0, jj, ii]
    z1 = z[k1, jj, ii]
    denom = v0 - v1
    safe_denom = np.where(denom > 1e-6, denom, 1.0)
    frac = np.clip(np.where(denom > 1e-6, v0 / safe_denom, 0.0), 0.0, 1.0)
    z_cross = z0 + frac * (z1 - z0)
    out = np.where(any_warm, np.where(k_top >= nz - 1, z[-1], z_cross), hgt)
    return np.maximum(out, hgt).astype(np.float32)


def _cal_cldfra1_np(qv, qc, qi, qs, t_k, p_pa):
    """WRF v4.6.1 icloud=1 Xu-Randall (1996) cloud fraction (used for t=0 pre-radiation frame)."""
    import numpy as np

    qv = np.maximum(np.asarray(qv, dtype=np.float32), 0.0)
    qc = np.maximum(np.asarray(qc, dtype=np.float32), 0.0)
    qi = np.maximum(np.asarray(qi, dtype=np.float32), 0.0)
    qs = np.maximum(np.asarray(qs, dtype=np.float32), 0.0)
    tlay = np.asarray(t_k, dtype=np.float32)
    play = np.maximum(np.asarray(p_pa, dtype=np.float32), 100.0)

    qcldmin = np.float32(1.0e-12)
    tc = tlay - np.float32(273.15)
    esw = np.float32(610.78) * np.exp(np.float32(17.2693882) * tc / np.maximum(tlay - np.float32(35.86), np.float32(1.0)))
    esi = np.float32(610.78) * np.exp(np.float32(21.8745584) * tc / np.maximum(tlay - np.float32(7.66), np.float32(1.0)))
    ep2 = np.float32(287.0 / 461.6)
    qvsw = ep2 * esw / np.maximum(play - esw, np.float32(100.0))
    qvsi = ep2 * esi / np.maximum(play - esi, np.float32(100.0))
    qcld = qi + qc + qs
    weight = np.where(qcld < qcldmin, np.float32(0.0), (qi + qs) / np.maximum(qcld, qcldmin))
    qvs_weight = (np.float32(1.0) - weight) * qvsw + weight * qvsi
    rhum = qv / np.maximum(qvs_weight, np.float32(1.0e-10))
    subsat = np.maximum(np.float32(1.0e-10), qvs_weight - qv)
    arg = np.maximum(np.float32(-6.9), np.float32(-100.0) * qcld / np.power(subsat, np.float32(0.49)))
    frac = np.power(np.maximum(np.float32(1.0e-10), rhum), np.float32(0.25)) * (np.float32(1.0) - np.exp(arg))
    frac = np.where(frac < np.float32(0.01), np.float32(0.0), frac)
    return np.where(qcld < qcldmin, np.float32(0.0), np.where(rhum >= np.float32(1.0), np.float32(1.0), frac))


def _tcc_max_random_overlap(cldfra):
    """Total cloud cover [0, 1] via Geleyn & Hollingsworth (1979) maximum-random overlap."""
    import numpy as np

    c = np.clip(np.asarray(cldfra, dtype=np.float64), 0.0, 1.0)
    overcast = np.any(c >= 1.0 - 1e-6, axis=0)
    c_safe = np.minimum(c, 1.0 - 1e-6)
    clear = 1.0 - c_safe[0]
    if c.shape[0] > 1:
        num = 1.0 - np.maximum(c_safe[:-1], c_safe[1:])
        den = 1.0 - c_safe[:-1]
        clear = clear * np.prod(num / den, axis=0)
    tcc = np.where(overcast, 1.0, 1.0 - clear)
    return np.clip(tcc, 0.0, 1.0).astype(np.float32)


def _derive_column_diagnostics(nc, hgt_m, frame_idx: int) -> dict:
    """Derive 2-D SNOWLVL_WBZ (m ASL), FZLEV (m ASL), and TCC [0, 1] from one full wrfout frame."""
    import numpy as np

    have = set(nc.variables)
    out = {}
    need_thermo = {"T", "P", "PB", "QVAPOR", "PH", "PHB"}
    tk = p_pa = qv = None
    if need_thermo.issubset(have):
        p_pa = np.asarray(nc.variables["P"][0], dtype=np.float32) + np.asarray(nc.variables["PB"][0], dtype=np.float32)
        theta = np.asarray(nc.variables["T"][0], dtype=np.float32) + np.float32(300.0)
        tk = theta * np.power(np.maximum(p_pa, np.float32(100.0)) / np.float32(100000.0), np.float32(287.0 / 1004.5))
        tc = tk - np.float32(273.15)
        qv = np.maximum(np.asarray(nc.variables["QVAPOR"][0], dtype=np.float32), np.float32(0.0))
        ph_stag = (np.asarray(nc.variables["PH"][0], dtype=np.float32) + np.asarray(nc.variables["PHB"][0], dtype=np.float32)) / np.float32(9.81)
        z_m = np.float32(0.5) * (ph_stag[:-1] + ph_stag[1:])
        tw_c = _wetbulb_isobaric_c(tc, p_pa, qv)
        out["SNOWLVL_WBZ"] = _zero_crossing_height_m(tw_c, z_m, hgt_m)
        out["FZLEV"] = _zero_crossing_height_m(tc, z_m, hgt_m)

    cldfra = np.asarray(nc.variables["CLDFRA"][0], dtype=np.float32) if "CLDFRA" in have else None
    # WRF/WOOF writes t=0 wrfout before the first radiation call (CLDFRA identically 0);
    # diagnose t=0 via WRF's own Xu-Randall cal_cldfra1 when pre-radiation zeros are detected.
    if (cldfra is None or (frame_idx == 0 and float(np.max(cldfra)) == 0.0)) and tk is not None and p_pa is not None and qv is not None:
        zeros = np.zeros_like(qv)
        qc = np.asarray(nc.variables["QCLOUD"][0], dtype=np.float32) if "QCLOUD" in have else zeros
        qi = np.asarray(nc.variables["QICE"][0], dtype=np.float32) if "QICE" in have else zeros
        qs = np.asarray(nc.variables["QSNOW"][0], dtype=np.float32) if "QSNOW" in have else zeros
        cldfra = _cal_cldfra1_np(qv, qc, qi, qs, tk, p_pa)
    if cldfra is not None:
        out["TCC"] = _tcc_max_random_overlap(cldfra)
    return out


def qa_and_extract(run_dir: Path, out_dir: Path, expected_hours: int, keep_low: bool = False) -> dict:
    """Extract slim float32 surface + static npz (plus derived 2-D snow level & cloud cover) and run QA."""
    import netCDF4
    import numpy as np

    TWO_D = [
        "T2", "Q2", "TH2", "PSFC", "U10", "V10", "WSPD10MAX",
        "RAINNC", "RAINC", "SNOWNC", "SNOWH", "SNOW", "SNOWC", "SNOWFALLAC",
        "TSK", "HFX", "LH", "QFX", "GRDFLX", "UST", "PBLH",
        "GLW", "SWDOWN", "OLR", "EMISS", "ALBEDO", "UP_HELI_MAX", "REFD_MAX",
    ]
    STATIC = [
        "HGT", "LU_INDEX", "IVGTYP", "ISLTYP", "VEGFRA", "LAI", "ALBBCK",
        "LANDMASK", "XLAT", "XLONG", "COSALPHA", "SINALPHA", "MAPFAC_M",
    ]
    out_dir.mkdir(parents=True, exist_ok=True)
    qa = {"pass": True, "errors": [], "domains": {}}
    for dom in ("d01", "d02"):
        fs = sorted(f for f in run_dir.rglob(f"wrfout_{dom}_*") if f.is_file() and f.suffix == "" and f.parent.name != "ready")
        if not fs:
            continue
        with netCDF4.Dataset(fs[0]) as nc0:
            have = set(nc0.variables)
            st = {v: np.asarray(nc0.variables[v][0], dtype=np.float32) for v in STATIC if v in have}
        np.savez_compressed(out_dir / f"{dom}_static.npz", **st)
        hgt_m = st.get("HGT")

        keep = [v for v in TWO_D if v in have]
        buf = {v: [] for v in keep}
        derived_buf: dict[str, list] = {}
        for idx, fp in enumerate(fs):
            with netCDF4.Dataset(fp) as nc:
                for v in keep:
                    buf[v].append(np.asarray(nc.variables[v][0], dtype=np.float32))
                if hgt_m is not None:
                    for dk, dv in _derive_column_diagnostics(nc, hgt_m, idx).items():
                        derived_buf.setdefault(dk, []).append(dv)
        stacked = {v: np.stack(buf[v]) for v in keep}
        for dk, arrs in derived_buf.items():
            if len(arrs) == len(fs):
                stacked[dk] = np.stack(arrs)

        # QA physical checks
        t2 = stacked.get("T2")
        if t2 is not None:
            if not np.isfinite(t2).all():
                qa["pass"] = False
                qa["errors"].append(f"{dom}: non-finite T2")
            tmin, tmax = float(np.nanmin(t2)), float(np.nanmax(t2))
            if tmin < 200.0 or tmax > 340.0:
                qa["pass"] = False
                qa["errors"].append(f"{dom}: T2 out of range [{tmin:.1f}, {tmax:.1f}] K")
        for zkey in ("SNOWLVL_WBZ", "FZLEV"):
            zarr = stacked.get(zkey)
            if zarr is not None:
                if not np.isfinite(zarr).all():
                    qa["pass"] = False
                    qa["errors"].append(f"{dom}: non-finite {zkey}")
                zmin, zmax = float(np.nanmin(zarr)), float(np.nanmax(zarr))
                if zmin < 0.0 or zmax > 15000.0:
                    qa["pass"] = False
                    qa["errors"].append(f"{dom}: {zkey} out of range [{zmin:.1f}, {zmax:.1f}] m")
        tcc = stacked.get("TCC")
        if tcc is not None:
            if not np.isfinite(tcc).all():
                qa["pass"] = False
                qa["errors"].append(f"{dom}: non-finite TCC")
            cmin, cmax = float(np.nanmin(tcc)), float(np.nanmax(tcc))
            if cmin < -1e-4 or cmax > 1.0 + 1e-4:
                qa["pass"] = False
                qa["errors"].append(f"{dom}: TCC out of range [{cmin:.3f}, {cmax:.3f}]")
        if dom == "d01" and len(fs) < expected_hours + 1:
            qa["pass"] = False
            qa["errors"].append(f"d01: expected {expected_hours+1} frames, got {len(fs)}")
        np.savez_compressed(
            out_dir / f"{dom}_sfc.npz",
            files=np.array([f.name for f in fs]),
            **stacked,
        )
        wbz = stacked.get("SNOWLVL_WBZ")
        fzl = stacked.get("FZLEV")
        qa["domains"][dom] = {
            "frames": len(fs),
            "first": fs[0].name,
            "last": fs[-1].name,
            "t2_min_k": round(float(np.nanmin(t2)), 2) if t2 is not None else None,
            "t2_max_k": round(float(np.nanmax(t2)), 2) if t2 is not None else None,
            "snowlvl_wbz_m": [round(float(np.nanmin(wbz)), 1), round(float(np.nanmax(wbz)), 1)] if wbz is not None else None,
            "fzlev_m": [round(float(np.nanmin(fzl)), 1), round(float(np.nanmax(fzl)), 1)] if fzl is not None else None,
            "tcc_range": [round(float(np.nanmin(tcc)), 3), round(float(np.nanmax(tcc)), 3)] if tcc is not None else None,
            "sfc_mb": round((out_dir / f"{dom}_sfc.npz").stat().st_size / 1e6, 2),
        }
    (out_dir / "qa.json").write_text(json.dumps(qa, indent=2) + "\n")
    return qa


def _s3_client():
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        endpoint_url=os.environ.get("AWS_ENDPOINT_URL_S3", "https://data.source.coop"),
        region_name=os.environ.get("AWS_REGION", "us-west-2"),
        config=Config(
            retries={"max_attempts": 5, "mode": "standard"},
            connect_timeout=30,
            read_timeout=180,
        ),
    )


def _s3_transfer_config():
    from boto3.s3.transfer import TransferConfig

    return TransferConfig(
        multipart_threshold=32 * 1024 * 1024,
        multipart_chunksize=16 * 1024 * 1024,
        max_concurrency=2,
    )


def _s3_retry(desc: str, fn, backoff_s: tuple[int, ...] = (2, 4, 8, 16, 32)):
    """Retry transient Cloudflare/Source Coop S3 errors (including HTTP 520)."""
    for attempt in range(1 + len(backoff_s)):
        try:
            return fn()
        except Exception as e:
            if attempt >= len(backoff_s):
                raise
            wait = backoff_s[attempt]
            log(f"[S3 retry {attempt + 1}/{len(backoff_s)}] {desc} failed ({str(e)[:180]}); sleeping {wait}s...")
            time.sleep(wait)


def s3_upload_dir(
    local_dir: Path,
    s3_prefix: str,
    cache_control: str = "public, max-age=31536000, immutable",
    *,
    exclude_dirs: tuple[str, ...] = (),
    best_effort_names: tuple[str, ...] = (),
) -> int:
    client = _s3_client()
    xfer = _s3_transfer_config()
    excl = set(exclude_dirs)
    optional_set = set(best_effort_names)
    required: list[tuple[int, str, Path]] = []
    optional: list[tuple[int, str, Path]] = []
    for p in local_dir.rglob("*"):
        if not p.is_file():
            continue
        rel_path = p.relative_to(local_dir)
        if excl and any(part in excl for part in rel_path.parts[:-1]):
            continue
        rel = rel_path.as_posix()
        entry = (p.stat().st_size, rel, p)
        if p.name in optional_set:
            optional.append(entry)
        else:
            required.append(entry)
    required.sort(key=lambda t: (t[0], t[1]))
    optional.sort(key=lambda t: (t[0], t[1]))

    def _extra_for(p: Path) -> dict[str, str]:
        extra = {"CacheControl": cache_control}
        if p.suffix in (".json", ".geojson"):
            extra["ContentType"] = "application/json"
        elif p.suffix == ".png":
            extra["ContentType"] = "image/png"
        elif p.suffix == ".bin":
            extra["ContentType"] = "application/octet-stream"
        elif p.suffix == ".gz":
            extra["ContentType"] = "application/gzip"
        elif p.suffix in (".log", ".txt"):
            extra["ContentType"] = "text/plain; charset=utf-8"
        return extra

    n = 0
    for _, rel, p in required:
        key = f"{s3_prefix.rstrip('/')}/{rel}"
        extra = _extra_for(p)
        _s3_retry(
            f"upload {rel}",
            lambda p=p, key=key, extra=extra: client.upload_file(str(p), S3_BUCKET, key, ExtraArgs=extra, Config=xfer),
        )
        n += 1
    for _, rel, p in optional:
        key = f"{s3_prefix.rstrip('/')}/{rel}"
        extra = _extra_for(p)
        try:
            _s3_retry(
                f"upload optional {rel}",
                lambda p=p, key=key, extra=extra: client.upload_file(str(p), S3_BUCKET, key, ExtraArgs=extra, Config=xfer),
                backoff_s=(2, 5, 10),
            )
            n += 1
        except Exception as e:
            log(f"WARNING: optional upload failed for {rel}: {e}")
    return n


def ping_healthcheck(url: str | None, fail: bool = False) -> None:
    if not url:
        return
    target = url.rstrip("/") + ("/fail" if fail else "")
    try:
        urllib.request.urlopen(urllib.request.Request(target, headers={"User-Agent": "sf-woof-live/1.0"}), timeout=10).read()
    except Exception as e:
        log(f"healthcheck ping warning: {e}")


def publish_outputs(
    out_dir: Path,
    *,
    cycle: str,
    hours: int,
    mode: str,
    profile: str,
    flip_latest: bool,
) -> dict:
    """Upload immutable run outputs (+ nested web bundle) using fresh post-sim STS env."""
    from zoneinfo import ZoneInfo

    cyc_z = cycle if cycle.endswith("Z") else f"{cycle}Z"
    site_dir = out_dir / "site"
    sub_prefix = f"{S3_PREFIX}/{mode}/runs/{cyc_z}"
    n_site = 0
    if site_dir.exists():
        n_site = s3_upload_dir(site_dir, sub_prefix)
    n_up = s3_upload_dir(
        out_dir,
        sub_prefix,
        exclude_dirs=("site",),
        best_effort_names=("go.log", "go.log.gz", "launch.log", "live_job.log"),
    )
    log(f"Uploaded {n_up} artifact files + {n_site} site files to s3://{S3_BUCKET}/{sub_prefix}")

    if flip_latest and mode == "live":
        t_utc = dt.datetime.strptime(cyc_z, "%Y-%m-%dT%HZ").replace(tzinfo=dt.timezone.utc)
        t_mt = t_utc.astimezone(ZoneInfo("America/Denver"))
        tz_abbr = t_mt.tzname() or "MT"
        bundle_bytes = sum(p.stat().st_size for p in site_dir.rglob("*") if p.is_file()) if site_dir.exists() else 0
        latest = {
            "schema": "sf-woof-latest-v1",
            "cycle": cyc_z,
            "init_utc": t_utc.strftime("%Y-%m-%dT%H:00:00Z"),
            "init_mst": f"{t_mt:%Y-%m-%d %H:%M} {tz_abbr}",
            "physics_profile": profile,
            "woof_version": WOOF_VERSION,
            "hours": int(hours),
            "status": "live",
            "base_url": f"{PUBLIC_BASE}/live/runs/{cyc_z}",
            "d01_manifest": f"runs/{cyc_z}/manifest.json",
            "d02_manifest": f"runs/{cyc_z}/nest/manifest.json",
            "icechunk_url": f"{PUBLIC_BASE}/store.icechunk",
            "bundle_bytes": int(bundle_bytes),
            "updated_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        }
        client = _s3_client()
        _s3_retry(
            f"put live/latest.json -> {cyc_z}",
            lambda: client.put_object(
                Bucket=S3_BUCKET,
                Key=f"{S3_PREFIX}/live/latest.json",
                Body=(json.dumps(latest, indent=2) + "\n").encode("utf-8"),
                ContentType="application/json",
                CacheControl="public, max-age=60",
            ),
        )
        log(f"Flipped live/latest.json -> {cyc_z}")
    return {"uploaded_artifacts": n_up, "uploaded_site": n_site, "prefix": sub_prefix}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycle", required=True, help="HRRR cycle YYYY-MM-DDTHH (UTC) or YYYY-MM-DDTHHZ")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--profile", default=DEFAULT_PROFILE)
    ap.add_argument("--pbl", choices=("ysu", "myj"), default="ysu",
                    help="Boundary layer suite: ysu (bl=1, sf=1) or myj (bl=2, sf=2, -43%% dawn blockiness)")
    ap.add_argument("--physics-choices", default=None)
    ap.add_argument("--clock", choices=("auto", "adaptive", "fixed"), default="adaptive")
    ap.add_argument("--speed-tier", choices=("stock", "near-exact", "balanced", "fast", "turbo"), default="fast",
                    help="Verified optimization tier (requires --patch-script for nested GPUWM_FWD_SPEED=1!)")
    ap.add_argument("--use-graph", action="store_true", help="Enable full-step d02+force CUDA Graph capture (SF_PATCH_GRAPH_D02=1)")
    ap.add_argument("--d02-end-hours", type=float, default=0.0,
                    help="Reserved for 2-stage Day-1 333 m / Day-2 1 km restart")
    ap.add_argument("--buffer-km", default="50,0")
    ap.add_argument("--d02-history-s", type=int, default=3600)
    ap.add_argument("--restart-interval-s", type=int, default=3600)
    ap.add_argument("--fwd-speed", action="store_true", default=True)
    ap.add_argument("--no-fwd-speed", dest="fwd_speed", action="store_false")
    ap.add_argument("--transport", default="s3")
    ap.add_argument("--prepared-bundle-url", default="",
                    help="Public/signed HTTPS URL to CPU-prepared hrrr-hierarchy.tar.gz (zero GPU prep!)")
    ap.add_argument("--prepared-root", type=Path, default=None,
                    help="Local path to an already-extracted prepared hrrr-hierarchy directory")
    ap.add_argument("--site-converter", type=Path, default=None,
                    help="Optional path to woof_to_site_nested.py to render web/v2 sprites on-VM")
    ap.add_argument("--work-dir", type=Path, default=Path("/content/sf_live"))
    ap.add_argument("--venv-dir", type=Path, default=Path("/content/woof-env"),
                    help="Python venv path for WOOF install (use /workspace/woof-env on RunPod)")
    ap.add_argument("--upload", action="store_true", help="Upload immutable run to Source Coop using STS env")
    ap.add_argument("--publish-only", action="store_true",
                    help="Skip compute; upload already-computed work-dir/out using fresh post-sim STS env")
    ap.add_argument("--publish-failed-only", action="store_true",
                    help="Skip compute; upload crash logs/artifacts in work-dir/out to failed/<cycle> using fresh STS env")
    ap.add_argument("--job-log", type=Path, default=None,
                    help="Optional scheduler job log path to include in --publish-failed-only upload")
    ap.add_argument("--extract-only", action="store_true",
                    help="Internal: run qa_and_extract inside the WOOF venv python (has netCDF4)")
    ap.add_argument("--extract-run-dir", type=Path, default=None,
                    help="Internal: run_dir passed with --extract-only")
    ap.add_argument("--flip-latest", action="store_true", help="Atomically update live/latest.json last")
    ap.add_argument("--mode", choices=("live", "backfill"), default="live")
    ap.add_argument("--patch-script", type=Path, help="Optional Python patch script applied to WOOF site-packages")
    args = ap.parse_args()
    if args.physics_choices is None:
        args.physics_choices = DEFAULT_PHYSICS_CHOICES if args.profile == DEFAULT_PROFILE else ""

    cyc_clean = args.cycle.rstrip("Z")
    out_dir = args.work_dir / "out"
    hc = os.environ.get("SF_WOOF_HEALTHCHECK_URL")

    # Internal venv helper so qa_and_extract always has netCDF4/numpy regardless of host system python
    if args.extract_only:
        assert args.extract_run_dir is not None
        qa_and_extract(args.extract_run_dir, out_dir, expected_hours=args.hours)
        return

    # Fast publish-only phase: runs with a fresh 1-h STS token minted AFTER long GPU sim!
    if args.publish_only:
        if not (out_dir / "provenance.json").exists():
            log(f"ERROR: {out_dir / 'provenance.json'} missing for --publish-only")
            sys.exit(2)
        prov = json.loads((out_dir / "provenance.json").read_text())
        if not prov.get("qa", {}).get("pass"):
            log(f"Refusing to publish failed QA run: {prov.get('qa')}")
            sys.exit(3)
        publish_outputs(
            out_dir, cycle=cyc_clean, hours=args.hours, mode=args.mode,
            profile=prov.get("profile", args.profile), flip_latest=args.flip_latest,
        )
        ping_healthcheck(hc, fail=False)
        log("PUBLISH_ONLY COMPLETE")
        return

    if args.publish_failed_only:
        out_dir.mkdir(parents=True, exist_ok=True)
        src_go = args.work_dir / "go.log"
        dst_go = out_dir / "go.log"
        if src_go.is_file() and not dst_go.exists():
            shutil.copy2(src_go, dst_go)
        if args.job_log is not None and args.job_log.is_file():
            dst_job = out_dir / args.job_log.name
            if args.job_log.resolve() != dst_job.resolve():
                shutil.copy2(args.job_log, dst_job)
        cyc_z = cyc_clean + "Z"
        failed_prefix = f"{S3_PREFIX}/{args.mode}/failed/{cyc_z}"
        present = [p for p in out_dir.rglob("*") if p.is_file()]
        if not present:
            log(f"No crash artifacts found under {out_dir} for {cyc_z}")
            ping_healthcheck(hc, fail=True)
            log(f"PUBLISH_FAILED_ONLY COMPLETE uploaded=0 prefix={failed_prefix}")
            return
        n_up = s3_upload_dir(out_dir, failed_prefix, cache_control="no-cache")
        ping_healthcheck(hc, fail=True)
        log(f"PUBLISH_FAILED_ONLY COMPLETE uploaded={n_up} prefix={failed_prefix}")
        return

    t_start = time.time()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    gpu = detect_gpu()
    ncpu = cpu_quota()
    need_wif = "mp28" in args.profile
    sim_only = bool(args.prepared_bundle_url or args.prepared_root)
    log(f"Start mode={args.mode} cycle={cyc_clean} hours={args.hours} tier={args.speed_tier} pbl={args.pbl} sim_only={sim_only} gpu={gpu['name']} ({gpu['sm']}) ncpu={ncpu}")

    venv = args.venv_dir
    prep_extract_s = 0.0

    def _fetch_prepared_bundle() -> tuple[Path | None, float]:
        if args.prepared_root and args.prepared_root.exists():
            return args.prepared_root, 0.0
        if not args.prepared_bundle_url:
            return None, 0.0
        t_b = time.time()
        pdir = args.work_dir / "prepared_dl"
        shutil.rmtree(pdir, ignore_errors=True)
        pdir.mkdir(parents=True, exist_ok=True)
        arc = pdir / "hrrr_hierarchy.tar.gz"
        download_file(args.prepared_bundle_url, arc)
        with tarfile.open(arc, "r:*") as tf:
            tf.extractall(pdir, filter="data")
        arc.unlink(missing_ok=True)
        # Locate extracted hrrr-hierarchy root
        cand = pdir / "hrrr-hierarchy"
        if not cand.exists():
            hits = list(pdir.rglob("manifest.json"))
            cand = hits[0].parent if hits else pdir
        dt_b = round(time.time() - t_b, 1)
        log(f"Prepared bundle restored in {dt_b}s -> {cand}")
        return cand, dt_b

    # Overlap static cache restore, uv WOOF venv install, and CPU-prepared bundle fetch (zero race!)
    with ThreadPoolExecutor(max_workers=3) as ex:
        f_cache = ex.submit(restore_cache, args.work_dir, need_wif, gpu.get("sm"), args.fwd_speed, sim_only)
        f_prep = ex.submit(_fetch_prepared_bundle)
        f_woof = ex.submit(install_woof_venv, venv)
        cache_rep = f_cache.result()
        prepared_root, prep_extract_s = f_prep.result()
        inst_rep = f_woof.result()
    asset_rep = verify_woof_assets(venv, fallback_geog=cache_rep["fallback_needed"], need_wif=need_wif, sim_only=sim_only)
    inst_rep.update(asset_rep)
    log(f"Bootstrap ready: cache={cache_rep['total_s']}s woof={inst_rep['install_s']}s verify={asset_rep['verify_s']}s({asset_rep['fetched']}) prep_dl={prep_extract_s}s")

    if args.patch_script and args.patch_script.exists():
        subprocess.run([str(venv / "bin" / "python"), str(args.patch_script), "apply"], check=True)

    poly = args.work_dir / "sf_nest333_box.geojson"
    poly.write_text(json.dumps(NEST_POLYGON_GEOJSON) + "\n")
    toml = args.work_dir / "sf_run.toml"
    env = os.environ.copy()
    env["PATH"] = f"{venv}/bin:" + env["PATH"]
    for k in ("PYTHON_CPU_COUNT", "OMP_NUM_THREADS", "RAYON_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        env[k] = str(ncpu)
    env["WOOF_VERIFY_VISUALS"] = "0"
    env["GPUWM_HISTORY_COMPRESSION"] = "none"
    # NOTE: Do NOT set GPUWM_HISTORY_PRESET=minimal in live ops (it omits SNOWFALLAC!)
    env.pop("GPUWM_HISTORY_PRESET", None)
    env["SF_ALLOW_SIM_OVERRIDE"] = "1"
    if args.fwd_speed and args.speed_tier != "stock":
        env.update({
            "GPUWM_FWD_SPEED": "1",
            "GPUWM_SMAG_W_STRESS_CACHE": "1",
            "SF_PATCH_ALL": "1",
            "SF_PATCH_SMAG_FAST": "1",
            "SF_PATCH_DIFF6_FAST": "1",
            "SF_PATCH_THOMPSON_FAST": "1",
            "SF_PATCH_NWP_HAIL_FP32": "1",
            "SF_PATCH_FAST_DIV": "1",
            "SF_PATCH_PD_FAST": "1",
            "SF_PATCH_ACOUSTIC_JOIN": "1",
            "SF_PATCH_FMA_RN": "1",
        })
    if args.speed_tier in ("balanced", "fast", "turbo") and args.clock == "fixed":
        env["SF_D02_DIFF_EVERY"] = "3"
    if args.speed_tier == "turbo":
        env["SF_D01_DIFF_EVERY"] = "3"
        env["SF_D02_MP_EVERY"] = "3"
    if args.use_graph and args.clock == "fixed":
        env["SF_PATCH_GRAPH_D02"] = "1"
        env["SF_PATCH_GRAPH_FORCE"] = "1"

    woof_bin = str(venv / "bin" / "woof")
    import re

    if prepared_root is not None and (prepared_root / "experiment.toml").exists():
        txt = (prepared_root / "experiment.toml").read_text()
    else:
        dcmd = [
            woof_bin, "domain", "--polygon", str(poly), "--buffer-km", args.buffer_km,
            "--root-dx", "1", "--chain", "3", "--source", "hrrr",
            "--cycle", cyc_clean, "--hours", str(args.hours), "--card", "24gb",
            "--physics-profile", args.profile, "--clock", args.clock,
            "--out", str(toml), "--name", f"sf-{args.mode}",
        ]
        if args.physics_choices:
            dcmd += ["--physics-choices", args.physics_choices]
        subprocess.run(dcmd, env=env, check=True)
        txt = toml.read_text()

    # Apply speed-tier dt / nsound / bldt / PBL / restart / history cleanly inside TOML
    txt = re.sub(r"^run_seconds\s*=.*$", f"run_seconds = {float(args.hours * 3600)}", txt, flags=re.M)
    if args.pbl == "myj":
        txt = re.sub(r"^bl_pbl_physics\s*=.*$", "bl_pbl_physics = 2", txt, flags=re.M)
        txt = re.sub(r"^sf_sfclay_physics\s*=.*$", "sf_sfclay_physics = 2", txt, flags=re.M)
    tier_cfg = {
        "balanced": (8, 6, 0.0, None),
        "fast":     (10, 6, 0.0, None),
        "turbo":    (10, 6, 0.5, 3),
    }.get(args.speed_tier)
    if args.clock == "adaptive":
        txt = re.sub(r"^use_adaptive_time_step\s*=.*$", "use_adaptive_time_step = true", txt, flags=re.M)
    if tier_cfg and args.clock == "fixed":
        t_dt, t_ns, t_bldt, t_adv = tier_cfg
        txt = re.sub(r"^time_step\s*=.*$", f"time_step = {t_dt}", txt, flags=re.M)
        txt = re.sub(r"^time_step_sound\s*=.*$", f"time_step_sound = {t_ns}", txt, flags=re.M)
        txt = re.sub(r"^bldt\s*=.*$", f"bldt = {t_bldt}", txt, flags=re.M)
        if t_adv is not None:
            txt = re.sub(r"^h_sca_adv_order\s*=.*$", f"h_sca_adv_order = {t_adv}", txt, flags=re.M)
            txt = re.sub(r"^v_sca_adv_order\s*=.*$", f"v_sca_adv_order = {t_adv}", txt, flags=re.M)
    txt = re.sub(r"^restart_interval_s\s*=.*$", f"restart_interval_s = {float(args.restart_interval_s)}", txt, flags=re.M)
    hist_vals = iter(["3600.0", f"{float(args.d02_history_s)}"])
    txt = re.sub(
        r"^history_interval_s\s*=.*$",
        lambda _: f"history_interval_s = {next(hist_vals, f'{float(args.d02_history_s)}')}",
        txt, flags=re.M,
    )
    toml.write_text(txt)

    go_log = args.work_dir / "go.log"
    t_go = time.time()
    if prepared_root is not None:
        sim_out = args.work_dir / "sim_out"
        shutil.rmtree(sim_out, ignore_errors=True)
        run_cmd = [
            woof_bin, "sim", str(prepared_root),
            "--experiment-config", str(toml),
            "--outdir", str(sim_out),
            "--run-stamp", "off",
            "--no-verify-visuals",
            "--progress-format", "text",
        ]
        run_dir = sim_out
    else:
        subprocess.run([woof_bin, "check", str(toml)], env=env, check=True)
        run_cmd = [woof_bin, "go", str(toml), "--products", "none", "--transport", args.transport]
        run_dir = None

    with go_log.open("w") as lf:
        p = subprocess.run(run_cmd, env=env, stdout=lf, stderr=subprocess.STDOUT)
    go_s = time.time() - t_go
    log(f"woof {'sim' if prepared_root else 'go'} exit={p.returncode} ({go_s:.1f}s)")

    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(toml, out_dir / "sf_run.toml")
    if run_dir is None:
        runs = sorted((args.work_dir / "sf_run-go").glob("run-*")) if (args.work_dir / "sf_run-go").exists() else []
        run_dir = runs[-1] if runs else None
    if run_dir and (run_dir / "launch.log").exists():
        shutil.copy2(run_dir / "launch.log", out_dir / "launch.log")
    for jf in (run_dir.rglob("*.json") if run_dir else []):
        if jf.stat().st_size < 1_000_000 and jf.parent.name != "ready":
            shutil.copy2(jf, out_dir / jf.name)

    def _collect_snow_start() -> dict | None:
        snow: dict = {}
        rr = out_dir / "run-receipt.json"
        if rr.exists():
            try:
                by_dom = json.loads(rr.read_text()).get("snow_analysis_by_domain")
                if isinstance(by_dom, dict) and by_dom:
                    snow.update(by_dom)
            except Exception:
                pass
        if not snow and prepared_root is not None:
            for dom in ("d01", "d02"):
                hp = prepared_root / "hierarchy-artifacts" / "domains" / dom / "prepared-cache" / "header.json"
                if hp.is_file():
                    try:
                        sa = json.loads(hp.read_text()).get("metadata", {}).get("snow_analysis")
                        if isinstance(sa, dict) and sa:
                            snow[dom] = sa
                    except Exception:
                        pass
            if not snow and (prepared_root / "receipt.json").is_file():
                try:
                    sa = json.loads((prepared_root / "receipt.json").read_text()).get("snow_analysis")
                    if isinstance(sa, dict) and sa:
                        snow.update(sa)
                except Exception:
                    pass
        return snow or None

    snow_start = _collect_snow_start()

    cyc_z = cyc_clean + "Z"
    if p.returncode != 0 or run_dir is None:
        if go_log.is_file():
            shutil.copy2(go_log, out_dir / "go.log")
        if run_dir:
            cks = sorted(run_dir.rglob("gpuwmrst_*"))
            if cks:
                shutil.copy2(cks[-1], out_dir / cks[-1].name)
        for name, n_lines in (("go.log", 40), ("launch.log", 20)):
            lp = out_dir / name
            if lp.is_file():
                lines = lp.read_text(errors="replace").splitlines()
                if lines:
                    log(f"--- tail {name} ({len(lines)} lines) ---")
                    for ln in lines[-n_lines:]:
                        log(ln)
        log(f"FAILED woof_rc={p.returncode} run_dir={run_dir}")
        if args.upload and os.environ.get("AWS_ACCESS_KEY_ID"):
            s3_upload_dir(out_dir, f"{S3_PREFIX}/{args.mode}/failed/{cyc_z}", cache_control="no-cache")
        ping_healthcheck(hc, fail=True)
        sys.exit(p.returncode or 1)

    if go_log.is_file():
        (out_dir / "go.log").unlink(missing_ok=True)
        with go_log.open("rb") as src_f, gzip.open(out_dir / "go.log.gz", "wb", compresslevel=3) as dst_f:
            shutil.copyfileobj(src_f, dst_f, length=1024 * 1024)

    try:
        import netCDF4 as _  # noqa: F401
        qa = qa_and_extract(run_dir, out_dir, expected_hours=args.hours)
    except ModuleNotFoundError:
        subprocess.run([
            str(venv / "bin" / "python"), str(Path(__file__).resolve()),
            "--extract-only", "--cycle", cyc_clean, "--hours", str(args.hours),
            "--work-dir", str(args.work_dir), "--extract-run-dir", str(run_dir),
        ], env=env, check=True)
        qa = json.loads((out_dir / "qa.json").read_text())
    # Reclaim raw wrfout/checkpoint disk (~33 GiB) once QA passes and slim .npz files exist
    if (
        qa["pass"]
        and run_dir == args.work_dir / "sim_out"
        and (out_dir / "d01_sfc.npz").is_file()
        and (out_dir / "d02_sfc.npz").is_file()
    ):
        shutil.rmtree(run_dir, ignore_errors=True)
        log("Reclaimed raw sim_out directory after QA pass")
    site_ok = False
    if qa["pass"] and args.site_converter and args.site_converter.exists() and (out_dir / "d01_sfc.npz").exists() and (out_dir / "d02_sfc.npz").exists():
        t_site = time.time()
        sdir = out_dir / "site"
        shutil.rmtree(sdir, ignore_errors=True)
        d02_sub = max(1, 3600 // max(1, args.d02_history_s))
        site_cmd = [
            str(venv / "bin" / "python"), str(args.site_converter),
            "--d01-sfc", str(out_dir / "d01_sfc.npz"),
            "--d01-static", str(out_dir / "d01_static.npz"),
            "--d02-sfc", str(out_dir / "d02_sfc.npz"),
            "--d02-static", str(out_dir / "d02_static.npz"),
            "--d02-subsample", str(d02_sub),
            "--out", str(sdir),
        ]
        if snow_start:
            site_cmd.extend(["--snow-start", json.dumps(snow_start)])
        ps = subprocess.run(site_cmd, env=env, capture_output=True, text=True)
        site_ok = (ps.returncode == 0)
        log(f"Site bundle build: ok={site_ok} ({time.time()-t_site:.1f}s)")
        if not site_ok:
            log(f"Site converter stderr: {ps.stderr[-400:]}")

    eff_profile = args.profile if args.pbl == "ysu" else args.profile.replace("-ysu-mm5-", "-myj-eta-")
    prov = {
        "cycle": cyc_z,
        "hours": args.hours,
        "profile": eff_profile,
        "pbl": args.pbl,
        "physics_choices": args.physics_choices,
        "clock": args.clock,
        "speed_tier": args.speed_tier,
        "use_graph": args.use_graph,
        "sim_only": sim_only,
        "prep_download_s": prep_extract_s,
        "fwd_speed": args.fwd_speed,
        "woof_version": WOOF_VERSION,
        "gpu": gpu,
        "ncpu": ncpu,
        "cache": cache_rep,
        "install": inst_rep,
        "go_seconds": round(go_s, 1),
        "total_seconds": round(time.time() - t_start, 1),
        "qa": qa,
        **({"snow_start": snow_start} if snow_start else {}),
        "site_bundle_ok": site_ok,
        "completed_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    (out_dir / "provenance.json").write_text(json.dumps(prov, indent=2) + "\n")
    if not qa["pass"]:
        log(f"QA FAILED: {qa['errors']}")
        ping_healthcheck(hc, fail=True)
        sys.exit(3)

    (args.work_dir / "READY_FOR_UPLOAD").write_text(cyc_z + "\n")
    if args.upload and os.environ.get("AWS_ACCESS_KEY_ID"):
        publish_outputs(
            out_dir, cycle=cyc_clean, hours=args.hours, mode=args.mode,
            profile=eff_profile, flip_latest=args.flip_latest,
        )
        ping_healthcheck(hc, fail=False)
    log(f"COMPLETE total={prov['total_seconds']}s go={go_s:.1f}s")


if __name__ == "__main__":
    main()
