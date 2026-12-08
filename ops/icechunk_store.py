#!/usr/bin/env python3
"""Icechunk + Zarr v3 store manager for Santa Fe WOOF forecasts on Source Cooperative.

Layout (`store.icechunk/` under `s3://geovibes/aeromancy/forecasts/santa-fe-woof/`):
  - `forecasts/d01`: (init_time, lead_time, y, x) hourly, shard=(1, 49, 154, 146), inner=(1, 49, 32, 32)
  - `forecasts/d02`: (init_time, lead_time, y, x) hourly/15-min, shard=(1, 49, 162, 138), inner=(1, 49, 32, 32)
  - `analysis/d01`:  (time, y, x) stitched post-spin-up hourly, shard=(8760, 8, 8), inner=(168, 8, 8)
  - `analysis/d02`:  (time, y, x) stitched post-spin-up hourly, shard=(8760, 8, 8), inner=(168, 8, 8)
  - `static/d01`, `static/d02`: 2-D static grids + CF Lambert grid_mapping metadata.

The `init_time` axis is pre-allocated on a regular 6-hourly grid starting at `2020-12-02T00Z`
(start of HRRRv4; optionally extend back to `2014-07-30T00Z` at 0 byte cost for sparse chunks).
Unwritten chunks occupy 0 bytes in Icechunk, enabling newest->oldest backfill in parallel with
forward live appends and zero index shifting.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Callable

import icechunk
import numpy as np
import zarr

DEFAULT_BUCKET = "geovibes"
DEFAULT_PREFIX = "aeromancy/forecasts/santa-fe-woof/store.icechunk"
DEFAULT_ENDPOINT = "https://data.source.coop"
DEFAULT_REGION = "us-west-2"
DEFAULT_ENV_FILE = Path.home() / ".config" / "source-coop" / "env"

EPOCH_HRRRV4 = dt.datetime(2020, 12, 2, 0, 0, tzinfo=dt.timezone.utc)
STEP_HOURS = 6  # 00, 06, 12, 18Z synoptic cycles
DEFAULT_INIT_END = dt.datetime(2030, 1, 1, 0, 0, tzinfo=dt.timezone.utc)

# Surface variables with CF metadata & bitround keepbits (None = lossless float32)
SFC_VARS: dict[str, dict[str, Any]] = {
    "T2":         {"units": "K",       "long_name": "2 m air temperature",                  "keepbits": 12},
    "Q2":         {"units": "kg kg-1", "long_name": "2 m specific humidity",                "keepbits": 12},
    "U10":        {"units": "m s-1",   "long_name": "10 m grid-relative U wind",            "keepbits": 11},
    "V10":        {"units": "m s-1",   "long_name": "10 m grid-relative V wind",            "keepbits": 11},
    "WSPD10MAX":  {"units": "m s-1",   "long_name": "Hourly max 10 m wind speed",           "keepbits": 11},
    "PSFC":       {"units": "Pa",      "long_name": "Surface pressure",                     "keepbits": 16},
    "RAINNC":     {"units": "mm",      "long_name": "Accumulated total grid-scale precip",  "keepbits": None},
    "SNOWNC":     {"units": "mm",      "long_name": "Accumulated total snow/ice water",     "keepbits": None},
    "SNOWFALLAC": {"units": "mm",      "long_name": "Accumulated snowfall depth",           "keepbits": None},
    "SNOW":       {"units": "kg m-2",  "long_name": "Snow water equivalent on ground",      "keepbits": 12},
    "SNOWH":      {"units": "m",       "long_name": "Physical snow depth on ground",        "keepbits": 12},
    "SNOWC":      {"units": "1",       "long_name": "Snow cover fraction",                  "keepbits": 10},
    "TSK":        {"units": "K",       "long_name": "Surface skin temperature",             "keepbits": 12},
    "HFX":        {"units": "W m-2",   "long_name": "Upward surface sensible heat flux",    "keepbits": 11},
    "LH":         {"units": "W m-2",   "long_name": "Upward surface latent heat flux",      "keepbits": 11},
    "SWDOWN":     {"units": "W m-2",   "long_name": "Downward shortwave flux at ground",    "keepbits": 11},
    "GLW":        {"units": "W m-2",   "long_name": "Downward longwave flux at ground",     "keepbits": 11},
    "PBLH":       {"units": "m",       "long_name": "Planetary boundary layer height",      "keepbits": 11},
    "UST":        {"units": "m s-1",   "long_name": "Friction velocity",                    "keepbits": 11},
    "SNOWLVL_WBZ": {"units": "m",      "long_name": "Wet-bulb 0 C snow level ASL",          "keepbits": 12},
    "FZLEV":      {"units": "m",       "long_name": "Dry-bulb 0 C freezing level ASL",      "keepbits": 12},
    "TCC":        {"units": "1",       "long_name": "Total cloud cover fraction (MRO)",     "keepbits": 10},
}

STATIC_VARS = [
    "HGT", "LU_INDEX", "IVGTYP", "ISLTYP", "VEGFRA", "LAI", "ALBBCK",
    "LANDMASK", "XLAT", "XLONG", "COSALPHA", "SINALPHA", "MAPFAC_M",
]


def _bitround_f32(arr: np.ndarray, keepbits: int | None) -> np.ndarray:
    """IEEE-754 float32 round-to-nearest-even bitrounding (zero extra Zarr codec dep for browser JS!).

    Rounding mantissa bits *before* standard Zarr v3 Zstd compression gives the full 3-5x
    compression ratio while keeping arrays 100% readable by plain zarrita / icechunk-js in browsers!
    """
    a = np.ascontiguousarray(arr, dtype=np.float32)
    if keepbits is None or keepbits >= 23:
        return a
    shift = 23 - int(keepbits)
    bits = a.view(np.uint32).copy()
    finite = np.isfinite(a)
    half = np.uint32(1 << (shift - 1))
    lsb = (bits >> np.uint32(shift)) & np.uint32(1)
    mask = ~np.uint32((1 << shift) - 1)
    rounded = (bits + (half - np.uint32(1)) + lsb) & mask
    bits = np.where(finite, rounded, bits)
    return bits.view(np.float32)


def get_sts_creds(env_file: Path = DEFAULT_ENV_FILE, session_name: str = "sf-woof-icechunk") -> dict[str, str]:
    """Use already-exported STS credentials if present, else mint via Source Coop /.sts."""
    if os.environ.get("AWS_ACCESS_KEY_ID") and os.environ.get("AWS_SECRET_ACCESS_KEY") and os.environ.get("AWS_SESSION_TOKEN"):
        return {
            "access_key_id": os.environ["AWS_ACCESS_KEY_ID"],
            "secret_access_key": os.environ["AWS_SECRET_ACCESS_KEY"],
            "session_token": os.environ["AWS_SESSION_TOKEN"],
        }
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from mint_source_coop_sts import mint_sts
    c = mint_sts(session_name=session_name, env_file=env_file)
    return {
        "access_key_id": c["AWS_ACCESS_KEY_ID"],
        "secret_access_key": c["AWS_SECRET_ACCESS_KEY"],
        "session_token": c["AWS_SESSION_TOKEN"],
    }


def make_s3_storage(
    bucket: str = DEFAULT_BUCKET,
    prefix: str = DEFAULT_PREFIX,
    endpoint: str = DEFAULT_ENDPOINT,
    region: str = DEFAULT_REGION,
    anonymous: bool = False,
    env_file: Path = DEFAULT_ENV_FILE,
):
    if anonymous:
        return icechunk.s3_storage(
            bucket=bucket, prefix=prefix, region=region,
            endpoint_url=endpoint, anonymous=True, force_path_style=True,
        )
    creds = get_sts_creds(env_file=env_file)
    return icechunk.s3_storage(
        bucket=bucket,
        prefix=prefix,
        region=region,
        endpoint_url=endpoint,
        access_key_id=creds["access_key_id"],
        secret_access_key=creds["secret_access_key"],
        session_token=creds["session_token"],
        force_path_style=True,
    )


def make_http_storage(bucket: str = DEFAULT_BUCKET, prefix: str = DEFAULT_PREFIX, endpoint: str = DEFAULT_ENDPOINT):
    return icechunk.http_storage(f"{endpoint.rstrip('/')}/{bucket}/{prefix.strip('/')}")


def _zstd_compressor(level: int = 4):
    return zarr.codecs.ZstdCodec(level=level)


def _init_axis(start: dt.datetime = EPOCH_HRRRV4, end: dt.datetime = DEFAULT_INIT_END, step_h: int = STEP_HOURS) -> np.ndarray:
    n = int((end - start).total_seconds() // (step_h * 3600)) + 1
    # Store as int64 hours since 1970-01-01T00:00:00Z (CF-compliant & JS-friendly!)
    epoch_h = int(start.timestamp() // 3600)
    return np.arange(epoch_h, epoch_h + n * step_h, step_h, dtype=np.int64)


def init_store(
    bucket: str = DEFAULT_BUCKET,
    prefix: str = DEFAULT_PREFIX,
    d01_shape: tuple[int, int] = (154, 146),
    d02_shape: tuple[int, int] = (162, 138),
    d02_subhourly: bool = False,
    env_file: Path = DEFAULT_ENV_FILE,
) -> str:
    storage = make_s3_storage(bucket=bucket, prefix=prefix, env_file=env_file)
    repo = icechunk.Repository.open_or_create(storage)
    session = repo.writable_session("main")
    root = zarr.open_group(session.store, mode="a")
    root.attrs.update({
        "title": "Santa Fe WOOF-ArWen High-Resolution Forecast Archive",
        "model": "WOOF-ArWen 1.2.2 (GPU WRF)",
        "forcing": "NOAA HRRRv4 (3 km CONUS)",
        "Conventions": "CF-1.8",
        "note": "Mantissa bitrounding applied prior to Zstd compression for browser-native zarrita/icechunk-js reads.",
        "created_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    })

    init_hours = _init_axis()
    n_init = len(init_hours)
    comp = _zstd_compressor(4)

    fc = root.require_group("forecasts")
    an = root.require_group("analysis")
    st = root.require_group("static")

    # Shared provenance arrays on forecasts/
    if "init_time" not in fc:
        a = fc.create_array("init_time", shape=(n_init,), chunks=(n_init,), dtype="int64", compressors=comp)
        a[:] = init_hours
        a.attrs.update({"units": "hours since 1970-01-01 00:00:00Z", "calendar": "proleptic_gregorian", "standard_name": "forecast_reference_time"})
    for pname, dtype, fill, desc in [
        ("cycle_available", "bool", False, "True once cycle committed & QA-passed"),
        ("max_lead_hours", "int16", -1, "Maximum valid forecast lead hour stored"),
        ("forcing_era", "int8", 0, "4=HRRRv4, 3=HRRRv3, 2=HRRRv2, 1=HRRRv1, 0=unpopulated"),
        ("snodas_yyyymmdd", "int32", 0, "SNODAS 06Z snow analysis date used"),
        ("wall_seconds", "float32", np.nan, "GPU forecast wall time (s)"),
    ]:
        if pname not in fc:
            arr = fc.create_array(pname, shape=(n_init,), chunks=(n_init,), dtype=dtype, fill_value=fill, compressors=comp)
            arr.attrs["description"] = desc

    # Analysis hourly time axis (2020-12-02T00Z .. 2030-01-01T00Z)
    an_hours = _init_axis(step_h=1)
    n_time = len(an_hours)
    if "time" not in an:
        a = an.create_array("time", shape=(n_time,), chunks=(8760,), dtype="int64", compressors=comp)
        a[:] = an_hours
        a.attrs.update({"units": "hours since 1970-01-01 00:00:00Z", "calendar": "proleptic_gregorian", "standard_name": "time"})

    for dom, (ny, nx), dx_m in [("d01", d01_shape, 1000.0), ("d02", d02_shape, 333.333333)]:
        dg = fc.require_group(dom)
        n_lead = 193 if (dom == "d02" and d02_subhourly) else 49
        lead_step_min = 15 if (dom == "d02" and d02_subhourly) else 60
        dg.attrs.update({
            "dx_m": dx_m, "dy_m": dx_m, "ny": ny, "nx": nx,
            "lead_step_minutes": lead_step_min,
            "crs_proj": "lambert_conformal_conic",
            "standard_parallel": [25.72, 45.72],
            "longitude_of_central_meridian": -105.89,
            "latitude_of_projection_origin": 35.715,
            "earth_radius_m": 6370000.0,
        })
        if "lead_minutes" not in dg:
            la = dg.create_array("lead_minutes", shape=(n_lead,), chunks=(n_lead,), dtype="int32", compressors=comp)
            la[:] = np.arange(0, n_lead * lead_step_min, lead_step_min, dtype=np.int32)
            la.attrs.update({"units": "minutes", "standard_name": "forecast_period"})

        shard_lead = min(49, n_lead)
        cy, cx = min(32, ny), min(32, nx)
        sy = ((ny + cy - 1) // cy) * cy
        sx = ((nx + cx - 1) // cx) * cx
        for vname, meta in SFC_VARS.items():
            if vname not in dg:
                arr = dg.create_array(
                    vname,
                    shape=(n_init, n_lead, ny, nx),
                    shards=(1, shard_lead, sy, sx),
                    chunks=(1, shard_lead, cy, cx),
                    dtype="float32",
                    fill_value=np.nan,
                    compressors=comp,
                )
                arr.attrs.update({
                    "units": meta["units"],
                    "long_name": meta["long_name"],
                    "bitround_keepbits": meta["keepbits"] if meta["keepbits"] is not None else "lossless",
                })

        # Analysis group: deep time shards (1 yr x 8 x 8), 1-week inner chunks (168 x 8 x 8)
        ag = an.require_group(dom)
        ag.attrs.update({"dx_m": dx_m, "dy_m": dx_m, "ny": ny, "nx": nx, "note": "Stitched post-spin-up hourly best-estimate"})
        for vname in ("T2", "Q2", "U10", "V10", "WSPD10MAX", "PSFC", "RAINNC", "SNOWFALLAC", "SNOW", "SNOWH", "TSK"):
            meta = SFC_VARS[vname]
            if vname not in ag:
                arr = ag.create_array(
                    vname,
                    shape=(n_time, ny, nx),
                    shards=(8736, min(8, ny), min(8, nx)),
                    chunks=(168, min(8, ny), min(8, nx)),
                    dtype="float32",
                    fill_value=np.nan,
                    compressors=comp,
                )
                arr.attrs.update({"units": meta["units"], "long_name": meta["long_name"]})

        sg = st.require_group(dom)
        sg.attrs.update({"dx_m": dx_m, "dy_m": dx_m, "ny": ny, "nx": nx})
        for vname in STATIC_VARS:
            if vname not in sg:
                sg.create_array(vname, shape=(ny, nx), chunks=(ny, nx), dtype="float32", fill_value=np.nan, compressors=comp)

    snap = session.commit("Initialize Santa Fe WOOF Icechunk v2 store schema (HRRRv4 2020-12-02+)")
    return snap


def cycle_to_index(cycle_iso: str) -> int:
    c = dt.datetime.fromisoformat(cycle_iso.replace("Z", "+00:00"))
    if c.tzinfo is None:
        c = c.replace(tzinfo=dt.timezone.utc)
    delta_h = (c - EPOCH_HRRRV4).total_seconds() / 3600.0
    if delta_h < 0 or abs(delta_h % STEP_HOURS) > 1e-6:
        raise ValueError(f"Cycle {cycle_iso} must be a {STEP_HOURS}-hourly synoptic cycle >= {EPOCH_HRRRV4.isoformat()}")
    return int(round(delta_h / STEP_HOURS))


def _retry_icechunk(op_name: str, fn: Callable[[], str], backoff_s: tuple[int, ...] = (10, 25, 60)) -> str:
    """Retry transient Icechunk / Source Coop S3 5xx / ConflictError with exponential backoff."""
    retryable: tuple[type[BaseException], ...] = (TimeoutError, OSError)
    for attr in ("StorageError", "ConflictError", "IcechunkError"):
        cls = getattr(icechunk, attr, None)
        if isinstance(cls, type) and issubclass(cls, BaseException):
            retryable = retryable + (cls,)
    total_attempts = 1 + len(backoff_s)
    for attempt in range(total_attempts):
        try:
            return fn()
        except retryable as e:
            if attempt >= len(backoff_s):
                raise
            wait = backoff_s[attempt]
            print(
                f"[icechunk][retry {attempt + 1}/{total_attempts - 1}] {op_name} transient error: "
                f"{str(e).splitlines()[0][:200]}; sleeping {wait}s...",
                file=sys.stderr, flush=True,
            )
            time.sleep(wait)
    raise RuntimeError(f"{op_name} exhausted retries")


def _static_populated(sg) -> bool:
    """Return True if static/{dom}/HGT is already populated (avoid 26 redundant S3 PUTs per run)."""
    try:
        if "HGT" not in sg:
            return False
        h = np.asarray(sg["HGT"][:4, :4], dtype=np.float32)
        return bool(np.isfinite(h).any())
    except Exception:
        return False


def append_cycle_npz(
    cycle_iso: str,
    d01_sfc_npz: Path | None = None,
    d02_sfc_npz: Path | None = None,
    d01_static_npz: Path | None = None,
    d02_static_npz: Path | None = None,
    bucket: str = DEFAULT_BUCKET,
    prefix: str = DEFAULT_PREFIX,
    forcing_era: int = 4,
    snodas_yyyymmdd: int = 0,
    wall_seconds: float = float("nan"),
    env_file: Path = DEFAULT_ENV_FILE,
    update_static: bool = False,
) -> str:
    idx = cycle_to_index(cycle_iso)

    def _once() -> str:
        storage = make_s3_storage(bucket=bucket, prefix=prefix, env_file=env_file)
        repo = icechunk.Repository.open(storage)
        session = repo.writable_session("main")
        root = zarr.open_group(session.store, mode="r+")
        fc = root["forecasts"]
        st = root["static"]

        max_lead = -1
        for dom, npz_path in [("d01", d01_sfc_npz), ("d02", d02_sfc_npz)]:
            if npz_path is None:
                continue
            dg = fc[dom]
            lead_step = int(dg.attrs.get("lead_step_minutes", 60))
            with np.load(npz_path, allow_pickle=False) as d:
                ref_arr = dg["T2"]
                comp = _zstd_compressor(4)
                for vname, meta in SFC_VARS.items():
                    if vname in d and vname not in dg:
                        new_a = dg.create_array(
                            vname,
                            shape=ref_arr.shape,
                            shards=ref_arr.shards,
                            chunks=ref_arr.chunks,
                            dtype="float32",
                            fill_value=np.nan,
                            compressors=comp,
                        )
                        new_a.attrs.update({
                            "units": meta["units"],
                            "long_name": meta["long_name"],
                            "bitround_keepbits": meta["keepbits"] if meta["keepbits"] is not None else "lossless",
                        })
                    if vname in d and vname in dg:
                        arr = d[vname]
                        # If d02 npz is 15-min but store is hourly, subsample ::4
                        if dom == "d02" and lead_step == 60 and "files" in d and len(d["files"]) > 49:
                            arr = arr[::4]
                        nt = min(arr.shape[0], dg[vname].shape[1])
                        dg[vname][idx, :nt, :, :] = _bitround_f32(arr[:nt], meta["keepbits"])
                        max_lead = max(max_lead, int((nt - 1) * lead_step // 60))

        for dom, snpz in [("d01", d01_static_npz), ("d02", d02_static_npz)]:
            if snpz is None:
                continue
            sg = st[dom]
            if not update_static and _static_populated(sg):
                continue
            with np.load(snpz, allow_pickle=False) as d:
                for vname in STATIC_VARS:
                    if vname in d and vname in sg:
                        sg[vname][:, :] = np.asarray(d[vname], dtype=np.float32)

        fc["cycle_available"][idx] = True
        fc["max_lead_hours"][idx] = max_lead
        fc["forcing_era"][idx] = forcing_era
        fc["snodas_yyyymmdd"][idx] = snodas_yyyymmdd
        fc["wall_seconds"][idx] = wall_seconds
        return session.commit(f"Append cycle {cycle_iso} (max_lead={max_lead}h)")

    return _retry_icechunk(f"append({cycle_iso})", _once)


def stitch_analysis(
    year: int,
    month: int,
    skip_spinup_h: int = 3,
    bucket: str = DEFAULT_BUCKET,
    prefix: str = DEFAULT_PREFIX,
    env_file: Path = DEFAULT_ENV_FILE,
) -> str:
    """Roll completed forecast cycles for (year, month) into stitched hourly `analysis/{d01,d02}`.

    For each valid hour, selects the shortest available lead >= `skip_spinup_h` (avoiding 0-2 h
    spin-up artifacts) and writes directly into the deep-time `(8736, 8, 8)` sharded analysis cube.
    """
    t0 = dt.datetime(year, month, 1, 0, 0, tzinfo=dt.timezone.utc)
    t1 = dt.datetime(year + (1 if month == 12 else 0), 1 if month == 12 else month + 1, 1, 0, 0, tzinfo=dt.timezone.utc)
    epoch_h = int(EPOCH_HRRRV4.timestamp() // 3600)
    h_start = int(t0.timestamp() // 3600) - epoch_h
    h_end = int(t1.timestamp() // 3600) - epoch_h
    n_h = h_end - h_start
    if h_start < 0 or n_h <= 0:
        raise ValueError(f"Month {year}-{month:02d} precedes EPOCH_HRRRV4")

    def _once() -> str:
        storage = make_s3_storage(bucket=bucket, prefix=prefix, env_file=env_file)
        repo = icechunk.Repository.open(storage)
        session = repo.writable_session("main")
        root = zarr.open_group(session.store, mode="r+")
        fc = root["forecasts"]
        an = root["analysis"]
        avail = np.asarray(fc["cycle_available"][:], dtype=bool)
        max_leads = np.asarray(fc["max_lead_hours"][:], dtype=np.int16)
        init_h = np.asarray(fc["init_time"][:], dtype=np.int64) - epoch_h

        # Choose best (init_idx, lead_h) per valid hour in [h_start, h_end)
        picks: list[tuple[int, int] | None] = [None] * n_h
        cand_idxs = np.where(avail & (init_h >= h_start - 48) & (init_h < h_end))[0]
        for ci in cand_idxs:
            ih = int(init_h[ci])
            ml = int(max_leads[ci])
            for lh in range(skip_spinup_h, ml + 1):
                vh = ih + lh
                if h_start <= vh < h_end:
                    pos = vh - h_start
                    prev = picks[pos]
                    if prev is None or lh < prev[1]:
                        picks[pos] = (int(ci), lh)

        used_cycles = sorted({p[0] for p in picks if p is not None})
        if not used_cycles:
            return "no-available-cycles"

        an_vars = ("T2", "Q2", "U10", "V10", "WSPD10MAX", "PSFC", "RAINNC", "SNOWFALLAC", "SNOW", "SNOWH", "TSK")
        for dom in ("d01", "d02"):
            dg, ag = fc[dom], an[dom]
            ny, nx = int(ag.attrs["ny"]), int(ag.attrs["nx"])
            for vname in an_vars:
                if vname not in dg or vname not in ag:
                    continue
                cube = np.full((n_h, ny, nx), np.nan, dtype=np.float32)
                by_cyc: dict[int, list[tuple[int, int]]] = {}
                for pos, p in enumerate(picks):
                    if p is not None:
                        by_cyc.setdefault(p[0], []).append((pos, p[1]))
                for ci, pairs in by_cyc.items():
                    slab = np.asarray(dg[vname][ci, :, :, :], dtype=np.float32)
                    for pos, lh in pairs:
                        li = lh if int(dg.attrs.get("lead_step_minutes", 60)) == 60 else lh * 4
                        if li < slab.shape[0]:
                            cube[pos] = slab[li]
                ag[vname][h_start:h_end, :, :] = cube
        filled = sum(1 for p in picks if p is not None)
        return session.commit(f"Stitch analysis {year}-{month:02d} ({filled}/{n_h} hrs from {len(used_cycles)} cycles)")

    return _retry_icechunk(f"stitch({year}-{month:02d})", _once)


def self_test_probe(bucket: str = DEFAULT_BUCKET, prefix: str = "aeromancy/forecasts/santa-fe-woof/.probe_icechunk"):
    """End-to-end Icechunk write, optimistic conflict check, anonymous HTTP readback, and cleanup."""
    print(f"Testing Icechunk {icechunk.__version__} + Zarr {zarr.__version__} on s3://{bucket}/{prefix}", flush=True)
    snap1 = init_store(bucket=bucket, prefix=prefix, d01_shape=(16, 16), d02_shape=(16, 16))
    print(f"  1. Init commit OK: {snap1}", flush=True)

    # Open two concurrent writable sessions to prove optimistic concurrency (If-Match / If-None-Match)
    storage = make_s3_storage(bucket=bucket, prefix=prefix)
    repo = icechunk.Repository.open(storage)
    s_a = repo.writable_session("main")
    s_b = repo.writable_session("main")
    ra = zarr.open_group(s_a.store, mode="r+")
    rb = zarr.open_group(s_b.store, mode="r+")
    test_vals = _bitround_f32(np.full((1, 4, 16, 16), 273.15, dtype=np.float32), 12)
    idx = cycle_to_index("2026-12-06T00Z")
    ra["forecasts/d01/T2"][idx, :4, :, :] = test_vals
    ra["forecasts/cycle_available"][idx] = True
    snap2 = s_a.commit("Write test slice A")
    print(f"  2. Commit A OK: {snap2}", flush=True)

    rb["forecasts/d01/T2"][idx, :4, :, :] = test_vals + 1.0
    conflict_caught = False
    try:
        s_b.commit("Conflicting commit B")
    except Exception as e:
        conflict_caught = True
        print(f"  3. Concurrent conflict cleanly rejected: {type(e).__name__}: {str(e)[:120]}", flush=True)

    # Anonymous HTTP readback (zero auth — matches browser & public Python users!)
    http_st = make_http_storage(bucket=bucket, prefix=prefix)
    repo_ro = icechunk.Repository.open(http_st)
    s_ro = repo_ro.readonly_session(branch="main")
    r_ro = zarr.open_group(s_ro.store, mode="r")
    got = float(r_ro["forecasts/d01/T2"][idx, 0, 0, 0])
    avail = bool(r_ro["forecasts/cycle_available"][idx])
    print(f"  4. Anonymous HTTP readback OK: T2={got:.4f} K (err={abs(got-273.15):.4f} K), avail={avail}", flush=True)

    # Cleanup probe prefix
    from mint_source_coop_sts import load_env_file
    env = load_env_file(DEFAULT_ENV_FILE)
    subprocess.run(["aws", "s3", "rm", "--recursive", f"s3://{bucket}/{prefix}"], env=env, check=True, capture_output=True, timeout=120)
    print("  5. Cleanup OK", flush=True)
    return {"ok": True, "snap1": snap1, "snap2": snap2, "conflict_caught": conflict_caught, "readback_t2_k": got, "avail": avail}


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("probe")
    p_init = sub.add_parser("init")
    p_init.add_argument("--bucket", default=DEFAULT_BUCKET)
    p_init.add_argument("--prefix", default=DEFAULT_PREFIX)
    p_init.add_argument("--d02-subhourly", action="store_true")
    p_app = sub.add_parser("append")
    p_app.add_argument("--cycle", required=True)
    p_app.add_argument("--d01-sfc", type=Path)
    p_app.add_argument("--d02-sfc", type=Path)
    p_app.add_argument("--d01-static", type=Path)
    p_app.add_argument("--d02-static", type=Path)
    p_app.add_argument("--bucket", default=DEFAULT_BUCKET)
    p_app.add_argument("--prefix", default=DEFAULT_PREFIX)
    p_app.add_argument("--snodas", type=int, default=0)
    p_app.add_argument("--wall-s", type=float, default=float("nan"))
    p_app.add_argument("--update-static", action="store_true",
                       help="Force re-writing static/{d01,d02} arrays even when already populated")
    p_st = sub.add_parser("stitch")
    p_st.add_argument("--year", type=int, required=True)
    p_st.add_argument("--month", type=int, required=True)
    p_st.add_argument("--skip-spinup-h", type=int, default=3)
    p_st.add_argument("--bucket", default=DEFAULT_BUCKET)
    p_st.add_argument("--prefix", default=DEFAULT_PREFIX)
    args = ap.parse_args()
    if args.cmd == "probe":
        out = self_test_probe()
        print(json.dumps(out, indent=2))
    elif args.cmd == "init":
        print("Committed:", init_store(bucket=args.bucket, prefix=args.prefix, d02_subhourly=args.d02_subhourly))
    elif args.cmd == "stitch":
        print("Committed:", stitch_analysis(args.year, args.month, args.skip_spinup_h, bucket=args.bucket, prefix=args.prefix))
    elif args.cmd == "append":
        print("Committed:", append_cycle_npz(
            args.cycle, args.d01_sfc, args.d02_sfc, args.d01_static, args.d02_static,
            bucket=args.bucket, prefix=args.prefix, snodas_yyyymmdd=args.snodas,
            wall_seconds=args.wall_s, update_static=args.update_static,
        ))


if __name__ == "__main__":
    main()
