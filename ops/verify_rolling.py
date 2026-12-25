#!/usr/bin/env python3
"""Rolling 30-day verification & live sfwx.scores/v1 scorecard builder.

Runs on free CPU (GitHub Actions or local host, $0, 0 Colab CU) against finished
live runs on Source Cooperative (`live/runs/<cycle>Z/` with `store.icechunk` fallback)
and scores them identically to our 90-day seasonal benchmarks:
  - Tier 1 (13 official in-d01 stations: ASOS, SNOTEL, fixed SFWN5 RAWS)
  - Tier 1B (6 professional d02 MADIS RWIS/NMCC stations, DD='V', NM018 fix)
  - Tier 2 (19 citizen weather CWOP stations in d02, MADIS DD='V')
  - CoCoRaHS (Santa Fe County 12Z->12Z 24 h precip & snowfall inside d02)

Outputs immutable per-cycle records (`verify/cycles/<cycle>.json.gz`,
`sfwx.verify_cycle/v1`), static seasonal benchmarks (`verify/benchmarks/*.season.json`),
daily snapshots (`verify/history/YYYY-MM-DD.json`), and live `live/scores.json`
matching `web/v2/data/scores.json` (`sfwx.scores/v1`) verbatim.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import csv
import datetime as dt
import gzip
import io
import json
import math
import os
import re
import subprocess
import sys
import tempfile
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

from stations_registry import LAPSE_F_PER_M, STATIONS  # noqa: E402
from verify_score import (  # noqa: E402
    DEFAULT_GRIB_PY,
    FT,
    MPH,
    fetch_asos_batch,
    fetch_raws_one,
    fetch_snotel_one,
    nearest_idx,
    tdew_f_from_q_p,
)

PUBLIC_BASE = os.environ.get(
    "SF_WOOF_PUBLIC_BASE",
    "https://data.source.coop/geovibes/aeromancy/forecasts/santa-fe-woof",
).rstrip("/")
S3_BUCKET = os.environ.get("SF_WOOF_S3_BUCKET", "geovibes")
S3_PREFIX = os.environ.get("SF_WOOF_S3_PREFIX", "aeromancy/forecasts/santa-fe-woof").strip("/")
MADIS_META_PATH = OPS_DIR / "stations_madis_d02.json"

MT_TZ = ZoneInfo("America/Denver")
MST_OFFSET = dt.timedelta(hours=-7)
UA = {"User-Agent": "santa-fe-woof-rolling-verify/1.0 (https://github.com/cr458/santa-fe-woof)"}
RANK_MAP = {"V": 3, "S": 2, "C": 1}
NC_LOCK = threading.Lock()
ECC_LOCK = threading.Lock()

# Constants aligned verbatim with scripts/build_scores.py (sfwx.scores/v1)
MIN_DAYS = 8
MIN_DIFF = {"temp": 0.2, "wind": 0.3, "depth": 0.2, "precip": 0.02, "snow": 0.1}
MAX_SCORES_BYTES = 307200
NAMES = {
    "Santa Fe Regional Airport": "Santa Fe airport",
    "Los Alamos Airport": "Los Alamos airport",
    "Las Vegas Municipal": "Las Vegas airport",
    "Angel Fire Airport": "Angel Fire airport",
    "Santa Fe Watershed RAWS": "Santa Fe watershed RAWS",
    "Rio Santa Barbara": "Rio Santa Barbara SNOTEL",
}
ROW_LABELS = {
    "t_official": "Official",
    "t_home": "Home",
    "t_pro": "Road & agency",
    "w_official": "Official",
    "w_pro": "Road & agency",
    "w_home": "Home",
    "depth": "Snow depth",
    "precip": "Rain, 24 h",
    "snow": "New snow, 24 h",
}
DAILY_FILTERS: dict[str, tuple[str, str, Any]] = {
    "t_official": ("tier1", "t2_adj", None),
    "t_home": ("tier2", "t2_adj", None),
    "t_pro": ("tier1b", "t2_adj", None),
    "w_official": ("tier1", "wspd", None),
    "w_pro": ("tier1b", "wspd", None),
    "w_home": ("tier2", "wspd", None),
    "depth": ("tier1", "snowd", lambda o: o > 0.0),
    "precip": ("cocorahs", "precip", lambda o: o >= 0.01),
    "snow": ("cocorahs", "snow", lambda o: o >= 0.1),
}


def log(msg: str) -> None:
    now_mst = dt.datetime.now(dt.timezone.utc) + MST_OFFSET
    print(f"[{now_mst:%H:%M:%S} MST] {msg}", flush=True)


def http_get_retry(
    url: str, *, rng: tuple[int, int | None] | None = None, timeout: int = 45, retries: int = 4
) -> bytes:
    last_err: Exception | None = None
    for attempt in range(retries):
        try:
            hdrs = dict(UA)
            if rng is not None:
                hdrs["Range"] = f"bytes={rng[0]}-{'' if rng[1] is None else rng[1]}"
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except urllib.error.HTTPError as exc:
            last_err = exc
            if exc.code in (400, 403, 404):
                raise
        except Exception as exc:
            last_err = exc
        if attempt + 1 < retries:
            time.sleep(1.5 * (2**attempt))
    raise RuntimeError(f"GET failed after {retries} attempts: {url} ({last_err})")


def http_exists(url: str, timeout: int = 10) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD", headers=UA)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def load_madis_meta() -> dict[str, Any]:
    return json.loads(MADIS_META_PATH.read_text())


def parse_cycle(cycle: str) -> tuple[str, str, dt.datetime]:
    c_no_z = cycle.rstrip("Z")
    t_init = dt.datetime.strptime(c_no_z[:13], "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
    return c_no_z, f"{c_no_z}Z", t_init


def derive_physics_tag(prov: dict[str, Any]) -> tuple[str, str]:
    """Map live/hindcast provenance.json metadata to a stable regime tag and UI label."""
    profile = str(prov.get("profile") or prov.get("physics_profile") or "").lower()
    raw_choices = prov.get("physics_choices") or ""
    choices: dict[str, Any] = {}
    if isinstance(raw_choices, dict):
        choices = raw_choices
    elif isinstance(raw_choices, str) and raw_choices.strip():
        try:
            choices = json.loads(raw_choices)
        except Exception:
            choices = {}

    mp = str(choices.get("microphysics") or ("thompson-mp8" if "thompson-mp8" in profile else "")).lower()
    pbl = str(choices.get("pbl") or ("ysu" if "ysu" in profile else "")).lower()
    has_t2cal = bool(prov.get("t2_calibration"))
    if "noahmp" in profile and "thompson" in mp and pbl == "ysu":
        if has_t2cal:
            return "ysu-noahmp-snodas-v1-t2cal", "Thompson, YSU, Noah-MP, SNODAS snow, local T2 calibration"
        return "ysu-noahmp-snodas-v1", "Thompson, YSU, Noah-MP, SNODAS snow"
    if "thompson-mp8-ysu" in profile and "noah" in profile and "noahmp" not in profile:
        return "ysu-noah-snodas-v1", "Thompson, YSU, Noah, SNODAS snow"

    lsm = "noahmp" if "noahmp" in profile else ("noah" if "noah" in profile else "lsm")
    slug_parts = [re.sub(r"[^a-z0-9]+", "-", x).strip("-") for x in (mp or "mp", pbl or profile, lsm) if x]
    tag = "-".join(slug_parts)[:64] or "custom-v1"
    if has_t2cal:
        return f"{tag}-t2cal", f"{mp or 'custom'}, {pbl or profile}, {lsm}, local T2 calibration"
    return tag, f"{mp or 'custom'}, {pbl or profile}, {lsm}"


# --------------------------------------------------------------------------- Storage Layer


class VerifyStore:
    """Unified read/write store over local staging dir and/or Source Cooperative S3."""

    def __init__(
        self,
        *,
        local_root: Path | None = None,
        upload: bool = False,
        session_name: str = "sf-woof-verify",
    ) -> None:
        self.local_root = local_root
        self.upload = upload
        self.session_name = session_name
        self._s3 = None

    def _s3_client(self):
        if self._s3 is None:
            from run_live_scheduler import mint_fresh_sts, s3_client_from_sts

            sts = mint_fresh_sts(self.session_name)
            self._s3 = s3_client_from_sts(sts)
        return self._s3

    def _local_path(self, rel_key: str) -> Path | None:
        return (self.local_root / rel_key) if self.local_root is not None else None

    def read_bytes(self, rel_key: str, *, allow_public: bool = True) -> bytes | None:
        lp = self._local_path(rel_key)
        if lp is not None and lp.exists():
            return lp.read_bytes()
        if self.upload:
            try:
                obj = self._s3_client().get_object(Bucket=S3_BUCKET, Key=f"{S3_PREFIX}/{rel_key}")
                return obj["Body"].read()
            except Exception:
                pass
        if allow_public:
            try:
                return http_get_retry(f"{PUBLIC_BASE}/{rel_key}", timeout=30, retries=2)
            except Exception:
                return None
        return None

    def write_bytes(
        self, rel_key: str, data: bytes, *, content_type: str, cache_control: str
    ) -> None:
        lp = self._local_path(rel_key)
        if lp is not None:
            lp.parent.mkdir(parents=True, exist_ok=True)
            lp.write_bytes(data)
        if self.upload:
            s3 = self._s3_client()
            last_err: Exception | None = None
            for att in range(4):
                try:
                    s3.put_object(
                        Bucket=S3_BUCKET,
                        Key=f"{S3_PREFIX}/{rel_key}",
                        Body=data,
                        ContentType=content_type,
                        CacheControl=cache_control,
                    )
                    return
                except Exception as exc:
                    last_err = exc
                    if att < 3:
                        time.sleep(2**att)
            raise RuntimeError(f"S3 upload failed for {rel_key}: {last_err}")

    def list_cycle_keys(self) -> list[str]:
        keys: set[str] = set()
        if self.local_root is not None:
            cdir = self.local_root / "verify" / "cycles"
            if cdir.exists():
                keys.update(p.name[:-8] for p in cdir.glob("*.json.gz"))
        if self.upload:
            try:
                s3 = self._s3_client()
                prefix = f"{S3_PREFIX}/verify/cycles/"
                paginator = s3.get_paginator("list_objects_v2")
                for page in paginator.paginate(Bucket=S3_BUCKET, Prefix=prefix):
                    for item in page.get("Contents", []):
                        name = Path(item["Key"]).name
                        if name.endswith(".json.gz"):
                            keys.add(name[:-8])
            except Exception as exc:
                log(f"Warning listing verify/cycles on S3: {exc}")
        return sorted(keys)

    def discover_live_runs(self, candidates: list[str]) -> list[str]:
        """Discover completed live runs via S3 prefix listing or public provenance probes."""
        found: set[str] = set()
        cand_set = set(candidates)
        if self.upload:
            try:
                s3 = self._s3_client()
                prefix = f"{S3_PREFIX}/live/runs/"
                paginator = s3.get_paginator("list_objects_v2")
                for page in paginator.paginate(Bucket=S3_BUCKET, Prefix=prefix, Delimiter="/"):
                    for cp in page.get("CommonPrefixes", []):
                        cyc = cp["Prefix"].rstrip("/").split("/")[-1]
                        if cyc in cand_set:
                            found.add(cyc)
                if found:
                    return sorted(found)
            except Exception as exc:
                log(f"S3 live/runs list unavailable ({exc}); falling back to HTTPS probe")

        with cf.ThreadPoolExecutor(max_workers=8) as ex:
            results = list(
                ex.map(lambda c: (c, http_exists(f"{PUBLIC_BASE}/live/runs/{c}/provenance.json")), candidates)
            )
        return sorted(c for c, ok in results if ok)


# --------------------------------------------------------------------------- WOOF Extractors


def _compute_station_indices(
    xlat: np.ndarray, xlon: np.ndarray, hgt: np.ndarray, stations_all: list[dict]
) -> dict[str, tuple[int, int, float, dict]]:
    st_ij: dict[str, tuple[int, int, float, dict]] = {}
    for s in stations_all:
        hit = nearest_idx(xlat, xlon, s["lat"], s["lon"], max_deg=0.04)
        if hit is not None:
            iy, ix, _ = hit
            st_ij[s["id"]] = (iy, ix, float(hgt[iy, ix]), s)
    return st_ij


def _vector_records_for_lead(
    st_ij: dict[str, tuple[int, int, float, dict]],
    slabs: dict[str, np.ndarray | None],
    base0: dict[str, np.ndarray | None],
) -> dict[str, dict[str, Any]]:
    sids = list(st_ij.keys())
    iys = np.array([st_ij[k][0] for k in sids], dtype=int)
    ixs = np.array([st_ij[k][1] for k in sids], dtype=int)
    zms = [st_ij[k][2] for k in sids]

    def sl(name: str) -> np.ndarray | None:
        arr = slabs.get(name)
        return arr[iys, ixs] if arr is not None else None

    t2_v = sl("T2")
    t2_raw_v = sl("T2_RAW")
    q2_v = sl("Q2")
    p_v = sl("PSFC")
    u_v = sl("U10")
    v_v = sl("V10")
    snowh_v = sl("SNOWH")
    snow_v = sl("SNOW")
    tcc_v = sl("TCC")

    rain_v = None
    if slabs.get("RAINNC") is not None and base0.get("RAINNC") is not None:
        r_cur = slabs["RAINNC"][iys, ixs] + (slabs["RAINC"][iys, ixs] if slabs.get("RAINC") is not None else 0.0)
        rain_v = r_cur - base0["RAINNC"]
    snownc_v = (slabs["SNOWNC"][iys, ixs] - base0["SNOWNC"]) if (slabs.get("SNOWNC") is not None and base0.get("SNOWNC") is not None) else None
    snowfac_v = (slabs["SNOWFALLAC"][iys, ixs] - base0["SNOWFALLAC"]) if (slabs.get("SNOWFALLAC") is not None and base0.get("SNOWFALLAC") is not None) else None

    out: dict[str, dict[str, Any]] = {}
    for j, sid in enumerate(sids):
        s = st_ij[sid][3]
        zm = zms[j]
        t_pub = (float(t2_v[j]) - 273.15) * 1.8 + 32.0
        rec: dict[str, Any] = {"hgt_m": round(zm, 1), "t2_f": round(t_pub, 2)}
        if s.get("elev_m") is not None:
            rec["t2_adj_f"] = round(t_pub - LAPSE_F_PER_M * (float(s["elev_m"]) - zm), 2)
        if t2_raw_v is not None:
            t_orig = (float(t2_raw_v[j]) - 273.15) * 1.8 + 32.0
            rec["t2_raw_f"] = round(t_orig, 2)
            if s.get("elev_m") is not None:
                rec["t2_adj_raw_f"] = round(t_orig - LAPSE_F_PER_M * (float(s["elev_m"]) - zm), 2)
        if q2_v is not None and p_v is not None:
            td = tdew_f_from_q_p(float(q2_v[j]), float(p_v[j]))
            if td is not None:
                rec["td_f"] = round(min(td, t_pub), 2)
        if u_v is not None and v_v is not None:
            rec["wspd_mph"] = round(math.hypot(float(u_v[j]), float(v_v[j])) * MPH, 2)
        if rain_v is not None:
            rec["precip_in"] = round(max(0.0, float(rain_v[j])) / 25.4, 3)
        if snowfac_v is not None:
            rec["snowfall_in"] = round(max(0.0, float(snowfac_v[j])) / 25.4, 2)
        elif snownc_v is not None:
            swe_in = max(0.0, float(snownc_v[j])) / 25.4
            rec["snow_swe_in"] = round(swe_in, 3)
            rec["snowfall_in"] = round(swe_in * 10.0, 2)
        if snowh_v is not None:
            rec["snowd_in"] = round(max(0.0, float(snowh_v[j])) * 39.3701, 2)
        if snow_v is not None:
            rec["swe_in"] = round(max(0.0, float(snow_v[j])) / 25.4, 3)
        if tcc_v is not None:
            rec["sky"] = round(max(0.0, min(1.0, float(tcc_v[j]))), 3)
        out[sid] = rec
    return out


def extract_woof_from_npz_dir(
    run_dir: Path,
    stations_all: list[dict],
    leads: list[int],
    *,
    t2_cal_betas: dict[str, list[float]] | None = None,
) -> tuple[str, dict[str, dict[int, dict[str, dict]]], bool, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Extract d01/d02 station values from a run directory containing .npz files.

    When `t2_cal_betas` is provided (from live `manifest.json["t2_calibration"]["betas"]`),
    replays the exact published pure-WOOF T2 calibration onto `T2` while retaining raw
    physics temperature in `t2_raw_f` / `t2_adj_raw_f` for zero-feedback online training.
    """
    cyc, _, _ = parse_cycle(run_dir.name)
    out: dict[str, dict[int, dict[str, dict]]] = {"d01": {}, "d02": {}}
    used_snowfallac = False
    grids: dict[str, tuple[np.ndarray, np.ndarray]] = {}

    for dom in ("d01", "d02"):
        sfc_p = run_dir / f"{dom}_sfc.npz"
        st_p = run_dir / f"{dom}_static.npz"
        if not (sfc_p.exists() and st_p.exists()):
            continue

        with np.load(st_p, allow_pickle=False) as S:
            xlat = S["XLAT"][0] if S["XLAT"].ndim == 3 else S["XLAT"]
            xlon = S["XLONG"][0] if S["XLONG"].ndim == 3 else S["XLONG"]
            hgt = S["HGT"][0] if S["HGT"].ndim == 3 else S["HGT"]
            grids[dom] = (np.array(xlat, copy=True), np.array(xlon, copy=True))

        st_ij = _compute_station_indices(xlat, xlon, hgt, stations_all)
        if not st_ij:
            continue

        with np.load(sfc_p, allow_pickle=False) as W:
            keys = set(W.files)
            files = [str(x) for x in W["files"]]
            t0 = dt.datetime.strptime(files[0][11:30], "%Y-%m-%d_%H_%M_%S").replace(tzinfo=dt.timezone.utc)
            lead_to_idx: dict[int, int] = {}
            valid_times_all: list[dt.datetime] = []
            lead_hours_all: list[float] = []
            for idx, fn in enumerate(files):
                tf = dt.datetime.strptime(fn[11:30], "%Y-%m-%d_%H_%M_%S").replace(tzinfo=dt.timezone.utc)
                dh = (tf - t0).total_seconds() / 3600.0
                valid_times_all.append(tf)
                lead_hours_all.append(dh)
                if abs(dh - round(dh)) < 1e-3:
                    lead_to_idx[int(round(dh))] = idx

            need_leads = [L for L in leads if L in lead_to_idx]
            if not need_leads:
                continue

            if "SNOWFALLAC" in keys:
                used_snowfallac = True

            # Optional bit-exact replay of published pure-WOOF T2 calibration on hourly frames
            t2_cal_k_by_idx: dict[int, np.ndarray] = {}
            if t2_cal_betas and "T2" in keys and "U10" in keys and "V10" in keys:
                import woof_t2_calibrate as t2c

                hr_leads = sorted(lead_to_idx.keys())
                hr_idxs = [lead_to_idx[L] for L in hr_leads]
                t2_sub_f = (np.asarray(W["T2"][hr_idxs], dtype=np.float32) - 273.15) * 1.8 + 32.0
                wspd_sub = np.hypot(
                    np.asarray(W["U10"][hr_idxs], dtype=np.float32),
                    np.asarray(W["V10"][hr_idxs], dtype=np.float32),
                ) * MPH
                sw_sub = np.asarray(W["SWDOWN"][hr_idxs], dtype=np.float32) if "SWDOWN" in keys else None
                tcc_sub = np.clip(np.asarray(W["TCC"][hr_idxs], dtype=np.float32), 0.0, 1.0) if "TCC" in keys else None
                t2_cal_f, _delta, _st = t2c.calibrate_t2_grid(
                    t2_sub_f,
                    hgt,
                    1.0 if dom == "d01" else (1.0 / 3.0),
                    wspd_sub,
                    [valid_times_all[i] for i in hr_idxs],
                    [lead_hours_all[i] for i in hr_idxs],
                    t2_cal_betas,
                    swdown=sw_sub,
                    tcc=tcc_sub,
                )
                t2_cal_k = (t2_cal_f - 32.0) / 1.8 + 273.15
                for pos, orig_idx in enumerate(hr_idxs):
                    t2_cal_k_by_idx[orig_idx] = t2_cal_k[pos]

            sids = list(st_ij.keys())
            iys = np.array([st_ij[k][0] for k in sids], dtype=int)
            ixs = np.array([st_ij[k][1] for k in sids], dtype=int)
            idx_0 = lead_to_idx.get(0, 0)
            base0 = {
                "RAINNC": (W["RAINNC"][idx_0, iys, ixs] + (W["RAINC"][idx_0, iys, ixs] if "RAINC" in keys else 0.0)) if "RAINNC" in keys else None,
                "SNOWNC": W["SNOWNC"][idx_0, iys, ixs] if "SNOWNC" in keys else None,
                "SNOWFALLAC": W["SNOWFALLAC"][idx_0, iys, ixs] if "SNOWFALLAC" in keys else None,
            }
            var_names = ("T2", "Q2", "PSFC", "U10", "V10", "RAINNC", "RAINC", "SNOWNC", "SNOWFALLAC", "SNOWH", "SNOW", "TCC")
            for L in need_leads:
                idx = lead_to_idx[L]
                slabs = {vn: (W[vn][idx] if vn in keys else None) for vn in var_names}
                if idx in t2_cal_k_by_idx:
                    slabs["T2_RAW"] = slabs["T2"]
                    slabs["T2"] = t2_cal_k_by_idx[idx]
                out[dom][L] = _vector_records_for_lead(st_ij, slabs, base0)

    x1, y1 = grids.get("d01", (np.empty((0, 0)), np.empty((0, 0))))
    x2, y2 = grids.get("d02", (np.empty((0, 0)), np.empty((0, 0))))
    return cyc, out, used_snowfallac, (x1, y1, x2, y2)


def fetch_live_run_npz(cycle_z: str, cache_dir: Path) -> tuple[Path, dict[str, Any]]:
    dest = cache_dir / "runs" / cycle_z
    dest.mkdir(parents=True, exist_ok=True)
    base = f"{PUBLIC_BASE}/live/runs/{cycle_z}"
    prov_p = dest / "provenance.json"
    if not prov_p.exists():
        prov_p.write_bytes(http_get_retry(f"{base}/provenance.json", timeout=30))
    prov = json.loads(prov_p.read_text())
    if prov.get("qa", {}).get("pass") is False:
        raise RuntimeError(f"{cycle_z} failed forecast QA in provenance.json")

    # Fetch optional manifest.json to detect published pure-WOOF T2 calibration & exact betas
    man_p = dest / "manifest.json"
    if not man_p.exists():
        try:
            man_p.write_bytes(http_get_retry(f"{base}/manifest.json", timeout=20, retries=2))
        except Exception:
            pass
    if man_p.exists():
        try:
            man = json.loads(man_p.read_text())
            if isinstance(man.get("t2_calibration"), dict) and man["t2_calibration"].get("betas"):
                prov["t2_calibration"] = man["t2_calibration"]
        except Exception:
            pass

    for fn in ("d01_sfc.npz", "d01_static.npz", "d02_sfc.npz", "d02_static.npz"):
        fp = dest / fn
        if fp.exists():
            continue
        try:
            fp.write_bytes(http_get_retry(f"{base}/{fn}", timeout=120))
        except Exception as exc:
            if fn.startswith("d01"):
                raise RuntimeError(f"Failed downloading {base}/{fn}: {exc}") from exc
    return dest, prov


def extract_woof_from_icechunk(
    cycle_z: str, stations_all: list[dict], leads: list[int]
) -> tuple[str, dict[str, dict[int, dict[str, dict]]], bool, tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]]:
    """Fallback read-only extraction from Source Cooperative store.icechunk."""
    import icechunk
    import zarr

    cyc, _, t_init = parse_cycle(cycle_z)
    storage = icechunk.s3_storage(
        bucket=S3_BUCKET,
        prefix=f"{S3_PREFIX}/store.icechunk",
        endpoint_url="https://data.source.coop",
        region="us-west-2",
        anonymous=True,
        force_path_style=True,
    )
    repo = icechunk.Repository.open(storage)
    session = repo.readonly_session("main")
    root = zarr.open_group(session.store, mode="r")

    fc = root["forecasts"]
    init_hours = np.asarray(fc["init_time"][:], dtype=np.int64)
    target_h = int(t_init.timestamp() // 3600)
    matches = np.nonzero(init_hours == target_h)[0]
    if matches.size == 0:
        raise RuntimeError(f"{cycle_z} not found on store.icechunk init_time axis")
    init_idx = int(matches[0])
    if not bool(fc["cycle_available"][init_idx]):
        raise RuntimeError(f"{cycle_z} not marked cycle_available on store.icechunk")

    out: dict[str, dict[int, dict[str, dict]]] = {"d01": {}, "d02": {}}
    grids: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    used_snowfallac = False

    for dom in ("d01", "d02"):
        if dom not in fc or dom not in root["static"]:
            continue
        sg = root["static"][dom]
        xlat = np.asarray(sg["XLAT"][:], dtype=np.float32)
        xlon = np.asarray(sg["XLONG"][:], dtype=np.float32)
        hgt = np.asarray(sg["HGT"][:], dtype=np.float32)
        if xlat.ndim == 3:
            xlat, xlon, hgt = xlat[0], xlon[0], hgt[0]
        grids[dom] = (xlat, xlon)
        st_ij = _compute_station_indices(xlat, xlon, hgt, stations_all)
        if not st_ij:
            continue

        dg = fc[dom]
        lead_mins = np.asarray(dg["lead_minutes"][:], dtype=np.int32)
        lead_to_idx = {int(m // 60): int(i) for i, m in enumerate(lead_mins) if m % 60 == 0}
        need_leads = [L for L in leads if L in lead_to_idx]
        if not need_leads:
            continue

        keys = set(dg.keys())
        if "SNOWFALLAC" in keys:
            used_snowfallac = True
        sids = list(st_ij.keys())
        iys = np.array([st_ij[k][0] for k in sids], dtype=int)
        ixs = np.array([st_ij[k][1] for k in sids], dtype=int)
        idx_0 = lead_to_idx.get(0, 0)
        base0 = {
            "RAINNC": np.asarray(dg["RAINNC"][init_idx, idx_0, :, :])[iys, ixs] if "RAINNC" in keys else None,
            "SNOWNC": np.asarray(dg["SNOWNC"][init_idx, idx_0, :, :])[iys, ixs] if "SNOWNC" in keys else None,
            "SNOWFALLAC": np.asarray(dg["SNOWFALLAC"][init_idx, idx_0, :, :])[iys, ixs] if "SNOWFALLAC" in keys else None,
        }
        var_names = ("T2", "Q2", "PSFC", "U10", "V10", "RAINNC", "SNOWNC", "SNOWFALLAC", "SNOWH", "SNOW", "TCC")
        for L in need_leads:
            idx = lead_to_idx[L]
            slabs: dict[str, np.ndarray | None] = {vn: (np.asarray(dg[vn][init_idx, idx, :, :]) if vn in keys else None) for vn in var_names}
            slabs["RAINC"] = None
            out[dom][L] = _vector_records_for_lead(st_ij, slabs, base0)

    x1, y1 = grids.get("d01", (np.empty((0, 0)), np.empty((0, 0))))
    x2, y2 = grids.get("d02", (np.empty((0, 0)), np.empty((0, 0))))
    return cyc, out, used_snowfallac, (x1, y1, x2, y2)


# --------------------------------------------------------------------------- Live Obs & HRRR Fetchers


def _td_f_from_tf_rh(t_f: float, rh_pct: float) -> float | None:
    if not (math.isfinite(t_f) and math.isfinite(rh_pct) and 1.0 <= rh_pct <= 100.0):
        return None
    tc = (t_f - 32.0) / 1.8
    gamma = math.log(rh_pct / 100.0) + (17.625 * tc) / (243.04 + tc)
    return (243.04 * gamma / (17.625 - gamma)) * 1.8 + 32.0


def fetch_raws_hads_fixed(st: dict, start_utc: dt.datetime, end_utc: dt.datetime) -> dict[str, dict]:
    """Fetch RAWS obs via NWS API + IEM HADS with fixed `utc_valid` timestamp column."""
    sid, obs = fetch_raws_one(st, start_utc, end_utc)
    t0 = start_utc - dt.timedelta(hours=2)
    t1 = end_utc + dt.timedelta(days=1)
    url = (
        f"https://mesonet.agron.iastate.edu/cgi-bin/request/hads.py?stations={sid}"
        f"&network=NM_DCP&year1={t0.year}&month1={t0.month}&day1={t0.day}"
        f"&year2={t1.year}&month2={t1.month}&day2={t1.day}&what=txt&delim=comma"
    )
    txt = http_get_retry(url, timeout=45).decode("utf-8", errors="replace")
    best_off: dict[str, float] = {}
    for row in csv.DictReader(io.StringIO(txt)):
        ts_str = (row.get("utc_valid") or row.get("valid") or "").strip()
        if not ts_str:
            continue
        try:
            ts = dt.datetime.strptime(ts_str[:16], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
        except Exception:
            continue
        hr = (ts + dt.timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
        off = abs((ts - hr).total_seconds())
        if off > 900:
            continue
        key = hr.strftime("%Y-%m-%dT%H:00Z")
        if key in best_off and off >= best_off[key]:
            continue
        rec: dict[str, float] = {}
        for col, val in row.items():
            if not col or val in ("", "M", "None", None):
                continue
            try:
                fv = float(val)
            except Exception:
                continue
            if col.startswith("TAIRG") and -60 <= fv <= 120:
                rec["t2_f"] = round(fv, 2)
            elif col.startswith("USIRG") and 0 <= fv <= 150:
                rec["wspd_mph"] = round(fv, 2)
            elif col.startswith("UPHRG") and 0 <= fv <= 180:
                rec["gust_mph"] = round(fv, 2)
            elif col.startswith("XRIRG") and 1 <= fv <= 100:
                rec["_rh"] = fv
        if "t2_f" in rec and "_rh" in rec:
            td = _td_f_from_tf_rh(rec["t2_f"], rec["_rh"])
            if td is not None:
                rec["td_f"] = round(min(td, rec["t2_f"]), 2)
        rec.pop("_rh", None)
        if rec:
            best_off[key] = off
            cur = obs.setdefault(key, {})
            for k, v in rec.items():
                cur.setdefault(k, v)
    return obs


def fetch_tier1_obs_range(
    stations_meta: list[dict], obs_start: dt.datetime, obs_end: dt.datetime
) -> dict[str, dict[str, dict]]:
    asos_list = [s for s in stations_meta if s["network"] == "ASOS"]
    sntl_list = [s for s in stations_meta if s["network"] == "SNOTEL"]
    raws_list = [s for s in stations_meta if s["network"] == "RAWS"]
    obs = fetch_asos_batch(asos_list, obs_start, obs_end)
    with cf.ThreadPoolExecutor(max_workers=3) as ex:
        for sid, data in ex.map(lambda s: fetch_snotel_one(s, obs_start, obs_end), sntl_list):
            obs[sid] = data
    for s in sntl_list:
        if not obs.get(s["id"]):
            time.sleep(1.5)
            _, obs[s["id"]] = fetch_snotel_one(s, obs_start, obs_end)
    for s in raws_list:
        obs[s["id"]] = fetch_raws_hads_fixed(s, obs_start, obs_end)
    return obs


def _decode_char(arr: Any, k: int) -> str:
    raw = arr[k]
    if hasattr(raw, "tobytes"):
        return raw.tobytes().decode("utf-8", errors="ignore").strip("\x00").strip()
    return str(raw).strip()


def _parse_madis_hour(
    valid_iso: str, ref_meta: dict[str, dict], pro_ids: set[str], elev_fix: dict[str, float]
) -> dict[str, dict]:
    import netCDF4

    t_target = dt.datetime.strptime(valid_iso, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc)
    ymd, hh = t_target.strftime("%Y%m%d"), t_target.strftime("%H")
    url_arch = f"https://madis-data.ncep.noaa.gov/madisPublic1/data/archive/{ymd[:4]}/{ymd[4:6]}/{ymd[6:8]}/LDAD/mesonet/netCDF/{ymd}_{hh}00.gz"
    url_live = f"https://madis-data.ncep.noaa.gov/madisPublic1/data/LDAD/mesonet/netCDF/{ymd}_{hh}00.gz"
    try:
        gz_bytes = http_get_retry(url_arch, timeout=45, retries=2)
    except Exception:
        gz_bytes = http_get_retry(url_live, timeout=45, retries=3)
    nc_bytes = gzip.decompress(gz_bytes)

    canonical_ids = set(ref_meta.keys())
    with NC_LOCK:
        nc = netCDF4.Dataset("madis", memory=nc_bytes)
        try:
            lat = np.asarray(nc["latitude"][:], float)
            lon = np.asarray(nc["longitude"][:], float)
            near = (lat > 35.46) & (lat < 35.97) & (lon > -106.16) & (lon < -105.62)
            idxs = np.nonzero(near)[0]
            if idxs.size == 0:
                return {}
            sid_arr = netCDF4.chartostring(nc["stationId"][:])
            ot = np.asarray(nc["observationTime"][:], float)
            tmp_var = nc["temperature"][:]
            tmp_vals = np.asarray(tmp_var, float)
            tmp_mask = np.ma.getmaskarray(tmp_var)
            tdd = np.asarray(nc["temperatureDD"][:])
            ws_var = nc["windSpeed"][:]
            ws_vals = np.asarray(ws_var, float)
            ws_mask = np.ma.getmaskarray(ws_var)
            wdd = np.asarray(nc["windSpeedDD"][:]) if "windSpeedDD" in nc.variables else None
        finally:
            nc.close()

    t_epoch = t_target.timestamp()
    best: dict[str, tuple[tuple[int, float], dict]] = {}
    for k in idxs:
        sid = str(sid_arr[k]).strip()
        if sid not in canonical_ids or tmp_mask[k]:
            continue
        dd_ch = _decode_char(tdd, k) or "?"
        rk = RANK_MAP.get(dd_ch, 0)
        ot_k = float(ot[k])
        if not math.isfinite(ot_k):
            continue
        t_val = float(tmp_vals[k])
        if not (180.0 <= t_val <= 340.0):
            continue
        ws_val, wdd_ch = None, None
        if not ws_mask[k]:
            wv = float(ws_vals[k])
            if math.isfinite(wv) and 0.0 <= wv <= 100.0:
                ws_val = wv * MPH
                wdd_ch = _decode_char(wdd, k) if wdd is not None else None
        rec = {
            "sid": sid,
            "tier": "tier1b" if sid in pro_ids else "tier2",
            "t_f": (t_val - 273.15) * 1.8 + 32.0,
            "dd": dd_ch,
            "ws": ws_val,
            "wdd": wdd_ch,
            "elev_m": elev_fix.get(sid, ref_meta[sid]["elev_m"]),
        }
        skey = (-rk, abs(ot_k - t_epoch))
        if sid not in best or skey < best[sid][0]:
            best[sid] = (skey, rec)
    return {sid: val[1] for sid, val in best.items()}


def fetch_madis_hours(
    valid_isos: list[str], madis_cfg: dict[str, Any]
) -> dict[str, dict[str, dict]]:
    pro_ids = set(madis_cfg["pro_ids"])
    elev_fix = {k: float(v) for k, v in madis_cfg.get("elev_fix", {}).items()}
    ref_meta = madis_cfg["stations"]
    out: dict[str, dict[str, dict]] = {}

    def _one(vt: str):
        try:
            return vt, _parse_madis_hour(vt, ref_meta, pro_ids, elev_fix), None
        except Exception as exc:
            return vt, {}, str(exc)

    with cf.ThreadPoolExecutor(max_workers=6) as ex:
        for vt, recs, err in ex.map(_one, sorted(set(valid_isos))):
            if err:
                log(f"[warn] MADIS {vt} failed: {err}")
            out[f"{vt[:13]}:00Z"] = recs
    return out


def _parse_cocorahs_val(val: str, trace_val: float) -> float | None:
    sv = (val or "").strip()
    if not sv or sv.upper() in ("NA", "N/A", "M", "NULL"):
        return None
    if sv.upper() == "T":
        return trace_val
    try:
        return float(sv)
    except Exception:
        return None


def fetch_cocorahs_range(
    start_utc: dt.datetime,
    end_utc: dt.datetime,
    xlat1: np.ndarray,
    xlon1: np.ndarray,
    xlat2: np.ndarray,
    xlon2: np.ndarray,
) -> tuple[dict[str, dict], dict[tuple[str, str], dict]]:
    """Fetch CoCoRaHS Santa Fe County daily reports and pair onto 12Z->12Z cycles."""
    s_mt = (start_utc - dt.timedelta(days=1)).astimezone(MT_TZ).strftime("%m/%d/%Y")
    e_mt = (end_utc + dt.timedelta(days=1)).astimezone(MT_TZ).strftime("%m/%d/%Y")
    url = (
        "https://data.cocorahs.org/export/exportreports.aspx"
        f"?ReportType=Daily&dtf=1&Format=CSV&State=NM&County=SF"
        f"&ReportDateType=reportdate&StartDate={s_mt}&EndDate={e_mt}&TimesInGMT=False"
    )
    txt = http_get_retry(url, timeout=45).decode("utf-8", errors="replace")
    meta: dict[str, dict] = {}
    idx: dict[tuple[str, str], dict] = {}
    for row in csv.DictReader(io.StringIO(txt)):
        r = {k.strip(): (v.strip() if v is not None else "") for k, v in row.items()}
        sid = r.get("StationNumber", "")
        if not sid:
            continue
        try:
            lat, lon = float(r["Latitude"]), float(r["Longitude"])
        except Exception:
            continue
        if sid not in meta:
            meta[sid] = {
                "id": sid,
                "name": r.get("StationName", sid),
                "lat": lat,
                "lon": lon,
                "in_d02": xlat2.size > 0 and nearest_idx(xlat2, xlon2, lat, lon, max_deg=0.04) is not None,
                "in_d01": xlat1.size > 0 and nearest_idx(xlat1, xlon1, lat, lon, max_deg=0.04) is not None,
            }
        if not meta[sid]["in_d02"]:
            continue
        try:
            dt_local = dt.datetime.strptime(
                f"{r.get('ObservationDate', '')} {r.get('ObservationTime', '')}", "%Y-%m-%d %I:%M %p"
            ).replace(tzinfo=MT_TZ)
        except Exception:
            continue
        dt_utc = dt_local.astimezone(dt.timezone.utc)
        end_12z = dt_utc.replace(hour=12, minute=0, second=0, microsecond=0)
        if (dt_utc - end_12z).total_seconds() < -12 * 3600:
            end_12z -= dt.timedelta(days=1)
        elif (dt_utc - end_12z).total_seconds() > 12 * 3600:
            end_12z += dt.timedelta(days=1)
        dt_from_12z_h = (dt_utc - end_12z).total_seconds() / 3600.0
        if not (-2.0 <= dt_from_12z_h <= 4.0):
            continue
        paired_cyc_z = (end_12z - dt.timedelta(hours=24)).strftime("%Y-%m-%dT%HZ")
        idx[(paired_cyc_z, sid)] = {
            "precip_in": _parse_cocorahs_val(r.get("TotalPrecipAmt", ""), 0.005),
            "snow_in": _parse_cocorahs_val(r.get("NewSnowDepth", ""), 0.05),
        }
    return meta, idx


# --------------------------------------------------------------------------- HRRR Byte-Range GRIB2 Decoder


def _hrrr_records(base: str, f: int) -> list[tuple[str, int, int | None]]:
    lines = http_get_retry(f"{base}{f:02d}.grib2.idx", timeout=60).decode().strip().splitlines()
    rec = [ln.split(":") for ln in lines]
    out = []
    for i, r in enumerate(rec):
        a = int(r[1])
        b = int(rec[i + 1][1]) - 1 if i + 1 < len(rec) else None
        out.append((":".join(r[3:]), a, b))
    return out


def _hrrr_want(f: int, name: str) -> str | None:
    parts = name.split(":")
    var, lev = (parts[0] if len(parts) > 0 else ""), (parts[1] if len(parts) > 1 else "")
    step = parts[2] if len(parts) > 2 else ""
    if f == 0 and var == "HGT" and lev == "surface":
        return "hgt"
    if f == 0 and var == "SNOD" and lev == "surface":
        return "snod0"
    if var == "TMP" and lev == "2 m above ground":
        return "t2"
    if var == "DPT" and lev == "2 m above ground":
        return "td2"
    if var == "UGRD" and lev == "10 m above ground":
        return "u10"
    if var == "VGRD" and lev == "10 m above ground":
        return "v10"
    if f > 0 and var == "WIND" and lev == "10 m above ground" and step == f"{f-1}-{f} hour max fcst":
        return "wmax"
    if f > 0 and var == "APCP" and lev == "surface" and step in (f"0-{f} hour acc fcst", f"0-{f // 24} day acc fcst" if f % 24 == 0 else "-"):
        return "apcp"
    if f > 0 and var == "ASNOW" and lev == "surface" and step in (f"0-{f} hour acc fcst", f"0-{f // 24} day acc fcst" if f % 24 == 0 else "-"):
        return "asnow"
    if var == "SNOD" and lev == "surface":
        return "snod"
    if var == "WEASD" and lev == "surface" and step in ("anl" if f == 0 else f"{f} hour fcst",):
        return "weasd"
    if var == "TCDC" and lev == "entire atmosphere":
        return "tcdc"
    return None


def decode_hrrr_cycles_in_process(
    cycles: list[str], leads: list[int], stations: list[dict]
) -> dict[str, dict]:
    import eccodes

    st_ij: dict[str, tuple[int, int, float]] | None = None
    ni = nj = None
    grid_lock = threading.Lock()

    def _one_cycle(cyc: str) -> tuple[str, dict]:
        nonlocal st_ij, ni, nj
        cyc_no_z = cyc.rstrip("Z")
        ymd, hh = cyc_no_z[:10].replace("-", ""), cyc_no_z[11:13]
        base = f"https://noaa-hrrr-bdp-pds.s3.amazonaws.com/hrrr.{ymd}/conus/hrrr.t{hh}z.wrfsfcf"
        need_f = sorted(set([0] + leads))

        def fetch_one(f: int) -> tuple[int, dict[str, bytes]]:
            got: dict[str, bytes] = {}
            for name, a, b in _hrrr_records(base, f):
                k = _hrrr_want(f, name)
                if k and k not in got:
                    got[k] = http_get_retry(f"{base}{f:02d}.grib2", rng=(a, b), timeout=60)
            return f, got

        raw: dict[int, dict[str, bytes]] = {}
        with cf.ThreadPoolExecutor(max_workers=4) as ex:
            for f, got in ex.map(fetch_one, need_f):
                raw[f] = got

        with ECC_LOCK:
            gid0 = eccodes.codes_new_from_message(raw[0]["hgt"])
            cur_ni, cur_nj = eccodes.codes_get(gid0, "Ni"), eccodes.codes_get(gid0, "Nj")
            hgt = eccodes.codes_get_values(gid0).reshape(cur_nj, cur_ni)
            with grid_lock:
                if st_ij is None or cur_ni != ni or cur_nj != nj:
                    ni, nj = cur_ni, cur_nj
                    lats = eccodes.codes_get_array(gid0, "latitudes").reshape(nj, ni)
                    lons = eccodes.codes_get_array(gid0, "longitudes").reshape(nj, ni)
                    lons = np.where(lons > 180.0, lons - 360.0, lons)
                    st_ij = {}
                    for s in stations:
                        cos_lat = math.cos(math.radians(s["lat"]))
                        d2 = (lats - s["lat"]) ** 2 + ((lons - s["lon"]) * cos_lat) ** 2
                        idx = int(np.argmin(d2))
                        iy, ix = divmod(idx, ni)
                        st_ij[s["id"]] = (iy, ix, float(hgt[iy, ix]))
            eccodes.codes_release(gid0)

        local_ij = st_ij
        result: dict[str, Any] = {"cycle": cyc_no_z, "leads": {}}
        for f in leads:
            dec: dict[str, np.ndarray] = {}
            with ECC_LOCK:
                for k, buf in raw[f].items():
                    if k in ("hgt", "snod0"):
                        continue
                    gid = eccodes.codes_new_from_message(buf)
                    dec[k] = eccodes.codes_get_values(gid).reshape(nj, ni)
                    eccodes.codes_release(gid)
            f_out: dict[str, dict] = {}
            for s in stations:
                sid = s["id"]
                iy, ix, _ = local_ij[sid]
                zh = float(hgt[iy, ix])
                rec: dict[str, Any] = {"hgt_m": round(zh, 1)}
                if "t2" in dec:
                    t_raw = (float(dec["t2"][iy, ix]) - 273.15) * 1.8 + 32.0
                    rec["t2_f"] = round(t_raw, 2)
                    if s.get("elev_m") is not None:
                        rec["t2_adj_f"] = round(t_raw - LAPSE_F_PER_M * (float(s["elev_m"]) - zh), 2)
                if "u10" in dec and "v10" in dec:
                    rec["wspd_mph"] = round(math.hypot(float(dec["u10"][iy, ix]), float(dec["v10"][iy, ix])) * MPH, 2)
                if "apcp" in dec:
                    rec["precip_in"] = round(float(dec["apcp"][iy, ix]) / 25.4, 3)
                if "asnow" in dec:
                    rec["snowfall_in"] = round(float(dec["asnow"][iy, ix]) * 39.3701, 2)
                if "snod" in dec:
                    rec["snowd_in"] = round(float(dec["snod"][iy, ix]) * 39.3701, 2)
                f_out[sid] = rec
            result["leads"][str(f)] = f_out
        return cyc_no_z, result

    out: dict[str, dict] = {}
    with cf.ThreadPoolExecutor(max_workers=min(3, max(1, len(cycles)))) as ex:
        for cyc_no_z, res in ex.map(_one_cycle, cycles):
            out[cyc_no_z] = res
    return out


def fetch_hrrr_stations_batch(
    cycles: list[str], leads: list[int], stations: list[dict], grib_python: Path
) -> dict[str, dict]:
    if not cycles:
        return {}
    try:
        import eccodes  # noqa: F401

        return decode_hrrr_cycles_in_process(cycles, leads, stations)
    except ImportError:
        pass

    with tempfile.TemporaryDirectory(prefix="sf_hrrr_") as tmp:
        req_p = Path(tmp) / "req.json"
        out_p = Path(tmp) / "out.json"
        req_p.write_text(json.dumps({"cycles": cycles, "leads": leads, "stations": stations}))
        subprocess.run(
            [str(grib_python), __file__, "_decode-hrrr", "--req", str(req_p), "--out", str(out_p)],
            check=True,
        )
        return json.loads(out_p.read_text())


# --------------------------------------------------------------------------- Cycle Record Builder


def build_cycle_record(
    *,
    cyc: str,
    leads: list[int],
    physics_tag: str,
    physics_label: str,
    woof_version: str,
    tier1_meta: list[dict],
    madis_meta: dict[str, dict],
    coco_meta: dict[str, dict],
    w_res: dict[str, dict[int, dict[str, dict]]],
    h_res: dict[str, Any],
    tier1_obs: dict[str, dict[str, dict]],
    madis_obs_for_valid: dict[str, dict[str, dict]],
    coco_idx: dict[tuple[str, str], dict],
    cocorahs_scored: bool,
    final: bool,
) -> dict[str, Any]:
    cyc_no_z, cyc_z, t_init = parse_cycle(cyc)
    h_leads = h_res.get("leads") or {}
    pairs: list[dict[str, Any]] = []
    stations_meta: dict[str, dict[str, Any]] = {}

    for s in tier1_meta:
        sid = s["id"]
        stations_meta[sid] = {
            "name": NAMES.get(s["name"], s["name"]),
            "network": s["network"],
            "elev_ft": round(float(s["elev_m"]) * FT),
            "grid": "333 m" if s["in_d02"] else "1 km",
            "in_d02": bool(s["in_d02"]),
        }

    for L in leads:
        vkey = (t_init + dt.timedelta(hours=L)).strftime("%Y-%m-%dT%H:00Z")
        d1L = w_res["d01"].get(L, {})
        d2L = w_res["d02"].get(L, {})
        hL = h_leads.get(str(L), {})

        # Tier 1 official stations
        for s in tier1_meta:
            sid = s["id"]
            ob = (tier1_obs.get(sid) or {}).get(vkey)
            m1, m2, mh = d1L.get(sid), d2L.get(sid), hL.get(sid)
            mb = m2 or m1
            if not (ob and mb and mh):
                continue
            if "t2_f" in ob and "t2_adj_f" in mb and "t2_adj_f" in mh:
                ot = round(float(ob["t2_f"]), 3)
                pairs.append({
                    "tier": "tier1", "var": "t2_adj", "cycle": cyc_z, "lead_h": L, "sid": sid,
                    "obs": ot, "woof": mb["t2_adj_f"], "hrrr": mh["t2_adj_f"],
                    **({"woof_raw": mb["t2_adj_raw_f"]} if mb.get("t2_adj_raw_f") is not None else {}),
                    "woof_d01": m1["t2_adj_f"] if m1 else None, "woof_d02": m2["t2_adj_f"] if m2 else None,
                })
                pairs.append({
                    "tier": "tier1", "var": "t2_raw", "cycle": cyc_z, "lead_h": L, "sid": sid,
                    "obs": ot, "woof": mb["t2_f"], "hrrr": mh["t2_f"],
                    **({"woof_raw": mb["t2_raw_f"]} if mb.get("t2_raw_f") is not None else {}),
                    "woof_d01": m1["t2_f"] if m1 else None, "woof_d02": m2["t2_f"] if m2 else None,
                })
            if "wspd_mph" in ob and "wspd_mph" in mb and "wspd_mph" in mh:
                pairs.append({
                    "tier": "tier1", "var": "wspd", "cycle": cyc_z, "lead_h": L, "sid": sid,
                    "obs": round(float(ob["wspd_mph"]), 3), "woof": mb["wspd_mph"], "hrrr": mh["wspd_mph"],
                })
            if "snowd_in" in ob and "snowd_in" in mb and "snowd_in" in mh:
                pairs.append({
                    "tier": "tier1", "var": "snowd", "cycle": cyc_z, "lead_h": L, "sid": sid,
                    "obs": round(float(ob["snowd_in"]), 3), "woof": mb["snowd_in"], "hrrr": mh["snowd_in"],
                })

        # Tier 1B & Tier 2 MADIS d02
        mad_hr = madis_obs_for_valid.get(vkey, {})
        for sid in sorted(madis_meta):
            ob = mad_hr.get(sid)
            m2, mh = d2L.get(sid), hL.get(sid)
            if not (ob and m2 and mh):
                continue
            tier = ob["tier"]
            if ob.get("dd") == "V" and ob.get("t_f") is not None and "t2_adj_f" in m2 and "t2_adj_f" in mh:
                pairs.append({
                    "tier": tier, "var": "t2_adj", "cycle": cyc_z, "lead_h": L, "sid": sid,
                    "obs": round(float(ob["t_f"]), 3), "woof": m2["t2_adj_f"], "hrrr": mh["t2_adj_f"],
                    **({"woof_raw": m2["t2_adj_raw_f"]} if m2.get("t2_adj_raw_f") is not None else {}),
                })
            if ob.get("wdd") == "V" and ob.get("ws") is not None and "wspd_mph" in m2 and "wspd_mph" in mh:
                pairs.append({
                    "tier": tier, "var": "wspd", "cycle": cyc_z, "lead_h": L, "sid": sid,
                    "obs": round(float(ob["ws"]), 3), "woof": m2["wspd_mph"], "hrrr": mh["wspd_mph"],
                })

    # CoCoRaHS 24h (only when init is 12Z and maturation window is ready)
    if cocorahs_scored and t_init.hour == 12 and 24 in leads:
        d2_24 = w_res["d02"].get(24, {})
        h_24 = h_leads.get("24", {})
        for sid in sorted(coco_meta):
            ob = coco_idx.get((cyc_z, sid))
            m2, mh = d2_24.get(sid), h_24.get(sid)
            if not (ob and m2 and mh):
                continue
            if ob.get("precip_in") is not None and "precip_in" in m2 and "precip_in" in mh:
                pairs.append({
                    "tier": "cocorahs", "var": "precip", "cycle": cyc_z, "lead_h": 24, "sid": sid,
                    "obs": round(float(ob["precip_in"]), 4), "woof": float(m2["precip_in"]), "hrrr": float(mh["precip_in"]),
                })
            if ob.get("snow_in") is not None and "snowfall_in" in m2 and "snowfall_in" in mh:
                pairs.append({
                    "tier": "cocorahs", "var": "snow", "cycle": cyc_z, "lead_h": 24, "sid": sid,
                    "obs": round(float(ob["snow_in"]), 3), "woof": float(m2["snowfall_in"]), "hrrr": float(mh["snowfall_in"]),
                })

    return {
        "schema": "sfwx.verify_cycle/v1",
        "cycle": cyc_z,
        "init_utc": t_init.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "init_hour_utc": t_init.hour,
        "physics_tag": physics_tag,
        "physics_label": physics_label,
        "woof_version": woof_version,
        "leads_requested": leads,
        "leads_scored": sorted({int(p["lead_h"]) for p in pairs}),
        "cocorahs_scored": cocorahs_scored,
        "final": final,
        "scored_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "stations_meta": stations_meta,
        "pairs": pairs,
    }


# --------------------------------------------------------------------------- Aggregator & Scorecard Builder


def _verdict(delta: float, ci: list[float], days: int, kind: str) -> str:
    lo, hi = ci
    if days < MIN_DAYS:
        return "too few days"
    if hi < 0 and -delta >= MIN_DIFF[kind]:
        return "this model"
    if lo > 0 and delta >= MIN_DIFF[kind]:
        return "HRRR"
    return "same"


def paired_block_stats(
    rows: list[dict[str, Any]],
    *,
    kind: str,
    block_by_date: bool = False,
    n_boot: int = 1000,
) -> dict[str, Any] | None:
    """Strict paired bootstrap over cycle (or UTC date when multiple inits/day exist)."""
    if not rows:
        return None
    by_blk: dict[str, list[tuple[float, float, float]]] = {}
    unique_cycles = set()
    for r in rows:
        unique_cycles.add(r["cycle"])
        bkey = r["cycle"][:10] if block_by_date else r["cycle"]
        by_blk.setdefault(bkey, []).append((float(r["obs"]), float(r["woof"]), float(r["hrrr"])))

    blks = sorted(by_blk.keys())
    n_b = len(blks)
    sum_ae_w = np.zeros(n_b, dtype=float)
    sum_ae_h = np.zeros(n_b, dtype=float)
    sum_e_w = np.zeros(n_b, dtype=float)
    sum_e_h = np.zeros(n_b, dtype=float)
    cnts = np.zeros(n_b, dtype=float)

    for i, b in enumerate(blks):
        arr = np.asarray(by_blk[b], dtype=float)
        ew = arr[:, 1] - arr[:, 0]
        eh = arr[:, 2] - arr[:, 0]
        sum_ae_w[i] = float(np.sum(np.abs(ew)))
        sum_ae_h[i] = float(np.sum(np.abs(eh)))
        sum_e_w[i] = float(np.sum(ew))
        sum_e_h[i] = float(np.sum(eh))
        cnts[i] = float(arr.shape[0])

    tot = float(np.sum(cnts))
    w_mae = float(np.sum(sum_ae_w) / tot)
    h_mae = float(np.sum(sum_ae_h) / tot)
    w_bias = float(np.sum(sum_e_w) / tot)
    h_bias = float(np.sum(sum_e_h) / tot)
    delta = w_mae - h_mae

    if n_b >= 2:
        rng = np.random.default_rng(2026)
        idx = rng.integers(0, n_b, size=(n_boot, n_b))
        btot = np.sum(cnts[idx], axis=1)
        bw = np.sum(sum_ae_w[idx], axis=1) / btot
        bh = np.sum(sum_ae_h[idx], axis=1) / btot
        bwb = np.sum(sum_e_w[idx], axis=1) / btot
        bhb = np.sum(sum_e_h[idx], axis=1) / btot
        bdelta = bw - bh
        ci = lambda x: [round(float(np.percentile(x, 2.5)), 2), round(float(np.percentile(x, 97.5)), 2)]
        w_ci, h_ci = ci(bw), ci(bh)
        wb_ci, hb_ci = ci(bwb), ci(bhb)
        d_ci = ci(bdelta)
        p_ahead = round(float(np.mean(bdelta < 0.0)), 3)
    else:
        w_ci = [round(w_mae, 2), round(w_mae, 2)]
        h_ci = [round(h_mae, 2), round(h_mae, 2)]
        wb_ci = [round(w_bias, 2), round(w_bias, 2)]
        hb_ci = [round(h_bias, 2), round(h_bias, 2)]
        d_ci = [round(delta, 2), round(delta, 2)]
        p_ahead = 1.0 if delta < 0 else (0.0 if delta > 0 else 0.5)

    n_days = n_b
    d_round = round(delta, 2)
    return {
        "n": int(tot),
        "days": n_days,
        "woof": round(w_mae, 2),
        "woof_ci": w_ci,
        "woof_bias": round(w_bias, 2),
        "hrrr": round(h_mae, 2),
        "hrrr_ci": h_ci,
        "hrrr_bias": round(h_bias, 2),
        "delta": d_round,
        "delta_ci": d_ci,
        "verdict": _verdict(d_round, d_ci, n_days, kind),
        "p_ahead": p_ahead,
    }


def _daily_series(rows: list[dict], cycles: list[str], has_leads: bool, leads_h: list[int]) -> dict[str, Any] | None:
    if not rows:
        return None
    out: dict[str, Any] = {}
    lead_keys = ["all"] + ([str(L) for L in leads_h if any(r["lead_h"] == L for r in rows)] if has_leads else [])
    for lk in lead_keys:
        sel = [r for r in rows if lk == "all" or str(r["lead_h"]) == lk]
        n, w, h = [], [], []
        for c in cycles:
            day = [r for r in sel if r["cycle"] == c]
            n.append(len(day))
            w.append(round(sum(abs(r["woof"] - r["obs"]) for r in day) / len(day), 3) if day else None)
            h.append(round(sum(abs(r["hrrr"] - r["obs"]) for r in day) / len(day), 3) if day else None)
        out[lk] = {"n": n, "w": w, "h": h}
    return out


def _verify_daily_pooling(measures: list[dict[str, Any]]) -> None:
    """Enforce exact scripts/build_scores.py pooling invariant across every measure & lead."""
    for m in measures:
        daily = m.get("daily")
        if not daily:
            continue
        targets = [("all", m)] + [(k, c) for k, c in (m.get("leads") or {}).items()]
        for lk, ref in targets:
            d = daily.get(lk)
            if not d:
                continue
            tot = sum(d["n"])
            pw = sum(x * k for x, k in zip(d["w"], d["n"]) if x is not None) / tot
            ph = sum(x * k for x, k in zip(d["h"], d["n"]) if x is not None) / tot
            if not (tot == ref["n"] and abs(pw - ref["woof"]) < 0.006 and abs(ph - ref["hrrr"]) < 0.006):
                raise AssertionError(
                    f"Pooling parity failure for {m['key']} lead={lk}: "
                    f"daily=({tot}, {pw:.4f}, {ph:.4f}) vs ref=({ref['n']}, {ref['woof']}, {ref['hrrr']})"
                )


def build_season_doc(
    *,
    key: str,
    label: str | None,
    rolling: bool,
    cycle_docs: list[dict[str, Any]],
    leads_h: list[int],
    n_boot: int = 1000,
) -> dict[str, Any]:
    if not cycle_docs:
        raise RuntimeError(f"Cannot build season '{key}' with 0 cycles")
    cycle_docs = sorted(cycle_docs, key=lambda d: d["cycle"])
    cycles = [d["cycle"] for d in cycle_docs]
    init_hours = sorted({int(d.get("init_hour_utc", 12)) for d in cycle_docs})
    block_by_date = len(init_hours) > 1
    all_pairs = [p for d in cycle_docs for p in d.get("pairs", [])]

    stations_meta: dict[str, dict[str, Any]] = {}
    for d in cycle_docs:
        for sid, sm in (d.get("stations_meta") or {}).items():
            stations_meta[sid] = sm

    def pick(mkey: str) -> list[dict[str, Any]]:
        tier, var, keep = DAILY_FILTERS[mkey]
        return [r for r in all_pairs if r["tier"] == tier and r["var"] == var and (keep is None or keep(r["obs"]))]

    def count_sids(rows: list[dict[str, Any]]) -> int:
        return len({r["sid"] for r in rows})

    rows_by_key = {k: pick(k) for k in DAILY_FILTERS}
    n_t1 = max(1, count_sids(rows_by_key["t_official"]))
    n_w1 = max(1, count_sids(rows_by_key["w_official"]))
    n_depth = max(1, count_sids(rows_by_key["depth"]))
    n_t2 = count_sids(rows_by_key["t_home"]) or 19
    n_pro = count_sids(rows_by_key["t_pro"]) or 6

    measure_specs = [
        ("t_official", "Temperature", f"{n_t1} airport, SNOTEL and fire-weather stations", f"{n_t1} official stations", "airports, SNOTEL snow sites, fire weather", "temp", "°F", True),
        ("t_home", "Temperature", f"{n_t2} home weather stations around Santa Fe", f"{n_t2} home stations", "citizen weather stations (CWOP)", "temp", "°F", True),
        ("t_pro", "Temperature", f"{n_pro} highway and agency stations around Santa Fe", f"{n_pro} highway and agency stations", "road weather and other networks (MADIS)", "temp", "°F", True),
        ("w_official", "Wind", f"{n_w1} airport and fire-weather stations", f"{n_w1} official stations", "airports and the Santa Fe watershed RAWS", "wind", "mph", True),
        ("w_home", "Wind", f"{count_sids(rows_by_key['w_home']) or n_t2} home weather stations around Santa Fe", f"{count_sids(rows_by_key['w_home']) or n_t2} home stations", "citizen weather stations (CWOP)", "wind", "mph", True),
        ("w_pro", "Wind", f"{count_sids(rows_by_key['w_pro']) or n_pro} highway and agency stations around Santa Fe", f"{count_sids(rows_by_key['w_pro']) or n_pro} highway and agency stations", "road weather and other networks (MADIS)", "wind", "mph", True),
        ("depth", "Snow on the ground", f"{n_depth} SNOTEL stations, when they had snow", "Snow on the ground", f"{n_depth} SNOTEL snow sites, when they had snow", "depth", "in", True),
        ("precip", "Rain and melted snow in 24 h", "CoCoRaHS observers around Santa Fe, wet days", "Rain and melted snow, 24 h", "CoCoRaHS observers, wet days", "precip", "in", False),
        ("snow", "New snow in 24 h", "CoCoRaHS observers around Santa Fe, snowy days", "New snow, 24 h", "CoCoRaHS observers, snowy days", "snow", "in", False),
    ]

    measures: list[dict[str, Any]] = []
    for mkey, what, where, lbl, detail, kind, units, has_leads in measure_specs:
        mrows = rows_by_key[mkey]
        overall = paired_block_stats(mrows, kind=kind, block_by_date=block_by_date, n_boot=n_boot)
        if not overall:
            continue
        m_obj: dict[str, Any] = {
            "key": mkey,
            "row": ROW_LABELS[mkey],
            "what": what,
            "where": where,
            "label": lbl,
            "detail": detail,
            "kind": kind,
            "units": units,
            **overall,
        }
        if has_leads:
            leads_blk = {}
            for L in leads_h:
                lrows = [r for r in mrows if r["lead_h"] == L]
                st_L = paired_block_stats(lrows, kind=kind, block_by_date=block_by_date, n_boot=n_boot)
                if st_L:
                    leads_blk[str(L)] = {
                        "woof": st_L["woof"],
                        "hrrr": st_L["hrrr"],
                        "delta": st_L["delta"],
                        "delta_ci": st_L["delta_ci"],
                        "n": st_L["n"],
                        "days": st_L["days"],
                        "verdict": st_L["verdict"],
                        "p_ahead": st_L["p_ahead"],
                    }
            if leads_blk:
                m_obj["leads"] = leads_blk
        daily = _daily_series(mrows, cycles, has_leads, leads_h)
        if daily:
            m_obj["daily"] = daily
        measures.append(m_obj)

    _verify_daily_pooling(measures)

    stations_out: list[dict[str, Any]] = []
    t1_rows = rows_by_key["t_official"]
    for sid, sm in stations_meta.items():
        srows = [r for r in t1_rows if r["sid"] == sid]
        st = paired_block_stats(srows, kind="temp", block_by_date=block_by_date, n_boot=n_boot)
        if not st:
            continue
        stations_out.append({
            "id": sid,
            "name": sm["name"],
            "network": sm["network"],
            "elev_ft": sm["elev_ft"],
            "grid": sm["grid"],
            "n": st["n"],
            "woof": st["woof"],
            "woof_ci": st["woof_ci"],
            "hrrr": st["hrrr"],
            "hrrr_ci": st["hrrr_ci"],
            "delta": st["delta"],
            "delta_ci": st["delta_ci"],
        })
    stations_out.sort(key=lambda r: -r["elev_ft"])

    latest_doc = cycle_docs[-1]
    out: dict[str, Any] = {
        "key": key,
        "first_run": cycles[0],
        "last_run": cycles[-1],
        "runs": len(cycles),
        "leads_h": leads_h,
        "days": cycles,
        "scored_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "physics": latest_doc.get("physics_label", "Thompson, YSU, Noah-MP, SNODAS snow"),
        "physics_tag": latest_doc.get("physics_tag", "ysu-noahmp-snodas-v1"),
        "rolling": rolling,
        "measures": measures,
        "stations": stations_out,
    }
    if label:
        out["label"] = label
    return out


def validate_scores_publish_gates(
    doc: dict[str, Any], *, prev_doc: dict[str, Any] | None = None, allow_partial: bool = False, force_rebuild: bool = False
) -> bytes:
    if doc.get("schema") != "sfwx.scores/v1":
        raise ValueError(f"Invalid schema: {doc.get('schema')}")
    seasons = doc.get("seasons") or []
    if not seasons:
        raise ValueError("Scorecard contains 0 seasons")
    s0 = seasons[0]
    if not allow_partial and s0.get("runs", 0) < MIN_DAYS:
        raise ValueError(f"Leading season has {s0.get('runs')} runs (< {MIN_DAYS})")
    t_off = next((m for m in s0.get("measures", []) if m.get("key") == "t_official"), None)
    if not t_off or t_off.get("n", 0) <= 0:
        raise ValueError("Missing or empty t_official measure in rolling season")
    if prev_doc and not force_rebuild:
        prev_last = ((prev_doc.get("seasons") or [{}])[0]).get("last_run")
        if prev_last and s0.get("last_run", "") < prev_last:
            raise ValueError(f"Non-monotonic last_run {s0.get('last_run')} < previous {prev_last}")

    raw = (json.dumps(doc, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
    if len(raw) >= MAX_SCORES_BYTES:
        raise ValueError(f"live/scores.json size {len(raw)} bytes >= {MAX_SCORES_BYTES} limit")
    return raw


# --------------------------------------------------------------------------- CLI Subcommands


def cmd_seed_hindcast(args: argparse.Namespace) -> None:
    runs_dir: Path = args.runs_dir
    cache_dir: Path = args.cache_dir
    leads = [int(x.strip()) for x in args.leads.split(",") if x.strip()]
    madis_cfg = load_madis_meta()

    tier1_obs = json.loads((cache_dir / "tier1_obs.json").read_text())
    tier1_file = cache_dir / "tier1_stations.json"
    madis_data = json.loads((cache_dir / "madis_d02_obs.json").read_text())
    coco_data = json.loads((cache_dir / "cocorahs_sf_obs.json").read_text())

    run_dirs = sorted(
        d for d in runs_dir.iterdir()
        if d.is_dir() and (d / "d01_sfc.npz").exists() and (d / "d01_static.npz").exists()
    )
    if not run_dirs:
        raise RuntimeError(f"No completed runs in {runs_dir}")

    # Determine in-d01 Tier 1 stations dynamically or from tier1_stations.json
    if tier1_file.exists():
        tier1_meta = [s for s in json.loads(tier1_file.read_text())["stations"] if s.get("in_d01_grid", True)]
    else:
        with np.load(run_dirs[0] / "d01_static.npz", allow_pickle=False) as S1, np.load(run_dirs[0] / "d02_static.npz", allow_pickle=False) as S2:
            xlat1, xlon1 = (S1["XLAT"][0] if S1["XLAT"].ndim == 3 else S1["XLAT"]), (S1["XLONG"][0] if S1["XLONG"].ndim == 3 else S1["XLONG"])
            xlat2, xlon2 = (S2["XLAT"][0] if S2["XLAT"].ndim == 3 else S2["XLAT"]), (S2["XLONG"][0] if S2["XLONG"].ndim == 3 else S2["XLONG"])
        tier1_meta = [
            {**s, "in_d02": nearest_idx(xlat2, xlon2, s["lat"], s["lon"], max_deg=0.04) is not None}
            for s in STATIONS
            if nearest_idx(xlat1, xlon1, s["lat"], s["lon"], max_deg=0.04) is not None
        ]

    # Normalize cached MADIS & CoCoRaHS lookups by valid_utc / (cycle_z, sid)
    madis_by_valid: dict[str, dict[str, dict]] = {}
    for r in madis_data["obs"]:
        sid = r["sid"]
        tier = "tier1b" if sid in madis_cfg["pro_ids"] else "tier2"
        madis_by_valid.setdefault(f"{r['valid_utc'][:13]}:00Z", {})[sid] = {
            "sid": sid, "tier": tier, "t_f": r.get("t_f"), "dd": r.get("dd"), "ws": r.get("ws"), "wdd": r.get("wdd")
        }

    coco_idx: dict[tuple[str, str], dict] = {
        (r["paired_cycle"], r["station_id"]): {"precip_in": r.get("precip_in"), "snow_in": r.get("snow_in")}
        for r in coco_data["reports"]
        if r.get("in_d02") and r.get("in_12z_window")
    }

    stations_all: list[dict] = []
    seen: set[str] = set()
    for s in tier1_meta:
        stations_all.append({"id": s["id"], "lat": s["lat"], "lon": s["lon"], "elev_m": s["elev_m"]})
        seen.add(s["id"])
    for sid, m in madis_data["meta"].items():
        if sid not in seen:
            el = madis_cfg["elev_fix"].get(sid, m["elev_m"])
            stations_all.append({"id": sid, "lat": m["lat"], "lon": m["lon"], "elev_m": el})
            seen.add(sid)
    for sid, m in coco_data["meta"].items():
        if m.get("in_d02") and sid not in seen:
            stations_all.append({"id": sid, "lat": m["lat"], "lon": m["lon"], "elev_m": None})
            seen.add(sid)

    with cf.ThreadPoolExecutor(max_workers=4) as ex:
        woof_list = list(ex.map(lambda d: extract_woof_from_npz_dir(d, stations_all, leads), run_dirs))

    store = VerifyStore(local_root=args.out_dir, upload=(args.upload and not args.dry_run))
    cycle_docs: list[dict[str, Any]] = []
    for cyc, w_res, _used_sf, _grids in woof_list:
        hp = cache_dir / "hrrr" / f"hrrr_{cyc.replace(':', '')}_L6-12-24.json"
        if not hp.exists():
            raise FileNotFoundError(f"Missing HRRR cache file: {hp}")
        h_res = json.loads(hp.read_text())
        cdoc = build_cycle_record(
            cyc=cyc, leads=leads, physics_tag=args.physics_tag, physics_label=args.physics_label,
            woof_version="1.2.2", tier1_meta=tier1_meta, madis_meta=madis_data["meta"], coco_meta=coco_data["meta"],
            w_res=w_res, h_res=h_res, tier1_obs=tier1_obs, madis_obs_for_valid=madis_by_valid,
            coco_idx=coco_idx, cocorahs_scored=True, final=True,
        )
        cycle_docs.append(cdoc)
        if args.write_cycles:
            gz = gzip.compress((json.dumps(cdoc, separators=(",", ":")) + "\n").encode("utf-8"))
            store.write_bytes(
                f"verify/cycles/{cdoc['cycle']}.json.gz",
                gz,
                content_type="application/gzip",
                cache_control="public, max-age=31536000, immutable",
            )

    if args.write_benchmark:
        sdoc = build_season_doc(
            key=args.season_key, label=args.label, rolling=False, cycle_docs=cycle_docs, leads_h=leads
        )
        raw_s = (json.dumps(sdoc, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        store.write_bytes(
            f"verify/benchmarks/{args.season_key}.season.json",
            raw_s,
            content_type="application/json",
            cache_control="public, max-age=86400",
        )
        log(f"Seeded benchmark {args.season_key}: {sdoc['runs']} cycles ({sdoc['first_run']}..{sdoc['last_run']}), {len(raw_s)} bytes")


def _load_existing_cycles(
    store: VerifyStore, probe_cycles: list[str] | None = None
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for cyc_z in store.list_cycle_keys():
        raw = store.read_bytes(f"verify/cycles/{cyc_z}.json.gz", allow_public=False)
        if raw:
            out[cyc_z] = json.loads(gzip.decompress(raw))

    if not store.upload and not out:
        to_probe: set[str] = set(probe_cycles or [])
        raw_scores = store.read_bytes("live/scores.json", allow_public=True)
        if raw_scores:
            try:
                sdoc = json.loads(raw_scores)
                for s in sdoc.get("seasons", []):
                    if s.get("rolling") or s.get("key") == "rolling_30d":
                        to_probe.update(s.get("days", []))
            except Exception:
                pass
        missing = sorted(c for c in to_probe if c not in out)
        if missing:
            def _fetch(c: str) -> tuple[str, bytes | None]:
                try:
                    return c, http_get_retry(f"{PUBLIC_BASE}/verify/cycles/{c}.json.gz", timeout=15, retries=1)
                except Exception:
                    return c, None

            with cf.ThreadPoolExecutor(max_workers=8) as ex:
                for c, gz in ex.map(_fetch, missing):
                    if gz:
                        out[c] = json.loads(gzip.decompress(gz))
    return out


def _rebuild_and_publish(
    *,
    store: VerifyStore,
    all_cycles: dict[str, dict[str, Any]],
    window_days: int,
    init_hours: list[int],
    leads: list[int],
    physics_tag: str,
    benchmark_keys: list[str],
    out_local: Path | None,
    allow_partial: bool,
    force_rebuild: bool,
) -> None:
    if not all_cycles:
        raise RuntimeError("No cycles available to build rolling scorecard")

    eligible = [
        d for d in sorted(all_cycles.values(), key=lambda x: x["cycle"])
        if int(d.get("init_hour_utc", 12)) in init_hours
    ]
    if not eligible:
        raise RuntimeError(f"No cycles matching init_hours={init_hours}")

    # Prefer newest physics_tag that has at least MIN_DAYS cycles (zero-downtime transition!)
    min_need = 1 if allow_partial else MIN_DAYS
    tag_counts: dict[str, int] = {}
    for d in eligible:
        pt = d.get("physics_tag", "")
        tag_counts[pt] = tag_counts.get(pt, 0) + 1
    target_tag = eligible[-1]["physics_tag"]
    if tag_counts.get(target_tag, 0) < min_need:
        mature = [d["physics_tag"] for d in eligible if tag_counts.get(d.get("physics_tag", ""), 0) >= min_need]
        if mature:
            target_tag = mature[-1]
    if physics_tag == "auto":
        raw_latest = store.read_bytes("live/latest.json", allow_public=True)
        if raw_latest:
            try:
                latest_tag, _ = derive_physics_tag(json.loads(raw_latest))
                if tag_counts.get(latest_tag, 0) >= min_need:
                    target_tag = latest_tag
            except Exception:
                pass
    else:
        target_tag = physics_tag

    tagged = [d for d in eligible if d.get("physics_tag") == target_tag]
    if not tagged:
        raise RuntimeError(f"No cycles matching physics_tag={target_tag}")
    end_dt = parse_cycle(tagged[-1]["cycle"])[2]
    start_dt = end_dt - dt.timedelta(days=window_days - 1)
    selected = [d for d in tagged if start_dt <= parse_cycle(d["cycle"])[2] <= end_dt][-window_days:]
    if not selected:
        raise RuntimeError(f"No cycles matching physics_tag={target_tag} in trailing {window_days}d")

    roll_label = f"Last {window_days} days" if len(selected) >= window_days - 2 else f"Last {len(selected)} days"
    rolling_season = build_season_doc(
        key="rolling_30d",
        label=roll_label,
        rolling=True,
        cycle_docs=selected,
        leads_h=leads,
    )
    rolling_season["window_days"] = window_days
    rolling_season["init_hours"] = init_hours

    seasons = [rolling_season]
    for bk in benchmark_keys:
        raw_b = store.read_bytes(f"verify/benchmarks/{bk}.season.json")
        if raw_b:
            seasons.append(json.loads(raw_b))
        else:
            log(f"[skip] benchmark {bk} not found yet")

    doc = {
        "schema": "sfwx.scores/v1",
        "note": "rolling 30-day live scores + static seasonal benchmarks (ops/verify_rolling.py)",
        "generated_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "min_days": MIN_DAYS,
        "min_diff": MIN_DIFF,
        "leads_note": "each run checked 6, 12 and 24 h after it starts",
        "seasons": seasons,
    }
    prev_raw = store.read_bytes("live/scores.json", allow_public=not bool(store.local_root))
    prev_doc = json.loads(prev_raw) if prev_raw else None
    if prev_doc and isinstance(prev_doc.get("extended"), dict):
        # Preserve the existing 3-7 day `extended` block across short-range updates so
        # live/scores.json never drops `extended` during a daily refresh or transient error.
        doc["extended"] = prev_doc["extended"]
    raw = validate_scores_publish_gates(
        doc, prev_doc=prev_doc, allow_partial=allow_partial, force_rebuild=force_rebuild
    )

    today_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    store.write_bytes(
        f"verify/history/{today_utc}.json",
        raw,
        content_type="application/json",
        cache_control="public, max-age=86400",
    )
    store.write_bytes(
        "live/scores.json",
        raw,
        content_type="application/json",
        cache_control="public, max-age=300, must-revalidate",
    )
    if out_local is not None:
        out_local.parent.mkdir(parents=True, exist_ok=True)
        out_local.write_bytes(raw)
    log(
        f"Built live/scores.json: {len(raw)} bytes, {len(seasons)} season(s), "
        f"rolling={rolling_season['first_run']}..{rolling_season['last_run']} ({rolling_season['runs']} runs, tag={target_tag})"
    )


def cmd_update(args: argparse.Namespace) -> None:
    leads = [int(x.strip()) for x in args.leads.split(",") if x.strip()]
    init_hours = [int(x.strip()) for x in args.init_hours.split(",") if x.strip()]
    benchmarks = [x.strip() for x in args.benchmarks.split(",") if x.strip()]
    force_set = {parse_cycle(x.strip())[1] for x in args.force_cycles.split(",") if x.strip()}
    upload = bool(args.upload and not args.dry_run)
    local_root = args.local_store or (Path(tempfile.mkdtemp(prefix="sf_verify_dry_")) if args.dry_run else None)
    store = VerifyStore(local_root=local_root, upload=upload)

    now_utc = dt.datetime.now(dt.timezone.utc)
    cand_list: list[str] = []
    base_day = now_utc.replace(hour=0, minute=0, second=0, microsecond=0)
    for d_off in range(args.window_days + 2):
        day = base_day - dt.timedelta(days=d_off)
        for hh in init_hours:
            cand_list.append((day + dt.timedelta(hours=hh)).strftime("%Y-%m-%dT%HZ"))
    if args.cycles:
        candidates = [parse_cycle(x.strip())[1] for x in args.cycles.split(",") if x.strip()]
    else:
        candidates = store.discover_live_runs(sorted(cand_list))

    existing = _load_existing_cycles(store, probe_cycles=sorted(set(cand_list) | set(candidates)))
    max_lead = max(leads)
    to_score: list[tuple[str, bool, bool]] = []
    for cyc_z in candidates:
        _, _, t_init = parse_cycle(cyc_z)
        age_h = (now_utc - t_init).total_seconds() / 3600.0
        if age_h < max_lead + 2.0:
            continue
        stage2_ready = age_h >= max_lead + 6.0
        cur = existing.get(cyc_z)
        if cyc_z in force_set or cur is None or (not cur.get("final") and stage2_ready):
            to_score.append((cyc_z, stage2_ready, stage2_ready))

    if to_score:
        madis_cfg = load_madis_meta()
        with tempfile.TemporaryDirectory(prefix="sf_roll_cache_") as tmp:
            tmp_dir = Path(tmp)
            extracted: list[tuple[str, dict[str, Any], dict, tuple, bool, bool]] = []
            valid_isos: list[str] = []
            inits: list[dt.datetime] = []

            # Build master extraction station list covering Tier 1 + MADIS canonical stations
            ref_stations_all: list[dict] = [
                {"id": s["id"], "lat": s["lat"], "lon": s["lon"], "elev_m": s["elev_m"]} for s in STATIONS
            ] + [
                {"id": sid, "lat": m["lat"], "lon": m["lon"], "elev_m": madis_cfg["elev_fix"].get(sid, m["elev_m"])}
                for sid, m in sorted(madis_cfg["stations"].items())
            ]

            for cyc_z, coco_ready, is_final in to_score:
                _, _, t_init = parse_cycle(cyc_z)
                prov: dict[str, Any] = {}
                if not args.prefer_icechunk:
                    try:
                        rdir, prov = fetch_live_run_npz(cyc_z, tmp_dir)
                        t2_betas = (prov.get("t2_calibration") or {}).get("betas") if isinstance(prov.get("t2_calibration"), dict) else None
                        _, w_res, _used_sf, grids = extract_woof_from_npz_dir(rdir, ref_stations_all, leads, t2_cal_betas=t2_betas)
                    except Exception as exc:
                        log(f"{cyc_z}: .npz fetch failed ({exc}); trying store.icechunk fallback")
                        _, w_res, _used_sf, grids = extract_woof_from_icechunk(cyc_z, ref_stations_all, leads)
                else:
                    _, w_res, _used_sf, grids = extract_woof_from_icechunk(cyc_z, ref_stations_all, leads)

                if not prov:
                    raw_p = None
                    try:
                        raw_p = http_get_retry(f"{PUBLIC_BASE}/live/runs/{cyc_z}/provenance.json", timeout=15, retries=2)
                    except Exception:
                        pass
                    if raw_p:
                        prov = json.loads(raw_p)

                extracted.append((cyc_z, prov, w_res, grids, coco_ready, is_final))
                inits.append(t_init)
                for L in leads:
                    valid_isos.append((t_init + dt.timedelta(hours=L)).strftime("%Y-%m-%dT%H:%M:%SZ"))

            xlat1, xlon1, xlat2, xlon2 = extracted[0][3]
            tier1_meta = [
                {**s, "in_d02": xlat2.size > 0 and nearest_idx(xlat2, xlon2, s["lat"], s["lon"], max_deg=0.04) is not None}
                for s in STATIONS
                if xlat1.size > 0 and nearest_idx(xlat1, xlon1, s["lat"], s["lon"], max_deg=0.04) is not None
            ]

            obs_start = min(inits)
            obs_end = max(inits) + dt.timedelta(hours=max_lead + 2)
            log(f"Scoring {len(extracted)} cycle(s): {[x[0] for x in extracted]}...")
            tier1_obs = fetch_tier1_obs_range(tier1_meta, obs_start, obs_end)
            madis_by_valid = fetch_madis_hours(valid_isos, madis_cfg)
            coco_meta, coco_idx = fetch_cocorahs_range(obs_start, obs_end, xlat1, xlon1, xlat2, xlon2)

            # Re-extract CoCoRaHS d02 station values dynamically for cycles scoring CoCoRaHS
            coco_d02_stations = [
                {"id": sid, "lat": m["lat"], "lon": m["lon"], "elev_m": None}
                for sid, m in sorted(coco_meta.items())
                if m.get("in_d02")
            ]
            if coco_d02_stations:
                full_stations = ref_stations_all + coco_d02_stations
                for i, (cyc_z, prov, w_res, grids, coco_ready, is_final) in enumerate(extracted):
                    if not coco_ready:
                        continue
                    rdir = tmp_dir / "runs" / cyc_z
                    if rdir.exists():
                        t2_betas = (prov.get("t2_calibration") or {}).get("betas") if isinstance(prov.get("t2_calibration"), dict) else None
                        _, w_res, _, _ = extract_woof_from_npz_dir(rdir, full_stations, leads, t2_cal_betas=t2_betas)
                    else:
                        _, w_res, _, _ = extract_woof_from_icechunk(cyc_z, full_stations, leads)
                    extracted[i] = (cyc_z, prov, w_res, grids, coco_ready, is_final)
            else:
                full_stations = ref_stations_all

            hrrr_map = fetch_hrrr_stations_batch(
                [x[0] for x in extracted], leads, full_stations, Path(args.grib_python)
            )
            for cyc_z, prov, w_res, _grids, coco_ready, is_final in extracted:
                ptag, plabel = derive_physics_tag(prov)
                cdoc = build_cycle_record(
                    cyc=cyc_z,
                    leads=leads,
                    physics_tag=ptag,
                    physics_label=plabel,
                    woof_version=str(prov.get("woof_version") or "1.2.2"),
                    tier1_meta=tier1_meta,
                    madis_meta=madis_cfg["stations"],
                    coco_meta=coco_meta,
                    w_res=w_res,
                    h_res=hrrr_map[cyc_z.rstrip("Z")],
                    tier1_obs=tier1_obs,
                    madis_obs_for_valid=madis_by_valid,
                    coco_idx=coco_idx,
                    cocorahs_scored=coco_ready,
                    final=is_final,
                )
                existing[cyc_z] = cdoc
                gz = gzip.compress((json.dumps(cdoc, separators=(",", ":")) + "\n").encode("utf-8"))
                store.write_bytes(
                    f"verify/cycles/{cyc_z}.json.gz",
                    gz,
                    content_type="application/gzip",
                    cache_control="public, max-age=31536000, immutable" if is_final else "public, max-age=300",
                )
                log(f"Saved cycle {cyc_z} (final={is_final}, coco={coco_ready}, pairs={len(cdoc['pairs'])}, tag={ptag})")
    else:
        log("All discovered eligible cycles are already finalized; rebuilding live scorecard only.")

    _rebuild_and_publish(
        store=store,
        all_cycles=existing,
        window_days=args.window_days,
        init_hours=init_hours,
        leads=leads,
        physics_tag=args.physics_tag,
        benchmark_keys=benchmarks,
        out_local=args.out_local,
        allow_partial=args.allow_partial,
        force_rebuild=args.force_rebuild,
    )


def cmd_rebuild_live(args: argparse.Namespace) -> None:
    leads = [int(x.strip()) for x in args.leads.split(",") if x.strip()]
    init_hours = [int(x.strip()) for x in args.init_hours.split(",") if x.strip()]
    benchmarks = [x.strip() for x in args.benchmarks.split(",") if x.strip()]
    store = VerifyStore(local_root=args.local_store, upload=(args.upload and not args.dry_run))
    existing = _load_existing_cycles(store)
    _rebuild_and_publish(
        store=store,
        all_cycles=existing,
        window_days=args.window_days,
        init_hours=init_hours,
        leads=leads,
        physics_tag=args.physics_tag,
        benchmark_keys=benchmarks,
        out_local=args.out_local,
        allow_partial=args.allow_partial,
        force_rebuild=args.force_rebuild,
    )


def cmd_decode_hrrr(args: argparse.Namespace) -> None:
    req = json.loads(Path(args.req).read_text())
    res = decode_hrrr_cycles_in_process(req["cycles"], req["leads"], req["stations"])
    Path(args.out).write_text(json.dumps(res, separators=(",", ":")))


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Rolling 30-day verification & live sfwx.scores/v1 generator")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("seed-hindcast", help="Convert completed hindcast runs + cache into verify/cycles + benchmark")
    sp.add_argument("--runs-dir", type=Path, required=True)
    sp.add_argument("--cache-dir", type=Path, required=True)
    sp.add_argument("--season-key", required=True)
    sp.add_argument("--label", default="")
    sp.add_argument("--physics-tag", default="ysu-noahmp-snodas-v1")
    sp.add_argument("--physics-label", default="Thompson, YSU, Noah-MP, SNODAS snow")
    sp.add_argument("--leads", default="6,12,24")
    sp.add_argument("--out-dir", type=Path, required=True)
    sp.add_argument("--write-cycles", action=argparse.BooleanOptionalAction, default=True)
    sp.add_argument("--write-benchmark", action=argparse.BooleanOptionalAction, default=True)
    sp.add_argument("--upload", action="store_true")
    sp.add_argument("--dry-run", action="store_true")

    up = sub.add_parser("update", help="Score newly matured live cycles and rebuild live/scores.json")
    up.add_argument("--window-days", type=int, default=30)
    up.add_argument("--init-hours", default="12")
    up.add_argument("--leads", default="6,12,24")
    up.add_argument("--physics-tag", default="auto")
    up.add_argument("--cycles", default="", help="Optional comma-separated explicit cycles YYYY-MM-DDTHHZ")
    up.add_argument("--force-cycles", default="", help="Comma-separated cycles to re-score even if finalized")
    up.add_argument("--benchmarks", default="fall_2026,winter_2026,monsoon_2026")
    up.add_argument("--local-store", type=Path, default=None)
    up.add_argument("--out-local", type=Path, default=None)
    up.add_argument("--grib-python", type=Path, default=DEFAULT_GRIB_PY)
    up.add_argument("--prefer-icechunk", action="store_true")
    up.add_argument("--allow-partial", action="store_true")
    up.add_argument("--force-rebuild", action="store_true")
    up.add_argument("--upload", action="store_true")
    up.add_argument("--dry-run", action="store_true")

    rb = sub.add_parser("rebuild-live", help="Rebuild live/scores.json from existing verify/cycles + benchmarks")
    rb.add_argument("--window-days", type=int, default=30)
    rb.add_argument("--init-hours", default="12")
    rb.add_argument("--leads", default="6,12,24")
    rb.add_argument("--physics-tag", default="auto")
    rb.add_argument("--benchmarks", default="fall_2026,winter_2026,monsoon_2026")
    rb.add_argument("--local-store", type=Path, default=None)
    rb.add_argument("--out-local", type=Path, default=None)
    rb.add_argument("--allow-partial", action="store_true")
    rb.add_argument("--force-rebuild", action="store_true")
    rb.add_argument("--upload", action="store_true")
    rb.add_argument("--dry-run", action="store_true")

    dh = sub.add_parser("_decode-hrrr", help="Internal HRRR GRIB2 worker when eccodes is in another Python env")
    dh.add_argument("--req", required=True)
    dh.add_argument("--out", required=True)
    return ap


def main() -> None:
    args = build_parser().parse_args()
    if args.cmd == "seed-hindcast":
        cmd_seed_hindcast(args)
    elif args.cmd == "update":
        cmd_update(args)
    elif args.cmd == "rebuild-live":
        cmd_rebuild_live(args)
    elif args.cmd == "_decode-hrrr":
        cmd_decode_hrrr(args)


if __name__ == "__main__":
    main()
