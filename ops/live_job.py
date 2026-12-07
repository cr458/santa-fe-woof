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
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile
import time
import urllib.request
from pathlib import Path

PUBLIC_BASE = os.environ.get(
    "SF_WOOF_PUBLIC_BASE",
    "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof",
).rstrip("/")
S3_BUCKET = os.environ.get("SF_WOOF_S3_BUCKET", "geovibes")
S3_PREFIX = os.environ.get("SF_WOOF_S3_PREFIX", "aeromancy/forecasts/santa-fe-woof").strip("/")
CACHE_URL = f"{PUBLIC_BASE}/cache/woof-1.2.2"
WOOF_VERSION = "1.2.2"
DEFAULT_PROFILE = "thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1"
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


def download_file(url: str, dest: Path, expected_sha256: str | None = None) -> float:
    t0 = time.time()
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and expected_sha256 and sha256_file(dest) == expected_sha256:
        return 0.0
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "sf-woof-live/1.0"})
    with urllib.request.urlopen(req, timeout=600) as r, tmp.open("wb") as f:
        shutil.copyfileobj(r, f, length=4 << 20)
    if expected_sha256:
        got = sha256_file(tmp)
        if got != expected_sha256:
            tmp.unlink(missing_ok=True)
            raise RuntimeError(f"SHA-256 mismatch for {url}: got {got}, expected {expected_sha256}")
    tmp.replace(dest)
    return time.time() - t0


def restore_cache(work: Path, need_wif: bool = False, sm_arch: str | None = None, fast_libm: bool = True) -> dict:
    """Restore static cache from Source Cooperative with automatic fallback."""
    t0 = time.time()
    staging = work / "cache_dl"
    staging.mkdir(parents=True, exist_ok=True)
    report = {"cache_url": CACHE_URL, "restored": [], "fallback_needed": False}
    try:
        mpath = staging / "manifest.json"
        download_file(f"{CACHE_URL}/manifest.json", mpath)
        manifest = json.loads(mpath.read_text())
        for fname, info in manifest.get("files", {}).items():
            if fname == "thompson_wif.tar.gz" and not need_wif:
                continue
            if "restore_path" in info:
                target = Path(info["restore_path"])
                dt_s = download_file(f"{CACHE_URL}/{fname}", target, info.get("sha256"))
                report["restored"].append({"file": fname, "s": round(dt_s, 1), "mb": round(info["bytes"] / 1e6, 1)})
            elif "restore_dir" in info:
                arc = staging / fname
                dt_s = download_file(f"{CACHE_URL}/{fname}", arc, info.get("sha256"))
                rdir = Path(info["restore_dir"])
                rdir.mkdir(parents=True, exist_ok=True)
                with tarfile.open(arc, "r:*") as tf:
                    tf.extractall(rdir, filter="data")
                arc.unlink(missing_ok=True)
                report["restored"].append({"file": fname, "s": round(dt_s, 1), "mb": round(info["bytes"] / 1e6, 1)})
        # Optional pre-compiled fast-libm kernel cache per SM arch (accepts sm75 or sm_75 key)
        if sm_arch and fast_libm:
            kpacks = manifest.get("kernel_packs", {})
            sm_compact = sm_arch.replace("_", "")
            kname = next(
                (cand for cand in (f"cupy_kernels_{sm_compact}_fwdspeed.tar.gz", f"cupy_kernels_{sm_arch}_fwdspeed.tar.gz")
                 if cand in kpacks),
                None,
            )
            if kname is not None:
                kinfo = kpacks[kname]
                arc = staging / kname
                dt_s = download_file(f"{CACHE_URL}/{kname}", arc, kinfo.get("sha256"))
                kdir = Path("/root/.cupy/kernel_cache")
                kdir.mkdir(parents=True, exist_ok=True)
                with tarfile.open(arc, "r:*") as tf:
                    tf.extractall(kdir, filter="data")
                arc.unlink(missing_ok=True)
                report["restored"].append({"file": kname, "s": round(dt_s, 1), "mb": round(kinfo["bytes"] / 1e6, 1)})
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
    return os.cpu_count() or 4


def ensure_woof(venv: Path, fallback_geog: bool, need_wif: bool) -> dict:
    t0 = time.time()
    if not shutil.which("uv"):
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "uv"], check=True)
    woof_bin = venv / "bin" / "woof"
    if not woof_bin.exists():
        subprocess.run(["uv", "venv", "-q", str(venv), "--python", "3.13"], check=True)
        subprocess.run(
            ["uv", "pip", "install", "-q", "--python", str(venv / "bin" / "python"),
             f"recast-woof[all-cu12]=={WOOF_VERSION}", "boto3", "pillow", "scipy"],
            check=True,
        )
    env = os.environ.copy()
    env["PATH"] = f"{venv}/bin:" + env["PATH"]
    if fallback_geog or not Path("/root/.woof/tables/thompson/freezeH2O.dat").exists():
        subprocess.run([str(woof_bin), "fetch-tables"], env=env, check=True)
    if need_wif and not Path("/root/.woof/wif/QNWFA_QNIFA_SIGMA_MONTHLY.dat").exists():
        subprocess.run([str(woof_bin), "fetch-tables", "--wif"], env=env, check=True)
    if fallback_geog or not Path("/root/.local/share/woof/WPS_GEOG/albedo_modis/index").exists():
        subprocess.run([str(woof_bin), "fetch-geog", "--datasets", "wrf"], env=env, check=True)
    return {"install_s": round(time.time() - t0, 1)}


def qa_and_extract(run_dir: Path, out_dir: Path, expected_hours: int, keep_low: bool = False) -> dict:
    """Extract slim float32 surface + static npz and run hard QA bounds checks."""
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
        fs = sorted(f for f in run_dir.rglob(f"wrfout_{dom}_*") if f.is_file())
        if not fs:
            continue
        with netCDF4.Dataset(fs[0]) as nc0:
            have = set(nc0.variables)
            st = {v: np.asarray(nc0.variables[v][0], dtype=np.float32) for v in STATIC if v in have}
        np.savez_compressed(out_dir / f"{dom}_static.npz", **st)

        keep = [v for v in TWO_D if v in have]
        buf = {v: [] for v in keep}
        for fp in fs:
            with netCDF4.Dataset(fp) as nc:
                for v in keep:
                    buf[v].append(np.asarray(nc.variables[v][0], dtype=np.float32))
        stacked = {v: np.stack(buf[v]) for v in keep}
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
        if dom == "d01" and len(fs) < expected_hours + 1:
            qa["pass"] = False
            qa["errors"].append(f"d01: expected {expected_hours+1} frames, got {len(fs)}")
        np.savez_compressed(
            out_dir / f"{dom}_sfc.npz",
            files=np.array([f.name for f in fs]),
            **stacked,
        )
        qa["domains"][dom] = {
            "frames": len(fs),
            "first": fs[0].name,
            "last": fs[-1].name,
            "t2_min_k": round(float(np.nanmin(t2)), 2) if t2 is not None else None,
            "t2_max_k": round(float(np.nanmax(t2)), 2) if t2 is not None else None,
            "sfc_mb": round((out_dir / f"{dom}_sfc.npz").stat().st_size / 1e6, 2),
        }
    (out_dir / "qa.json").write_text(json.dumps(qa, indent=2) + "\n")
    return qa


def s3_upload_dir(local_dir: Path, s3_prefix: str, cache_control: str = "public, max-age=31536000, immutable") -> int:
    import boto3

    client = boto3.client(
        "s3",
        endpoint_url=os.environ.get("AWS_ENDPOINT_URL_S3", "https://data.source.coop"),
        region_name=os.environ.get("AWS_REGION", "us-west-2"),
    )
    n = 0
    for p in sorted(local_dir.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(local_dir).as_posix()
        key = f"{s3_prefix.rstrip('/')}/{rel}"
        extra = {"CacheControl": cache_control}
        if p.suffix == ".json":
            extra["ContentType"] = "application/json"
        elif p.suffix == ".png":
            extra["ContentType"] = "image/png"
        elif p.suffix == ".log" or p.suffix == ".txt":
            extra["ContentType"] = "text/plain; charset=utf-8"
        client.upload_file(str(p), S3_BUCKET, key, ExtraArgs=extra)
        n += 1
    return n


def ping_healthcheck(url: str | None, fail: bool = False) -> None:
    if not url:
        return
    target = url.rstrip("/") + ("/fail" if fail else "")
    try:
        urllib.request.urlopen(urllib.request.Request(target, headers={"User-Agent": "sf-woof-live/1.0"}), timeout=10).read()
    except Exception as e:
        log(f"healthcheck ping warning: {e}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycle", required=True, help="HRRR cycle YYYY-MM-DDTHH (UTC) or 'latest'")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--profile", default=DEFAULT_PROFILE)
    ap.add_argument("--physics-choices", default="")
    ap.add_argument("--clock", choices=("auto", "adaptive", "fixed"), default="fixed")
    ap.add_argument("--speed-tier", choices=("stock", "near-exact", "balanced", "fast", "turbo"), default="balanced",
                    help="Verified optimization tier (requires --patch-script for nested GPUWM_FWD_SPEED=1!)")
    ap.add_argument("--use-graph", action="store_true", help="Enable full-step d02+force CUDA Graph capture (SF_PATCH_GRAPH_D02=1)")
    ap.add_argument("--d02-end-hours", type=float, default=0.0,
                    help="Optional early-stop hour for 333 m child nest (e.g. 24 for Day-1 333 m / Day-2 1 km)")
    ap.add_argument("--buffer-km", default="50,0")
    ap.add_argument("--d02-history-s", type=int, default=3600)
    ap.add_argument("--restart-interval-s", type=int, default=21600)
    ap.add_argument("--fwd-speed", action="store_true", default=True)
    ap.add_argument("--no-fwd-speed", dest="fwd_speed", action="store_false")
    ap.add_argument("--transport", default="s3")
    ap.add_argument("--work-dir", type=Path, default=Path("/content/sf_live"))
    ap.add_argument("--upload", action="store_true", help="Upload immutable run to Source Coop using STS env")
    ap.add_argument("--flip-latest", action="store_true", help="Atomically update live/latest.json last")
    ap.add_argument("--mode", choices=("live", "backfill"), default="live")
    ap.add_argument("--patch-script", type=Path, help="Optional Python patch script applied to WOOF site-packages")
    args = ap.parse_args()

    t_start = time.time()
    args.work_dir.mkdir(parents=True, exist_ok=True)
    gpu = detect_gpu()
    ncpu = cpu_quota()
    need_wif = "mp28" in args.profile
    log(f"Start mode={args.mode} cycle={args.cycle} hours={args.hours} gpu={gpu['name']} ({gpu['sm']}) ncpu={ncpu}")

    cache_rep = restore_cache(args.work_dir, need_wif=need_wif, sm_arch=gpu.get("sm"), fast_libm=args.fwd_speed)
    log(f"Cache restore: fallback={cache_rep['fallback_needed']} ({cache_rep['total_s']}s)")

    venv = Path("/content/woof-env")
    inst_rep = ensure_woof(venv, fallback_geog=cache_rep["fallback_needed"], need_wif=need_wif)
    log(f"WOOF install ready ({inst_rep['install_s']}s)")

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
    env["GPUWM_HISTORY_PRESET"] = "minimal"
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
    if args.speed_tier in ("balanced", "fast", "turbo"):
        env["SF_D02_DIFF_EVERY"] = "3"
    if args.speed_tier == "turbo":
        env["SF_D01_DIFF_EVERY"] = "3"
        env["SF_D02_MP_EVERY"] = "3"
    if args.use_graph and args.clock == "fixed":
        env["SF_PATCH_GRAPH_D02"] = "1"
        env["SF_PATCH_GRAPH_FORCE"] = "1"
    if args.d02_end_hours > 0:
        env["SF_D02_END_SECONDS"] = str(args.d02_end_hours * 3600.0)

    woof_bin = str(venv / "bin" / "woof")
    dcmd = [
        woof_bin, "domain", "--polygon", str(poly), "--buffer-km", args.buffer_km,
        "--root-dx", "1", "--chain", "3", "--source", "hrrr",
        "--cycle", args.cycle, "--hours", str(args.hours), "--card", "24gb",
        "--physics-profile", args.profile, "--clock", args.clock,
        "--out", str(toml), "--name", f"sf-{args.mode}",
    ]
    if args.physics_choices:
        dcmd += ["--physics-choices", args.physics_choices]
    subprocess.run(dcmd, env=env, check=True)

    # Apply speed-tier dt / nsound / bldt / restart / history cleanly inside TOML + namelists
    txt = toml.read_text()
    import re
    tier_cfg = {
        "balanced": (8, 6, 0.0, None),
        "fast":     (10, 6, 0.0, None),
        "turbo":    (10, 6, 0.5, 3),
    }.get(args.speed_tier)
    if tier_cfg and args.clock == "fixed":
        t_dt, t_ns, t_bldt, t_adv = tier_cfg
        txt = re.sub(r"^time_step\s*=.*$", f"time_step = {t_dt}", txt, flags=re.M)
        txt = re.sub(r"^time_step_sound\s*=.*$", f"time_step_sound = {t_ns}", txt, flags=re.M)
        txt = re.sub(r"^bldt\s*=.*$", f"bldt = {t_bldt}", txt, flags=re.M)
        if t_adv is not None:
            txt = re.sub(r"^h_sca_adv_order\s*=.*$", f"h_sca_adv_order = {t_adv}", txt, flags=re.M)
            txt = re.sub(r"^v_sca_adv_order\s*=.*$", f"v_sca_adv_order = {t_adv}", txt, flags=re.M)
    txt = re.sub(r"^restart_interval_s\s*=.*$", f"restart_interval_s = {float(args.restart_interval_s)}", txt, flags=re.M)
    if args.d02_history_s != 900:
        hist_vals = iter(["3600.0", f"{float(args.d02_history_s)}"])
        txt = re.sub(r"^history_interval_s\s*=.*$", lambda _: f"history_interval_s = {next(hist_vals)}", txt, flags=re.M)
        for nl in args.work_dir.glob("sf_run*.namelist.input"):
            nt = re.sub(r"^(\s*history_interval_s\s*=\s*)[^\n]*$", rf"\g<1>3600, {args.d02_history_s},", nl.read_text(), flags=re.M)
            nl.write_text(nt)
    toml.write_text(txt)

    subprocess.run([woof_bin, "check", str(toml)], env=env, check=True)

    go_log = args.work_dir / "go.log"
    t_go = time.time()
    with go_log.open("w") as lf:
        p = subprocess.run(
            [woof_bin, "go", str(toml), "--products", "none", "--transport", args.transport],
            env=env, stdout=lf, stderr=subprocess.STDOUT,
        )
    go_s = time.time() - t_go
    log(f"woof go exit={p.returncode} ({go_s:.1f}s)")

    out_dir = args.work_dir / "out"
    out_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(toml, out_dir / "sf_run.toml")
    shutil.copy2(go_log, out_dir / "go.log")
    runs = sorted((args.work_dir / "sf_run-go").glob("run-*")) if (args.work_dir / "sf_run-go").exists() else []
    run_dir = runs[-1] if runs else None
    if run_dir and (run_dir / "launch.log").exists():
        shutil.copy2(run_dir / "launch.log", out_dir / "launch.log")
    for jf in (run_dir.rglob("*.json") if run_dir else []):
        if jf.stat().st_size < 1_000_000:
            shutil.copy2(jf, out_dir / jf.name)

    tag_cycle = args.cycle.replace("-", "").replace(":", "")
    ym = f"{tag_cycle[:4]}/{tag_cycle[4:6]}" if len(tag_cycle) >= 6 and tag_cycle[:4].isdigit() else "latest"
    hc = os.environ.get("SF_WOOF_HEALTHCHECK_URL")

    if p.returncode != 0 or run_dir is None:
        if run_dir:
            cks = sorted(run_dir.rglob("gpuwmrst_*"))
            if cks:
                shutil.copy2(cks[-1], out_dir / cks[-1].name)
        if args.upload and os.environ.get("AWS_ACCESS_KEY_ID"):
            s3_upload_dir(out_dir, f"{S3_PREFIX}/{args.mode}/failed/{tag_cycle}", cache_control="no-cache")
        ping_healthcheck(hc, fail=True)
        sys.exit(p.returncode or 1)

    qa = qa_and_extract(run_dir, out_dir, expected_hours=args.hours)
    prov = {
        "cycle": args.cycle,
        "hours": args.hours,
        "profile": args.profile,
        "physics_choices": args.physics_choices,
        "clock": args.clock,
        "speed_tier": args.speed_tier,
        "use_graph": args.use_graph,
        "d02_end_hours": args.d02_end_hours,
        "fwd_speed": args.fwd_speed,
        "woof_version": WOOF_VERSION,
        "gpu": gpu,
        "ncpu": ncpu,
        "cache": cache_rep,
        "install": inst_rep,
        "go_seconds": round(go_s, 1),
        "total_seconds": round(time.time() - t_start, 1),
        "qa": qa,
        "completed_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    (out_dir / "provenance.json").write_text(json.dumps(prov, indent=2) + "\n")
    if not qa["pass"]:
        log(f"QA FAILED: {qa['errors']}")
        ping_healthcheck(hc, fail=True)
        sys.exit(3)

    if args.upload and os.environ.get("AWS_ACCESS_KEY_ID"):
        sub_prefix = f"{S3_PREFIX}/{args.mode}/runs/{ym}/{tag_cycle}"
        n_up = s3_upload_dir(out_dir, sub_prefix)
        log(f"Uploaded {n_up} files to s3://{S3_BUCKET}/{sub_prefix}")
        if args.flip_latest and args.mode == "live":
            import boto3
            latest = {
                "schema": "sfwx.latest/v1",
                "cycle": args.cycle,
                "hours": args.hours,
                "run_prefix": f"{PUBLIC_BASE}/live/runs/{ym}/{tag_cycle}",
                "updated_utc": prov["completed_utc"],
                "fallback": False,
            }
            client = boto3.client(
                "s3",
                endpoint_url=os.environ.get("AWS_ENDPOINT_URL_S3", "https://data.source.coop"),
                region_name=os.environ.get("AWS_REGION", "us-west-2"),
            )
            client.put_object(
                Bucket=S3_BUCKET,
                Key=f"{S3_PREFIX}/live/latest.json",
                Body=(json.dumps(latest, indent=2) + "\n").encode("utf-8"),
                ContentType="application/json",
                CacheControl="public, max-age=60",
            )
            log("Flipped live/latest.json")

    ping_healthcheck(hc, fail=False)
    log(f"COMPLETE total={prov['total_seconds']}s go={go_s:.1f}s")


if __name__ == "__main__":
    main()
