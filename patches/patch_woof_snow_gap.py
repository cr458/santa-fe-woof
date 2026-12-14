"""Idempotent patch for the SNODAS-to-start HRRR snow gap in installed WOOF.

When SNODAS is older than the forecast start time (for example a 06Z SNODAS
analysis used by an 18Z run, or the prior day's 06Z used before ~14Z), replacing
the forcing's snowpack with SNODAS drops any snow that fell between
``analysis_time`` and ``start``. This patch adds HRRR CONUS hourly new snow
over ``analysis_time .. start - 1 h`` onto ``covered`` land cells inside
``woof.ingest.snow_analysis.apply_snow_analysis`` and propagates the updated
snow receipt through WOOF's prepared cache and hierarchy receipts without
breaking ``patch_woof_d01_snodas.py`` or modifying ``metadata["user"]``.

Usage:
    python patches/patch_woof_snow_gap.py check   # exit 0 if applied, 1 if not
    python patches/patch_woof_snow_gap.py apply   # idempotent apply with .sf_orig backup
    python patches/patch_woof_snow_gap.py revert  # restore .sf_orig backups
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from pathlib import Path
import py_compile
import shutil
import sys


_MARKER = "SF_PATCH_SNOW_GAP"


@dataclass(frozen=True)
class FilePatch:
    rel_path: str
    replacements: tuple[tuple[str, str, str], ...]


_SNOW_ANALYSIS_HEADER_OLD = """from datetime import datetime, timedelta, timezone
import gzip
import json
import math
import os
from pathlib import Path
import sys
import tarfile
from typing import Mapping"""

_SNOW_ANALYSIS_HEADER_NEW = """from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import gzip
import json
import math
import os
from pathlib import Path
import shutil
import sys
import tarfile
import tempfile
import time
from types import SimpleNamespace
from typing import Mapping, Sequence
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen"""

_SNOW_ANALYSIS_HELPERS_OLD = """def _cache_root() -> Path:"""

_SNOW_ANALYSIS_HELPERS_NEW = '''_GAP_MARKER = "SF_PATCH_SNOW_GAP"
_GAP_OPT_OUT_ENV = "SF_SNOW_GAP"
_GAP_OPT_OUT_VALUES = frozenset({"off", "0", "false", "no"})
_GAP_HRRR_URL_ENV = "SF_SNOW_GAP_HRRR_URL"
_GAP_HRRR_URL_DEFAULT = (
    "https://noaa-hrrr-bdp-pds.s3.amazonaws.com/"
    "hrrr.{cycle:%Y%m%d}/conus/hrrr.t{cycle:%H}z.wrfsfcf{f:02d}.grib2"
)


def _gap_disabled() -> bool:
    return os.environ.get(_GAP_OPT_OUT_ENV, "").strip().lower() in _GAP_OPT_OUT_VALUES


def _gap_hrrr_url_template() -> str:
    return os.environ.get(_GAP_HRRR_URL_ENV, "").strip() or _GAP_HRRR_URL_DEFAULT


def _is_valid_grib_bundle(path: Path) -> bool:
    if not path.is_file():
        return False
    size = path.stat().st_size
    if size < 16:
        return False
    with path.open("rb") as stream:
        head = stream.read(4)
        stream.seek(-4, os.SEEK_END)
        tail = stream.read(4)
    return head == b"GRIB" and tail == b"7777"


def _urlopen_bytes(request: Request, *, timeout: float, retries: int = 2) -> bytes:
    last_error: Exception | None = None
    for attempt in range(retries + 1):
        try:
            with urlopen(request, timeout=timeout) as response:
                return response.read()
        except HTTPError as error:
            if error.code in (400, 401, 403, 404, 410, 416):
                raise
            last_error = error
        except (URLError, TimeoutError, OSError) as error:
            last_error = error
        if attempt < retries:
            time.sleep(0.4 * (attempt + 1))
    assert last_error is not None
    raise last_error


def _fetch_idx_messages(
    url: str,
    selectors: Sequence[tuple[str, str]],
    destination: Path,
) -> tuple[Path, int]:
    if _is_valid_grib_bundle(destination):
        return destination, 0
    destination.parent.mkdir(parents=True, exist_ok=True)
    idx_req = Request(url + ".idx", headers={"User-Agent": "gpuwm-snow-analysis"})
    idx_bytes = _urlopen_bytes(idx_req, timeout=30.0)
    downloaded = len(idx_bytes)
    lines = idx_bytes.decode("utf-8", errors="replace").splitlines()
    chunks: list[bytes] = []
    for name, needle in selectors:
        found_range: tuple[int, str] | None = None
        for idx_pos, line in enumerate(lines):
            if needle not in line:
                continue
            start = int(line.split(":")[1])
            end = str(int(lines[idx_pos + 1].split(":")[1]) - 1) if idx_pos + 1 < len(lines) else ""
            found_range = (start, end)
            break
        if found_range is None:
            raise KeyError(f"{needle!r} not in {url}.idx")
        start, end = found_range
        req = Request(
            url,
            headers={
                "Range": f"bytes={start}-{end}",
                "User-Agent": "gpuwm-snow-analysis",
            },
        )
        msg = _urlopen_bytes(req, timeout=60.0)
        if len(msg) < 16 or msg[:4] != b"GRIB" or msg[-4:] != b"7777":
            raise ValueError(f"{url} ({name}) byte range {start}-{end} is not a complete GRIB2 message")
        downloaded += len(msg)
        chunks.append(msg)
    part = destination.with_name(f"{destination.name}.part.{os.getpid()}.{id(chunks)}")
    try:
        with part.open("wb") as handle:
            for chunk in chunks:
                handle.write(chunk)
        os.replace(part, destination)
    except BaseException:
        part.unlink(missing_ok=True)
        raise
    return destination, downloaded


def _decode_hrrr_grib(path: Path, specs: Sequence[dict]) -> dict[str, np.ndarray]:
    from woof.grib2_stack import stack_grib2
    from woof.ingest.hrrr_target import HRRR_SOURCE_NX, HRRR_SOURCE_NY

    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = Path(tempfile.mkdtemp(prefix=".sf-gap-dec-", dir=path.parent))
    try:
        out_dir = scratch / "out"
        out_dir.mkdir()
        stacked = stack_grib2(path, specs, out_dir / "stack")
        by_key = {item.key: item for item in stacked}
        arrays: dict[str, np.ndarray] = {}
        for spec in specs:
            key = spec["key"]
            if key not in by_key:
                raise KeyError(f"decoded GRIB2 {path} missing {key!r}")
            field = by_key[key]
            if field.projection is None:
                raise ValueError(f"{path} ({key}): expected Lambert projection")
            arr = np.array(field.array, dtype=np.float32)
            if arr.ndim != 3 or arr.shape[0] != 1 or arr.shape[1:] != (HRRR_SOURCE_NY, HRRR_SOURCE_NX):
                raise ValueError(
                    f"{path} ({key}): unexpected shape {arr.shape}, expected (1, {HRRR_SOURCE_NY}, {HRRR_SOURCE_NX})"
                )
            arrays[key] = arr[0]
        return arrays
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _ensure_hrrr_land_mask(cycles: Sequence[datetime], gap_cache: Path) -> tuple[np.ndarray, int]:
    from woof.ingest.hrrr_target import HRRR_SOURCE_NX, HRRR_SOURCE_NY

    mask_path = gap_cache / "conus_land.npy"
    if mask_path.is_file():
        try:
            loaded = np.load(mask_path, allow_pickle=False)
            if loaded.shape == (HRRR_SOURCE_NY, HRRR_SOURCE_NX) and loaded.dtype == np.bool_:
                return loaded, 0
        except Exception:
            mask_path.unlink(missing_ok=True)
    template = _gap_hrrr_url_template()
    spec = [{
        "key": "land",
        "discipline": 2,
        "category": 0,
        "parameter": 0,
        "constituent_type": None,
        "aerosol_type": None,
        "level_type": 1,
        "levels": None,
    }]
    last_error: Exception | None = None
    for cycle in cycles:
        url = template.format(cycle=cycle, f=0)
        grib_path = gap_cache / f"{cycle:%Y%m%d}" / f"hrrr.t{cycle:%H}z.wrfsfcf00.land.grib2"
        try:
            path, dl_bytes = _fetch_idx_messages(url, (("LAND", ":LAND:surface:anl:"),), grib_path)
            arr = _decode_hrrr_grib(path, spec)["land"]
            land_bool = np.asarray(arr >= 0.5, dtype=np.bool_)
            gap_cache.mkdir(parents=True, exist_ok=True)
            part = gap_cache / f".conus_land.{os.getpid()}.npy"
            try:
                np.save(part, land_bool, allow_pickle=False)
                os.replace(part, mask_path)
            except BaseException:
                part.unlink(missing_ok=True)
                raise
            return land_bool, dl_bytes
        except Exception as error:
            last_error = error
    assert last_error is not None
    raise last_error


def _fetch_and_sum_hrrr_hourly(
    cycles: Sequence[datetime],
    gap_cache: Path,
) -> tuple[np.ndarray | None, np.ndarray | None, int, int]:
    from woof.ingest.hrrr_target import HRRR_SOURCE_NX, HRRR_SOURCE_NY

    template = _gap_hrrr_url_template()
    selectors = (
        ("WEASD", ":WEASD:surface:0-1 hour acc fcst:"),
        ("ASNOW", ":ASNOW:surface:0-1 hour acc fcst:"),
    )
    specs = [
        {"key": "weasd", "discipline": 0, "category": 1, "parameter": 13,
         "constituent_type": None, "aerosol_type": None, "level_type": 1, "levels": None},
        {"key": "asnow", "discipline": 0, "category": 1, "parameter": 29,
         "constituent_type": None, "aerosol_type": None, "level_type": 1, "levels": None},
    ]

    def one(cycle: datetime):
        url = template.format(cycle=cycle, f=1)
        dest = gap_cache / f"{cycle:%Y%m%d}" / f"hrrr.t{cycle:%H}z.wrfsfcf01.gap.grib2"
        path, dl_bytes = _fetch_idx_messages(url, selectors, dest)
        arrays = _decode_hrrr_grib(path, specs)
        return arrays["weasd"], arrays["asnow"], dl_bytes

    results = [None] * len(cycles)
    errors: list[tuple[datetime, Exception]] = []
    downloaded_total = 0
    with ThreadPoolExecutor(max_workers=min(8, max(1, len(cycles)))) as pool:
        futures = [(idx, cycle, pool.submit(one, cycle)) for idx, cycle in enumerate(cycles)]
        for idx, cycle, fut in futures:
            try:
                weasd, asnow, dl_bytes = fut.result()
                downloaded_total += int(dl_bytes)
                results[idx] = (weasd, asnow)
            except Exception as error:
                errors.append((cycle, error))
    if errors:
        return None, None, len(errors), downloaded_total

    swe_sum = np.zeros((HRRR_SOURCE_NY, HRRR_SOURCE_NX), dtype=np.float64)
    depth_sum = np.zeros((HRRR_SOURCE_NY, HRRR_SOURCE_NX), dtype=np.float64)
    for item in results:
        assert item is not None
        weasd, asnow = item
        swe_sum += np.maximum(np.nan_to_num(weasd.astype(np.float64), nan=0.0), 0.0)
        depth_sum += np.maximum(np.nan_to_num(asnow.astype(np.float64), nan=0.0), 0.0)
    return swe_sum, depth_sum, 0, downloaded_total


def _fetch_hrrr_f00_diff(
    analysis_utc: datetime,
    start_utc: datetime,
    gap_cache: Path,
) -> tuple[np.ndarray, np.ndarray, int]:
    template = _gap_hrrr_url_template()
    selectors = (
        ("WEASD", ":WEASD:surface:anl:"),
        ("SNOD", ":SNOD:surface:anl:"),
    )
    specs = [
        {"key": "weasd", "discipline": 0, "category": 1, "parameter": 13,
         "constituent_type": None, "aerosol_type": None, "level_type": 1, "levels": None},
        {"key": "snod", "discipline": 0, "category": 1, "parameter": 11,
         "constituent_type": None, "aerosol_type": None, "level_type": 1, "levels": None},
    ]
    decoded: dict[str, dict[str, np.ndarray]] = {}
    downloaded_total = 0
    for tag, cycle in (("start", analysis_utc), ("end", start_utc)):
        url = template.format(cycle=cycle, f=0)
        dest = gap_cache / f"{cycle:%Y%m%d}" / f"hrrr.t{cycle:%H}z.wrfsfcf00.gap.grib2"
        path, dl_bytes = _fetch_idx_messages(url, selectors, dest)
        downloaded_total += int(dl_bytes)
        decoded[tag] = _decode_hrrr_grib(path, specs)
    swe_diff = np.maximum(
        np.nan_to_num(decoded["end"]["weasd"].astype(np.float64), nan=0.0)
        - np.nan_to_num(decoded["start"]["weasd"].astype(np.float64), nan=0.0),
        0.0,
    )
    depth_diff = np.maximum(
        np.nan_to_num(decoded["end"]["snod"].astype(np.float64), nan=0.0)
        - np.nan_to_num(decoded["start"]["snod"].astype(np.float64), nan=0.0),
        0.0,
    )
    return swe_diff, depth_diff, downloaded_total


def _interpolate_hrrr_gap_to_target(
    swe_src: np.ndarray,
    depth_src: np.ndarray,
    source_land: np.ndarray,
    context,
    target_lat: np.ndarray,
    target_lon: np.ndarray,
    target_land: np.ndarray,
) -> tuple[np.ndarray, np.ndarray]:
    from woof.ingest.hrrr import _ProjectedCpuPlan, _stencil_engine
    from woof.ingest.hrrr_target import HRRR_SOURCE_NX, HRRR_SOURCE_NY, native_lattice_placement
    from woof.ingest.horiz import _WPS_SNOW_CHAIN, _coastal_surface_match, _masked_chain_for_backend
    from woof.ingest.preprocess_backend import resolve_preprocess_backend
    from woof.static.lambert import LambertGrid

    target_grid = getattr(context, "grid", None)
    placement = native_lattice_placement(target_grid) if isinstance(target_grid, LambertGrid) else None
    identity = placement is not None
    snap_meta = SimpleNamespace(
        i_start=0,
        j_start=0,
        nx=HRRR_SOURCE_NX,
        ny=HRRR_SOURCE_NY,
    )
    engine = resolve_preprocess_backend("cpu")
    plan = _ProjectedCpuPlan(
        snap_meta,
        np.asarray(target_lat, dtype=np.float64),
        np.asarray(target_lon, dtype=np.float64),
        engine,
        identity=identity,
        placement=placement,
    )
    stencil_native, stencil_workers = _stencil_engine(*_masked_chain_for_backend(engine))
    target_land_bool = np.asarray(target_land, dtype=bool)
    out: dict[str, np.ndarray] = {}
    for key, src_arr in (("swe", swe_src), ("depth", depth_src)):
        src_f32 = np.maximum(np.nan_to_num(np.asarray(src_arr, dtype=np.float32), nan=0.0), np.float32(0.0))
        parabolic = plan.apply(src_f32, method="parabolic")
        matched, _ = _coastal_surface_match(
            src_f32,
            parabolic,
            source_land,
            target_land_bool,
            plan.iy,
            plan.ix,
            plan.fy,
            plan.fx,
            engine=engine,
            native=stencil_native,
            workers=stencil_workers,
            method="parabolic",
            chain=_WPS_SNOW_CHAIN,
            land_only=True,
            closed_edges=15,
        )
        out[key] = np.maximum(np.nan_to_num(np.asarray(matched, dtype=np.float64), nan=0.0), 0.0)
    return out["swe"], out["depth"]


def _apply_hrrr_snow_gap(
    *,
    context,
    date_utc: datetime,
    start_utc: datetime,
    target_lat: np.ndarray,
    target_lon: np.ndarray,
    land: np.ndarray,
    covered: np.ndarray,
    new_swe: np.ndarray,
    new_depth: np.ndarray,
    thin_base: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, dict, np.ndarray]:
    date_utc = _utc(date_utc)
    start_utc = _utc(start_utc)
    gap_hours = max(0, int((start_utc - date_utc).total_seconds() // 3600))
    empty_receipt = {
        "gap_hours": gap_hours,
        "gap_source": "none",
        "gap_hours_missing": 0,
        "gap_new_swe_mean_kg_m2": 0.0,
        "gap_new_depth_max_m": 0.0,
    }
    if gap_hours <= 0 or _gap_disabled():
        return new_swe, new_depth, empty_receipt, thin_base & covered

    t0 = time.perf_counter()
    gap_cache = _cache_root() / "hrrr-gap"
    cycles = [date_utc + timedelta(hours=h) for h in range(gap_hours)]
    dl_bytes = 0
    missing_hours = 0
    try:
        src_swe, src_depth, missing_hours, dl_bytes = _fetch_and_sum_hrrr_hourly(cycles, gap_cache)
        if src_swe is not None and src_depth is not None and missing_hours == 0:
            gap_source = "hrrr-hourly"
        else:
            _note(
                f"snow: {missing_hours} of {gap_hours} HRRR f01 gap hour(s) missing; "
                f"falling back to HRRR f00 diff ({date_utc:%Y-%m-%d %H}Z -> {start_utc:%Y-%m-%d %H}Z)",
                warning=True,
            )
            src_swe, src_depth, f00_bytes = _fetch_hrrr_f00_diff(date_utc, start_utc, gap_cache)
            dl_bytes += f00_bytes
            gap_source = "hrrr-f00-diff"

        source_land, land_bytes = _ensure_hrrr_land_mask((date_utc, start_utc), gap_cache)
        dl_bytes += land_bytes

        interp_swe, interp_depth = _interpolate_hrrr_gap_to_target(
            src_swe, src_depth, source_land, context, target_lat, target_lon, land
        )
    except Exception as error:
        _note(
            f"snow: HRRR snow gap unavailable for {date_utc:%Y-%m-%d %H}Z -> {start_utc:%Y-%m-%d %H}Z "
            f"({type(error).__name__}: {error}); keeping SNODAS only",
            warning=True,
        )
        return (
            new_swe,
            new_depth,
            {
                **empty_receipt,
                "gap_hours_missing": int(missing_hours),
            },
            thin_base & covered,
        )

    add_swe = np.where(covered, np.maximum(interp_swe, 0.0), 0.0)
    add_depth = np.where(covered, np.maximum(interp_depth, 0.0), 0.0)
    has_gap = covered & ((add_swe > 0.0) | (add_depth > 0.0))
    if has_gap.any():
        combined_swe = np.where(has_gap, new_swe + add_swe, new_swe)
        combined_depth = np.where(
            has_gap,
            np.where(combined_swe > 0.0, new_depth + add_depth, 0.0),
            new_depth,
        )
        thin_after = has_gap & (combined_swe > 0.0) & (combined_depth * 1000.0 < combined_swe)
        combined_depth = np.where(
            thin_after,
            combined_swe / _DEPTH_RULE_DIVISOR * _DEPTH_RULE_FACTOR,
            combined_depth,
        )
        swe_mean_delta = float(add_swe[covered].mean())
        depth_max_delta = float(add_depth[covered].max())
        thin_final = ((thin_base & ~has_gap) | thin_after) & covered
    else:
        combined_swe = new_swe
        combined_depth = new_depth
        swe_mean_delta = 0.0
        depth_max_delta = 0.0
        thin_final = thin_base & covered

    elapsed = time.perf_counter() - t0
    _note(
        f"snow gap: {gap_source} {gap_hours}h ({missing_hours} missing) on "
        f"{int(np.count_nonzero(has_gap))}/{int(np.count_nonzero(covered))} cell(s); "
        f"mean +{swe_mean_delta:.3f} kg/m2 SWE, max +{depth_max_delta * 39.37007874:.2f} in depth "
        f"({dl_bytes} B fetched in {elapsed:.2f}s)"
    )
    return (
        combined_swe,
        combined_depth,
        {
            "gap_hours": gap_hours,
            "gap_source": gap_source,
            "gap_hours_missing": int(missing_hours),
            "gap_new_swe_mean_kg_m2": round(swe_mean_delta, 4),
            "gap_new_depth_max_m": round(depth_max_delta, 4),
        },
        thin_final,
    )


def _cache_root() -> Path:'''

_SNOW_ANALYSIS_APPLY_OLD = """        thin = (new_swe > 0.0) & (new_depth * 1000.0 < new_swe)
        new_depth = np.where(thin, new_swe / _DEPTH_RULE_DIVISOR * _DEPTH_RULE_FACTOR,
                             new_depth)
        before = float(snow[covered].mean())
        out = dict(fields)
        out["SNOW"] = np.where(covered, new_swe, snow)
        out["SNOWH"] = np.where(covered, new_depth, snowh)
        dense = covered & (new_depth > 0.05)
        receipt = {
            "analysis": row["id"],
            "analysis_time": f"{date:%Y-%m-%dT%H}Z",
            "newer_analyses_unreadable": tried,
            "file": str(path),
            "replaced": source_field,
            "footprint_spacing_m": round(spacing, 1),
            "land_cells_covered": int(np.count_nonzero(covered)),
            "land_cells_not_covered": int(np.count_nonzero(land & ~found)),
            "swe_mean_before_kg_m2": round(before, 2),
            "swe_mean_after_kg_m2": round(float(new_swe[covered].mean()), 2),
            "density_median_kg_m3": (round(float(np.median(new_swe[dense] / new_depth[dense])), 1)
                                     if dense.any() else None),
            "depth_rule_cells": int(np.count_nonzero(thin & covered)),
        }"""

_SNOW_ANALYSIS_APPLY_NEW = """        thin = (new_swe > 0.0) & (new_depth * 1000.0 < new_swe)
        new_depth = np.where(thin, new_swe / _DEPTH_RULE_DIVISOR * _DEPTH_RULE_FACTOR,
                             new_depth)
        target_grid = getattr(context, "grid", None)
        if hasattr(target_grid, "latlon_mass"):
            target_lat_interp, target_lon_interp = target_grid.latlon_mass()
        else:
            target_lat_interp, target_lon_interp = lat, lon
        new_swe, new_depth, gap_receipt, thin_final = _apply_hrrr_snow_gap(
            context=context,
            date_utc=date,
            start_utc=start,
            target_lat=target_lat_interp,
            target_lon=target_lon_interp,
            land=land,
            covered=covered,
            new_swe=new_swe,
            new_depth=new_depth,
            thin_base=thin,
        )
        before = float(snow[covered].mean())
        out = dict(fields)
        out["SNOW"] = np.where(covered, new_swe, snow)
        out["SNOWH"] = np.where(covered, new_depth, snowh)
        dense = covered & (new_depth > 0.05)
        receipt = {
            "analysis": row["id"],
            "analysis_time": f"{date:%Y-%m-%dT%H}Z",
            "newer_analyses_unreadable": tried,
            "file": str(path),
            "replaced": source_field,
            "footprint_spacing_m": round(spacing, 1),
            "land_cells_covered": int(np.count_nonzero(covered)),
            "land_cells_not_covered": int(np.count_nonzero(land & ~found)),
            "swe_mean_before_kg_m2": round(before, 2),
            "swe_mean_after_kg_m2": round(float(new_swe[covered].mean()), 2),
            "density_median_kg_m3": (round(float(np.median(new_swe[dense] / new_depth[dense])), 1)
                                     if dense.any() else None),
            "depth_rule_cells": int(np.count_nonzero(thin_final)),
            **gap_receipt,
        }"""

_HRRR_PHYSICS_CLASS_OLD = """_NATIVE_SOIL_FIELDS = ("SOILT", "SOILW")"""

_HRRR_PHYSICS_CLASS_NEW = """_NATIVE_SOIL_FIELDS = ("SOILT", "SOILW")


class _CanonicalSurfaceMapping(Mapping):
    \"\"\"Mapping wrapper carrying snow_analysis receipt beside canonical surface arrays.\"\"\"

    # SF_PATCH_SNOW_GAP
    def __init__(self, data: Mapping[str, object], snow_analysis=None) -> None:
        self._data = dict(data)
        self.snow_analysis = snow_analysis

    def __getitem__(self, key: str):
        return self._data[key]

    def __iter__(self):
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __contains__(self, key: object) -> bool:
        return key in self._data"""

_HRRR_PHYSICS_RET_OLD = """    return SimpleNamespace(fields=MappingProxyType(
        canonical_noah_surface(soil)),
        soil_texture_downscale=getattr(soil, "soil_texture_downscale", None),
        soil_temperature_repair=getattr(soil, "soil_temperature_repair", None))"""

_HRRR_PHYSICS_RET_NEW = """    snow_analysis = (
        dict(soil.land_state["snow"])
        if isinstance(getattr(soil, "land_state", None), Mapping)
        and isinstance(soil.land_state.get("snow"), Mapping)
        else None
    )
    return SimpleNamespace(
        fields=_CanonicalSurfaceMapping(
            canonical_noah_surface(soil),
            snow_analysis=snow_analysis,
        ),
        soil_texture_downscale=getattr(soil, "soil_texture_downscale", None),
        soil_temperature_repair=getattr(soil, "soil_temperature_repair", None),
        snow_analysis=snow_analysis,
    )"""

_PREPARED_CACHE_WRITE_OLD = """        lake_receipt = getattr(met, "water_temperature_receipt", None)
        if lake_receipt and (lake_receipt.get("lake_water_mapping")
                             or lake_receipt.get("water_fill")):
            cache_metadata["water_temperature"] = _json_copy(dict(lake_receipt))"""

_PREPARED_CACHE_WRITE_NEW = """        lake_receipt = getattr(met, "water_temperature_receipt", None)
        if lake_receipt and (lake_receipt.get("lake_water_mapping")
                             or lake_receipt.get("water_fill")):
            cache_metadata["water_temperature"] = _json_copy(dict(lake_receipt))
        # SF_PATCH_SNOW_GAP: store snow_analysis beside other metadata receipts
        # (never inside metadata["user"]) so cached bundle compatibility stays intact.
        snow_receipt = getattr(surface, "snow_analysis", None)
        if isinstance(snow_receipt, Mapping) and snow_receipt:
            cache_metadata["snow_analysis"] = _json_copy(dict(snow_receipt))"""

_PREPARED_CACHE_RESTORE_OLD = """    return RestoredPreparedCache(
        initial_result=result,
        met=SimpleNamespace(fields=MappingProxyType(met_fields)),
        surface=(SimpleNamespace(fields=MappingProxyType(surface_fields))
                 if surface_fields else None),
        boundaries=boundaries,
        metadata=MappingProxyType(metadata["user"]),
        receipt=MappingProxyType(receipt),
    )"""

_PREPARED_CACHE_RESTORE_NEW = """    snow_meta = metadata.get("snow_analysis")
    return RestoredPreparedCache(
        initial_result=result,
        met=SimpleNamespace(fields=MappingProxyType(met_fields)),
        surface=(SimpleNamespace(
            fields=MappingProxyType(surface_fields),
            snow_analysis=(MappingProxyType(dict(snow_meta))
                           if isinstance(snow_meta, Mapping) else None))
                 if surface_fields else None),
        boundaries=boundaries,
        metadata=MappingProxyType(metadata["user"]),
        receipt=MappingProxyType(receipt),
    )"""

_NATIVE_ARTIFACTS_OLD = """        prepared_receipt = write_prepared_cache(
            prepared_path, identity=identity,
            initial_result=initial_result, met=met,
            boundaries=boundaries, surface=canonical_noah_surface(soil),
            metadata=user_metadata,
        )"""

_NATIVE_ARTIFACTS_NEW = """        # SF_PATCH_SNOW_GAP
        from woof.ingest.hrrr_physics import _CanonicalSurfaceMapping

        _soil_land_state = getattr(soil, "land_state", None)
        _snow_receipt = (
            dict(_soil_land_state["snow"])
            if isinstance(_soil_land_state, Mapping)
            and isinstance(_soil_land_state.get("snow"), Mapping)
            else None
        )
        prepared_receipt = write_prepared_cache(
            prepared_path, identity=identity,
            initial_result=initial_result, met=met,
            boundaries=boundaries,
            surface=(_CanonicalSurfaceMapping(canonical_noah_surface(soil),
                                              snow_analysis=_snow_receipt)
                     if _snow_receipt is not None
                     else canonical_noah_surface(soil)),
            metadata=user_metadata,
        )"""

_HIERARCHY_SURFACE_OLD = """    fields = restored.surface.fields
    return SimpleNamespace(
        tsk=fields["TSK"],
        soil_temperature=fields["TSLB"],
        soil_moisture=fields["SMOIS"],
        liquid_moisture=fields["SH2O"],
        deep_soil_temperature=fields["TMN"],
        xice=fields["SEAICE"],
        xland=fields["XLAND"],
        landmask=fields["LANDMASK"],
        snow_water=fields["SNOW"],
        snow_depth=fields["SNOWH"],
    )"""

_HIERARCHY_SURFACE_NEW = """    fields = restored.surface.fields
    snow_analysis = getattr(restored.surface, "snow_analysis", None)
    return SimpleNamespace(
        tsk=fields["TSK"],
        soil_temperature=fields["TSLB"],
        soil_moisture=fields["SMOIS"],
        liquid_moisture=fields["SH2O"],
        deep_soil_temperature=fields["TMN"],
        xice=fields["SEAICE"],
        xland=fields["XLAND"],
        landmask=fields["LANDMASK"],
        snow_water=fields["SNOW"],
        snow_depth=fields["SNOWH"],
        land_state=({"snow": dict(snow_analysis)} if snow_analysis else None),
    )"""

_HIERARCHY_HELPER_OLD = """def _aerosol_entry(cache_header, native_exp, paths) -> dict[str, object]:
    return aerosol_source_report_entry(
        cache_header.get("metadata", {}).get(AEROSOL_SOURCE_KEY, {}),
        mp_physics=native_exp.root.run.mp_physics,
        when_unrecorded=(
            "the root prepared cache at "
            f"{paths['prepared_cache']} carries no "
            "aerosol-initialization receipt, so it was written by "
            "a preparation predating the receipt being stored; "
            "re-prepare the root to record which source filled "
            "its nwfa/nifa"))"""

_HIERARCHY_HELPER_NEW = """def _aerosol_entry(cache_header, native_exp, paths) -> dict[str, object]:
    return aerosol_source_report_entry(
        cache_header.get("metadata", {}).get(AEROSOL_SOURCE_KEY, {}),
        mp_physics=native_exp.root.run.mp_physics,
        when_unrecorded=(
            "the root prepared cache at "
            f"{paths['prepared_cache']} carries no "
            "aerosol-initialization receipt, so it was written by "
            "a preparation predating the receipt being stored; "
            "re-prepare the root to record which source filled "
            "its nwfa/nifa"))


def _snow_analysis_entry(artifacts_root: Path | None = None, *, cache_header=None) -> dict[str, object]:
    # SF_PATCH_SNOW_GAP
    out: dict[str, object] = {}
    if artifacts_root is not None and (artifacts_root / "domains").is_dir():
        for dom_dir in sorted((artifacts_root / "domains").iterdir()):
            head_path = dom_dir / "prepared-cache" / "header.json"
            if not head_path.is_file():
                continue
            try:
                head = json.loads(head_path.read_text(encoding="utf-8"))
            except Exception:
                continue
            snow = head.get("metadata", {}).get("snow_analysis")
            if isinstance(snow, dict) and snow:
                out[dom_dir.name] = snow
    if not out and isinstance(cache_header, dict):
        snow = cache_header.get("metadata", {}).get("snow_analysis")
        if isinstance(snow, dict) and snow:
            out["d01"] = snow
    return {"snow_analysis": out} if out else {}"""

_HIERARCHY_CHAINED_HEAD_OLD = """            surface=canonical_noah_surface(c.root_soil),"""

_HIERARCHY_CHAINED_HEAD_NEW = """            surface=(lambda _s, _ls: _s if not (isinstance(_ls, dict) and _ls.get("snow")) else __import__("woof.ingest.hrrr_physics", fromlist=["_CanonicalSurfaceMapping"])._CanonicalSurfaceMapping(_s, snow_analysis=_ls["snow"]))(canonical_noah_surface(c.root_soil), getattr(c.root_soil, "land_state", None)),"""

_HIERARCHY_CHAINED_PROOF_OLD = """            **_aerosol_entry(c.cache_header, c.native_exp, c.paths),
        }"""

_HIERARCHY_CHAINED_PROOF_NEW = """            **_aerosol_entry(c.cache_header, c.native_exp, c.paths),
            **_snow_analysis_entry(writer.root / HIERARCHY_HEAD_DIRNAME, cache_header=c.cache_header),
        }"""

_HIERARCHY_ONESHOT_PROOF_OLD = """            **_aerosol_entry(cache_header, native_exp, paths),
        }"""

_HIERARCHY_ONESHOT_PROOF_NEW = """            **_aerosol_entry(cache_header, native_exp, paths),
            **_snow_analysis_entry(staging / "hierarchy-artifacts", cache_header=cache_header),
        }"""

_FORECAST_REPORT_OLD = """    lakes = {f"d{int(gid):02d}": physics.lake_initialization_receipt
             for gid, physics in drivers.items()
             if getattr(physics, "lake_initialization_receipt", None) is not None}
    if lakes:
        report["lake_initialization_by_domain"] = lakes"""

_FORECAST_REPORT_NEW = """    lakes = {f"d{int(gid):02d}": physics.lake_initialization_receipt
             for gid, physics in drivers.items()
             if getattr(physics, "lake_initialization_receipt", None) is not None}
    if lakes:
        report["lake_initialization_by_domain"] = lakes
    # SF_PATCH_SNOW_GAP
    snow_by_domain = {}
    for bundle in inputs.domains:
        meta = (bundle.cache_reader.metadata if initialization is None
                else initialization.domain_metadata(bundle))
        snow = meta.get("snow_analysis")
        if snow:
            snow_by_domain[f"d{int(bundle.grid_id):02d}"] = dict(snow)
    if snow_by_domain:
        report["snow_analysis_by_domain"] = snow_by_domain"""


PATCHES: tuple[FilePatch, ...] = (
    FilePatch(
        "woof/ingest/snow_analysis.py",
        (
            ("snow_analysis imports", _SNOW_ANALYSIS_HEADER_OLD, _SNOW_ANALYSIS_HEADER_NEW),
            ("snow_analysis HRRR gap helpers", _SNOW_ANALYSIS_HELPERS_OLD, _SNOW_ANALYSIS_HELPERS_NEW),
            ("snow_analysis apply_snow_analysis hook", _SNOW_ANALYSIS_APPLY_OLD, _SNOW_ANALYSIS_APPLY_NEW),
        ),
    ),
    FilePatch(
        "woof/ingest/hrrr_physics.py",
        (
            ("hrrr_physics mapping wrapper", _HRRR_PHYSICS_CLASS_OLD, _HRRR_PHYSICS_CLASS_NEW),
            ("hrrr_physics return snow_analysis", _HRRR_PHYSICS_RET_OLD, _HRRR_PHYSICS_RET_NEW),
        ),
    ),
    FilePatch(
        "woof/ingest/prepared_cache.py",
        (
            ("prepared_cache write snow_analysis", _PREPARED_CACHE_WRITE_OLD, _PREPARED_CACHE_WRITE_NEW),
            ("prepared_cache restore snow_analysis", _PREPARED_CACHE_RESTORE_OLD, _PREPARED_CACHE_RESTORE_NEW),
        ),
    ),
    FilePatch(
        "woof/native_domain_artifacts.py",
        (
            ("native_domain_artifacts wrap surface", _NATIVE_ARTIFACTS_OLD, _NATIVE_ARTIFACTS_NEW),
        ),
    ),
    FilePatch(
        "woof/hrrr_hierarchy_direct.py",
        (
            ("hrrr_hierarchy_direct _surface_state", _HIERARCHY_SURFACE_OLD, _HIERARCHY_SURFACE_NEW),
            ("hrrr_hierarchy_direct _snow_analysis_entry", _HIERARCHY_HELPER_OLD, _HIERARCHY_HELPER_NEW),
            ("hrrr_hierarchy_direct chained head surface", _HIERARCHY_CHAINED_HEAD_OLD, _HIERARCHY_CHAINED_HEAD_NEW),
            ("hrrr_hierarchy_direct chained proof", _HIERARCHY_CHAINED_PROOF_OLD, _HIERARCHY_CHAINED_PROOF_NEW),
            ("hrrr_hierarchy_direct one-shot receipt", _HIERARCHY_ONESHOT_PROOF_OLD, _HIERARCHY_ONESHOT_PROOF_NEW),
        ),
    ),
    FilePatch(
        "woof/prepared_domain_tree_forecast.py",
        (
            ("prepared_domain_tree_forecast snow report", _FORECAST_REPORT_OLD, _FORECAST_REPORT_NEW),
        ),
    ),
)


def _find_woof_root() -> Path:
    import woof

    return Path(woof.__file__).resolve().parent


def _is_file_patched(src: str, fp: FilePatch) -> bool:
    return all(new in src for _, _, new in fp.replacements)


def _patch_status(woof_root: Path) -> tuple[list[str], list[str], list[str]]:
    patched_files: list[str] = []
    unpatched_files: list[str] = []
    partial_files: list[str] = []
    for fp in PATCHES:
        target = woof_root / fp.rel_path.removeprefix("woof/")
        if not target.is_file():
            raise FileNotFoundError(f"Expected WOOF module missing: {target}")
        src = target.read_text(encoding="utf-8")
        if _is_file_patched(src, fp):
            patched_files.append(fp.rel_path)
        elif all(old in src for _, old, _ in fp.replacements):
            unpatched_files.append(fp.rel_path)
        else:
            partial_files.append(fp.rel_path)
    return patched_files, unpatched_files, partial_files


def cmd_check(woof_root: Path) -> int:
    patched, unpatched, partial = _patch_status(woof_root)
    total = len(PATCHES)
    if len(patched) == total:
        print(f"patch_woof_snow_gap: patched ({total}/{total} files under {woof_root})")
        return 0
    if len(unpatched) == total:
        print(f"patch_woof_snow_gap: NOT patched ({total}/{total} unpatched under {woof_root})")
        return 1
    print(
        f"patch_woof_snow_gap: PARTIAL/UNEXPECTED state under {woof_root} "
        f"(patched={patched}, unpatched={unpatched}, mismatched={partial})"
    )
    return 1


def cmd_apply(woof_root: Path) -> int:
    patched, unpatched, partial = _patch_status(woof_root)
    if len(patched) == len(PATCHES):
        print(f"patch_woof_snow_gap: already patched ({len(PATCHES)}/{len(PATCHES)} files)")
        return 0
    if partial:
        raise RuntimeError(
            f"Refusing to apply patch: upstream WOOF source mismatch in {partial}"
        )

    applied_count = 0
    for fp in PATCHES:
        target = woof_root / fp.rel_path.removeprefix("woof/")
        src = target.read_text(encoding="utf-8")
        if _is_file_patched(src, fp):
            continue
        updated = src
        for label, old, new in fp.replacements:
            count = updated.count(old)
            if count != 1:
                raise RuntimeError(
                    f"Expected exactly 1 occurrence of {label!r} in {target}, found {count}"
                )
            updated = updated.replace(old, new, 1)
        if not _is_file_patched(updated, fp):
            raise RuntimeError(f"Post-edit check failed for {target}")
        backup = target.with_name(target.name + ".sf_orig")
        if not backup.exists():
            shutil.copy2(target, backup)
        target.write_text(updated, encoding="utf-8")
        py_compile.compile(str(target), doraise=True)
        applied_count += 1
    print(f"patch_woof_snow_gap: applied {applied_count} file(s) under {woof_root}")
    return 0


def cmd_revert(woof_root: Path) -> int:
    reverted = 0
    for fp in PATCHES:
        target = woof_root / fp.rel_path.removeprefix("woof/")
        backup = target.with_name(target.name + ".sf_orig")
        if backup.exists():
            shutil.copy2(backup, target)
            py_compile.compile(str(target), doraise=True)
            backup.unlink()
            reverted += 1
    print(f"patch_woof_snow_gap: reverted {reverted} file(s) under {woof_root}")
    return 0


def _normalize_argv(argv: list[str] | None) -> list[str]:
    items = list(sys.argv[1:] if argv is None else argv)
    return [x.lstrip("-") if x in ("--apply", "--check", "--revert") else x for x in items]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Patch HRRR snow start gap fix into installed WOOF.")
    ap.add_argument("action", choices=("apply", "check", "revert"))
    args = ap.parse_args(_normalize_argv(argv))
    woof_root = _find_woof_root()
    if args.action == "check":
        return cmd_check(woof_root)
    if args.action == "apply":
        return cmd_apply(woof_root)
    return cmd_revert(woof_root)


if __name__ == "__main__":
    sys.exit(main())
