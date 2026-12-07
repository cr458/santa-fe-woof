#!/usr/bin/env python3
"""Phase C multi-day physics parameter comparison & station verification harness.

Runs on a Colab/GPU VM with WOOF 1.2.2 + Santa Fe static cache restored, reusing ONE
prepared HRRR tree per case across physics variants via `woof sim --physics-profile`
(cuts prep time by 3x!). Compares:
  - `phys_b`:    thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1   (Physics B reference: YSU + MM5 + Noah)
  - `myj_eta`:   thompson-mp8-myj-eta-noah-rte-rrtmgp-v1   (MYJ PBL + Eta sfclay + Noah)
  - `shinhong`:  thompson-mp8-shinhong-mm5-noah-rrtmg-legacy-v1 (Shin-Hong scale-aware PBL, bl=11)
  - `mp28_myj`:  thompson-aerosol-mp28-myj-eta-noah-rte-rrtmgp-v1 (optional aerosol-aware mp28)

Computes exact dawn mountain T2 blockiness (>2,500 m height-detrended residual s.d.,
correlation with 10 m wind speed, p95 4-neighbour jump for |dHGT| <= 50 m — matching
docs/OVERNIGHT_RESULTS.md §2) and extracts hourly station series at verified coords
(including NWS-verified SFWN5: 35.68686 N, -105.86031 W, 2,361.9 m).
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import os
import re
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path

import netCDF4
import numpy as np

WOOF_BIN = "/content/woof-env/bin/woof"
POLY = Path("/content/sf_nest333_box.geojson")

PROFILES = {
    "phys_b": "thompson-mp8-ysu-mm5-noah-rte-rrtmgp-v1",
    "myj_eta": "thompson-mp8-myj-eta-noah-rte-rrtmgp-v1",
    "shinhong": "thompson-mp8-shinhong-mm5-noah-rrtmg-legacy-v1",
    "mp28_myj": "thompson-aerosol-mp28-myj-eta-noah-rte-rrtmgp-v1",
}

# Verified coordinates (ops/stations_verified.json; SFWN5 verified via api.weather.gov)
STATIONS = [
    {"id": "KSAF",   "name": "Santa Fe Regional Airport", "lat": 35.6171,  "lon": -106.0894, "elev_m": 1934.0, "src": "asos"},
    {"id": "KLAM",   "name": "Los Alamos Airport",        "lat": 35.8798,  "lon": -106.2694, "elev_m": 2186.0, "src": "asos"},
    {"id": "KLVS",   "name": "Las Vegas Municipal",       "lat": 35.6542,  "lon": -105.1424, "elev_m": 2096.0, "src": "asos"},
    {"id": "KAXX",   "name": "Angel Fire Airport",        "lat": 36.4220,  "lon": -105.2900, "elev_m": 2554.0, "src": "asos"},
    {"id": "SN922",  "name": "Santa Fe SNOTEL 922",       "lat": 35.7720,  "lon": -105.7850, "elev_m": 3499.0, "src": "snotel:922"},
    {"id": "SN921",  "name": "Elk Cabin SNOTEL 921",      "lat": 35.7020,  "lon": -105.8120, "elev_m": 2505.0, "src": "snotel:921"},
    {"id": "SN854",  "name": "Quemazon SNOTEL 854",       "lat": 35.9200,  "lon": -106.3900, "elev_m": 2896.0, "src": "snotel:854"},
    {"id": "SN708",  "name": "Rio Santa Barbara 708",     "lat": 36.0200,  "lon": -105.6100, "elev_m": 3249.0, "src": "snotel:708"},
    {"id": "SN1254", "name": "Tres Ritos SNOTEL 1254",    "lat": 36.1300,  "lon": -105.5300, "elev_m": 2621.0, "src": "snotel:1254"},
    {"id": "SFWN5",  "name": "Santa Fe Watershed RAWS",   "lat": 35.68686, "lon": -105.86031,"elev_m": 2361.9, "src": "nws_dcp"},
    {"id": "PLAZA",  "name": "Santa Fe Plaza",            "lat": 35.6870,  "lon": -105.9378, "elev_m": 2134.0, "src": "point"},
]

# Direct TOML physics overrides keeping identical RTE-RRTMGP radiation across PBL arms
ARM_TOML_OVERRIDES = {
    "phys_b":   {"bl_pbl_physics": 1,  "sf_sfclay_physics": 1, "mp_physics": 8},
    "myj_eta":  {"bl_pbl_physics": 2,  "sf_sfclay_physics": 2, "mp_physics": 8},
    "shinhong": {"bl_pbl_physics": 11, "sf_sfclay_physics": 1, "mp_physics": 8},
    "mynn_25":  {"bl_pbl_physics": 5,  "sf_sfclay_physics": 5, "mp_physics": 8},
    "mp28_myj": {"bl_pbl_physics": 2,  "sf_sfclay_physics": 2, "mp_physics": 28},
}


def mountain_blockiness(t2_k: np.ndarray, u10: np.ndarray, v10: np.ndarray, hgt: np.ndarray, elev_min: float = 2500.0) -> dict:
    """Compute height-detrended T2 residual s.d. (°F), r(wind), and p95 neighbour jump above elev_min."""
    t2_f = (t2_k.astype(np.float64) - 273.15) * 9.0 / 5.0 + 32.0
    wspd = np.hypot(u10.astype(np.float64), v10.astype(np.float64))
    mask = hgt > elev_min
    n = int(mask.sum())
    if n < 20:
        return {"n": n, "sd_f": None, "r_wind": None, "jump_p95_f": None, "jump_max_f": None}
    hm = hgt[mask].astype(np.float64)
    tm = t2_f[mask]
    wm = wspd[mask]
    slope, intercept = np.polyfit(hm, tm, 1)
    resid = tm - (slope * hm + intercept)
    sd_f = float(np.std(resid))
    r_wind = float(np.corrcoef(resid, wm)[0, 1]) if np.std(wm) > 1e-6 else 0.0
    # 4-neighbour jumps (horizontal + vertical pairs, both > elev_min, |dHGT| <= 50 m)
    jumps = []
    for sl_a, sl_b in [
        ((slice(None), slice(None, -1)), (slice(None), slice(1, None))),
        ((slice(None, -1), slice(None)), (slice(1, None), slice(None))),
    ]:
        ok = mask[sl_a] & mask[sl_b] & (np.abs(hgt[sl_a] - hgt[sl_b]) <= 50.0)
        if ok.any():
            jumps.append(np.abs(t2_f[sl_a][ok] - t2_f[sl_b][ok]))
    if jumps:
        all_j = np.concatenate(jumps)
        jp95 = float(np.percentile(all_j, 95))
        jmax = float(np.max(all_j))
    else:
        jp95, jmax = None, None
    return {
        "n": n,
        "sd_f": round(sd_f, 3),
        "r_wind": round(r_wind, 3),
        "jump_p95_f": round(jp95, 3) if jp95 is not None else None,
        "jump_max_f": round(jmax, 3) if jmax is not None else None,
    }


def extract_wrfout_series(run_dir: Path) -> dict:
    """Extract hourly station time series + mountain blockiness across all wrfout frames."""
    out = {}
    for dom in ("d01", "d02"):
        fs = sorted(p for p in run_dir.rglob(f"wrfout_{dom}_*") if p.is_file() and p.suffix == "" and p.parent.name != "ready")
        if not fs:
            continue
        with netCDF4.Dataset(fs[0]) as nc0:
            xlat = np.asarray(nc0.variables["XLAT"][0], dtype=np.float64)
            xlong = np.asarray(nc0.variables["XLONG"][0], dtype=np.float64)
            hgt = np.asarray(nc0.variables["HGT"][0], dtype=np.float64)
        ny, nx = xlat.shape
        # Map in-domain stations to nearest interior cell (excluding 5-cell boundary margin on d02)
        st_ij = {}
        for st in STATIONS:
            d2 = (xlat - st["lat"]) ** 2 + ((xlong - st["lon"]) * np.cos(np.radians(st["lat"]))) ** 2
            j, i = np.unravel_index(int(np.argmin(d2)), d2.shape)
            dist_km = float(np.sqrt(d2[j, i]) * 111.32)
            if dist_km <= (1.5 if dom == "d01" else 0.6):
                st_ij[st["id"]] = (int(j), int(i), round(float(hgt[j, i]), 1), round(dist_km, 2))
        times = []
        series = {sid: {"grid_hgt_m": info[2], "dist_km": info[3], "t2_f": [], "wspd_ms": [], "rain_mm": [], "snow_mm": [], "tsk_f": []}
                  for sid, info in st_ij.items()}
        block = []
        for fp in fs:
            with netCDF4.Dataset(fp) as nc:
                ts_raw = b"".join(nc.variables["Times"][0]).decode("ascii", errors="ignore").strip()
                t2 = np.asarray(nc.variables["T2"][0], dtype=np.float32)
                u10 = np.asarray(nc.variables["U10"][0], dtype=np.float32)
                v10 = np.asarray(nc.variables["V10"][0], dtype=np.float32)
                tsk = np.asarray(nc.variables["TSK"][0], dtype=np.float32) if "TSK" in nc.variables else t2
                rain = np.asarray(nc.variables["RAINNC"][0], dtype=np.float32) if "RAINNC" in nc.variables else np.zeros_like(t2)
                snow = np.asarray(nc.variables["SNOWFALLAC"][0], dtype=np.float32) if "SNOWFALLAC" in nc.variables else np.zeros_like(t2)
            times.append(ts_raw)
            for sid, (j, i, _, _) in st_ij.items():
                series[sid]["t2_f"].append(round(float((t2[j, i] - 273.15) * 9.0 / 5.0 + 32.0), 2))
                series[sid]["tsk_f"].append(round(float((tsk[j, i] - 273.15) * 9.0 / 5.0 + 32.0), 2))
                series[sid]["wspd_ms"].append(round(float(np.hypot(u10[j, i], v10[j, i])), 2))
                series[sid]["rain_mm"].append(round(float(rain[j, i]), 3))
                series[sid]["snow_mm"].append(round(float(snow[j, i]), 3))
            if dom == "d02":
                b = mountain_blockiness(t2, u10, v10, hgt)
                b["time_utc"] = ts_raw
                block.append(b)
        out[dom] = {"times_utc": times, "stations": series, "blockiness": block}
    return out


def fetch_iem_asos_hourly(station: str, start_utc: dt.datetime, end_utc: dt.datetime) -> dict[str, dict]:
    """Fetch METAR T2 (°F) and wind (m/s) from IEM ASOS endpoint, snapped to nearest hour."""
    st = station.lstrip("K") if len(station) == 4 and station.startswith("K") else station
    url = (
        f"https://mesonet.agron.iastate.edu/cgi-bin/request/asos.py?station={st}"
        f"&data=tmpf&data=sknt&data=p01m&report_type=3"
        f"&year1={start_utc.year}&month1={start_utc.month}&day1={start_utc.day}"
        f"&year2={end_utc.year}&month2={end_utc.month}&day2={end_utc.day}"
        f"&tz=Etc%2FUTC&format=onlycomma&latlon=no&elev=no&missing=M&trace=T&direct=no"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "sf-woof/1.0"})
    obs = {}
    try:
        txt = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
        for row in csv.DictReader(io.StringIO(txt)):
            ts = dt.datetime.strptime(row["valid"][:16], "%Y-%m-%d %H:%M").replace(tzinfo=dt.timezone.utc)
            # Snap within +/- 15 min of top of hour
            hr = (ts + dt.timedelta(minutes=30)).replace(minute=0, second=0, microsecond=0)
            if abs((ts - hr).total_seconds()) > 900:
                continue
            key = hr.strftime("%Y-%m-%d_%H:00:00")
            try:
                tf = float(row["tmpf"])
            except Exception:
                tf = None
            try:
                ws = float(row["sknt"]) * 0.514444
            except Exception:
                ws = None
            if tf is not None or ws is not None:
                rec = obs.setdefault(key, {"t2_f": None, "wspd_ms": None})
                if tf is not None:
                    rec["t2_f"] = tf
                if ws is not None:
                    rec["wspd_ms"] = ws
    except Exception as e:
        print(f"  [warn] ASOS {station} fetch failed: {e}", flush=True)
    return obs


def fetch_snotel_hourly(site_num: str, start_utc: dt.datetime, end_utc: dt.datetime) -> dict[str, dict]:
    """Fetch hourly TOBS (°F) and PREC/WTEQ (in -> mm) from USDA NRCS reportGenerator (PST/UTC-8 -> note NM uses MST/UTC-7!)."""
    s0 = (start_utc - dt.timedelta(days=1)).strftime("%Y-%m-%d")
    s1 = (end_utc + dt.timedelta(days=1)).strftime("%Y-%m-%d")
    url = (
        f"https://wcc.sc.egov.usda.gov/reportGenerator/view_csv/customSingleStationReport/"
        f"hourly/{site_num}:NM:SNTL/{s0},{s1}/TOBS::value,WTEQ::value,PREC::value"
    )
    req = urllib.request.Request(url, headers={"User-Agent": "sf-woof/1.0"})
    obs = {}
    try:
        txt = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="replace")
        rows = [r for r in csv.reader(io.StringIO(txt)) if r and not r[0].startswith("#")]
        for r in rows[1:]:
            if len(r) < 4:
                continue
            try:
                # SNOTEL NM reports in Local Standard Time (MST = UTC-7 year-round!)
                ts_mst = dt.datetime.strptime(r[0][:16], "%Y-%m-%d %H:%M")
                ts_utc = (ts_mst + dt.timedelta(hours=7)).replace(tzinfo=dt.timezone.utc)
                key = ts_utc.strftime("%Y-%m-%d_%H:00:00")
                tf = float(r[1]) if r[1] not in ("", "M") else None
                wteq_mm = float(r[2]) * 25.4 if r[2] not in ("", "M") else None
                prec_mm = float(r[3]) * 25.4 if r[3] not in ("", "M") else None
                if tf is not None:
                    obs[key] = {"t2_f": tf, "wteq_mm": wteq_mm, "prec_mm": prec_mm}
            except Exception:
                pass
    except Exception as e:
        print(f"  [warn] SNOTEL {site_num} fetch failed: {e}", flush=True)
    return obs


def score_run(extracted: dict, obs_by_st: dict[str, dict], skip_spinup_h: int = 1) -> dict:
    scores = {}
    for dom in ("d01", "d02"):
        if dom not in extracted:
            continue
        times = extracted[dom]["times_utc"]
        dscore = {}
        all_err = []
        for sid, sdata in extracted[dom]["stations"].items():
            sobs = obs_by_st.get(sid, {})
            if not sobs:
                continue
            errs, werrs = [], []
            for idx, ts in enumerate(times):
                if idx < skip_spinup_h:
                    continue
                ob = sobs.get(ts)
                if not ob:
                    continue
                if ob.get("t2_f") is not None:
                    errs.append(sdata["t2_f"][idx] - ob["t2_f"])
                if ob.get("wspd_ms") is not None:
                    werrs.append(sdata["wspd_ms"][idx] - ob["wspd_ms"])
            if errs:
                ea = np.array(errs)
                dscore[sid] = {
                    "n": len(errs),
                    "t2_mae_f": round(float(np.mean(np.abs(ea))), 2),
                    "t2_bias_f": round(float(np.mean(ea)), 2),
                    "t2_rmse_f": round(float(np.sqrt(np.mean(ea ** 2))), 2),
                }
                all_err.extend(errs)
            if werrs and sid in dscore:
                wa = np.array(werrs)
                dscore[sid]["wspd_mae_ms"] = round(float(np.mean(np.abs(wa))), 2)
                dscore[sid]["wspd_bias_ms"] = round(float(np.mean(wa)), 2)
            # Total precip/SWE delta if SNOTEL
            if sid.startswith("SN") and sobs:
                t_keys = [ts for ts in times if ts in sobs and sobs[ts].get("prec_mm") is not None]
                if len(t_keys) >= 2:
                    obs_dp = sobs[t_keys[-1]]["prec_mm"] - sobs[t_keys[0]]["prec_mm"]
                    obs_dw = (sobs[t_keys[-1]]["wteq_mm"] - sobs[t_keys[0]]["wteq_mm"]) if (sobs[t_keys[-1]].get("wteq_mm") is not None and sobs[t_keys[0]].get("wteq_mm") is not None) else None
                    mod_p = sdata["rain_mm"][-1] - sdata["rain_mm"][0]
                    dscore.setdefault(sid, {}).update({
                        "obs_dprec_mm": round(float(obs_dp), 1),
                        "obs_dwteq_mm": round(float(obs_dw), 1) if obs_dw is not None else None,
                        "mod_rainnc_mm": round(float(mod_p), 1),
                    })
        if all_err:
            aa = np.array(all_err)
            dscore["_all_t2_mae_f"] = round(float(np.mean(np.abs(aa))), 2)
            dscore["_all_t2_bias_f"] = round(float(np.mean(aa)), 2)
        if dom == "d02" and extracted[dom]["blockiness"]:
            sds = [b["sd_f"] for b in extracted[dom]["blockiness"][skip_spinup_h:] if b["sd_f"] is not None]
            jp = [b["jump_p95_f"] for b in extracted[dom]["blockiness"][skip_spinup_h:] if b["jump_p95_f"] is not None]
            if sds:
                dscore["_block_max_sd_f"] = round(max(sds), 2)
                dscore["_block_mean_sd_f"] = round(float(np.mean(sds)), 2)
                dscore["_block_max_jump_p95_f"] = round(max(jp), 2)
        scores[dom] = dscore
    return scores


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cycles", default="2026-11-29T00,2026-01-26T00,2026-01-08T12,2026-11-14T12")
    ap.add_argument("--hours", type=int, default=15)
    ap.add_argument("--arms", default="phys_b,myj_eta,shinhong")
    ap.add_argument("--time-step", type=int, default=8)
    ap.add_argument("--time-step-sound", type=int, default=6)
    ap.add_argument("--bldt", type=float, default=0.0)
    ap.add_argument("--diff-every", type=int, default=1)
    ap.add_argument("--use-graph", action="store_true")
    ap.add_argument("--data-dir", type=Path, default=None)
    ap.add_argument("--obs-cache", type=Path, default=None, help="Pre-fetched JSON obs cache keyed by cycle")
    ap.add_argument("--work-root", type=Path, default=Path("/content/phase_c"))
    ap.add_argument("--out-json", type=Path, default=Path("/content/phase_c_results.json"))
    args = ap.parse_args()

    if not POLY.exists():
        POLY.write_text(
            '{"type":"Feature","properties":{"name":"santa-fe-333m-nest"},'
            '"geometry":{"type":"Polygon","coordinates":[[[-106.14,35.48],[-105.64,35.48],[-105.64,35.95],[-106.14,35.95],[-106.14,35.48]]]}}\n'
        )
    args.work_root.mkdir(parents=True, exist_ok=True)
    arms = [x.strip() for x in args.arms.split(",") if x.strip()]
    cycles = [x.strip() for x in args.cycles.split(",") if x.strip()]

    results = json.loads(args.out_json.read_text()) if args.out_json.exists() else {"config": vars(args), "cases": {}}
    # Make Path JSON-safe
    results["config"] = {k: str(v) if isinstance(v, Path) else v for k, v in vars(args).items()}

    base_env = os.environ.copy()
    base_env["PATH"] = "/content/woof-env/bin:" + base_env["PATH"]
    ncpu = str(os.cpu_count() or 2)
    for k in ("PYTHON_CPU_COUNT", "OMP_NUM_THREADS", "RAYON_NUM_THREADS"):
        base_env[k] = ncpu
    base_env.update({
        "GPUWM_FWD_SPEED": "1",
        "GPUWM_SMAG_W_STRESS_CACHE": "1",
        "GPUWM_HISTORY_COMPRESSION": "none",
        "GPUWM_HISTORY_PRESET": "minimal",
        "WOOF_VERIFY_VISUALS": "0",
        "SF_ALLOW_SIM_OVERRIDE": "1",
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
    if args.diff_every > 1:
        base_env["SF_D02_DIFF_EVERY"] = str(int(args.diff_every))
    if args.use_graph:
        base_env["SF_PATCH_GRAPH"] = "1"

    for cyc in cycles:
        cdir = args.work_root / cyc.replace(":", "")
        cdir.mkdir(parents=True, exist_ok=True)
        t_start = dt.datetime.strptime(cyc, "%Y-%m-%dT%H").replace(tzinfo=dt.timezone.utc)
        t_end = t_start + dt.timedelta(hours=args.hours + 2)
        print(f"\n================ CASE {cyc} ({args.hours}h) ================", flush=True)

        # Fetch live obs once per cycle
        obs_cached = json.loads(args.obs_cache.read_text()) if (args.obs_cache and args.obs_cache.exists()) else {}
        if cyc in obs_cached:
            obs = obs_cached[cyc]
        else:
            obs = {
                "KSAF":   fetch_iem_asos_hourly("KSAF", t_start, t_end),
                "KLAM":   fetch_iem_asos_hourly("KLAM", t_start, t_end),
                "KLVS":   fetch_iem_asos_hourly("KLVS", t_start, t_end),
                "KAXX":   fetch_iem_asos_hourly("KAXX", t_start, t_end),
                "SN922":  fetch_snotel_hourly("922", t_start, t_end),
                "SN921":  fetch_snotel_hourly("921", t_start, t_end),
                "SN854":  fetch_snotel_hourly("854", t_start, t_end),
                "SN708":  fetch_snotel_hourly("708", t_start, t_end),
                "SN1254": fetch_snotel_hourly("1254", t_start, t_end),
            }
        print("  Obs counts:", {k: len(v) for k, v in obs.items()}, flush=True)

        # Resume support: skip cycle if all requested arms already succeeded
        prev_case = results.get("cases", {}).get(cyc, {})
        if prev_case.get("ok") and all(prev_case.get("arms", {}).get(a, {}).get("ok") for a in arms):
            print(f"  SKIP {cyc} (all arms already OK)", flush=True)
            continue

        # Prepare ONE shared HRRR tree per cycle using phys_b
        base_toml = cdir / "base.toml"
        prep_dir = cdir / "prep"
        t_prep0 = time.time()
        chain_root = None
        for cand in (prep_dir / "chain" / "hrrr-hierarchy", prep_dir / "chain", prep_dir):
            if (cand / "experiment.toml").exists() or (cand / "manifest.json").exists():
                chain_root = cand
                break
        if chain_root is None:
            subprocess.run([
                WOOF_BIN, "domain", "--polygon", str(POLY), "--buffer-km", "50,0",
                "--root-dx", "1", "--chain", "3", "--source", "hrrr",
                "--cycle", cyc, "--hours", str(args.hours), "--card", "24gb",
                "--physics-profile", PROFILES["phys_b"],
                "--out", str(base_toml), "--name", f"pc-{cyc}",
            ], env=base_env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
            p_log = cdir / "prep.log"
            pcmd = [
                WOOF_BIN, "go", str(base_toml), "--prepare-only",
                "--transport", "s3", "--outdir", str(prep_dir), "--run-stamp", "off",
            ]
            if args.data_dir and args.data_dir.exists():
                pcmd += ["--data-dir", str(args.data_dir)]
            with p_log.open("w") as lf:
                pp = subprocess.run(pcmd, env=base_env, stdout=lf, stderr=subprocess.STDOUT)
            prep_s = round(time.time() - t_prep0, 1)
            if pp.returncode != 0:
                print(f"  PREP FAIL rc={pp.returncode}: {p_log.read_text()[-600:]}", flush=True)
                results["cases"][cyc] = {"ok": False, "prep_s": prep_s, "error": p_log.read_text()[-600:]}
                args.out_json.write_text(json.dumps(results, indent=2) + "\n")
                continue
            for cand in (prep_dir / "chain" / "hrrr-hierarchy", prep_dir / "chain", prep_dir):
                if cand.exists() and any(cand.glob("*.json")):
                    chain_root = cand
                    break
            if chain_root is None:
                chain_root = prep_dir / "chain" / "hrrr-hierarchy"
            print(f"  PREP OK ({prep_s}s): {chain_root}", flush=True)
        else:
            prep_s = prev_case.get("prep_s", 0.0)
            print(f"  PREP REUSED: {chain_root}", flush=True)

        case_rec = prev_case if prev_case.get("ok") else {"ok": True, "prep_s": prep_s, "obs_counts": {k: len(v) for k, v in obs.items()}, "arms": {}}
        case_rec["obs_counts"] = {k: len(v) for k, v in obs.items()}
        for arm in arms:
            if case_rec["arms"].get(arm, {}).get("ok"):
                print(f"  ARM {arm:10s} SKIP (already OK)", flush=True)
                continue
            prof = PROFILES.get(arm, PROFILES["phys_b"])
            arm_toml = cdir / f"{arm}.toml"
            if arm in ARM_TOML_OVERRIDES and base_toml.exists():
                txt = base_toml.read_text()
                for pk, pv in ARM_TOML_OVERRIDES[arm].items():
                    if re.search(rf"^{pk}\s*=", txt, flags=re.M):
                        txt = re.sub(rf"^{pk}\s*=.*$", f"{pk} = {int(pv)}", txt, flags=re.M)
                    else:
                        txt = txt.replace("[shared]\n", f"[shared]\n{pk} = {int(pv)}\n", 1)
            else:
                subprocess.run([
                    WOOF_BIN, "domain", "--polygon", str(POLY), "--buffer-km", "50,0",
                    "--root-dx", "1", "--chain", "3", "--source", "hrrr",
                    "--cycle", cyc, "--hours", str(args.hours), "--card", "24gb",
                    "--physics-profile", prof,
                    "--out", str(arm_toml), "--name", f"pc-{cyc}-{arm}",
                ], env=base_env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.STDOUT)
                txt = arm_toml.read_text()
            txt = re.sub(r"^restart_interval_s\s*=.*$", "restart_interval_s = 0.0", txt, flags=re.M)
            txt = re.sub(r"^history_interval_s\s*=.*$", "history_interval_s = 3600.0", txt, flags=re.M)
            txt = re.sub(r"^bldt\s*=.*$", f"bldt = {float(args.bldt)}", txt, flags=re.M)
            txt = re.sub(r"^time_step\s*=.*$", f"time_step = {int(args.time_step)}", txt, flags=re.M)
            txt = re.sub(r"^time_step_sound\s*=.*$", f"time_step_sound = {int(args.time_step_sound)}", txt, flags=re.M)
            arm_toml.write_text(txt)

            out_dir = cdir / f"sim_{arm}"
            if out_dir.exists():
                shutil.rmtree(out_dir)
            s_log = cdir / f"sim_{arm}.log"
            t0 = time.time()
            with s_log.open("w") as lf:
                ps = subprocess.run([
                    WOOF_BIN, "sim", str(chain_root),
                    "--experiment-config", str(arm_toml),
                    "--outdir", str(out_dir),
                    "--run-stamp", "off",
                    "--no-verify-visuals",
                    "--progress-format", "text",
                ], env=base_env, stdout=lf, stderr=subprocess.STDOUT)
            wall_s = round(time.time() - t0, 1)
            if ps.returncode != 0:
                print(f"  ARM {arm} FAIL ({wall_s}s): {s_log.read_text()[-400:]}", flush=True)
                case_rec["arms"][arm] = {"ok": False, "wall_s": wall_s, "error": s_log.read_text()[-600:]}
                results["cases"][cyc] = case_rec
                args.out_json.write_text(json.dumps(results, indent=2) + "\n")
                continue
            ext = extract_wrfout_series(out_dir)
            sc = score_run(ext, obs)
            case_rec["arms"][arm] = {"ok": True, "profile": prof, "overrides": ARM_TOML_OVERRIDES.get(arm), "wall_s": wall_s, "scores": sc, "extracted": ext}
            results["cases"][cyc] = case_rec
            args.out_json.write_text(json.dumps(results, indent=2) + "\n")
            d1s = sc.get("d01", {})
            d2s = sc.get("d02", {})
            print(
                f"  ARM {arm:10s} OK ({wall_s:6.1f}s) | d01 MAE={d1s.get('_all_t2_mae_f')}F "
                f"d02 MAE={d2s.get('_all_t2_mae_f')}F bias={d2s.get('_all_t2_bias_f')}F | "
                f"block max_sd={d2s.get('_block_max_sd_f')}F p95_jump={d2s.get('_block_max_jump_p95_f')}F",
                flush=True,
            )
            shutil.rmtree(out_dir, ignore_errors=True)
        # Clean heavy prepared dir after finishing all arms for this cycle
        shutil.rmtree(prep_dir, ignore_errors=True)
        results["cases"][cyc] = case_rec
        args.out_json.write_text(json.dumps(results, indent=2) + "\n")
    print("\nPHASE C COMPLETE:", args.out_json, flush=True)


if __name__ == "__main__":
    main()
