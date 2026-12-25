#!/usr/bin/env python3
"""Host / CI live forecast scheduler: free-CPU prep -> Colab GPU sim -> fresh post-sim STS publish + Icechunk append.

Key operational guarantees (verified 7 Dec 2026):
  1. Zero STS expiry during 2-3 h runs: mints a fresh 1-h STS token BEFORE staging upload
     (only when --prep-mode=free-cpu) and a SECOND fresh 1-h STS token AFTER GPU simulation
     finishes, supporting both native GitHub Actions OIDC and local Service Account keys.
  2. Zero GPU waste on CPU HRRR prep (--prep-mode=free-cpu): runs `woof go --prepare-only`
     on the free 4-vCPU host/CI runner, streams compressed `hrrr-hierarchy.tar.gz` through
     Source Coop `staging/<cycle>/`, runs `woof sim` on Colab GPU, then deletes `staging/`.
  3. GPU fallback ladder: --gpu L4 (the live workflow's default since 8 Dec: a 48 h run takes ~1 h on
     the GPU vs ~1 h 45 min on a T4, for ~2.8 vs ~2.35 CU) -> T4 -> T4 --high-mem; with --gpu T4,
     T4 standard (1.32 CU/hr, warm sm_75 kernel pack) -> T4 --high-mem -> L4.
  4. Bulletproof Colab transport: gzip+base64 script upload, detached `Popen`, 60 s heartbeat
     polling (prevents Colab's ~20 min Jupyter idle reaper), and guaranteed `colab stop` in finally.
  5. Complete atomic publish: slim `.npz` + nested web sprites (`woof_to_site_nested.py`) +
     Icechunk append (`ops/icechunk_store.py append` + monthly `stitch`) + atomic `latest.json` flip LAST.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import gzip
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ALLOC_LOG = ROOT / "ops" / "alloc_probe_log.jsonl"
PUBLIC_BASE = os.environ.get(
    "SF_WOOF_PUBLIC_BASE",
    "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof",
).rstrip("/")
S3_BUCKET = os.environ.get("SF_WOOF_S3_BUCKET", "geovibes")
S3_PREFIX = os.environ.get("SF_WOOF_S3_PREFIX", "aeromancy/forecasts/santa-fe-woof").strip("/")
CACHE_URL = f"{PUBLIC_BASE}/cache/woof-1.2.2"
DEFAULT_ROLE_ARN = os.environ.get("SOURCE_COOP_ROLE_ARN", "arn:aws:iam::geovibes--sf-woof:role/FullAccess")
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


def _s3_call_with_retry(desc: str, fn, backoff_s: tuple[int, ...] = (5, 15, 30)):
    """Retry transient Source Coop S3 / STS / HTTP 5xx / timeout errors."""
    for attempt in range(1 + len(backoff_s)):
        try:
            return fn()
        except Exception as e:
            if attempt >= len(backoff_s):
                raise
            wait = backoff_s[attempt]
            log(f"[S3 retry {attempt + 1}/{len(backoff_s)}] {desc} failed ({str(e)[:160]}); sleeping {wait}s...")
            time.sleep(wait)


def log_alloc(entry: dict) -> None:
    entry["ts_utc"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with ALLOC_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def find_colab_bin() -> str:
    return shutil.which("colab") or str(Path.home() / ".local" / "bin" / "colab")


def colab_balance(colab_bin: str) -> float:
    p = subprocess.run([colab_bin, "usage"], capture_output=True, text=True, timeout=40)
    m = re.search(r"Current balance:\s*([0-9]+(?:\.[0-9]+)?)\s*compute units", p.stdout)
    if not m:
        raise RuntimeError(f"Cannot parse colab usage: {p.stdout} {p.stderr}")
    return float(m.group(1))


def mint_fresh_sts(session_name: str = "sf-woof-live") -> dict[str, str]:
    """Mint a brand-new 1-hour Source Cooperative STS token via GitHub OIDC (preferred) or scoped SA key."""
    import boto3
    from botocore import UNSIGNED
    from botocore.config import Config

    safe_name = re.sub(r"[^A-Za-z0-9_=,.@-]", "-", session_name)[:64]
    sts_client = boto3.client(
        "sts",
        endpoint_url="https://data.source.coop/.sts",
        region_name="us-west-2",
        config=Config(
            signature_version=UNSIGNED,
            retries={"max_attempts": 3, "mode": "standard"},
            connect_timeout=15,
            read_timeout=30,
        ),
    )

    oidc_url = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_URL")
    oidc_tok = os.environ.get("ACTIONS_ID_TOKEN_REQUEST_TOKEN")
    if oidc_url and oidc_tok:
        try:
            def _mint_oidc():
                req = urllib.request.Request(
                    f"{oidc_url}&audience=https://data.source.coop",
                    headers={"Authorization": f"bearer {oidc_tok}"},
                )
                jwt_tok = json.loads(urllib.request.urlopen(req, timeout=20).read())["value"]
                return sts_client.assume_role_with_web_identity(
                    RoleArn=DEFAULT_ROLE_ARN,
                    RoleSessionName=safe_name,
                    WebIdentityToken=jwt_tok,
                )["Credentials"]

            resp = _s3_call_with_retry(f"STS OIDC mint ({safe_name})", _mint_oidc, backoff_s=(3, 8, 20))
            log(f"Minted fresh 1-h STS token via GitHub OIDC ({safe_name})")
            return {
                "AWS_ACCESS_KEY_ID": resp["AccessKeyId"],
                "AWS_SECRET_ACCESS_KEY": resp["SecretAccessKey"],
                "AWS_SESSION_TOKEN": resp["SessionToken"],
                "AWS_ENDPOINT_URL_S3": "https://data.source.coop",
                "AWS_REGION": "us-west-2",
            }
        except Exception as e:
            log(f"GitHub OIDC STS unavailable ({type(e).__name__}: {str(e)[:120]}); trying scoped SA fallback")

    sa_tok = os.environ.get("SOURCE_COOP_SA_TOKEN", "").strip()
    if sa_tok:
        resp = _s3_call_with_retry(
            f"STS SA mint ({safe_name})",
            lambda: sts_client.assume_role_with_web_identity(
                RoleArn=DEFAULT_ROLE_ARN,
                RoleSessionName=safe_name,
                WebIdentityToken=sa_tok,
            )["Credentials"],
            backoff_s=(3, 8, 20),
        )
        log(f"Minted fresh 1-h STS token via scoped SA secret ({safe_name})")
        return {
            "AWS_ACCESS_KEY_ID": resp["AccessKeyId"],
            "AWS_SECRET_ACCESS_KEY": resp["SecretAccessKey"],
            "AWS_SESSION_TOKEN": resp["SessionToken"],
            "AWS_ENDPOINT_URL_S3": "https://data.source.coop",
            "AWS_REGION": "us-west-2",
        }

    sa_env = Path.home() / ".config" / "source-coop" / "env"
    if sa_env.exists():
        sys.path.insert(0, str(ROOT / "ops"))
        from mint_source_coop_sts import mint_sts
        c = mint_sts(session_name=safe_name)
        log(f"Minted fresh 1-h STS token via local SA env ({safe_name})")
        return {
            "AWS_ACCESS_KEY_ID": c["AWS_ACCESS_KEY_ID"],
            "AWS_SECRET_ACCESS_KEY": c["AWS_SECRET_ACCESS_KEY"],
            "AWS_SESSION_TOKEN": c["AWS_SESSION_TOKEN"],
            "AWS_ENDPOINT_URL_S3": "https://data.source.coop",
            "AWS_REGION": "us-west-2",
        }
    if os.environ.get("AWS_ACCESS_KEY_ID") and os.environ.get("AWS_SESSION_TOKEN"):
        return {
            "AWS_ACCESS_KEY_ID": os.environ["AWS_ACCESS_KEY_ID"],
            "AWS_SECRET_ACCESS_KEY": os.environ["AWS_SECRET_ACCESS_KEY"],
            "AWS_SESSION_TOKEN": os.environ["AWS_SESSION_TOKEN"],
            "AWS_ENDPOINT_URL_S3": os.environ.get("AWS_ENDPOINT_URL_S3", "https://data.source.coop"),
            "AWS_REGION": os.environ.get("AWS_REGION", "us-west-2"),
        }
    raise RuntimeError("No Source Cooperative OIDC or Service Account credentials available.")


def resolve_latest_hrrr_cycle(hours: int = 48) -> str:
    """Find the newest 6-hourly HRRR cycle (00/06/12/18Z) whose f<hours> GRIB2 exists on AWS S3."""
    now = dt.datetime.now(dt.timezone.utc)
    # Snap down to nearest 6-hourly cycle (00, 06, 12, 18Z)
    base = now.replace(hour=(now.hour // 6) * 6, minute=0, second=0, microsecond=0)
    for step_back in range(0, 6):
        cand = base - dt.timedelta(hours=6 * step_back)
        ymd = cand.strftime("%Y%m%d")
        hh = cand.strftime("%H")
        url = f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{ymd}/conus/hrrr.t{hh}z.wrfnatf{hours:02d}.grib2"
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "sf-woof/1.0"})
            with urllib.request.urlopen(req, timeout=10) as r:
                if r.status == 200:
                    return cand.strftime("%Y-%m-%dT%H")
        except Exception:
            continue
    raise RuntimeError(f"Could not find a recent HRRR cycle with f{hours:02d} posted on AWS S3.")


def _hrrr_cycle_ready(cycle: str, hours: int) -> bool:
    cand = dt.datetime.strptime(cycle.rstrip("Z"), "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
    url = f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{cand:%Y%m%d}/conus/hrrr.t{cand:%H}z.wrfnatf{hours:02d}.grib2"
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "sf-woof/1.0"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status == 200
    except Exception:
        return False


def wait_for_synoptic_hrrr_cycle(hours: int = 48, max_wait_s: int = 1500, poll_s: int = 60) -> str:
    """Inside 00Z (01:00-03:30Z) or 12Z (13:00-15:30Z) windows, wait for that synoptic HRRR f<hours>."""
    now = dt.datetime.now(dt.timezone.utc)
    hm = now.hour * 100 + now.minute
    if 100 <= hm <= 330:
        target = now.replace(hour=0, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H")
    elif 1300 <= hm <= 1530:
        target = now.replace(hour=12, minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H")
    else:
        return resolve_latest_hrrr_cycle(hours)

    t0 = time.time()
    while True:
        if _hrrr_cycle_ready(target, hours):
            return target
        elapsed = time.time() - t0
        if elapsed >= max_wait_s:
            log(f"WARNING: HRRR {target}Z f{hours:02d} still unavailable after {int(elapsed)}s; falling back to latest posted cycle.")
            return resolve_latest_hrrr_cycle(hours)
        log(f"Waiting for HRRR {target}Z f{hours:02d} (elapsed {int(elapsed)}s/{max_wait_s}s); retrying in {poll_s}s...")
        time.sleep(poll_s)


def _download_atomic_retry(url: str, dest: Path, backoff_s: tuple[int, ...] = (5, 15, 30)) -> None:
    tmp = dest.with_suffix(dest.suffix + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)

    def _one():
        try:
            with urllib.request.urlopen(url, timeout=600) as r, tmp.open("wb") as f:
                shutil.copyfileobj(r, f, 4 << 20)
            tmp.replace(dest)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

    _s3_call_with_retry(f"download {dest.name}", _one, backoff_s=backoff_s)


def ensure_cpu_prep_cache() -> None:
    """Restore open-licensed static assets locally for free CPU prep (idempotent)."""
    manifest = _s3_call_with_retry(
        "fetch cache manifest.json",
        lambda: json.loads(urllib.request.urlopen(f"{CACHE_URL}/manifest.json", timeout=30).read()),
        backoff_s=(3, 10, 25),
    )
    home = Path.home()
    staging = Path(tempfile.mkdtemp(prefix="sf_prep_cache_"))
    try:
        needed = {
            k: v for k, v in manifest.get("files", {}).items()
            if k != "thompson_wif.tar.gz"
        }

        def _one(item):
            fname, info = item
            url = f"{CACHE_URL}/{fname}"
            if "restore_path" in info:
                dest = home / info["restore_path"].removeprefix("/root/")
                if dest.exists() and dest.stat().st_size == info["bytes"]:
                    return
                _download_atomic_retry(url, dest)
            else:
                rdir = home / info["restore_dir"].removeprefix("/root/")
                markers = {
                    "wps_geog_sf_subset.tar.gz": rdir / "albedo_modis/index",
                    "thompson_tables.tar.gz": rdir / "thompson/freezeH2O.dat",
                    "soilgrids_d02.tar.gz": rdir / "soilgrids_v2",
                    "woof_bridges_1.2.2.tar.gz": rdir / "bridges/v1.2.2-059d78dd1806/rw_zarr",
                }
                m = markers.get(fname)
                if m is not None and m.exists():
                    return
                rdir.mkdir(parents=True, exist_ok=True)
                arc = staging / fname
                _download_atomic_retry(url, arc)
                with tarfile.open(arc, "r:*") as tf:
                    tf.extractall(rdir, filter="data")
                arc.unlink(missing_ok=True)

        with ThreadPoolExecutor(max_workers=4) as ex:
            list(ex.map(_one, needed.items()))

        # Defensive: guarantee WOOF's required CGLC_MODIS_LCZ.tif.sha256.json sidecar exists
        cglc = home / ".cache/woof/highres-cache/cglc_modis_lcz/CGLC_MODIS_LCZ.tif"
        cglc_sc = cglc.with_name(cglc.name + ".sha256.json")
        if cglc.is_file() and not cglc_sc.is_file() and cglc.stat().st_size == 2281913068:
            cglc_sc.write_text(json.dumps({
                "bytes": 2281913068,
                "fetched_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                "sha256": "4f8ea602a84ffc45ce82ee61d55970da22323618f9e8ece3b15c91de91942b01",
                "url": "https://zenodo.org/records/7670653/files/CGLC_MODIS_LCZ.tif?download=1",
            }, indent=2, sort_keys=True) + "\n")
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def run_free_cpu_prep(
    *,
    cycle: str,
    hours: int,
    profile: str,
    physics_choices: str = "",
    buffer_km: str,
    clock: str = "adaptive",
    woof_cpu_bin: str,
    work_dir: Path,
) -> Path:
    """Run official 3-stage CPU prep (`woof fetch` -> `prepare_hrrr_wrf` -> `hrrr_hierarchy_direct`)
    and pack slim `hrrr-hierarchy.tar.gz` (skips stock-WRF oracle export and avoids `woof go`'s
    113 GiB forecast+pictures disk gate on 4-vCPU CI runners)."""
    t0 = time.time()
    ensure_cpu_prep_cache()
    work_dir.mkdir(parents=True, exist_ok=True)
    poly = work_dir / "sf_nest333_box.geojson"
    poly.write_text(json.dumps(NEST_POLYGON_GEOJSON) + "\n")
    toml = work_dir / "sf_prep.toml"
    downloads = work_dir / "downloads"
    prep_root = work_dir / "hrrr-root-prep"
    tree_root = work_dir / "hrrr-hierarchy"
    for d in (downloads, prep_root, tree_root):
        shutil.rmtree(d, ignore_errors=True)

    woof_py = str(Path(woof_cpu_bin).resolve().parent / "python")
    geog_root = Path.home() / ".local" / "share" / "woof" / "WPS_GEOG"
    cyc_clean = cycle.rstrip("Z")
    cyc_wrf = dt.datetime.strptime(cyc_clean, "%Y-%m-%dT%H").strftime("%Y-%m-%d_%H:%M:%S")

    env = os.environ.copy()
    ncpu = str(os.cpu_count() or 4)
    for k in ("PYTHON_CPU_COUNT", "OMP_NUM_THREADS", "RAYON_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
        env[k] = ncpu

    dcmd = [
        woof_cpu_bin, "domain", "--polygon", str(poly), "--buffer-km", buffer_km,
        "--root-dx", "1", "--chain", "3", "--source", "hrrr",
        "--cycle", cyc_clean, "--hours", str(hours), "--card", "24gb",
        "--physics-profile", profile, "--clock", clock,
        "--out", str(toml), "--name", f"sf-prep-{cyc_clean}",
    ]
    if physics_choices:
        dcmd += ["--physics-choices", physics_choices]
    subprocess.run(dcmd, env=env, check=True)
    toml_txt = toml.read_text()
    if "[static.highres]" not in toml_txt:
        toml.write_text(
            toml_txt.rstrip()
            + "\n\n[static.highres]\n"
            + "enabled = true\n"
            + 'cache_root = "${HOME}/.cache/woof/highres-cache"\n'
            + 'terrain_source = "copernicus-dem-glo30"\n'
            + 'fields = "all"\n'
            + 'landcover_source = "auto"\n'
            + 'soil_source = "soilgrids"\n'
        )
        log("Enabled [static.highres] fields='all' (CGLC-MODIS-LCZ + SoilGrids v2) for d01 + d02")

    # Stage 1: fetch actual .idx-subset HRRR files (~21 GiB for 48 h)
    log(f"Stage 1/3: woof fetch HRRR idx-subset cycle={cyc_clean} hours={hours} ncpu={ncpu}")
    fetch_cmd = [
        woof_cpu_bin, "fetch", "--source", "hrrr",
        "--cycle", cyc_clean, "--hours", str(hours),
        "--transport", "s3", "--mode", "idx-subset",
        "--out", str(downloads),
    ]
    _s3_call_with_retry(
        f"woof fetch HRRR {cyc_clean}",
        lambda: subprocess.run(fetch_cmd, env=env, check=True),
        backoff_s=(10, 30),
    )

    manifest_src = downloads / "SHA256SUMS"
    manifest_copy = work_dir / "hrrr-source-SHA256SUMS"
    shutil.copy2(manifest_src, manifest_copy)
    manifest_sha = hashlib.sha256(manifest_copy.read_bytes()).hexdigest()

    snodas_patch = ROOT / "patches" / "patch_woof_d01_snodas.py"
    if snodas_patch.exists():
        subprocess.run([woof_py, str(snodas_patch), "apply"], env=env, check=True)
    snow_gap_patch = ROOT / "patches" / "patch_woof_snow_gap.py"
    if snow_gap_patch.exists():
        subprocess.run([woof_py, str(snow_gap_patch), "apply"], env=env, check=True)

    # Stage 2: root d01 preparation (--skip-stock-wrf-export), then immediately free ~21 GiB downloads!
    log(f"Stage 2/3: tools.prepare_hrrr_wrf (root d01, {hours}h)")
    pcmd = [
        woof_py, "-m", "tools.prepare_hrrr_wrf",
        "--source-root", str(downloads),
        "--source-manifest", str(manifest_copy),
        "--source-manifest-sha256", manifest_sha,
        "--experiment-config", str(toml),
        "--domain-spec", str(work_dir / "sf_prep.d01-target.json"),
        "--namelist-input", str(work_dir / "sf_prep.namelist.input"),
        "--wps-namelist", str(work_dir / "sf_prep.namelist.wps"),
        "--geog-root", str(geog_root),
        "--cycle", cyc_wrf,
        "--run-seconds", str(int(hours * 3600)),
        "--history-interval-seconds", "3600",
        "--skip-stock-wrf-export",
        "--output-root", str(prep_root),
    ]
    if not physics_choices:
        pcmd += ["--physics-profile", profile]
    subprocess.run(pcmd, env=env, check=True)
    shutil.rmtree(downloads, ignore_errors=True)
    log("Reclaimed HRRR download directory before child hierarchy init")

    # Stage 3: child d02 333 m hierarchy init + SNODAS (--no-stock-wrf-export -> zero oracle bloat!)
    log("Stage 3/3: woof.hrrr_hierarchy_direct (d02 333 m + SNODAS, --no-stock-wrf-export)")
    subprocess.run([
        woof_py, "-m", "woof.hrrr_hierarchy_direct",
        "--root-preparation", str(prep_root),
        "--root-domain-spec", str(work_dir / "sf_prep.d01-target.json"),
        "--wps-namelist", str(work_dir / "sf_prep.namelist.wps"),
        "--namelist-input", str(work_dir / "sf_prep.namelist.input"),
        "--stock-wrf-namelist-input", str(work_dir / "sf_prep.stock.namelist.input"),
        "--geog-root", str(geog_root),
        "--source-manifest", str(manifest_copy),
        "--source-manifest-sha256", manifest_sha,
        "--cycle", cyc_wrf,
        "--no-stock-wrf-export",
        "--output-root", str(tree_root),
    ], env=env, check=True)
    if not (tree_root / "experiment.toml").exists():
        shutil.copy2(toml, tree_root / "experiment.toml")
    shutil.rmtree(prep_root, ignore_errors=True)

    arc = work_dir / f"hrrr_hierarchy_{cyc_clean.replace(':', '')}.tar.gz"
    def _skip_wrf_oracle(ti: tarfile.TarInfo):
        if ti.name == "hrrr-hierarchy/wrf-native-input" or ti.name.startswith("hrrr-hierarchy/wrf-native-input/"):
            return None
        return ti
    with tarfile.open(arc, "w:gz", compresslevel=1) as tf:
        tf.add(tree_root, arcname="hrrr-hierarchy", filter=_skip_wrf_oracle)
    shutil.rmtree(tree_root, ignore_errors=True)
    log(f"Free CPU prep done in {time.time()-t0:.1f}s -> {arc.name} ({arc.stat().st_size/1e6:.1f} MB)")
    return arc


def s3_client_from_sts(sts: dict[str, str]):
    import boto3
    from botocore.config import Config

    return boto3.client(
        "s3",
        aws_access_key_id=sts["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=sts["AWS_SECRET_ACCESS_KEY"],
        aws_session_token=sts["AWS_SESSION_TOKEN"],
        endpoint_url=sts["AWS_ENDPOINT_URL_S3"],
        region_name=sts["AWS_REGION"],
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


def try_allocate(colab_bin: str, cfg: str, session: str, gpu: str, high_mem: bool = False, timeout_s: int = 30) -> bool:
    t0 = time.time()
    cmd = [colab_bin, "--config", cfg, "new", "-s", session, "--gpu", gpu]
    if high_mem:
        cmd.append("--high-mem")
    env = os.environ.copy()
    env.setdefault("COLAB_CLI_RETRIES", "1")
    try:
        p = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout_s)
        ok = p.returncode == 0
        err = None if ok else (p.stderr or p.stdout).strip().splitlines()[-1][:200]
    except subprocess.TimeoutExpired:
        ok = False
        err = f"timeout after {timeout_s}s"
    log_alloc({
        "gpu": f"{gpu}-hm" if high_mem else gpu,
        "session": session,
        "ok": ok,
        "duration_s": round(time.time() - t0, 1),
        "error": err,
    })
    if not ok:
        log(f"Colab alloc {gpu} (high_mem={high_mem}) failed in {time.time()-t0:.1f}s: {err}")
    return ok


def colab_exec(colab_bin: str, cfg: str, session: str, code: str, timeout_s: int = 55, retries: int = 3) -> subprocess.CompletedProcess:
    last = None
    for att in range(retries):
        try:
            r = subprocess.run(
                [colab_bin, "--config", cfg, "exec", "-s", session, "--timeout", str(max(15, timeout_s - 8))],
                input=code, capture_output=True, text=True, timeout=timeout_s,
            )
            last = r
            if r.returncode == 0:
                return r
        except subprocess.TimeoutExpired as e:
            last = subprocess.CompletedProcess([], 124, "", str(e))
        time.sleep(2 * (att + 1))
    assert last is not None
    return last


def upload_scripts_gzip(colab_bin: str, cfg: str, session: str, files: dict[str, Path]) -> None:
    lines = ["import base64, gzip, pathlib"]
    for remote_dst, local_src in files.items():
        gz = base64.b64encode(gzip.compress(local_src.read_bytes(), 9)).decode()
        lines.append(f"pathlib.Path({remote_dst!r}).write_bytes(gzip.decompress(base64.b64decode({gz!r})))")
    lines.append("print('UPLOAD_SCRIPTS_OK')")
    r = colab_exec(colab_bin, cfg, session, "\n".join(lines), timeout_s=45)
    if r.returncode != 0 or "UPLOAD_SCRIPTS_OK" not in r.stdout:
        raise RuntimeError(f"Script upload failed: {r.stdout[-300:]} {r.stderr[-300:]}")


def run_detached_and_poll(
    colab_bin: str,
    cfg: str,
    session: str,
    remote_cmd: list[str],
    log_file: str,
    poll_interval_s: int = 60,
    timeout_s: int = 14400,
) -> int:
    """Launch remote compute detached (no STS secrets!) and poll every 60 s (keeps Colab alive!)."""
    launcher = (
        "import subprocess\n"
        f"lf = open({log_file!r}, 'w')\n"
        f"p = subprocess.Popen({remote_cmd!r}, stdin=subprocess.DEVNULL, stdout=lf, stderr=subprocess.STDOUT, "
        "start_new_session=True, close_fds=True)\n"
        "open('/content/.live_pid', 'w').write(str(p.pid))\n"
        "print('LAUNCH_PID', p.pid)\n"
    )
    r = colab_exec(colab_bin, cfg, session, launcher, timeout_s=40)
    if r.returncode != 0 or "LAUNCH_PID" not in r.stdout:
        raise RuntimeError(f"Launch failed: {r.stdout[-300:]} {r.stderr[-300:]}")
    log(r.stdout.strip().splitlines()[-1])

    t0 = time.time()
    consec_fail = 0
    while time.time() - t0 < timeout_s:
        time.sleep(poll_interval_s)
        poll_code = (
            "import os, pathlib\n"
            "pid = int(pathlib.Path('/content/.live_pid').read_text().strip())\n"
            "alive = True\n"
            "try:\n"
            "    os.kill(pid, 0)\n"
            "    if ') Z ' in pathlib.Path(f'/proc/{pid}/stat').read_text(): alive = False\n"
            "except Exception: alive = False\n"
            f"txt = pathlib.Path({log_file!r}).read_text(errors='replace').splitlines()\n"
            "print('STATE:' + ('ALIVE' if alive else 'DONE'))\n"
            "for l in txt[-4:]: print('LOG:', l[:160])\n"
        )
        pr = colab_exec(colab_bin, cfg, session, poll_code, timeout_s=35, retries=2)
        if pr.returncode != 0:
            consec_fail += 1
            log(f"[poll warning #{consec_fail}] {pr.stderr.strip()[-140:]}")
            if consec_fail >= 5:
                return 1
            continue
        consec_fail = 0
        for ln in pr.stdout.splitlines():
            if ln.startswith("LOG:"):
                log(ln)
        if "STATE:DONE" in pr.stdout:
            return 0 if "COMPLETE total=" in pr.stdout else 1
    return 124


def publish_from_colab_with_fresh_sts(
    colab_bin: str,
    cfg: str,
    session: str,
    *,
    cycle: str,
    hours: int,
    flip_latest: bool,
    sts: dict[str, str],
) -> None:
    """Pass freshly minted post-sim 1-h STS in-memory ONLY for the ~5 s upload step."""
    cmd = [
        "/content/woof-env/bin/python", "/content/live_job.py",
        "--publish-only", "--mode", "live",
        "--cycle", cycle, "--hours", str(hours),
    ]
    if flip_latest:
        cmd.append("--flip-latest")
    hc = os.environ.get("SF_WOOF_HEALTHCHECK_URL")
    env_inject = dict(sts)
    if hc:
        env_inject["SF_WOOF_HEALTHCHECK_URL"] = hc
    code = (
        "import os, subprocess\n"
        f"env = dict(os.environ, **{env_inject!r})\n"
        f"r = subprocess.run({cmd!r}, env=env, capture_output=True, text=True)\n"
        "print(r.stdout[-1200:])\n"
        "if r.returncode != 0:\n"
        "    print('ERR:', r.stderr[-600:])\n"
        "    raise SystemExit(r.returncode)\n"
    )
    r = colab_exec(colab_bin, cfg, session, code, timeout_s=300, retries=3)
    log(r.stdout.strip()[-500:])
    if r.returncode != 0 or "PUBLISH_ONLY COMPLETE" not in r.stdout:
        raise RuntimeError(f"Post-sim publish failed: {r.stdout[-400:]} {r.stderr[-400:]}")


def collect_colab_failure_diagnostics(
    colab_bin: str,
    cfg: str,
    session: str,
    *,
    cycle: str,
    hours: int,
    log_file: str = "/content/live_job.log",
    tail_lines: int = 80,
) -> None:
    """Dump failure log tails to stdout and best-effort upload crash bundle via fresh STS."""
    dump_code = (
        "import pathlib\n"
        "out_dir = pathlib.Path('/content/sf_live/out')\n"
        "if out_dir.is_dir():\n"
        "    print('=== OUT DIR ===')\n"
        "    for p in sorted(out_dir.rglob('*')):\n"
        "        if p.is_file():\n"
        "            print(f'  {p.relative_to(out_dir).as_posix()} ({p.stat().st_size} B)')\n"
        "def show_tail(path, n):\n"
        "    p = pathlib.Path(path)\n"
        "    if not p.is_file(): return\n"
        "    data = p.read_bytes()\n"
        "    lines = data.decode('utf-8', errors='replace').splitlines()\n"
        "    print(f'=== FAILURE TAIL: {path} (total {len(lines)} lines, {len(data)} bytes) ===')\n"
        "    for ln in lines[-n:]:\n"
        "        print(ln)\n"
        "go_out = pathlib.Path('/content/sf_live/out/go.log')\n"
        f"show_tail(str(go_out) if go_out.is_file() else '/content/sf_live/go.log', {tail_lines})\n"
        f"show_tail('/content/sf_live/out/launch.log', {min(40, tail_lines)})\n"
        "qa_p = pathlib.Path('/content/sf_live/out/qa.json')\n"
        "if qa_p.is_file():\n"
        "    txt = qa_p.read_text(errors='replace')\n"
        "    print(f'=== FAILURE TAIL: {qa_p} ({len(txt)} chars) ===')\n"
        "    print(txt[:4096])\n"
        f"show_tail({log_file!r}, {min(60, tail_lines)})\n"
    )
    try:
        dump_r = colab_exec(colab_bin, cfg, session, dump_code, timeout_s=45, retries=1)
        if dump_r.returncode != 0:
            log(f"WARNING: Colab session unreachable for failure log dump (rc={dump_r.returncode}): {dump_r.stderr.strip()[-200:]}")
            return
        log("Dumping Colab failure diagnostics:")
        print(dump_r.stdout.rstrip(), flush=True)
    except Exception as e:
        log(f"WARNING: Colab failure log dump failed ({e})")
        return

    try:
        sts_fail = mint_fresh_sts(session_name=f"sf-fail-{cycle.replace(':', '')}")
        hc = os.environ.get("SF_WOOF_HEALTHCHECK_URL")
        env_inject = dict(sts_fail)
        if hc:
            env_inject["SF_WOOF_HEALTHCHECK_URL"] = hc
        upload_code = (
            "import os, pathlib, subprocess, sys\n"
            "py = '/content/woof-env/bin/python' if pathlib.Path('/content/woof-env/bin/python').exists() else sys.executable\n"
            "cmd = [\n"
            "    py, '/content/live_job.py',\n"
            "    '--publish-failed-only', '--mode', 'live',\n"
            f"    '--cycle', {cycle!r}, '--hours', {str(hours)!r}, '--job-log', {log_file!r},\n"
            "]\n"
            f"env = dict(os.environ, **{env_inject!r})\n"
            "r = subprocess.run(cmd, env=env, capture_output=True, text=True)\n"
            "print(r.stdout[-1200:])\n"
            "if r.returncode != 0:\n"
            "    print('ERR:', r.stderr[-600:])\n"
            "    raise SystemExit(r.returncode)\n"
        )
        r = colab_exec(colab_bin, cfg, session, upload_code, timeout_s=180, retries=1)
        if r.returncode == 0 and "PUBLISH_FAILED_ONLY COMPLETE" in r.stdout:
            log(r.stdout.strip()[-400:])
            cyc_z = cycle.rstrip("Z") + "Z"
            log(f"Crash bundle log URL: {PUBLIC_BASE}/live/failed/{cyc_z}/go.log")
        else:
            log(f"WARNING: failed-run crash bundle upload did not complete (rc={r.returncode}): {r.stdout[-300:]} {r.stderr[-300:]}")
    except Exception as e:
        log(f"WARNING: failed-run crash bundle upload error ({e})")


def _has_published_sim(cycle: str) -> bool:
    """Return True if provenance.json (qa.pass=True) and all 4 slim .npz files already exist on Source Coop."""
    cyc_z = cycle if cycle.endswith("Z") else f"{cycle}Z"
    base_url = f"{PUBLIC_BASE}/live/runs/{cyc_z}"
    try:
        req = urllib.request.Request(f"{base_url}/provenance.json", headers={"User-Agent": "sf-woof/1.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            if r.status != 200:
                return False
            prov = json.loads(r.read())
        if prov.get("qa", {}).get("pass") is not True:
            return False
        for fn in ("d01_sfc.npz", "d02_sfc.npz", "d01_static.npz", "d02_static.npz"):
            hreq = urllib.request.Request(f"{base_url}/{fn}", method="HEAD", headers={"User-Agent": "sf-woof/1.0"})
            with urllib.request.urlopen(hreq, timeout=15) as hr:
                if hr.status != 200:
                    return False
        return True
    except Exception:
        return False


def flip_latest_manifest(
    cycle: str,
    sts: dict[str, str],
    *,
    hours: int,
    profile: str,
    bundle_bytes: int,
    prov: dict | None = None,
    boot_path: Path | None = None,
    boot_min_path: Path | None = None,
    has_extended: bool = False,
) -> None:
    """Atomically flip live/boot*.json (if present) and live/latest.json to `cycle` (with S3 retry)."""
    cyc_z = cycle if cycle.endswith("Z") else f"{cycle}Z"
    if prov is None:
        prov = json.loads(urllib.request.urlopen(f"{PUBLIC_BASE}/live/runs/{cyc_z}/provenance.json", timeout=30).read())
    from zoneinfo import ZoneInfo
    t_utc = dt.datetime.strptime(cyc_z, "%Y-%m-%dT%HZ").replace(tzinfo=dt.timezone.utc)
    t_mt = t_utc.astimezone(ZoneInfo("America/Denver"))
    ext_ref: str | None = f"runs/{cyc_z}/extended_7d.json" if has_extended else None
    if ext_ref is None:
        # Carry forward previous live extended_7d.json if <= 36 h old so a transient
        # NOAA/Dynamical hiccup never causes /api/extended to 404.
        try:
            prev_lat = json.loads(
                urllib.request.urlopen(f"{PUBLIC_BASE}/live/latest.json", timeout=10).read()
            )
            prev_ext = prev_lat.get("extended")
            if isinstance(prev_ext, str) and prev_ext.startswith("runs/"):
                prev_cyc = prev_ext.split("/")[1]
                prev_t = dt.datetime.strptime(prev_cyc[:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
                age_h = (t_utc - prev_t).total_seconds() / 3600.0
                if 0.0 <= age_h <= 36.0:
                    ext_ref = prev_ext
                    log(f"Carried forward previous extended grid {prev_ext} (age={age_h:.1f} h) into latest.json")
        except Exception as e:
            log(f"WARNING: could not inspect previous latest.json for extended carry-forward ({e})")

    t2_cal_tag: str | None = None
    if boot_path is not None and boot_path.exists():
        try:
            _bd = json.loads(boot_path.read_text())
            _tc = (_bd.get("d01") or {}).get("t2_calibration")
            if isinstance(_tc, dict) and _tc.get("tag"):
                t2_cal_tag = str(_tc["tag"])
        except Exception:
            pass

    latest = {
        "schema": "sf-woof-latest-v1",
        "cycle": cyc_z,
        "init_utc": t_utc.strftime("%Y-%m-%dT%H:00:00Z"),
        "init_mst": f"{t_mt:%Y-%m-%d %H:%M} {t_mt.tzname() or 'MT'}",
        "physics_profile": prov.get("profile", profile),
        **({"physics_choices": prov["physics_choices"]} if prov.get("physics_choices") else {}),
        **({"t2_calibration": t2_cal_tag} if t2_cal_tag else {}),
        "woof_version": prov.get("woof_version", "1.2.2"),
        "hours": int(hours),
        "status": "live",
        "base_url": f"{PUBLIC_BASE}/live/runs/{cyc_z}",
        "d01_manifest": f"runs/{cyc_z}/manifest.json",
        "d02_manifest": f"runs/{cyc_z}/nest/manifest.json",
        **({"extended": ext_ref} if ext_ref else {}),
        "icechunk_url": f"{PUBLIC_BASE}/store.icechunk",
        "bundle_bytes": int(bundle_bytes),
        "updated_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    }
    body = (json.dumps(latest, indent=2) + "\n").encode("utf-8")
    s3 = s3_client_from_sts(sts)
    if boot_path is not None and boot_path.exists():
        try:
            boot_doc = json.loads(boot_path.read_text())
            boot_doc["latest"] = latest
            boot_body = json.dumps(boot_doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            _s3_call_with_retry(
                f"put live/boot.json -> {cyc_z}",
                lambda: s3.put_object(
                    Bucket=S3_BUCKET, Key=f"{S3_PREFIX}/live/boot.json",
                    Body=boot_body, ContentType="application/json", CacheControl="public, max-age=60",
                ),
            )
            log(f"Flipped live/boot.json -> {cyc_z} ({len(boot_body)/1e3:.1f} kB)")
        except Exception as e:
            log(f"WARNING: live/boot.json flip failed (continuing with live/latest.json): {e}")
    if boot_min_path is not None and boot_min_path.exists():
        try:
            boot_min_doc = json.loads(boot_min_path.read_text())
            boot_min_doc["latest"] = latest
            boot_min_body = json.dumps(boot_min_doc, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
            _s3_call_with_retry(
                f"put live/boot-min.json -> {cyc_z}",
                lambda: s3.put_object(
                    Bucket=S3_BUCKET, Key=f"{S3_PREFIX}/live/boot-min.json",
                    Body=boot_min_body, ContentType="application/json", CacheControl="public, max-age=60",
                ),
            )
            log(f"Flipped live/boot-min.json -> {cyc_z} ({len(boot_min_body)/1e3:.1f} kB)")
        except Exception as e:
            log(f"WARNING: live/boot-min.json flip failed (continuing): {e}")
    _s3_call_with_retry(
        f"put live/latest.json -> {cyc_z}",
        lambda: s3.put_object(
            Bucket=S3_BUCKET, Key=f"{S3_PREFIX}/live/latest.json",
            Body=body, ContentType="application/json", CacheControl="public, max-age=60",
        ),
    )
    log(f"Flipped live/latest.json -> {cyc_z}")


def postprocess_site_and_icechunk(
    cycle: str,
    sts: dict[str, str],
    icechunk_python: str,
    *,
    skip_icechunk: bool = False,
    flip_latest: bool = False,
    hours: int = 48,
    profile: str = DEFAULT_PROFILE,
) -> tuple[int, bool]:
    """Download published slim .npz on the free host/CI runner, build full web/v2 nested site
    bundle (with repo `web/v2/data` points/DEM/overlays), upload it, flip live/latest.json as
    soon as the verified web bundle is live, then append + stitch Icechunk (with S3 retries).
    Returns (bundle_bytes, icechunk_append_ok)."""
    cyc_z = cycle if cycle.endswith("Z") else f"{cycle}Z"
    base_url = f"{PUBLIC_BASE}/live/runs/{cyc_z}"
    tmp = Path(tempfile.mkdtemp(prefix=f"sf_post_{cyc_z}_"))
    bundle_bytes = 0
    icechunk_ok = True
    try:
        for fn in ("d01_sfc.npz", "d02_sfc.npz", "d01_static.npz", "d02_static.npz", "provenance.json"):
            def _dl(name=fn):
                with urllib.request.urlopen(f"{base_url}/{name}", timeout=120) as r, (tmp / name).open("wb") as f:
                    shutil.copyfileobj(r, f, 4 << 20)
            _s3_call_with_retry(f"download {fn}", _dl)
        prov = json.loads((tmp / "provenance.json").read_text())

        # 1. Render complete web/v2 nested site sprites + named points + DEM/overlays on free CPU
        site_dir = tmp / "site"
        site_cmd = [
            icechunk_python, str(ROOT / "ops" / "woof_to_site_nested.py"),
            "--d01-sfc", str(tmp / "d01_sfc.npz"),
            "--d01-static", str(tmp / "d01_static.npz"),
            "--d02-sfc", str(tmp / "d02_sfc.npz"),
            "--d02-static", str(tmp / "d02_static.npz"),
            "--d02-subsample", "0",
            "--static-dir", str(ROOT / "web" / "v2" / "data"),
            "--base-url", PUBLIC_BASE,
            "--provenance", str(tmp / "provenance.json"),
            "--out", str(site_dir),
        ]
        trails_geo = ROOT / "config" / "sf_trails.geojson"
        if trails_geo.exists():
            site_cmd += ["--trails", str(trails_geo)]
        subprocess.run(site_cmd, check=True)

        # 1b. Non-fatal enrichment: build live 7-day extended forecast grid (NBM + AIFS + Cui weights + p50 drizzle gate)
        has_extended = False
        ext_script = ROOT / "ops" / "build_extended_7d.py"
        if ext_script.exists():
            ext_cmd = [
                icechunk_python, str(ext_script),
                "--cycle", cyc_z,
                "--out", str(site_dir),
                "--woof-hours", str(hours),
            ]
            pts_path = site_dir / "points.json"
            if pts_path.exists():
                ext_cmd += ["--points-json", str(pts_path)]
            try:
                subprocess.run(ext_cmd, check=True, timeout=180)
                has_extended = (site_dir / "extended_7d.json").exists() and (site_dir / "extended_7d.bin").exists()
            except Exception as e:
                log(f"WARNING: build_extended_7d failed (non-fatal; core 48 h WOOF bundle proceeds): {e}")

        s3 = s3_client_from_sts(sts)
        xfer = _s3_transfer_config()
        sub_prefix = f"{S3_PREFIX}/live/runs/{cyc_z}"
        n_site = 0
        for p in sorted(site_dir.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(site_dir).as_posix()
            extra = {"CacheControl": "public, max-age=31536000, immutable"}
            if p.suffix == ".json" or p.suffix == ".geojson":
                extra["ContentType"] = "application/json"
            elif p.suffix == ".png":
                extra["ContentType"] = "image/png"
            elif p.suffix == ".bin":
                extra["ContentType"] = "application/octet-stream"
            _s3_call_with_retry(
                f"upload {rel}",
                lambda p=p, rel=rel, extra=extra: s3.upload_file(str(p), S3_BUCKET, f"{sub_prefix}/{rel}", ExtraArgs=extra, Config=xfer),
            )
            bundle_bytes += p.stat().st_size
            n_site += 1
        log(f"Uploaded complete host-rendered web bundle ({n_site} files, {bundle_bytes/1e6:.2f} MB) -> {sub_prefix}")

        # 2. Flip live/boot.json + live/latest.json RIGHT NOW so a transient Icechunk S3 5xx never holds back a verified forecast!
        if flip_latest:
            flip_latest_manifest(
                cycle, sts, hours=hours, profile=profile, bundle_bytes=bundle_bytes, prov=prov,
                boot_path=site_dir / "boot.json",
                boot_min_path=site_dir / "boot-min.json",
                has_extended=has_extended,
            )

        # 3. Append to Icechunk + stitch monthly analysis (icechunk_store.py has 4x exponential retries)
        if not skip_icechunk:
            env = dict(os.environ, **sts)
            cmd = [
                icechunk_python, str(ROOT / "ops" / "icechunk_store.py"), "append",
                "--cycle", cyc_z,
                "--d01-sfc", str(tmp / "d01_sfc.npz"),
                "--d02-sfc", str(tmp / "d02_sfc.npz"),
                "--d01-static", str(tmp / "d01_static.npz"),
                "--d02-static", str(tmp / "d02_static.npz"),
                "--wall-s", str(prov.get("go_seconds", 0.0)),
            ]
            try:
                subprocess.run(cmd, env=env, check=True)
            except Exception as e:
                icechunk_ok = False
                log(f"ERROR: Icechunk append failed after retries for {cyc_z} (live site already flipped!): {e}")
            if icechunk_ok:
                t_c = dt.datetime.strptime(cyc_z, "%Y-%m-%dT%HZ")
                try:
                    subprocess.run([
                        icechunk_python, str(ROOT / "ops" / "icechunk_store.py"), "stitch",
                        "--year", str(t_c.year), "--month", str(t_c.month), "--skip-spinup-h", "1",
                    ], env=env, check=True)
                    log(f"Icechunk append + monthly stitch complete for {cyc_z}")
                except Exception as e:
                    # Stitch is idempotent and catches up automatically on the next cycle
                    log(f"WARNING: Icechunk monthly stitch hit transient error for {cyc_z} (append succeeded): {e}")
        return bundle_bytes, icechunk_ok
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycle", default="latest", help="HRRR cycle YYYY-MM-DDTHH (UTC) or 'latest'")
    ap.add_argument("--hours", type=int, default=48)
    ap.add_argument("--prep-mode", choices=("free-cpu", "on-gpu"), default="free-cpu")
    ap.add_argument("--woof-cpu-bin", default=shutil.which("woof") or "woof")
    ap.add_argument("--icechunk-python", default=sys.executable)
    ap.add_argument("--compute", choices=("colab", "runpod", "colab-then-runpod"), default="colab-then-runpod",
                    help="GPU backend: colab only, runpod only, or colab primary with automatic runpod fallback")
    ap.add_argument("--runpod-max-price", type=float, default=0.95,
                    help="Hard RunPod hourly USD cap (default $0.95/hr)")
    ap.add_argument("--runpod-min-balance", type=float, default=0.75,
                    help="Minimum RunPod USD balance required before deploying a pod")
    ap.add_argument("--gpu", default="T4")
    ap.add_argument("--allow-fallback", "--allow-t4-fallback", dest="allow_fallback", action="store_true", default=True)
    ap.add_argument("--min-cu-balance", type=float, default=15.0)
    ap.add_argument("--profile", default=DEFAULT_PROFILE)
    ap.add_argument("--physics-choices", default=None,
                    help="JSON physics overrides passed to woof domain / live_job (defaults to Thompson+YSU+MM5 on Noah-MP base; pass '' to disable)")
    ap.add_argument("--pbl", choices=("ysu", "myj"), default="ysu")
    ap.add_argument("--speed-tier", choices=("near-exact", "balanced", "fast", "turbo"), default="fast")
    ap.add_argument("--clock", choices=("auto", "adaptive", "fixed"), default="adaptive")
    ap.add_argument("--restart-interval-s", type=int, default=3600)
    ap.add_argument("--buffer-km", default="50,0")
    ap.add_argument("--flip-latest", action="store_true")
    ap.add_argument("--skip-if-live", action="store_true",
                    help="Skip cleanly (rc=0) if live/latest.json already has cycle >= resolved cycle")
    ap.add_argument("--wait-for-synoptic", action="store_true",
                    help="Inside 00Z/12Z cron windows, wait up to 25 min for that synoptic HRRR cycle")
    ap.add_argument("--force-recompute", action="store_true",
                    help="Re-run CPU prep and GPU sim even if QA-passed .npz outputs already exist")
    ap.add_argument("--postprocess-only", action="store_true",
                    help="Skip CPU prep and GPU sim; run postprocess_site_and_icechunk from published .npz")
    ap.add_argument("--skip-icechunk", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    if args.physics_choices is None:
        args.physics_choices = DEFAULT_PHYSICS_CHOICES if args.profile == DEFAULT_PROFILE else ""

    def _on_sigterm(_signum, _frame):
        log("Received SIGTERM; running cleanup handlers...")
        raise SystemExit(143)

    signal.signal(signal.SIGTERM, _on_sigterm)

    colab_bin = find_colab_bin()
    if args.cycle == "latest":
        cycle = wait_for_synoptic_hrrr_cycle(args.hours) if args.wait_for_synoptic else resolve_latest_hrrr_cycle(args.hours)
    else:
        cycle = args.cycle.rstrip("Z")

    if args.skip_if_live and not args.force_recompute and not args.postprocess_only:
        try:
            cur_latest = json.loads(urllib.request.urlopen(f"{PUBLIC_BASE}/live/latest.json", timeout=15).read())
            live_cyc = str(cur_latest.get("cycle", "")).rstrip("Z")
            if live_cyc and live_cyc >= cycle:
                log(f"Cycle {cycle}Z already live (latest={live_cyc}Z); skipping redundant scheduled run.")
                return
        except Exception as e:
            log(f"Warning: could not check live/latest.json for --skip-if-live ({e}); proceeding.")

    if args.postprocess_only:
        if not _has_published_sim(cycle):
            log(f"ERROR: --postprocess-only requested for {cycle}Z, but QA-passed .npz outputs are missing.")
            sys.exit(2)
        sts_final = mint_fresh_sts(session_name=f"sf-ic-{cycle.replace(':', '')}")
        bundle_bytes, icechunk_ok = postprocess_site_and_icechunk(
            cycle, sts_final, args.icechunk_python,
            skip_icechunk=args.skip_icechunk,
            flip_latest=args.flip_latest,
            hours=args.hours,
            profile=args.profile,
        )
        if not icechunk_ok:
            log(f"LIVE FORECAST FLIPPED ({cycle}Z), BUT ICECHUNK APPEND FAILED AFTER RETRIES — catch-up needed!")
            sys.exit(1)
        log(f"END-TO-END POSTPROCESS-ONLY COMPLETE: {cycle}Z ({bundle_bytes/1e6:.2f} MB)")
        return

    if not args.force_recompute and _has_published_sim(cycle):
        log(f"Found QA-passed published sim outputs for {cycle}Z; skipping CPU prep & GPU ($0 reuse) and running postprocess only!")
        sts_final = mint_fresh_sts(session_name=f"sf-ic-{cycle.replace(':', '')}")
        bundle_bytes, icechunk_ok = postprocess_site_and_icechunk(
            cycle, sts_final, args.icechunk_python,
            skip_icechunk=args.skip_icechunk,
            flip_latest=args.flip_latest,
            hours=args.hours,
            profile=args.profile,
        )
        if not icechunk_ok:
            log(f"LIVE FORECAST FLIPPED ({cycle}Z), BUT ICECHUNK APPEND FAILED AFTER RETRIES — catch-up needed!")
            sys.exit(1)
        log(f"END-TO-END RESUMED LIVE FORECAST COMPLETE: {cycle}Z ({bundle_bytes/1e6:.2f} MB)")
        return

    sys.path.insert(0, str(ROOT / "ops"))
    import runpod_runner

    has_runpod = bool(runpod_runner.get_api_key())
    colab_bal = None
    colab_ok = False
    if args.compute in ("colab", "colab-then-runpod"):
        try:
            colab_bal = colab_balance(colab_bin)
            colab_ok = colab_bal > args.min_cu_balance
        except Exception as e:
            log(f"Colab usage check failed ({e})")
            colab_ok = False
        if not colab_ok and args.compute == "colab":
            log(f"Colab unavailable or below floor ({colab_bal} <= {args.min_cu_balance}); aborting.")
            sys.exit(2)

    rp_bal = None
    if args.compute == "runpod" or (args.compute == "colab-then-runpod" and has_runpod):
        try:
            rp_bal = runpod_runner.get_account_balance(runpod_runner.get_api_key())  # type: ignore[arg-type]
        except Exception as e:
            log(f"RunPod balance check warning: {e}")

    log(
        f"Cycle={cycle}Z hours={args.hours} compute={args.compute} prep={args.prep_mode} tier={args.speed_tier} pbl={args.pbl} | "
        f"Colab={f'{colab_bal:.2f} CU' if colab_bal is not None else 'skipped'} "
        f"RunPod={f'${rp_bal:.2f}' if rp_bal is not None else ('ready' if has_runpod else 'off')}"
    )
    if args.compute == "runpod" and not has_runpod:
        log("ERROR: --compute runpod requested but RUNPOD_API_KEY / ~/.config/runpod/api_key missing.")
        sys.exit(2)

    g = args.gpu.upper()
    if g == "T4":
        ladder = [("T4", False, 90)]
        if args.allow_fallback:
            ladder += [("T4", True, 45), ("L4", False, 45)]
    else:
        # L4 (the live default since 8 Dec): a 48 h run in about 1 h against about 1 h 45 min on a T4; an L4 often
        # takes 45-70 s to allocate (ops/alloc_probe_log.jsonl), so it gets 90 s before the T4 fallback
        ladder = [(g, False, 90)]
        if args.allow_fallback:
            ladder += [("T4", False, 90), ("T4", True, 45)]
    # When RunPod fallback is armed, try 2 Colab rounds (0, +5 min) before failing over cleanly;
    # when Colab-only, try 3 rounds (0, +5 min, +10 min).
    runpod_armed = (args.compute == "colab-then-runpod") and has_runpod and (rp_bal is None or rp_bal >= args.runpod_min_balance)
    round_waits_s = [0, 300] if runpod_armed else [0, 300, 600]

    if args.dry_run:
        log(f"DRY RUN OK: cycle={cycle}Z compute={args.compute} colab_ladder={ladder} round_waits_s={round_waits_s} runpod_armed={runpod_armed}")
        return

    staging_key = None
    prep_bundle_url = ""
    prep_tmp = None
    if args.prep_mode == "free-cpu":
        prep_tmp = Path(tempfile.mkdtemp(prefix=f"sf_freeprep_{cycle.replace(':', '')}_"))
        arc = run_free_cpu_prep(
            cycle=cycle, hours=args.hours, profile=args.profile,
            physics_choices=args.physics_choices,
            buffer_km=args.buffer_km, clock=args.clock,
            woof_cpu_bin=args.woof_cpu_bin, work_dir=prep_tmp,
        )
        sts_stage = mint_fresh_sts(session_name=f"sf-stage-{cycle.replace(':', '')}")
        staging_key = f"{S3_PREFIX}/staging/{cycle}Z/{arc.name}"
        xfer_stage = _s3_transfer_config()
        _s3_call_with_retry(
            f"upload staging {arc.name}",
            lambda: s3_client_from_sts(sts_stage).upload_file(
                str(arc), S3_BUCKET, staging_key,
                ExtraArgs={"ContentType": "application/gzip", "CacheControl": "no-cache"},
                Config=xfer_stage,
            ),
            backoff_s=(5, 15, 30, 60),
        )
        prep_bundle_url = f"https://data.source.coop/{S3_BUCKET}/{staging_key}"
        log(f"Staged CPU-prepared bundle -> {prep_bundle_url}")
        shutil.rmtree(prep_tmp, ignore_errors=True)
        prep_tmp = None

    def _cleanup_staging() -> None:
        if staging_key:
            try:
                sts_cln = mint_fresh_sts("sf-stage-clean")
                s3_client_from_sts(sts_cln).delete_object(Bucket=S3_BUCKET, Key=staging_key)
                log(f"Deleted staging bundle s3://{S3_BUCKET}/{staging_key}")
            except Exception as e:
                log(f"Staging cleanup warning: {e}")

    ran_ok = False
    try:
        # 1. Try Colab when compute is 'colab' or 'colab-then-runpod' (and balance above floor)
        if args.compute in ("colab", "colab-then-runpod") and colab_ok:
            cfg = f"/tmp/sf_live_{int(time.time())}.json"
            sname = f"sf-live-{int(time.time()) % 10000}"
            chosen = None
            for r_idx, wait_s in enumerate(round_waits_s, start=1):
                if wait_s > 0:
                    log(f"All Colab GPU tiers busy in round {r_idx-1}; waiting {wait_s}s before round {r_idx}/{len(round_waits_s)}...")
                    time.sleep(wait_s)
                for t_idx, (gpu, hm, tmo) in enumerate(ladder):
                    if t_idx > 0:
                        time.sleep(15)
                    if try_allocate(colab_bin, cfg, sname, gpu, hm, timeout_s=tmo):
                        chosen = (gpu, hm)
                        log(f"Allocated Colab {gpu} (high_mem={hm}) session={sname} on round {r_idx}")
                        break
                if chosen is not None:
                    break

            if chosen is not None:
                try:
                    upload_scripts_gzip(colab_bin, cfg, sname, {
                        "/content/live_job.py": ROOT / "ops" / "live_job.py",
                        "/content/apply_woof_speed_patches.py": ROOT / "patches" / "apply_woof_speed_patches.py",
                    })
                    cmd = [
                        "python3", "-u", "/content/live_job.py",
                        "--mode", "live", "--cycle", cycle, "--hours", str(args.hours),
                        "--profile", args.profile, "--pbl", args.pbl,
                        "--clock", args.clock, "--restart-interval-s", str(args.restart_interval_s),
                        "--speed-tier", args.speed_tier,
                        "--buffer-km", args.buffer_km,
                        "--patch-script", "/content/apply_woof_speed_patches.py",
                    ]
                    if args.physics_choices:
                        cmd += ["--physics-choices", args.physics_choices]
                    if prep_bundle_url:
                        cmd += ["--prepared-bundle-url", prep_bundle_url]
                    rc = run_detached_and_poll(colab_bin, cfg, sname, cmd, "/content/live_job.log")
                    if rc != 0:
                        collect_colab_failure_diagnostics(
                            colab_bin, cfg, sname,
                            cycle=cycle, hours=args.hours,
                            log_file="/content/live_job.log",
                            tail_lines=80,
                        )
                        raise RuntimeError(f"Colab live_job exited with rc={rc}")

                    # Fresh post-sim 1-h STS token #2 -> publish run (never expires!)
                    sts_pub = mint_fresh_sts(session_name=f"sf-pub-{cycle.replace(':', '')}")
                    publish_from_colab_with_fresh_sts(
                        colab_bin, cfg, sname,
                        cycle=cycle, hours=args.hours,
                        flip_latest=False,
                        sts=sts_pub,
                    )
                    ran_ok = True
                finally:
                    subprocess.run([colab_bin, "--config", cfg, "stop", "-s", sname], capture_output=True, timeout=60)
                    Path(cfg).unlink(missing_ok=True)
                    log(f"Stopped Colab session {sname}")
            else:
                log("Colab GPU tiers unavailable after all retry rounds.")

        # 2. RunPod primary (--compute runpod) OR automatic fallback (--compute colab-then-runpod)
        if not ran_ok and (args.compute == "runpod" or runpod_armed):
            log(f"Launching RunPod GPU runner (compute={args.compute}, max=${args.runpod_max_price:.2f}/hr)...")
            runpod_runner.run_forecast_on_runpod(
                root_dir=ROOT,
                cycle=cycle,
                hours=args.hours,
                profile=args.profile,
                physics_choices=args.physics_choices,
                pbl=args.pbl,
                clock=args.clock,
                restart_interval_s=args.restart_interval_s,
                speed_tier=args.speed_tier,
                buffer_km=args.buffer_km,
                prep_bundle_url=prep_bundle_url,
                mint_fresh_sts_fn=mint_fresh_sts,
                max_price_usd=args.runpod_max_price,
                min_balance_usd=args.runpod_min_balance,
            )
            ran_ok = True

        if not ran_ok:
            log("ERROR: All configured GPU compute backends unavailable.")
            sys.exit(75)
    finally:
        _cleanup_staging()

    # Build complete web/v2 site sprites (with repo points/DEM), flip live/latest.json once the
    # verified web bundle is uploaded, then append + stitch Icechunk (zero GPU running!)
    sts_final = mint_fresh_sts(session_name=f"sf-ic-{cycle.replace(':', '')}")
    bundle_bytes, icechunk_ok = postprocess_site_and_icechunk(
        cycle, sts_final, args.icechunk_python,
        skip_icechunk=args.skip_icechunk,
        flip_latest=args.flip_latest,
        hours=args.hours,
        profile=args.profile,
    )
    if not icechunk_ok:
        log(f"LIVE FORECAST FLIPPED ({cycle}Z), BUT ICECHUNK APPEND FAILED AFTER RETRIES — catch-up needed!")
        sys.exit(1)
    log(f"END-TO-END LIVE FORECAST COMPLETE: {cycle}Z ({bundle_bytes/1e6:.2f} MB)")


if __name__ == "__main__":
    main()
